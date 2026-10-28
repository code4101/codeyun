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
    windows = _window_by_label(payload)
    monthly = windows.get("每月") or {}
    observed_text = observed_at.replace(microsecond=0).isoformat()
    bucket = _history_bucket(observed_at)
    record = {
        "date": observed_at.date().isoformat(),
        "observed_at": observed_text,
        "bucket": bucket,
        "rolling": (windows.get("5 小时") or {}).get("remaining_percent"),
        "weekly": (windows.get("每周") or {}).get("remaining_percent"),
        "monthly": monthly.get("remaining_percent"),
        "monthly_reset_at": str(monthly.get("reset_at") or ""),
    }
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


def _build_monthly_periods(
    snapshots: list[dict[str, Any]],
    end: dt.datetime | None,
) -> list[dict[str, str]]:
    """Recent distinct monthly cycles as ``{start_at, reset_at}``, oldest first.

    The usage API only exposes ``resetsAt``; each cycle's ``start_at`` is its own
    reset minus one calendar month, so a cycle's end is never reused as the next
    cycle's start (a lapsed subscription leaves a gap between cycles).
    """

    if end is None:
        return []
    moments: list[dt.datetime] = [end]
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            continue
        moment = _parse_timestamp(snapshot.get("monthly_reset_at"))
        if moment is None or moment > end:
            continue
        if any(abs(moment - known) < _OPENCODE_RESET_MERGE for known in moments):
            continue
        moments.append(moment)
    moments.sort()
    moments = moments[-_OPENCODE_MONTHLY_WINDOW_PERIODS:]
    return [
        {"start_at": _month_before(moment).isoformat(), "reset_at": moment.isoformat()}
        for moment in moments
    ]


def build_opencode_monthly_window(
    payload: dict[str, Any],
    snapshots: list[dict[str, Any]],
    *,
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    """Plot the monthly plan balance for the current and previous reset cycles.

    ``periods`` lists each cycle's own ``{start_at, reset_at}`` (calendar month)
    for the even-burn reference lines; points outside every cycle are dropped and
    a ``None`` point breaks the line between cycles.  The axis always covers the
    current moment, so a freshly started cycle with a single point still plots.
    """

    monthly = _window_by_label(payload).get("每月") if isinstance(payload, dict) else None
    reset = _parse_timestamp(monthly.get("reset_at")) if isinstance(monthly, dict) else None
    periods = _build_monthly_periods(snapshots, reset)
    ranges = [
        (dt.datetime.fromisoformat(item["start_at"]), dt.datetime.fromisoformat(item["reset_at"]))
        for item in periods
    ]

    points_by_range: dict[int, list[dict[str, Any]]] = {}
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            continue
        try:
            remaining = int(snapshot.get("monthly"))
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
    points: list[dict[str, Any]] = []
    for index in sorted(points_by_range):
        group = sorted(points_by_range[index], key=lambda item: item["at"])
        if points and index >= 0:
            points.append({"at": ranges[index - 1][1].isoformat(), "remaining_percent": None})
        points.extend(group)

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

    return {
        "name": "OpenCode Go 套餐余额",
        "window_start": start.isoformat(),
        "window_end": axis_end.isoformat(),
        "reset_at": reset.isoformat() if reset else "",
        "period_minutes": _OPENCODE_MONTHLY_WINDOW_DAYS * 24 * 60,
        "periods": periods,
        "remaining_percent": monthly.get("remaining_percent") if isinstance(monthly, dict) else None,
        "points": points,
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
    payload = data.get("payload")
    return {
        "observed_at": str(data.get("observed_at") or ""),
        "payload": payload if isinstance(payload, dict) else {},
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
