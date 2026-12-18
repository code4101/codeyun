"""One WeChat account's native windows as a deterministic device.

``WeChatWindows.open(account_id)`` pins the account's process (``check_account``
PID), finds its main window, and for the duration of the block:

* restores a minimized main window *without activating it* (PrintWindow cannot
  capture an iconic window); unless the persisted alignment record still
  matches (:mod:`.alignment`, Win32-only, milliseconds), fits its visible (DWM) size to the monitor work area
  (left-screen lower half on a 3-screen desktop, right column otherwise) and drags the session-list/chat divider to ``STANDARD_LAYOUT['divider_x']``,
  so annotated boxes map 1:1 onto live frames (like the fixed MuMu window);
* on exit restores the minimized state and foreground window; the standard
  rectangle is the everyday layout and is kept.

Capture uses PrintWindow, which returns real WeChat pixels even when the window
is covered (verified on WeChat 4.x Qt). Input needs the real foreground, so
every input first focuses the target window; callers serialize through the
``DESKTOP_GUI_RESOURCE`` lease. Coordinates are client pixels of the target
window on a per-monitor DPI aware thread.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import logging
import time

import numpy as np

logger = logging.getLogger(__name__)


def raise_if_cancelled(windows) -> None:
    """Check this operation's event/callback before observation or input; no GUI action."""
    stop = getattr(windows, 'stop_event', None)
    if stop is not None and stop.is_set():
        raise InterruptedError('微信 GUI 任务已取消，未继续操作')


def _finish_cleanup(failure, errors):
    """Preserve the first action failure; cleanup failures are secondary evidence."""
    if not errors:
        return
    if failure is None:
        raise errors[0]
    for exc in errors:
        failure.add_note(f'恢复微信窗口状态失败：{exc}')
        logger.warning('WeChat cleanup failed after %s: %s', type(failure).__name__, exc)

# The asset calibration is in 96-DPI client pixels. Window placement and
# hit-testing are physical; captures and action coordinates use this unit.
STANDARD_SIZE = (960, 1152)
STANDARD_LAYOUT = {'visible_size': STANDARD_SIZE, 'client_size': (958, 1151),
                   'nav_edge_x': 58, 'divider_x': 335, 'input_top_y': 796}
STANDARD_DPI = 96
MIN_CLIENT_SIZE = (680, 540)
ADAPTIVE_SIZE = True  # a tuple requests a bounded custom size; None skips fitting
NAV_SEARCH = (30, 120)
DIVIDER_SEARCH = (150, 700)  # where the list/chat boundary may be dragged to
INPUT_SEARCH = (400, 1050)  # where the message/input boundary may be dragged to
DRIFT_TOLERANCE = 2  # deviation that triggers a drag
ALIGN_TOLERANCE = 1  # required after a drag
MAX_DRAGS = 3
# GetCursorInfo over the splitters (2026-10-29): the resize cursor shows on rows
# 795-798 for the input edge 796 and columns 334-337 for the divider 335, so a
# drag grabs one pixel past the measured edge. Upward the input edge stops at
# 796 (WeChat's maximum input height at this window size); 700/760 land on 796.
SPLITTER_GRAB_OFFSET = 1
MAIN_CLASS_SUFFIX = 'QWindowIcon'
SETTLE_SECONDS = 0.8


class WindowGeometryChanged(RuntimeError):
    """A live control moved relative to its captured window; old input is unsafe."""


def client_extent(hwnd: int) -> tuple[int, int]:
    import win32gui
    left, top, right, bottom = win32gui.GetClientRect(hwnd)
    return right - left, bottom - top


def geometry_key(rect, dpi: int) -> tuple[int, int, int]:
    return rect[2] - rect[0], rect[3] - rect[1], dpi


@dataclass(frozen=True)
class WindowFrame:
    """One captured top-level window: identity, geometry and BGR pixels."""

    hwnd: int
    cls: str
    title: str
    main: bool
    client: tuple[int, int, int, int]  # screen rect of the client area
    image: np.ndarray = field(repr=False)
    dpi: int = STANDARD_DPI

    @property
    def size(self) -> tuple[int, int]:
        return self.image.shape[1], self.image.shape[0]


def window_dpi(hwnd: int) -> int:
    from ctypes import windll
    from ctypes.wintypes import HWND
    return windll.user32.GetDpiForWindow(HWND(hwnd)) or STANDARD_DPI


def logical_size(size: tuple[int, int], dpi: int) -> tuple[int, int]:
    return tuple(max(1, round(length * STANDARD_DPI / dpi)) for length in size)


def logical_image(image: np.ndarray, dpi: int) -> np.ndarray:
    if dpi == STANDARD_DPI:
        return image
    from cv2 import INTER_AREA, INTER_LINEAR, resize
    height, width = image.shape[:2]
    return resize(image, logical_size((width, height), dpi),
                  interpolation=INTER_AREA if dpi > STANDARD_DPI else INTER_LINEAR)


def process_windows(pid: int, *, include_hidden: bool = False) -> list[int]:
    """Visible (or, on request, also hidden) top-level windows of ``pid`` in Z order (topmost first)."""
    import win32gui
    import win32process
    found: list[int] = []

    def collect(hwnd, _):
        try:
            if ((include_hidden or win32gui.IsWindowVisible(hwnd))
                    and win32process.GetWindowThreadProcessId(hwnd)[1] == pid):
                found.append(hwnd)
        except Exception as exc:
            if not win32gui.IsWindow(hwnd):
                return True  # EnumWindows snapshot can outlive a closing popup.
            from backend.core.devices.desktop_input import NativeInputError
            raise NativeInputError('枚举微信窗口', exc, target_pid=pid, target_hwnd=hwnd) from exc
        return True
    win32gui.EnumWindows(collect, None)
    return found


def popup_blank(image: np.ndarray) -> bool:
    """A popup that has not painted yet: one flat colour.

    ``looks_blank`` (>98% near-white) also drops sparse white windows: night13/14's
    two-entry 聊天记录 window (98% white, std 18) never entered the frames, so
    ``wait_for`` timed out and the window was left open.
    """
    return image.size == 0 or float(image[:, :, :3].std()) < 1.5


def find_main_window(pid: int, *, include_hidden: bool = False) -> int:
    """The unique main window; include_hidden also finds one closed to the tray."""
    import win32gui
    mains = [hwnd for hwnd in process_windows(pid, include_hidden=include_hidden)
             if win32gui.GetClassName(hwnd).endswith(MAIN_CLASS_SUFFIX) and win32gui.GetWindowText(hwnd) == '微信']
    if len(mains) != 1:
        raise RuntimeError(f'微信主窗口不唯一或不存在（{len(mains)} 个）')
    return mains[0]


def observe_process_windows(pid: int) -> dict:
    """Read-only window inventory for owner diagnostics; no capture, focus or input.

    Omit captions/chat content. A matching window is only a locator candidate,
    never proof of login or of an operable WeChat scene.
    """
    import win32gui
    windows, errors = [], []
    try:
        main = find_main_window(pid, include_hidden=True)
    except Exception as exc:
        main = None
        errors.append({'phase': 'main_window_identity', 'error_type': type(exc).__name__})
    for hwnd in process_windows(pid, include_hidden=True):
        try:
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            windows.append({'hwnd': hwnd, 'class_name': win32gui.GetClassName(hwnd),
                'visible': bool(win32gui.IsWindowVisible(hwnd)), 'minimized': bool(win32gui.IsIconic(hwnd)),
                'width': right - left, 'height': bottom - top, 'main_candidate': hwnd == main})
        except Exception as exc:
            errors.append({'hwnd': hwnd, 'phase': 'window_observation', 'error_type': type(exc).__name__})
    return {'target_pid': pid, 'windows': windows, 'errors': errors}


TRAY_ICON_NAME = '微信'
TRAY_OVERFLOW_CLASS = 'TopLevelWindowForOverflowXamlIsland'


def tray_icon_buttons(root, name: str = TRAY_ICON_NAME) -> list:
    """UIA buttons under ``root`` whose name is exactly the tray tooltip ``name`` (Win11 pads a leading space)."""
    import uiautomation as auto
    return [control for control, _ in auto.WalkControl(root, maxDepth=8)
            if control.ControlTypeName == 'ButtonControl' and (control.Name or '').strip() == name]


def _tray_click(rect) -> None:
    import win32api
    import win32con
    require_gui_lease()
    try:
        win32api.SetCursorPos(((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2))
    except Exception as exc:
        from backend.core.devices.desktop_input import NativeInputError
        raise NativeInputError('定位微信托盘图标', exc) from exc
    time.sleep(0.05)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
    time.sleep(0.05)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)


def restore_from_tray(main: int, *, timeout: float = 3.0) -> None:
    """Reopen a main window closed to the tray by a real click on its notification icon; fail closed.

    Relaunching Weixin.exe starts a second instance (multi-open) and WeChat 4.1
    registers no global "show window" hotkey, so the tray icon is the only
    restore WeChat itself honours. The icon must be unique (taskbar or the
    "show hidden icons" overflow); the cursor is put back afterwards.
    """
    import uiautomation as auto
    import win32api
    import win32gui
    cursor = win32api.GetCursorPos()
    failure = None
    try:
        taskbar = auto.ControlFromHandle(win32gui.FindWindow('Shell_TrayWnd', None))
        buttons = tray_icon_buttons(taskbar)
        if not buttons:
            overflow = win32gui.FindWindow(TRAY_OVERFLOW_CLASS, None)
            if not (overflow and win32gui.IsWindowVisible(overflow)):
                _tray_click(overflow_chevron(taskbar).BoundingRectangle)
                time.sleep(0.8)
                overflow = win32gui.FindWindow(TRAY_OVERFLOW_CLASS, None)
            if overflow and win32gui.IsWindowVisible(overflow):
                buttons = tray_icon_buttons(auto.ControlFromHandle(overflow))
        if len(buttons) != 1:
            raise RuntimeError(f'微信托盘图标 {len(buttons)} 个（须恰好 1 个），主窗口在托盘，未操作')
        _tray_click(buttons[0].BoundingRectangle)
        end = time.monotonic() + timeout
        while not win32gui.IsWindowVisible(main):
            if time.monotonic() > end:
                raise RuntimeError('点击微信托盘图标后主窗口仍未显示，未操作')
            time.sleep(0.2)
        time.sleep(SETTLE_SECONDS)
        close_overflow(taskbar)
    except BaseException as exc:
        failure = exc
        raise
    finally:
        try:
            require_gui_lease()
            win32api.SetCursorPos(cursor)
        except Exception as exc:
            _finish_cleanup(failure, [exc])


OVERFLOW_CHEVRON_NAME = '显示隐藏的图标'


def overflow_chevron(taskbar):
    """The taskbar's unique 「显示隐藏的图标」 chevron; fail closed."""
    import uiautomation as auto
    chevrons = [c for c, _ in auto.WalkControl(taskbar, maxDepth=8)
                if c.ControlTypeName == 'ButtonControl' and c.Name == OVERFLOW_CHEVRON_NAME]
    if len(chevrons) != 1:
        raise RuntimeError('任务栏找不到唯一的「显示隐藏的图标」，未操作')
    return chevrons[0]


def close_overflow(taskbar=None, *, timeout: float = 2.0) -> None:
    """Close the 「显示隐藏的图标」 flyout and verify it is gone; raise if it stays.

    Clicking 微信 inside the flyout shows the main window without dismissing the
    flyout (d6 live: still visible minutes later over the draft area, d5's three
    image sends refused by the click-target guard; SW_HIDE does not stick). A
    second click on the chevron toggles it shut within 0.2 s.
    """
    if wait_overflow_hidden(timeout=0.6):
        return
    import uiautomation as auto
    import win32gui
    if taskbar is None:
        taskbar = auto.ControlFromHandle(win32gui.FindWindow('Shell_TrayWnd', None))
    _tray_click(overflow_chevron(taskbar).BoundingRectangle)
    if not wait_overflow_hidden(timeout=timeout):
        raise RuntimeError('「系统托盘溢出窗口」关不掉，会遮挡微信主窗口，未继续操作')


def wait_overflow_hidden(*, timeout: float = 3.0) -> bool:
    """Let the 「显示隐藏的图标」 flyout finish closing after a tray restore.

    It lingers briefly over the screen's bottom-right, i.e. over the main
    window's draft area: night8's first paste click there was refused by the
    click-target guard. Returns whether it is gone; clicks stay guarded anyway.
    """
    import win32gui
    end = time.monotonic() + timeout
    while True:
        overflow = win32gui.FindWindow(TRAY_OVERFLOW_CLASS, None)
        if not (overflow and win32gui.IsWindowVisible(overflow)):
            return True
        if time.monotonic() > end:
            return False
        time.sleep(0.2)


APPEX_PROCESS = 'WeChatAppEx.exe'


class AppExWindowOpened(RuntimeError):
    """A WeChatAppEx (搜一搜 / mini-program / web) window appeared during a GUI action."""


def appex_windows() -> set[int]:
    """Visible top-level windows of any WeChatAppEx process (搜一搜, web pages, mini-programs)."""
    import psutil
    import win32gui
    import win32process
    pids = set()
    for proc in psutil.process_iter(['name']):
        if (proc.info.get('name') or '').lower() == APPEX_PROCESS.lower():
            pids.add(proc.pid)
    found = set()
    if not pids:
        return found

    def collect(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1] in pids:
            found.add(hwnd)
    win32gui.EnumWindows(collect, None)
    return found


def require_gui_lease() -> None:
    """Refuse native input unless this process holds ``gui:desktop:local`` (night15).

    night14 had two agent sessions driving the same WeChat: probes bypassing
    the lease, and per-call leases released between scripts, let their clicks
    interleave. Every window open and input now fails closed with
    ``LeaseError('lease_required')`` outside ``hold_resource``.
    """
    from backend.core.runtime.resource_leases import DESKTOP_GUI_RESOURCE, require_held
    require_held(DESKTOP_GUI_RESOURCE)


class WeChatWindows:
    """Pinned windows of one account. Use :meth:`open`; do not construct directly."""

    def __init__(self, account_id: str, pid: int, main_hwnd: int):
        self.account_id = account_id
        self.pid = pid
        self.main_hwnd = main_hwnd
        self.alignment: dict = {}
        self._display_profile: dict | None = None
        self._aligned_client_size: tuple[int, int] | None = None
        self._captured_geometry: dict[int, tuple[int, int, int]] = {}
        self._promoted_windows: list[int] = []
        self.appex_baseline: set[int] | None = None  # set by open(); None disables the guard
        self._appex_entry: set[int] | None = None  # AppEx windows before appex_pages(), while inside it
        self.stop_event = None

    @classmethod
    @contextmanager
    def open(cls, account_id: str, *, pid: int | None = None, standard_size=ADAPTIVE_SIZE, stop_event=None):
        import win32gui
        import win32con
        from backend.core.devices.window_capture_preview import set_dpi_awareness
        require_gui_lease()
        if stop_event is not None and stop_event.is_set():
            raise InterruptedError('微信 GUI 任务已取消')
        set_dpi_awareness()
        if pid is None:
            from pyxllib.autogui.wechat_accounts import check_account
            pid = int(check_account(account_id, [])['sender']['pid'])
        main = find_main_window(pid, include_hidden=True)
        if stop_event is not None and stop_event.is_set():
            raise InterruptedError('微信 GUI 任务已取消，未改变窗口状态')
        foreground = win32gui.GetForegroundWindow()
        # Closing the main window only hides it to the tray. A raw ShowWindow
        # paints the native window but Qt still thinks it is hidden: it never
        # repaints (captures show a stale, empty draft) while typed text lands
        # unseen. So reopen it the way WeChat expects -- a click on its tray
        # icon -- and close it back to the tray afterwards (2026-10-30 night4).
        hidden = not win32gui.IsWindowVisible(main)
        iconic = bool(win32gui.IsIconic(main))
        if hidden:
            restore_from_tray(main)
        elif iconic:
            win32gui.ShowWindow(main, win32con.SW_SHOWNOACTIVATE)
            time.sleep(SETTLE_SECONDS)
        if not hidden:
            close_overflow()  # a flyout left open by an earlier restore covers the draft area
        windows = cls(account_id, pid, main)
        windows.stop_event = stop_event
        windows.appex_baseline = appex_windows()
        failure = None
        try:
            if standard_size:
                windows.ensure_aligned(standard_size=standard_size)
            yield windows
            windows.guard_appex()
        except BaseException as exc:
            failure = exc
            raise
        finally:
            cleanup_errors = []
            for hwnd in reversed(windows._promoted_windows):
                try:
                    if win32gui.IsWindow(hwnd):
                        windows._set_topmost(hwnd, enabled=False)
                except Exception as exc:
                    cleanup_errors.append(exc)
            try:
                if foreground and foreground != main and win32gui.IsWindow(foreground):
                    windows._focus(foreground)
            except Exception as exc:
                cleanup_errors.append(exc)
            try:
                if hidden:
                    require_gui_lease()
                    win32gui.PostMessage(main, win32con.WM_CLOSE, 0, 0)  # WeChat's own close: back to the tray
                elif iconic:
                    require_gui_lease()
                    win32gui.ShowWindow(main, win32con.SW_MINIMIZE)
            except Exception as exc:
                cleanup_errors.append(exc)
            _finish_cleanup(failure, cleanup_errors)

    def main_state(self) -> str:
        """'hidden' (closed to the tray), 'iconic' or 'shown'."""
        import win32gui
        if not win32gui.IsWindowVisible(self.main_hwnd):
            return 'hidden'
        return 'iconic' if win32gui.IsIconic(self.main_hwnd) else 'shown'

    def reshow_main(self) -> str:
        """Bring back a main window that left the screen mid-session (tray click / restore), as ``open`` does.

        d9: after the 转发 dialog sends, the main window can drop to the tray or
        taskbar, so every capture lacks it ('微信主窗口截图为空'). Returns the
        state found; 'shown' is a no-op (a slow blank repaint, the caller waits).
        """
        import win32gui
        import win32con
        state = self.main_state()
        if state == 'hidden':
            restore_from_tray(self.main_hwnd)
        elif state == 'iconic':
            win32gui.ShowWindow(self.main_hwnd, win32con.SW_SHOWNOACTIVATE)
            time.sleep(SETTLE_SECONDS)
        return state

    def ensure_aligned(self, *, force: bool = False, reason: str | None = None,
                       standard_size=ADAPTIVE_SIZE) -> dict:
        """Reuse the alignment record when Win32 state matches it; otherwise fit, measure, align, record.

        ``force`` (lazy repair after an unexplained scene miss) or an explicit
        ``reason`` (hourly re-check) skips the comparison.
        """
        raise_if_cancelled(self)
        from . import alignment
        started = time.perf_counter()
        snapshot = alignment.snapshot(self.pid, self.main_hwnd)
        profile = {key: snapshot[key] for key in ('work_area', 'dpi') if key in snapshot}
        self._display_profile = profile
        self._aligned_client_size = None
        if not force and reason is None:
            reason = alignment.drift_reason(alignment.load_record(self.account_id), snapshot)
            if reason is None:
                if size := snapshot.get('client_size'):
                    self._aligned_client_size = tuple(size)
                self.alignment = {'path': 'fast', 'ms': round((time.perf_counter() - started) * 1000, 1)}
                return self.alignment
        layout = self._fit(standard_size)
        result = self.align_layout(layout, chat_open=lambda: chat_panel_open(self))
        aligned = alignment.snapshot(self.pid, self.main_hwnd)
        if any(aligned.get(key) != value for key, value in profile.items()):
            raise WindowGeometryChanged('微信布局校验期间显示器工作区或缩放已变化，稍后重新适配')
        if size := aligned.get('client_size'):
            if logical_size(tuple(size), aligned['dpi']) != layout['client_size']:
                raise WindowGeometryChanged('微信窗口在布局校验期间改变了尺寸，稍后重新适配')
            self._aligned_client_size = tuple(size)
        alignment.save_record(self.account_id, aligned, result['after'])
        self.alignment = {'path': 'full', 'reason': reason or 'forced', 'drags': result['drags'],
                          'measured': result['after'], 'ms': round((time.perf_counter() - started) * 1000, 1)}
        return self.alignment

    def _check_display(self) -> None:
        if self._display_profile:
            from .alignment import display_profile
            if display_profile(self.main_hwnd) != self._display_profile:
                raise WindowGeometryChanged('微信操作中显示器工作区或缩放已变化；已停止，下一次会重新适配')
        if self._aligned_client_size and client_extent(self.main_hwnd) != self._aligned_client_size:
            raise WindowGeometryChanged('微信主窗口尺寸已变化；已停止，下一次会重新适配')

    def verify_frame_geometry(self, frame: WindowFrame) -> None:
        """A caller holding an older frame must not inherit a newer capture's proof."""
        self._require_owned(frame.hwnd)
        expected = geometry_key(frame.client, frame.dpi)
        if (*client_extent(frame.hwnd), window_dpi(frame.hwnd)) != expected:
            raise WindowGeometryChanged('微信目标窗口尺寸或缩放已变化；请重新定位，未点击')

    def _fit(self, size) -> dict:
        """Fit the visible window and derive its splitter targets from verified client geometry."""
        import win32api
        import win32con
        import win32gui
        from pyxllib.autogui.window import get_extended_frame_bounds
        from backend.core.runtime.desktop_layout import wechat_target_rect
        work = win32api.GetMonitorInfo(win32api.MonitorFromWindow(self.main_hwnd, win32con.MONITOR_DEFAULTTONEAREST))['Work']
        dpi = window_dpi(self.main_hwnd)
        target = wechat_target_rect(work, dpi=dpi, visible_size=None if size is ADAPTIVE_SIZE else size)
        width, height = target[2] - target[0], target[3] - target[1]
        if any(actual < minimum for actual, minimum in zip(logical_size((width, height), dpi), MIN_CLIENT_SIZE)):
            raise RuntimeError('显示器工作区不足以容纳微信导航、消息和输入区')
        last = None
        for _ in range(4):
            raise_if_cancelled(self)
            self._check_display()
            outer = win32gui.GetWindowRect(self.main_hwnd)
            visible = get_extended_frame_bounds(self.main_hwnd)
            if rect_within(visible, target):
                if last == visible:
                    physical_size = client_extent(self.main_hwnd)
                    client = logical_size(physical_size, window_dpi(self.main_hwnd))
                    if any(actual < minimum for actual, minimum in zip(client, MIN_CLIENT_SIZE)):
                        raise RuntimeError(f'微信实际客户区不足：{client}')
                    self._aligned_client_size = physical_size
                    return layout_for_client(client, (width, height))
                last = visible
                time.sleep(0.2)
                continue
            last = None
            require_gui_lease()
            win32gui.SetWindowPos(self.main_hwnd, 0, *outer_for_visible(outer, visible, target),
                                  win32con.SWP_NOACTIVATE | win32con.SWP_NOZORDER)
            time.sleep(SETTLE_SECONDS)
        raise RuntimeError(f'微信窗口未能稳定固定为可见 {width}x{height}：目标 {target}，实际 {visible}')

    def measure_layout(self) -> dict:
        """Pane boundaries of the current main frame in client pixels (None when not found).

        A cursor over the session list shows its overlay scrollbar a few pixels
        left of the divider (read as x=325 instead of 335), so the cursor is
        first parked over the message area (move only, never a click).
        """
        self._park_cursor()
        main = next(frame for frame in self.capture() if frame.main)
        return measure_layout(main.image)

    def _park_cursor(self) -> None:
        require_gui_lease()
        raise_if_cancelled(self)
        import win32gui
        from backend.core.devices.window_capture_preview import get_capture_rect
        from backend.core.devices.window_projection import _set_cursor
        left, top, right, bottom = get_capture_rect(self.main_hwnd, 'client')
        divider = round(STANDARD_LAYOUT['divider_x'] * window_dpi(self.main_hwnd) / STANDARD_DPI)
        point = (left + (divider + right - left) // 2, top + (bottom - top) // 3)
        if win32gui.WindowFromPoint(point) and point != tuple(win32gui.GetCursorPos()):
            _set_cursor(point)
            time.sleep(0.6)  # overlay scrollbars fade out

    def divider_x(self) -> int | None:
        return self.measure_layout()['divider_x']

    def align_layout(self, layout: dict = STANDARD_LAYOUT, *, chat_open=None) -> dict:
        """Verify the nav bar and drag the splitters onto ``layout``; fail closed otherwise.

        The divider is always required. The message/input boundary only exists
        while a chat is open, so it is required only when ``chat_open`` (a bool or
        a callable evaluated after the divider is aligned) says so.
        A drag lands short by WeChat's drag threshold, so after each drag the
        residual is added to the next drop point. Two equal readings within
        tolerance prove the layout; no shape is matched against offset panes.
        """
        before = measured = self.measure_layout()
        if measured['nav_edge_x'] is None or abs(measured['nav_edge_x'] - layout['nav_edge_x']) > ALIGN_TOLERANCE:
            raise RuntimeError(f"微信导航栏宽度异常：x={measured['nav_edge_x']}，标准 {layout['nav_edge_x']}，未继续")
        drags = {'divider_x': 0}
        measured = self._align_keys(layout, ['divider_x'], measured, before, drags)
        is_open = chat_open() if callable(chat_open) else bool(chat_open)
        if is_open:
            drags['input_top_y'] = 0
            measured = self._align_keys(layout, ['divider_x', 'input_top_y'], measured, before, drags)
        return {'before': before, 'after': measured, 'chat_open': is_open,
                'target': {key: layout[key] for key in drags}, 'drags': drags}

    def _align_keys(self, layout: dict, keys: list[str], measured: dict, before: dict, drags: dict) -> dict:
        bias = {key: 0 for key in keys}
        settles = 0
        while True:
            for key in keys:
                if measured[key] is None:
                    raise RuntimeError(f'未检测到微信分隔线 {key}，布局未知，未继续')
            pending = [key for key in keys if layout_drift(measured[key], layout[key], drags.get(key, 0) > 0)]
            if pending:
                key = pending[0]
                if drags[key] >= MAX_DRAGS:
                    raise RuntimeError(f'微信分隔线 {key} 未能对齐到 {layout[key]}（实测 {measured[key]}，初始 {before[key]}），未继续')
                drop = layout[key] + bias[key] + SPLITTER_GRAB_OFFSET
                grab = measured[key] + SPLITTER_GRAB_OFFSET
                if key == 'divider_x':
                    self.drag(self.main_hwnd, grab, layout['client_size'][1] / 3, drop)
                else:
                    x = (measured['divider_x'] + layout['client_size'][0]) // 2
                    self.drag(self.main_hwnd, x, grab, x, to_y=drop)
                drags[key] += 1
                time.sleep(0.4)
                landed = self.measure_layout()
                if landed[key] is not None:
                    bias[key] += layout[key] - landed[key]
                measured = landed
                continue
            time.sleep(0.3)
            again = self.measure_layout()
            if all(again[key] == measured[key] for key in keys):
                return again
            settles += 1
            if settles > 3:
                raise RuntimeError(f'微信布局读数不稳定（{measured}→{again}），未继续')
            measured = again

    # -- observation --------------------------------------------------------

    def capture(self) -> list[WindowFrame]:
        """Capture every visible window of the account; the main window first.

        Popups close asynchronously (Esc, a click elsewhere), so a window that
        vanishes between enumeration and capture is simply not part of this frame.
        GDI calls also fail transiently while a window resizes or repaints
        (``win32ui.error: DeleteDC failed``); each window gets one retry.
        """
        import win32gui
        raise_if_cancelled(self)
        self._check_display()
        from backend.core.devices.desktop_input import NativeInputError
        from backend.core.devices.window_capture_preview import capture_by_printwindow, get_capture_rect, looks_blank
        self._require_owned(self.main_hwnd)
        frames = []
        for hwnd in process_windows(self.pid):
            # The main window repaints blank for a moment after a popup (转发 dialog,
            # menu) closes over it; give it a few short retries before giving up.
            attempts = 4 if hwnd == self.main_hwnd else 2
            for attempt in range(attempts):
                try:
                    self._require_owned(hwnd)
                    if win32gui.IsIconic(hwnd):
                        break
                    before = (*client_extent(hwnd), window_dpi(hwnd))
                    image = capture_by_printwindow(hwnd, 'client')
                    if image is None or (looks_blank(image) if hwnd == self.main_hwnd else popup_blank(image)):
                        if hwnd == self.main_hwnd and attempt < attempts - 1:
                            time.sleep(0.25)
                            continue
                        break
                    rect = get_capture_rect(hwnd, 'client')
                    dpi = window_dpi(hwnd)
                    current = geometry_key(rect, dpi)
                    if current != before or (image.shape[1], image.shape[0]) != current[:2]:
                        if attempt < attempts - 1:
                            time.sleep(0.15)
                            continue  # do not tag a frame with measurements from a different resize
                        if hwnd == self.main_hwnd:
                            raise WindowGeometryChanged('微信主窗口在截图期间改变了尺寸，未继续')
                        break
                    frames.append(WindowFrame(hwnd=hwnd, cls=win32gui.GetClassName(hwnd),
                                              title=win32gui.GetWindowText(hwnd), main=hwnd == self.main_hwnd,
                                              client=rect, dpi=dpi,
                                              image=np.ascontiguousarray(logical_image(image[:, :, :3], dpi))))
                    self._captured_geometry[hwnd] = current
                    break
                except NativeInputError:
                    if hwnd != self.main_hwnd and not win32gui.IsWindow(hwnd):
                        break  # transient popup closed; main identity remains pinned
                    raise
                except Exception:  # pywintypes.error / win32ui.error / OSError
                    if hwnd == self.main_hwnd:
                        self._require_owned(hwnd)
                    if not win32gui.IsWindow(hwnd):
                        break  # closed meanwhile: not part of this frame
                    if attempt == attempts - 1:
                        raise
                    time.sleep(0.15)
        self._check_display()
        if not any(frame.main for frame in frames):
            raise RuntimeError('微信主窗口截图为空')
        return sorted(frames, key=lambda frame: not frame.main)

    # -- input ----------------------------------------------------------------
    #
    # WeChat's search results, menus and emoji panels are Qt popups that close as
    # soon as another window of the process is activated. Input therefore never
    # re-activates a window while the foreground already belongs to this account:
    # keys go to the focused WeChat widget, and a click only proves that the
    # target window is the one under the cursor. Only when another application
    # owns the foreground is the target window activated first.

    def _input_gate(self) -> None:
        """Prologue of every input: this process must hold the desktop lease, no AppEx popped."""
        require_gui_lease()
        raise_if_cancelled(self)
        self._check_display()
        self.guard_appex()

    def guard_appex(self) -> None:
        """Abort when a WeChatAppEx window appeared since :meth:`open` (a click hit 搜一搜
        or a web link): close it with WM_CLOSE and raise before any further input.

        night10: a stale search-result click opened 搜一搜; the evening the account
        was kicked offline also started a new WeChatAppEx. Every input re-checks.
        """
        if self.appex_baseline is None:
            return
        import win32con
        import win32gui
        new = appex_windows() - self.appex_baseline
        if not new:
            return
        titles = []
        for hwnd in new:
            titles.append(f'{win32gui.GetClassName(hwnd)}「{win32gui.GetWindowText(hwnd)}」')
            require_gui_lease()
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        raise AppExWindowOpened(f'GUI 动作中出现 WeChatAppEx 窗口 {"、".join(titles)}，已关闭并中止')

    def _require_owned(self, hwnd: int) -> None:
        import win32gui
        import win32process
        from backend.core.devices.desktop_input import NativeInputError
        # IsWindow is only a snapshot: the handle can disappear before querying
        # its PID. Keep that native exception as the cause and attach evidence.
        try:
            if win32gui.IsWindow(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1] == self.pid:
                return
            raise RuntimeError('目标窗口不属于已核验的微信账号进程；原句柄失效或归属变化，须重新核验后重试')
        except Exception as exc:
            raise NativeInputError('核验微信窗口', exc,
                                   target_pid=self.pid, target_hwnd=hwnd) from exc

    def _focus(self, hwnd: int) -> None:
        require_gui_lease()
        from backend.core.devices.window_projection import focus_projection_window
        from backend.core.devices.desktop_input import NativeInputError
        import win32process
        try:
            focus_projection_window(hwnd)
        except Exception as exc:
            # Exit also restores a different application's original window.
            try:
                pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            except Exception:
                pid = None
            raise NativeInputError('激活窗口', exc, target_pid=pid, target_hwnd=hwnd) from exc

    def restore_download_focus(self, hwnd: int) -> bool:
        """Restore this exact WeChat window; return whether it had lost focus."""
        import win32gui
        require_gui_lease()
        raise_if_cancelled(self)
        self._require_owned(hwnd)
        if win32gui.GetForegroundWindow() != hwnd:
            self.guard_appex()
            self._focus(hwnd)
            return True
        return False

    def _owned_foreground(self, hwnd: int) -> int:
        """The foreground window if it is this account's, else ``hwnd`` after activating it."""
        import win32gui
        import win32process
        self._require_owned(hwnd)
        foreground = win32gui.GetForegroundWindow()
        if foreground and win32process.GetWindowThreadProcessId(foreground)[1] == self.pid:
            return foreground
        self._focus(hwnd)
        return hwnd

    def _set_topmost(self, hwnd: int, *, enabled: bool) -> None:
        """Change stacking only for this account's window; the operation restores it."""
        import win32con
        import win32gui
        require_gui_lease()
        self._require_owned(hwnd)
        win32gui.SetWindowPos(hwnd, win32con.HWND_TOPMOST if enabled else win32con.HWND_NOTOPMOST,
                              0, 0, 0, 0, win32con.SWP_NOACTIVATE | win32con.SWP_NOSIZE |
                              win32con.SWP_NOMOVE | win32con.SWP_NOOWNERZORDER)

    def _promote_if_covered(self, hwnd: int, covering: int) -> bool:
        """A foreground window may still be behind another app's always-on-top window."""
        import win32con
        import win32gui
        import win32process
        if not covering or not win32gui.IsWindow(covering):
            return False
        if win32process.GetWindowThreadProcessId(covering)[1] == self.pid:
            return False
        if (win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOPMOST
                or not win32gui.GetWindowLong(covering, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOPMOST):
            return False
        self._set_topmost(hwnd, enabled=True)
        self._promoted_windows.append(hwnd)
        return True

    def _point(self, hwnd: int, x: float, y: float, *, logical: bool = True) -> tuple[int, int]:
        """Screen point of client pixel (x, y), proven to hit ``hwnd`` itself.

        A normal top-level WeChat window (image viewer, chat record) can sit
        behind the main window; it is raised once. Qt popups (``ToolSaveBits``)
        are never activated, because activation closes them.
        """
        import win32gui
        from backend.core.devices.window_capture_preview import get_capture_rect
        from backend.core.devices.window_projection import _cursor_pos, _root_window_at, _set_cursor, pointer_targets
        popup = win32gui.GetClassName(hwnd).endswith('ToolSaveBits')
        for attempt in range(3):
            self._check_display()
            rect = get_capture_rect(hwnd, 'client')
            width, height = rect[2] - rect[0], rect[3] - rect[1]
            if logical:
                dpi = window_dpi(hwnd)
                expected = self._captured_geometry.get(hwnd)
                if expected is not None and (width, height, dpi) != expected:
                    raise WindowGeometryChanged('微信目标窗口尺寸或缩放已变化；请重新定位，未点击')
                width, height = logical_size((width, height), dpi)
            if not (0 <= x < width and 0 <= y < height):
                raise ValueError(f'点击坐标越界：({x:.0f},{y:.0f}) 不在 {width}x{height} 内')
            point = pointer_targets(rect, 'click', x / width, y / height, [])[0]
            try:
                _set_cursor(point)
            except Exception as exc:
                from backend.core.devices.desktop_input import NativeInputError
                raise NativeInputError('定位鼠标', exc, target_pid=self.pid, target_hwnd=hwnd) from exc
            if _cursor_pos() != tuple(point):
                raise RuntimeError(f'鼠标未到达目标点 {point}，未点击')
            hit = _root_window_at(point)
            if hit == hwnd:
                if get_capture_rect(hwnd, 'client') != rect or (logical and window_dpi(hwnd) != dpi):
                    raise WindowGeometryChanged('微信目标布局在定位鼠标后变化，未点击')
                return point
            if attempt == 0 and not popup:
                self._focus(hwnd)
                continue
            if attempt == 1 and logical and not popup and self._promote_if_covered(hwnd, hit):
                continue
            other = f'{win32gui.GetClassName(hit)}「{win32gui.GetWindowText(hit)}」' if hit and win32gui.IsWindow(hit) else '无窗口'
            raise RuntimeError(f'目标点 {point} 处是 {other}，不是目标微信窗口（被遮挡或已关闭），未点击')

    def close(self, hwnd: int) -> None:
        """Close an owned secondary window (viewer, record) like its × button: WM_CLOSE."""
        import win32con
        import win32gui
        require_gui_lease()
        self._require_owned(hwnd)
        if hwnd == self.main_hwnd:
            raise ValueError('不关闭微信主窗口')
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)

    def click(self, hwnd: int, x: float, y: float, *, double: bool = False, button: str = 'left') -> None:
        """Click client pixel (x, y) of an owned window without re-activating WeChat."""
        self._input_gate()
        import win32con
        from backend.core.devices.window_projection import _mouse_event
        down, up = {'left': (win32con.MOUSEEVENTF_LEFTDOWN, win32con.MOUSEEVENTF_LEFTUP),
                    'right': (win32con.MOUSEEVENTF_RIGHTDOWN, win32con.MOUSEEVENTF_RIGHTUP)}[button]
        self._owned_foreground(hwnd)
        for repeat in range(2 if double else 1):
            self._point(hwnd, x, y)  # re-proven before every press
            try:
                _mouse_event(down)
                time.sleep(0.025)
            finally:
                _mouse_event(up)
            if double and repeat == 0:
                time.sleep(0.06)

    def drag(self, hwnd: int, x: float, y: float, to_x: float, *, to_y: float | None = None, steps: int = 12) -> None:
        """Left-button drag from client pixel (x, y) to (to_x, to_y) with stepped moves."""
        self._input_gate()
        import win32con
        from backend.core.devices.window_projection import _mouse_event, _set_cursor
        self._owned_foreground(hwnd)
        start = self._point(hwnd, x, y)
        scale = window_dpi(hwnd) / STANDARD_DPI
        end = (start[0] + round((to_x - x) * scale),
               start[1] + round(((y if to_y is None else to_y) - y) * scale))
        try:
            _mouse_event(win32con.MOUSEEVENTF_LEFTDOWN)
            time.sleep(0.08)
            for index in range(1, steps + 1):
                require_gui_lease()
                self._check_display()
                if self.stop_event is not None and self.stop_event.is_set():
                    raise InterruptedError('微信拖动已取消')
                _set_cursor((round(start[0] + (end[0] - start[0]) * index / steps),
                             round(start[1] + (end[1] - start[1]) * index / steps)))
                time.sleep(0.02)
            time.sleep(0.08)
        finally:
            _mouse_event(win32con.MOUSEEVENTF_LEFTUP)

    def scroll(self, hwnd: int, x: float, y: float, delta: int) -> None:
        """Wheel at client pixel (x, y); positive ``delta`` scrolls content up (older)."""
        self._input_gate()
        import win32con
        from backend.core.devices.window_projection import _mouse_event
        self._owned_foreground(hwnd)
        self._point(hwnd, x, y)
        _mouse_event(win32con.MOUSEEVENTF_WHEEL, int(delta))

    def key(self, hwnd: int, vk: int, *, ctrl: bool = False, shift: bool = False) -> None:
        """One key (or Ctrl/Shift+key) to the focused WeChat widget."""
        self._input_gate()
        from backend.core.devices.window_projection import projection_shortcut
        projection_shortcut(self._owned_foreground(hwnd), vk, ctrl=ctrl, shift=shift)

    def type_text(self, hwnd: int, text: str) -> None:
        """Committed Unicode at the focused WeChat widget's caret; never touches the clipboard."""
        self._input_gate()
        from backend.core.devices.window_projection import type_projection_text
        type_projection_text(self._owned_foreground(hwnd), text)

    # -- deliberately opened WeChatAppEx pages ---------------------------------

    @contextmanager
    def appex_pages(self, *, close_timeout: float = 3.0):
        """Block in which a deliberate click may open WeChatAppEx pages (公众号 profile, article).

        Inside it new AppEx windows do not abort input and :meth:`appex_click` /
        :meth:`appex_scroll` may target them (Chromium windows of another
        process). On exit every AppEx window opened since entering is closed
        with WM_CLOSE and the guard resumes with its old baseline, so a page
        that refused to close still fails the next input closed.
        """
        import win32con
        import win32gui
        require_gui_lease()
        saved, self._appex_entry, self.appex_baseline = self.appex_baseline, appex_windows(), None
        failure = None
        try:
            yield
        except BaseException as exc:
            failure = exc
            raise
        finally:
            errors = []
            try:
                opened = appex_windows() - self._appex_entry
                for hwnd in opened:
                    require_gui_lease()
                    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                deadline = time.monotonic() + close_timeout
                while opened & appex_windows() and time.monotonic() < deadline:
                    time.sleep(0.2)
                if opened & appex_windows():
                    raise RuntimeError('本次打开的微信文章窗口未能关闭')
            except Exception as exc:
                errors.append(exc)
            finally:
                self._appex_entry, self.appex_baseline = None, saved
            _finish_cleanup(failure, errors)

    def appex_opened(self) -> list[int]:
        """AppEx windows opened since :meth:`appex_pages` was entered."""
        if self._appex_entry is None:
            raise RuntimeError('不在 appex_pages() 内')
        return sorted(appex_windows() - self._appex_entry)

    def _appex_target(self, hwnd: int) -> None:
        import win32gui
        self._input_gate()
        if hwnd not in self.appex_opened():
            raise RuntimeError('目标不是本次打开的 WeChatAppEx 页面')
        if win32gui.GetForegroundWindow() != hwnd:
            self._focus(hwnd)

    def appex_click(self, hwnd: int, x: float, y: float) -> None:
        """Left click at client pixel (x, y) of an AppEx page opened inside :meth:`appex_pages`."""
        import win32con
        from backend.core.devices.window_projection import _mouse_event
        self._appex_target(hwnd)
        self._point(hwnd, x, y, logical=False)
        try:
            _mouse_event(win32con.MOUSEEVENTF_LEFTDOWN)
            time.sleep(0.025)
        finally:
            _mouse_event(win32con.MOUSEEVENTF_LEFTUP)

    def appex_scroll(self, hwnd: int, x: float, y: float, delta: int) -> None:
        """Wheel at client pixel (x, y) of an AppEx page; negative ``delta`` scrolls down."""
        import win32con
        from backend.core.devices.window_projection import _mouse_event
        self._appex_target(hwnd)
        self._point(hwnd, x, y, logical=False)
        _mouse_event(win32con.MOUSEEVENTF_WHEEL, int(delta))


def rect_within(actual, target, tolerance: int = 1) -> bool:
    return max(abs(a - b) for a, b in zip(actual, target)) <= tolerance


def outer_for_visible(outer, visible, target) -> tuple[int, int, int, int]:
    """SetWindowPos x, y, w, h that put the visible edges on ``target`` despite invisible borders."""
    x = target[0] - (visible[0] - outer[0])
    y = target[1] - (visible[1] - outer[1])
    width = target[2] - target[0] + (outer[2] - outer[0]) - (visible[2] - visible[0])
    height = target[3] - target[1] + (outer[3] - outer[1]) - (visible[3] - visible[1])
    return x, y, width, height


def standard_rect(work_area, size=None, *, dpi=STANDARD_DPI) -> tuple[int, int, int, int]:
    """Use the right column and full work height; widen only for a usable chat."""
    left, top, right, bottom = work_area
    available_width, available_height = right - left, bottom - top
    if size is None:
        minimum = round((MIN_CLIENT_SIZE[0] + 2) * dpi / STANDARD_DPI)
        size = (max(available_width - available_width // 2, minimum), available_height)
    width, height = min(size[0], available_width), min(size[1], available_height)
    return right - width, top, right, top + height


def input_top_for_height(height: int) -> int:
    """Keep a usable transcript on short screens; otherwise keep the composer height fixed."""
    return max(INPUT_SEARCH[0], STANDARD_LAYOUT['input_top_y'] + height - STANDARD_LAYOUT['client_size'][1])


def layout_for_client(client_size: tuple[int, int], visible_size=STANDARD_SIZE) -> dict:
    return {**STANDARD_LAYOUT, 'visible_size': visible_size, 'client_size': client_size,
            'input_top_y': input_top_for_height(client_size[1])}


def measure_layout(image: np.ndarray) -> dict:
    """Nav edge x, list/chat divider x and message/input boundary y of a main client frame."""
    from .match import pane_boundary, pane_divider
    divider = pane_divider(image, DIVIDER_SEARCH)
    input_top = None
    if divider is not None:
        height_delta = image.shape[0] - STANDARD_LAYOUT['client_size'][1]
        search = (INPUT_SEARCH[0], INPUT_SEARCH[1] + height_delta)
        input_top = pane_boundary(image, search, (divider + 20, image.shape[1] - 30))
    return {'nav_edge_x': pane_divider(image, NAV_SEARCH), 'divider_x': divider, 'input_top_y': input_top}


def chat_panel_open(windows: 'WeChatWindows') -> bool:
    """Whether the 聊天面板 scene is recognized on the main window (bottom-anchored toolbar)."""
    from .context import WeChatContext
    context = WeChatContext(windows)
    frame = context.is_visible('聊天面板', update=True)
    return frame is not None and frame.main


def layout_drift(measured: int, target: int, dragged: bool = False) -> bool:
    """True when a boundary needs a drag: beyond 2px initially, beyond 1px after any drag."""
    return abs(measured - target) > (ALIGN_TOLERANCE if dragged else DRIFT_TOLERANCE)


def divider_offset(measured: int, target: int = STANDARD_LAYOUT['divider_x'], tolerance: int = DRIFT_TOLERANCE) -> bool:
    """True when the divider is far enough off that annotated boxes would miss."""
    return abs(measured - target) > tolerance
