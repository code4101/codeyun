"""Business-level WeChat GUI actions built on :class:`WeChatContext`.

Each action states its own preconditions and proves its postcondition from
fresh frames; none retries a step whose effect is ambiguous.

* :func:`open_chat` reaches the chat by exact name through search. Only result
  rows inside conversation sections (联系人/群聊/功能/最常使用) are eligible:
  the 搜一搜 keyword suggestions above them open a web search, and 聊天记录
  rows open message history, so neither is ever clicked. Success is the chat
  title read back by OCR.
* :func:`send_attachment` pastes one prepared clipboard file into an *empty*
  draft of that chat, proves the draft shows exactly that image/file, then
  clicks the green 发送 once. It never clears a user's draft and never sends
  twice; delivery itself is proven by the caller's archive readback.
* :func:`find_image_bubble` finds an image message by its archived thumbnail
  (multi-scale correlation), scrolling the message list up until found or the
  list stops moving; :func:`open_image_original` opens it in the viewer,
  presses 查看原图 when offered and waits for the caller's readback.
* :func:`open_forward_record` opens the merged-forward card whose record
  window title equals the archived title and whose first entry time matches;
  opening the record is what makes WeChat download the images inside it.
"""
from __future__ import annotations

from datetime import datetime
import difflib
import logging
from pathlib import Path
import re
import time

import cv2
import numpy as np
import win32con

from .context import SceneNotFound, WeChatContext
from .match import scan_scaled

CHAT_SECTIONS = {'联系人', '群聊', '功能', '最常使用'}
OTHER_SECTIONS = {'聊天记录', '聊天文件', '更多', '搜索网络结果', '公众号', '服务号', '小程序', '文章', '视频号', '搜一搜', '订阅号'}
logger = logging.getLogger(__name__)
GROUP_COUNT = re.compile(r'\s*[(（]\d+[)）]$')  # "CodeHub (3)": member count after the group name


def chat_title(context: WeChatContext) -> str:
    """Name of the open chat (group member count stripped), or '' when no chat is open."""
    panel = context.is_visible('聊天面板')
    if panel is None:
        return ''
    box = context._shape_box(context.shape('聊天面板', '聊天标题'), panel.size)
    lines = sorted(context.ocr(panel, box), key=lambda line: line['x'])
    return GROUP_COUNT.sub('', ''.join(line['text'] for line in lines).strip()).strip()


def search_rows(context: WeChatContext, popup, name: str) -> list[dict]:
    """Exact-name rows inside conversation sections of the search popup, top to bottom."""
    section = None
    rows = []
    for line in sorted(context.ocr(popup), key=lambda item: (item['y'], item['x'])):
        text = re.sub(r'\s+', '', line['text'])
        if text in CHAT_SECTIONS or text in OTHER_SECTIONS:
            section = text
        elif section in CHAT_SECTIONS and text == re.sub(r'\s+', '', name):
            rows.append({**line, 'section': section})
    return rows


def close_popups(context: WeChatContext, *, attempts: int = 3) -> None:
    """Esc away transient popups (search, menus); leaves the main window as it was."""
    for _ in range(attempts):
        context.observe()
        popups = [frame for frame in context.popup_frames() if frame.cls.endswith('ToolSaveBits')]
        if not popups:
            return
        context.windows.key(popups[0].hwnd, win32con.VK_ESCAPE)
        time.sleep(0.4)
    raise SceneNotFound('搜索浮层无法关闭', context.frames)


def close_window(context: WeChatContext, title: str, *, timeout: float = 5.0) -> None:
    """Close every visible ``title`` window (image viewer, chat record) via WM_CLOSE."""
    for _ in range(5):
        frame = context.is_visible(title, update=True)
        if frame is None:
            return
        context.windows.close(frame.hwnd)
        context.wait_until(lambda ctx, hwnd=frame.hwnd: all(item.hwnd != hwnd for item in ctx.frames[1:]),
                           timeout=timeout, message=f'{title}未关闭')
    raise SceneNotFound(f'{title}关闭后仍然存在', context.frames)


def reset(context: WeChatContext) -> None:
    """Close what earlier (possibly failed) runs left open: viewers, records, search popups."""
    close_window(context, '图片查看器')
    close_window(context, '聊天记录窗口')
    close_popups(context)


def open_chat(context: WeChatContext, name: str, *, timeout: float = 8.0) -> None:
    """Make ``name`` the open chat, verified by its title; raises without guessing."""
    context.observe()
    if chat_title(context) == name:
        return
    close_popups(context)
    try:
        context.go_scene('搜索结果', timeout=timeout)
    except SceneNotFound:
        # 主窗口's sidebar icons can miss while a chat is open; any recognized
        # main-window scene still has the search box at the annotated spot.
        if not any(frame is context.main_frame for _, frame in context.scenes(update=True)):
            raise
        frame = context.main_frame
        context.click_box(frame, context._shape_box(context.shape('主窗口', '搜索框'), frame.size))
        context.wait_for('搜索结果', timeout=timeout)
    context.windows.type_text(context.windows.main_hwnd, name)

    def rows(ctx):
        popup = ctx.is_visible('搜索结果')
        found = popup and search_rows(ctx, popup, name)
        return found and (popup, found)
    popup, found = context.wait_until(rows, timeout=timeout, message=f'搜索结果中没有会话「{name}」')
    context.click_box(popup, (found[0]['x'], found[0]['y'], found[0]['w'], found[0]['h']))
    context.wait_for('搜索结果', absent=True, timeout=timeout)
    # The panel re-renders after the popup closes: the old title is still shown briefly.
    try:
        context.wait_until(lambda ctx: chat_title(ctx) == name, timeout=timeout)
    except SceneNotFound as exc:
        raise SceneNotFound(f'打开的聊天是「{chat_title(context)}」，不是「{name}」', exc.frames) from None


def draft_is_empty(context: WeChatContext) -> bool:
    """Grey 发送 and no pending-draft scene: the input box holds nothing."""
    return context.is_visible('草稿待发送') is None and context.match_shape(context.shape('聊天面板', '发送按钮禁用'))


def _draft_region(context: WeChatContext):
    frame = context.main_frame
    return frame, context._shape_box(context.shape('草稿待发送', '输入内容区'), frame.size)


def image_preview_similarity(context: WeChatContext, path: Path) -> float:
    """Pixel similarity (%) of the draft's image preview to ``path`` scaled into it."""
    frame, (x, y, w, h) = _draft_region(context)
    region = frame.image[y:y + h, x:x + w].astype(np.int16)
    background = np.median(region.reshape(-1, 3), axis=0)
    # Low threshold: an image with a light-grey canvas differs from the white
    # input box by only ~15 levels; a coarse threshold finds a stray text line.
    content = (np.abs(region - background).max(axis=2) > 8).astype(np.uint8)
    # Opening first drops the 1-2px text caret beside the preview; closing alone
    # merged it into the blob and widened the box.
    content = cv2.morphologyEx(content, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    content = cv2.morphologyEx(content, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(content)
    if count < 2:
        return 0.0
    left, top, width, height, _ = max(stats[1:], key=lambda row: row[4])  # largest blob is the preview
    source = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if source is None or width < 16 or height < 16:
        return 0.0
    preview = frame.image[y + top:y + top + height, x + left:x + left + width]
    # Rounded corners and resampling differ at the edges only; compare the interior.
    inset = max(2, min(width, height) // 12)
    inner = (slice(inset, height - inset), slice(inset, width - inset))
    best = 0.0
    for crop in preview_crops(source, width / height):
        scaled = cv2.resize(crop, (int(width), int(height)), interpolation=cv2.INTER_AREA)
        diff = np.abs(preview[inner].astype(np.int16) - scaled[inner].astype(np.int16)).max(axis=2)
        best = max(best, float((diff <= 40).mean() * 100))
    return best


def preview_crops(source: np.ndarray, aspect: float) -> list[np.ndarray]:
    """The whole image plus aspect-matched crops (start/centre/end).

    WeChat letterboxes nothing: an extreme wide or tall image is shown cropped
    to a capped aspect in the draft (2400x600 showed ~3.2:1), so a whole-image
    resize misaligns every stripe. Ratios within 10% only use the whole image.
    """
    h, w = source.shape[:2]
    crops = [source]
    if abs((w / h) / aspect - 1) <= 0.1:
        return crops
    if w / h > aspect:
        span = max(1, round(h * aspect))
        crops += [source[:, s:s + span] for s in (0, (w - span) // 2, w - span)]
    else:
        span = max(1, round(w / aspect))
        crops += [source[s:s + span] for s in (0, (h - span) // 2, h - span)]
    return crops


def draft_shows_file(context: WeChatContext, name: str) -> bool:
    """The draft's file card shows ``name`` (WeChat elides long names with …).

    OCR reads ``_``/``-`` inconsistently (often as a space), so names compare
    with separators removed.
    """
    key = _name_key(name)
    frame, box = _draft_region(context)
    for line in context.ocr(frame, box):
        text = line['text'].strip()
        if _name_key(text) == key:
            return True
        head = _name_key(re.sub(r'(\.{3}|…)$', '', text))
        if text.endswith(('...', '…')) and len(head) >= 6 and key.startswith(head):
            return True
    return False


def _name_key(text: str) -> str:
    return re.sub(r'[\s_\-—–]+', '', text).lower()


def send_attachment(context: WeChatContext, chat_name: str, path: Path, kind: str, *,
                    copy_to_clipboard, timeout: float = 8.0) -> dict:
    """Paste ``path`` into the empty draft of ``chat_name`` and click 发送 exactly once.

    ``copy_to_clipboard([path])`` is supplied by the caller (CF_HDROP payload).
    Any exception after the click means "possibly sent": callers must verify by
    archive readback and must not retry blindly.
    """
    if kind not in {'image', 'file'}:
        raise ValueError('附件类型须为 image 或 file')
    try:  # 点发送之前：任何异常都确定没发出（只附加 committed 信息，不改控制流）
        similarity = _prepare_attachment_draft(context, chat_name, path, kind, copy_to_clipboard, timeout)
    except Exception as exc:
        exc.committed = False
        raise
    try:  # 已点发送：之后的异常都可能已发出
        context.click('草稿待发送', '发送按钮')
        context.wait_for('草稿待发送', absent=True, timeout=timeout)
    except Exception as exc:
        exc.committed = True
        raise
    return {'transport': 'wechat-vision', 'chat_name': chat_name, 'kind': kind, 'path': str(path),
            'preview_similarity': similarity}


def _prepare_attachment_draft(context, chat_name, path, kind, copy_to_clipboard, timeout):
    open_chat(context, chat_name, timeout=timeout)
    context.observe()
    if not draft_is_empty(context):
        raise RuntimeError(f'「{chat_name}」输入框已有草稿，未粘贴、未发送')
    context.click('聊天面板', '输入框')
    copy_to_clipboard([path])
    context.windows.key(context.windows.main_hwnd, ord('V'), ctrl=True)
    context.wait_for('草稿待发送', timeout=timeout)
    try:
        if kind == 'image':
            similarity = context.wait_until(lambda ctx: (score := image_preview_similarity(ctx, path)) >= 70 and score,
                                            timeout=timeout, message='待发送图片预览与指定图片不一致')
        else:
            context.wait_until(lambda ctx: draft_shows_file(ctx, path.name), timeout=timeout,
                               message=f'待发送文件卡片未显示 {path.name}')
            similarity = None
    except SceneNotFound:
        # The draft was empty before our paste, so it holds only our attachment:
        # discard it, or every retry would stop at 「输入框已有草稿」.
        discard_own_draft(context, timeout=timeout)
        raise
    if chat_title(context) != chat_name:
        raise SceneNotFound('粘贴后当前聊天已改变，未发送', context.frames)
    return similarity


def discard_own_draft(context: WeChatContext, *, timeout: float = 8.0) -> bool:
    """Ctrl+A, Delete in the focused input box; only for a draft this flow just pasted."""
    try:
        context.windows.key(context.windows.main_hwnd, ord('A'), ctrl=True)
        context.windows.key(context.windows.main_hwnd, win32con.VK_DELETE)
        context.wait_until(draft_is_empty, timeout=timeout, message='未能清空刚粘贴的草稿')
        return True
    except Exception as exc:  # 清不掉只影响下次发送（会因已有草稿而拒绝），不掩盖原错误
        logger.warning('discard pasted WeChat draft failed: %s', exc)
        return False


def scroll_messages(context: WeChatContext, delta: int, *, settle: float = 2.0):
    """Wheel the message list and wait until it stops animating; returns the settled panel frame."""
    panel = context.is_visible('聊天面板', update=True)
    x, y, w, h = context._shape_box(context.shape('聊天面板', '消息区'), panel.size)
    context.windows.scroll(panel.hwnd, x + w / 2, y + h / 2, delta)
    deadline = time.monotonic() + settle
    previous = None
    while True:
        time.sleep(0.15)
        panel = context.is_visible('聊天面板', update=True)
        current = panel.image[y:y + h, x:x + w]
        if previous is not None and np.array_equal(previous, current) or time.monotonic() > deadline:
            return panel
        previous = current.copy()


SCROLL_NOTCHES = 10  # long bot messages: 3 notches (~100px) is far too slow


def find_image_bubble(context: WeChatContext, thumbnail: np.ndarray, *, max_pages: int = 80,
                      min_score: float = 0.85, done=None):
    """(frame, Match) of the chat bubble showing ``thumbnail``; scrolls up page by page.

    Scrolling renders older images, which WeChat may download on its own: when
    ``done()`` turns true first, returns ``(None, None)`` without clicking.
    """
    previous = None
    for _ in range(max_pages):
        if done is not None and done():
            return None, None
        panel = context.is_visible('聊天面板', update=True)
        if panel is None:
            raise SceneNotFound('聊天面板未打开，无法定位图片消息', context.frames)
        region = context._shape_box(context.shape('聊天面板', '消息区'), panel.size)
        found = scan_scaled(thumbnail, panel.image, region, min_score=min_score)
        if found is not None:
            return panel, found
        x, y, w, h = region
        current = panel.image[y:y + h, x:x + w]
        if previous is not None and np.array_equal(previous, current):
            break  # the list no longer moves: reached the oldest loaded message
        previous = current.copy()
        scroll_messages(context, 120 * SCROLL_NOTCHES)
    raise SceneNotFound('聊天中没有找到与缩略图一致的图片消息', context.frames)


def open_image_original(context: WeChatContext, frame, bubble, *, complete, timeout: float = 30.0) -> dict:
    """Open ``bubble`` in the image viewer until ``complete()`` (archive readback) holds; close it again."""
    context.click_box(frame, bubble.box)
    viewer = context.wait_for('图片查看器', timeout=8)[1]
    pressed = False
    deadline = time.monotonic() + timeout
    try:
        while not complete():
            if time.monotonic() >= deadline:
                raise SceneNotFound('原图未在时限内下载完成', context.frames)
            context.observe()
            viewer = context.is_visible('图片查看器') or viewer
            if not pressed:
                hits = context.find_text('查看原图', frame=viewer, mode='contains')
                if hits:
                    context.click_box(viewer, (hits[0]['x'], hits[0]['y'], hits[0]['w'], hits[0]['h']))
                    pressed = True
            time.sleep(0.8)
    finally:
        close_window(context, '图片查看器')
    return {'original_button_pressed': pressed, 'bubble_score': round(bubble.similarity, 1)}


def scroll_to_latest(context: WeChatContext, *, max_steps: int = 60) -> None:
    """Scroll the message list down until it stops moving (newest messages visible)."""
    previous = None
    for _ in range(max_steps):
        panel = context.is_visible('聊天面板', update=True)
        if panel is None:
            raise SceneNotFound('聊天面板未打开', context.frames)
        x, y, w, h = context._shape_box(context.shape('聊天面板', '消息区'), panel.size)
        current = panel.image[y:y + h, x:x + w]
        if previous is not None and np.array_equal(previous, current):
            return
        previous = current.copy()
        scroll_messages(context, -120 * SCROLL_NOTCHES)


def _record_window(context: WeChatContext):
    return context.is_visible('聊天记录窗口', update=True)


def close_record_window(context: WeChatContext) -> None:
    close_window(context, '聊天记录窗口')


def _record_matches(context: WeChatContext, record, title: str, first_time: str) -> bool:
    if record.title.strip() != title.strip():
        return False
    if not first_time:
        return True
    stamp = datetime.strptime(first_time.strip()[:16], '%Y-%m-%d %H:%M')  # archive "2026-10-20 22:27"
    wanted = f'{stamp.year}年{stamp.month}月{stamp.day}日{stamp:%H:%M}'  # record shows "2026年10月20日 22:27"
    box = context._shape_box(context.shape('聊天记录窗口', '记录区'), record.size)
    return any(wanted in re.sub(r'\s+', '', line['text']) for line in context.ocr(record, box))


def open_forward_record(context: WeChatContext, title: str, first_time: str, *, max_pages: int = 120):
    """Open the merged-forward record ``title`` (verified) and return its window frame.

    Cards are found by their "聊天记录" footer while scrolling up from the
    newest message. Each candidate is opened and verified by window title and
    first entry time; a wrong record is closed again before searching on.
    """
    close_record_window(context)
    scroll_to_latest(context)
    tried: set[str] = set()
    previous = None
    for _ in range(max_pages):
        panel = context.is_visible('聊天面板', update=True)
        region = context._shape_box(context.shape('聊天面板', '消息区'), panel.size)
        lines = context.ocr(panel, region)
        footers = [line for line in lines if re.sub(r'\s+', '', line['text']) == '聊天记录']
        for footer in sorted(footers, key=lambda line: -line['y']):
            # A card's own text sits right above its footer; it identifies retries across scrolls.
            body = ''.join(line['text'] for line in lines
                           if footer['y'] - 140 < line['y'] < footer['y'] and abs(line['x'] - footer['x']) < 40)
            if body in tried:
                continue
            tried.add(body)
            context.click_box(panel, (footer['x'], footer['y'], footer['w'], footer['h']))
            try:
                record = context.wait_for('聊天记录窗口', timeout=4)[1]
            except SceneNotFound:
                continue  # the text was not a forward card footer (or the click missed): next candidate
            if _record_matches(context, record, title, first_time):
                return record
            close_record_window(context)
            panel = context.is_visible('聊天面板', update=True)
        x, y, w, h = region
        current = panel.image[y:y + h, x:x + w]
        if previous is not None and np.array_equal(previous, current):
            break
        previous = current.copy()
        scroll_messages(context, 120 * SCROLL_NOTCHES)
    raise SceneNotFound(f'聊天中没有找到合并转发「{title}」', context.frames)


def _file_line(lines: list[dict], file_name: str) -> dict | None:
    """Best OCR line for ``file_name``; WeChat may elide the middle of long names."""
    name = re.sub(r'\s+', '', file_name)
    suffix = Path(name).suffix.lower()
    best, best_score = None, 0.6
    for line in lines:
        text = re.sub(r'\s+', '', line['text'])
        if len(text) < 4 or (suffix and not text.lower().endswith(suffix)):
            continue
        score = 1.0 if text == name else difflib.SequenceMatcher(None, text, name).ratio()
        if score > best_score:
            best, best_score = line, score
    return best


def download_record_files(context: WeChatContext, record, file_names: list[str], complete, *,
                          timeout: float = 30.0) -> list[str]:
    """Click each file entry in an open chat-record window so WeChat downloads it.

    Any window the click opens (file preview) is closed again; the record stays.
    Returns the names that were clicked; completion comes from archive readback.
    """
    clicked = []
    for file_name in file_names:
        if complete():
            break
        record = _record_window(context) or record
        box = context._shape_box(context.shape('聊天记录窗口', '记录区'), record.size)
        line = _file_line(context.ocr(record, box), file_name)
        if line is None:
            continue
        before = {frame.hwnd for frame in context.observe()}
        context.click_box(record, (line['x'], line['y'], line['w'], line['h']))
        clicked.append(file_name)
        deadline = time.monotonic() + timeout
        while not complete() and time.monotonic() < deadline:
            time.sleep(0.8)
        for frame in context.observe()[1:]:
            if frame.hwnd not in before and frame.hwnd != record.hwnd:
                context.windows.close(frame.hwnd)
    return clicked


def wait_complete(context: WeChatContext, complete, *, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while not complete():
        if time.monotonic() >= deadline:
            raise SceneNotFound('附件未在时限内下载完成', context.frames)
        time.sleep(0.8)
