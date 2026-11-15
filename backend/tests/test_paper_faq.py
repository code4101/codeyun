"""FAQ 内容持久化、并发编辑与路由权限边界。"""
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.core.paper_research import paper_faq as faq


@pytest.fixture
def store(tmp_path, monkeypatch):
    def sources(key):
        if key not in ("one", "two"):
            raise HTTPException(404, "没有这篇论文")
        return tmp_path / key
    monkeypatch.setattr(faq, "sources", sources)
    return tmp_path


def test_snapshot_roundtrip_deduplication_and_paper_isolation(store):
    body = faq.FaqBody(question="Harness？", answer="**截图**与动作循环。", evidence="§3.1",
                       source=faq.FaqSource(ai="codex", session="session-1", message_id="answer-1"))
    saved = faq.save_entry("one", body)
    assert faq.list_entries("one") == [saved]
    assert faq.list_entries("two") == []
    assert faq.save_entry("one", body) == saved
    assert faq.save_entry("one", body.model_copy(update={"source": body.source.model_copy(update={"question_message_id": "later-synced-id"})})) == saved
    assert json.loads((store / "one/paper_faq.json").read_text("utf-8"))["items"][0]["answer"] == body.answer
    changed = faq.save_entry("one", body.model_copy(update={"answer": "修订回答", "base_version": saved["version"]}), saved["id"])
    assert changed["created_at"] == saved["created_at"]
    assert changed["version"] != saved["version"]
    assert len(faq.list_entries("one")) == 1


def test_stale_changes_never_overwrite_or_delete_newer_content(store):
    body = faq.FaqBody(question="问题", answer="初版")
    saved = faq.save_entry("one", body)
    changed = faq.save_entry("one", body.model_copy(update={"answer": "新版", "base_version": saved["version"]}), saved["id"])
    with pytest.raises(HTTPException) as conflict:
        faq.save_entry("one", body.model_copy(update={"base_version": saved["version"]}), saved["id"])
    assert conflict.value.status_code == 409
    with pytest.raises(HTTPException):
        faq.delete_entry("one", saved["id"], saved["version"])
    assert faq.list_entries("one")[0]["answer"] == "新版"
    faq.delete_entry("one", saved["id"], changed["version"])
    assert faq.list_entries("one") == []


def test_corrupt_file_is_preserved(store):
    (store / "one").mkdir()
    path = store / "one/paper_faq.json"
    path.write_text("broken", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        faq.save_entry("one", faq.FaqBody(question="问题", answer="答案"))
    assert path.read_text("utf-8") == "broken"


def test_http_permissions_validation_and_crud(store):
    app = FastAPI()
    app.include_router(faq.router)
    app.dependency_overrides[faq.guard.dependency] = lambda: None
    client = TestClient(app)
    assert client.get("/papers/one/faq").json() == {"items": [], "editable": False}
    body = {"question": "问题", "answer": "答案"}
    assert client.post("/papers/one/faq", json=body).status_code == 403
    app.dependency_overrides[faq.guard.dependency] = lambda: SimpleNamespace(is_superuser=False)
    assert client.post("/papers/one/faq", json=body).status_code == 403
    app.dependency_overrides[faq.guard.dependency] = lambda: SimpleNamespace(is_superuser=True)
    assert client.post("/papers/one/faq", json={**body, "answer": "  "}).status_code == 422
    saved = client.post("/papers/one/faq", json=body).json()
    path = f'/papers/one/faq/{saved["id"]}'
    assert client.put(path, json=body).status_code == 409
    assert client.get("/papers/../faq").status_code == 404
    assert client.get("/papers/unknown/faq").status_code == 404
    assert client.delete(path, params={"base_version": saved["version"]}).status_code == 200
    assert client.get("/papers/one/faq").json()["items"] == []
