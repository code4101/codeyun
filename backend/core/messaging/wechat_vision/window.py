"""One WeChat account's native windows as a deterministic device.

``WeChatWindows.open(account_id)`` pins the account's process (``check_account``
PID), finds its main window, and for the duration of the block:

* restores a minimized main window *without activating it* (PrintWindow cannot
  capture an iconic window) and resizes it to ``STANDARD_SIZE`` so annotated
  boxes map 1:1 onto live frames;
* on exit restores the original rectangle, minimized state and foreground window.

Capture uses PrintWindow, which returns real WeChat pixels even when the window
is covered (verified on WeChat 4.x Qt). Input needs the real foreground, so
every input first focuses the target window; callers serialize through the
``DESKTOP_GUI_RESOURCE`` lease. Coordinates are client pixels of the target
window on a per-monitor DPI aware thread.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import time

import numpy as np

STANDARD_SIZE = (960, 1040)  # outer window size; assets are captured at this size
MAIN_CLASS_SUFFIX = 'QWindowIcon'
SETTLE_SECONDS = 0.8


@dataclass(frozen=True)
class WindowFrame:
    """One captured top-level window: identity, geometry and BGR pixels."""

    hwnd: int
    cls: str
    title: str
    main: bool
    client: tuple[int, int, int, int]  # screen rect of the client area
    image: np.ndarray = field(repr=False)

    @property
    def size(self) -> tuple[int, int]:
        return self.image.shape[1], self.image.shape[0]


def process_windows(pid: int) -> list[int]:
    """Visible top-level windows of ``pid`` in Z order (topmost first)."""
    import win32gui
    import win32process
    found: list[int] = []

    def collect(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1] == pid:
            found.append(hwnd)
        return True
    win32gui.EnumWindows(collect, None)
    return found


def find_main_window(pid: int) -> int:
    import win32gui
    mains = [hwnd for hwnd in process_windows(pid)
             if win32gui.GetClassName(hwnd).endswith(MAIN_CLASS_SUFFIX) and win32gui.GetWindowText(hwnd) == '微信']
    if len(mains) != 1:
        raise RuntimeError(f'微信主窗口不唯一或不存在（{len(mains)} 个）')
    return mains[0]


class WeChatWindows:
    """Pinned windows of one account. Use :meth:`open`; do not construct directly."""

    def __init__(self, account_id: str, pid: int, main_hwnd: int):
        self.account_id = account_id
        self.pid = pid
        self.main_hwnd = main_hwnd

    @classmethod
    @contextmanager
    def open(cls, account_id: str, *, pid: int | None = None, standard_size=STANDARD_SIZE):
        import win32gui
        import win32con
        from backend.core.devices.window_capture_preview import set_dpi_awareness
        set_dpi_awareness()
        if pid is None:
            from pyxllib.autogui.wechat_accounts import check_account
            pid = int(check_account(account_id, [])['sender']['pid'])
        main = find_main_window(pid)
        foreground = win32gui.GetForegroundWindow()
        iconic = bool(win32gui.IsIconic(main))
        if iconic:
            win32gui.ShowWindow(main, win32con.SW_SHOWNOACTIVATE)
            time.sleep(SETTLE_SECONDS)
        original = win32gui.GetWindowRect(main)
        windows = cls(account_id, pid, main)
        try:
            if standard_size:
                windows._fit(standard_size)
            yield windows
        finally:
            try:
                flags = win32con.SWP_NOACTIVATE | win32con.SWP_NOZORDER
                win32gui.SetWindowPos(main, 0, original[0], original[1],
                                      original[2] - original[0], original[3] - original[1], flags)
                if foreground and foreground != main and win32gui.IsWindow(foreground):
                    windows._focus(foreground)
            finally:
                if iconic:
                    win32gui.ShowWindow(main, win32con.SW_MINIMIZE)

    def _fit(self, size: tuple[int, int]) -> None:
        """Resize the main window to ``size`` inside its monitor's work area."""
        import win32api
        import win32con
        import win32gui
        width, height = size
        work = win32api.GetMonitorInfo(win32api.MonitorFromWindow(self.main_hwnd, win32con.MONITOR_DEFAULTTONEAREST))['Work']
        if work[2] - work[0] < width or work[3] - work[1] < height:
            raise RuntimeError(f'显示器工作区小于微信标准尺寸 {width}x{height}')
        left, top, _, _ = win32gui.GetWindowRect(self.main_hwnd)
        left = min(max(left, work[0]), work[2] - width)
        top = min(max(top, work[1]), work[3] - height)
        win32gui.SetWindowPos(self.main_hwnd, 0, left, top, width, height,
                              win32con.SWP_NOACTIVATE | win32con.SWP_NOZORDER)
        time.sleep(SETTLE_SECONDS)
        rect = win32gui.GetWindowRect(self.main_hwnd)
        if (rect[2] - rect[0], rect[3] - rect[1]) != (width, height):
            raise RuntimeError(f'微信窗口未能固定为 {width}x{height}：{rect}')

    # -- observation --------------------------------------------------------

    def capture(self) -> list[WindowFrame]:
        """Capture every visible window of the account; the main window first.

        Popups close asynchronously (Esc, a click elsewhere), so a window that
        vanishes between enumeration and capture is simply not part of this frame.
        GDI calls also fail transiently while a window resizes or repaints
        (``win32ui.error: DeleteDC failed``); each window gets one retry.
        """
        import win32gui
        from backend.core.devices.window_capture_preview import capture_by_printwindow, get_capture_rect, looks_blank
        if not win32gui.IsWindow(self.main_hwnd):
            raise RuntimeError('微信主窗口已关闭')
        frames = []
        for hwnd in process_windows(self.pid):
            for attempt in range(2):
                try:
                    if win32gui.IsIconic(hwnd):
                        break
                    image = capture_by_printwindow(hwnd, 'client')
                    if image is not None and not looks_blank(image):
                        frames.append(WindowFrame(hwnd=hwnd, cls=win32gui.GetClassName(hwnd),
                                                  title=win32gui.GetWindowText(hwnd), main=hwnd == self.main_hwnd,
                                                  client=get_capture_rect(hwnd, 'client'),
                                                  image=np.ascontiguousarray(image[:, :, :3])))
                    break
                except Exception:  # pywintypes.error / win32ui.error / OSError
                    if not win32gui.IsWindow(hwnd):
                        break  # closed meanwhile: not part of this frame
                    if attempt == 1:
                        raise
                    time.sleep(0.15)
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

    def _require_owned(self, hwnd: int) -> None:
        import win32gui
        import win32process
        if not win32gui.IsWindow(hwnd) or win32process.GetWindowThreadProcessId(hwnd)[1] != self.pid:
            raise RuntimeError('目标窗口不属于已核验的微信账号进程')

    def _focus(self, hwnd: int) -> None:
        from backend.core.devices.window_projection import focus_projection_window
        focus_projection_window(hwnd)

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

    def _point(self, hwnd: int, x: float, y: float) -> tuple[int, int]:
        """Screen point of client pixel (x, y), proven to hit ``hwnd`` itself.

        A normal top-level WeChat window (image viewer, chat record) can sit
        behind the main window; it is raised once. Qt popups (``ToolSaveBits``)
        are never activated, because activation closes them.
        """
        import win32gui
        from backend.core.devices.window_capture_preview import get_capture_rect
        from backend.core.devices.window_projection import _cursor_pos, _root_window_at, _set_cursor, pointer_targets
        for attempt in range(2):
            rect = get_capture_rect(hwnd, 'client')
            width, height = rect[2] - rect[0], rect[3] - rect[1]
            if not (0 <= x < width and 0 <= y < height):
                raise ValueError(f'点击坐标越界：({x:.0f},{y:.0f}) 不在 {width}x{height} 内')
            point = pointer_targets(rect, 'click', x / width, y / height, [])[0]
            _set_cursor(point)
            if _cursor_pos() != tuple(point):
                raise RuntimeError(f'鼠标未到达目标点 {point}，未点击')
            hit = _root_window_at(point)
            if hit == hwnd:
                return point
            if attempt == 0 and not win32gui.GetClassName(hwnd).endswith('ToolSaveBits'):
                self._focus(hwnd)
                continue
            other = f'{win32gui.GetClassName(hit)}「{win32gui.GetWindowText(hit)}」' if hit and win32gui.IsWindow(hit) else '无窗口'
            raise RuntimeError(f'目标点 {point} 处是 {other}，不是目标微信窗口（被遮挡或已关闭），未点击')

    def close(self, hwnd: int) -> None:
        """Close an owned secondary window (viewer, record) like its × button: WM_CLOSE."""
        import win32con
        import win32gui
        self._require_owned(hwnd)
        if hwnd == self.main_hwnd:
            raise ValueError('不关闭微信主窗口')
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)

    def click(self, hwnd: int, x: float, y: float, *, double: bool = False, button: str = 'left') -> None:
        """Click client pixel (x, y) of an owned window without re-activating WeChat."""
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

    def scroll(self, hwnd: int, x: float, y: float, delta: int) -> None:
        """Wheel at client pixel (x, y); positive ``delta`` scrolls content up (older)."""
        import win32con
        from backend.core.devices.window_projection import _mouse_event
        self._owned_foreground(hwnd)
        self._point(hwnd, x, y)
        _mouse_event(win32con.MOUSEEVENTF_WHEEL, int(delta))

    def key(self, hwnd: int, vk: int, *, ctrl: bool = False) -> None:
        """One key (or Ctrl+key) to the focused WeChat widget."""
        from backend.core.devices.window_projection import projection_shortcut
        projection_shortcut(self._owned_foreground(hwnd), vk, ctrl=ctrl)

    def type_text(self, hwnd: int, text: str) -> None:
        """Committed Unicode at the focused WeChat widget's caret; never touches the clipboard."""
        from backend.core.devices.window_projection import type_projection_text
        type_projection_text(self._owned_foreground(hwnd), text)
