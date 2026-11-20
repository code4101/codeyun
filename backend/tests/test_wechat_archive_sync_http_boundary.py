"""Archive sync adapters keep authorization, validation and legacy response contracts."""
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.api.routes.messaging import wechat_archive as api
from backend.core.messaging import wechat_archive_sync as service


@pytest.mark.parametrize("method,path,name,body,expected", [
    ("get", "/sync-plan", "get_wechat_archive_sync_plan", None,
     {"max_chats": 12, "chat_name": None, "kind": "incremental"}),
    ("get", "/sync-status", "get_wechat_archive_sync_status", None, {}),
    ("post", "/sync/start", "start_wechat_archive_sync", {"save_media": True}, None),
])
def test_sync_http_delegates_and_keeps_auth(monkeypatch, method, path, name, body, expected):
    calls = []
    monkeypatch.setattr(service, name, lambda **kwargs: calls.append(kwargs) or {"synthetic": name})
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.require_wechat_archive_access] = lambda: None
    with TestClient(app) as client:
        response = client.request(method, path, json=body)
        assert response.status_code == 200
        assert response.json() == {"synthetic": name}
        if expected is None:
            assert calls == [{"payload": service.WeChatArchiveSyncStartRequest(save_media=True)}]
        else:
            assert calls == [expected]

        def denied():
            raise HTTPException(403, "synthetic denial")

        app.dependency_overrides[api.require_wechat_archive_access] = denied
        assert client.request(method, path, json=body).status_code == 403
        assert len(calls) == 1


@pytest.mark.parametrize("method,path,params,body", [
    ("get", "/sync-plan", {"max_chats": 0}, None),
    ("get", "/sync-plan", {"kind": "invalid"}, None),
    ("post", "/sync/start", None, {"mode": "invalid"}),
    ("post", "/sync/start", None, {"max_runtime": 4}),
])
def test_sync_http_rejects_invalid_input_before_application(monkeypatch, method, path, params, body):
    def forbidden(**kwargs):
        pytest.fail("Invalid HTTP input reached the application")

    monkeypatch.setattr(service, "get_wechat_archive_sync_plan", forbidden)
    monkeypatch.setattr(service, "start_wechat_archive_sync", forbidden)
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.require_wechat_archive_access] = lambda: None
    with TestClient(app) as client:
        assert client.request(method, path, params=params, json=body).status_code == 422


@pytest.mark.parametrize("mode", ["history", "history_clearance", "full"])
def test_old_gui_modes_remain_disabled_before_enqueue(monkeypatch, mode):
    monkeypatch.setattr(service, "_enqueue_wechat_db_live_sync",
                        lambda *args: pytest.fail("Disabled mode was enqueued"))
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.require_wechat_archive_access] = lambda: None
    with TestClient(app) as client:
        response = client.post("/sync/start", json={"mode": mode})
        assert response.status_code == 410
        assert response.json()["detail"] == "旧版微信 GUI 采集同步已停用，请使用纯数据库同步。"


def test_http_keeps_conflict_response(monkeypatch):
    monkeypatch.setattr(service, "_queue_has_wechat_sync_task", lambda: True)
    monkeypatch.setattr(service, "submit_local_job_once",
                        lambda **kwargs: pytest.fail("Busy job submitted twice"))
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.require_wechat_archive_access] = lambda: None
    with TestClient(app) as client:
        response = client.post("/sync/start", json={})
        assert response.status_code == 409
        assert response.json() == {"detail": "微信数据库同步任务已在队列中"}
