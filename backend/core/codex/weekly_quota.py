from __future__ import annotations

import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import Any, Callable

from filelock import FileLock

from backend.core.codex.app_server import CODEX_RATE_LIMITS_METHOD, read_codex_rate_limits
from backend.core.codex.escalation import resolve_codex_executable
from backend.core.settings import get_settings


CODEX_WEEKLY_QUOTA_TASK_KEY = "codex_weekly_quota_snapshot"
CODEX_WEEKLY_QUOTA_RUN_TIME = "00:00"
CODEX_USAGE_URL = "https://chatgpt.com/codex/cloud/settings/analytics#usage"
CODEX_WEEKLY_QUOTA_SOURCE = f"codex_app_server:{CODEX_RATE_LIMITS_METHOD}"
CODEX_WEEKLY_QUOTA_HISTORY_VERSION = 3
DEFAULT_GENERAL_QUOTA_WINDOW_DAYS = 7
# Show at least the current reset period plus the one before it. When upstream
# resets early, several short cycles can fit in that span; keep up to five real
# cycles visible so the chart still shows the recent resets the user observed.
GENERAL_QUOTA_WINDOW_PERIODS = 2
GENERAL_QUOTA_WINDOW_RECENT_CYCLES = 5
GENERAL_QUOTA_WINDOW_MAX_DAYS = 21
GENERAL_QUOTA_FREQUENT_RESET_RATIO = 0.6
# A reset must lift the remaining quota. A moving reset timestamp without a
# rise is only a schedule change; it must not create a fake cycle or a fake
# jump back to 100%.
QUOTA_RESET_MIN_JUMP_PERCENT = 10
QUOTA_RESET_MARKER_GAP_LIMIT = dt.timedelta(hours=48)
QUOTA_HISTORY_DEDUP_MINUTES = 10


def _history_bucket(observed_at: dt.datetime) -> str:
    step = max(1, QUOTA_HISTORY_DEDUP_MINUTES)
    minute = (observed_at.minute // step) * step
    return observed_at.replace(minute=minute, second=0, microsecond=0).isoformat()


class CodexWeeklyQuotaError(RuntimeError):
    pass


class CodexWeeklyQuotaLoginRequired(CodexWeeklyQuotaError):
    pass


def describe_codex_quota_error(error: BaseException) -> str:
    """Turn a raw app-server failure into an actionable Chinese message.

    ``account/rateLimits/read`` can only answer with the ChatGPT account, so a
    missing (or config-disabled) ChatGPT login is the single most common failure.
    Say what to do instead of surfacing the English protocol error verbatim.
    """

    text = str(error or "").strip()
    if "authentication required" in text.lower() or "chatgpt login is disabled" in text.lower():
        return (
            '本机 Codex 未登录 ChatGPT 账号（config.toml 被官方脚本写成 API key 强制登录时也如此）：'
            '请执行 codex login -c forced_login_method="chatgpt" 重新登录后刷新'
            f"（原始错误：{text}）"
        )
    return text


def parse_codex_rate_limits_snapshot(payload: dict[str, Any]) -> dict[str, Any]:
    """Extract the longest (weekly) rate-limit window from app-server output."""

    snapshots = payload.get("rateLimitsByLimitId")
    snapshot = snapshots.get("codex") if isinstance(snapshots, dict) else None
    if not isinstance(snapshot, dict):
        snapshot = payload.get("rateLimits")
    if not isinstance(snapshot, dict):
        raise CodexWeeklyQuotaError("Codex app-server 未返回 codex rateLimits")

    windows = [
        item
        for name in ("primary", "secondary")
        if isinstance((item := snapshot.get(name)), dict)
    ]
    if not windows:
        raise CodexWeeklyQuotaError("Codex app-server 未返回任何限额窗口")
    weekly = max(
        enumerate(windows),
        key=lambda pair: (int(pair[1].get("windowDurationMins") or 0), pair[0]),
    )[1]
    try:
        used_percent = int(weekly["usedPercent"])
    except (KeyError, TypeError, ValueError) as exc:
        raise CodexWeeklyQuotaError("Codex app-server 限额窗口缺少 usedPercent") from exc
    if not 0 <= used_percent <= 100:
        raise CodexWeeklyQuotaError(f"Codex app-server usedPercent 超出范围：{used_percent}")

    reset_at = ""
    raw_reset_at = weekly.get("resetsAt")
    if raw_reset_at is not None:
        try:
            reset_at = dt.datetime.fromtimestamp(
                int(raw_reset_at),
                tz=dt.timezone.utc,
            ).replace(microsecond=0).isoformat()
        except (OSError, OverflowError, TypeError, ValueError) as exc:
            raise CodexWeeklyQuotaError(
                f"Codex app-server resetsAt 无效：{raw_reset_at}"
            ) from exc
    return {
        "remaining_percent": 100 - used_percent,
        "reset_at": reset_at,
        "window_duration_minutes": int(weekly.get("windowDurationMins") or 0),
    }


# Reading the ChatGPT account quota must not depend on which provider ``config.toml``
# currently points at.  The official DeepSeek setup script writes both
# ``preferred_auth_method = "apikey"`` and ``forced_login_method = "api"``, and the
# latter alone makes Codex ignore a perfectly valid ChatGPT ``auth.json``: it then
# answers ``account/rateLimits/read`` with "codex account authentication required".
# Override both keys for the child process so the read always uses the ChatGPT login.
CODEX_CHATGPT_AUTH_OVERRIDE: tuple[tuple[str, str], ...] = (
    ("preferred_auth_method", '"chatgpt"'),
    ("forced_login_method", '"chatgpt"'),
)


def _window_label(minutes: Any) -> str:
    try:
        value = int(minutes or 0)
    except (TypeError, ValueError):
        return ""
    if value <= 0:
        return ""
    if value % 10080 == 0:
        return "每周" if value == 10080 else f"{value // 10080} 周"
    if value % 1440 == 0:
        return "每天" if value == 1440 else f"{value // 1440} 天"
    if value % 60 == 0:
        return f"{value // 60} 小时"
    return f"{value} 分钟"


def _reset_at_iso(value: Any) -> str:
    if value is None:
        return ""
    try:
        return (
            dt.datetime.fromtimestamp(int(value), tz=dt.timezone.utc)
            .replace(microsecond=0)
            .isoformat()
        )
    except (OSError, OverflowError, TypeError, ValueError):
        return ""


def parse_codex_rate_limit_groups(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Return every rate-limit bucket (general + per-model) with its windows."""

    by_id = payload.get("rateLimitsByLimitId") if isinstance(payload, dict) else None
    if not isinstance(by_id, dict) or not by_id:
        single = payload.get("rateLimits") if isinstance(payload, dict) else None
        by_id = {"codex": single} if isinstance(single, dict) else {}

    groups: list[dict[str, Any]] = []
    for limit_id, snapshot in by_id.items():
        if not isinstance(snapshot, dict):
            continue
        name = str(snapshot.get("limitName") or "").strip()
        if not name:
            name = "通用使用限额" if str(limit_id) == "codex" else str(limit_id)
        windows: list[dict[str, Any]] = []
        for key in ("primary", "secondary"):
            window = snapshot.get(key)
            if not isinstance(window, dict):
                continue
            try:
                used_percent = int(window.get("usedPercent"))
            except (TypeError, ValueError):
                continue
            minutes = int(window.get("windowDurationMins") or 0)
            windows.append(
                {
                    "label": _window_label(minutes),
                    "remaining_percent": max(0, min(100, 100 - used_percent)),
                    "reset_at": _reset_at_iso(window.get("resetsAt")),
                    "window_minutes": minutes,
                }
            )
        windows.sort(key=lambda item: item["window_minutes"])
        groups.append({"id": str(limit_id), "name": name, "windows": windows})

    groups.sort(key=lambda item: 0 if item["id"] == "codex" else 1)
    return groups


def read_codex_quota_groups(*, timeout_seconds: float = 25.0) -> list[dict[str, Any]]:
    """Read the ChatGPT/Codex account quota buckets, regardless of active provider."""

    payload = read_codex_rate_limits(
        timeout_seconds=timeout_seconds,
        # Account-only collection uses the installed CLI. A desktop-versioned
        # runtime can have a different/broken HTTP stack; no retry/fallback loop.
        executable=resolve_codex_executable(),
        config_overrides=CODEX_CHATGPT_AUTH_OVERRIDE,
    )
    return parse_codex_rate_limit_groups(payload)


def _to_utc(value: dt.datetime) -> dt.datetime:
    if value.tzinfo is None:
        value = value.astimezone()
    return value.astimezone(dt.timezone.utc)


def _floor_to_local_day(value: dt.datetime, local_tz: dt.tzinfo) -> dt.datetime:
    return value.astimezone(local_tz).replace(hour=0, minute=0, second=0, microsecond=0)


def _ceil_to_local_day(value: dt.datetime, local_tz: dt.tzinfo) -> dt.datetime:
    floored = _floor_to_local_day(value, local_tz)
    if value.astimezone(local_tz) == floored:
        return floored
    return floored + dt.timedelta(days=1)


def _parse_history_timestamp(item: dict[str, Any]) -> dt.datetime | None:
    for key in ("observed_at", "date"):
        raw = str(item.get(key) or "").strip()
        if not raw:
            continue
        try:
            return _to_utc(dt.datetime.fromisoformat(raw))
        except ValueError:
            continue
    return None


def _parse_iso_timestamp(raw: Any) -> dt.datetime | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        return _to_utc(dt.datetime.fromisoformat(text))
    except ValueError:
        return None


def _quota_group(groups: list[dict[str, Any]]) -> dict[str, Any] | None:
    general = next((item for item in groups if isinstance(item, dict) and item.get("id") == "codex"), None)
    if general is None and groups:
        general = groups[0]
    return general if isinstance(general, dict) else None


def _window_key(group_id: str, window: dict[str, Any]) -> str:
    return f"{group_id}:{int(window.get('window_minutes') or 0)}"


def _window_measurements(groups: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Every measured window under its stable ``group:minutes`` key."""

    measured: dict[str, dict[str, Any]] = {}
    for group in groups:
        if not isinstance(group, dict):
            continue
        group_id = str(group.get("id") or "").strip()
        if not group_id:
            continue
        for window in group.get("windows") or []:
            if not isinstance(window, dict):
                continue
            try:
                remaining = int(window.get("remaining_percent"))
                minutes = int(window.get("window_minutes") or 0)
            except (TypeError, ValueError):
                continue
            if minutes <= 0:
                continue
            measured[_window_key(group_id, window)] = {
                "label": str(window.get("label") or ""),
                "name": str(group.get("name") or ""),
                "remaining_percent": max(0, min(100, remaining)),
                "reset_at": str(window.get("reset_at") or "").strip(),
                "window_minutes": minutes,
            }
    return measured


def _window_minutes_from_key(window_key: str | None) -> int:
    try:
        return int(str(window_key or "").rpartition(":")[2])
    except ValueError:
        return 0


def _select_quota_window(
    groups: list[dict[str, Any]], window_key: str | None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str]:
    """Resolve one ``group:window_minutes`` bucket.

    The legacy chart has no key and always uses the longest window (the weekly
    limit). Per-window histories pass the stable key so the 5-hour and weekly
    buckets never get mixed even when both are measured at the same moment.
    """

    general = _quota_group(groups)
    windows = [item for item in (general or {}).get("windows") or [] if isinstance(item, dict)]
    if not window_key:
        window = max(windows, key=lambda item: int(item.get("window_minutes") or 0), default=None)
        group_id = str((general or {}).get("id") or "codex")
        return general, window, _window_key(group_id, window) if window else "codex:10080"

    requested_group, _, requested_minutes = window_key.rpartition(":")
    group = next(
        (item for item in groups if isinstance(item, dict) and str(item.get("id") or "") == requested_group),
        general,
    )
    group_windows = [item for item in (group or {}).get("windows") or [] if isinstance(item, dict)]
    try:
        minutes = int(requested_minutes)
    except ValueError:
        minutes = 0
    window = next(
        (item for item in group_windows if int(item.get("window_minutes") or 0) == minutes),
        None,
    )
    return group or general, window, window_key


def _general_quota_window(groups: list[dict[str, Any]]) -> dict[str, Any] | None:
    return _select_quota_window(groups, None)[1]


def _reset_break_points(
    previous: dict[str, Any], current: dict[str, Any], period: dt.timedelta,
) -> tuple[dt.datetime, dt.datetime] | None:
    """Return ``(close_at, open_at)`` when ``current`` continues a real reset.

    A reset is accepted only when it lifts the remaining quota. Upstream can
    move ``reset_at`` for a replaced schedule without restoring any quota;
    treating that as a reset creates phantom cycles and a fake jump to 100%.

    ``close_at`` holds the old reading until its deadline expires. ``open_at``
    is the new cycle's own first-use start (``reset_at - period``), which may be
    before the old deadline after an early reset or later while the account is
    idle. Both fall back to the observation time when no marker is available.
    """

    try:
        previous_value = int(previous.get("remaining_percent"))
        current_value = int(current.get("remaining_percent"))
    except (TypeError, ValueError):
        return None

    previous_at = _parse_iso_timestamp(previous.get("at"))
    current_at = _parse_iso_timestamp(current.get("at"))
    if previous_at is None or current_at is None or current_at <= previous_at:
        return None

    tolerance = dt.timedelta(minutes=5)
    old_reset = _parse_iso_timestamp(previous.get("reset_at"))
    new_reset = _parse_iso_timestamp(current.get("reset_at"))
    new_start = new_reset - period if new_reset is not None else None
    marker_changed = (
        new_reset is not None
        and (old_reset is None or abs(new_reset - old_reset) > dt.timedelta(seconds=60))
    )
    marker_start_in_gap = (
        marker_changed and new_start is not None
        and previous_at < new_start <= current_at + tolerance
    )
    # A positive jump is direct evidence. A marker move inside a short sampling
    # gap is also a real reset even when usage immediately consumed the restored
    # quota (net value can fall). A marker move across a long outage is only a
    # schedule change: there is no observation that quota was restored.
    jump = current_value - previous_value
    # A full window that stays full while its deadline slides forward has no
    # quota to restore. Upstream re-anchors the 5-hour marker every hour when
    # the account is idle; treating that as a reset creates phantom cycles.
    consumed = previous_value < 100
    if jump < QUOTA_RESET_MIN_JUMP_PERCENT and not (
        consumed
        and marker_start_in_gap
        and current_at - previous_at <= QUOTA_RESET_MARKER_GAP_LIMIT
    ):
        return None

    close_at = current_at
    if old_reset is not None and previous_at < old_reset <= current_at:
        close_at = old_reset
    open_at = close_at
    if new_start is not None and previous_at < new_start <= current_at + tolerance:
        if new_start < close_at:
            close_at = new_start
            open_at = new_start
        else:
            open_at = min(new_start, current_at)
    return close_at, open_at


def _expand_reset_breaks(points: list[dict[str, Any]], period: dt.timedelta) -> list[dict[str, Any]]:
    """Split the polyline where a measured quota reset falls between samples.

    The jump itself is the evidence. A changed reset marker alone is not enough:
    sparse history can span a replaced schedule and would otherwise draw a jump
    to 100% that never happened.
    """

    expanded: list[dict[str, Any]] = []
    previous: dict[str, Any] | None = None
    for item in points:
        if previous is not None:
            moments = _reset_break_points(previous, item, period)
            if moments is not None:
                try:
                    previous_value = int(previous.get("remaining_percent"))
                except (TypeError, ValueError):
                    previous_value = None
                if previous_value is not None:
                    close_at, open_at = moments
                    close_iso = close_at.isoformat()
                    expanded.append({"at": close_iso, "remaining_percent": previous_value})
                    expanded.append({"at": close_iso, "remaining_percent": None})
                    expanded.append({"at": open_at.isoformat(), "remaining_percent": 100})
        expanded.append(item)
        previous = item
    return expanded


def _reset_cycles(
    points: list[dict[str, Any]], end: dt.datetime | None, period: dt.timedelta,
) -> list[dict[str, dt.datetime]]:
    """Measured cycles as ``{start, scheduled_end}``, including the live one."""

    if end is None:
        return []
    cycles: list[dict[str, dt.datetime]] = []
    for previous, current in zip(points, points[1:]):
        moments = _reset_break_points(previous, current, period)
        if moments is not None:
            new_reset = _parse_iso_timestamp(current.get("reset_at"))
            cycles.append({
                "start": moments[1],
                "scheduled_end": new_reset or moments[1] + period,
            })
    cycles.append({"start": end - period, "scheduled_end": end})
    # Reconstruct the cycle immediately before the first measured reset so the
    # left edge keeps a reference line for the quota already in use there.
    if cycles and points:
        first_reset = _parse_iso_timestamp(points[0].get("reset_at"))
        if first_reset is not None:
            seed = {"start": first_reset - period, "scheduled_end": first_reset}
            if seed["start"] < min(item["start"] for item in cycles):
                cycles.append(seed)
    cycles.sort(key=lambda item: item["start"])
    distinct: list[dict[str, dt.datetime]] = []
    for start in cycles:
        if start["start"] > end + dt.timedelta(minutes=5):
            continue
        if distinct and start["start"] - distinct[-1]["start"] <= dt.timedelta(seconds=60):
            distinct[-1]["scheduled_end"] = max(
                distinct[-1]["scheduled_end"], start["scheduled_end"]
            )
            continue
        distinct.append(start)
    return distinct


def _build_reset_periods(
    cycles: list[dict[str, dt.datetime]], end: dt.datetime | None,
    window_start: dt.datetime | None,
) -> list[dict[str, str]]:
    """Cycles as ``{start_at, reset_at}``, each ending at the next real reset.

    The final cycle ends at the live scheduled reset. A cycle is kept when any
    part of it touches the display window, so the first visible reference line
    keeps its true slope even when its start is left of the axis.
    """

    if end is None:
        return []
    periods: list[dict[str, str]] = []
    for index, cycle in enumerate(cycles):
        start = cycle["start"]
        cycle_end = cycle["scheduled_end"]
        if index + 1 < len(cycles):
            cycle_end = min(cycle_end, cycles[index + 1]["start"])
        if end is not None:
            cycle_end = min(cycle_end, end)
        if cycle_end <= start:
            continue
        if window_start is not None and cycle_end <= window_start:
            continue
        periods.append({
            "start_at": start.isoformat(),
            "reset_at": cycle_end.isoformat(),
        })
    return periods


def build_codex_general_quota_window(
    groups: list[dict[str, Any]],
    snapshots: list[dict[str, Any]],
    *,
    window_key: str | None = None,
) -> dict[str, Any]:
    """Plot the general quota across recent measured reset cycles.

    All history stays persisted. The chart normally covers the current period
    plus the one before it. When resets happen early, several short cycles fit in
    that span; the window then extends to the last few real cycles (bounded by
    ``GENERAL_QUOTA_WINDOW_MAX_DAYS``) so recent resets stay visible instead of
    disappearing behind the nominal two-period calendar.

    The time axis is rounded outward to local midnight so the daily 00:00
    snapshots land on day boundaries, while ``reset_at`` stays precise to the
    minute.

    ``period_minutes`` is the nominal reset period (7 days for the weekly limit).
    ``periods`` lists each visible measured cycle as ``{start_at, reset_at}``.
    A cycle starts on first use after a real reset and ends at the next real
    reset, so every even-burn reference line reaches 0 at the same instant the
    green line actually jumps.
    """

    general, weekly, target_key = _select_quota_window(groups, window_key)
    is_legacy_weekly = target_key == "codex:10080"

    history_points: list[dict[str, Any]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            continue
        moment = _parse_history_timestamp(snapshot)
        if moment is None:
            continue
        stored_windows = snapshot.get("windows")
        entry = stored_windows.get(target_key) if isinstance(stored_windows, dict) else None
        if not isinstance(entry, dict) and is_legacy_weekly:
            # Version-2 history stored the weekly reading at the top level.
            entry = snapshot
        if not isinstance(entry, dict):
            continue
        try:
            remaining = int(entry.get("remaining_percent"))
        except (TypeError, ValueError):
            continue
        history_points.append({
            "at": moment.isoformat(),
            "remaining_percent": max(0, min(100, remaining)),
            "reset_at": str(entry.get("reset_at") or "").strip(),
        })
    history_points.sort(key=lambda item: item["at"])

    weekly_minutes = int(weekly.get("window_minutes") or 0) if weekly else _window_minutes_from_key(target_key)
    period = dt.timedelta(
        minutes=weekly_minutes or DEFAULT_GENERAL_QUOTA_WINDOW_DAYS * 24 * 60
    )
    span = period * GENERAL_QUOTA_WINDOW_PERIODS

    end = _parse_iso_timestamp(weekly.get("reset_at")) if weekly else None
    if end is None:
        # Without a live snapshot, fall back to the newest persisted reset marker.
        for snapshot in reversed(snapshots):
            if not isinstance(snapshot, dict):
                continue
            stored_windows = snapshot.get("windows")
            entry = stored_windows.get(target_key) if isinstance(stored_windows, dict) else None
            if not isinstance(entry, dict) and is_legacy_weekly:
                entry = snapshot
            candidate = _parse_iso_timestamp(entry.get("reset_at")) if isinstance(entry, dict) else None
            if candidate is not None:
                end = candidate
                break
    if end is None and history_points:
        end = dt.datetime.fromisoformat(history_points[-1]["at"])

    cycles = _reset_cycles(history_points, end, period)
    cycle_starts = [item["start"] for item in cycles]
    raw_start = end - span if end else None
    if end is not None and cycle_starts:
        gaps = [later - earlier for earlier, later in zip(cycle_starts, cycle_starts[1:])]
        if len(gaps) >= 2:
            recent_gaps = sorted(gaps[-4:], key=lambda gap: gap.total_seconds())
            median_gap = recent_gaps[len(recent_gaps) // 2]
            if median_gap < period * GENERAL_QUOTA_FREQUENT_RESET_RATIO:
                recent_start = cycle_starts[max(0, len(cycle_starts) - GENERAL_QUOTA_WINDOW_RECENT_CYCLES)]
                raw_start = min(raw_start, recent_start)
        raw_start = max(raw_start, end - dt.timedelta(days=GENERAL_QUOTA_WINDOW_MAX_DAYS))
    # A shorter local window can reset dozens of times inside the weekly axis.
    # Keep its measured points instead of clipping them to the nominal two
    # cycles, otherwise overlaying it on the weekly chart hides those resets.
    if end is not None and weekly_minutes and weekly_minutes < DEFAULT_GENERAL_QUOTA_WINDOW_DAYS * 24 * 60 and history_points:
        first_measured = dt.datetime.fromisoformat(history_points[0]["at"])
        raw_start = min(raw_start, first_measured) if raw_start else first_measured
    local_tz = dt.datetime.now().astimezone().tzinfo
    start = _floor_to_local_day(raw_start, local_tz) if raw_start else None
    axis_end = _ceil_to_local_day(end, local_tz) if end else None
    periods = _build_reset_periods(cycles, end, start)

    points = [
        item
        for item in history_points
        if start is None or end is None or start <= dt.datetime.fromisoformat(item["at"]) <= end
    ]
    points = _expand_reset_breaks(points, period)

    name = str(general.get("name") or "") if isinstance(general, dict) else ""
    if not name:
        name = "通用使用限额"
    if weekly:
        remaining = weekly.get("remaining_percent")
    elif history_points:
        remaining = history_points[-1]["remaining_percent"]
    else:
        remaining = None

    return {
        "name": name,
        "window_start": start.isoformat() if start else "",
        "window_end": axis_end.isoformat() if axis_end else "",
        "reset_at": end.isoformat() if end else "",
        "period_minutes": int(period.total_seconds() // 60),
        "periods": periods,
        "remaining_percent": remaining,
        "points": points,
    }


def build_codex_window_histories(
    groups: list[dict[str, Any]],
    snapshots: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Return one chart history for every measured window.

    The 5-hour and weekly quotas reset independently. Sharing the weekly
    history for both windows made the chart contradict the reset notifications,
    so each stable ``group:minutes`` bucket now owns its samples and cycles.
    """

    keys = sorted(
        _window_measurements(groups),
        key=lambda key: _window_minutes_from_key(key),
    )
    return {
        key: build_codex_general_quota_window(groups, snapshots, window_key=key)
        for key in keys
    }


def get_codex_quota_snapshot_path() -> Path:
    return get_settings().data_dir / "codex" / "quota_snapshot.json"


def save_codex_quota_snapshot(
    groups: list[dict[str, Any]],
    observed_at: dt.datetime,
    *,
    path: Path | None = None,
) -> dict[str, Any]:
    resolved_path = path or get_codex_quota_snapshot_path()
    resolved_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "observed_at": observed_at.replace(microsecond=0).isoformat(),
        "groups": groups,
        "last_attempt_at": observed_at.replace(microsecond=0).isoformat(),
        "last_error": "",
    }
    temp_path = resolved_path.with_suffix(f"{resolved_path.suffix}.{os.getpid()}.tmp")
    temp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp_path, resolved_path)
    return payload


def load_codex_quota_snapshot(*, path: Path | None = None) -> dict[str, Any]:
    resolved_path = path or get_codex_quota_snapshot_path()
    if not resolved_path.exists():
        return {"observed_at": "", "groups": []}
    try:
        payload = json.loads(resolved_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"observed_at": "", "groups": []}
    groups = payload.get("groups") if isinstance(payload, dict) else []
    return {
        "observed_at": str(payload.get("observed_at") or "") if isinstance(payload, dict) else "",
        "groups": [item for item in groups if isinstance(item, dict)] if isinstance(groups, list) else [],
        "last_attempt_at": str(payload.get('last_attempt_at') or '') if isinstance(payload, dict) else '',
        "last_error": str(payload.get('last_error') or '') if isinstance(payload, dict) else '',
    }


def record_codex_quota_failure(error: BaseException, *, now: dt.datetime | None = None, path: Path | None = None) -> None:
    """Persist failed attempts independently of the last successful reading."""
    path = path or get_codex_quota_snapshot_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + '.lock', timeout=10):
        snapshot = load_codex_quota_snapshot(path=path)
        snapshot.update(last_attempt_at=(now or dt.datetime.now()).isoformat(), last_error=describe_codex_quota_error(error))
        temporary = path.with_suffix(f'.{os.getpid()}.tmp')
        temporary.write_text(json.dumps(snapshot, ensure_ascii=False), encoding='utf-8')
        os.replace(temporary, path)


def codex_quota_snapshot_warning(snapshot: dict, *, now: dt.datetime | None = None) -> str:
    """Two-hour schedule gets one hour of grace; cached data never hides failure."""
    if snapshot.get('last_error'):
        return snapshot['last_error']
    try:
        observed = dt.datetime.fromisoformat(snapshot.get('observed_at', '')).astimezone()
        current = (now or dt.datetime.now().astimezone()).astimezone()
        if (current - observed).total_seconds() <= 3 * 3600:
            return ''
    except ValueError:
        pass
    return '额度已超过三小时未成功更新，当前显示历史快照'


def record_codex_general_quota(groups: list[dict[str, Any]], *, now: dt.datetime | None = None) -> bool:
    weekly = _general_quota_window(groups)
    if not weekly:
        return False
    try:
        remaining = int(weekly.get("remaining_percent"))
    except (TypeError, ValueError):
        return False
    record_codex_weekly_quota_snapshot(
        remaining_percent=remaining,
        observed_at=now or dt.datetime.now(),
        reset_at=str(weekly.get("reset_at") or ""),
        windows=_window_measurements(groups),
    )
    return True


def collect_codex_quota_snapshot(*, now: dt.datetime | None = None) -> dict[str, Any]:
    """Read the live quota buckets once and persist them as the latest snapshot."""

    try:
        groups = read_codex_quota_groups()
    except Exception as exc:
        record_codex_quota_failure(exc, now=now)
        raise
    observed_at = (now or dt.datetime.now()).replace(microsecond=0)
    previous = load_codex_quota_snapshot()
    snapshot = save_codex_quota_snapshot(groups, observed_at)
    record_codex_general_quota(groups, now=observed_at)
    from backend.core.codex.quota_notifications import notify_codex_quota_resets
    notify_codex_quota_resets(snapshot, previous_snapshot=previous)
    return {"observed_at": observed_at.isoformat(), "groups": groups}


def get_codex_weekly_quota_history_path() -> Path:
    return get_settings().data_dir / "codex" / "weekly_quota_history.json"


def parse_codex_weekly_quota_text(text: str) -> dict[str, Any]:
    normalized = re.sub(r"\s+", " ", str(text or "").replace("\u00a0", " ")).strip()
    patterns = (
        r"每周使用限额\s*(\d{1,3})\s*%\s*剩余",
        r"Weekly usage limit\s*(\d{1,3})\s*%\s*(?:left|remaining)",
    )
    remaining_percent: int | None = None
    for pattern in patterns:
        matched = re.search(pattern, normalized, flags=re.IGNORECASE | re.DOTALL)
        if matched:
            remaining_percent = int(matched.group(1))
            break
    if remaining_percent is None or not 0 <= remaining_percent <= 100:
        raise CodexWeeklyQuotaError("未从 Codex 分析页读到每周使用限额的剩余百分比")

    reset_at = ""
    reset_patterns = (
        r"每周使用限额.*?重置时间[：:]\s*(\d{4}年\d{1,2}月\d{1,2}日\s+\d{1,2}:\d{2})",
        r"Weekly usage limit.*?(?:resets?|reset time)[：:]?\s*([A-Za-z]+\s+\d{1,2},?\s+\d{4}[^%]{0,20}\d{1,2}:\d{2})",
    )
    for pattern in reset_patterns:
        matched = re.search(pattern, normalized, flags=re.IGNORECASE)
        if matched:
            reset_at = matched.group(1).strip()
            break
    return {
        "remaining_percent": remaining_percent,
        "reset_at": reset_at,
    }


def read_codex_weekly_quota_history(path: Path | None = None) -> dict[str, Any]:
    resolved_path = path or get_codex_weekly_quota_history_path()
    if not resolved_path.exists():
        return {"version": CODEX_WEEKLY_QUOTA_HISTORY_VERSION, "snapshots": []}
    try:
        payload = json.loads(resolved_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"version": CODEX_WEEKLY_QUOTA_HISTORY_VERSION, "snapshots": []}
    source_version = int(payload.get("version") or 1) if isinstance(payload, dict) else 1
    snapshots = payload.get("snapshots") if isinstance(payload, dict) else []
    normalized_snapshots = [dict(item) for item in snapshots if isinstance(item, dict)]
    if source_version < 2:
        for item in normalized_snapshots:
            observed_at = str(item.get("observed_at") or "").strip()
            try:
                item["date"] = dt.datetime.fromisoformat(observed_at).date().isoformat()
            except ValueError:
                try:
                    item["date"] = (
                        dt.date.fromisoformat(str(item.get("date") or "")) + dt.timedelta(days=1)
                    ).isoformat()
                except ValueError:
                    pass
    return {
        "version": CODEX_WEEKLY_QUOTA_HISTORY_VERSION,
        "snapshots": normalized_snapshots,
    }


def list_codex_weekly_quota_snapshots(path: Path | None = None) -> list[dict[str, Any]]:
    snapshots = read_codex_weekly_quota_history(path).get("snapshots") or []
    return sorted(
        (dict(item) for item in snapshots if str(item.get("date") or "")),
        key=lambda item: str(item.get("date") or ""),
    )


def record_codex_weekly_quota_snapshot(
    *,
    remaining_percent: int,
    observed_at: dt.datetime,
    reset_at: str = "",
    windows: dict[str, dict[str, Any]] | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    if not 0 <= int(remaining_percent) <= 100:
        raise ValueError("Codex 每周余额必须在 0 到 100 之间")
    resolved_path = path or get_codex_weekly_quota_history_path()
    resolved_path.parent.mkdir(parents=True, exist_ok=True)
    observed_text = observed_at.replace(microsecond=0).isoformat()
    bucket = _history_bucket(observed_at)
    record = {
        "date": observed_at.date().isoformat(),
        "remaining_percent": int(remaining_percent),
        "observed_at": observed_text,
        "bucket": bucket,
        "reset_at": str(reset_at or "").strip(),
        "source_url": CODEX_USAGE_URL,
        "source": CODEX_WEEKLY_QUOTA_SOURCE,
    }
    if windows:
        record["windows"] = {
            str(key): dict(value) for key, value in windows.items() if isinstance(value, dict)
        }

    lock_path = resolved_path.with_suffix(f"{resolved_path.suffix}.lock")
    with FileLock(str(lock_path), timeout=10):
        history = read_codex_weekly_quota_history(resolved_path)
        snapshots = [
            dict(item)
            for item in history.get("snapshots") or []
            if str(item.get("bucket") or "") != bucket
        ]
        snapshots.append(record)
        snapshots.sort(key=lambda item: str(item.get("observed_at") or item.get("date") or ""))
        payload = {
            "version": CODEX_WEEKLY_QUOTA_HISTORY_VERSION,
            "snapshots": snapshots,
        }
        temp_path = resolved_path.with_suffix(f"{resolved_path.suffix}.{os.getpid()}.tmp")
        temp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp_path, resolved_path)
    return record


def collect_codex_weekly_quota_snapshot(
    *,
    now: dt.datetime | None = None,
    history_path: Path | None = None,
    snapshot_path: Path | None = None,
    rate_limits_reader: Callable[..., dict[str, Any]] = read_codex_rate_limits,
    timeout_seconds: float = 25.0,
) -> dict[str, Any]:
    observed_at = (now or dt.datetime.now()).replace(microsecond=0)
    payload = rate_limits_reader(
        timeout_seconds=timeout_seconds,
        executable=resolve_codex_executable(),
        config_overrides=CODEX_CHATGPT_AUTH_OVERRIDE,
    )
    parsed = parse_codex_rate_limits_snapshot(payload)
    groups = parse_codex_rate_limit_groups(payload)
    record = record_codex_weekly_quota_snapshot(
        remaining_percent=int(parsed["remaining_percent"]),
        observed_at=observed_at,
        reset_at=str(parsed.get("reset_at") or ""),
        windows=_window_measurements(groups),
        path=history_path,
    )
    previous = load_codex_quota_snapshot(path=snapshot_path)
    snapshot = save_codex_quota_snapshot(
        groups,
        observed_at,
        path=snapshot_path,
    )
    from backend.core.codex.quota_notifications import notify_codex_quota_resets
    notify_codex_quota_resets(
        snapshot, previous_snapshot=previous,
        path=snapshot_path.with_name("quota_reset_notifications.json") if snapshot_path else None,
    )
    print(
        "Codex weekly quota recorded: "
        f"date={record['date']} remaining={record['remaining_percent']}% observed_at={record['observed_at']}"
    )
    return record
