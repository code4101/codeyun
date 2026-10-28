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
"""
from __future__ import annotations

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


def open_chat(context: WeChatContext, name: str, *, timeout: float = 8.0) -> None:
    """Make ``name`` the open chat, verified by its title; raises without guessing."""
    context.observe()
    if chat_title(context) == name:
        return
    close_popups(context)
    context.go_scene('搜索结果', timeout=timeout)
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
    content = (np.abs(region - background).max(axis=2) > 24).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(content)
    if count < 2:
        return 0.0
    left, top, width, height, _ = max(stats[1:], key=lambda row: row[4])  # largest blob is the preview
    source = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if source is None or width < 16 or height < 16:
        return 0.0
    preview = frame.image[y + top:y + top + height, x + left:x + left + width]
    scaled = cv2.resize(source, (int(width), int(height)), interpolation=cv2.INTER_AREA)
    # Rounded corners and resampling differ at the edges only; compare the interior.
    inset = max(2, min(width, height) // 12)
    inner = (slice(inset, height - inset), slice(inset, width - inset))
    diff = np.abs(preview[inner].astype(np.int16) - scaled[inner].astype(np.int16)).max(axis=2)
    return float((diff <= 40).mean() * 100)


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
    open_chat(context, chat_name, timeout=timeout)
    context.observe()
    if not draft_is_empty(context):
        raise RuntimeError(f'「{chat_name}」输入框已有草稿，未粘贴、未发送')
    context.click('聊天面板', '输入框')
    copy_to_clipboard([path])
    context.windows.key(context.windows.main_hwnd, ord('V'), ctrl=True)
    context.wait_for('草稿待发送', timeout=timeout)
    if kind == 'image':
        similarity = context.wait_until(lambda ctx: (score := image_preview_similarity(ctx, path)) >= 70 and score,
                                        timeout=timeout, message='待发送图片预览与指定图片不一致')
    else:
        context.wait_until(lambda ctx: draft_shows_file(ctx, path.name), timeout=timeout,
                           message=f'待发送文件卡片未显示 {path.name}')
        similarity = None
    if chat_title(context) != chat_name:
        raise SceneNotFound('粘贴后当前聊天已改变，未发送', context.frames)
    context.click('草稿待发送', '发送按钮')
    context.wait_for('草稿待发送', absent=True, timeout=timeout)
    return {'transport': 'wechat-vision', 'chat_name': chat_name, 'kind': kind, 'path': str(path),
            'preview_similarity': similarity}


SCROLL_NOTCHES = 3


def find_image_bubble(context: WeChatContext, thumbnail: np.ndarray, *, max_pages: int = 40,
                      min_score: float = 0.85):
    """(frame, Match) of the chat bubble showing ``thumbnail``; scrolls up page by page."""
    previous = None
    for _ in range(max_pages):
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
        context.windows.scroll(panel.hwnd, x + w / 2, y + h / 2, 120 * SCROLL_NOTCHES)
        time.sleep(0.6)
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
        if context.is_visible('图片查看器', update=True):
            context.click('图片查看器', '关闭按钮')
            context.wait_for('图片查看器', absent=True, timeout=5)
    return {'original_button_pressed': pressed, 'bubble_score': round(bubble.similarity, 1)}
