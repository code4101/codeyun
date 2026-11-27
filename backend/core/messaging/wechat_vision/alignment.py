"""When the WeChat main window needs measuring and splitter alignment, and when it does not.

Aligning costs a capture, OCR-free edge scans and possibly drags, so it runs
once per WeChat process/window state instead of once per action. After a
successful alignment :func:`save_record` persists who was aligned (wxid, PID +
process creation time against PID reuse, main hwnd), where (DWM visible rect and display work area),
what was measured, under which ``STANDARD_LAYOUT`` (hash) and when.

``WeChatWindows.open`` compares a Win32-only :func:`snapshot` with the record
(:func:`drift_reason`): equal means the panes cannot have moved, so no capture
and no drag. A restart, a moved/resized window, a changed layout constant or a
missing record triggers the full measure + align. Minimized or covered windows
are not drift. The hourly desktop-layout task re-measures read-only when the
record is older than :data:`RECHECK_SECONDS` (see :func:`periodic_check`).
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

RECHECK_SECONDS = 24 * 3600
IDLE_SECONDS = 60  # user input idle time before the hourly task may move the cursor


def record_path(root: Path | None = None) -> Path:
    from .assets import vision_root
    return (root or vision_root()) / 'alignment-state.json'


def layout_hash(layout: dict | None = None) -> str:
    from .window import STANDARD_LAYOUT
    data = json.dumps({'policy': 2, 'reference': STANDARD_LAYOUT if layout is None else layout},
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(data.encode('utf-8')).hexdigest()[:16]


def process_create_time(pid: int) -> float:
    """Process creation time (GetProcessTimes, POSIX seconds): PID plus this identifies one WeChat run."""
    import win32api
    import win32con
    import win32process
    handle = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    try:
        return round(win32process.GetProcessTimes(handle)['CreationTime'].timestamp(), 3)
    finally:
        win32api.CloseHandle(handle)


def display_profile(hwnd: int) -> dict:
    """Physical monitor work area plus effective per-window DPI."""
    import win32api
    import win32con
    from .window import window_dpi

    monitor = win32api.GetMonitorInfo(win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST))
    return {'work_area': list(monitor['Work']), 'dpi': window_dpi(hwnd)}


def snapshot(pid: int, hwnd: int) -> dict[str, Any]:
    """Win32-only identity and geometry of the main window: no capture, milliseconds."""
    import win32gui
    from backend.core.devices.window_capture_preview import set_dpi_awareness
    from pyxllib.autogui.window import get_extended_frame_bounds
    from .window import client_extent

    set_dpi_awareness()
    iconic = bool(win32gui.IsIconic(hwnd))
    return {'pid': pid, 'create_time': process_create_time(pid), 'hwnd': hwnd, 'iconic': iconic,
            **display_profile(hwnd),
            'client_size': None if iconic else list(client_extent(hwnd)),
            'visible': None if iconic else list(get_extended_frame_bounds(hwnd))}


def load_records(root: Path | None = None) -> dict[str, dict]:
    path = record_path(root)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}  # a broken record only costs one full alignment
    return data if isinstance(data, dict) else {}


def load_record(account_id: str, root: Path | None = None) -> dict | None:
    return load_records(root).get(account_id)


def save_record(account_id: str, snap: dict, measured: dict, *, root: Path | None = None,
                now: float | None = None) -> dict:
    record = {'account_id': account_id, 'pid': snap['pid'], 'create_time': snap['create_time'],
              'hwnd': snap['hwnd'], 'visible': snap['visible'],
              'work_area': snap.get('work_area'), 'dpi': snap.get('dpi'), 'client_size': snap.get('client_size'),
              'measured': {key: measured.get(key) for key in ('nav_edge_x', 'divider_x', 'input_top_y')},
              'layout_hash': layout_hash(), 'aligned_at': time.time() if now is None else now}
    records = load_records(root)
    records[account_id] = record
    path = record_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(records, ensure_ascii=False, indent=1), encoding='utf-8')
    tmp.replace(path)
    return record


def drift_reason(record: dict | None, snap: dict) -> str | None:
    """Why ``snap`` cannot reuse ``record`` (None: reuse). A minimized window keeps its record."""
    if not record:
        return 'no_record'
    if record.get('layout_hash') != layout_hash():
        return 'layout_changed'
    for key in ('pid', 'create_time', 'hwnd'):
        if record.get(key) != snap[key]:
            return f'{key}_changed'
    for key in ('work_area', 'dpi'):
        if record.get(key) != snap.get(key):
            return f'{key}_changed'
    if not snap.get('iconic'):
        if list(record.get('visible') or []) != list(snap['visible']):
            return 'rect_changed'
        if record.get('client_size') != snap.get('client_size'):
            return 'client_size_changed'
    return None


def user_idle_seconds() -> float:
    import win32api
    return (win32api.GetTickCount() - win32api.GetLastInputInfo()) / 1000


def periodic_check(account_id: str, pid: int, hwnd: int, *, now: float | None = None,
                   root: Path | None = None, hold=None, idle=None, windows_factory=None) -> dict:
    """Hourly check: Win32 compare first; re-measure only on drift or a stale record.

    The read-only measure (and a drag only if a boundary drifted) needs the desktop
    GUI lease and an idle user; when either is missing the check is skipped until
    the next run. Never raises for a busy desktop.
    """
    now = time.time() if now is None else now
    snap = snapshot(pid, hwnd)
    record = load_record(account_id, root)
    reason = drift_reason(record, snap)
    if snap['iconic']:
        return {'status': 'skipped', 'reason': 'minimized', 'drift': reason}
    if reason is None and now - record['aligned_at'] < RECHECK_SECONDS:
        return {'status': 'fresh', 'aligned_at': record['aligned_at']}
    reason = reason or 'stale'
    idle_for = (idle or user_idle_seconds)()
    if idle_for < IDLE_SECONDS:
        return {'status': 'skipped', 'reason': 'user_active', 'drift': reason}
    if hold is None:
        from backend.core.runtime.resource_leases import DESKTOP_GUI_RESOURCE, hold_resource

        def hold():
            return hold_resource(DESKTOP_GUI_RESOURCE, f'wechat-vision-periodic:{account_id}', wait_seconds=0)
    from .window import WeChatWindows
    try:
        lease = hold()
        lease.__enter__()
    except Exception as exc:  # resource_busy and friends: next hourly run
        return {'status': 'skipped', 'reason': 'lease_unavailable', 'drift': reason, 'error': str(exc)[:200]}
    try:
        windows = (windows_factory or WeChatWindows)(account_id, pid, hwnd)
        result = windows.ensure_aligned(reason=reason)
        return {'status': result['path'], 'drift': reason, **{k: v for k, v in result.items() if k != 'path'}}
    finally:
        lease.__exit__(None, None, None)
