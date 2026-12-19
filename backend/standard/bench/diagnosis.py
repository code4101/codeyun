"""Extract the real failure reason from a Bench harness log.

Harness logs are JSONL for Codex/Claude and plain text for other harnesses.
Only the tail is inspected because a run can produce megabytes of tool output
before the terminal provider error.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_TAIL_BYTES = 512 * 1024
_RECONNECT = re.compile(r"^Reconnecting\.\.\.\s*\d*/\d*\s*\((.*)\)$", re.S)
_NOISE = re.compile(r",\s*(?:url|request id|cf-ray)\s*:\s*[^,]+", re.I)
_PLAIN_ERROR = re.compile(
    r"\b(?:error|quota|unauthorized|forbidden|exceeded|credits|billing|timed?\s*out|"
    r"bad gateway|unavailable|overloaded|connection (?:refused|reset|dropped|aborted)|"
    r"econnrefused|econnreset|socket hang up|unexpected eof|api error)\b",
    re.I,
)

FAILURE_LABELS = {
    "budget": "预算用尽",
    "quota": "额度不足",
    "auth": "认证失败",
    "model": "模型不可用",
    "upstream": "上游或网络异常",
    "harness": "Harness 异常",
}


def failure_notes(kind: str, message: str) -> str:
    """Format one diagnostic result consistently across live and recovered runs."""
    return f"{FAILURE_LABELS.get(kind, kind)}：{message}"


def _tail_lines(path: Path, *, start_offset: int = 0) -> list[str]:
    try:
        size = path.stat().st_size
        start = max(0, min(int(start_offset), size))
        window_start = max(start, size - _TAIL_BYTES)
        with path.open("rb") as handle:
            handle.seek(window_start)
            text = handle.read(size - window_start).decode("utf-8", errors="replace")
        lines = text.splitlines()
        if window_start > start and lines:
            # The first line is usually cut in the middle of a JSON event.
            return lines[1:]
        return lines
    except (OSError, ValueError):
        return []


def _clean_message(message: Any) -> str:
    text = " ".join(str(message or "").split())
    match = _RECONNECT.match(text)
    if match:
        text = match.group(1).strip()
    text = _NOISE.sub("", text)
    return text[:240]


def _is_benign(message: str) -> bool:
    return (
        message.startswith("Model metadata for ")
        or message.startswith("Falling back from WebSockets to HTTPS transport.")
    )


def classify_failure(message: str) -> str:
    lowered = message.lower()
    if any(token in lowered for token in (
        "max budget", "budget exceeded", "budget limit", "maximum budget",
        "轮次上限", "轮数上限", "最大轮次", "最大轮数",
        "max turns", "maximum turns", "turn limit",
    )):
        return "budget"
    if any(token in lowered for token in (
        "quota exceeded", "insufficient_quota", "insufficient quota",
        "available credits", "402 payment required", "add credits", "billing",
        "rate limit", "rate-limit", "too many requests",
        "usage limit", "resets in",
    )) or re.search(r"\b429\b", lowered):
        return "quota"
    if any(token in lowered for token in (
        "502 bad gateway", "502 upstream",
        "upstream access forbidden", "503 service unavailable", "504 gateway",
        "bad gateway", "service unavailable", "upstream request failed",
        "gateway error", "gateway timeout", "connection refused", "econnrefused",
        "connection reset", "connection dropped", "connection aborted",
        "econnreset", "econnaborted", "etimedout", "epipe",
        "socket hang up", "unexpected eof", "premature close",
        "network error", "network is unreachable", "fetch failed",
        "connection error", "proxy error", "tls handshake", "ssl error",
        "getaddrinfo", "eai_again", "overloaded", "temporarily unavailable",
        "internal server error", "server-side issue", "timed out", "timeout",
    )):
        return "upstream"
    if any(token in lowered for token in (
        "401 unauthorized", "403 forbidden", "this key is not enabled",
        "missing bearer", "invalid api key", "unauthorized", "未登录",
        "authentication failed", "invalid credentials",
    )):
        return "auth"
    if "not supported" in lowered and "model" in lowered:
        return "model"
    if "hosted outside" in lowered or "allow models hosted" in lowered:
        return "model"
    return "harness"


def _event_failure(event: dict[str, Any]) -> tuple[int, str] | None:
    event_type = str(event.get("type") or "")
    if event_type == "turn.failed":
        error = event.get("error")
        message = error.get("message") if isinstance(error, dict) else error
        return 3, str(message or "")
    if event_type == "result":
        result = str(event.get("result") or "").strip()
        subtype = str(event.get("subtype") or "").strip()
        if subtype == "error_max_turns":
            turns = event.get("num_turns")
            return 3, result or (
                f"达到最大轮次上限（{turns} 轮）" if turns else "达到最大轮次上限"
            )
        if subtype in ("error_max_budget_usd", "error_max_budget", "error_max_cost"):
            return 3, result or "Exceeded maximum budget for this run"
        if event.get("is_error") or result.startswith("API Error"):
            if not result:
                error = event.get("error")
                result = str(
                    error.get("message") if isinstance(error, dict) else error or subtype or "Harness 执行失败"
                )
            return 3, result
        return None
    if event_type == "error":
        message = str(event.get("message") or "")
        return None if _is_benign(message) else (2, message)
    if event_type == "item.completed":
        item = event.get("item")
        if isinstance(item, dict) and item.get("type") == "error":
            message = str(item.get("message") or "")
            return None if _is_benign(message) else (2, message)
        return None
    if event_type == "assistant":
        message = event.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    text = str(block.get("text") or "")
                    if text.startswith("API Error"):
                        return 3, text
        return None
    return None


def _scan(lines: list[str]) -> tuple[list[tuple[int, int, str]], int, tuple[int, str] | None]:
    failures: list[tuple[int, int, str]] = []
    last_progress_index = -1
    last_event_failure: tuple[int, str] | None = None
    for index, raw in enumerate(lines):
        line = raw.strip()
        if not line:
            continue
        event: dict[str, Any] | None = None
        if line.startswith("{"):
            try:
                parsed = json.loads(line)
                if isinstance(parsed, dict):
                    event = parsed
            except ValueError:
                event = None
        if event is not None:
            found = _event_failure(event)
            if found and found[1].strip():
                failures.append((found[0], index, found[1]))
                last_event_failure = found
            else:
                event_type = str(event.get("type") or "")
                if event_type not in ("system", "error", "turn.failed"):
                    last_progress_index = index
                last_event_failure = None
            continue
        if line.startswith("[claude-code:") or not _PLAIN_ERROR.search(line):
            last_progress_index = index
            last_event_failure = None
            continue
        failures.append((1, index, line))
        last_event_failure = (1, line)
    return failures, last_progress_index, last_event_failure


def diagnose_log(log_path: Path, *, interrupted: bool = False,
                 start_offset: int = 0) -> dict[str, str] | None:
    """Return ``{kind, message, notes}`` when the log proves the failure cause."""
    failures, last_progress_index, last_event_failure = _scan(
        _tail_lines(log_path, start_offset=start_offset)
    )
    if interrupted:
        # A run killed mid-turn ends with an agent message or tool event, not
        # an error. Only the final event counts as evidence of a real failure.
        if last_event_failure is None or not last_event_failure[1].strip():
            return None
        message = _clean_message(last_event_failure[1])
    else:
        tail_failures = [item for item in failures if item[1] > last_progress_index]
        candidates = tail_failures or failures
        if not candidates:
            return None
        priority = max(item[0] for item in candidates)
        latest = max((item for item in candidates if item[0] == priority), key=lambda item: item[1])
        message = _clean_message(latest[2])
    if not message:
        return None
    kind = classify_failure(message)
    return {"kind": kind, "message": message, "notes": failure_notes(kind, message)}
