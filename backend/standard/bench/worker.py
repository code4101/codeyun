"""Detached finalizer for one Bench run.

The backend starts this module outside its own process tree and Windows job
object so publishing a backend update does not kill an in-flight benchmark.
The worker owns the harness process, its timeout, live consumption limits and
the final check.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any

from .diagnosis import diagnose_log
from .runner import (
    DEFAULT_MAX_BUDGET_USD,
    DEFAULT_MAX_TOTAL_TOKENS,
    DEFAULT_MAX_TURNS,
    _kill_tree,
    finalize_result,
)
from .store import write_run_meta

_MAX_WATCH_LINE_BYTES = 512 * 1024
_READ_CHUNK_BYTES = 64 * 1024
_POLL_SECONDS = 0.25
_RETRYABLE_FAILURE_KINDS = {"upstream"}
_MAX_AUTO_RETRIES = 2
_RETRY_BACKOFF_SECONDS = (2.0, 5.0)
_MIN_RETRY_SECONDS = 10.0


def _number(value: Any) -> float:
    if isinstance(value, bool) or value is None:
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _usage_tokens(usage: Any) -> int:
    if not isinstance(usage, dict):
        return 0
    total = _number(usage.get("input_tokens")) + _number(usage.get("output_tokens"))
    total += _number(usage.get("cache_creation_input_tokens"))
    if "cached_input_tokens" not in usage:
        total += _number(usage.get("cache_read_input_tokens"))
    return max(0, int(total))


def _limit_int(value: Any, default: int) -> int:
    if value in (None, ""):
        return default
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def _limit_float(value: Any, default: float) -> float:
    if value in (None, ""):
        return default
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return default


class _BudgetMonitor:
    """Track streamed usage without retaining large tool payloads in memory."""

    def __init__(self, *, max_turns: int = 0, max_budget_usd: float = 0.0,
                 max_total_tokens: int = 0) -> None:
        self.max_turns = max(0, int(max_turns))
        self.max_budget_usd = max(0.0, float(max_budget_usd))
        self.max_total_tokens = max(0, int(max_total_tokens))
        self.turns = 0
        self._message_tokens = 0
        self._reported_tokens = 0
        self._cost_usd = 0.0
        self._assistant_usage: dict[str, int] = {}
        self._partial = bytearray()
        self._discarding = False

    def feed(self, chunk: bytes) -> None:
        if not chunk:
            return
        start = 0
        while True:
            newline = chunk.find(b"\n", start)
            if newline < 0:
                self._append(chunk[start:])
                return
            self._finish(chunk[start:newline])
            start = newline + 1

    def finish(self) -> None:
        if self._discarding:
            self._partial.clear()
            self._discarding = False
        elif self._partial:
            self._finish(b"")

    def _append(self, segment: bytes) -> None:
        if self._discarding or len(self._partial) + len(segment) > _MAX_WATCH_LINE_BYTES:
            self._partial.clear()
            self._discarding = True
            return
        self._partial.extend(segment)

    def _finish(self, segment: bytes) -> None:
        if self._discarding or len(self._partial) + len(segment) > _MAX_WATCH_LINE_BYTES:
            self._partial.clear()
            self._discarding = False
            return
        self._partial.extend(segment)
        line = bytes(self._partial).strip()
        self._partial.clear()
        if not line or not line.startswith(b"{"):
            return
        try:
            event = json.loads(line.decode("utf-8", errors="replace"))
        except ValueError:
            return
        if isinstance(event, dict):
            self._observe(event)

    def _observe(self, event: dict[str, Any]) -> None:
        event_type = str(event.get("type") or "")
        message = event.get("message") if isinstance(event.get("message"), dict) else {}
        if event_type == "assistant":
            message_id = str(message.get("id") or event.get("id") or "")
            tokens = _usage_tokens(message.get("usage"))
            if message_id:
                previous = self._assistant_usage.get(message_id)
                if previous is None:
                    self.turns += 1
                    self._assistant_usage[message_id] = tokens
                    self._message_tokens += tokens
                elif tokens > previous:
                    self._assistant_usage[message_id] = tokens
                    self._message_tokens += tokens - previous
            else:
                self.turns += 1
                self._message_tokens += tokens
        if event_type in ("result", "turn.completed"):
            self._reported_tokens = max(self._reported_tokens, _usage_tokens(event.get("usage")))
        self._cost_usd = max(
            self._cost_usd,
            _number(event.get("total_cost_usd")),
            _number(event.get("cost_usd")),
        )

    @property
    def tokens(self) -> int:
        return max(self._message_tokens, self._reported_tokens)

    @property
    def cost_usd(self) -> float:
        return self._cost_usd

    def check(self) -> str:
        if self.max_turns and self.turns > self.max_turns:
            return f"已运行 {self.turns} 轮，超过 {self.max_turns} 轮上限"
        if self.max_budget_usd and self.cost_usd > self.max_budget_usd:
            return f"累计费用 ${self.cost_usd:.2f} 超过 ${self.max_budget_usd:.2f} 上限"
        if self.max_total_tokens and self.tokens > self.max_total_tokens:
            return f"累计处理 {self.tokens:,} tokens，超过 {self.max_total_tokens:,} 上限"
        return ""

    def summary(self) -> dict[str, Any]:
        return {
            "turns": self.turns,
            "tokens": self.tokens,
            "costUsd": round(self.cost_usd, 6),
            "maxTurns": self.max_turns,
            "maxBudgetUsd": self.max_budget_usd,
            "maxTotalTokens": self.max_total_tokens,
        }


def _run_process(proc: subprocess.Popen, logs: Path, timeout_seconds: int,
                 started: float, monitor: _BudgetMonitor) -> tuple[int, bool, str]:
    reader_errors: list[str] = []
    agent_log = logs / "agent.log"
    with agent_log.open("ab") as log:
        def pump() -> None:
            stream = proc.stdout
            if stream is None:
                return
            fd = stream.fileno()
            try:
                while True:
                    chunk = os.read(fd, _READ_CHUNK_BYTES)
                    if not chunk:
                        break
                    log.write(chunk)
                    log.flush()
                    try:
                        monitor.feed(chunk)
                    except Exception as error:  # noqa: BLE001 - keep draining the harness output
                        reader_errors.append(str(error)[:300])
                monitor.finish()
            finally:
                try:
                    stream.close()
                except OSError:
                    pass

        reader = threading.Thread(target=pump, name="bench-log-reader", daemon=True)
        reader.start()
        deadline = started + max(1, int(timeout_seconds))
        timed_out = False
        budget_reason = ""
        code = -1
        try:
            while True:
                reason = monitor.check()
                if reason:
                    budget_reason = reason
                    _kill_tree(proc.pid)
                    try:
                        code = proc.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        code = -1
                    break
                code = proc.poll()
                if code is not None:
                    break
                if time.monotonic() >= deadline:
                    timed_out = True
                    _kill_tree(proc.pid)
                    try:
                        code = proc.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        code = -1
                    break
                time.sleep(_POLL_SECONDS)
        finally:
            if proc.poll() is None and not timed_out and not budget_reason:
                _kill_tree(proc.pid)
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    pass
        reader.join(timeout=5)
        if not timed_out and not budget_reason:
            budget_reason = monitor.check()
        if reader_errors:
            with (logs / "worker.log").open("a", encoding="utf-8") as handle:
                handle.write("日志监视异常：" + reader_errors[0] + "\n")
        return code, timed_out, budget_reason


def _should_retry(*, code: int, timed_out: bool, budget_reason: str,
                  diagnosis: dict[str, str] | None, attempt: int, max_attempts: int,
                  remaining_seconds: float) -> bool:
    """Retry only bounded, transient provider/network failures in the same run."""
    if attempt >= max_attempts or code == 0 or timed_out or budget_reason:
        return False
    if remaining_seconds <= _MIN_RETRY_SECONDS:
        return False
    return bool(diagnosis and diagnosis.get("kind") in _RETRYABLE_FAILURE_KINDS)


def _retry_delay(attempt: int) -> float:
    if not _RETRY_BACKOFF_SECONDS:
        return 0.0
    return _RETRY_BACKOFF_SECONDS[min(max(attempt - 1, 0), len(_RETRY_BACKOFF_SECONDS) - 1)]


def _append_attempt_marker(agent_log: Path, attempt: int, max_attempts: int) -> None:
    """Start each retry on a fresh JSONL line without hiding the earlier attempt."""
    agent_log.parent.mkdir(parents=True, exist_ok=True)
    prefix = b""
    if agent_log.exists() and agent_log.stat().st_size:
        with agent_log.open("rb") as handle:
            handle.seek(-1, os.SEEK_END)
            if handle.read(1) != b"\n":
                prefix = b"\n"
    with agent_log.open("ab") as handle:
        handle.write(prefix + f"[bench] retry attempt {attempt}/{max_attempts}\n".encode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        return 2
    run_dir = Path(args[0])
    logs = run_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    spec_path = run_dir / ".launch.json"
    meta_path = run_dir / "meta.json"
    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        spec_path.unlink(missing_ok=True)
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        max_turns = _limit_int(meta.get("maxTurns"), DEFAULT_MAX_TURNS)
        max_budget_usd = _limit_float(meta.get("maxBudgetUsd"), DEFAULT_MAX_BUDGET_USD)
        max_total_tokens = _limit_int(meta.get("maxTotalTokens"), DEFAULT_MAX_TOTAL_TOKENS)
        monitor = _BudgetMonitor(
            max_turns=max_turns,
            max_budget_usd=max_budget_usd,
            max_total_tokens=max_total_tokens,
        )
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        options: dict[str, object] = {
            "cwd": run_dir,
            "env": dict(os.environ),
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "creationflags": flags,
        }
        if os.name != "nt":
            options["start_new_session"] = True
        started = time.monotonic()
        timeout = int(meta.get("timeoutSeconds") or spec.get("timeoutSeconds") or 3600)
        deadline = started + max(1, timeout)
        agent_log = logs / "agent.log"
        max_attempts = 1 + _MAX_AUTO_RETRIES
        attempt = 0
        attempt_offset = 0
        code = -1
        timed_out = False
        budget_reason = ""
        diagnosis: dict[str, str] | None = None
        while attempt < max_attempts:
            attempt += 1
            if attempt > 1:
                _append_attempt_marker(agent_log, attempt, max_attempts)
            attempt_offset = agent_log.stat().st_size if agent_log.exists() else 0
            proc = subprocess.Popen(spec["command"], **options)  # type: ignore[arg-type]
            meta["pid"] = proc.pid
            meta["workerPid"] = os.getpid()
            meta["attempts"] = attempt
            if attempt > 1:
                meta["retryCount"] = attempt - 1
            write_run_meta(run_dir, meta)
            code, timed_out, budget_reason = _run_process(proc, logs, timeout, started, monitor)
            diagnosis = None
            if code != 0 and not timed_out and not budget_reason:
                diagnosis = diagnose_log(agent_log, start_offset=attempt_offset)
            remaining = deadline - time.monotonic()
            if not _should_retry(
                code=code, timed_out=timed_out, budget_reason=budget_reason,
                diagnosis=diagnosis, attempt=attempt, max_attempts=max_attempts,
                remaining_seconds=remaining,
            ):
                break
            delay = min(_retry_delay(attempt), max(0.0, remaining - _MIN_RETRY_SECONDS))
            with (logs / "worker.log").open("a", encoding="utf-8") as handle:
                handle.write(
                    f"自动重试 {attempt + 1}/{max_attempts}："
                    f"{diagnosis.get('notes') if diagnosis else ''}；等待 {delay:.1f}s\n"
                )
            if delay > 0:
                time.sleep(delay)
        duration_ms = max(0, int((time.monotonic() - started) * 1000))
        meta["budgetUsage"] = monitor.summary()
        check_path = Path(str(spec.get("checkPath") or ""))
        finalize_result(
            run_dir, meta, code=code, timed_out=timed_out, duration_ms=duration_ms,
            check_path=check_path if str(spec.get("checkPath") or "") else None,
            budget_exceeded=budget_reason, log_offset=attempt_offset,
        )
        return 0
    except Exception as error:  # noqa: BLE001 - the worker must leave a readable failure
        try:
            with (logs / "worker.log").open("a", encoding="utf-8") as handle:
                handle.write(traceback.format_exc() + "\n")
        except OSError:
            pass
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {"id": run_dir.name, "status": "running"}
        meta.update({
            "status": "failed",
            "notes": f"运行启动失败：{str(error)[:300]}",
            "failureKind": "launch",
            "outputUrl": "",
        })
        try:
            write_run_meta(run_dir, meta)
        except OSError:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
