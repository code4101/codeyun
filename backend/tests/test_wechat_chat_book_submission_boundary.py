"""Submission and HTTP adaptation use synthetic chats and in-memory job records."""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.core.library import wechat_chat_book_service as service
from backend.models import LocalJobRun


@pytest.fixture
def application(monkeypatch):
    user = SimpleNamespace(id=7, username="test-editor")
    state = {"snapshot": None, "runs": [], "submissions": [], "users": [], "preflight": []}
    storage = SimpleNamespace(list_chats=lambda **kw: [{
        "username": "test@chatroom", "name": "测试群", "chat_type": "chatroom",
        "message_count": 3, "first_time": 1, "last_time": 3,
    }])
    monkeypatch.setattr(service, "_open_wechat_db_storage", lambda device: storage)
    monkeypatch.setattr(service, "read_snapshot", lambda uid, key: state["snapshot"])
    monkeypatch.setattr(service, "list_local_job_runs", lambda **kw: state["users"].append(kw["user_id"]) or state["runs"])
    monkeypatch.setattr(service, "resolve_ai_app_runtime_config", lambda **kw: state["preflight"].append(kw) or {"secret": "never-enqueue"})

    def submit(**kw):
        state["submissions"].append(kw)
        return LocalJobRun(id="new-job", job_type=kw["job_type"], user_id=kw["user_id"],
                           input_json=kw["payload"], queued_at=1, status="queued"), True

    monkeypatch.setattr(service, "submit_local_job_once", submit)
    request = service.WeChatChatBookStartRequest(chat_username="test@chatroom", device_id="fixture")
    return user, request, state


def test_cached_snapshot_is_public_and_does_not_submit(application):
    user, request, state = application
    state["snapshot"] = {"status": "done", "book_id": "book", "leaf_results": ["private"], "final_payload": {"private": True}}
    result = service.start_wechat_chat_book(payload=request, session=object(), current_user=user)
    assert result["cached"] is True
    assert result["snapshot"] == {"status": "done", "book_id": "book"}
    assert state["submissions"] == state["preflight"] == []


def test_active_job_is_reused_for_same_user_and_cache_key(application):
    user, request, state = application
    key = service.get_wechat_chat_book_status(chat_username=request.chat_username, device_id=request.device_id, current_user=user)["cache_key"]
    state["runs"] = [LocalJobRun(id="active", user_id=user.id, job_type="library.wechat-chat-book",
                                 input_json={"cache_key": key}, status="running", queued_at=1)]
    result = service.start_wechat_chat_book(payload=request, session=object(), current_user=user)
    assert result["task"]["task_id"] == "active"
    assert result["task"]["running"] is True
    assert set(state["users"]) == {user.id}
    assert state["submissions"] == state["preflight"] == []


def test_submission_uses_local_job_deduplication_without_credentials(application):
    user, request, state = application
    result = service.start_wechat_chat_book(payload=request, session=object(), current_user=user)
    assert result["cached"] is False
    assert len(state["submissions"]) == len(state["preflight"]) == 1
    submitted = state["submissions"][0]
    assert submitted["dedup_key"] == "wechat-chat-book:" + result["cache_key"]
    assert submitted["user_id"] == user.id
    assert submitted["payload"]["title"] == "测试群群志"
    assert submitted["payload"]["editor_name"] == user.username
    assert "never-enqueue" not in str(submitted)


@pytest.mark.parametrize("updates", [{"device_id": "entry:remote:chat"}, {"start_time": 10, "end_time": 1}])
def test_invalid_source_is_rejected_before_opening_storage(application, monkeypatch, updates):
    user, request, state = application
    monkeypatch.setattr(service, "_open_wechat_db_storage", lambda *_: pytest.fail("Invalid input reached archive"))
    with pytest.raises(HTTPException) as error:
        service.start_wechat_chat_book(payload=request.model_copy(update=updates), session=object(), current_user=user)
    assert error.value.status_code == 422
    assert state["submissions"] == []


def test_task_lookup_is_user_scoped(application):
    user, request, state = application
    with pytest.raises(HTTPException) as error:
        service.get_wechat_chat_book_task(task_id="someone-elses-job", current_user=user)
    assert error.value.status_code == 404
    assert state["users"] == [user.id]


def test_http_preserves_auth_and_model_binding(application, monkeypatch):
    from backend.api.routes.messaging import wechat_archive as api
    user, request, state = application
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.require_wechat_archive_access] = lambda: None
    app.dependency_overrides[api.get_current_active_user] = lambda: user
    app.dependency_overrides[api.get_session] = lambda: None
    calls = []
    monkeypatch.setattr(service, "start_wechat_chat_book", lambda **kw: calls.append(kw) or {"accepted": True})
    route = next(r for r in api.router.routes if r.path == "/db-chat-book/start")
    assert api.router.dependencies[0] in route.dependencies
    with TestClient(app) as client:
        assert client.post("/db-chat-book/start", json={"chat_username": ""}).status_code == 422
        response = client.post("/db-chat-book/start", json=request.model_dump())
    assert response.json() == {"accepted": True}
    assert len(calls) == 1 and calls[0]["current_user"] is user
    assert isinstance(calls[0]["payload"], service.WeChatChatBookStartRequest)
