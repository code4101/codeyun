"""Read the local OpenCode Go plan usage through its official API.

opencode stores the ``opencode-go`` API key in its own auth file; the official
usage endpoint returns the rolling (5h), weekly and monthly quota windows.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import threading
import time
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

# The same OpenCode Go key may appear as a provider-level resource and as a
# key-level resource. Quota identity is the credential, not the resource id.
_ACCOUNT_CACHE_SECONDS = 5.0
_account_cache: tuple[float, list[dict[str, Any]]] = (0.0, [])
_account_cache_guard = threading.Lock()


class OpenCodeUsageError(RuntimeError):
    """Raised when the OpenCode Go usage response cannot be parsed."""


def credential_id_for_key(key: str) -> str:
    """Stable, non-reversible identity used for per-account snapshot files."""

    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def _label_sort_key(label: str) -> tuple[tuple[int, int, str], ...]:
    """Natural ordering so Go1 stays left of Go2 regardless of resource order."""

    return tuple(
        (0, int(part), "") if part.isdigit() else (1, 0, part.casefold())
        for part in re.split(r"(\d+)", label or "")
    )


def invalidate_opencode_accounts_cache() -> None:
    global _account_cache
    with _account_cache_guard:
        _account_cache = (0.0, [])


def list_opencode_go_accounts(*, refresh: bool = False) -> list[dict[str, Any]]:
    """Configured OpenCode Go credentials, one entry per distinct API key.

    OpenCode Go is the same upstream type for a Google login and a GitHub login,
    but their quota counters are independent. A credential therefore owns its
    own snapshot/history branch; resource ids only point at that branch. When no
    resource is configured, fall back to OpenCode CLI's auth.json so a single
    account keeps working exactly as before.
    """

    global _account_cache
    now = time.monotonic()
    with _account_cache_guard:
        cached_at, cached = _account_cache
        if not refresh and cached_at and now - cached_at < _ACCOUNT_CACHE_SECONDS:
            return [{**account} for account in cached]

    try:
        from backend.core.ai.providers.balances import balance_provider_for
        from backend.core.ai.resource_service import list_model_resource_credentials

        resources = list_model_resource_credentials(provider_id="opencode-go")
    except Exception:  # noqa: BLE001 - quota page must stay usable without the host DB
        resources = []

    accounts: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in resources:
        if item.get("disabled"):
            continue
        if balance_provider_for(str(item.get("base_url") or "")) != "opencode-go":
            continue
        key = str(item.get("api_key") or "").strip()
        if not key:
            continue
        credential_id = credential_id_for_key(key)
        if credential_id in seen:
            continue
        seen.add(credential_id)
        accounts.append({
            "resource": str(item.get("id") or ""),
            "label": str(item.get("label") or "OpenCode Go"),
            "credential_id": credential_id,
            "key": key,
        })

    if not accounts:
        key = read_opencode_go_key()
        if key:
            accounts.append({
                "resource": "",
                "label": "OpenCode Go",
                "credential_id": credential_id_for_key(key),
                "key": key,
            })

    accounts.sort(key=lambda account: _label_sort_key(account["label"]))
    # Stamp after scanning credentials: using the pre-scan timestamp made a
    # slow build appear already stale and caused the next call to rescan.
    built_at = time.monotonic()
    with _account_cache_guard:
        _account_cache = (built_at, accounts)
    return [{**account} for account in accounts]


def find_opencode_go_account(resource_id: str) -> dict[str, Any] | None:
    return next(
        (account for account in list_opencode_go_accounts() if account["resource"] == resource_id),
        None,
    )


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


def get_opencode_usage_snapshot_path(*, credential_id: str = "") -> Path:
    base = get_settings().data_dir / "codex"
    if credential_id:
        return base / "opencode_usage" / f"{credential_id}.json"
    return base / "opencode_usage.json"


def get_opencode_usage_history_path(*, credential_id: str = "") -> Path:
    base = get_settings().data_dir / "codex"
    if credential_id:
        return base / "opencode_usage_history" / f"{credential_id}.json"
    return base / "opencode_usage_history.json"


def get_opencode_account_branches_path() -> Path:
    """Map stable resource cards to their latest credential branch."""

    return get_opencode_usage_snapshot_path(credential_id="__branches__").parent / "account_branches.json"


def _resolve_snapshot_path(path: Path | None, credential_id: str) -> Path:
    if path:
        return path
    # Keep the zero-argument call for legacy callers/tests that patch the path
    # resolver; a credential-specific path is only requested when needed.
    return get_opencode_usage_snapshot_path(credential_id=credential_id) if credential_id else get_opencode_usage_snapshot_path()


def _resolve_history_path(path: Path | None, credential_id: str) -> Path:
    if path:
        return path
    return get_opencode_usage_history_path(credential_id=credential_id) if credential_id else get_opencode_usage_history_path()


def read_opencode_usage_history(
    *, path: Path | None = None, credential_id: str = ""
) -> list[dict[str, Any]]:
    resolved_path = _resolve_history_path(path, credential_id)
    if not resolved_path.exists():
        return []
    try:
        payload = json.loads(resolved_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    snapshots = payload.get("snapshots") if isinstance(payload, dict) else None
    return [item for item in (snapshots or []) if isinstance(item, dict)]


def _write_opencode_usage_history(path: Path, snapshots: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(f"{path.suffix}.{os.getpid()}.tmp")
    temp_path.write_text(
        json.dumps({"version": 1, "snapshots": snapshots}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(temp_path, path)


def record_opencode_usage_snapshot(
    payload: dict[str, Any],
    observed_at: dt.datetime,
    *,
    path: Path | None = None,
    credential_id: str = "",
) -> dict[str, Any]:
    resolved_path = _resolve_history_path(path, credential_id)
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
    _write_opencode_usage_history(resolved_path, snapshots)
    return record


def migrate_legacy_opencode_history(
    accounts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Seed the historical account from the pre-dual-account history file.

    Before credentials were split, the legacy history held the only account. The
    legacy file is still mirrored for the active CLI key, so after a second
    account is added it can also contain a few readings from that account. Pick
    the account whose current monthly reset appears most often in the legacy
    file, then exclude every other account's current reset cycle. The merge is
    keyed by bucket, so repeated collection is idempotent.
    """

    if accounts is None:
        accounts = list_opencode_go_accounts(refresh=True)
    if len(accounts) < 2:
        return {"migrated": 0}
    legacy = read_opencode_usage_history()
    if not legacy:
        return {"migrated": 0}

    histories = {
        account["credential_id"]: read_opencode_usage_history(
            credential_id=account["credential_id"]
        )
        for account in accounts
    }
    reset_days: dict[str, str] = {}
    for account in accounts:
        credential_id = account["credential_id"]
        snapshot = load_opencode_usage_snapshot(credential_id=credential_id)
        windows = _window_by_id(snapshot.get("payload") or {})
        day = _reset_day((windows.get("monthly") or {}).get("reset_at"))
        if not day:
            day = next(
                (
                    _reset_day(item.get("monthly_reset_at"))
                    for item in reversed(histories[credential_id])
                    if _reset_day(item.get("monthly_reset_at"))
                ),
                "",
            )
        if day:
            reset_days[credential_id] = day

    counts = {
        credential_id: sum(
            1 for item in legacy
            if _reset_day(item.get("monthly_reset_at")) == day
        )
        for credential_id, day in reset_days.items()
    }
    legacy_id = max(counts, key=counts.get) if counts else ""
    if not legacy_id or counts[legacy_id] == 0:
        return {"migrated": 0}

    foreign_days = {
        day for credential_id, day in reset_days.items()
        if credential_id != legacy_id
    }
    selected = [
        item for item in legacy
        if _reset_day(item.get("monthly_reset_at")) not in foreign_days
    ]
    merged = {
        str(item.get("bucket") or item.get("observed_at") or item.get("date") or ""): item
        for item in histories[legacy_id]
    }
    before = len(merged)
    for item in selected:
        key = str(item.get("bucket") or item.get("observed_at") or item.get("date") or "")
        if key:
            merged[key] = item
    snapshots = sorted(
        merged.values(),
        key=lambda item: str(item.get("observed_at") or item.get("date") or ""),
    )
    if len(snapshots) == before:
        return {"migrated": 0, "credential_id": legacy_id, "snapshots": before}

    _write_opencode_usage_history(get_opencode_usage_history_path(credential_id=legacy_id), snapshots)
    return {
        "migrated": len(snapshots) - before,
        "credential_id": legacy_id,
        "snapshots": len(snapshots),
    }


def _read_opencode_account_branches() -> dict[str, str]:
    path = get_opencode_account_branches_path()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    resources = payload.get("resources") if isinstance(payload, dict) else None
    if not isinstance(resources, dict):
        return {}
    return {
        str(resource): str(credential_id)
        for resource, credential_id in resources.items()
        if str(resource).strip() and str(credential_id).strip()
    }


def _write_opencode_account_branches(branches: dict[str, str]) -> None:
    path = get_opencode_account_branches_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(f"{path.suffix}.{os.getpid()}.tmp")
    temp_path.write_text(
        json.dumps({"version": 1, "resources": branches}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    os.replace(temp_path, path)


def _monthly_reset_from_payload(payload: dict[str, Any]) -> str:
    return str((_window_by_id(payload or {}).get("monthly") or {}).get("reset_at") or "")


def _monthly_reset_from_history(history: list[dict[str, Any]]) -> str:
    return next(
        (
            str(item.get("monthly_reset_at") or "")
            for item in reversed(history)
            if str(item.get("monthly_reset_at") or "")
        ),
        "",
    )


def _history_record_key(item: dict[str, Any]) -> str:
    return str(item.get("bucket") or item.get("observed_at") or item.get("date") or "")


def _history_record_order(item: dict[str, Any]) -> str:
    return str(item.get("observed_at") or item.get("date") or "")


def _merge_opencode_branch_history(
    previous_credential_id: str,
    credential_id: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Copy history from a rotated key only when both keys expose the same monthly cycle."""

    if not previous_credential_id or previous_credential_id == credential_id:
        return {"same_account": True, "migrated": 0}
    previous_snapshot = load_opencode_usage_snapshot(credential_id=previous_credential_id)
    previous_history = read_opencode_usage_history(credential_id=previous_credential_id)
    previous_reset = _monthly_reset_from_payload(previous_snapshot.get("payload") or {})
    if not previous_reset:
        previous_reset = _monthly_reset_from_history(previous_history)
    current_reset = _monthly_reset_from_payload(payload)
    previous_moment = _parse_timestamp(previous_reset)
    current_moment = _parse_timestamp(current_reset)
    if not previous_moment or not current_moment or previous_moment != current_moment:
        return {"same_account": False, "migrated": 0}

    current_history = read_opencode_usage_history(credential_id=credential_id)
    merged = {
        _history_record_key(item): item
        for item in previous_history
        if _history_record_key(item)
    }
    for item in current_history:
        key = _history_record_key(item)
        if not key:
            continue
        existing = merged.get(key)
        if existing is None or _history_record_order(item) >= _history_record_order(existing):
            merged[key] = item
    snapshots = sorted(merged.values(), key=_history_record_order)
    if snapshots != current_history:
        _write_opencode_usage_history(
            get_opencode_usage_history_path(credential_id=credential_id), snapshots
        )
    return {
        "same_account": True,
        "migrated": max(0, len(snapshots) - len(current_history)),
        "snapshots": len(snapshots),
    }


def reconcile_opencode_account_branch(
    account: dict[str, Any],
    payload: dict[str, Any],
    *,
    previous_credential_id: str | None = None,
) -> dict[str, Any]:
    """Keep a resource's quota history when its API key changes on the same account."""

    resource = str(account.get("resource") or "").strip()
    credential_id = str(account.get("credential_id") or "").strip()
    if not resource or not credential_id or not payload.get("available"):
        return {"previous_credential_id": "", "credential_id": credential_id, "migrated": 0}

    branches = _read_opencode_account_branches()
    previous = (
        str(previous_credential_id or "")
        if previous_credential_id is not None
        else branches.get(resource, "")
    )
    merged = _merge_opencode_branch_history(previous, credential_id, payload)
    if branches.get(resource) != credential_id:
        branches[resource] = credential_id
        _write_opencode_account_branches(branches)
    return {
        "previous_credential_id": previous,
        "credential_id": credential_id,
        **merged,
    }


def _reset_day(raw: Any) -> str:
    moment = _parse_timestamp(raw)
    return moment.date().isoformat() if moment else ""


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


def _is_current_window_reset(
    window_id: str,
    reset: dt.datetime,
    current: dt.datetime,
) -> bool:
    """Whether a reset timestamp can describe the cycle containing ``current``."""

    start = _window_cycle_start(window_id, reset)
    return (
        start - _OPENCODE_POINT_BOUNDARY_MERGE
        <= current
        <= reset + _OPENCODE_POINT_BOUNDARY_MERGE
    )


def _resolve_window_reset(
    window: dict[str, Any] | None,
    snapshots: list[dict[str, Any]],
    window_id: str,
    current: dt.datetime,
) -> dt.datetime | None:
    """Resolve the reset of the current cycle from the probe or its history.

    The live payload is authoritative. If it lacks a reset, the latest sample
    supplies one only when its observation and reset describe the current cycle.
    A stale reset from a finished cycle is ignored so old data cannot return.
    """

    payload_reset = _parse_timestamp(window.get("reset_at")) if isinstance(window, dict) else None
    if payload_reset is not None and _is_current_window_reset(window_id, payload_reset, current):
        return payload_reset

    reset_key = _WINDOW_RESET_KEYS[window_id]
    candidates: list[tuple[dt.datetime, dt.datetime]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            continue
        observed = _parse_timestamp(snapshot.get("observed_at")) or _parse_timestamp(snapshot.get("date"))
        reset = _parse_timestamp(snapshot.get(reset_key))
        if observed is None or reset is None:
            continue
        start = _window_cycle_start(window_id, reset)
        observed_in_cycle = (
            start - _OPENCODE_POINT_BOUNDARY_MERGE
            <= observed
            <= reset + _OPENCODE_POINT_BOUNDARY_MERGE
        )
        if observed_in_cycle and _is_current_window_reset(window_id, reset, current):
            candidates.append((observed, reset))
    return max(candidates, default=(current, None), key=lambda item: item[0])[1]


def _build_window_periods(
    reset: dt.datetime | None,
    window_id: str,
) -> list[dict[str, str]]:
    """The current reset cycle for one window.

    The usage API exposes ``resetsAt``. A rolling/weekly start is its reset minus
    the fixed window length; a monthly start is one calendar month earlier.
    Historical cycles stay out of the chart.
    """

    if reset is None:
        return []
    return [
        {
            "start_at": _window_cycle_start(window_id, reset).isoformat(),
            "reset_at": reset.isoformat(),
        }
    ]


def _build_monthly_periods(
    snapshots: list[dict[str, Any]],
    end: dt.datetime | None,
) -> list[dict[str, str]]:
    del snapshots
    return _build_window_periods(end, "monthly")


def build_opencode_window_history(
    payload: dict[str, Any],
    snapshots: list[dict[str, Any]],
    window_id: str,
    *,
    now: dt.datetime | None = None,
    latest_at: str = "",
) -> dict[str, Any]:
    """Plot one quota window's current reset cycle.

    ``periods`` contains the current ``{start_at, reset_at}`` cycle so the
    even-burn reference follows OpenCode's cadence. Samples from finished cycles
    are removed. The axis covers the current cycle when its reset is known and
    the current moment when it is not, allowing a newly reset window to render
    from its first successful probe without retaining old data.
    """

    if window_id not in _WINDOW_ORDER:
        raise ValueError(f"unknown OpenCode quota window: {window_id}")
    window = _window_by_id(payload).get(window_id)
    current = _to_utc(now or dt.datetime.now())
    reset = _resolve_window_reset(window, snapshots, window_id, current)
    periods = _build_window_periods(reset, window_id)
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
        if not ranges or index < 0:
            continue
        snapshot_reset = _parse_timestamp(snapshot.get(_WINDOW_RESET_KEYS[window_id]))
        if (
            snapshot_reset is not None
            and abs(snapshot_reset - ranges[index][1]) >= _OPENCODE_RESET_MERGE
        ):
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
    if ranges and latest_moment is not None and latest_remaining is not None:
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

    points = sorted(points_by_range.get(0, []), key=lambda item: item["at"])
    start = ranges[0][0] if ranges else current
    axis_end = max(current, ranges[0][1]) if ranges else current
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
    credential_id: str = "",
) -> dict[str, Any]:
    resolved_path = _resolve_snapshot_path(path, credential_id)
    data = {
        "version": 1,
        "observed_at": observed_at.replace(microsecond=0).isoformat(),
        "payload": payload,
        "last_error": "",
        "last_error_at": "",
        "credential_id": credential_id,
    }
    return _write_opencode_usage_snapshot(resolved_path, data)


def record_opencode_usage_failure(
    error: str,
    failed_at: dt.datetime,
    *,
    path: Path | None = None,
    credential_id: str = "",
) -> dict[str, Any]:
    """Remember the latest failed probe next to the last successful reading."""

    resolved_path = _resolve_snapshot_path(path, credential_id)
    current = load_opencode_usage_snapshot(path=resolved_path)
    data = {
        "version": 1,
        "observed_at": current["observed_at"],
        "payload": current["payload"],
        "last_error": error or "额度采集不可用",
        "last_error_at": failed_at.replace(microsecond=0).isoformat(),
        "credential_id": credential_id,
    }
    return _write_opencode_usage_snapshot(resolved_path, data)


def _write_opencode_usage_snapshot(resolved_path: Path, data: dict[str, Any]) -> dict[str, Any]:
    resolved_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = resolved_path.with_suffix(f"{resolved_path.suffix}.{os.getpid()}.tmp")
    temp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp_path, resolved_path)
    return data


def load_opencode_usage_snapshot(
    *, path: Path | None = None, credential_id: str = ""
) -> dict[str, Any]:
    resolved_path = _resolve_snapshot_path(path, credential_id)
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
        "credential_id": str(data.get("credential_id") or ""),
    }


_EXHAUSTED_WINDOW_STATUSES = frozenset({"rate-limited", "exhausted", "depleted"})


def _opencode_go_snapshot_status(
    credential_id: str, *, now: dt.datetime | None = None
) -> dict[str, Any]:
    """Classify one credential from its stored quota windows without a probe.

    ``payload.available`` only records that the usage endpoint was readable. A
    credential is exhausted only when a concrete window is at zero (or reports
    a rate-limit status) and its reset has not passed yet. Missing or fully
    expired windows stay unknown/available so stale data cannot block traffic.
    """

    snapshot = load_opencode_usage_snapshot(credential_id=credential_id)
    payload = snapshot.get("payload") or {}
    observed_at = str(snapshot.get("observed_at") or "")
    current = _to_utc(now or dt.datetime.now())
    if payload.get("is_available") is False:
        return {
            "state": "exhausted",
            "observed_at": observed_at,
            "reason": "已确认额度不足",
            "reset_at": "",
            "blocking_window": "",
        }

    windows = [item for item in payload.get("windows") or [] if isinstance(item, dict)]
    if not windows:
        return {
            "state": "unknown",
            "observed_at": observed_at,
            "reason": "尚无有效额度结果",
            "reset_at": "",
            "blocking_window": "",
        }

    blocking: list[tuple[dict[str, Any], dt.datetime | None]] = []
    numeric = False
    for window in windows:
        try:
            remaining = float(window.get("remaining_percent"))
        except (TypeError, ValueError):
            continue
        numeric = True
        reset = _parse_timestamp(window.get("reset_at"))
        if reset is not None and reset <= current:
            continue
        status = str(window.get("status") or "").strip().lower()
        if remaining <= 0 or status in _EXHAUSTED_WINDOW_STATUSES:
            blocking.append((window, reset))

    if blocking:
        resets = [reset for _window, reset in blocking if reset is not None]
        reset_at = max(resets).isoformat() if resets else ""
        labels = [
            str(window.get("label") or _WINDOW_LABELS.get(_window_id(window), "")).strip()
            for window, _reset in blocking
        ]
        label = next((item for item in labels if item), "额度")
        return {
            "state": "exhausted",
            "observed_at": observed_at,
            "reason": f"{label}已用完" if label != "额度" else "额度已用完",
            "reset_at": reset_at,
            "blocking_window": _window_id(blocking[0][0]),
        }
    if numeric:
        return {
            "state": "available",
            "observed_at": observed_at,
            "reason": "",
            "reset_at": "",
            "blocking_window": "",
        }
    return {
        "state": "unknown",
        "observed_at": observed_at,
        "reason": "尚无有效额度结果",
        "reset_at": "",
        "blocking_window": "",
    }


def opencode_go_resource_quota_state(
    resource_id: str, *, now: dt.datetime | None = None
) -> dict[str, Any] | None:
    """Quota state of one configured OpenCode Go resource, or None for others."""

    resource_id = str(resource_id or "").strip()
    if not resource_id:
        return None
    account = find_opencode_go_account(resource_id)
    if account is None:
        return None
    status = _opencode_go_snapshot_status(account["credential_id"], now=now)
    return {
        "resource": account["resource"],
        "label": account["label"],
        "credential_id": account["credential_id"],
        **status,
    }


def _credential_selection(
    *,
    key: str,
    resource: str = "",
    label: str = "",
    fallback: bool = False,
    status: dict[str, Any] | None = None,
) -> dict[str, Any]:
    status = status or {}
    return {
        "key": key,
        "resource": resource,
        "label": label,
        "credential_id": credential_id_for_key(key) if key else "",
        "state": str(status.get("state") or ("unknown" if key else "missing")),
        "reason": str(status.get("reason") or ""),
        "reset_at": str(status.get("reset_at") or ""),
        "fallback": bool(fallback),
    }


def select_opencode_go_credential(
    *,
    preferred_resource: str = "",
    preferred_key: str = "",
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    """Choose an OpenCode Go credential, falling back only within Go accounts.

    The requested resource/key wins while its account has quota. When its
    snapshot proves exhaustion, another configured OpenCode Go credential is
    selected in natural account order (Go1 before Go2). Unknown snapshots keep
    the preferred key so tests, manual keys, and uncollected installs behave
    exactly as before. Official DeepSeek and other providers are never used.
    """

    preferred_resource = str(preferred_resource or "").strip()
    preferred_key = str(preferred_key or "").strip()
    accounts: list[dict[str, Any]] | None = None
    auth_key = preferred_key
    if preferred_resource and not auth_key:
        accounts = list_opencode_go_accounts()
        requested = next(
            (account for account in accounts if account.get("resource") == preferred_resource),
            None,
        )
        if requested is not None and requested.get("key"):
            status = _opencode_go_snapshot_status(str(requested["credential_id"]), now=now)
            if status["state"] != "exhausted":
                return _credential_selection(
                    key=str(requested["key"]),
                    resource=str(requested.get("resource") or preferred_resource),
                    label=str(requested.get("label") or ""),
                    status=status,
                )
        auth_key = read_opencode_go_key()
    elif not auth_key:
        auth_key = read_opencode_go_key()
    if auth_key:
        auth_status = _opencode_go_snapshot_status(credential_id_for_key(auth_key), now=now)
        if auth_status["state"] != "exhausted":
            return _credential_selection(
                key=auth_key, resource=preferred_resource, status=auth_status
            )

    accounts = accounts or list_opencode_go_accounts()
    ordered: list[dict[str, Any]] = []
    if preferred_resource:
        ordered.extend(account for account in accounts if account.get("resource") == preferred_resource)
    if auth_key:
        preferred_credential = credential_id_for_key(auth_key)
        ordered.extend(
            account for account in accounts
            if account.get("credential_id") == preferred_credential
        )
    ordered.extend(accounts)

    seen: set[str] = set()
    first_candidate: dict[str, Any] | None = None
    first_status: dict[str, Any] | None = None
    for account in ordered:
        credential_id = str(account.get("credential_id") or "")
        if not credential_id or credential_id in seen:
            continue
        seen.add(credential_id)
        key = str(account.get("key") or "")
        if not key:
            continue
        status = _opencode_go_snapshot_status(credential_id, now=now)
        candidate = _credential_selection(
            key=key,
            resource=str(account.get("resource") or ""),
            label=str(account.get("label") or ""),
            fallback=bool(auth_key and key != auth_key),
            status=status,
        )
        if first_candidate is None:
            first_candidate, first_status = candidate, status
        if status["state"] != "exhausted":
            return candidate

    if auth_key:
        status = _opencode_go_snapshot_status(credential_id_for_key(auth_key), now=now)
        return _credential_selection(key=auth_key, status=status)
    if first_candidate is not None:
        return first_candidate
    return _credential_selection(key="", status={"state": "missing", "reason": "未找到 OpenCode Go 凭证"})


def collect_opencode_usage_snapshot(*, now: dt.datetime | None = None) -> dict[str, Any]:
    """Legacy single-account probe for OpenCode CLI's active auth.json key."""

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


def _persist_opencode_account_reading(
    account: dict[str, Any],
    payload: dict[str, Any],
    observed_at: dt.datetime,
    *,
    mirror_legacy: bool,
    mirror_legacy_history: bool,
) -> None:
    credential_id = str(account.get("credential_id") or "")
    if payload.get("available"):
        save_opencode_usage_snapshot(
            payload, observed_at, credential_id=credential_id
        )
        record_opencode_usage_snapshot(
            payload, observed_at, credential_id=credential_id
        )
        if mirror_legacy:
            # OpenCode CLI / the legacy balance reader still look at the single
            # auth.json branch. Mirror only the credential CLI actually uses.
            save_opencode_usage_snapshot(payload, observed_at)
            if mirror_legacy_history:
                record_opencode_usage_snapshot(payload, observed_at)
    else:
        error = str(payload.get("error") or "")
        record_opencode_usage_failure(
            error, observed_at, credential_id=credential_id
        )
        if mirror_legacy:
            record_opencode_usage_failure(error, observed_at)


def collect_opencode_usage_accounts_snapshot(
    *, now: dt.datetime | None = None
) -> dict[str, Any]:
    """Probe every configured OpenCode Go credential independently.

    One expired key must not hide the other account's usage: each credential
    persists its own last success and error, while this aggregate result is used
    by the hourly job to decide whether any branch still needs a retry.
    """

    observed_at = (now or dt.datetime.now()).replace(microsecond=0)
    accounts = list_opencode_go_accounts(refresh=True)
    if not accounts:
        return {**collect_opencode_usage_snapshot(now=observed_at), "accounts": []}

    migrate_legacy_opencode_history(accounts)
    auth_credential = credential_id_for_key(read_opencode_go_key())
    results: list[dict[str, Any]] = []
    for account in accounts:
        payload = read_opencode_go_usage(key=account["key"])
        _persist_opencode_account_reading(
            account,
            payload,
            observed_at,
            mirror_legacy=account["credential_id"] == auth_credential,
            mirror_legacy_history=(
                len(accounts) == 1 and account["credential_id"] == auth_credential
            ),
        )
        if payload.get("available"):
            reconcile_opencode_account_branch(account, payload)
        results.append({
            "resource": account["resource"],
            "label": account["label"],
            "credential_id": account["credential_id"],
            "observed_at": observed_at.isoformat(),
            "payload": payload,
        })

    primary = next(
        (item for item in results if item["credential_id"] == auth_credential),
        results[0],
    )
    errors = [
        f"{item['label']}：{item['payload'].get('error')}"
        for item in results
        if item["payload"].get("error")
    ]
    payload = {
        **primary["payload"],
        "available": any(item["payload"].get("available") for item in results),
        "error": "；".join(errors),
    }
    return {
        "observed_at": observed_at.isoformat(),
        "payload": payload,
        "accounts": results,
    }


def read_opencode_go_usage(
    *,
    key: str = "",
    timeout_seconds: float = _OPENCODE_GO_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    key = key or read_opencode_go_key()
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
