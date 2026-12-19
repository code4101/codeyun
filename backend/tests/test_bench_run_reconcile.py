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


def test_finished_marker_recovers_failure_details_and_check(tmp_path, monkeypatch) -> None:
    from backend.standard.bench import store

    monkeypatch.setattr(store, "runs_root", lambda: tmp_path)
    run_dir = _write_run(tmp_path, "20261213-160000-cccccd", "running", 999999)
    (run_dir / "logs" / "finished.txt").write_text(
        "exit=1\ndurationMs=2200\ntimedOut=false\ncheckPassed=false\n"
        "failureKind=upstream\nnotes=上游或网络异常：API Error: Connection dropped (ECONNRESET)\n"
        "attempts=3\nretryCount=2\ncheck={\"passed\":false,\"output\":\"missing index.html\"}\n",
        encoding="utf-8",
    )

    rows = store.list_runtime_runs()

    assert rows[0]["status"] == "failed"
    assert rows[0]["failureKind"] == "upstream"
    assert "Connection dropped" in rows[0]["notes"]
    assert rows[0]["attempts"] == 3
    assert rows[0]["retryCount"] == 2
    assert rows[0]["check"] == {"passed": False, "output": "missing index.html"}
    saved = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    assert saved["failureKind"] == "upstream"
    assert saved["check"]["passed"] is False


def test_legacy_misclassified_failures_are_normalized(tmp_path, monkeypatch) -> None:
    from backend.standard.bench import store

    monkeypatch.setattr(store, "runs_root", lambda: tmp_path)
    first = _write_run(
        tmp_path, "20261213-165000-aaaaaa", "failed", 999999,
        notes="Harness 异常：API Error: Request rejected (429) · OpenCode Go usage limit reached "
              "(weekly, resets in 5d 5h)",
        extra={"failureKind": "harness"},
    )
    second = _write_run(
        tmp_path, "20261213-165001-bbbbbb", "failed", 999999,
        notes="认证失败：API Error: 502 Upstream access forbidden, please contact administrator.",
        extra={"failureKind": "auth"},
    )
    third = _write_run(
        tmp_path, "20261213-165002-cccccc", "failed", 999999,
        notes="Harness 异常：API Error: Connection dropped (ECONNRESET)",
        extra={"failureKind": "harness"},
    )

    rows = {row["id"]: row for row in store.list_runtime_runs()}

    assert rows[first.name]["failureKind"] == "quota"
    assert "额度不足" in rows[first.name]["notes"]
    assert rows[second.name]["failureKind"] == "upstream"
    assert "上游或网络异常" in rows[second.name]["notes"]
    assert rows[third.name]["failureKind"] == "upstream"
    assert "上游或网络异常" in rows[third.name]["notes"]
    saved = json.loads((third / "meta.json").read_text(encoding="utf-8"))
    assert saved["failureKind"] == "upstream"


def test_generic_harness_failure_is_rediagnosed_from_max_turns_result(tmp_path, monkeypatch) -> None:
    from backend.standard.bench import store

    monkeypatch.setattr(store, "runs_root", lambda: tmp_path)
    run_dir = _write_run(
        tmp_path, "20261219-144826-e78c82", "failed", 999999,
        notes="Harness 未正常结束（退出码 1）。",
        log_text=json.dumps({
            "type": "result", "is_error": True, "subtype": "error_max_turns",
            "result": None, "num_turns": 101,
        }) + "\n",
        extra={"failureKind": "harness"},
    )

    rows = store.list_runtime_runs()

    assert rows[0]["failureKind"] == "budget"
    assert "轮次上限" in rows[0]["notes"]
    saved = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    assert saved["failureKind"] == "budget"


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


def test_generic_interrupted_failure_without_terminal_error_gets_kind(tmp_path, monkeypatch) -> None:
    from backend.standard.bench import store

    monkeypatch.setattr(store, "runs_root", lambda: tmp_path)
    run_dir = _write_run(
        tmp_path, "20261213-164600-eeeeef", "failed", 999999,
        notes="运行中断：Harness 进程已退出，未完成收尾。",
        log_text="{\"type\":\"item.completed\",\"item\":{\"type\":\"agent_message\",\"text\":\"working\"}}\n",
    )

    rows = store.list_runtime_runs()

    assert rows[0]["failureKind"] == "interrupted"
    saved = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    assert saved["failureKind"] == "interrupted"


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
