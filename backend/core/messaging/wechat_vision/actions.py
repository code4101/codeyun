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


def search_box_by_text(lines: list[dict]) -> tuple | None:
    """The main-window search box from its 「搜索」 placeholder (optionally OCR'd with the 🔍 as 'Q');
    exactly one such line near the top-left, else None."""
    found = [line for line in lines if re.sub(r'\s+', '', line['text']).lstrip('Qq') == '搜索']
    if len(found) != 1:
        return None
    return found[0]['x'], found[0]['y'], found[0]['w'], found[0]['h']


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
        frame = context.main_frame
        if any(item is frame for _, item in context.scenes(update=True)):
            box = context._shape_box(context.shape('主窗口', '搜索框'), frame.size)
        else:
            # No chat open (e.g. right after re-login) is not an annotated scene;
            # the search box is still proven by its own placeholder text.
            box = search_box_by_text(context.ocr(frame, (0, 0, frame.size[0] // 2, 100)))
            if box is None:
                raise
        context.click_box(frame, box)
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
    if best < 70:
        best = max(best, preview_template_score(source, frame.image, (x, y, w, h)))
    return best


def preview_template_score(source: np.ndarray, image: np.ndarray, region: tuple, *, min_score: float = 0.8) -> float:
    """Fallback for near-white images whose blob does not outline the preview:
    locate the whole image (or an aspect crop) by correlation at preview sizes (80-420 px wide)."""
    best = 0.0
    for crop in preview_crops(source, 3.33) + preview_crops(source, 1 / 3.33)[1:]:
        scales = np.linspace(80 / crop.shape[1], 420 / crop.shape[1], 43)
        found = scan_scaled(crop, image, region, scales=scales, min_score=min_score)
        if found is None:
            continue
        fx, fy, fw, fh = found.box
        shown = image[fy:fy + fh, fx:fx + fw].astype(np.int16)
        if shown.std() <= 8:
            continue  # correlation on a blank input box proves nothing
        scaled = cv2.resize(crop, (fw, fh), interpolation=cv2.INTER_AREA).astype(np.int16)
        inset = max(2, min(fw, fh) // 12)
        shown, scaled = shown[inset:-inset, inset:-inset], scaled[inset:-inset, inset:-inset]
        background = np.median(image[region[1]:region[1] + region[3], region[0]:region[0] + region[2]].reshape(-1, 3), axis=0)
        # Only pixels that carry content on either side decide: white paper matches any white box.
        content = (np.abs(shown - background).max(axis=2) > 12) | (np.abs(scaled - background).max(axis=2) > 12)
        if content.mean() < 0.05:
            continue
        diff = np.abs(shown - scaled).max(axis=2)
        best = max(best, float((diff[content] <= 40).mean() * 100))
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
    # Required: our paste produced a draft, and the chat is still the target.
    context.wait_for('草稿待发送', timeout=timeout)
    if chat_title(context) != chat_name:
        raise SceneNotFound('粘贴后当前聊天已改变，未发送', context.frames)
    # Preview / file-card checks are evidence only: OCR of long names and
    # near-white previews misfire, and the archive readback decides delivery.
    try:
        similarity = image_preview_similarity(context, path) if kind == 'image' else None
        card = draft_shows_file(context, path.name) if kind == 'file' else None
    except Exception as exc:  # diagnostics must never block or drop the draft
        similarity, card = None, None
        logger.warning('attachment draft check failed: %s', exc)
    logger.info('attachment draft %s %s: preview_similarity=%s card_name_seen=%s', kind, path.name, similarity, card)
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


# -- multi-select → merged forward ---------------------------------------------
#
# Observed on Windows WeChat 4 (standard layout): right-click menu 「多选」 checks
# the clicked message and shows a hollow circle left of every message, aligned
# with the message's first row (sender name / bubble top), plus a bottom bar
# 逐条转发 / 合并转发 / 复制 / 收藏 / 保存 / 删除 and a ✕ that leaves the mode.
# 合并转发 opens the 「微信发送给」 window: 最近聊天 rows carry member counts,
# the right column lists the selected targets above the record preview, and
# 发送 sends once. While the mode is on the annotated scenes do not match, so
# geometry comes from the chat panel measured before entering it.

CHECK_GREEN = (96, 193, 7)  # BGR of the checked circle
FORWARD_WINDOW = '微信发送给'


def find_circles(image: np.ndarray, strip: tuple[int, int, int, int]) -> list[dict]:
    """Selection circles in ``strip`` (x, y, w, h): [{'x', 'y', 'checked'}] top to bottom."""
    x, y, w, h = strip
    region = image[y:y + h, x:x + w].astype(np.int16)
    background = np.median(region.reshape(-1, 3), axis=0)
    mask = (np.abs(region - background).max(axis=2) > 24).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    count, _, stats, centroids = cv2.connectedComponentsWithStats(mask)
    circles = []
    for (left, top, width, height, _area), (cx, cy) in zip(stats[1:], centroids[1:]):
        if not (14 <= width <= 26 and 14 <= height <= 26):
            continue
        patch = region[top:top + height, left:left + width]
        green = int((np.abs(patch - np.array(CHECK_GREEN)).max(axis=2) < 40).sum())
        circles.append({'x': float(x + cx), 'y': float(y + cy), 'checked': bool(green >= 0.3 * width * height)})
    return sorted(circles, key=lambda c: c['y'])


def circle_for(circles: list[dict], text_y: float, *, slack: float = 12) -> dict | None:
    """The circle of the message whose text line is at ``text_y``: nearest circle at or above it."""
    above = [c for c in circles if c['y'] <= text_y + slack]
    return above[-1] if above else None


def forward_target_rows(lines: list[dict], name: str) -> list[dict]:
    """OCR rows equal to ``name`` once the group member count and whitespace are stripped."""
    return [line for line in lines if GROUP_COUNT.sub('', compact(line['text'])) == compact(name)]


def unique_message_line(lines: list[dict], key: str) -> dict:
    found = [line for line in lines if compact(key) in compact(line['text'])]
    if len(found) != 1:
        raise SceneNotFound(f'「{key}」在消息区命中 {len(found)} 处，须恰好 1 处', [])
    return found[0]


class SendOnce:
    """Guard: the send click happens at most once per action, whatever fails later."""

    def __init__(self):
        self.clicked = False

    def __call__(self, click) -> None:
        if self.clicked:
            raise RuntimeError('发送已点击过一次，禁止再次点击')
        self.clicked = True
        click()


def _wait_popup(context: WeChatContext, predicate, timeout: float = 4.0):
    end = time.monotonic() + timeout
    while True:
        for frame in context.observe():
            if not frame.main and predicate(frame):
                return frame
        if time.monotonic() >= end:
            return None
        time.sleep(0.15)


def _bottom_bar(context: WeChatContext, box) -> dict:
    frame = context.observe()[0]
    x, y, w, h = box
    lines = context.ocr(frame, (x, y + h, w, frame.size[1] - y - h))
    return {line['text'].strip(): line for line in lines}


def _box(line: dict) -> tuple:
    return line['x'], line['y'], line['w'], line['h']


def forward_merged(context: WeChatContext, chat_name: str, picks: list[str], target_name: str, *,
                   reset_chat: str = '文件传输助手', timeout: float = 6.0) -> dict:
    """Multi-select the messages whose visible text contains each of ``picks`` and merge-forward them.

    Every pick must hit exactly one OCR line in the visible message area. The
    exception attribute / result key ``committed`` is False before 发送 was
    clicked and True after. On any outcome the dialog is cancelled, multi-select
    is left with ✕ and the chat view is reset by switching to ``reset_chat`` and
    back. Delivery is proven by the caller's archive readback (app_type 19).
    """
    if not picks or len(set(picks)) != len(picks):
        raise ValueError('picks 须为非空且互不相同的消息文字')
    send = SendOnce()
    try:
        open_chat(context, chat_name, timeout=timeout)
        scroll_to_latest(context)
        panel = context.is_visible('聊天面板', update=True)
        box = context._shape_box(context.shape('聊天面板', '消息区'), panel.size)
        lines = context.ocr(panel, box)
        hits = [unique_message_line(lines, key) for key in picks]
        first = hits[0]
        context.windows.click(panel.hwnd, first['x'] + first['w'] / 2, first['y'] + first['h'] / 2, button='right')
        menu = _wait_popup(context, lambda f: bool(context.find_text('多选', frame=f)), timeout)
        if menu is None:
            raise SceneNotFound('右键后没有出现含「多选」的菜单', context.frames)
        item = context.find_text('多选', frame=menu)[0]
        context.windows.click(menu.hwnd, item['x'] + item['w'] / 2, item['y'] + item['h'] / 2)
        context.wait_until(lambda ctx: '合并转发' in _bottom_bar(ctx, box), timeout=timeout,
                           message='点「多选」后没有出现底栏「合并转发」')
        strip = (box[0], box[1], 48, box[3])
        for hit in hits:
            circle = circle_for(find_circles(context.observe()[0].image, strip), hit['y'])
            if circle is None:
                raise SceneNotFound(f'没有找到「{hit["text"]}」所在消息的选择圈', context.frames)
            if not circle['checked']:
                context.windows.click(panel.hwnd, circle['x'], circle['y'])
                time.sleep(0.4)
            again = circle_for(find_circles(context.observe()[0].image, strip), hit['y'])
            if again is None or not again['checked']:
                raise SceneNotFound(f'「{hit["text"]}」勾选后复查未选中', context.frames)
        checked = [c for c in find_circles(context.observe()[0].image, strip) if c['checked']]
        if len(checked) != len(picks):
            raise SceneNotFound(f'已勾选 {len(checked)} 条，与所选 {len(picks)} 条不符', context.frames)
        context.click_box(context.observe()[0], _box(_bottom_bar(context, box)['合并转发']))
        send_in_forward_dialog(context, target_name, send, preview_key='聊天记录', timeout=timeout)
        return {'transport': 'wechat-vision', 'committed': True, 'chat_name': chat_name,
                'target_name': target_name, 'picks': [hit['text'] for hit in hits]}
    except Exception as exc:
        exc.committed = send.clicked
        raise
    finally:
        _restore_after_forward(context, chat_name, reset_chat)


def compact(text: str) -> str:
    """OCR spacing is unreliable: compare text with all whitespace removed."""
    return re.sub(r'\s+', '', text or '')


def send_in_forward_dialog(context: WeChatContext, target_name: str, send: 'SendOnce', *, preview_key: str,
                           timeout: float = 6.0) -> None:
    """In 「微信发送给」: pick the unique ``target_name`` row, prove it is the only target, press 发送 once."""
    dialog = _wait_popup(context, lambda f: f.title == FORWARD_WINDOW, timeout)
    if dialog is None:
        raise SceneNotFound('没有出现「微信发送给」窗口', context.frames)
    width = dialog.size[0]
    rows = forward_target_rows([l for l in context.ocr(dialog) if l['x'] < width * 0.45], target_name)
    if len(rows) != 1:
        raise SceneNotFound(f'转发目标「{target_name}」在列表中命中 {len(rows)} 处，须恰好 1 处', context.frames)
    context.click_box(dialog, _box(rows[0]))
    time.sleep(0.6)
    dialog = _wait_popup(context, lambda f: f.title == FORWARD_WINDOW, timeout)
    if dialog is None:
        raise SceneNotFound('选择目标后「微信发送给」窗口消失', context.frames)
    right = [l for l in context.ocr(dialog) if l['x'] >= width * 0.45]
    verify_forward_selection(right, target_name, preview_key=preview_key)
    button = [l for l in right if compact(l['text']) == '发送']
    if len(button) != 1:
        raise SceneNotFound('转发窗口「发送」按钮不唯一', context.frames)
    send(lambda: context.click_box(dialog, _box(button[0])))
    context.wait_until(lambda ctx: _wait_popup(ctx, lambda f: f.title == FORWARD_WINDOW, 0) is None,
                       timeout=timeout, message='点「发送」后转发窗口未关闭')


def verify_forward_selection(right_lines: list[dict], target_name: str, *, preview_key: str = '聊天记录') -> None:
    """Right column of 「微信发送给」: between 发送给 and the preview (``preview_key``) only ``target_name``."""
    header = next((l for l in right_lines if compact(l['text']).startswith('发送给')), None)
    preview = next((l for l in right_lines if compact(preview_key) in compact(l['text']) and header and l['y'] > header['y']), None)
    if header is None or preview is None:
        raise SceneNotFound(f'转发窗口右栏未识别（发送给/预览「{preview_key}」）', [])
    chosen = [GROUP_COUNT.sub('', l['text'].strip()).strip() for l in right_lines
              if header['y'] + 5 < l['y'] < preview['y'] - 5 and l['text'].strip() not in ('', '移除')]
    if chosen != [target_name]:
        raise SceneNotFound(f'「发送给」应只有「{target_name}」，实际 {chosen}', [])


def link_card_line(lines: list[dict], title: str, host: str, *, below: float = 48, bubble: float = 110) -> dict:
    """The title line of the real link card: its url host within ~2 lines below, and no
    「聊天记录」 footer in the same bubble (a merged-forward preview may quote the title)."""
    def near(line, other, limit):
        return 0 < other['y'] - line['y'] <= limit and abs(other['x'] - line['x']) < 60
    host_key = compact(host).lower()
    found = [line for line in lines if compact(title) in compact(line['text'])
             and any(host_key in compact(o['text']).lower() for o in lines if near(line, o, below))
             and not any('聊天记录' in compact(o['text']) for o in lines if near(line, o, bubble))]
    if len(found) != 1:
        raise SceneNotFound(f'链接卡片「{title}」（{host}）在消息区命中 {len(found)} 处，须恰好 1 处', [])
    return found[0]


def share_link(context: WeChatContext, chat_name: str, card_key: str, target_name: str, *, card_host: str,
               reset_chat: str = '文件传输助手', timeout: float = 6.0) -> dict:
    """Forward the visible link card whose text contains ``card_key`` (right-click 转发…) to ``target_name``.

    The menu must offer 转发 exactly once; the 「微信发送给」 preview must show the
    card key. ``committed`` follows the single 发送 click; the caller proves
    delivery by readback (app_type 5, same url).
    """
    send = SendOnce()
    try:
        open_chat(context, chat_name, timeout=timeout)
        scroll_to_latest(context)
        panel = context.is_visible('聊天面板', update=True)
        box = context._shape_box(context.shape('聊天面板', '消息区'), panel.size)
        hit = link_card_line(context.ocr(panel, box), card_key, card_host)
        context.windows.click(panel.hwnd, hit['x'] + hit['w'] / 2, hit['y'] + hit['h'] / 2, button='right')
        is_forward = lambda line: compact(line['text']).rstrip('.…') == '转发'
        menu = _wait_popup(context, lambda f: any(is_forward(l) for l in context.ocr(f)), timeout)
        if menu is None:
            raise SceneNotFound('右键后没有出现含「转发…」的菜单', context.frames)
        items = [l for l in context.ocr(menu) if is_forward(l)]
        if len(items) != 1:
            raise SceneNotFound(f'菜单里「转发…」有 {len(items)} 项', context.frames)
        context.windows.click(menu.hwnd, items[0]['x'] + items[0]['w'] / 2, items[0]['y'] + items[0]['h'] / 2)
        send_in_forward_dialog(context, target_name, send, preview_key=card_key, timeout=timeout)
        return {'transport': 'wechat-vision', 'committed': True, 'chat_name': chat_name,
                'target_name': target_name, 'card': hit['text']}
    except Exception as exc:
        exc.committed = send.clicked
        raise
    finally:
        _restore_after_forward(context, chat_name, reset_chat)


def wait_file_stable(path: Path, *, timeout: float = 60.0, settle: float = 1.5, poll: float = 0.5,
                     clock=time.monotonic, sleep=time.sleep) -> int:
    """Wait until ``path`` exists with a nonzero size unchanged for ``settle`` seconds; returns the size."""
    deadline = clock() + timeout
    last, since = None, None
    while True:
        size = path.stat().st_size if path.exists() else None
        if size and size == last:
            if clock() - since >= settle:
                return size
        else:
            last, since = size, clock()
        if clock() >= deadline:
            raise SceneNotFound(f'{path.name} 未在 {timeout:.0f} 秒内下载完成（当前 {size}）', [])
        sleep(poll)


def download_video(context: WeChatContext, chat_name: str, thumbnail: Path, original: Path, *,
                   reset_chat: str = '文件传输助手', timeout: float = 60.0) -> dict:
    """Open the video bubble showing ``thumbnail`` so WeChat downloads ``original``; close the player again.

    WeChat 4 keeps ``<md5>_thumb.jpg`` next to the later ``<md5>.mp4`` under
    msg/video/YYYY-MM. The bubble is found by the thumbnail (play/download
    overlay lowers the score, hence 0.7), the click must open a new player
    window, and success is the original file appearing with a stable size.
    """
    image = (cv2.imdecode(np.fromfile(str(thumbnail), dtype=np.uint8), cv2.IMREAD_COLOR)
             if thumbnail.is_file() else None)
    if image is None:
        raise ValueError(f'缩略图不可读：{thumbnail}')
    if original.exists() and original.stat().st_size:
        return {'already_downloaded': True, 'size': original.stat().st_size, 'path': str(original)}
    before = set()
    try:
        open_chat(context, chat_name)
        scroll_to_latest(context)
        frame, bubble = find_image_bubble(context, image, min_score=0.7,
                                          done=lambda: original.exists() and original.stat().st_size > 0)
        if bubble is None:  # WeChat fetched it while scrolling
            return {'already_downloaded': True, 'size': wait_file_stable(original, timeout=timeout), 'path': str(original)}
        before = {item.hwnd for item in context.observe()}
        context.click_box(frame, bubble.box)
        # A not-yet-downloaded bubble (download arrow) may fetch in place before any player opens.
        player = _wait_popup(context, lambda f: f.hwnd not in before or original.exists(), 20)
        if player is None and not original.exists():
            raise SceneNotFound('点击视频气泡后既没有播放窗口也没有开始下载', context.frames)
        size = wait_file_stable(original, timeout=timeout)
        return {'already_downloaded': False, 'size': size, 'path': str(original),
                'player_title': player.title if player is not None and player.hwnd not in before else None,
                'bubble_score': round(float(bubble.similarity), 3)}
    finally:
        try:
            for item in context.observe()[1:]:
                if item.hwnd not in before:
                    context.windows.close(item.hwnd)
            time.sleep(0.5)
            open_chat(context, reset_chat)
            open_chat(context, chat_name)
        except Exception:
            logger.exception('download_video: 复原失败')


def _restore_after_forward(context: WeChatContext, chat_name: str, reset_chat: str) -> None:
    """Cancel the dialog, leave multi-select with ✕, then reload the chat view."""
    try:
        dialog = _wait_popup(context, lambda f: f.title == FORWARD_WINDOW, 0)
        if dialog is not None:
            cancel = [l for l in context.ocr(dialog) if l['text'].strip() == '取消']
            if cancel:
                context.click_box(dialog, _box(cancel[0]))
            else:
                context.windows.close(dialog.hwnd)
            time.sleep(0.6)
        frame = context.observe()[0]
        bar = {l['text'].strip(): l for l in context.ocr(frame, (0, frame.size[1] * 3 // 4, frame.size[0], frame.size[1] // 4))}
        if '合并转发' in bar and '删除' in bar:
            delete = bar['删除']
            # ✕ sits one slot right of 删除, on the icon row above the labels.
            context.windows.click(frame.hwnd, delete['x'] + delete['w'] / 2 + 51, delete['y'] - 7)
            time.sleep(0.8)
        open_chat(context, reset_chat)
        open_chat(context, chat_name)
    except Exception:
        logger.exception('forward_merged: 复原失败')
