"""Application window projection: bounded snapshots, changed tiles and explicit input.

This view never creates another agent runtime. The selected native window owns
all operations. Capture restores minimized windows; input verifies identity and size.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from collections import OrderedDict
from io import BytesIO
import threading
import time
import uuid

import numpy as np
from PIL import Image

from backend.core.devices.window_capture_preview import (
    iter_windows, capture_by_printwindow,
    activate_window, get_capture_rect, set_dpi_awareness, capture_by_screen, click_window_title_bar, restore_window,
    get_extended_window_rect,
)

_lock = threading.Lock()
_frames: OrderedDict[str, tuple[float, int | str, np.ndarray]] = OrderedDict()
_input_secret = secrets.token_bytes(32)
FANXIU_ADB_WINDOW_ID = 'fanxiu:adb-display'


def _window_identity(hwnd: int) -> str:
    """Process creation time prevents a recycled HWND/PID accepting old input."""
    import psutil
    import win32process
    pid = win32process.GetWindowThreadProcessId(hwnd)[1]
    return f'{hwnd}:{pid}:{psutil.Process(pid).create_time()}'


def input_token(identity: str, width: int, height: int) -> str:
    """Geometry authorization is independent of short-lived pixel caches."""
    data = base64.urlsafe_b64encode(json.dumps([identity,width,height], separators=(',',':')).encode()).decode().rstrip('=')
    signature = hmac.new(_input_secret,data.encode(),hashlib.sha256).hexdigest()
    return f'{data}.{signature}'


def validate_input_token(token: str, identity: str, width: int, height: int) -> None:
    try:
        data, signature = token.rsplit('.',1)
        expected = hmac.new(_input_secret,data.encode(),hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature,expected):
            raise ValueError()
        saved_identity, saved_width, saved_height = json.loads(base64.urlsafe_b64decode(data + '=' * (-len(data)%4)))
    except (ValueError, TypeError, UnicodeError):
        raise ValueError('连接已更新，请刷新画面后操作') from None
    if saved_identity != identity:
        raise ValueError('桌面窗口已切换，请刷新后操作')
    if (saved_width,saved_height) != (width,height):
        raise ValueError('窗口尺寸已变化，请刷新后操作')


def focus_projection_window(hwnd: int, attempts: int = 3) -> None:
    """Make ``hwnd`` the foreground window and prove it, or stop before any input.

    Plain SetForegroundWindow from a background service is refused by the
    foreground lock (ForegroundLockTimeout), so each attempt joins the current
    foreground input queue first; retries add an ALT tap, which Windows counts
    as user input. A hidden (tray) or minimized window is shown first. The
    title-bar click fallback only fires when the point really hits ``hwnd``:
    a covered window's title bar belongs to whatever covers it.
    """
    import win32con
    import win32gui
    if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE if win32gui.IsIconic(hwnd) else win32con.SW_SHOW)
    activate_window(hwnd)
    for attempt in range(attempts):
        if win32gui.GetForegroundWindow() == hwnd:
            return
        if attempt:
            _tap_alt()
        _join_foreground(hwnd)
        time.sleep(0.05 * (attempt + 1))
    if win32gui.GetForegroundWindow() != hwnd:
        try:
            click_window_title_bar(hwnd, require_hit=True)
        except RuntimeError:
            pass
    foreground = win32gui.GetForegroundWindow()
    if foreground != hwnd:
        if window_requires_elevation(hwnd):
            raise RuntimeError('应用以管理员权限运行，当前后端权限较低；需以管理员权限运行后端才能控制该窗口')
        holder = f'「{win32gui.GetWindowText(foreground)}」' if foreground and win32gui.IsWindow(foreground) else '无'
        raise RuntimeError(f'无法取得应用窗口焦点（前台仍是{holder}），操作已停止')


def _tap_alt() -> None:
    import win32api
    import win32con
    win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_EXTENDEDKEY, 0)
    win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_EXTENDEDKEY | win32con.KEYEVENTF_KEYUP, 0)


def _join_foreground(hwnd: int) -> None:
    """One SetForegroundWindow inside the joined foreground/target input queues."""
    import win32api
    import win32gui
    import win32process
    import pywintypes
    current = win32api.GetCurrentThreadId()
    foreground = win32gui.GetForegroundWindow()
    threads = {win32process.GetWindowThreadProcessId(handle)[0] for handle in (foreground,hwnd) if handle}
    joined = []
    try:
        for thread in threads - {current}:
            try:
                win32process.AttachThreadInput(current,thread,True)
                joined.append(thread)
            except (OSError, pywintypes.error):
                # Elevated apps may reject queue attachment.
                continue
        try:
            win32gui.BringWindowToTop(hwnd)
            win32gui.SetForegroundWindow(hwnd)
        except (OSError, pywintypes.error):
            pass
    finally:
        for thread in reversed(joined):
            win32process.AttachThreadInput(current,thread,False)


def window_requires_elevation(hwnd: int) -> bool:
    """Explain a real Windows integrity boundary rather than reporting capture failure."""
    import win32api
    import win32con
    import win32process
    import win32security
    import pywintypes
    try:
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        process = win32api.OpenProcess(0x1000, False, pid)
        try:
            target = win32security.OpenProcessToken(process, win32con.TOKEN_QUERY)
            current = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
            try:
                return bool(win32security.GetTokenInformation(target, win32security.TokenElevation)) and not bool(win32security.GetTokenInformation(current, win32security.TokenElevation))
            finally:
                target.Close(); current.Close()
        finally:
            process.Close()
    except pywintypes.error:
        return False


def _codex_window():
    import psutil
    import win32process
    set_dpi_awareness()
    windows = []
    for window in iter_windows():
        try:
            pid = win32process.GetWindowThreadProcessId(window.hwnd)[1]
            # Codex may be hosted by the unified ChatGPT desktop application.
            if psutil.Process(pid).name().lower() in {'codex.exe', 'chatgpt.exe'}:
                windows.append(window)
        except (psutil.Error, OSError):
            continue
    if not windows:
        raise RuntimeError('未找到可见的 Codex 桌面窗口，请打开窗口并取消最小化')
    return max(windows, key=lambda window: window.area)


def list_projection_windows() -> list[dict]:
    """Opened windows including minimized ones; enumeration never activates apps.

    This owner-facing view lists WeChat too. Agent-driven WeChat work still uses
    the archive API; that automation rule must not hide a human's open windows.
    Window identity includes process creation time, not just a recycled HWND.
    """
    import psutil
    import win32process
    from backend.core.devices.window_icons import window_icon
    set_dpi_awareness()
    rows = []
    for window in iter_windows(include_minimized=True):
        # Desktop/taskbar/input-service surfaces are not application windows.
        if window.class_name.lower() in {'progman', 'workerw', 'shell_traywnd', 'shell_secondarytraywnd'}:
            continue
        try:
            pid = win32process.GetWindowThreadProcessId(window.hwnd)[1]
            app = psutil.Process(pid)
            process = app.name()
            if process.lower() in {'textinputhost.exe', 'codex-computer-use.exe'}:
                continue
            try:
                executable = app.exe()
            except (psutil.Error, OSError):
                executable = ''
            rows.append(dict(id=_window_identity(window.hwnd), title=window.title,
                             application=process, width=window.width, height=window.height,
                             icon=window_icon(window.hwnd, executable)))
        except (psutil.Error, OSError):
            continue
    rows.append(dict(id=FANXIU_ADB_WINDOW_ID, title='凡修模拟器（独立画面）',
                     application='ADB · 只读查看', width=0, height=0, read_only=True,
                     icon=next((row['icon'] for row in rows
                                if row['application'].lower() == 'mumunxmain.exe' and row['icon']),
                               next((row['icon'] for row in rows
                                     if 'mumu' in row['application'].lower() and row['icon']), None))))
    return sorted(rows, key=lambda row: (row['application'].lower(), row['title']))


def selected_window(window_id: str):
    """Resolve a live, visible window and reject replaced or excluded applications."""
    allowed = {row['id'] for row in list_projection_windows()}
    if window_id not in allowed:
        raise ValueError('窗口已关闭或不支持操作，请刷新窗口清单')
    for window in iter_windows(include_minimized=True):
        if str(window.hwnd) == window_id.split(':', 1)[0]:
            return window
    raise ValueError('窗口已关闭，请刷新窗口清单')


def activate_projection_window(window_id: str) -> dict:
    """Explicit user selection restores and foregrounds the chosen application."""
    if window_id == FANXIU_ADB_WINDOW_ID:
        return {'activated': False, 'window_id': window_id}
    with _lock:
        window = selected_window(window_id)
        try:
            focus_projection_window(window.hwnd)
        except RuntimeError as exc:
            if not window_requires_elevation(window.hwnd):
                raise
            require_uncovered_window(window.hwnd)
            return {'activated': False, 'visible': True, 'window_id': _window_identity(window.hwnd), 'notice': str(exc)}
        # WebView/compositor painting follows foreground activation asynchronously.
        time.sleep(.3)
        return {'activated': True, 'window_id': _window_identity(window.hwnd)}


def require_uncovered_window(hwnd: int) -> None:
    """A screen fallback must not return pixels belonging to an overlapping app."""
    import win32gui
    import win32con
    if win32gui.IsIconic(hwnd):
        raise RuntimeError('窗口已最小化，请点击窗口清单恢复')
    left, top, right, bottom = get_capture_rect(hwnd, 'client')
    above = win32gui.GetWindow(hwnd, win32con.GW_HWNDPREV)
    while above:
        # Context menus and dialogs owned by this app are part of its interaction.
        owned = win32gui.GetAncestor(above, win32con.GA_ROOTOWNER) == win32gui.GetAncestor(hwnd, win32con.GA_ROOTOWNER)
        if not owned and win32gui.IsWindowVisible(above) and not win32gui.IsIconic(above):
            x1,y1,x2,y2 = win32gui.GetWindowRect(above)
            if max(left,x1) < min(right,x2) and max(top,y1) < min(bottom,y2):
                raise RuntimeError('此应用需要屏幕采集，但窗口被遮挡；请再次点击窗口清单激活')
        above = win32gui.GetWindow(above, win32con.GW_HWNDPREV)


def capture_projection_window(hwnd: int) -> tuple[np.ndarray, str]:
    """Prefer independent window capture; accelerated WebViews may need screen pixels."""
    import mss
    frame = capture_by_printwindow(hwnd, 'client')
    if frame is not None and frame.size and int(frame[:,:,:3].max()) - int(frame[:,:,:3].min()) >= 3:
        return frame, 'window'
    require_uncovered_window(hwnd)
    with mss.mss() as screen:
        frame = capture_by_screen(screen, hwnd, 'client')
    require_uncovered_window(hwnd)
    if frame is None or not frame.size:
        raise RuntimeError('窗口与屏幕采集均失败，请重新激活窗口')
    return frame, 'screen'


def changed_tiles(frame: np.ndarray, previous: np.ndarray | None) -> list[dict]:
    """Lossless WebP preserves small text; unchanged frames carry no image bytes."""
    height, width = frame.shape[:2]
    full = previous is None or previous.shape != frame.shape
    rectangles = [(0, 0, width, height)] if full else [
        (x, y, min(256, width - x), min(256, height - y))
        for y in range(0, height, 256) for x in range(0, width, 256)
        if not np.array_equal(frame[y:y+256, x:x+256], previous[y:y+256, x:x+256])
    ]
    if len(rectangles) > max(8, (width * height / (256 * 256)) * .6):
        rectangles = [(0, 0, width, height)]
    patches = []
    for x, y, w, h in rectangles:
        image = Image.fromarray(frame[y:y+h, x:x+w, :3][:, :, ::-1])
        out = BytesIO()
        image.save(out, format='WEBP', lossless=True, method=2)
        patches.append(dict(x=x, y=y, width=w, height=h,
                            image='data:image/webp;base64,' + base64.b64encode(out.getvalue()).decode()))
    return patches


def projection_frame(token: str | None = None, window_id: str | None = None) -> dict:
    """Capture a native window or the read-only emulator display via public ADB API.

    The emulator display does not activate Windows or submit game input. Its
    pixels use the same bounded tile cache as native windows.
    """
    with _lock:
        if window_id == FANXIU_ADB_WINDOW_ID:
            from backend.core.fanxiu.client.mumu_control import capture_fresh_mumu_adb_stream_frame
            data, _status = capture_fresh_mumu_adb_stream_frame()
            with Image.open(BytesIO(data)) as image:
                frame = np.asarray(image.convert('RGB'))[:, :, ::-1].copy()
            identity = cache_key = FANXIU_ADB_WINDOW_ID
            title, capture_mode = '凡修模拟器（独立画面）', 'adb'
        else:
            window = selected_window(window_id) if window_id else _codex_window()
            restore_window(window.hwnd)
            frame, capture_mode = capture_projection_window(window.hwnd)
            identity, cache_key, title = _window_identity(window.hwnd), window.hwnd, window.title
        if frame is None or not frame.size:
            raise RuntimeError('应用窗口采集失败，请保持窗口打开；当前采集方式不支持该窗口状态')
        if int(frame[:,:,:3].max()) - int(frame[:,:,:3].min()) < 3:
            raise RuntimeError('应用返回空白画面，请恢复窗口并刷新')
        if frame.shape[0] * frame.shape[1] > 16_000_000:
            raise RuntimeError('窗口尺寸过大，请缩小 应用窗口后重试')
        prior = _frames.get(token or '')
        previous = prior[2] if prior and prior[1] == cache_key and time.monotonic() - prior[0] < 120 else None
        patches = changed_tiles(frame, previous)
        next_token = uuid.uuid4().hex
        _frames[next_token] = (time.monotonic(), cache_key, frame)
        while len(_frames) > 12 or (len(_frames) > 1 and sum(value[2].nbytes for value in _frames.values()) > 64 * 1024 * 1024):
            _frames.popitem(last=False)
        return dict(token=next_token, width=frame.shape[1], height=frame.shape[0],
                    input_token='' if capture_mode == 'adb' else input_token(identity,frame.shape[1],frame.shape[0]),
                    window_id=identity,
                    title=title, capture_mode=capture_mode, patches=patches, full=previous is None,
                    image_bytes=sum(len(p['image'].split(',', 1)[1]) * 3 // 4 for p in patches))


UIA_NODE_LIMIT = 6000  # UIA elements walked per read; more marks the read truncated
UIA_DOCUMENT_LIMIT = 8
UIA_VALUE_LIMIT = 8192  # characters of one Document value


def _uia_walk(hwnd: int):
    """(control, depth) of the window's UIA subtree, top first, depth-first; read-only."""
    import uiautomation as auto
    return auto.WalkControl(auto.ControlFromHandle(hwnd), includeTop=True, maxDepth=64)


def _uia_document(control) -> bool:
    import uiautomation as auto
    return control.ControlType == auto.ControlType.DocumentControl


def _uia_value(control) -> str:
    import uiautomation as auto
    return str(control.GetPropertyValue(auto.PropertyId.ValueValueProperty) or '')


def _window_application(hwnd: int) -> str:
    import psutil
    import win32process
    return psutil.Process(win32process.GetWindowThreadProcessId(hwnd)[1]).name()


def projection_window_documents(window_id: str) -> dict:
    """Read-only UIA: the Document elements of one listed native window; no input, focus or capture.

    Each document carries its name, ValuePattern value (an embedded browser exposes its URL) and
    whether it lies inside another document (an iframe).  The window identity is checked before
    and after the walk, so a replaced window raises instead of answering for another.  Bounded:
    ``truncated`` is set when the walk, the document count or a value hits its cap.
    """
    if window_id == FANXIU_ADB_WINDOW_ID:
        raise ValueError('凡修独立画面没有原生窗口文档')
    from backend.core.devices.ui_automation import ensure_ui_automation_thread_context
    window = selected_window(window_id)
    if _window_identity(window.hwnd) != window_id:
        raise ValueError('桌面窗口已切换，请刷新后操作')
    documents, stack, truncated = [], [], False
    read_at = time.monotonic()  # the walk starts after this; a caller compares it with its capture
    with ensure_ui_automation_thread_context():
        for count, (control, depth) in enumerate(_uia_walk(window.hwnd)):
            if count >= UIA_NODE_LIMIT:
                truncated = True
                break
            while stack and stack[-1] >= depth:
                stack.pop()
            if not _uia_document(control):
                continue
            if len(documents) == UIA_DOCUMENT_LIMIT:
                truncated = True
                break
            value = _uia_value(control)
            truncated = truncated or len(value) > UIA_VALUE_LIMIT
            documents.append(dict(name=str(control.Name or ''), value=value[:UIA_VALUE_LIMIT], nested=bool(stack)))
            stack.append(depth)
    if _window_identity(window.hwnd) != window_id:
        raise ValueError('桌面窗口已切换，请刷新后操作')
    return dict(window_id=window_id, application=_window_application(window.hwnd), read_at=read_at,
                documents=documents, truncated=truncated)


UIA_CONTROL_TYPES = ('EditControl', 'TextControl')  # default types of a bounded control read
UIA_OPT_IN_CONTROL_TYPES = ('ListItemControl',)  # read only when explicitly requested (full name of a row)
UIA_CONTROL_LIMIT = 32


class UIAReadError(RuntimeError):
    """A UIA call failed mid-read; carries the exception class only, never a partial answer."""


def _client_rect(hwnd: int) -> tuple[int, int, int, int]:
    """Client area in screen pixels (left, top, right, bottom), the space a projection frame captures."""
    return tuple(get_capture_rect(hwnd, 'client'))


def _uia_control_type(control) -> str:
    return str(control.ControlTypeName)


def _uia_rect(control) -> tuple[float, float, float, float]:
    """UIA BoundingRectangle: screen pixels (left, top, right, bottom)."""
    rect = control.BoundingRectangle
    return rect.left, rect.top, rect.right, rect.bottom


def _uia_is_password(control) -> bool:
    import uiautomation as auto
    return bool(control.GetPropertyValue(auto.PropertyId.IsPasswordProperty))


def _uia_props(control) -> dict:
    """Name, help text and (only when ValuePattern is exposed) the exact value and read-only flag."""
    import uiautomation as auto
    has_value = bool(control.GetPropertyValue(auto.PropertyId.IsValuePatternAvailableProperty))
    return dict(name=str(control.Name or ''),
                help_text=str(control.GetPropertyValue(auto.PropertyId.HelpTextProperty) or ''),
                value=str(control.GetPropertyValue(auto.PropertyId.ValueValueProperty) or '') if has_value else None,
                is_readonly=bool(control.GetPropertyValue(auto.PropertyId.ValueIsReadOnlyProperty)) if has_value else None)


def _client_bounds(bounds_xywh, width: int, height: int) -> tuple[float, float, float, float]:
    import math
    try:
        x, y, w, h = (float(v) for v in bounds_xywh)
    except (TypeError, ValueError):
        raise ValueError('bounds_xywh 须为 4 个数') from None
    if not all(math.isfinite(v) for v in (x, y, w, h)) or w <= 0 or h <= 0 or x < 0 or y < 0 \
            or x + w > width or y + h > height:
        raise ValueError('bounds_xywh 须为窗口客户区内的非空有限区域')
    return x, y, w, h


def projection_window_controls(window_id: str, *, bounds_xywh, control_types=UIA_CONTROL_TYPES) -> dict:
    """Read-only UIA: exact name/value/help text of Edit/Text (or opted-in ListItem) controls in client-pixel bounds.

    ``control_types`` defaults to :data:`UIA_CONTROL_TYPES`; a ListItem is read only when explicitly requested, its
    accessible name being the row's full text where the visible label may be ellipsized.  ``value`` and
    ``is_readonly`` are ``None`` for a control without ValuePattern.

    ``bounds_xywh`` is in the window's client pixels (the projection frame space) and must lie inside the
    live client area.  A control is listed when its type was requested, it is not a password field, its
    centre lies inside the bounds (so its box meets the client area); its ``bbox`` is translated from
    UIA screen space to client pixels.  No input, focus, clipboard or capture.  Identity and client
    geometry are checked before and after the walk; a UIA failure raises :class:`UIAReadError` with the
    exception class only.  Bounded: ``truncated`` is set when the walk, the control count or any text hits
    its cap.
    """
    if window_id == FANXIU_ADB_WINDOW_ID:
        raise ValueError('凡修独立画面没有原生窗口控件')
    types = tuple(control_types)
    allowed = UIA_CONTROL_TYPES + UIA_OPT_IN_CONTROL_TYPES
    if not types or any(t not in allowed for t in types):
        raise ValueError(f'control_types 须为 {allowed} 的非空子集')
    from backend.core.devices.ui_automation import ensure_ui_automation_thread_context
    window = selected_window(window_id)
    if _window_identity(window.hwnd) != window_id:
        raise ValueError('桌面窗口已切换，请刷新后操作')
    client = _client_rect(window.hwnd)
    width, height = client[2] - client[0], client[3] - client[1]
    bx, by, bw, bh = _client_bounds(bounds_xywh, width, height)
    controls, truncated = [], False
    read_at = time.monotonic()
    with ensure_ui_automation_thread_context():
        try:
            for count, (control, _depth) in enumerate(_uia_walk(window.hwnd)):
                if count >= UIA_NODE_LIMIT:
                    truncated = True
                    break
                kind = _uia_control_type(control)
                if kind not in types:
                    continue
                left, top, right, bottom = (v - o for v, o in zip(_uia_rect(control), client[:2] * 2))
                cx, cy = (left + right) / 2, (top + bottom) / 2
                if not (bx <= cx < bx + bw and by <= cy < by + bh):  # bounds lie in the client area
                    continue
                if _uia_is_password(control):
                    continue
                if len(controls) == UIA_CONTROL_LIMIT:
                    truncated = True
                    break
                props = _uia_props(control)
                for key in ('name', 'value', 'help_text'):
                    if props[key] is not None and len(props[key]) > UIA_VALUE_LIMIT:
                        props[key], truncated = props[key][:UIA_VALUE_LIMIT], True
                controls.append(dict(type=kind, **props, bbox=[left, top, right - left, bottom - top]))
        except Exception as exc:
            raise UIAReadError(f'UIA 读取失败：{type(exc).__name__}') from None
    if _window_identity(window.hwnd) != window_id:
        raise ValueError('桌面窗口已切换，请刷新后操作')
    if _client_rect(window.hwnd) != client:
        raise ValueError('窗口位置或尺寸已变化，请刷新后操作')
    return dict(window_id=window_id, application=_window_application(window.hwnd), read_at=read_at,
                source='uia', coordinate_space='window_client_pixels', width=width, height=height,
                bounds_xywh=[bx, by, bw, bh], controls=controls, truncated=truncated)


MAX_CLIPBOARD_IMAGE_BYTES = 10 * 1024 * 1024
MAX_CLIPBOARD_IMAGE_PIXELS = 16_000_000


def clipboard_image_bytes(data_url: str) -> bytes:
    """Validate browser image input before touching focus or the native clipboard.

    Decode one raster frame and normalize to PNG. Both encoded size and pixel
    count are bounded; MIME labels alone are never trusted.
    """
    try:
        header, encoded = data_url.split(',', 1)
        if header not in {'data:image/png;base64', 'data:image/jpeg;base64', 'data:image/webp;base64', 'data:image/bmp;base64'}:
            raise ValueError()
        if len(encoded) > (MAX_CLIPBOARD_IMAGE_BYTES + 2) // 3 * 4:
            raise ValueError()
        raw = base64.b64decode(encoded, validate=True)
        return normalize_clipboard_image(raw)
    except (ValueError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError('图片无效或过大：支持 PNG/JPEG/WebP/BMP，最多 10 MB、1600 万像素') from exc


def normalize_clipboard_image(raw: bytes, *, native: bool = False) -> bytes:
    """Canonical PNG transport for native PNG/DIB and browser image payloads."""
    # DIB stores uncompressed pixels: a normal 1440p screenshot can exceed
    # 10 MB while its transported PNG is small. Bound the raw native raster
    # independently, then apply the PNG transport limit below.
    input_limit = MAX_CLIPBOARD_IMAGE_PIXELS * 4 + 1024 if native else MAX_CLIPBOARD_IMAGE_BYTES
    if len(raw) > input_limit:
        raise ValueError('剪贴板图片超过 10 MB')
    with Image.open(BytesIO(raw)) as image:
        if image.width * image.height > MAX_CLIPBOARD_IMAGE_PIXELS:
            raise ValueError('剪贴板图片超过 1600 万像素')
        out = BytesIO()
        image.convert('RGBA').save(out, format='PNG')
    if out.tell() > MAX_CLIPBOARD_IMAGE_BYTES:
        raise ValueError('转换后的图片超过 10 MB')
    return out.getvalue()


def write_clipboard_image(png: bytes) -> None:
    """Publish PNG (with alpha) and CF_DIB for Windows paste compatibility."""
    import win32clipboard
    import win32con
    with Image.open(BytesIO(png)) as image:
        bitmap = BytesIO()
        image.convert('RGB').save(bitmap, format='BMP')
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32clipboard.RegisterClipboardFormat('PNG'), png)
        # CF_DIB is a BMP without its 14-byte file header.
        win32clipboard.SetClipboardData(win32con.CF_DIB, bitmap.getvalue()[14:])
    finally:
        win32clipboard.CloseClipboard()


def projection_clipboard_image() -> dict:
    """Compatibility image-only read; normal remote copy uses the selection API."""
    with _lock:
        try:
            result = read_projection_clipboard()
        except ValueError as exc:
            raise ValueError(f'远端剪贴板中没有图片或图片无法读取：{exc}') from exc
        if 'image' not in result:
            raise ValueError('远端剪贴板中没有图片')
        return result


def read_projection_clipboard() -> dict:
    """Read one copied image or text while the caller holds the projection lock."""
    import win32clipboard
    import win32con
    win32clipboard.OpenClipboard()
    try:
        formats = [win32clipboard.RegisterClipboardFormat('PNG'), win32con.CF_DIBV5, win32con.CF_DIB]
        available = next((fmt for fmt in formats if win32clipboard.IsClipboardFormatAvailable(fmt)), None)
        if available is not None:
            raw = win32clipboard.GetClipboardData(available)
            text = None
        elif win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
            raw = None
            text = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
            if len(text) > 100000:
                raise ValueError('复制的文本超过 10 万字')
        else:
            raise ValueError('应用没有复制可传递的文字或图片')
    finally:
        win32clipboard.CloseClipboard()
    if raw is not None:
        return {'image': 'data:image/png;base64,' + base64.b64encode(normalize_clipboard_image(raw, native=True)).decode()}
    return {'text': text}


def projection_shortcut(hwnd: int, key: int, ctrl: bool = False, shift: bool = False) -> None:
    """Press and release a complete shortcut, preserving the app's current caret."""
    import win32api
    import win32con
    import win32gui
    if win32gui.GetForegroundWindow() != hwnd:
        raise RuntimeError('窗口焦点改变，键盘操作已停止')
    modifiers = [vk for vk, held in ((win32con.VK_CONTROL, ctrl), (win32con.VK_SHIFT, shift)) if held]
    for vk in modifiers:
        win32api.keybd_event(vk, 0, 0, 0)
    try:
        win32api.keybd_event(key, 0, 0, 0)
        win32api.keybd_event(key, 0, win32con.KEYEVENTF_KEYUP, 0)
    finally:
        for vk in reversed(modifiers):
            win32api.keybd_event(vk, 0, win32con.KEYEVENTF_KEYUP, 0)


def copy_projection_selection(hwnd: int) -> dict:
    """Copy the existing app selection once; never return the old clipboard.

    Clipboard rendering is asynchronous. Wait for a new sequence while checking
    focus, then read one bounded payload. Copy is never replayed on timeout.
    """
    import win32clipboard
    import win32gui
    import pywintypes
    sequence = win32clipboard.GetClipboardSequenceNumber()
    projection_shortcut(hwnd, ord('C'), ctrl=True)
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        if win32gui.GetForegroundWindow() != hwnd:
            raise RuntimeError('复制时窗口焦点改变，未取回剪贴板')
        if win32clipboard.GetClipboardSequenceNumber() != sequence:
            try:
                return read_projection_clipboard()
            except pywintypes.error:
                # The copying app may still own/render the clipboard.
                pass
        time.sleep(.02)
    raise RuntimeError('应用未更新剪贴板，请先选中要复制的内容')


def type_projection_text(hwnd: int, text: str) -> None:
    """Send committed Unicode at the current caret, preserving the clipboard.

    The local browser owns IME composition. UTF-16 surrogate pairs and key-up
    events are sent together; partial SendInput results are never retried.
    """
    import ctypes
    from ctypes import wintypes
    import win32gui
    class Keyboard(ctypes.Structure):
        _fields_ = [('vk', wintypes.WORD), ('scan', wintypes.WORD), ('flags', wintypes.DWORD),
                    ('time', wintypes.DWORD), ('extra', ctypes.c_size_t)]
    class Mouse(ctypes.Structure):
        _fields_ = [('x', wintypes.LONG), ('y', wintypes.LONG), ('data', wintypes.DWORD),
                    ('flags', wintypes.DWORD), ('time', wintypes.DWORD), ('extra', ctypes.c_size_t)]
    class Union(ctypes.Union):
        _fields_ = [('keyboard', Keyboard), ('mouse', Mouse)]
    class Input(ctypes.Structure):
        _fields_ = [('type', wintypes.DWORD), ('union', Union)]
    encoded = text.encode('utf-16-le')
    events = []
    for offset in range(0, len(encoded), 2):
        unit = int.from_bytes(encoded[offset:offset+2], 'little')
        for flags in (0x0004, 0x0004 | 0x0002):  # UNICODE, KEYUP
            events.append(Input(1, Union(keyboard=Keyboard(0, unit, flags, 0, 0))))
    if win32gui.GetForegroundWindow() != hwnd:
        raise RuntimeError('打字时窗口焦点改变，未输入')
    send = ctypes.WinDLL('user32', use_last_error=True).SendInput
    send.argtypes = [wintypes.UINT, ctypes.POINTER(Input), ctypes.c_int]
    send.restype = wintypes.UINT
    sent = send(len(events), (Input * len(events))(*events), ctypes.sizeof(Input))
    if sent != len(events):
        raise RuntimeError('打字未完整确认，请核对画面，不要重复输入')


def projection_input(*, token: str, action: str, window_id: str | None = None, x: float = .5, y: float = .5,
                     delta: int = 0, text: str = '',
                     button: str = 'left', path: list[dict] | None = None,
                     duration_ms: int = 600, axis: str = 'vertical', image: str = '', key: str = 'enter') -> dict:
    """Serialize window input and reject stale identity/geometry.

    Browser paste preserves the current caret and never clicks a default point.
    Move only parks the pointer (e.g. off a hover card). Copy returns only a newly copied selection. Application buttons and sending
    are ordinary user gestures. No mutation is retried after ambiguity.
    """
    if window_id == FANXIU_ADB_WINDOW_ID:
        raise ValueError('凡修独立画面仅供查看，不接受桌面操作')
    if action not in {'click', 'double_click', 'drag', 'scroll', 'move', 'type', 'paste', 'copy', 'key', 'undo'}:
        raise ValueError('不支持的远控操作')
    import win32api
    import win32con
    import win32gui
    import win32clipboard
    if action == 'type' and (not text or len(text) > 4096):
        raise ValueError('打字内容必须为 1–4096 个字符')
    png = clipboard_image_bytes(image) if action == 'paste' and image else None
    if action == 'paste' and not (image or text):
        raise ValueError('剪贴板中没有可粘贴的文字或图片')
    keyboard = {'enter': (win32con.VK_RETURN, False), 'ctrl_enter': (win32con.VK_RETURN, True),
                'tab': (win32con.VK_TAB, False), 'escape': (win32con.VK_ESCAPE, False),
                'backspace': (win32con.VK_BACK, False), 'delete': (win32con.VK_DELETE, False),
                'select_all': (ord('A'), True), 'left': (win32con.VK_LEFT, False),
                'right': (win32con.VK_RIGHT, False), 'up': (win32con.VK_UP, False), 'down': (win32con.VK_DOWN, False)}
    if action == 'key' and key not in keyboard:
        raise ValueError('不支持的按键')
    if action == 'drag' and (not path or len(path) < 2):
        raise ValueError('拖拽至少需要起点和终点')
    with _lock:
        window = selected_window(window_id) if window_id else _codex_window()
        rect = get_capture_rect(window.hwnd, 'client')
        width, height = rect[2]-rect[0], rect[3]-rect[1]
        validate_input_token(token,_window_identity(window.hwnd),width,height)
        if action in POINTER_ACTIONS:
            # Refuse off-monitor targets before focusing: its fallback clicks the title bar.
            pointer_targets(rect, action, x, y, path or [])
        focus_projection_window(window.hwnd)
        # Foreground activation can restore/reposition the native window. Use
        # its current origin, and reject resizing before any content input.
        rect = get_capture_rect(window.hwnd, 'client')
        width, height = rect[2]-rect[0], rect[3]-rect[1]
        validate_input_token(token,_window_identity(window.hwnd),width,height)
        if action in {'click', 'double_click', 'drag'}:
            pointer_gesture(window.hwnd, rect, action, button, x, y, path or [], duration_ms)
        elif action == 'move':  # pointer only: no button, wheel or key event
            place_pointer(window.hwnd, pointer_targets(rect, action, x, y, [])[0])
        elif action == 'scroll':
            place_pointer(window.hwnd, pointer_targets(rect, action, x, y, [])[0])
            flag = win32con.MOUSEEVENTF_HWHEEL if axis == 'horizontal' else win32con.MOUSEEVENTF_WHEEL
            _mouse_event(flag, delta)
        elif action == 'undo':
            win32api.keybd_event(win32con.VK_CONTROL,0,0,0)
            try:
                win32api.keybd_event(ord('Z'),0,0,0)
                win32api.keybd_event(ord('Z'),0,win32con.KEYEVENTF_KEYUP,0)
            finally:
                win32api.keybd_event(win32con.VK_CONTROL,0,win32con.KEYEVENTF_KEYUP,0)
        elif action == 'copy':
            return {'accepted': True, **copy_projection_selection(window.hwnd)}
        elif action == 'key':
            projection_shortcut(window.hwnd, *keyboard[key])
        elif action == 'type':
            type_projection_text(window.hwnd, text)
        elif action == 'paste':
            if win32gui.GetForegroundWindow() != window.hwnd:
                raise RuntimeError('窗口焦点改变，未粘贴，请核对桌面')
            if png is not None:
                write_clipboard_image(png)
            else:
                win32clipboard.OpenClipboard()
                try:
                    win32clipboard.EmptyClipboard()
                    win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
                finally:
                    win32clipboard.CloseClipboard()
            projection_shortcut(window.hwnd, ord('V'), ctrl=True)
        return {'accepted': True}


def pointer_gesture(hwnd: int, rect: tuple[int,int,int,int], action: str, button: str,
                    x: float, y: float, path: list[dict], duration_ms: int) -> None:
    """Replay one complete gesture locally; network loss cannot leave a button held.

    Browser gestures are buffered until release. Double-click is two native clicks
    in one request; dragging preserves intermediate points without streaming video.
    """
    import win32con
    down, up = {
        'left': (win32con.MOUSEEVENTF_LEFTDOWN,win32con.MOUSEEVENTF_LEFTUP),
        'right': (win32con.MOUSEEVENTF_RIGHTDOWN,win32con.MOUSEEVENTF_RIGHTUP),
        'middle': (win32con.MOUSEEVENTF_MIDDLEDOWN,win32con.MOUSEEVENTF_MIDDLEUP),
    }[button]
    targets = pointer_targets(rect, action, x, y, path)  # every point is checked before any button
    place_pointer(hwnd, targets[0])
    for repeat in range(2 if action == 'double_click' else 1):
        try:
            _mouse_event(down)
            if action == 'drag':
                delay = min(2000,max(0,duration_ms)) / 1000 / (len(targets)-1)
                for target in targets[1:]:
                    time.sleep(delay)
                    # The button is held: verify the cursor arrived; the root hit check
                    # guards each down, while drag images may legitimately cover the target.
                    place_pointer(hwnd, target, hit=False)
            else:
                time.sleep(.025)
        finally:
            _mouse_event(up)
        if action == 'double_click' and repeat == 0:
            time.sleep(.06)
            place_pointer(hwnd, targets[0])


# -- pointer target fences and window geometry ----------------------------------------
# Native seams below are the only Win32 calls of the pointer path; all coordinates are
# physical screen pixels on a per-monitor DPI aware thread (virtual desktop may be negative).

POINTER_ACTIONS = frozenset({'click', 'double_click', 'drag', 'scroll', 'move'})
Rect = tuple[int, int, int, int]


def _monitors() -> list[tuple[Rect, Rect]]:
    """(monitor rect, work area) of every attached display."""
    import win32api
    set_dpi_awareness()
    return [(tuple(info['Monitor']), tuple(info['Work']))
            for info in (win32api.GetMonitorInfo(handle) for handle, _dc, _rect in win32api.EnumDisplayMonitors(None, None))]


def _foreground() -> int:
    import win32gui
    return win32gui.GetForegroundWindow()


def _set_cursor(point: tuple[int, int]) -> None:
    import win32api
    win32api.SetCursorPos(point)


def _cursor_pos() -> tuple[int, int]:
    import win32api
    return tuple(win32api.GetCursorPos())


def _root_window_at(point: tuple[int, int]) -> int:
    """Top-level window under a screen point; a child resolves to its root, an owned popup is its own root."""
    import win32con
    import win32gui
    hit = win32gui.WindowFromPoint(point)
    return win32gui.GetAncestor(hit, win32con.GA_ROOT) if hit else 0


def _mouse_event(flag: int, data: int = 0) -> None:
    import win32api
    win32api.mouse_event(flag, 0, 0, data, 0)


def _outer_rect(hwnd: int) -> Rect:
    """Visible frame (DWM extended bounds, without invisible resize borders)."""
    return tuple(get_extended_window_rect(hwnd))


def _window_flags(hwnd: int) -> tuple[bool, bool]:
    import win32gui
    return bool(win32gui.IsWindowVisible(hwnd)), bool(win32gui.IsIconic(hwnd))


def _window_owner(hwnd: int) -> int:
    import win32con
    import win32gui
    return win32gui.GetWindow(hwnd, win32con.GW_OWNER)


def _move_window_by(hwnd: int, dx: int, dy: int) -> None:
    """Shift the window without resizing, re-ordering or activating it."""
    import win32con
    import win32gui
    left, top, _right, _bottom = win32gui.GetWindowRect(hwnd)
    win32gui.SetWindowPos(hwnd, 0, left + dx, top + dy, 0, 0,
                          win32con.SWP_NOSIZE | win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)


def _normalized(value, name: str) -> float:
    import math
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f'{name} 须为 0–1 的有限数') from None
    if not math.isfinite(number) or not 0 <= number <= 1:
        raise ValueError(f'{name} 须为 0–1 的有限数')
    return number


def _on_monitor(point: tuple[int, int], monitors) -> bool:
    return any(l <= point[0] < r and t <= point[1] < b for (l, t, r, b), _work in monitors)


def pointer_targets(rect: Rect, action: str, x, y, path) -> list[tuple[int, int]]:
    """Screen pixels of a gesture's normalized client points; refuses any point no display shows.

    Windows clamps ``SetCursorPos`` to the displays, so an off-monitor client point would land
    on another control. Points are never clamped or replaced with a fallback point.
    """
    left, top, right, bottom = rect
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:
        raise ValueError('窗口没有可操作的客户区，请恢复窗口后刷新')
    try:
        points = [(p['x'], p['y']) for p in path] if action == 'drag' else [(x, y)]
    except (TypeError, KeyError):
        raise ValueError('拖拽路径须为含 x、y 的点') from None
    targets = []
    for px, py in points:
        px, py = _normalized(px, 'x'), _normalized(py, 'y')
        targets.append((left + min(width - 1, int(px * width)), top + min(height - 1, int(py * height))))
    monitors = _monitors()
    for target in targets:
        if not _on_monitor(target, monitors):
            raise ValueError(f'目标点 {target} 不在任何显示器内（窗口超出屏幕），未操作；请先将窗口移入屏幕')
    return targets


def place_pointer(hwnd: int, point: tuple[int, int], *, hit: bool = True) -> None:
    """Move the cursor and prove it arrived on the selected window before any button or wheel."""
    if _foreground() != hwnd:
        raise RuntimeError('指针操作时窗口焦点改变，已停止')
    _set_cursor(point)
    actual = _cursor_pos()
    if actual != tuple(point):
        raise RuntimeError(f'鼠标未到达目标点 {tuple(point)}（实际 {actual}），操作已停止')
    if hit and _root_window_at(point) != hwnd:
        raise RuntimeError(f'目标点 {tuple(point)} 处是其他窗口，操作已停止')


def _rect_distance(a: Rect, b: Rect) -> int:
    dx = max(b[0] - a[2], a[0] - b[2], 0)
    dy = max(b[1] - a[3], a[1] - b[3], 0)
    return dx * dx + dy * dy


def _nearest_monitor(rect: Rect, monitors) -> tuple[Rect, Rect]:
    """Largest overlap, else closest display (MONITOR_DEFAULTTONEAREST semantics)."""
    def overlap(m: Rect) -> int:
        return max(0, min(rect[2], m[2]) - max(rect[0], m[0])) * max(0, min(rect[3], m[3]) - max(rect[1], m[1]))
    return min(monitors, key=lambda pair: (-overlap(pair[0]), _rect_distance(rect, pair[0])))


def _inside(inner: Rect, outer: Rect) -> bool:
    return outer[0] <= inner[0] and outer[1] <= inner[1] and inner[2] <= outer[2] and inner[3] <= outer[3]


def _geometry(hwnd: int) -> dict:
    visible, minimized = _window_flags(hwnd)
    client, outer, monitors = _client_rect(hwnd), _outer_rect(hwnd), _monitors()
    monitor, work = _nearest_monitor(outer, monitors)
    virtual = (min(m[0] for m, _ in monitors), min(m[1] for m, _ in monitors),
               max(m[2] for m, _ in monitors), max(m[3] for m, _ in monitors))
    owner = _window_owner(hwnd)
    try:
        owner_id = _window_identity(owner) if owner else None
    except Exception:  # the owner may close between the two calls; it is an optional fact
        owner_id = None
    return dict(client_screen_rect=list(client), width=client[2] - client[0], height=client[3] - client[1],
                outer_screen_rect=list(outer), monitor_rect=list(monitor), workarea_rect=list(work),
                virtual_desktop_rect=list(virtual), visible=visible, minimized=minimized,
                client_on_monitor=_inside(client, monitor), outer_in_workarea=_inside(outer, work),
                owner_window_id=owner_id)


def _require_identity(hwnd: int, window_id: str) -> None:
    if _window_identity(hwnd) != window_id:
        raise ValueError('桌面窗口已切换，请刷新后操作')


def projection_window_geometry(window_id: str) -> dict:
    """Read-only screen geometry of one listed native window; no restore, focus, move or input.

    Rects are ``[left, top, right, bottom]`` physical screen pixels: the client area (projection
    frame space), the visible outer frame, the nearest display and its work area, and the virtual
    desktop. Identity is checked before and after the read.
    """
    if window_id == FANXIU_ADB_WINDOW_ID:
        raise ValueError('凡修独立画面没有原生窗口几何')
    window = selected_window(window_id)
    _require_identity(window.hwnd, window_id)
    geometry = _geometry(window.hwnd)
    _require_identity(window.hwnd, window_id)
    return dict(window_id=window_id, **geometry)


def fit_projection_window(window_id: str) -> dict:
    """Explicitly move a window wholly inside its nearest work area; never resize, focus or click.

    Moves only when the visible frame leaves the work area. A frame larger than the work area is
    refused rather than resized. Identity and unchanged client dimensions are verified afterwards.
    The caller's GUI lease still governs this call.
    """
    if window_id == FANXIU_ADB_WINDOW_ID:
        raise ValueError('凡修独立画面没有原生窗口')
    with _lock:
        window = selected_window(window_id)
        _require_identity(window.hwnd, window_id)
        before = _geometry(window.hwnd)
        if before['minimized'] or not before['visible']:
            raise ValueError('窗口已最小化或不可见，未移动；请先恢复窗口')
        left, top, right, bottom = before['outer_screen_rect']
        wl, wt, wr, wb = before['workarea_rect']
        if right - left > wr - wl or bottom - top > wb - wt:
            raise ValueError('窗口大于所在显示器工作区，无法不改尺寸完整显示，未移动')
        dx = min(max(left, wl), wr - (right - left)) - left
        dy = min(max(top, wt), wb - (bottom - top)) - top
        result = dict(window_id=window_id, moved=bool(dx or dy), old_rect=before['outer_screen_rect'],
                      workarea_rect=before['workarea_rect'], width=before['width'], height=before['height'])
        if not result['moved']:
            return dict(result, new_rect=before['outer_screen_rect'], client_screen_rect=before['client_screen_rect'])
        _move_window_by(window.hwnd, dx, dy)
        _require_identity(window.hwnd, window_id)
        after = _geometry(window.hwnd)
        if (after['width'], after['height']) != (before['width'], before['height']):
            raise RuntimeError('移动后窗口客户区尺寸变化，请刷新后核对')
        if after['outer_screen_rect'] != [left + dx, top + dy, right + dx, bottom + dy]:
            raise RuntimeError(f'窗口未移到目标位置（当前 {after["outer_screen_rect"]}），请刷新后核对')
        return dict(result, new_rect=after['outer_screen_rect'], client_screen_rect=after['client_screen_rect'])
