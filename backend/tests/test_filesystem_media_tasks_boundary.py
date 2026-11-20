"""Media task submission, projection and execution use isolated queue/scan providers."""
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
import os
import subprocess
import sys

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.api.routes.resources import filesystem as api
from backend.core.jobs import local_handlers, result_store
from backend.core.jobs.local_runtime import LocalJobCancelledError, get_local_job_spec
from backend.core.resources import filesystem_media as media
from backend.core.resources.filesystem_contracts import MediaListRequest
from backend.models import LocalJobRun


def run_record(status="queued", **kwargs):
    values = dict(id="abc123", job_type="filesystem.media-list", status=status,
                  queued_at=10.0, finished_at=14.0, input_json={"metadata": {"root": "test"}},
                  result_json={"result_snapshot_id": "abc123"})
    values.update(kwargs)
    return LocalJobRun(**values)


@pytest.fixture
def isolated_store(tmp_path, monkeypatch):
    monkeypatch.setattr(result_store, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    return tmp_path


def test_submit_preserves_full_request_and_queue_ownership(monkeypatch):
    calls = []
    def submit(**kwargs):
        calls.append(kwargs)
        return run_record(input_json=kwargs["payload"])
    monkeypatch.setattr(media, "submit_local_job", submit)
    request = MediaListRequest(root="test", path="images", recursive=True, scan_limit=500,
                               sort_mode="modified-desc", snapshot_id="listing", offset=4, limit=7,
                               layout_mode="masonry", layout_columns=2, layout_column_width=180,
                               layout_gap=3, layout_column_heights=[20, 40],
                               excluded_directory_names=["skip"])
    result = media.submit_media_list_task(request)
    assert calls == [{"job_type": "filesystem.media-list", "payload": {
        "request": request.model_dump(mode="json"), "metadata": {
            "root": "test", "path": "images", "absolute_path": "", "recursive": True, "scan_limit": 500}}}]
    assert result["task_id"] == "abc123" and result["kind"] == "fs-media-list"
    assert result["running"] is True and result["status"] == "queued"


@pytest.mark.parametrize("status,projected,running", [
    ("queued", "queued", True), ("running", "running", True),
    ("succeeded", "completed", False), ("failed", "failed", False),
    ("cancelled", "cancelled", False), ("interrupted", "failed", False),
])
def test_status_projection_only_reads_successful_result(monkeypatch, status, projected, running):
    reads = []
    monkeypatch.setattr(media, "read_local_job_result_snapshot", lambda key: reads.append(key) or {"media": ["image"]})
    run = run_record(status)
    result = media.serialize_media_list_task(run)
    assert result["status"] == projected and result["running"] is running
    assert result["created_at"] == 10.0 and result["elapsed_ms"] == 4000
    assert result["metadata"] == {"root": "test"}
    assert reads == ([run.id] if status == "succeeded" else [])
    assert result["result"] == ({"media": ["image"]} if status == "succeeded" else run.result_json)


def test_missing_success_snapshot_keeps_queue_summary(monkeypatch):
    monkeypatch.setattr(media, "read_local_job_result_snapshot", lambda _: None)
    run = run_record("succeeded")
    assert media.serialize_media_list_task(run)["result"] == run.result_json


@pytest.mark.parametrize("run", [None, run_record(job_type="device.media-list")])
def test_lookup_rejects_missing_and_other_job_types(monkeypatch, run):
    monkeypatch.setattr(media, "get_local_job_run", lambda _: run)
    with pytest.raises(HTTPException) as error:
        media.get_media_list_task("abc123")
    assert error.value.status_code == 404 and error.value.detail == "Media list task not found"


def test_submit_failure_then_recovery(monkeypatch):
    def fail(**kwargs):
        raise RuntimeError("synthetic queue failure")
    monkeypatch.setattr(media, "submit_local_job", fail)
    with pytest.raises(RuntimeError, match="queue failure"):
        media.submit_media_list_task(MediaListRequest())
    monkeypatch.setattr(media, "submit_local_job", lambda **kwargs: run_record())
    assert media.submit_media_list_task(MediaListRequest())["status"] == "queued"


def test_dispatcher_failure_preserves_success_snapshot_and_recovers(isolated_store, monkeypatch):
    old_result = {"media": [{"path": "old.png"}]}
    result_store.write_local_job_result_snapshot("abc123", old_result)
    events = []
    context = SimpleNamespace(run_id="abc123", raise_if_cancelled=lambda: events.append("check"),
                              heartbeat=lambda **kwargs: events.append(kwargs))
    monkeypatch.setattr(media, "Session", lambda _: nullcontext("temporary-session"))
    def failed_scan(*args, **kwargs):
        raise RuntimeError("synthetic scan failure")
    monkeypatch.setattr(media, "list_media_entries", failed_scan)
    payload = {"request": {"absolute_path": str(isolated_store / "input"), "recursive": True}}
    with pytest.raises(RuntimeError, match="scan failure"):
        local_handlers.run_filesystem_media_list(context, payload)
    assert result_store.read_local_job_result_snapshot(context.run_id) == old_result
    def recovered_scan(*args, **kwargs):
        assert kwargs["session"] == "temporary-session" and kwargs["recursive"] is True
        kwargs["progress_callback"]({"stage": "scan", "progress_current": 1, "progress_total": 1})
        return {"media": [{"path": "new.png"}], "snapshot_id": "page-view"}
    monkeypatch.setattr(media, "list_media_entries", recovered_scan)
    result = local_handlers.run_filesystem_media_list(context, payload)
    assert result == {"result_snapshot_id": context.run_id, "media_count": 1, "snapshot_id": "page-view"}
    assert result_store.read_local_job_result_snapshot(context.run_id)["media"] == [{"path": "new.png"}]
    assert events[0] == "check" and any(isinstance(e, dict) and e.get("stage") == "scan" for e in events)


def test_cancelled_dispatcher_does_not_scan_or_publish(monkeypatch):
    def cancelled():
        raise LocalJobCancelledError("synthetic cancellation")
    context = SimpleNamespace(raise_if_cancelled=cancelled, heartbeat=lambda **_: pytest.fail("cancelled heartbeat"))
    monkeypatch.setattr(media, "run_filesystem_media_list_local_job", lambda *a: pytest.fail("cancelled execution"))
    with pytest.raises(LocalJobCancelledError):
        local_handlers.run_filesystem_media_list(context, {"request": {}})


def test_resource_key_and_execution_still_belong_to_local_job():
    spec = get_local_job_spec("filesystem.media-list")
    assert spec.handler is local_handlers.run_filesystem_media_list
    assert spec.resource_key({"metadata": {"absolute_path": "C:/synthetic", "root": "test"}}) == "resource:filesystem-media-list:C:/synthetic"
    assert spec.resource_key({"metadata": {"root": "test"}}) == "resource:filesystem-media-list:test"
    assert spec.user_submittable is False


def test_http_submission_and_successful_snapshot_read(isolated_store, monkeypatch):
    calls = []
    def submit(**kwargs):
        calls.append(kwargs)
        return run_record(input_json=kwargs["payload"])
    monkeypatch.setattr(media, "submit_local_job", submit)
    monkeypatch.setattr(media, "get_local_job_run", lambda _: run_record("succeeded"))
    result_store.write_local_job_result_snapshot("abc123", {"media": [{"path": "done.png"}]})
    app = FastAPI(); app.include_router(api.router, prefix="/fs")
    with TestClient(app) as client:
        response = client.post("/fs/media/list/tasks", json={"root": "test", "layout_mode": "masonry", "limit": 9})
        assert response.status_code == 200 and response.json()["status"] == "queued"
        assert calls[0]["payload"]["request"]["limit"] == 9
        response = client.get("/fs/media/list/tasks/abc123")
        assert response.status_code == 200 and response.json()["status"] == "completed"
        assert response.json()["result"]["media"] == [{"path": "done.png"}]
        assert client.post("/fs/media/list/tasks", json={"layout_mode": "invalid"}).status_code == 422
        assert len(calls) == 1
        monkeypatch.setattr(media, "get_local_job_run", lambda _: None)
        assert client.get("/fs/media/list/tasks/unknown").status_code == 404
    assert api._serialize_filesystem_media_list_local_run is media.serialize_media_list_task


def test_import_does_not_load_http_or_start_workers(tmp_path):
    script = '''
import importlib.abc,sys,threading,subprocess
from unittest.mock import patch
class Guard(importlib.abc.MetaPathFinder):
 def find_spec(self,fullname,path=None,target=None):
  if fullname=='backend.api' or fullname.startswith('backend.api.'):raise AssertionError(fullname)
sys.meta_path.insert(0,Guard())
with patch.object(threading.Thread,'start',side_effect=AssertionError('thread')),patch.object(subprocess,'Popen',side_effect=AssertionError('process')):
 from backend.core.resources.filesystem_media import submit_media_list_task,get_media_list_task
 assert callable(submit_media_list_task) and callable(get_media_list_task)
'''
    result = subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "CODEYUN_DATA_DIR": str(tmp_path / "data"), "CODEYUN_MACHINE_STATE_DIR": str(tmp_path / "machine"),
             "CODEYUN_ENV": "test", "CODEYUN_LOAD_DOTENV": "0"}, capture_output=True, text=True, timeout=40,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert result.returncode == 0, result.stdout + result.stderr
