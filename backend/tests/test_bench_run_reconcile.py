"""Bench run list closes runs whose finalizer died with the backend."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path


def _write_run(root: Path, run_id: str, status: str, pid: int, *, notes: str = "",
               log_text: str = "", extra: dict | None = None) -> Path:
    run_dir = root / run_id
    (run_dir / "logs").mkdir(parents=True)
    (run_dir / "logs" / "agent.log").write_text(log_text, encoding="utf-8")
    payload = {
        "id": run_id,
        "status": status,
        "pid": pid,
        "startedAt": "2026-12-13T16:00:00+08:00",
        "timeoutSeconds": 3600,
    }
    if notes:
        payload["notes"] = notes
    if extra:
        payload.update(extra)
    (run_dir / "meta.json").write_text(json.dumps(payload), encoding="utf-8")
    return run_dir


def _age(path: Path, seconds: int) -> None:
    stamp = time.time() - seconds
    os.utime(path, (stamp, stamp))


def test_stale_running_run_is_closed_as_interrupted(tmp_path, monkeypatch) -> None:
    from backend.standard.bench import store

    monkeypatch.setattr(store, "runs_root", lambda: tmp_path)
    run_dir = _write_run(tmp_path, "20261213-160000-aaaaaa", "running", 999999)
    _age(run_dir / "logs" / "agent.log", 600)
    _age(run_dir / "meta.json", 600)

    rows = store.list_runtime_runs()

    assert rows[0]["status"] == "failed"
    assert "中断" in rows[0]["notes"]
    assert rows[0]["outputUrl"] == ""
    assert json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))["status"] == "failed"


def test_fresh_running_run_is_left_alone(tmp_path, monkeypatch) -> None:
    from backend.standard.bench import store

    monkeypatch.setattr(store, "runs_root", lambda: tmp_path)
    _write_run(tmp_path, "20261213-160000-bbbbbb", "running", 999999)

    rows = store.list_runtime_runs()

    assert rows[0]["status"] == "running"


def test_finished_marker_recovers_final_result(tmp_path, monkeypatch) -> None:
    from backend.standard.bench import store

    monkeypatch.setattr(store, "runs_root", lambda: tmp_path)
    run_dir = _write_run(tmp_path, "20261213-160000-cccccc", "running", 999999)
    (run_dir / "logs" / "finished.txt").write_text(
        "exit=0\ndurationMs=1234\ntimedOut=false\ncheckPassed=true\n", encoding="utf-8")

    rows = store.list_runtime_runs()

    assert rows[0]["status"] == "success"
    assert rows[0]["durationMs"] == 1234
    assert rows[0]["outputUrl"].endswith("/output/index.html")


def test_legacy_generic_failure_backfills_provider_reason(tmp_path, monkeypatch) -> None:
    from backend.standard.bench import store

    monkeypatch.setattr(store, "runs_root", lambda: tmp_path)
    run_dir = _write_run(
        tmp_path, "20261213-164500-dddddd", "failed", 999999,
        notes="Harness 未正常结束。",
        log_text=json.dumps({
            "type": "turn.failed",
            "error": {"message": "unexpected status 402 Payment Required: available credits"},
        }) + "\n",
    )

    rows = store.list_runtime_runs()

    assert rows[0]["failureKind"] == "quota"
    assert "额度不足" in rows[0]["notes"]
    saved = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    assert saved["failureKind"] == "quota"


def test_interrupted_run_uses_terminal_provider_error(tmp_path, monkeypatch) -> None:
    from backend.standard.bench import store

    monkeypatch.setattr(store, "runs_root", lambda: tmp_path)
    run_dir = _write_run(
        tmp_path, "20261213-164800-eeeeee", "running", 999999,
        log_text=json.dumps({
            "type": "error",
            "message": "Reconnecting... 4/5 (unexpected status 502 Bad Gateway: Upstream request failed)",
        }) + "\n",
    )
    _age(run_dir / "logs" / "agent.log", 600)
    _age(run_dir / "meta.json", 600)

    rows = store.list_runtime_runs()

    assert rows[0]["failureKind"] == "upstream"
    assert "502 Bad Gateway" in rows[0]["notes"]


def test_live_worker_pid_keeps_run_open(tmp_path, monkeypatch) -> None:
    from backend.standard.bench import store

    monkeypatch.setattr(store, "runs_root", lambda: tmp_path)
    run_dir = _write_run(
        tmp_path, "20261213-164900-ffffff", "running", 999999,
        extra={"workerPid": os.getpid()},
    )
    _age(run_dir / "logs" / "agent.log", 600)
    _age(run_dir / "meta.json", 600)

    rows = store.list_runtime_runs()

    assert rows[0]["status"] == "running"
