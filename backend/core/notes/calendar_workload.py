"""Keep the Codex calendar archive separate from the live Lingnet provider."""
from datetime import date, datetime
import logging
from math import isfinite
from pathlib import Path
import time
from typing import TypedDict
from zoneinfo import ZoneInfo

from sqlmodel import Session, select

from backend.models import AppSetting, UserDevice

_TIMEZONE = "Asia/Shanghai"
# Calendar moved to Lingnet on this Shanghai calendar day. The legacy browser
# cache stored completed days, so November 17 is its last eligible day.
_LINGNET_FIRST_DAY = date(2026, 11, 18)

logger = logging.getLogger(__name__)


class CalendarWorkloadSnapshot(TypedDict):
    timezone: str
    archived_day_seconds: dict[str, float]
    lingnet_day_seconds: dict[str, float]
    lingnet_available: bool


def _archive_key(owner_id: int) -> str:
    return f"notes.calendar.codex-workload-archive.v1:{owner_id}"


def _legacy_days(values: object) -> dict[str, float]:
    days = {}
    if not isinstance(values, dict):
        return days
    for day, seconds in values.items():
        if not isinstance(day, str) or not isinstance(seconds, (int, float)) or isinstance(seconds, bool):
            continue
        try:
            parsed = date.fromisoformat(day)
        except ValueError:
            continue
        if day == parsed.isoformat() and parsed < _LINGNET_FIRST_DAY and isfinite(seconds) and seconds > 0:
            days[day] = seconds
    return days


def archive_codex_calendar_workload(
    session: Session, *, owner_id: int, browser_cache: dict | None = None,
) -> dict:
    """Freeze existing Codex statistics once for an authorized local owner.

    Local callers must resolve the owner before invoking this migration. Reads
    persisted turns only; no source files, remote calls or cache refresh.
    """
    from backend.core.codex.sessions import read_cached_codex_calendar_days

    key = _archive_key(owner_id)
    existing = session.get(AppSetting, key)
    if existing is not None:
        return existing.value

    entries = session.exec(select(UserDevice).where(UserDevice.user_id == owner_id)).all()
    end = datetime.combine(_LINGNET_FIRST_DAY, datetime.min.time(), tzinfo=ZoneInfo(_TIMEZONE)).timestamp()
    browser_devices = {}
    if browser_cache and browser_cache.get("version") == 2 and browser_cache.get("timezone") == _TIMEZONE:
        if isinstance(browser_cache.get("devices"), dict):
            browser_devices = browser_cache["devices"]

    devices: dict[str, dict[str, float]] = {}
    local_entries = [entry for entry in entries if entry.mode == "local"]
    local_ids = {"__local_codex__"}
    for entry in local_entries:
        local_ids.update((entry.entry_id, entry.device_id))
    targets = [("__local_codex__", None, local_ids)]
    targets.extend(
        (entry.device_id, entry.entry_id, {entry.entry_id})
        for entry in entries if entry.mode == "remote"
    )
    for device_id, entry_id, legacy_keys in targets:
        days = read_cached_codex_calendar_days(session, device_entry_id=entry_id, end_at=end)
        recorded_days = {}
        for legacy_key in sorted(legacy_keys):
            record = browser_devices.get(legacy_key)
            if not isinstance(record, dict):
                continue
            for day, seconds in _legacy_days(record.get("days")).items():
                recorded_days[day] = max(recorded_days.get(day, 0), seconds)
        # Where available, keep the exact numbers that the calendar displayed.
        target_days = devices.setdefault(device_id, {})
        for day, seconds in {**days, **recorded_days}.items():
            target_days[day] = max(target_days.get(day, 0), seconds)

    archive = {
        "timezone": _TIMEZONE,
        "lingnet_first_day": _LINGNET_FIRST_DAY.isoformat(),
        "devices": {device: days for device, days in devices.items() if days},
    }
    if archive["devices"]:
        session.add(AppSetting(key=key, value=archive, updated_at=time.time()))
        session.commit()
    return archive


def read_calendar_workload_snapshot(
    session: Session, *, owner_id: int, lingnet_directory: Path,
) -> CalendarWorkloadSnapshot:
    """Read daily aggregates for one owner from the archive and Lingnet."""
    from lingnet.workload import export_workload

    archived = session.get(AppSetting, _archive_key(owner_id))
    codex_days: dict[str, float] = {}
    for days in (archived.value.get("devices", {}) if archived else {}).values():
        for day, seconds in _legacy_days(days).items():
            codex_days[day] = codex_days.get(day, 0) + seconds

    try:
        lingnet_days = export_workload(lingnet_directory, owner_id=str(owner_id))["day_seconds"]
        lingnet_available = True
    except Exception:
        logger.exception("Could not read Lingnet calendar workload for owner %s", owner_id)
        lingnet_days = {}
        lingnet_available = False

    return {
        "timezone": _TIMEZONE,
        "archived_day_seconds": codex_days,
        "lingnet_day_seconds": lingnet_days,
        "lingnet_available": lingnet_available,
    }


def project_calendar_workload(snapshot: CalendarWorkloadSnapshot) -> dict:
    """Preserve the public response for direct Python callers and gateway rollback."""
    archived = snapshot["archived_day_seconds"]
    return {
        "source": "calendar",
        "timezone": snapshot["timezone"],
        # Archived totals take precedence on overlapping dates to avoid counting a run twice.
        "day_seconds": {**snapshot["lingnet_day_seconds"], **archived},
        "codex_history_days": sorted(archived),
        "lingnet_available": snapshot["lingnet_available"],
    }


def calendar_workload(session: Session, *, owner_id: int, lingnet_directory: Path) -> dict:
    return project_calendar_workload(
        read_calendar_workload_snapshot(session, owner_id=owner_id, lingnet_directory=lingnet_directory),
    )
