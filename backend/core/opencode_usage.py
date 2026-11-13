"""Read the local OpenCode Go plan usage through its official API.

opencode stores the ``opencode-go`` API key in its own auth file; the official
usage endpoint returns the rolling (5h), weekly and monthly quota windows.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
from typing import Any

import requests

from backend.core.settings import get_settings


OPENCODE_GO_USAGE_URL = "https://opencode.ai/zen/go/v1/usage"
OPENCODE_GO_PROVIDER_ID = "opencode-go"
_OPENCODE_GO_TIMEOUT_SECONDS = 15.0

_WINDOW_ORDER = ("rolling", "weekly", "monthly")
_WINDOW_LABELS = {"rolling": "5 小时", "weekly": "每周", "monthly": "每月"}
_WINDOW_PERIOD_MINUTES = {
    "rolling": 5 * 60,
    "weekly": 7 * 24 * 60,
    # OpenCode's calendar-month cycle varies by month. This value remains the
    # fallback display period; measured reset timestamps define real cycles.
    "monthly": 30 * 24 * 60,
}
_WINDOW_RESET_KEYS = {
    "rolling": "rolling_reset_at",
    "weekly": "weekly_reset_at",
    "monthly": "monthly_reset_at",
}
_WINDOW_ID_BY_LABEL = {label: window_id for window_id, label in _WINDOW_LABELS.items()}


class OpenCodeUsageError(RuntimeError):
    """Raised when the OpenCode Go usage response cannot be parsed."""


def resolve_opencode_auth_path() -> Path:
    base = (os.environ.get("XDG_DATA_HOME") or "").strip()
    if base:
        return Path(base) / "opencode" / "auth.json"
    return Path.home() / ".local" / "share" / "opencode" / "auth.json"


def read_opencode_go_key(*, path: Path | None = None) -> str:
    auth_path = path or resolve_opencode_auth_path()
    try:
        payload = json.loads(auth_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    entry = payload.get(OPENCODE_GO_PROVIDER_ID) if isinstance(payload, dict) else None
    if not isinstance(entry, dict):
        return ""
    return str(entry.get("key") or "").strip()


def parse_opencode_go_usage(payload: dict[str, Any]) -> list[dict[str, Any]]:
    usage = payload.get("usage") if isinstance(payload, dict) else None
    if not isinstance(usage, dict):
        raise OpenCodeUsageError("opencode-go 未返回 usage")

    windows: list[dict[str, Any]] = []
    for key in _WINDOW_ORDER:
        window = usage.get(key)
        if not isinstance(window, dict):
            continue
        try:
            used_percent = int(window.get("percent"))
        except (TypeError, ValueError):
            continue
        windows.append(
            {
                "id": key,
                "label": _WINDOW_LABELS[key],
                "remaining_percent": max(0, min(100, 100 - used_percent)),
                "reset_at": str(window.get("resetsAt") or ""),
                "status": str(window.get("status") or ""),
            }
        )
    return windows


_OPENCODE_MONTHLY_WINDOW_DAYS = 30
_OPENCODE_MONTHLY_WINDOW_PERIODS = 2
_OPENCODE_HISTORY_DEDUP_MINUTES = 10


def _history_bucket(observed_at: dt.datetime) -> str:
    step = max(1, _OPENCODE_HISTORY_DEDUP_MINUTES)
    minute = (observed_at.minute // step) * step
    return observed_at.replace(minute=minute, second=0, microsecond=0).isoformat()


def _to_utc(value: dt.datetime) -> dt.datetime:
    if value.tzinfo is None:
        value = value.astimezone()
    return value.astimezone(dt.timezone.utc)


def _parse_timestamp(raw: Any) -> dt.datetime | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        value = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return _to_utc(value)


def _floor_to_local_day(value: dt.datetime, local_tz: dt.tzinfo) -> dt.datetime:
    return value.astimezone(local_tz).replace(hour=0, minute=0, second=0, microsecond=0)


def _ceil_to_local_day(value: dt.datetime, local_tz: dt.tzinfo) -> dt.datetime:
    floored = _floor_to_local_day(value, local_tz)
    if value.astimezone(local_tz) == floored:
        return floored
    return floored + dt.timedelta(days=1)


def _window_by_label(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(item.get("label")): item
        for item in (payload.get("windows") or [])
        if isinstance(item, dict)
    }


def _window_id(item: dict[str, Any]) -> str:
    """Resolve the stable window id, including snapshots written before ids existed."""

    raw_id = str(item.get("id") or "").strip()
    if raw_id in _WINDOW_ORDER:
        return raw_id
    return _WINDOW_ID_BY_LABEL.get(str(item.get("label") or ""), "")


def _window_by_id(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for item in payload.get("windows") or []:
        if not isinstance(item, dict):
            continue
        window_id = _window_id(item)
        if window_id:
            result[window_id] = item
    return result


def get_opencode_usage_snapshot_path() -> Path:
    return get_settings().data_dir / "codex" / "opencode_usage.json"


def get_opencode_usage_history_path() -> Path:
    return get_settings().data_dir / "codex" / "opencode_usage_history.json"


def read_opencode_usage_history(*, path: Path | None = None) -> list[dict[str, Any]]:
    resolved_path = path or get_opencode_usage_history_path()
    if not resolved_path.exists():
        return []
    try:
        payload = json.loads(resolved_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    snapshots = payload.get("snapshots") if isinstance(payload, dict) else None
    return [item for item in (snapshots or []) if isinstance(item, dict)]


def record_opencode_usage_snapshot(
    payload: dict[str, Any],
    observed_at: dt.datetime,
    *,
    path: Path | None = None,
) -> dict[str, Any]:
    resolved_path = path or get_opencode_usage_history_path()
    windows = _window_by_id(payload)
    observed_text = observed_at.replace(microsecond=0).isoformat()
    bucket = _history_bucket(observed_at)
    record = {
        "date": observed_at.date().isoformat(),
        "observed_at": observed_text,
        "bucket": bucket,
        "rolling": (windows.get("rolling") or {}).get("remaining_percent"),
        "weekly": (windows.get("weekly") or {}).get("remaining_percent"),
        "monthly": (windows.get("monthly") or {}).get("remaining_percent"),
    }
    # Keep the flat fields for existing history files and add each window's reset
    # independently: the bottleneck can be the rolling or weekly window.
    for window_id in _WINDOW_ORDER:
        reset_key = _WINDOW_RESET_KEYS[window_id]
        record[reset_key] = str((windows.get(window_id) or {}).get("reset_at") or "")
    snapshots = [
        item
        for item in read_opencode_usage_history(path=resolved_path)
        if str(item.get("bucket") or "") != bucket
    ]
    snapshots.append(record)
    snapshots.sort(key=lambda item: str(item.get("observed_at") or item.get("date") or ""))
    resolved_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = resolved_path.with_suffix(f"{resolved_path.suffix}.{os.getpid()}.tmp")
    temp_path.write_text(
        json.dumps({"version": 1, "snapshots": snapshots}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(temp_path, resolved_path)
    return record


def _month_before(moment: dt.datetime) -> dt.datetime:
    """The same wall-clock moment one calendar month earlier (day clamped).

    OpenCode Go's monthly cycle is a calendar month (10-28 11:05 → 11-28 11:05),
    not a fixed 30 days, so ``reset - 30 days`` can land after the cycle began.
    """

    year, month = (moment.year, moment.month - 1) if moment.month > 1 else (moment.year - 1, 12)
    next_first = dt.date(year + (month == 12), month % 12 + 1, 1)
    last_day = (next_first - dt.timedelta(days=1)).day
    return moment.replace(year=year, month=month, day=min(moment.day, last_day))


# Reset moments of one cycle jitter by seconds between probes; merge them.
_OPENCODE_RESET_MERGE = dt.timedelta(hours=1)
# A probe can finish a few seconds before the reset timestamp it reports. Clamp
# only that narrow boundary case into the newly reset cycle.
_OPENCODE_POINT_BOUNDARY_MERGE = dt.timedelta(minutes=15)


def _window_cycle_start(window_id: str, reset: dt.datetime) -> dt.datetime:
    if window_id == "monthly":
        return _month_before(reset)
    minutes = _WINDOW_PERIOD_MINUTES[window_id]
    return reset - dt.timedelta(minutes=minutes)


def _build_window_periods(
    snapshots: list[dict[str, Any]],
    end: dt.datetime | None,
    window_id: str,
) -> list[dict[str, str]]:
    """Recent distinct cycles for one reset window, oldest first.

    The usage API only exposes each window's ``resetsAt``. A rolling/weekly
    start is its reset minus the fixed window length; a monthly start is the same
    wall-clock moment one calendar month earlier.
    """

    if end is None:
        return []
    reset_key = _WINDOW_RESET_KEYS[window_id]
    moments: list[dt.datetime] = [end]
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            continue
        moment = _parse_timestamp(snapshot.get(reset_key))
        if moment is None or moment > end:
            continue
        if any(abs(moment - known) < _OPENCODE_RESET_MERGE for known in moments):
            continue
        moments.append(moment)
    moments.sort()
    moments = moments[-_OPENCODE_MONTHLY_WINDOW_PERIODS:]
    return [
        {"start_at": _window_cycle_start(window_id, moment).isoformat(), "reset_at": moment.isoformat()}
        for moment in moments
    ]


def _build_monthly_periods(
    snapshots: list[dict[str, Any]],
    end: dt.datetime | None,
) -> list[dict[str, str]]:
    return _build_window_periods(snapshots, end, "monthly")


def build_opencode_window_history(
    payload: dict[str, Any],
    snapshots: list[dict[str, Any]],
    window_id: str,
    *,
    now: dt.datetime | None = None,
    latest_at: str = "",
) -> dict[str, Any]:
    """Plot one quota window's current and previous reset cycles.

    ``periods`` contains real ``{start_at, reset_at}`` cycles so the even-burn
    reference follows OpenCode's per-window reset cadence. ``None`` breaks the
    line between cycles. The axis always covers the current moment, allowing a
    newly reset window with one sample to render immediately.
    """

    if window_id not in _WINDOW_ORDER:
        raise ValueError(f"unknown OpenCode quota window: {window_id}")
    window = _window_by_id(payload).get(window_id)
    reset = _parse_timestamp(window.get("reset_at")) if isinstance(window, dict) else None
    periods = _build_window_periods(snapshots, reset, window_id)
    ranges = [
        (dt.datetime.fromisoformat(item["start_at"]), dt.datetime.fromisoformat(item["reset_at"]))
        for item in periods
    ]

    points_by_range: dict[int, list[dict[str, Any]]] = {}
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            continue
        try:
            remaining = int(snapshot.get(window_id))
        except (TypeError, ValueError):
            continue
        moment = _parse_timestamp(snapshot.get("observed_at")) or _parse_timestamp(snapshot.get("date"))
        if moment is None:
            continue
        index = next((i for i, (start, end) in enumerate(ranges) if start <= moment <= end), -1)
        if ranges and index < 0:
            continue
        points_by_range.setdefault(index, []).append(
            {"at": moment.isoformat(), "remaining_percent": max(0, min(100, remaining))}
        )

    # A newly observed window may not have reached the deduplicated history file
    # yet. Its current percentage and reset are authoritative and let the ring
    # show an even-burn reference immediately after the first successful probe.
    latest_moment = _parse_timestamp(latest_at)
    try:
        latest_remaining = int(window.get("remaining_percent")) if isinstance(window, dict) else None
    except (TypeError, ValueError):
        latest_remaining = None
    if latest_moment is not None and latest_remaining is not None:
        index = next((i for i, (start, end) in enumerate(ranges) if start <= latest_moment <= end), -1)
        point_moment = latest_moment
        boundary_gap = ranges[-1][0] - latest_moment if ranges else dt.timedelta.max
        if index < 0 and dt.timedelta(0) <= boundary_gap <= _OPENCODE_POINT_BOUNDARY_MERGE:
            index = len(ranges) - 1
            point_moment = ranges[index][0]
        if not ranges or index >= 0:
            group = points_by_range.setdefault(index, [])
            latest_text = point_moment.isoformat()
            if not any(item["at"] == latest_text for item in group):
                group.append({
                    "at": latest_text,
                    "remaining_percent": max(0, min(100, latest_remaining)),
                })

    points: list[dict[str, Any]] = []
    previous_end: dt.datetime | None = None
    for index in sorted(points_by_range):
        group = sorted(points_by_range[index], key=lambda item: item["at"])
        if points and previous_end is not None:
            points.append({"at": previous_end.isoformat(), "remaining_percent": None})
        points.extend(group)
        if index >= 0:
            previous_end = ranges[index][1]

    current = _to_utc(now or dt.datetime.now())
    moments = [current] + [moment for moment, _ in ranges]
    moments += [dt.datetime.fromisoformat(item["at"]) for item in points if item["remaining_percent"] is not None]
    if ranges:
        moments = [moment for moment in moments if moment >= ranges[0][0]] or moments
    raw_start = min(moments)
    end_for_axis = max([current, *(end for _, end in ranges)])
    local_tz = dt.datetime.now().astimezone().tzinfo
    start = _floor_to_local_day(raw_start, local_tz)
    axis_end = _ceil_to_local_day(end_for_axis, local_tz)
    label = _WINDOW_LABELS[window_id]
    return {
        "name": f"OpenCode Go · {label}余额",
        "window_start": start.isoformat(),
        "window_end": axis_end.isoformat(),
        "reset_at": reset.isoformat() if reset else "",
        "period_minutes": _WINDOW_PERIOD_MINUTES[window_id],
        "periods": periods,
        "remaining_percent": window.get("remaining_percent") if isinstance(window, dict) else None,
        "points": points,
    }


def build_opencode_monthly_window(
    payload: dict[str, Any],
    snapshots: list[dict[str, Any]],
    *,
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    """Compatibility wrapper for callers that only consume the monthly window."""

    return build_opencode_window_history(payload, snapshots, "monthly", now=now)


def build_opencode_window_histories(
    payload: dict[str, Any],
    snapshots: list[dict[str, Any]],
    *,
    now: dt.datetime | None = None,
    latest_at: str = "",
) -> dict[str, dict[str, Any]]:
    """Return every available window history under its stable id."""

    available = _window_by_id(payload)
    history_ids = {
        window_id
        for window_id in _WINDOW_ORDER
        if window_id in available or any(isinstance(item, dict) and item.get(window_id) is not None for item in snapshots)
    }
    return {
        window_id: build_opencode_window_history(
            payload, snapshots, window_id, now=now, latest_at=latest_at
        )
        for window_id in _WINDOW_ORDER
        if window_id in history_ids
    }


def save_opencode_usage_snapshot(
    payload: dict[str, Any],
    observed_at: dt.datetime,
    *,
    path: Path | None = None,
) -> dict[str, Any]:
    resolved_path = path or get_opencode_usage_snapshot_path()
    data = {
        "version": 1,
        "observed_at": observed_at.replace(microsecond=0).isoformat(),
        "payload": payload,
        "last_error": "",
        "last_error_at": "",
    }
    return _write_opencode_usage_snapshot(resolved_path, data)


def record_opencode_usage_failure(
    error: str,
    failed_at: dt.datetime,
    *,
    path: Path | None = None,
) -> dict[str, Any]:
    """Remember the latest failed probe next to the last successful reading."""

    resolved_path = path or get_opencode_usage_snapshot_path()
    current = load_opencode_usage_snapshot(path=resolved_path)
    data = {
        "version": 1,
        "observed_at": current["observed_at"],
        "payload": current["payload"],
        "last_error": error or "额度采集不可用",
        "last_error_at": failed_at.replace(microsecond=0).isoformat(),
    }
    return _write_opencode_usage_snapshot(resolved_path, data)


def _write_opencode_usage_snapshot(resolved_path: Path, data: dict[str, Any]) -> dict[str, Any]:
    resolved_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = resolved_path.with_suffix(f"{resolved_path.suffix}.{os.getpid()}.tmp")
    temp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp_path, resolved_path)
    return data


def load_opencode_usage_snapshot(*, path: Path | None = None) -> dict[str, Any]:
    resolved_path = path or get_opencode_usage_snapshot_path()
    empty = {"observed_at": "", "payload": {}, "last_error": "", "last_error_at": ""}
    if not resolved_path.exists():
        return empty
    try:
        data = json.loads(resolved_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return empty
    if not isinstance(data, dict):
        return empty
    payload = {**data.get("payload", {})} if isinstance(data.get("payload"), dict) else {}
    if payload:
        # Cached payloads from the first implementation predate stable ids. Fill
        # them on read so API clients never need label-based identity for new data.
        payload["windows"] = [
            {**item, "id": item.get("id") or _window_id(item)}
            for item in (payload.get("windows") or [])
            if isinstance(item, dict)
        ]
    return {
        "observed_at": str(data.get("observed_at") or ""),
        "payload": payload,
        "last_error": str(data.get("last_error") or ""),
        "last_error_at": str(data.get("last_error_at") or ""),
    }


def collect_opencode_usage_snapshot(*, now: dt.datetime | None = None) -> dict[str, Any]:
    payload = read_opencode_go_usage()
    observed_at = (now or dt.datetime.now()).replace(microsecond=0)
    # Keep the last successful reading: an unavailable probe must not overwrite a
    # good snapshot, so the page can still fall back to it.
    if payload.get("available"):
        save_opencode_usage_snapshot(payload, observed_at)
        record_opencode_usage_snapshot(payload, observed_at)
    else:
        record_opencode_usage_failure(str(payload.get("error") or ""), observed_at)
    return {"observed_at": observed_at.isoformat(), "payload": payload}


def read_opencode_go_usage(*, timeout_seconds: float = _OPENCODE_GO_TIMEOUT_SECONDS) -> dict[str, Any]:
    key = read_opencode_go_key()
    if not key:
        return {"available": False, "windows": [], "error": "未找到 OpenCode Go 凭证"}

    try:
        response = requests.get(
            OPENCODE_GO_USAGE_URL,
            headers={"Authorization": f"Bearer {key}"},
            timeout=timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else None
        if status == 401:
            message = "opencode-go key 已过期，需在 OpenCode Console 新建 key 后替换"
        elif status == 403:
            message = "opencode-go key 无权限或已失效，需在 OpenCode Console 新建 key 后替换"
        else:
            message = f"读取 OpenCode Go 用量失败：{exc}"
        return {"available": False, "windows": [], "error": message.replace(key, "***")}
    except (requests.RequestException, ValueError) as exc:
        return {"available": False, "windows": [], "error": f"读取 OpenCode Go 用量失败：{exc}".replace(key, "***")}

    try:
        windows = parse_opencode_go_usage(payload)
    except OpenCodeUsageError as exc:
        return {"available": False, "windows": [], "error": str(exc)}
    return {"available": True, "windows": windows, "error": ""}
