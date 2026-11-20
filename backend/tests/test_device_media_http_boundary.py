"""Device media adapters retain authorization and the existing request contract."""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.api.routes.devices import device_entries as api
from backend.core.devices import media_service as service
from backend.core.resources.filesystem_contracts import MediaListRequest, filesystem_payload
from backend.models import UserDevice


def test_media_http_delegates_with_request_defaults_and_auth(monkeypatch):
    user, session, calls = SimpleNamespace(id=7), object(), []
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.get_session] = lambda: session
    app.dependency_overrides[api.get_current_user_from_token] = lambda: user

    def start(entry_id, req, **kwargs):
        calls.append((entry_id, req, kwargs))
        return {"task_id": "synthetic", "status": "queued"}

    def get(entry_id, task_id, **kwargs):
        calls.append((entry_id, task_id, kwargs))
        return {"task_id": task_id, "status": "completed"}

    monkeypatch.setattr(service, "start_media_list_for_entry_task", start)
    monkeypatch.setattr(service, "get_media_list_for_entry_task", get)
    with TestClient(app) as client:
        path = "/entry/files/media/list/tasks"
        assert client.post(path, json={"root": "synthetic"}).json()["status"] == "queued"
        assert calls[0][0] == "entry"
        assert calls[0][1] == MediaListRequest(root="synthetic")
        assert calls[0][2] == {"session": session, "current_user": user}
        assert client.get(path + "/synthetic").json()["status"] == "completed"
        assert calls[1] == ("entry", "synthetic", {"session": session, "current_user": user})
        assert client.post(path, json={"scan_limit": "not-a-number"}).status_code == 422

        def denied():
            raise HTTPException(401, "synthetic denial")

        app.dependency_overrides[api.get_current_user_from_token] = denied
        assert client.post(path, json={}).status_code == 401
        assert client.get(path + "/synthetic").status_code == 401
        assert len(calls) == 2


@pytest.mark.parametrize("entry_user,active,status", [(8, True, 404), (7, False, 400)])
def test_application_checks_device_before_enqueue_or_lookup(monkeypatch, entry_user, active, status):
    entry = UserDevice(entry_id="entry", device_id="device", user_id=entry_user,
                       mode="local", token="synthetic", is_active=active)
    session = SimpleNamespace(get=lambda *args: entry)
    monkeypatch.setattr(service, "submit_local_job", lambda **kw: pytest.fail("Unauthorized submit"))
    monkeypatch.setattr(service, "get_local_job_run", lambda *args: pytest.fail("Unauthorized lookup"))
    for function, argument in ((service.start_media_list_for_entry_task, MediaListRequest()),
                               (service.get_media_list_for_entry_task, "task")):
        with pytest.raises(HTTPException) as caught:
            function("entry", argument, session=session, current_user=SimpleNamespace(id=7))
        assert caught.value.status_code == status


def test_shared_payload_retains_remote_compatibility_omissions():
    request = MediaListRequest(root="synthetic")
    payload = filesystem_payload(request)
    for key in ("absolute_path", "recursive", "snapshot_id", "scan_limit", "offset",
                "layout_columns", "layout_column_heights", "sort_mode"):
        assert key not in payload
    assert payload["root"] == "synthetic"
    custom = filesystem_payload(MediaListRequest(root="synthetic", recursive=True,
                                                scan_limit=123, offset=2, snapshot_id="snapshot"))
    assert custom["recursive"] is True
    assert custom["scan_limit"] == 123
    assert custom["offset"] == 2
    assert custom["snapshot_id"] == "snapshot"
    assert api._filesystem_payload is filesystem_payload
