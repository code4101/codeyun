"""Archive synchronization is tested only with temporary storage and substitute providers."""
from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from types import ModuleType, SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.core.messaging import wechat_archive_storage as storage
from backend.core.messaging import wechat_archive_sync as service


class Context:
    def __init__(self, cancelled=False):
        self.cancelled = cancelled
        self.beats = []

    def raise_if_cancelled(self):
        if self.cancelled:
            raise RuntimeError("synthetic cancellation")

    def heartbeat(self, **kwargs):
        self.beats.append(kwargs)


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path, request):
    if request.node.name == "test_legacy_exports_and_last_result_have_one_owner":
        return
    def forbidden(*args, **kwargs):
        pytest.fail("Inject a substitute before accessing live storage or the real queue")

    for name in ("_open_wechat_db_storage", "find_active_local_job_run", "list_local_job_runs",
                 "submit_local_job_once"):
        monkeypatch.setattr(service, name, forbidden)
    monkeypatch.setattr(service, "_WECHAT_ARCHIVE_LAST_SYNC_RESULT", None)
    path = tmp_path / "archive.sqlite"
    monkeypatch.setattr(storage, "_settings_archive_db_path", lambda: path)
    monkeypatch.setattr(service, "_settings_archive_db_path", lambda: path)
    fake_archive = ModuleType("pyxllib.autogui.wechat_archive")
    fake_archive.WeChatArchive = forbidden
    monkeypatch.setitem(sys.modules, "pyxllib.autogui.wechat_archive", fake_archive)
    fake_bill = ModuleType("backend.core.freebill.wechat_local_db")
    fake_bill.sync_wechat_local_db_to_freebill = forbidden
    monkeypatch.setitem(sys.modules, "backend.core.freebill.wechat_local_db", fake_bill)
    return SimpleNamespace(path=path, archive=fake_archive, bill=fake_bill)


@pytest.mark.parametrize("failure_stage", ["storage", "freebill"])
def test_live_dispatcher_preserves_last_success_after_failure_then_recovers(isolated, monkeypatch, failure_stage):
    from backend.core.jobs.local_handlers import run_wechat_archive_sync

    calls = []
    provider = SimpleNamespace(root=isolated.path.parent / "db-storage")

    def sync(*, export_media):
        calls.append(("sync", export_media))
        return {"copied": 2}

    def bill(**kwargs):
        calls.append(("bill", kwargs))
        return {"inserted": 1}

    provider.sync_from_live = sync
    monkeypatch.setattr(service, "_open_wechat_db_storage", lambda: provider)
    isolated.bill.sync_wechat_local_db_to_freebill = bill
    payload = {"mode": "db_storage_live", "save_media": False}
    context = Context()
    result = run_wechat_archive_sync(context, payload)
    assert result["result"] == {"copied": 2}
    assert result["freebill"] == {"inserted": 1}
    assert result is service._WECHAT_ARCHIVE_LAST_SYNC_RESULT
    assert calls == [("sync", False), ("bill", {"db_storage_root": provider.root, "refresh_source": False})]
    assert context.beats == [{"stage": "wechat-archive", "message": "正在同步微信归档"}]

    def fail(**kwargs):
        raise ValueError("synthetic failure")

    if failure_stage == "storage":
        provider.sync_from_live = fail
    else:
        isolated.bill.sync_wechat_local_db_to_freebill = fail
    with pytest.raises(ValueError, match="synthetic failure"):
        run_wechat_archive_sync(Context(), payload)
    assert service._WECHAT_ARCHIVE_LAST_SYNC_RESULT is result
    provider.sync_from_live = sync
    isolated.bill.sync_wechat_local_db_to_freebill = bill
    recovered = run_wechat_archive_sync(Context(), payload)
    assert recovered["result"] == result["result"]
    assert recovered is service._WECHAT_ARCHIVE_LAST_SYNC_RESULT


@pytest.mark.parametrize("mode,method,extra", [
    ("incremental", "sync_incremental", {}),
    ("latest", "sync_incremental", {"sync_latest": True, "backfill_history": False,
                                      "max_scrolls_total": 0, "max_scrolls_per_chat": 0}),
    ("history", "sync_incremental", {"sync_latest": False, "backfill_history": True}),
    ("history_clearance", "sync_history_clearance", {"chat_name": "synthetic"}),
    ("full", "full_chat", {}),
])
def test_legacy_payload_dispatch_remains_compatible_without_running_gui(isolated, monkeypatch, mode, method, extra):
    from backend.core.jobs.local_handlers import run_wechat_archive_sync

    calls = []

    class Archive:
        def __init__(self, path):
            assert path == isolated.path

        def __getattr__(self, name):
            def call(*args, **kwargs):
                calls.append((name, args, kwargs))
                return {"legacy_mode": mode}
            return call

    isolated.archive.WeChatArchive = Archive
    payload = {"mode": mode, "chat_names": ["synthetic"], "save_media": False, "exact": False}
    result = run_wechat_archive_sync(Context(), payload)
    assert result["mode"] == mode and result["result"] == {"legacy_mode": mode}
    name, args, kwargs = calls[0]
    assert name == method
    assert kwargs["save_media"] is False and kwargs["exact"] is False
    for key, value in extra.items():
        assert kwargs[key] == value
    if mode == "full":
        assert args == ("synthetic",)


def test_dispatcher_cancels_before_loading_source(isolated):
    from backend.core.jobs.local_handlers import run_wechat_archive_sync

    with pytest.raises(RuntimeError, match="synthetic cancellation"):
        run_wechat_archive_sync(Context(cancelled=True), {"mode": "db_storage_live"})
    assert service._WECHAT_ARCHIVE_LAST_SYNC_RESULT is None
    assert not isolated.path.exists()


@pytest.mark.parametrize("name,message", [
    ("_enqueue_wechat_archive_sync", "微信归档同步任务已在队列中"),
    ("_enqueue_wechat_db_live_sync", "微信数据库同步任务已在队列中"),
])
def test_enqueue_conflict_preserves_409_without_submission(monkeypatch, name, message):
    monkeypatch.setattr(service, "find_active_local_job_run", lambda job: SimpleNamespace(id="active"))
    with pytest.raises(HTTPException) as caught:
        getattr(service, name)({"synthetic": True})
    assert caught.value.status_code == 409 and caught.value.detail == message


def test_scheduler_and_manual_submit_share_runtime_owner(monkeypatch):
    from backend.core.jobs.scheduler import _enqueue_wechat_archive_incremental_sync

    submitted = []
    monkeypatch.setattr(service, "find_active_local_job_run", lambda job: None)
    monkeypatch.setattr(service, "submit_local_job_once",
                        lambda **kw: (submitted.append(kw) or SimpleNamespace(id="same-run"), False))
    assert _enqueue_wechat_archive_incremental_sync() == "same-run"
    assert service._enqueue_wechat_db_live_sync() == "same-run"
    assert submitted == [{"job_type": "archive.wechat-sync", "payload": {
        "mode": "db_storage_live", "save_media": True}}, {"job_type": "archive.wechat-sync", "payload": {
        "mode": "db_storage_live", "save_media": True}}]
    monkeypatch.setattr(service, "find_active_local_job_run", lambda job: SimpleNamespace(id="active"))
    assert _enqueue_wechat_archive_incremental_sync() is None
    assert len(submitted) == 2


def test_queue_projection_and_sqlite_status_use_existing_storage(isolated, monkeypatch):
    with sqlite3.connect(isolated.path) as conn:
        conn.executescript("CREATE TABLE accounts(id INTEGER); CREATE TABLE chats(id INTEGER); "
                           "CREATE TABLE messages(collected_at TEXT); INSERT INTO accounts VALUES(1); "
                           "INSERT INTO chats VALUES(1); INSERT INTO messages VALUES('2026-01-01');")
    runs = [SimpleNamespace(id="queued", job_type="archive.wechat-sync", status="queued", input_json={"mode": "db_storage_live"}),
            SimpleNamespace(id="done", job_type="archive.wechat-sync", status="succeeded", input_json={}),
            SimpleNamespace(id="other", job_type="other", status="running", input_json={})]
    monkeypatch.setattr(service, "list_local_job_runs", lambda **kw: runs)
    monkeypatch.setattr(service, "find_active_local_job_run", lambda job: runs[0] if runs else None)
    monkeypatch.setattr(service, "serialize_local_job_run", lambda run: {"id": run.id, "result": {"done": True} if run.id == "done" else None})
    monkeypatch.setattr(service, "_WECHAT_ARCHIVE_LAST_SYNC_RESULT", {"old": True})
    result = service.get_wechat_archive_sync_status()
    assert result["active"] is True
    assert result["queue"]["pending"][0]["task_id"] == "queued"
    assert result["queue"]["pending"][0]["status"] == "pending"
    assert result["queue"]["recent"][0]["status"] == "completed"
    assert result["latest_result"] == {"done": True}
    assert result["status"]["accounts"] == result["status"]["chats"] == result["status"]["messages"] == 1
    assert result["status"]["latest_collected_at"] == "2026-01-01"
    runs.clear()
    assert service.get_wechat_archive_sync_status()["latest_result"] == {"old": True}


@pytest.mark.parametrize("kind,method", [("incremental", "plan_sync_chats"), ("history", "plan_history_chats")])
def test_sync_plan_uses_archive_provider_only_when_database_exists(isolated, kind, method):
    assert service.get_wechat_archive_sync_plan(kind=kind) == {"items": [], "db_path": os.fspath(isolated.path)}
    isolated.path.touch()
    calls = []

    class Archive:
        def __init__(self, path):
            assert path == isolated.path

        def __getattr__(self, name):
            def call(**kwargs):
                calls.append((name, kwargs))
                return ["synthetic"]
            return call

    isolated.archive.WeChatArchive = Archive
    result = service.get_wechat_archive_sync_plan(max_chats=3, chat_name="synthetic", kind=kind)
    assert result["items"] == ["synthetic"]
    assert calls == [(method, {"manual_chat_names": ["synthetic"], "limit": 3})]


def test_start_normalizes_chat_names_and_keeps_disabled_modes(monkeypatch):
    captured = []
    monkeypatch.setattr(service, "_enqueue_wechat_db_live_sync", lambda payload: captured.append(payload) or "synthetic")
    monkeypatch.setattr(service, "get_wechat_archive_sync_status", lambda: {"synthetic": True})
    request = service.WeChatArchiveSyncStartRequest(mode="latest", chat_name=" chat ", chat_names=["chat", "other", " "], save_media=True)
    result = service.start_wechat_archive_sync(request)
    assert captured == [{"mode": "db_storage_live", "requested_mode": "latest", "chat_names": ["chat", "other"], "save_media": True}]
    assert result == {"queued": True, "queue_task_id": "synthetic", "task_name": service.WECHAT_ARCHIVE_SYNC_TASK_NAME, "sync_status": {"synthetic": True}}
    for mode in ("history", "history_clearance", "full"):
        with pytest.raises(HTTPException) as caught:
            service.start_wechat_archive_sync(service.WeChatArchiveSyncStartRequest(mode=mode))
        assert caught.value.status_code == 410
    assert len(captured) == 1


def test_legacy_exports_and_last_result_have_one_owner(monkeypatch):
    from backend.api.routes.messaging import wechat_archive as api

    for name in ("WeChatArchiveSyncStartRequest", "_chat_names_from_payload", "_wechat_sync_queue_projection",
                 "_run_wechat_archive_sync_job", "_run_wechat_db_live_sync_job", "_enqueue_wechat_archive_sync", "_enqueue_wechat_db_live_sync"):
        assert getattr(api, name) is getattr(service, name)
    for name in ("_settings_archive_db_path", "_connect_archive", "_archive_status_payload", "_ensure_archive_schema_if_exists"):
        assert getattr(api, name) is getattr(storage, name)
    result = {"single_owner": True}
    monkeypatch.setattr(service, "_WECHAT_ARCHIVE_LAST_SYNC_RESULT", result)
    assert api._WECHAT_ARCHIVE_LAST_SYNC_RESULT is result
    assert "_WECHAT_ARCHIVE_LAST_SYNC_RESULT" not in api.__dict__


def test_core_dispatch_does_not_import_http_or_start_background_services(tmp_path):
    code = '''
import importlib.abc, sys, threading, subprocess
from unittest.mock import patch
class NoHttp(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'backend.api' or fullname.startswith('backend.api.'):
            raise AssertionError('Imported HTTP: ' + fullname)
sys.meta_path.insert(0, NoHttp())
with patch.object(threading.Thread, 'start', side_effect=AssertionError('Started thread')), patch.object(subprocess, 'Popen', side_effect=AssertionError('Started process')):
    from backend.core.messaging import wechat_archive_sync as service
    from backend.core.jobs.local_handlers import run_wechat_archive_sync
    from backend.core.jobs.scheduler import _enqueue_wechat_archive_incremental_sync
    class Context:
        def raise_if_cancelled(self): pass
        def heartbeat(self, **kwargs): pass
    service._run_wechat_archive_sync_job = lambda payload: {'branch': 'archive'}
    service._run_wechat_db_live_sync_job = lambda payload: {'branch': 'live'}
    assert run_wechat_archive_sync(Context(), {}) == {'branch': 'archive'}
    assert run_wechat_archive_sync(Context(), {'mode': 'db_storage_live'}) == {'branch': 'live'}
    service._enqueue_wechat_db_live_sync = lambda payload: 'synthetic'
    assert _enqueue_wechat_archive_incremental_sync() == 'synthetic'
'''
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "CODEYUN_ENV": "test", "CODEYUN_LOAD_DOTENV": "0",
             "CODEYUN_DATA_DIR": str(tmp_path / "data"), "CODEYUN_MACHINE_STATE_DIR": str(tmp_path / "machine"),
             "KQ_DATABASE_PATH": str(tmp_path / "attendance.sqlite3")},
        capture_output=True, text=True, timeout=40,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert result.returncode == 0, result.stdout + result.stderr
