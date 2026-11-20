"""Duplicate HTTP adapters retain binding, device access and remote routing."""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.api.routes.resources import filesystem as fs
from backend.api.routes.devices import device_entries as devices
from backend.core.resources import filesystem_duplicates as core
from backend.core.resources.filesystem_contracts import DuplicateListRequest, filesystem_payload
from backend.models import UserDevice


FUNCTIONS = ("list_duplicate_file_groups", "start_duplicate_file_analysis", "get_duplicate_analysis_task_snapshot")


@pytest.fixture
def boundary(monkeypatch):
    entry = UserDevice(entry_id="entry", device_id="synthetic-device", user_id=7,
                       mode="local", token="synthetic", is_active=True)
    user = SimpleNamespace(id=7)
    session = SimpleNamespace(get=lambda *args: entry)
    app = FastAPI()
    app.include_router(fs.router, prefix="/fs")
    app.include_router(devices.router, prefix="/devices")
    app.dependency_overrides[devices.get_session] = lambda: session
    app.dependency_overrides[devices.get_current_user_from_token] = lambda: user
    calls = []
    for module in (fs, devices):
        for name in FUNCTIONS:
            def fake(*args, _name=name, **kwargs):
                calls.append((_name, args, kwargs))
                return {"synthetic": _name}
            monkeypatch.setattr(module, name, fake)
    with TestClient(app) as client:
        yield client, entry, calls, app


def request_payload():
    return dict(root="synthetic", path="nested", absolute_path="", recursive=False,
                rules=["size", "sha256"], filter_rules=[{"action": "exclude", "match": "contains", "value": "skip"}],
                sort_mode="group_total", source="filesystem", min_size=7, scan_limit=23,
                snapshot_id="cached", page=2, page_size=3)


@pytest.mark.parametrize("prefix", ["/fs", "/devices/entry/files"])
@pytest.mark.parametrize("suffix,name", [("", FUNCTIONS[0]), ("/tasks", FUNCTIONS[1])])
def test_post_routes_pass_full_contract_to_shared_provider(boundary, prefix, suffix, name):
    client, _, calls, _ = boundary
    payload = request_payload()
    response = client.post(prefix + "/duplicates" + suffix, json=payload)
    assert response.status_code == 200, response.text
    assert response.json() == {"synthetic": name}
    actual_name, args, kwargs = calls.pop()
    assert actual_name == name and args == ("synthetic", "nested")
    expected = DuplicateListRequest(**payload).model_dump()
    expected.pop("root"); expected.pop("path")
    if suffix:
        expected.pop("snapshot_id")
    kwargs["filter_rules"] = [item.model_dump() for item in kwargs["filter_rules"]]
    assert kwargs == expected
    assert calls == []


@pytest.mark.parametrize("prefix", ["/fs", "/devices/entry/files"])
def test_task_status_parameters_and_query_validation(boundary, prefix):
    client, _, calls, _ = boundary
    path = prefix + "/duplicates/tasks/synthetic-task"
    response = client.get(path, params={"page": 2, "page_size": 4})
    assert response.status_code == 200
    assert calls == [(FUNCTIONS[2], ("synthetic-task",), {"page": 2, "page_size": 4})]
    calls.clear()
    for params in ({"page": 0}, {"page_size": 51}, {"page": "bad"}):
        assert client.get(path, params=params).status_code == 422
    assert calls == []


@pytest.mark.parametrize("prefix", ["/fs", "/devices/entry/files"])
def test_request_validation_does_not_invoke_provider(boundary, prefix):
    client, _, calls, _ = boundary
    for suffix in ("", "/tasks"):
        path = prefix + "/duplicates" + suffix
        for payload in ({"source": "unknown"}, {"rules": ["invalid"]}, {"page": "bad"}):
            assert client.post(path, json=payload).status_code == 422
    assert calls == []


@pytest.mark.parametrize("operation", ["list", "start", "get"])
def test_remote_device_uses_existing_proxy_contract(boundary, monkeypatch, operation):
    client, entry, calls, _ = boundary
    entry.mode = "remote"
    proxied = []
    def proxy(got_entry, method, path, **kwargs):
        assert got_entry is entry
        proxied.append((method, path, kwargs))
        return {"remote": True}
    monkeypatch.setattr(devices, "_proxy_request", proxy)
    path = "/devices/entry/files/duplicates"
    if operation == "get":
        response = client.get(path + "/tasks/task", params={"page": 2, "page_size": 4})
        expected = ("GET", "/fs/duplicates/tasks/task", {"params": {"page": 2, "page_size": 4}, "timeout": 30})
    else:
        suffix = "/tasks" if operation == "start" else ""
        payload = request_payload()
        response = client.post(path + suffix, json=payload)
        expected = ("POST", "/fs/duplicates" + suffix,
                    {"json_body": filesystem_payload(DuplicateListRequest(**payload)), "timeout": 120})
    assert response.status_code == 200 and response.json() == {"remote": True}
    assert proxied == [expected]
    assert calls == []


@pytest.mark.parametrize("owner,active,status", [(8, True, 404), (7, False, 400)])
def test_device_guard_rejects_before_any_local_or_remote_operation(boundary, monkeypatch, owner, active, status):
    client, entry, calls, _ = boundary
    entry.user_id = owner
    entry.is_active = active
    monkeypatch.setattr(devices, "_proxy_request", lambda *a, **k: pytest.fail("denied device proxy"))
    for mode in ("local", "remote"):
        entry.mode = mode
        path = "/devices/entry/files/duplicates"
        assert client.post(path, json={}).status_code == status
        assert client.post(path + "/tasks", json={}).status_code == status
        assert client.get(path + "/tasks/task").status_code == status
    assert calls == []


def test_device_auth_dependency_rejects_before_provider(boundary):
    client, _, calls, app = boundary
    def denied():
        raise HTTPException(401, "synthetic unauthenticated")
    app.dependency_overrides[devices.get_current_user_from_token] = denied
    path = "/devices/entry/files/duplicates"
    assert client.post(path, json={}).status_code == 401
    assert client.post(path + "/tasks", json={}).status_code == 401
    assert client.get(path + "/tasks/task").status_code == 401
    assert calls == []


def test_adapters_import_identical_core_entries():
    for name in FUNCTIONS:
        assert getattr(fs, name) is getattr(core, name)
        assert getattr(devices, name) is getattr(core, name)
