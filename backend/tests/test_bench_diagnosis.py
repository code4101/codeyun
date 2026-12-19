"""Bench failure diagnosis, detached worker and retry guard tests."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest


def _write_log(path: Path, events: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(event, ensure_ascii=False) for event in events) + "\n",
        encoding="utf-8",
    )
    return path


def test_diagnose_classifies_quota_auth_and_upstream(tmp_path) -> None:
    from backend.standard.bench.diagnosis import classify_failure, diagnose_log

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

    assert classify_failure(
        "API Error: Request rejected (429) · OpenCode Go usage limit reached (weekly, resets in 5d 5h)"
    ) == "quota"
    assert classify_failure("API Error: 502 Upstream access forbidden") == "upstream"
    assert classify_failure("API Error: Connection dropped (ECONNRESET)") == "upstream"
    assert classify_failure("API Error: Connection dropped (ECONNRESET) id=129429") == "upstream"
    assert classify_failure("API Error: socket hang up") == "upstream"
    assert classify_failure("API Error: 503 Service Unavailable") == "upstream"
    assert classify_failure("API Error: 401 Unauthorized") == "auth"
    assert classify_failure("Exceeded maximum budget for this run") == "budget"
    assert classify_failure("达到最大轮次上限（101 轮）") == "budget"

    reset = _write_log(tmp_path / "reset.log", [
        {"type": "assistant", "message": {"content": [
            {"type": "text", "text": "API Error: Connection dropped (ECONNRESET)"},
        ]}},
        {"type": "result", "is_error": True, "result": "API Error: Connection dropped (ECONNRESET)"},
    ])
    result = diagnose_log(reset)
    assert result and result["kind"] == "upstream"

    max_turns = _write_log(tmp_path / "max-turns.log", [
        {"type": "result", "is_error": True, "subtype": "error_max_turns",
         "result": None, "num_turns": 101},
    ])
    result = diagnose_log(max_turns)
    assert result and result["kind"] == "budget"
    assert "轮次上限" in result["notes"] and "101" in result["notes"]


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


def test_finalize_max_turns_with_passing_output_is_success(tmp_path) -> None:
    from backend.standard.bench import runner
    from backend.standard.bench.store import write_run_meta

    run_dir = tmp_path / "max-turns-pass"
    (run_dir / "logs").mkdir(parents=True)
    (run_dir / "output").mkdir()
    (run_dir / "output" / "index.html").write_text("<html>" + "x" * 3000 + "</html>", encoding="utf-8")
    check = run_dir / "checks" / "check_output.py"
    check.parent.mkdir(parents=True)
    check.write_text(
        "import sys\nfrom pathlib import Path\n"
        "target = Path(sys.argv[1]) / 'index.html'\n"
        "sys.exit(0 if target.is_file() else 1)\n",
        encoding="utf-8",
    )
    _write_log(run_dir / "logs" / "agent.log", [
        {"type": "result", "is_error": True, "subtype": "error_max_turns",
         "result": None, "num_turns": 101},
    ])
    meta = {"id": "max-turns-pass", "status": "running", "timeoutSeconds": 60}
    write_run_meta(run_dir, meta)
    runner.finalize_result(
        run_dir, meta, code=1, timed_out=False, duration_ms=1200, check_path=check,
    )
    saved = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    assert saved["status"] == "success"
    assert "failureKind" not in saved
    assert saved["check"]["passed"] is True
    assert saved["outputUrl"].endswith("/output/index.html")
    assert "结构检查" in saved["notes"] and "轮次上限" in saved["notes"]
    finished = (run_dir / "logs" / "finished.txt").read_text(encoding="utf-8")
    assert "checkPassed=true" in finished
    assert "failureKind=\n" in finished


def test_finalize_provider_failure_stays_failed_even_if_output_exists(tmp_path) -> None:
    from backend.standard.bench import runner
    from backend.standard.bench.store import write_run_meta

    run_dir = tmp_path / "quota-output"
    (run_dir / "logs").mkdir(parents=True)
    (run_dir / "output").mkdir()
    (run_dir / "output" / "index.html").write_text("<html>" + "x" * 3000 + "</html>", encoding="utf-8")
    check = run_dir / "checks" / "check_output.py"
    check.parent.mkdir(parents=True)
    check.write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
    _write_log(run_dir / "logs" / "agent.log", [
        {"type": "result", "is_error": True,
         "result": "API Error: Request rejected (429) · OpenCode Go usage limit reached"},
    ])
    meta = {"id": "quota-output", "status": "running", "timeoutSeconds": 60}
    write_run_meta(run_dir, meta)
    runner.finalize_result(
        run_dir, meta, code=1, timed_out=False, duration_ms=1200, check_path=check,
    )
    saved = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    assert saved["status"] == "failed"
    assert saved["failureKind"] == "quota"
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


def test_recent_quota_failure_respects_provider_reset_window(tmp_path, monkeypatch) -> None:
    from backend.standard.bench import runner

    now = datetime.now().astimezone()
    (tmp_path / "quota").mkdir()
    (tmp_path / "quota" / "meta.json").write_text(json.dumps({
        "id": "quota",
        "status": "failed",
        "harnessId": "claude-code",
        "resourceId": "custom-opencode-go-go2",
        "model": "gemini-4-argon",
        "failureKind": "harness",
        "notes": "Harness 异常：API Error: Request rejected (429) · OpenCode Go usage limit reached "
                 "(weekly, resets in 5d 5h)",
        "startedAt": (now - timedelta(minutes=10)).isoformat(),
        "durationMs": 1000,
    }), encoding="utf-8")
    monkeypatch.setattr(runner, "runs_root", lambda: tmp_path)
    agent = {"harness": "claude-code", "resource": "custom-opencode-go-go2", "model": "gemini-4-argon"}
    message = runner._recent_fatal_failure(agent)
    assert message and "额度不足" in message and "不再重复提交" in message


def test_claude_invocation_has_turn_and_cost_budget() -> None:
    from backend.standard.bench import runner

    args = runner._invocation("claude-code", "high", "prompt")
    assert args[args.index("--max-turns") + 1] == str(runner.DEFAULT_MAX_TURNS)
    assert args[args.index("--max-budget-usd") + 1] == f"{runner.DEFAULT_MAX_BUDGET_USD:.2f}"
    custom = runner._invocation("claude-code", "", "prompt", max_turns=5, max_budget_usd=0.25)
    assert custom[custom.index("--max-turns") + 1] == "5"
    assert custom[custom.index("--max-budget-usd") + 1] == "0.25"


def test_run_limit_prefers_explicit_override_then_task_then_default() -> None:
    from backend.standard.bench import runner

    assert runner._run_limit({}, "maxTurns", None, runner._positive_int, 24) == 24
    assert runner._run_limit({}, "maxTurns", 40, runner._positive_int, 24) == 40
    assert runner._run_limit({"maxTurns": 80}, "maxTurns", 40, runner._positive_int, 24) == 80
    assert runner._run_limit({"maxBudgetUsd": 0}, "maxBudgetUsd", 1.5, runner._positive_float, 1.0) == 0


def test_budget_monitor_counts_unique_turns_and_skips_oversized_lines() -> None:
    from backend.standard.bench.worker import _BudgetMonitor

    monitor = _BudgetMonitor(max_turns=2, max_budget_usd=1.0, max_total_tokens=100000)
    first = {"type": "assistant", "message": {"id": "m1", "usage": {"input_tokens": 10, "output_tokens": 2}}}
    monitor.feed((json.dumps(first) + "\n").encode("utf-8"))
    monitor.feed((json.dumps({**first, "message": {"id": "m1", "content": []}}) + "\n").encode("utf-8"))
    assert monitor.turns == 1 and monitor.check() == ""
    monitor.feed((json.dumps({"type": "assistant", "message": {"id": "m2"}}) + "\n").encode("utf-8"))
    assert monitor.turns == 2 and monitor.check() == ""
    monitor.feed(b'{"type":"assistant","message":{"id":"huge","content":"' + b"x" * (600 * 1024) + b'"}}\n')
    assert monitor.check() == ""
    monitor.feed((json.dumps({"type": "assistant", "message": {"id": "m3"}}) + "\n").encode("utf-8"))
    assert "轮上限" in monitor.check()

    cost = _BudgetMonitor(max_budget_usd=1.0)
    cost.feed((json.dumps({"type": "result", "total_cost_usd": 1.25}) + "\n").encode("utf-8"))
    assert "费用" in cost.check()


def test_finalize_budget_failure_marks_budget_kind(tmp_path) -> None:
    from backend.standard.bench import runner
    from backend.standard.bench.store import write_run_meta

    run_dir = tmp_path / "budget-run"
    (run_dir / "logs").mkdir(parents=True)
    write_run_meta(run_dir, {"id": "budget-run", "status": "running"})
    meta = {"id": "budget-run", "status": "running"}
    runner.finalize_result(
        run_dir, meta, code=-1, timed_out=False, duration_ms=500,
        budget_exceeded="已运行 25 轮，超过 24 轮上限",
    )
    saved = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    assert saved["status"] == "failed"
    assert saved["failureKind"] == "budget"
    assert "预算已用尽" in saved["notes"]


def test_worker_stops_harness_at_turn_budget(tmp_path) -> None:
    from backend.standard.bench import runner
    from backend.standard.bench.store import write_run_meta

    run_dir = tmp_path / "budget-worker"
    (run_dir / "logs").mkdir(parents=True)
    (run_dir / "output").mkdir()
    script = (
        "import json, time\n"
        "for index in range(8):\n"
        "    print(json.dumps({'type': 'assistant', 'message': {'id': str(index)}}), flush=True)\n"
        "time.sleep(30)\n"
    )
    write_run_meta(run_dir, {
        "id": "budget-worker", "status": "running", "timeoutSeconds": 30,
        "maxTurns": 3, "maxBudgetUsd": 1.0, "maxTotalTokens": 100000,
    })
    (run_dir / ".launch.json").write_text(json.dumps({
        "command": [sys.executable, "-u", "-c", script],
        "timeoutSeconds": 30,
    }), encoding="utf-8")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    proc = runner._spawn_worker(run_dir, env)
    assert proc.wait(timeout=30) == 0
    saved = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    assert saved["status"] == "failed"
    assert saved["failureKind"] == "budget"
    assert "轮上限" in saved["notes"]
    assert saved["budgetUsage"]["turns"] > 3


def test_worker_retries_transient_upstream_failure(tmp_path) -> None:
    from backend.standard.bench import runner
    from backend.standard.bench.store import write_run_meta

    run_dir = tmp_path / "retry-worker"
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
    counter = run_dir / "attempts.txt"
    script = (
        "import json, pathlib, sys\n"
        f"counter = pathlib.Path({str(counter)!r})\n"
        "count = int(counter.read_text(encoding='utf-8')) if counter.exists() else 0\n"
        "count += 1\n"
        "counter.write_text(str(count), encoding='utf-8')\n"
        "if count == 1:\n"
        "    print(json.dumps({'type': 'result', 'is_error': True, "
        "'result': 'API Error: Connection dropped (ECONNRESET)'}), flush=True)\n"
        "    sys.exit(1)\n"
        "print(json.dumps({'type': 'result', 'is_error': False, 'result': 'ok'}), flush=True)\n"
    )
    write_run_meta(run_dir, {"id": "retry-worker", "status": "running", "timeoutSeconds": 30})
    (run_dir / ".launch.json").write_text(json.dumps({
        "command": [sys.executable, "-u", "-c", script],
        "checkPath": str(check),
        "timeoutSeconds": 30,
    }), encoding="utf-8")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    proc = runner._spawn_worker(run_dir, env)
    assert proc.wait(timeout=30) == 0

    saved = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    assert saved["status"] == "success"
    assert saved["attempts"] == 2
    assert saved["retryCount"] == 1
    assert counter.read_text(encoding="utf-8") == "2"
    finished = (run_dir / "logs" / "finished.txt").read_text(encoding="utf-8")
    assert "checkPassed=true" in finished
    assert "retryCount=1" in finished
    assert "自动重试 1 次" in saved["notes"]
    agent_log = (run_dir / "logs" / "agent.log").read_text(encoding="utf-8")
    assert "[bench] retry attempt 2/3" in agent_log


def test_worker_does_not_retry_quota_failure(tmp_path) -> None:
    from backend.standard.bench import runner
    from backend.standard.bench.store import write_run_meta

    run_dir = tmp_path / "quota-worker"
    for name in ("logs", "output"):
        (run_dir / name).mkdir(parents=True)
    counter = run_dir / "attempts.txt"
    script = (
        "import json, pathlib, sys\n"
        f"counter = pathlib.Path({str(counter)!r})\n"
        "count = int(counter.read_text(encoding='utf-8')) if counter.exists() else 0\n"
        "counter.write_text(str(count + 1), encoding='utf-8')\n"
        "print(json.dumps({'type': 'result', 'is_error': True, "
        "'result': 'API Error: Request rejected (429) · OpenCode Go usage limit reached "
        "(weekly, resets in 5d 5h)'}), flush=True)\n"
        "sys.exit(1)\n"
    )
    write_run_meta(run_dir, {"id": "quota-worker", "status": "running", "timeoutSeconds": 30})
    (run_dir / ".launch.json").write_text(json.dumps({
        "command": [sys.executable, "-u", "-c", script],
        "timeoutSeconds": 30,
    }), encoding="utf-8")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    proc = runner._spawn_worker(run_dir, env)
    assert proc.wait(timeout=30) == 0

    saved = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    assert saved["status"] == "failed"
    assert saved["failureKind"] == "quota"
    assert saved["attempts"] == 1
    assert "retryCount" not in saved
    assert counter.read_text(encoding="utf-8") == "1"
    finished = (run_dir / "logs" / "finished.txt").read_text(encoding="utf-8")
    assert "failureKind=quota" in finished
    assert "额度不足" in finished


def test_worker_retry_policy_is_bounded_and_targeted() -> None:
    from backend.standard.bench.worker import _should_retry

    upstream = {"kind": "upstream", "message": "502", "notes": "上游或网络异常：502"}
    assert _should_retry(
        code=1, timed_out=False, budget_reason="", diagnosis=upstream,
        attempt=1, max_attempts=3, remaining_seconds=100,
    )
    assert not _should_retry(
        code=1, timed_out=False, budget_reason="", diagnosis={"kind": "quota"},
        attempt=1, max_attempts=3, remaining_seconds=100,
    )
    assert not _should_retry(
        code=1, timed_out=False, budget_reason="", diagnosis={"kind": "auth"},
        attempt=1, max_attempts=3, remaining_seconds=100,
    )
    assert not _should_retry(
        code=1, timed_out=False, budget_reason="", diagnosis={"kind": "check"},
        attempt=1, max_attempts=3, remaining_seconds=100,
    )
    assert not _should_retry(
        code=0, timed_out=False, budget_reason="", diagnosis=upstream,
        attempt=1, max_attempts=3, remaining_seconds=100,
    )
    assert not _should_retry(
        code=1, timed_out=True, budget_reason="", diagnosis=upstream,
        attempt=1, max_attempts=3, remaining_seconds=100,
    )
    assert not _should_retry(
        code=1, timed_out=False, budget_reason="轮上限", diagnosis=upstream,
        attempt=1, max_attempts=3, remaining_seconds=100,
    )
    assert not _should_retry(
        code=1, timed_out=False, budget_reason="", diagnosis=upstream,
        attempt=3, max_attempts=3, remaining_seconds=100,
    )
    assert not _should_retry(
        code=1, timed_out=False, budget_reason="", diagnosis=upstream,
        attempt=1, max_attempts=3, remaining_seconds=5,
    )


def test_bench_quota_precheck_blocks_exhausted_resource_with_reset_time(monkeypatch) -> None:
    from backend.standard.bench import runner
    from backend.core.ai.providers import opencode_usage

    monkeypatch.setattr(opencode_usage, "opencode_go_resource_quota_state", lambda resource: {
        "resource": resource,
        "label": "OpenCode Go2",
        "state": "exhausted",
        "reason": "每周已用完",
        "reset_at": "2026-12-21T00:00:00+00:00",
    })
    message = runner._resource_quota_block({"resource": "custom-opencode-go-go2"})
    assert message and "OpenCode Go2" in message and "额度已耗尽" in message
    assert "2026-12-21" in message

    monkeypatch.setattr(opencode_usage, "opencode_go_resource_quota_state", lambda resource: {
        "resource": resource, "label": "OpenCode Go1", "state": "available", "reason": "", "reset_at": "",
    })
    assert runner._resource_quota_block({"resource": "custom-opencode-go"}) is None


def test_bench_launch_refuses_quota_blocked_agent_before_creating_run(monkeypatch) -> None:
    from backend.standard.bench import runner

    monkeypatch.setattr(runner, "_resource_quota_block", lambda agent: "OpenCode Go2 额度已耗尽")
    monkeypatch.setattr(runner, "_prepare_run", lambda *args: pytest.fail("blocked agent must not create a run"))

    with pytest.raises(ValueError, match="额度已耗尽"):
        runner.launch_run({
            "harness": "claude-code", "resource": "custom-opencode-go-go2", "model": "deepseek-v4-pro",
        }, {})
