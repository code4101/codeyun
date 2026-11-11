"""Read-only evidence captured at native input failure, before GUI cleanup.

An existing app window does not prove that its process shares the interactive
desktop. These observations never move the cursor, switch desktops or focus
windows. Unknown/denied observations remain explicit instead of implying that
WeChat is closed or the machine is locked.
"""
from __future__ import annotations

import os
import time


def process_session_status(process_id: int | None) -> dict:
    """Observe an executor's Windows session, independently of this caller.

    Sharing a session does not establish its thread desktop or ability to input.
    A stale PID or denied query remains unknown instead of implying session 0.
    """
    result = {'process_id': process_id, 'state': 'unknown'}
    if not process_id:
        return {**result, 'reason': 'process_unobserved'}
    if os.name != 'nt':
        return {**result, 'reason': 'windows_only'}
    try:
        import win32ts
        return {**result, 'state': 'observed',
                'session_id': win32ts.ProcessIdToSessionId(process_id)}
    except Exception as exc:
        return {**result, 'error_type': type(exc).__name__}


def input_diagnostics(*, target_pid: int | None = None, target_hwnd: int | None = None) -> dict:
    """Best-effort, JSON-safe native input snapshot; diagnostics must never mask the error."""
    result = {'observed_at': time.time(), 'process_id': os.getpid(),
              'target_pid': target_pid, 'target_hwnd': target_hwnd, 'errors': {}}
    if os.name != 'nt':
        return {**result, 'reason': 'windows_only'}
    import win32api
    import win32con
    import win32gui
    import win32process
    import win32service
    import win32ts

    def observe(key, reader):
        try:
            result[key] = reader()
        except Exception as exc:
            result['errors'][key] = f'{type(exc).__name__}: {exc}'[:400]

    def input_desktop():
        handle = win32service.OpenInputDesktop(0, False, win32con.DESKTOP_READOBJECTS)
        try:
            return win32service.GetUserObjectInformation(handle, win32con.UOI_NAME)
        finally:
            handle.CloseDesktop()

    observe('session_id', lambda: win32ts.ProcessIdToSessionId(os.getpid()))
    observe('thread_desktop', lambda: win32service.GetUserObjectInformation(
        win32service.GetThreadDesktop(win32api.GetCurrentThreadId()), win32con.UOI_NAME))
    observe('window_station', lambda: win32service.GetUserObjectInformation(
        win32service.GetProcessWindowStation(), win32con.UOI_NAME))
    observe('input_desktop', input_desktop)
    observe('cursor', lambda: list(win32api.GetCursorPos()))
    observe('foreground', lambda: win32gui.GetForegroundWindow())
    if result.get('foreground'):
        observe('foreground_pid', lambda: win32process.GetWindowThreadProcessId(result['foreground'])[1])
    if target_pid:
        observe('target_session_id', lambda: win32ts.ProcessIdToSessionId(target_pid))
    if target_hwnd:
        observe('target_exists', lambda: bool(win32gui.IsWindow(target_hwnd)))
        if result.get('target_exists'):
            observe('target_minimized', lambda: bool(win32gui.IsIconic(target_hwnd)))
            observe('target_visible', lambda: bool(win32gui.IsWindowVisible(target_hwnd)))
            observe('target_window_pid', lambda: win32process.GetWindowThreadProcessId(target_hwnd)[1])
    result['reason'] = input_failure_reason(result)
    return result


def input_failure_reason(snapshot: dict) -> str:
    """Only assert causes supported by the failure-time snapshot."""
    if snapshot.get('target_exists') is False:
        return 'target_window_closed'
    if (snapshot.get('target_pid') is not None and snapshot.get('target_window_pid') is not None
            and snapshot['target_pid'] != snapshot['target_window_pid']):
        return 'target_window_reassigned'
    if (snapshot.get('session_id') is not None and snapshot.get('target_session_id') is not None
            and snapshot['session_id'] != snapshot['target_session_id']):
        return 'different_windows_session'
    if (snapshot.get('input_desktop') is not None and snapshot.get('thread_desktop') is not None
            and snapshot['input_desktop'] != snapshot['thread_desktop']):
        return 'different_input_desktop'
    if 'input_desktop' in snapshot.get('errors', {}):
        return 'input_desktop_unavailable'
    return 'native_input_failed'


def desktop_input_status(*, target_pid: int) -> dict:
    """Read-only preflight evidence; absence of a blocker never proves input works.

    Omit cursor/foreground observations: operational diagnosis needs desktop and
    session boundaries, not unrelated user activity. No focus/input is performed.
    """
    snapshot = input_diagnostics(target_pid=target_pid)
    reason = snapshot['reason']
    blocked = reason in {'target_window_closed', 'target_window_reassigned', 'different_windows_session',
                         'different_input_desktop', 'input_desktop_unavailable'}
    state = 'blocked' if blocked else 'unknown' if snapshot.get('errors') or reason == 'windows_only' else 'no_blocker_observed'
    fields = ('observed_at', 'process_id', 'target_pid', 'session_id', 'target_session_id',
              'thread_desktop', 'input_desktop', 'window_station', 'errors')
    return {**{k: snapshot[k] for k in fields if k in snapshot}, 'state': state,
            **({'reason': reason} if blocked else {})}


class NativeInputError(RuntimeError):
    """A failed action with read-only evidence, retained by engineering API receipts."""
    def __init__(self, action: str, cause: Exception, *, target_pid=None, target_hwnd=None):
        try:
            self.diagnostics = input_diagnostics(target_pid=target_pid, target_hwnd=target_hwnd)
        except Exception as exc:
            self.diagnostics = {'reason': 'diagnostics_unavailable', 'error': str(exc)[:400]}
        super().__init__(f'{action}失败 [{self.diagnostics.get("reason", "unknown")}]：{cause}')
