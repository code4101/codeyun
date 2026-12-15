"""Persist Codex reset events and deliver them through the public WeChat API."""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
from typing import Callable

from filelock import FileLock

from backend.core.settings import get_settings
from backend.core.codex.weekly_quota import QUOTA_RESET_MIN_JUMP_PERCENT

# Verified against code4102's account-specific archive: 未来社微信分部.
SENDER_ACCOUNT_ID = "wxid_gxgjjgft1oj722"
RECIPIENT_ID = "44812733824@chatroom"
DRIFT = dt.timedelta(seconds=60)


class CodexQuotaNotificationError(RuntimeError):
    """Quota is persisted, but its reset announcement is still pending."""


def _time(value) -> dt.datetime | None:
    try:
        moment = dt.datetime.fromisoformat(str(value))
        return moment.astimezone(dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def _windows(snapshot: dict) -> dict[str, dict]:
    result = {}
    for group in snapshot.get("groups", []):
        for window in group.get("windows", []):
            minutes = int(window.get("window_minutes") or 0)
            if minutes > 0 and _time(window.get("reset_at")):
                result[f"{group['id']}:{minutes}"] = {
                    **window, "name": group["name"], "observed_at": snapshot["observed_at"],
                }
    return result


def _window_group(key: str) -> str:
    return key.rpartition(":")[0]


def _remaining_percent(window: dict) -> float | None:
    value = window.get("remaining_percent")
    return value if isinstance(value, (int, float)) else None


def _materially_improved(previous: dict, current: dict) -> bool:
    """Only announce a reset that restores a meaningful amount of quota.

    A rolling window can expire after barely being used (for example
    92% -> 100%). That is routine rollover, not a group quota reset.
    """
    before = _remaining_percent(previous)
    after = _remaining_percent(current)
    if before is None or after is None or after <= before:
        return False
    return after - before >= QUOTA_RESET_MIN_JUMP_PERCENT


def read_codex_quota_notification_status(*, path: Path | None = None) -> dict:
    """Read persisted observations and the last reset delivery without sending.

    Old deliveries may lack previous_remaining_percent: that sample cannot be
    reconstructed from the current balance. Never substitute another bucket.
    """
    resolved = path or get_settings().data_dir / "codex" / "quota_reset_notifications.json"
    if not resolved.exists():
        return {"version": 1, "windows": {}, "pending": []}
    with FileLock(str(resolved.with_suffix(".json.lock")), timeout=60):
        return json.loads(resolved.read_text(encoding="utf-8"))


def review_codex_quota_reset_delivery(*, path: Path | None = None) -> dict:
    """Annotate a known full-to-full false alarm while preserving sent receipts.

    This audits the last delivery's recorded balance evidence. It neither sends
    nor erases history, and cannot infer missing old balances.
    """
    resolved = path or get_settings().data_dir / "codex" / "quota_reset_notifications.json"
    if not resolved.exists():
        return {}
    with FileLock(str(resolved.with_suffix(".json.lock")), timeout=60):
        state = json.loads(resolved.read_text(encoding="utf-8"))
        delivery = state.get("last_delivery") or {}
        changed = False
        for event in delivery.get("events", []):
            if event.get("previous_remaining_percent") == 100 and event.get("remaining_percent") == 100:
                review = {"classification": "false_alarm", "reason": "unused_full_balance_deadline_shift"}
                if event.get("review") != review:
                    event["review"] = review
                    changed = True
        if changed:
            temporary = resolved.with_suffix(f".json.{os.getpid()}.tmp")
            temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temporary, resolved)
        return delivery


def notify_codex_quota_resets(
    snapshot: dict, *, previous_snapshot: dict | None = None,
    path: Path | None = None, sender: Callable | None = None,
) -> list[dict]:
    """Notify each observed window reset once, including early resets.

    First collection establishes a baseline; no historical announcements. A
    scheduled deadline crossed for a materially consumed window, or a changed
    cycle accompanied by a meaningful balance increase, is a reset. An unused
    100% window may slide its deadline on every read: that is not quota
    restoration. A shorter window only announces a reset that raises the
    group's tightest remaining balance; its routine rollover must not mask a
    longer weekly/monthly limit that is still the real constraint. Timestamp
    drift within a minute is ignored. Missing windows retain their last
    observation. Pending messages survive process restarts and retry on the
    next collection; failures propagate so the existing quota job schedules
    its five-minute retry. Provider owns recipient/account resolution and
    sending; no GUI or account fallback.
    """
    resolved = path or get_settings().data_dir / "codex" / "quota_reset_notifications.json"
    resolved.parent.mkdir(parents=True, exist_ok=True)

    def persist(state):
        temporary = resolved.with_suffix(f".json.{os.getpid()}.tmp")
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, resolved)

    with FileLock(str(resolved.with_suffix(".json.lock")), timeout=60):
        # Corrupt state must fail visibly rather than discard delivery history.
        state = json.loads(resolved.read_text(encoding="utf-8")) if resolved.exists() else {
            "version": 1, "windows": _windows(previous_snapshot or {}), "pending": [],
        }
        current_windows = _windows(snapshot)
        grouped: dict[str, dict[str, dict]] = {}
        for key, window in current_windows.items():
            grouped.setdefault(_window_group(key), {})[key] = window
        events = []
        for group_id, group_windows in grouped.items():
            prior_windows = {
                key: window for key, window in state["windows"].items()
                if _window_group(key) == group_id
            }
            projected = {**prior_windows, **group_windows}
            remaining = [
                value for window in projected.values()
                if (value := _remaining_percent(window)) is not None
            ]
            next_min = min(remaining) if remaining else None
            prior_remaining = [
                value for window in prior_windows.values()
                if (value := _remaining_percent(window)) is not None
            ]
            prior_min = min(prior_remaining) if prior_remaining else None
            longest = max(
                (int(window.get("window_minutes") or 0) for window in projected.values()),
                default=0,
            )
            candidates = []
            updated_windows = {}
            for key, current in group_windows.items():
                previous = prior_windows.get(key)
                if previous:
                    before, now = _time(previous["observed_at"]), _time(current["observed_at"])
                    if now <= before:
                        continue
                    old_reset, new_reset = _time(previous["reset_at"]), _time(current["reset_at"])
                    changed = abs(new_reset - old_reset) > DRIFT
                    new_start = new_reset - dt.timedelta(minutes=current["window_minutes"])
                    previous_balance = previous.get("remaining_percent")
                    consumed = isinstance(previous_balance, (int, float)) and previous_balance < 100
                    scheduled = before < old_reset <= now and consumed
                    early = (
                        changed and consumed
                        and current["remaining_percent"] > previous_balance
                        and before < new_start <= now and new_start < old_reset
                    )
                    raw_reset = scheduled or early
                    if (
                        raw_reset
                        and _materially_improved(previous, current)
                        and not previous.get("notified")
                    ):
                        candidates.append((key, current, new_start if early else old_reset, previous))
                    current["notified"] = (
                        False if changed else bool(previous.get("notified") or raw_reset)
                    )
                updated_windows[key] = current
            effective_gain = (
                prior_min is not None and next_min is not None and next_min > prior_min
            )
            for key, current, at, previous in candidates:
                is_longest = int(current.get("window_minutes") or 0) >= longest
                if not (is_longest or effective_gain):
                    continue
                events.append({
                    "window": key, "reset_at": at.isoformat(),
                    "name": current["name"], "label": current["label"],
                    "remaining_percent": current["remaining_percent"],
                    "previous_remaining_percent": previous.get("remaining_percent"),
                    "previous_observed_at": previous["observed_at"],
                })
            state["windows"].update(updated_windows)
        if events:
            lines = []
            for event in events:
                previous_balance = event["previous_remaining_percent"]
                previous_text = f"{previous_balance}%" if previous_balance is not None else "未知"
                lines.append(
                    f"{event['name']} · {event['label']}：{previous_text} ->额度重置"
                )
            state["pending"].append({"events": events, "text": "\n".join(lines)})
        persist(state)
        if state["pending"] and sender is None:
            from pyxllib.autogui.weixin4_instrumentation import send_text
            sender = send_text
        receipts = []
        while state["pending"]:
            message = state["pending"][0]
            try:
                receipt = sender(RECIPIENT_ID, message["text"], sender_account_id=SENDER_ACCOUNT_ID)
            except Exception as exc:
                message["error"] = str(exc)
                persist(state)
                raise CodexQuotaNotificationError(f"Codex 重置微信提醒发送失败：{exc}") from exc
            state["pending"].pop(0)
            state["last_delivery"] = {**message, "receipt": receipt, "sent_at": dt.datetime.now(dt.timezone.utc).isoformat()}
            persist(state)
            receipts.append(receipt)
        return receipts
