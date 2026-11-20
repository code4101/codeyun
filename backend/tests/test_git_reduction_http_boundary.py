"""HTTP binding and device JSON transport remain stable across Git extraction."""
from types import SimpleNamespace

import pytest
import requests
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.api.routes.devices import device_entries
from backend.core.ai import git_reduction_service as service
from backend.core.devices import http_proxy
from backend.models import UserDevice


def _run_payload(entry_id="entry", run_id="run"):
    return dict(id=run_id, entry_id=entry_id, cwd="synthetic-repo", provider="test",
                model="test-model", style="summary", include_body=True,
                branch_factor=10, auto_commit=False, add_all=True, status="running",
                created_at=1, updated_at=1)


@pytest.fixture
def http_boundary(monkeypatch):
    user = SimpleNamespace(id=7)
    entry = UserDevice(entry_id="entry", user_id=7, device_id="synthetic",
                       mode="local", token="synthetic-token", is_active=True)
    calls = []

    class Session:
        def get(self, model, key):
            assert model is UserDevice
            return entry if key == entry.entry_id else None

    session = Session()

    def start(resolved_entry, req, *, session, current_user):
        calls.append(("start", resolved_entry, req, session, current_user))
        return _run_payload()

    def get(resolved_entry, run_id, *, session, current_user):
        calls.append(("get", resolved_entry, run_id, session, current_user))
        return _run_payload(run_id=run_id)

    monkeypatch.setattr(service, "start_git_reduction_run_for_entry", start)
    monkeypatch.setattr(service, "get_git_reduction_run_for_entry", get)
    app = FastAPI()
    app.include_router(device_entries.router)
    app.dependency_overrides[device_entries.get_session] = lambda: session
    app.dependency_overrides[device_entries.get_current_user_from_token] = lambda: user
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, app=app, entry=entry, user=user,
                              session=session, calls=calls)


def test_reduce_run_http_preserves_binding_and_delegates(http_boundary):
    b = http_boundary
    response = b.client.post("/entry/git/reduce-runs", json={"cwd": "synthetic-repo"})
    assert response.status_code == 200
    assert response.json()["id"] == "run"
    call = b.calls[0]
    assert call[0:2] == ("start", b.entry)
    assert call[2].model_dump() == {
        "cwd": "synthetic-repo", "provider": None, "base_url": None,
        "api_key": None, "model": None, "style": "summary", "include_body": True,
        "branch_factor": 10, "auto_commit": False, "add_all": True,
    }
    assert call[3:] == (b.session, b.user)
    response = b.client.get("/entry/git/reduce-runs/run-2")
    assert response.status_code == 200
    assert response.json()["id"] == "run-2"
    assert b.calls[1] == ("get", b.entry, "run-2", b.session, b.user)
    assert b.client.post("/entry/git/reduce-runs", json={}).status_code == 422
    assert b.client.post("/entry/git/reduce-runs", json={"cwd": "x", "branch_factor": 1}).status_code == 422
    assert len(b.calls) == 2


@pytest.mark.parametrize("method,path", [
    ("POST", "/entry/git/reduce-runs"),
    ("GET", "/entry/git/reduce-runs/run"),
])
def test_reduce_run_http_keeps_auth_and_entry_ownership(http_boundary, method, path):
    b = http_boundary
    kwargs = {"json": {"cwd": "synthetic-repo"}} if method == "POST" else {}
    b.entry.user_id = 8
    assert b.client.request(method, path, **kwargs).status_code == 404
    b.entry.user_id = b.user.id
    b.entry.is_active = False
    assert b.client.request(method, path, **kwargs).status_code == 400
    b.entry.is_active = True

    def denied():
        raise HTTPException(status_code=401, detail="synthetic unauthenticated user")

    b.app.dependency_overrides[device_entries.get_current_user_from_token] = denied
    assert b.client.request(method, path, **kwargs).status_code == 401
    assert b.calls == []


def _remote_entry():
    return UserDevice(entry_id="remote", user_id=7, device_id="synthetic-remote",
                      mode="remote", server_url="http://synthetic.invalid/", token="test-token")


def _response(status=200, content_type="application/json", content=b'{"ok": true}'):
    response = requests.Response()
    response.status_code = status
    response.headers["content-type"] = content_type
    response._content = content
    return response


def test_remote_transport_keeps_protocol_and_releases_session_first(monkeypatch):
    events = []
    entry = _remote_entry()
    session = SimpleNamespace(expunge=lambda item: events.append(("expunge", item)),
                              close=lambda: events.append(("close",)))
    monkeypatch.setattr(http_proxy, "object_session", lambda item: session)

    def request(**kwargs):
        assert events == [("expunge", entry), ("close",)]
        assert kwargs == {
            "method": "POST", "url": "http://synthetic.invalid/api/git-tools/reduction-input",
            "headers": {"Authorization": "Bearer test-token", "X-Device-Token": "test-token"},
            "params": {"q": "test"}, "json": {"cwd": "synthetic-repo"},
            "proxies": http_proxy.REMOTE_DEVICE_DIRECT_PROXIES, "timeout": 60,
        }
        assert kwargs["proxies"] is not http_proxy.REMOTE_DEVICE_DIRECT_PROXIES
        return _response(content_type="Application/JSON; charset=utf-8")

    monkeypatch.setattr(http_proxy.requests, "request", request)
    assert http_proxy.fetch_remote_json(entry, "POST", "/git-tools/reduction-input",
                                        params={"q": "test"}, json_body={"cwd": "synthetic-repo"},
                                        timeout=60) == ({"ok": True}, None)


@pytest.mark.parametrize("response,expected_detail", [
    (_response(409, content=b'{"detail":"  conflict  "}'), "conflict"),
    (_response(503, "text/plain", b" unavailable "), "unavailable"),
    (_response(200, "text/plain", b"not-json"), "not-json"),
])
def test_remote_transport_returns_original_error_response(monkeypatch, response, expected_detail):
    monkeypatch.setattr(http_proxy.requests, "request", lambda **kwargs: response)
    payload, error = http_proxy.fetch_remote_json(_remote_entry(), "GET", "/synthetic")
    assert payload == {}
    assert error is response
    with pytest.raises(HTTPException) as caught:
        http_proxy.raise_remote_json_error(error)
    assert caught.value.status_code == response.status_code
    assert caught.value.detail == expected_detail


def test_remote_network_error_retains_502_and_cause(monkeypatch):
    error = requests.ConnectionError("synthetic offline")

    def fail(**kwargs):
        raise error

    monkeypatch.setattr(http_proxy.requests, "request", fail)
    with pytest.raises(HTTPException) as caught:
        http_proxy.fetch_remote_json(_remote_entry(), "GET", "/synthetic")
    assert caught.value.status_code == 502
    assert caught.value.detail == "Failed to reach remote device: synthetic offline"
    assert caught.value.__cause__ is error


def test_remote_transport_legacy_exports_share_the_provider():
    for name in ("remote_base_url", "proxy_headers", "release_entry_session",
                 "fetch_remote_json", "extract_remote_json_detail", "raise_remote_json_error"):
        assert getattr(device_entries, "_" + name) is getattr(http_proxy, name)
