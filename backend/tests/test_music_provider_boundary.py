"""Music's HTTP adapter and Local Job dispatcher share one application owner."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest


class MusicContext:
    task_id = "test-music-task"

    def __init__(self):
        self.heartbeats = []
        self.cancel_checks = 0

    def raise_if_cancelled(self):
        self.cancel_checks += 1

    def heartbeat(self, **kwargs):
        self.heartbeats.append(kwargs)


@pytest.fixture
def music_store(tmp_path, monkeypatch):
    from backend.core.music import service

    monkeypatch.setattr(service, "_storage_root", lambda: tmp_path)
    # Runtime projection must not consult the real Local Job database.
    monkeypatch.setattr(service, "get_local_job_run", lambda task_id: None)

    def unexpected_engine(*args, **kwargs):
        pytest.fail("Test reached a real music engine")

    for name in ("_run_demucs", "_run_audio_separator_6s", "_run_humming_transcription"):
        monkeypatch.setattr(service, name, unexpected_engine)
    return service


def _stored_job(service, job_id, *, engine="demucs"):
    original = service._job_dir(job_id) / "original.wav"
    original.write_bytes(b"test audio; never passed to a real engine")
    service._upsert_job({
        "job_id": job_id,
        "filename": f"{job_id}.wav",
        "engine": engine,
        "status": "queued",
        "created_at": time.time(),
        "updated_at": time.time(),
    })
    return original


@pytest.mark.parametrize("operation,engine,engine_function", [
    ("separate", "demucs", "_run_demucs"),
    ("separate", "audio_separator_6s", "_run_audio_separator_6s"),
    ("humming", "basic_pitch_humming", "_run_humming_transcription"),
])
def test_dispatcher_executes_core_and_http_observes_same_index(
    operation, engine, engine_function, music_store, monkeypatch,
):
    from backend.api.routes.music import music_tools
    from backend.core.jobs.local_handlers import run_music_process

    service = music_store
    original = _stored_job(service, "one", engine=engine)
    context = MusicContext()
    calls = []

    def fake_engine(job_id, input_path, *args, **kwargs):
        calls.append((job_id, input_path, args, kwargs))
        running = service.get_music_job(job_id)
        assert running["status"] == "running"
        assert running["task_id"] == context.task_id
        assert input_path == original
        service._update_indexed_job(job_id, {"status": "completed"})
        return {"job_id": job_id, "engine": engine}

    monkeypatch.setattr(service, engine_function, fake_engine)
    result = run_music_process(context, {"operation": operation, "engine": engine, "job_id": "one"})
    assert result == {"job_id": "one", "engine": engine}
    assert len(calls) == 1
    assert calls[0][2][-1] is context
    if operation == "humming":
        assert calls[0][3] == {"tempo_bpm": 96.0, "beats_per_bar": 4}
    assert context.cancel_checks == 1
    assert context.heartbeats[0]["stage"] == "music"
    assert music_tools.get_music_job("one")["status"] == "completed"
    music_tools.update_music_job("one", music_tools.MusicJobUpdate(filename="renamed.wav"))
    assert service.get_music_job("one")["filename"] == "renamed.wav"
    assert len(json.loads(service._index_path().read_text(encoding="utf-8"))["jobs"]) == 1


@pytest.mark.parametrize("cancelled", [False, True], ids=["failed", "cancelled"])
def test_dispatcher_persists_terminal_error_and_next_job_remains_usable(
    cancelled, music_store, monkeypatch,
):
    from backend.core.jobs.local_handlers import run_music_process
    from backend.core.jobs.local_runtime import LocalJobCancelledError

    service = music_store
    _stored_job(service, "broken")
    error = LocalJobCancelledError("cancelled by test") if cancelled else RuntimeError("engine failed")
    context = MusicContext()

    def failing_engine(*args, **kwargs):
        raise error

    monkeypatch.setattr(service, "_run_demucs", failing_engine)
    with pytest.raises(type(error)) as caught:
        run_music_process(context, {"operation": "separate", "job_id": "broken"})
    assert caught.value is error
    failed = service.get_music_job("broken")
    assert failed["status"] == ("cancelled" if cancelled else "failed")
    assert failed["task_id"] == context.task_id

    _stored_job(service, "next")

    def successful_engine(job_id, input_path, context):
        service._update_indexed_job(job_id, {"status": "completed"})
        return {"job_id": job_id}

    monkeypatch.setattr(service, "_run_demucs", successful_engine)
    assert run_music_process(context, {"operation": "separate", "job_id": "next"}) == {"job_id": "next"}
    statuses = {job["job_id"]: job["status"] for job in service.list_music_jobs()["jobs"]}
    assert statuses == {"broken": failed["status"], "next": "completed"}


def test_legacy_exports_and_fresh_adapter_share_core_owner(music_store, monkeypatch):
    from backend.api.routes.music import music_tools
    from backend.core.music import contracts

    spec = importlib.util.spec_from_file_location("music_adapter_boundary_test", music_tools.__file__)
    adapter = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, adapter)
    spec.loader.exec_module(adapter)
    for module in (music_tools, adapter):
        assert module._index_lock is music_store._index_lock
        assert module._upsert_job is music_store._upsert_job
        assert module.run_music_local_job_payload is music_store.run_music_local_job_payload
        assert module.MusicJobUpdate is contracts.MusicJobUpdate
        assert module.MusicTaskContext is contracts.MusicTaskContext
    assert adapter.router is not music_tools.router
    _stored_job(music_store, "shared")
    adapter.update_music_job("shared", contracts.MusicJobUpdate(filename="shared-name.wav"))
    assert music_tools.get_music_job("shared")["filename"] == "shared-name.wav"


def test_core_and_dispatcher_import_without_http_or_background_start(tmp_path):
    script = '''
import importlib.abc, sys, threading, subprocess
from unittest.mock import patch

class BoundaryGuard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "backend.api" or fullname.startswith("backend.api."):
            raise AssertionError("Core imported an HTTP adapter: " + fullname)

sys.meta_path.insert(0, BoundaryGuard())
before = {thread.ident for thread in threading.enumerate()}
with patch.object(threading.Thread, "start", side_effect=AssertionError("Import started a thread")), \
     patch.object(subprocess, "Popen", side_effect=AssertionError("Import started a process")):
    from backend.core.music import service
    from backend.core.jobs.local_handlers import run_music_process
    class Context:
        task_id = "import-test"
        def raise_if_cancelled(self): pass
        def heartbeat(self, **kwargs): pass
    seen = []
    service.run_music_local_job_payload = lambda context, payload: seen.append(payload) or {"ok": True}
    assert run_music_process(Context(), {"job_id": "fake"}) == {"ok": True}
    assert seen == [{"job_id": "fake"}]
assert {thread.ident for thread in threading.enumerate()} == before
assert not any(name == "backend.api" or name.startswith("backend.api.") for name in sys.modules)
'''
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parents[2],
        env={
            **os.environ,
            "CODEYUN_ENV": "test", "CODEYUN_LOAD_DOTENV": "0",
            "CODEYUN_DATA_DIR": str(tmp_path / "data"),
            "CODEYUN_MACHINE_STATE_DIR": str(tmp_path / "machine"),
            "KQ_DATABASE_PATH": str(tmp_path / "attendance.sqlite3"),
            "KQ_RESOURCE_CACHE_ROOT": str(tmp_path / "resources"),
        },
        capture_output=True, text=True, timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert result.returncode == 0, result.stdout + result.stderr
