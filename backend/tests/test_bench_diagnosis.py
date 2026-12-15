"""Bench failure diagnosis, detached worker and retry guard tests."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path


def _write_log(path: Path, events: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(event, ensure_ascii=False) for event in events) + "\n",
        encoding="utf-8",
    )
    return path


def test_diagnose_classifies_quota_auth_and_upstream(tmp_path) -> None:
    from backend.standard.bench.diagnosis import diagnose_log

    quota = _write_log(tmp_path / "quota.log", [
        {"type": "error", "message": "Reconnecting... 1/5 (unexpected status 402 Payment Required: available credits)"},
        {"type": "turn.failed", "error": {"message": "unexpected status 402 Payment Required: This request's maximum cost exceeds your available credits. Add credits"}},
    ])
    result = diagnose_log(quota)
    assert result and result["kind"] == "quota"
    assert "额度不足" in result["notes"] and "402" in result["notes"]

    auth = _write_log(tmp_path / "auth.log", [
        {"type": "turn.failed", "error": {"message": "unexpected status 401 Unauthorized: this key is not enabled"}},
    ])
    result = diagnose_log(auth)
    assert result and result["kind"] == "auth"
    assert "认证失败" in result["notes"]

    upstream = _write_log(tmp_path / "upstream.log", [
        {"type": "error", "message": "Reconnecting... 3/5 (unexpected status 502 Bad Gateway: Upstream request failed)"},
    ])
    result = diagnose_log(upstream, interrupted=True)
    assert result and result["kind"] == "upstream"
    assert "502 Bad Gateway" in result["notes"]


def test_diagnose_ignores_reconnect_before_progress(tmp_path) -> None:
    from backend.standard.bench.diagnosis import diagnose_log

    log = _write_log(tmp_path / "interrupted.log", [
        {"type": "item.completed", "item": {"id": "i0", "type": "error", "message": "Falling back from WebSockets to HTTPS transport. request timed out"}},
        {"type": "item.completed", "item": {"id": "i1", "type": "command_execution", "status": "completed"}},
        {"type": "item.completed", "item": {"id": "i2", "type": "agent_message", "text": "working"}},
    ])
    assert diagnose_log(log, interrupted=True) is None


def test_finalize_harness_failure_uses_provider_reason(tmp_path) -> None:
    from backend.standard.bench import runner
    from backend.standard.bench.store import write_run_meta

    run_dir = tmp_path / "run"
    (run_dir / "logs").mkdir(parents=True)
    (run_dir / "output").mkdir()
    _write_log(run_dir / "logs" / "agent.log", [
        {"type": "turn.failed", "error": {"message": "Quota exceeded. Check your plan and billing details."}},
    ])
    meta = {"id": "run-1", "status": "running", "timeoutSeconds": 60}
    write_run_meta(run_dir, meta)
    runner.finalize_result(run_dir, meta, code=1, timed_out=False, duration_ms=1200)
    saved = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    assert saved["status"] == "failed"
    assert saved["failureKind"] == "quota"
    assert "额度不足" in saved["notes"]
    assert "check" not in saved


def test_worker_runs_harness_and_checker(tmp_path) -> None:
    from backend.standard.bench import runner
    from backend.standard.bench.store import write_run_meta

    run_dir = tmp_path / "worker-run"
    for name in ("logs", "output", "checks"):
        (run_dir / name).mkdir(parents=True)
    (run_dir / "output" / "index.html").write_text("<html>" + "x" * 3000 + "</html>", encoding="utf-8")
    check = run_dir / "checks" / "check_output.py"
    check.write_text(
        "import sys\nfrom pathlib import Path\n"
        "target = Path(sys.argv[1]) / 'index.html'\n"
        "sys.exit(0 if target.is_file() else 1)\n",
        encoding="utf-8",
    )
    write_run_meta(run_dir, {"id": "worker-run", "status": "running", "timeoutSeconds": 30})
    (run_dir / ".launch.json").write_text(json.dumps({
        "command": [sys.executable, "-c", "print('done')"],
        "checkPath": str(check),
        "timeoutSeconds": 30,
    }), encoding="utf-8")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    proc = runner._spawn_worker(run_dir, env)
    assert proc.wait(timeout=30) == 0
    saved = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    assert saved["status"] == "success"
    assert "failureKind" not in saved
    assert saved["workerPid"] and saved["pid"]
    assert "checkPassed=true" in (run_dir / "logs" / "finished.txt").read_text(encoding="utf-8")


def test_recent_quota_failure_blocks_identical_submission(tmp_path, monkeypatch) -> None:
    from backend.standard.bench import runner

    now = datetime.now().astimezone()
    (tmp_path / "old").mkdir()
    (tmp_path / "old" / "meta.json").write_text(json.dumps({
        "id": "old",
        "status": "failed",
        "harnessId": "codex",
        "resourceId": "openrouter",
        "model": "gpt-6.3-astra",
        "failureKind": "quota",
        "notes": "额度不足：402 Payment Required",
        "startedAt": (now - timedelta(minutes=1)).isoformat(),
        "durationMs": 1000,
    }), encoding="utf-8")
    monkeypatch.setattr(runner, "runs_root", lambda: tmp_path)
    agent = {"harness": "codex", "resource": "openrouter", "model": "gpt-6.3-astra"}
    message = runner._recent_fatal_failure(agent)
    assert message and "额度不足" in message and "不再重复提交" in message
    assert runner._recent_fatal_failure({**agent, "model": "other"}) is None
