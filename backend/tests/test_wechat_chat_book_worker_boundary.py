"""Worker orchestration stays independent of HTTP and real messaging/AI services."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from backend.core.library import wechat_chat_book_service as service


@pytest.fixture
def worker_dependencies(monkeypatch):
    from backend.core.library import rich_text_management

    user = SimpleNamespace(id=7, username="test editor")
    runtime, storage, document = object(), object(), object()
    snapshots, generated, saved = {}, [], []

    class Session:
        def __init__(self, engine):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def get(self, model, user_id):
            assert user_id == user.id
            return user

    def generate(**kwargs):
        assert kwargs["storage"] is storage
        assert kwargs["runtime"] is runtime
        generated.append(kwargs)
        kwargs["progress_callback"]({"phase": "monthly_editing", "month_done_count": 1, "month_target_count": 2})
        return document, {"status": "done", "pipeline_version": "test", "statistics": {"events": 2}}

    def upsert(**kwargs):
        assert kwargs["document"] is document
        assert kwargs["current_user"] is user
        saved.append(kwargs)
        return SimpleNamespace(id="book-test", title="Test book", estimated_page_count=2)

    monkeypatch.setattr(service, "Session", Session)
    monkeypatch.setattr(service, "resolve_ai_app_runtime_config", lambda **kwargs: runtime)
    monkeypatch.setattr(service, "_open_wechat_db_storage", lambda device_id: storage)
    monkeypatch.setattr(service, "generate_wechat_chat_book", generate)
    monkeypatch.setattr(rich_text_management, "upsert_derived_rich_text_book", upsert)
    monkeypatch.setattr(service, "read_snapshot", lambda user_id, key: dict(snapshots.get((user_id, key), {})))
    monkeypatch.setattr(service, "write_snapshot", lambda user_id, key, value: snapshots.__setitem__((user_id, key), dict(value)))
    return SimpleNamespace(snapshots=snapshots, generated=generated, saved=saved, generate=generate)


class Context:
    def __init__(self):
        self.cancel_checks = 0
        self.progress = []

    def raise_if_cancelled(self):
        self.cancel_checks += 1

    def heartbeat(self, **kwargs):
        self.progress.append(kwargs)


def _payload(cache_key="test-cache"):
    return {"user_id": 7, "cache_key": cache_key, "chat_username": "synthetic@chatroom",
            "chat_name": "Synthetic group", "editor_name": "test editor", "title": "Test book",
            "device_id": "test-device", "bookshelf_id": "test-shelf", "start_time": 1, "end_time": 2}


def test_dispatcher_generates_and_publishes_through_shared_providers(worker_dependencies):
    from backend.core.jobs.local_handlers import run_wechat_chat_book

    deps, context = worker_dependencies, Context()
    result = run_wechat_chat_book(context, _payload())
    assert result == {"cache_key": "test-cache", "book_id": "book-test", "title": "Test book",
                      "estimated_page_count": 2, "library_path": "/notes/library"}
    assert context.cancel_checks == 1
    assert context.progress[-1]["stage"] == "monthly_editing"
    assert context.progress[-1]["progress_current"] == 1
    assert context.progress[-1]["progress_total"] == 2
    assert len(deps.generated) == len(deps.saved) == 1
    assert deps.generated[0]["start_time"] == 1
    assert deps.generated[0]["end_time"] == 2
    assert deps.saved[0]["bookshelf_id"] == "test-shelf"
    assert deps.snapshots[(7, "test-cache")]["book_id"] == "book-test"


def test_failure_snapshot_preserves_progress_and_next_call_remains_usable(worker_dependencies, monkeypatch):
    from backend.core.jobs.local_handlers import run_wechat_chat_book

    deps = worker_dependencies
    deps.snapshots[(7, "broken")] = {"leaf_results": ["partial synthetic result"], "status": "extracting"}
    error = RuntimeError("synthetic generator failure")

    def fail(**kwargs):
        raise error

    monkeypatch.setattr(service, "generate_wechat_chat_book", fail)
    with pytest.raises(RuntimeError) as caught:
        run_wechat_chat_book(Context(), _payload("broken"))
    assert caught.value is error
    failed = deps.snapshots[(7, "broken")]
    assert failed["status"] == "error"
    assert failed["error"] == str(error)
    assert failed["leaf_results"] == ["partial synthetic result"]
    assert deps.saved == []
    monkeypatch.setattr(service, "generate_wechat_chat_book", deps.generate)
    assert run_wechat_chat_book(Context(), _payload("next"))["book_id"] == "book-test"
    assert deps.snapshots[(7, "next")]["status"] == "done"
    assert deps.snapshots[(7, "broken")]["status"] == "error"


def test_legacy_exports_share_worker_and_request_contract():
    from backend.api.routes.messaging import wechat_archive

    assert wechat_archive.run_wechat_chat_book_local_job_payload is service.run_wechat_chat_book_local_job_payload
    assert wechat_archive.WeChatChatBookStartRequest is service.WeChatChatBookStartRequest
    assert wechat_archive._find_wechat_chat_book_run is service._find_wechat_chat_book_run
    assert wechat_archive._public_wechat_chat_book_snapshot is service._public_wechat_chat_book_snapshot


def test_import_and_dispatch_require_no_http_or_background_start(tmp_path):
    code = '''
import importlib.abc, subprocess, sys, threading
from unittest.mock import patch
class NoHttp(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'backend.api' or fullname.startswith('backend.api.'):
            raise AssertionError('Imported HTTP: ' + fullname)
sys.meta_path.insert(0, NoHttp())
before = {t.ident for t in threading.enumerate()}
with patch.object(threading.Thread, 'start', side_effect=AssertionError('Started thread')), patch.object(subprocess, 'Popen', side_effect=AssertionError('Started process')):
    from backend.core.library import wechat_chat_book_service as service
    from backend.core.jobs.local_handlers import run_wechat_chat_book
    class Context:
        def raise_if_cancelled(self): pass
        def heartbeat(self, **kwargs): pass
    calls = []
    service.run_wechat_chat_book_local_job_payload = lambda context, payload: calls.append(payload) or {'ok': True}
    assert run_wechat_chat_book(Context(), {'synthetic': True}) == {'ok': True}
    assert calls == [{'synthetic': True}]
assert {t.ident for t in threading.enumerate()} == before
'''
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "CODEYUN_ENV": "test", "CODEYUN_LOAD_DOTENV": "0",
             "CODEYUN_DATA_DIR": str(tmp_path / "data"),
             "CODEYUN_MACHINE_STATE_DIR": str(tmp_path / "machine"),
             "KQ_DATABASE_PATH": str(tmp_path / "attendance.sqlite3")},
        capture_output=True, text=True, timeout=40,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert result.returncode == 0, result.stdout + result.stderr
