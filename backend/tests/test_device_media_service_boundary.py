"""Device media application tests use synthetic scans, remote responses and state."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.core.devices import media_service as service
from backend.models import User, UserDevice


class Context:
    run_id = "synthetic-run"

    def __init__(self):
        self.progress = []
        self.cancel_checks = 0

    def heartbeat(self, **kwargs):
        self.progress.append(kwargs)

    def raise_if_cancelled(self):
        self.cancel_checks += 1


@pytest.fixture
def dependencies(monkeypatch):
    user = User(id=7, username="synthetic", hashed_password="unused")
    entry = UserDevice(entry_id="synthetic-entry", user_id=7, device_id="synthetic-device",
                       mode="local", token="synthetic-secret", server_url="https://synthetic.invalid")
    rows = {(User, 7): user, (UserDevice, entry.entry_id): entry}
    snapshots, indexed, scans, requests = {}, [], [], []
    result = {"media": [{"path": "image.jpg", "absolute_path": "synthetic/image.jpg",
                          "size": 5, "kind": "image"}], "snapshot_id": "listing-snapshot"}

    class Session:
        def __init__(self, engine=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def get(self, model, key):
            return rows.get((model, key))

    def scan(root, path, **kwargs):
        scans.append((root, path, kwargs))
        kwargs["progress_callback"]({"stage": "scan", "message": "synthetic scan",
                                      "progress_current": 1, "progress_total": 1})
        return result

    monkeypatch.setattr(service, "Session", Session)
    monkeypatch.setattr(service, "list_media_entries", scan)
    monkeypatch.setattr(service, "upsert_device_file_metadata_batch",
                        lambda session, device_id, values: indexed.append((device_id, values)))
    monkeypatch.setattr(service, "write_local_job_result_snapshot", lambda key, value: snapshots.__setitem__(key, value))
    monkeypatch.setattr(service, "read_local_job_result_snapshot", snapshots.get)
    monkeypatch.setattr(service.time, "sleep", lambda seconds: None)
    return SimpleNamespace(user=user, entry=entry, Session=Session, rows=rows, result=result,
                          snapshots=snapshots, indexed=indexed, scans=scans, requests=requests)


def payload(**overrides):
    return {"entry_id": "synthetic-entry", "user_id": 7,
            "request": {"root": "pictures", "recursive": True, "scan_limit": 50}, **overrides}


def test_dispatcher_scans_indexes_and_snapshots_with_original_contract(dependencies):
    from backend.core.jobs.local_handlers import run_device_media_list

    deps, context = dependencies, Context()
    result = run_device_media_list(context, payload())
    assert result == {"result_snapshot_id": context.run_id, "media_count": 1,
                      "snapshot_id": "listing-snapshot"}
    assert context.cancel_checks == 1
    assert context.progress[-1]["stage"] == "scan"
    assert deps.scans[0][0:2] == ("pictures", "")
    assert deps.scans[0][2]["scan_limit"] == 50
    assert deps.snapshots[context.run_id] is deps.result
    assert deps.indexed[0][0] == deps.entry.device_id
    assert deps.indexed[0][1][0].absolute_path == "synthetic/image.jpg"


def test_remote_task_progress_completion_and_single_submission(dependencies, monkeypatch):
    from backend.core.jobs.local_handlers import run_device_media_list

    deps, context = dependencies, Context()
    deps.entry.mode = "remote"
    responses = iter([
        ({"task_id": "remote-task"}, None),
        ({"running": True, "updated_at": 1, "stage": "remote-scan", "progress_current": 1}, None),
        ({"running": False, "updated_at": 2, "status": "completed", "result": deps.result}, None),
    ])

    def request(base, headers, method, path, **kwargs):
        assert base == "https://synthetic.invalid"
        assert headers["Authorization"] == "Bearer synthetic-secret"
        deps.requests.append((method, path, kwargs))
        return next(responses)

    monkeypatch.setattr(service, "_request_remote_json_direct", request)
    assert run_device_media_list(context, payload())["media_count"] == 1
    assert [x[0] for x in deps.requests] == ["POST", "GET", "GET"]
    assert context.progress[-1]["metadata"]["remote_task_id"] == "remote-task"
    assert len(deps.indexed) == 1
    assert not deps.scans


def test_remote_404_uses_legacy_sync_fallback(dependencies, monkeypatch):
    deps = dependencies
    deps.entry.mode = "remote"

    def request(base, headers, method, path, **kwargs):
        deps.requests.append((path, kwargs))
        if path.endswith("/tasks"):
            return {}, SimpleNamespace(status_code=404)
        return deps.result, None

    monkeypatch.setattr(service, "_request_remote_json_direct", request)
    context = Context()
    assert service.run_device_media_list_local_job(context, payload())["media_count"] == 1
    assert [p for p, _ in deps.requests] == ["/fs/media/list/tasks", "/fs/media/list"]
    assert deps.requests[1][1]["timeout"] == service.REMOTE_MEDIA_LIST_TIMEOUT_SECONDS
    assert context.progress[-1]["stage"] == "remote-sync"


def test_remote_failure_does_not_publish_result_and_later_call_works(dependencies, monkeypatch):
    deps = dependencies
    deps.entry.mode = "remote"
    responses = iter([({"task_id": "failed"}, None),
                      ({"running": False, "status": "failed", "error": "synthetic failure",
                        "error_status_code": 409}, None)])
    monkeypatch.setattr(service, "_request_remote_json_direct", lambda *args, **kwargs: next(responses))
    with pytest.raises(HTTPException) as caught:
        service.run_device_media_list_local_job(Context(), payload())
    assert caught.value.status_code == 409
    assert caught.value.detail == "synthetic failure"
    assert not deps.snapshots and not deps.indexed
    deps.entry.mode = "local"
    assert service.run_device_media_list_local_job(Context(), payload())["media_count"] == 1


@pytest.mark.parametrize("change,status", [("other-user", 404), ("inactive", 400), ("missing-user", 404)])
def test_worker_checks_user_and_active_entry_before_work(dependencies, change, status):
    deps = dependencies
    if change == "other-user":
        deps.entry.user_id = 8
    elif change == "inactive":
        deps.entry.is_active = False
    else:
        deps.rows.pop((User, 7))
    with pytest.raises(HTTPException) as caught:
        service.run_device_media_list_local_job(Context(), payload())
    assert caught.value.status_code == status
    assert not deps.scans and not deps.snapshots


def test_submission_and_projection_keep_credentials_out_of_queue(dependencies, monkeypatch):
    deps, submitted = dependencies, []
    run = SimpleNamespace(id="synthetic-run", job_type="device.media-list", status="queued", user_id=7,
                          input_json=payload(metadata={"kind": "synthetic"}), queued_at=1, finished_at=None)
    monkeypatch.setattr(service, "submit_local_job", lambda **kwargs: submitted.append(kwargs) or run)
    monkeypatch.setattr(service, "serialize_local_job_run", lambda row: {"stage": row.status})
    monkeypatch.setattr(service, "get_local_job_run", lambda task_id: run)
    req = service.MediaListRequest(root="pictures", recursive=True)
    result = service.start_media_list_for_entry_task(deps.entry.entry_id, req,
                                                    session=deps.Session(), current_user=deps.user)
    assert result["status"] == "queued" and result["running"] is True
    assert len(submitted) == 1
    assert submitted[0]["job_type"] == "device.media-list"
    assert submitted[0]["resource_key"] == service.device_media_list_resource_key(submitted[0]["payload"])
    assert "synthetic-secret" not in str(submitted)
    run.status, run.finished_at = "succeeded", 3
    deps.snapshots[run.id] = deps.result
    result = service.get_media_list_for_entry_task(deps.entry.entry_id, run.id,
                                                  session=deps.Session(), current_user=deps.user)
    assert result["status"] == "completed" and result["running"] is False
    assert result["elapsed_ms"] == 2000 and result["result"] is deps.result
    run.user_id = 8
    with pytest.raises(HTTPException) as caught:
        service.get_media_list_for_entry_task(deps.entry.entry_id, run.id,
                                              session=deps.Session(), current_user=deps.user)
    assert caught.value.status_code == 404


def test_legacy_exports_share_core_owners():
    from backend.api.routes.devices import device_entries as api
    from backend.core.devices import access, files, http_proxy
    from backend.core.resources import filesystem_contracts

    for name in ("_index_device_media_payload", "_media_task_progress_callback", "_run_local_media_list_task",
                 "_run_remote_media_list_task", "_run_remote_media_list_sync_task",
                 "run_device_media_list_local_job", "_serialize_device_media_list_local_run"):
        assert getattr(api, name) is getattr(service, name)
    assert api._get_entry_or_404 is access.get_entry_or_404
    assert api._resolve_device_file_identity is files.resolve_device_file_identity
    assert api._filesystem_payload is filesystem_contracts.filesystem_payload
    assert api._request_remote_json_direct is http_proxy.request_remote_json_direct


def test_core_import_and_dispatch_do_not_load_http_or_start_services(tmp_path):
    code = '''
import importlib.abc, subprocess, sys, threading
from unittest.mock import patch
class NoHttp(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'backend.api' or fullname.startswith('backend.api.'):
            raise AssertionError('Imported HTTP: ' + fullname)
sys.meta_path.insert(0, NoHttp())
with patch.object(threading.Thread, 'start', side_effect=AssertionError('Started thread')), patch.object(subprocess, 'Popen', side_effect=AssertionError('Started process')):
    from backend.core.devices import media_service as service
    from backend.core.jobs.local_handlers import run_device_media_list
    class Context:
        def raise_if_cancelled(self): pass
        def heartbeat(self, **kwargs): pass
    service.run_device_media_list_local_job = lambda context, payload: payload
    assert run_device_media_list(Context(), {'synthetic': True}) == {'synthetic': True}
'''
    result = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[2],
                            env={**os.environ, "CODEYUN_ENV": "test", "CODEYUN_LOAD_DOTENV": "0",
                                 "CODEYUN_DATA_DIR": str(tmp_path / "data"),
                                 "CODEYUN_MACHINE_STATE_DIR": str(tmp_path / "machine"),
                                 "KQ_DATABASE_PATH": str(tmp_path / "attendance.sqlite3")},
                            capture_output=True, text=True, timeout=40,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert result.returncode == 0, result.stdout + result.stderr
