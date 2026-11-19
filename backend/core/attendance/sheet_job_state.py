"""Persistent business progress for registration matching and clock-in detection.

Local Job owns scheduling, resource leases and worker cancellation. This provider
owns the legacy business-state JSON files, their in-process locks and fallback
maps; API aliases reference the same objects. Writes use atomic file replacement,
not a cross-process read/modify/write transaction. Cancellation and finish retain
their original status precedence and delegation semantics.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import threading
import time
from typing import Any
from backend.core.settings import get_settings
from backend.core.jobs.local_runtime import request_local_job_cancel

NOTE_SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH = "registration_order_match"

NOTE_SHEET_CELL_ACTION_REGISTRATION_USER_MATCH = "registration_user_match"

NOTE_SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE = "registration_composite_update"

NOTE_SHEET_REGISTRATION_BACKGROUND_ACTIONS = {
    NOTE_SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH,
    NOTE_SHEET_CELL_ACTION_REGISTRATION_USER_MATCH,
    NOTE_SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE,
}

_REGISTRATION_MATCH_RUN_LOCK = threading.RLock()

_REGISTRATION_MATCH_RUNS: dict[str, dict[str, Any]] = {}

_REGISTRATION_MATCH_ACTIVE_BY_KEY: dict[tuple[int, str], str] = {}

_REGISTRATION_MATCH_TERMINAL_STATUSES = {"completed", "failed", "cancelled"}

_REGISTRATION_MATCH_ACTIVE_STATUSES = {"pending", "running"}

def _note_sheet_run_state_path(kind: str, run_id: str) -> Path:
    root = get_settings().data_dir / "local-jobs" / "business-state" / kind
    root.mkdir(parents=True, exist_ok=True)
    return root / f"{run_id}.json"

def _read_note_sheet_run_state(kind: str, run_id: str) -> dict[str, Any] | None:
    try:
        payload = json.loads(_note_sheet_run_state_path(kind, run_id).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    return payload if isinstance(payload, dict) else None

def _write_note_sheet_run_state(kind: str, run: dict[str, Any]) -> None:
    path = _note_sheet_run_state_path(kind, str(run.get("run_id") or ""))
    temporary = path.with_suffix(f".{os.getpid()}.{time.time_ns()}.tmp")
    temporary.write_text(json.dumps(run, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(temporary, path)

def _list_note_sheet_run_states(kind: str) -> list[dict[str, Any]]:
    root = _note_sheet_run_state_path(kind, "placeholder").parent
    runs = [
        payload
        for path in root.glob("*.json")
        if (payload := _read_note_sheet_run_state(kind, path.stem)) is not None
    ]
    return sorted(runs, key=lambda item: float(item.get("queued_at") or 0), reverse=True)

def _registration_match_run_key(sheet_id: int, action: str) -> tuple[int, str]:
    return int(sheet_id), str(action)

def _is_registration_match_run_active(run: dict[str, Any] | None) -> bool:
    return bool(run and run.get("status") in _REGISTRATION_MATCH_ACTIVE_STATUSES and not run.get("cancel_requested"))

def get_registration_match_run_snapshot(run_id: str) -> dict[str, Any] | None:
    with _REGISTRATION_MATCH_RUN_LOCK:
        run = _read_note_sheet_run_state("registration-match", run_id) or _REGISTRATION_MATCH_RUNS.get(run_id)
        return dict(run) if run else None

def get_active_registration_match_run_snapshot(sheet_id: int, action: str | None = None) -> dict[str, Any] | None:
    actions = {str(action)} if action else set(NOTE_SHEET_REGISTRATION_BACKGROUND_ACTIONS)
    return next(
        (
            dict(run)
            for run in _list_note_sheet_run_states("registration-match")
            if int(run.get("sheet_id") or 0) == int(sheet_id)
            and str(run.get("action") or "") in actions
            and _is_registration_match_run_active(run)
        ),
        None,
    )

def get_conflicting_registration_match_runs(sheet_id: int) -> list[dict[str, Any]]:
    return [
        dict(run)
        for run in _list_note_sheet_run_states("registration-match")
        if int(run.get("sheet_id") or 0) == int(sheet_id) and _is_registration_match_run_active(run)
    ]

def update_registration_match_run(run_id: str, **updates: Any) -> dict[str, Any] | None:
    with _REGISTRATION_MATCH_RUN_LOCK:
        run = _read_note_sheet_run_state("registration-match", run_id) or _REGISTRATION_MATCH_RUNS.get(run_id)
        if run is None:
            return None
        run.update(updates)
        _REGISTRATION_MATCH_RUNS[run_id] = run
        _write_note_sheet_run_state("registration-match", run)
        return dict(run)

def request_cancel_registration_match_run(run_id: str) -> None:
    now = time.time()
    with _REGISTRATION_MATCH_RUN_LOCK:
        run = _read_note_sheet_run_state("registration-match", run_id) or _REGISTRATION_MATCH_RUNS.get(run_id)
        if run is None or run.get("status") in _REGISTRATION_MATCH_TERMINAL_STATUSES:
            return
        run["cancel_requested"] = True
        run["status"] = "cancelled"
        run["finished_at"] = now
        run["message"] = "已请求停止并准备重新开始"
        key = _registration_match_run_key(int(run.get("sheet_id") or 0), str(run.get("action") or ""))
        if _REGISTRATION_MATCH_ACTIVE_BY_KEY.get(key) == run_id:
            _REGISTRATION_MATCH_ACTIVE_BY_KEY.pop(key, None)
        _REGISTRATION_MATCH_RUNS[run_id] = run
        _write_note_sheet_run_state("registration-match", run)
        if run.get("local_job_id"):
            try:
                request_local_job_cancel(str(run["local_job_id"]))
            except (KeyError, RuntimeError):
                pass

def is_registration_match_run_current(run_id: str) -> bool:
    with _REGISTRATION_MATCH_RUN_LOCK:
        run = _read_note_sheet_run_state("registration-match", run_id) or _REGISTRATION_MATCH_RUNS.get(run_id)
        if not run or run.get("cancel_requested"):
            return False
        return run.get("status") in _REGISTRATION_MATCH_ACTIVE_STATUSES

def finish_registration_match_run(run_id: str, status: str, *, message: str = "", error_message: str | None = None) -> None:
    now = time.time()
    with _REGISTRATION_MATCH_RUN_LOCK:
        run = _read_note_sheet_run_state("registration-match", run_id) or _REGISTRATION_MATCH_RUNS.get(run_id)
        if run is None:
            return
        if run.get("status") == "cancelled" and status != "failed":
            status = "cancelled"
        run["status"] = status
        run["finished_at"] = now
        if message:
            run["message"] = message
        if error_message:
            run["error_message"] = error_message
        key = _registration_match_run_key(int(run.get("sheet_id") or 0), str(run.get("action") or ""))
        if _REGISTRATION_MATCH_ACTIVE_BY_KEY.get(key) == run_id:
            _REGISTRATION_MATCH_ACTIVE_BY_KEY.pop(key, None)
        _REGISTRATION_MATCH_RUNS[run_id] = run
        _write_note_sheet_run_state("registration-match", run)

_CLOCKIN_LINK_DETECTION_RUN_LOCK = threading.Lock()

_CLOCKIN_LINK_DETECTION_RUNS: dict[str, dict[str, Any]] = {}

_CLOCKIN_LINK_DETECTION_ACTIVE_BY_SHEET: dict[int, str] = {}

_CLOCKIN_LINK_DETECTION_TERMINAL_STATUSES = {"completed", "failed", "cancelled"}

_CLOCKIN_LINK_DETECTION_ACTIVE_STATUSES = {"pending", "running"}

def _is_clockin_link_detection_run_active(run: dict[str, Any] | None) -> bool:
    return bool(run and run.get("status") in _CLOCKIN_LINK_DETECTION_ACTIVE_STATUSES and not run.get("cancel_requested"))

def get_clockin_link_detection_run_snapshot(run_id: str) -> dict[str, Any] | None:
    with _CLOCKIN_LINK_DETECTION_RUN_LOCK:
        run = _read_note_sheet_run_state("clockin-link-detection", run_id) or _CLOCKIN_LINK_DETECTION_RUNS.get(run_id)
        return dict(run) if run else None

def get_active_clockin_link_detection_run_snapshot(sheet_id: int) -> dict[str, Any] | None:
    return next(
        (
            dict(run)
            for run in _list_note_sheet_run_states("clockin-link-detection")
            if int(run.get("sheet_id") or 0) == int(sheet_id)
            and _is_clockin_link_detection_run_active(run)
        ),
        None,
    )

def update_clockin_link_detection_run(run_id: str, **updates: Any) -> dict[str, Any] | None:
    with _CLOCKIN_LINK_DETECTION_RUN_LOCK:
        run = _read_note_sheet_run_state("clockin-link-detection", run_id) or _CLOCKIN_LINK_DETECTION_RUNS.get(run_id)
        if run is None:
            return None
        run.update(updates)
        _CLOCKIN_LINK_DETECTION_RUNS[run_id] = run
        _write_note_sheet_run_state("clockin-link-detection", run)
        return dict(run)

def request_cancel_clockin_link_detection_run(run_id: str) -> None:
    now = time.time()
    with _CLOCKIN_LINK_DETECTION_RUN_LOCK:
        run = _read_note_sheet_run_state("clockin-link-detection", run_id) or _CLOCKIN_LINK_DETECTION_RUNS.get(run_id)
        if run is None or run.get("status") in _CLOCKIN_LINK_DETECTION_TERMINAL_STATUSES:
            return
        run["cancel_requested"] = True
        run["status"] = "cancelled"
        run["finished_at"] = now
        run["message"] = "已请求停止并准备重新开始"
        sheet_id = int(run.get("sheet_id") or 0)
        if _CLOCKIN_LINK_DETECTION_ACTIVE_BY_SHEET.get(sheet_id) == run_id:
            _CLOCKIN_LINK_DETECTION_ACTIVE_BY_SHEET.pop(sheet_id, None)
        _CLOCKIN_LINK_DETECTION_RUNS[run_id] = run
        _write_note_sheet_run_state("clockin-link-detection", run)
        if run.get("local_job_id"):
            try:
                request_local_job_cancel(str(run["local_job_id"]))
            except (KeyError, RuntimeError):
                pass

def is_clockin_link_detection_run_current(run_id: str) -> bool:
    with _CLOCKIN_LINK_DETECTION_RUN_LOCK:
        run = _read_note_sheet_run_state("clockin-link-detection", run_id) or _CLOCKIN_LINK_DETECTION_RUNS.get(run_id)
        if not run or run.get("cancel_requested"):
            return False
        return run.get("status") in _CLOCKIN_LINK_DETECTION_ACTIVE_STATUSES

def finish_clockin_link_detection_run(
    run_id: str,
    status: str,
    *,
    message: str = "",
    error_message: str | None = None,
) -> None:
    now = time.time()
    with _CLOCKIN_LINK_DETECTION_RUN_LOCK:
        run = _read_note_sheet_run_state("clockin-link-detection", run_id) or _CLOCKIN_LINK_DETECTION_RUNS.get(run_id)
        if run is None:
            return
        if run.get("status") == "cancelled" and status != "failed":
            status = "cancelled"
        run["status"] = status
        run["finished_at"] = now
        if message:
            run["message"] = message
        if error_message:
            run["error_message"] = error_message
        sheet_id = int(run.get("sheet_id") or 0)
        if _CLOCKIN_LINK_DETECTION_ACTIVE_BY_SHEET.get(sheet_id) == run_id:
            _CLOCKIN_LINK_DETECTION_ACTIVE_BY_SHEET.pop(sheet_id, None)
        _CLOCKIN_LINK_DETECTION_RUNS[run_id] = run
        _write_note_sheet_run_state("clockin-link-detection", run)
