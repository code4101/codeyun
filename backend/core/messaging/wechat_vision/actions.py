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
* :func:`send_files` / :func:`send_images` paste several files as one clipboard file list and click
  发送 once; WeChat sends one message per file (image type 3, file app_type 6) in paste order.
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
import functools
import logging
from pathlib import Path
import hashlib
import unicodedata
import re
import time
import unicodedata

import cv2
import numpy as np
import win32con

from .context import SceneNotFound, WeChatContext
from .match import scan_scaled
from .window import WeChatWindows, require_gui_lease, raise_if_cancelled
from .operation import preserve_action_failure, retain_scene_failure

CHAT_SECTIONS = {'联系人', '群聊', '功能', '最常使用'}
OTHER_SECTIONS = {'聊天记录', '聊天文件', '更多', '搜索网络结果', '公众号', '服务号', '小程序', '文章', '视频号', '搜一搜', '订阅号'}
logger = logging.getLogger(__name__)


def gui_entry(action):
    """Refuse an action without the desktop lease or after operation cancellation.

    Window inputs re-check it per event; this gate stops a probe before any
    capture/OCR work. Scripted test contexts (no real WeChatWindows) pass.
    """
    @functools.wraps(action)
    def gated(context, *args, **kwargs):
        try:
            if isinstance(getattr(context, 'windows', None), WeChatWindows):
                require_gui_lease()
                raise_if_cancelled(context.windows)
            return action(context, *args, **kwargs)
        except Exception as exc:
            if not hasattr(exc, 'gui_action'):
                exc.gui_action = action.__name__
                try:
                    if not getattr(exc, 'frames', None):
                        # Read the cache directly: diagnostics must not invoke
                        # lazy properties, observations or test sentinel APIs.
                        exc.frames = vars(context).get('frames')
                    if evidence := retain_scene_failure(exc, action.__name__):
                        logger.warning('微信 GUI 失败现场：%s', evidence)
                except Exception:
                    logger.warning('保存微信 GUI 失败现场异常', exc_info=True)
            raise
    return gated


GROUP_COUNT = re.compile(r'\s*[(（]\d+[)）]$')  # "CodeHub (3)": member count after the group name
COUNT_MARK = re.compile(r'[(（]\d+[)）]')
BARE_COUNT = re.compile(r'[(（]?\d+[)）]?')  # the member count OCR'd as a line of its own


def chat_title(context: WeChatContext) -> str:
    """Title of the open chat (a trailing group member count stripped), or '' when no chat is open.

    A group with a 备注 titles as 「备注(N)群名」; compare with ``is_title`` rather than ``==``.
    """
    panel = context.is_visible('聊天面板')
    if panel is None:
        return ''
    box = context._shape_box(context.shape('聊天面板', '聊天标题'), panel.size)
    lines = sorted(context.ocr(panel, box), key=lambda line: line['x'])
    return GROUP_COUNT.sub('', ''.join(line['text'] for line in lines).strip()).strip()


def fold_title(text: str) -> str:
    return compact(text).replace('（', '(').replace('）', ')')


def is_title(title: str, name: str) -> bool:
    """Is the chat title ``title`` that of ``name``? Whitespace and full/half-width brackets folded.

    ``name`` (archive name = 备注 or 群名) is either the whole title or one side of a
    「(N)」 member count: 「群名(N)」, and with a 备注 「备注(N)群名」. Every 「(N)」 is
    tried, so a name that itself holds 「(2)」 still matches.
    """
    title, name = fold_title(title), fold_title(name)
    if not name:
        return False
    if name in (title, GROUP_COUNT.sub('', title)):
        return True
    return any(name in (title[:mark.start()], title[mark.end():]) for mark in COUNT_MARK.finditer(title))


def is_member_title(title: str, members: tuple[str, ...]) -> bool:
    """Match all members of a small unnamed group, tolerating OCR punctuation and emoji loss."""
    def label(value):
        return ''.join(ch for ch in unicodedata.normalize('NFKC', value).casefold() if ch.isalnum())

    expected = tuple(label(member) for member in members)
    shown = GROUP_COUNT.sub('', unicodedata.normalize('NFKC', title))
    return bool(expected and all(expected)) and label(shown) == ''.join(expected)


def title_count(title: str, name: str) -> int | None:
    """The member count of ``title`` next to ``name`` (see ``is_title``), else None."""
    title, name = fold_title(title), fold_title(name)
    for mark in COUNT_MARK.finditer(title):
        if name in (title[:mark.start()], title[mark.end():]):
            return int(mark.group()[1:-1])
    return None



@gui_entry
def read_panel_announcement(context: WeChatContext, chat_name: str, *, settle: float = 1.5) -> str | None:
    """Open the chat's info side panel, read the "群公告" preview, then close the panel.

    Read-only; the preview may be truncated. "" means unset, None means not found.
    """
    from backend.core.messaging.wechat_group_info import announcement_from_panel
    open_chat(context, chat_name)
    panel = context.is_visible('聊天面板', update=True)
    x, y, w, h = context._shape_box(context.shape('聊天面板', '聊天标题'), panel.size)
    width, height = panel.size
    toggle = (width - 30, y + h / 2)  # the "..." chat-info button at the title row's right end
    context.windows.click(panel.hwnd, *toggle)
    time.sleep(settle)
    try:
        frame = context.is_visible('聊天面板', update=True)
        return announcement_from_panel(context.ocr(frame, (int(width * 0.55), 0, int(width * 0.45), height)))
    finally:
        with preserve_action_failure():
            context.windows.click(panel.hwnd, *toggle)
            time.sleep(settle / 2)

def search_rows(context: WeChatContext, popup, name: str, *, allow_corporate_suffix: bool = False,
                group_members: tuple[str, ...] = ()) -> list[dict]:
    """Exact-name rows inside conversation sections of the search popup, top to bottom."""
    section = None
    rows = []
    for line in sorted(context.ocr(popup), key=lambda item: (item['y'], item['x'])):
        text = re.sub(r'\s+', '', line['text'])
        if text in CHAT_SECTIONS or text in OTHER_SECTIONS:
            section = text
        elif group_members:
            if section in {'群聊', '最常使用'} and is_member_title(line['text'], group_members):
                rows.append({**line, 'section': section})
        elif section in CHAT_SECTIONS and (text == re.sub(r'\s+', '', name) or
                (allow_corporate_suffix and section == '联系人' and
                 text.startswith(re.sub(r'\s+', '', name) + '@'))):
            rows.append({**line, 'section': section})
    return rows


def stable_search_row(context: WeChatContext, name: str, *, pause: float = 0.6,
                      allow_corporate_suffix: bool = False, group_members: tuple[str, ...] = ()):
    """``(popup, row)`` when exactly one exact-name conversation row is shown and stays put.

    Two captures ``pause`` apart must agree on the popup size and the row box;
    more than one exact row is ambiguous and raises at once.
    """
    def unique_row(ctx):
        popup = ctx.is_visible('搜索结果', update=True)
        opts = ({'group_members': group_members} if group_members else
                {'allow_corporate_suffix': True} if allow_corporate_suffix else {})
        found = search_rows(ctx, popup, name, **opts) if popup is not None else []
        if len(found) > 1:
            raise SceneNotFound(f'搜索结果中有 {len(found)} 个「{name}」，不猜测', ctx.frames)
        return (popup, found[0]) if found else None
    first = unique_row(context)
    if first is None:
        return None
    time.sleep(pause)
    second = unique_row(context)
    if second is None or second[0].size != first[0].size:
        return None
    key = lambda row: (row['x'], row['y'], row['w'], row['h'])
    return second if max(abs(a - b) for a, b in zip(key(first[1]), key(second[1]))) <= 2 else None


@gui_entry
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


@gui_entry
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


@gui_entry
def reset(context: WeChatContext) -> None:
    """Close what earlier (possibly failed) runs left open: viewers, records, search popups."""
    close_window(context, '图片查看器')
    close_window(context, '聊天记录窗口')
    close_popups(context)


def search_box_label(text: str) -> str:
    """The placeholder word after OCR decoration: the 🔍 may read as Q, Q., Q·."""
    return re.sub(r'^[^\u4e00-\u9fff]+', '', re.sub(r'\s+', '', text or ''))


def search_box_by_text(lines: list[dict]) -> tuple | None:
    """The main-window search box from its 「搜索」 placeholder (optionally OCR'd with the 🔍 as 'Q');
    exactly one such line near the top-left, else None."""
    found = [line for line in lines if search_box_label(line['text']) == '搜索']
    if len(found) != 1:
        return None
    return found[0]['x'], found[0]['y'], found[0]['w'], found[0]['h']


@gui_entry
def open_chat(context: WeChatContext, name: str, *, timeout: float = 8.0,
              allow_corporate_suffix: bool = False, group_members: tuple[str, ...] = ()) -> None:
    """Make ``name`` the open chat, verified by its title; raises without guessing.

    allow_corporate_suffix is only for an archived @openim recipient: match an
    exact name followed by @company, require a unique stable contact row, then
    verify its complete displayed name including company in the opened title.
    """
    context.observe()
    if group_members:
        matches_title = lambda title: is_member_title(title, group_members)
        if matches_title(chat_title(context)):
            return
        close_popups(context)
        # The session list also shows unnamed groups that have no searchable
        # contact name. Only click a complete roster title seen twice.
        _check_list_safe(context)
        frame, lines = _session_list(context)
        rows = [row for row in list_name_lines(lines) if matches_title(list_row_key(row['text']))]
        if len(rows) > 1:
            raise SceneNotFound('会话列表中有多个相同成员标题', context.frames)
        if rows:
            context.observe()
            frame, lines = _session_list(context)
            stable = [row for row in list_name_lines(lines) if matches_title(list_row_key(row['text']))]
            if len(stable) == 1 and max(abs(a - b) for a, b in zip(_box(rows[0]), _box(stable[0]))) <= 2:
                context.click_box(frame, _box(stable[0]))
                context.wait_until(lambda ctx: matches_title(chat_title(ctx)), timeout=timeout,
                                   message='打开的会话与归档成员标题不符')
                return
    elif is_title(chat_title(context), name):
        return
    close_popups(context)
    frame = context.main_frame
    box = search_box_by_text(context.ocr(frame, (0, 0, frame.size[0] // 2, 100)))
    if box is not None:
        context.click_box(frame, box)
    elif any(item.hwnd == frame.hwnd for _, item in context.scenes(update=True)):
        frame = context.main_frame
        context.click_box(frame, context._shape_box(context.shape('主窗口', '搜索框'), frame.size))
    else:
        raise SceneNotFound('未能确认微信搜索框', context.frames)
    # Search results can be absent until the focused field receives a query.
    context.windows.type_text(context.windows.main_hwnd, group_members[0] if group_members else name)
    # night10: the 搜一搜 keyword suggestions (e.g. 「文件传输助手并粘贴」, WeChat's own
    # completion, not our typing) load after the contact rows and push them down;
    # a click on coordinates OCR'd a moment earlier opened a 搜一搜 web window.
    # So only a unique exact row that sits at the same place in two consecutive
    # captures is clicked; anything else clears the box and fails. No Enter, ever.
    try:
        opts = ({'group_members': group_members} if group_members else
                {'allow_corporate_suffix': True} if allow_corporate_suffix else {})
        popup, row = context.wait_until(lambda ctx: stable_search_row(ctx, name, **opts), timeout=timeout,
                                        message=f'搜索结果中没有唯一且稳定的会话「{name}」')
    except Exception:
        close_popups(context)
        raise
    context.click_box(popup, (row['x'], row['y'], row['w'], row['h']))
    context.wait_for('搜索结果', absent=True, timeout=timeout)
    # The panel re-renders after the popup closes: the old title is still shown briefly.
    try:
        expected_title = row['text'] if allow_corporate_suffix else name
        context.wait_until(lambda ctx: is_member_title(chat_title(ctx), group_members) if group_members
                           else is_title(chat_title(ctx), expected_title), timeout=timeout)
    except SceneNotFound as exc:
        raise SceneNotFound(f'打开的聊天是「{chat_title(context)}」，不是「{name}」', exc.frames) from None


def draft_is_empty(context: WeChatContext) -> bool:
    """Grey 发送 and no pending-draft scene: the input box holds nothing."""
    return context.is_visible('草稿待发送') is None and context.match_shape(context.shape('聊天面板', '发送按钮禁用'))


def _draft_region(context: WeChatContext):
    frame = context.main_frame
    return frame, context._shape_box(context.shape('草稿待发送', '输入内容区'), frame.size)


def decode_source_image(path: Path) -> np.ndarray | None:
    """BGR pixels of ``path``; an (animated) GIF yields its first frame.

    OpenCV 4.10 cannot decode GIF, so a pasted GIF scored 0 (night15). The draft
    shows the first frame of an animation, so that frame is what to compare.
    """
    source = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if source is not None:
        return source
    try:
        from PIL import Image
        with Image.open(path) as image:
            image.seek(0)
            return cv2.cvtColor(np.asarray(image.convert('RGB')), cv2.COLOR_RGB2BGR)
    except (OSError, ValueError):
        return None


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
    source = decode_source_image(path)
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


@gui_entry
def send_attachment(context: WeChatContext, chat_name: str, path: Path, kind: str, *,
                    copy_to_clipboard, timeout: float = 8.0,
                    group_members: tuple[str, ...] = ()) -> dict:
    """Paste ``path`` into the empty draft of ``chat_name`` and click 发送 exactly once.

    ``copy_to_clipboard([path])`` is supplied by the caller (CF_HDROP payload).
    Any exception after the click means "possibly sent": callers must verify by
    archive readback and must not retry blindly.
    """
    if kind not in {'image', 'file'}:
        raise ValueError('附件类型须为 image 或 file')
    try:  # 点发送之前：任何异常都确定没发出（只附加 committed 信息，不改控制流）
        similarity = _prepare_attachment_draft(context, chat_name, path, kind, copy_to_clipboard, timeout,
                                               group_members=group_members)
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


IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp'}


@gui_entry
def send_files(context: WeChatContext, chat_name: str, paths: list[Path], *,
               copy_to_clipboard, timeout: float = 8.0,
               group_members: tuple[str, ...] = ()) -> dict:
    """Paste all ``paths`` at once (one CF_HDROP list) into the empty draft and click 发送 exactly once.

    WeChat sends each path as its own message in paste order (images type 3,
    other files app_type 6). Gate is the same as :func:`send_attachment`: a
    draft appeared and the title is still ``chat_name``; per-image preview
    similarity and per-file card name are logged evidence only. The exception
    attribute ``committed`` is False before the click and True after; delivery
    is proven by the caller's archive readback.
    """
    paths = [Path(path) for path in paths or []]
    if not paths or len(set(paths)) != len(paths):
        raise ValueError('paths 须为非空且互不相同的文件')
    try:
        _paste_draft(context, chat_name, paths, copy_to_clipboard, timeout, group_members=group_members)
        similarity, cards = [], []
        for path in paths:
            image = path.suffix.lower() in IMAGE_SUFFIXES
            try:
                similarity.append(image_preview_similarity(context, path) if image else None)
                cards.append(None if image else draft_shows_file(context, path.name))
            except Exception as exc:  # diagnostics must never block or drop the draft
                similarity.append(None)
                cards.append(None)
                logger.warning('multi-file draft check failed: %s', exc)
        logger.info('multi-file draft %s: preview_similarity=%s card_name_seen=%s',
                    [p.name for p in paths], similarity, cards)
    except Exception as exc:
        exc.committed = False
        raise
    try:
        context.click('草稿待发送', '发送按钮')
        context.wait_for('草稿待发送', absent=True, timeout=timeout)
    except Exception as exc:
        exc.committed = True
        raise
    return {'transport': 'wechat-vision', 'chat_name': chat_name, 'paths': [str(path) for path in paths],
            'preview_similarity': similarity, 'card_name_seen': cards}


def send_images(context: WeChatContext, chat_name: str, paths: list[Path], *,
                copy_to_clipboard, timeout: float = 8.0,
                group_members: tuple[str, ...] = ()) -> dict:
    """:func:`send_files` for images only (each arrives as a type 3 message)."""
    return {**send_files(context, chat_name, paths, copy_to_clipboard=copy_to_clipboard, timeout=timeout,
                         group_members=group_members), 'kind': 'image'}


def _paste_draft(context, chat_name, paths, copy_to_clipboard, timeout, *, group_members=()):
    """Empty draft of ``chat_name`` -> paste ``paths`` -> a draft shows and the title is unchanged."""
    options = {'group_members': group_members} if group_members else {}
    open_chat(context, chat_name, timeout=timeout, **options)
    context.observe()
    if not draft_is_empty(context):
        raise RuntimeError(f'「{chat_name}」输入框已有草稿，未粘贴、未发送')
    context.click('聊天面板', '输入框')
    copy_to_clipboard(list(paths))
    context.windows.key(context.windows.main_hwnd, ord('V'), ctrl=True)
    # Required: our paste produced a draft, and the chat is still the target.
    context.wait_for('草稿待发送', timeout=timeout)
    unchanged = (is_member_title(chat_title(context), group_members) if group_members
                 else is_title(chat_title(context), chat_name))
    if not unchanged:
        raise SceneNotFound('粘贴后当前聊天已改变，未发送', context.frames)


def _prepare_attachment_draft(context, chat_name, path, kind, copy_to_clipboard, timeout, *, group_members=()):
    _paste_draft(context, chat_name, [path], copy_to_clipboard, timeout, group_members=group_members)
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


@gui_entry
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


def frames_still(previous, current, *, tolerance: int = 24, cell: int = 16, max_blob: int = 260,
                 max_blobs: int = 3, max_changed: float = 0.6) -> bool:
    """True when ``current`` shows the same list position as ``previous``, ignoring animations.

    Animated stickers/GIFs keep repainting a compact block forever (night9: never
    pixel-equal, scrolling hung ~10 min). Changed pixels are pooled into ``cell``
    blocks; the frame counts as still when at most ``max_blobs`` changed regions
    remain and each fits in ``max_blob`` px square. A scroll shifts every bubble
    and paints many / wide regions. Larger or more animations (changed blocks at
    most ``max_changed`` of the area) still count when offset 0 aligns best.
    """
    if previous is None or previous.shape != current.shape:
        return False
    diff = np.abs(previous.astype(np.int16) - current.astype(np.int16))
    changed = (diff.max(axis=2) if diff.ndim == 3 else diff) > tolerance
    if not changed.any():
        return True
    h, w = changed.shape
    pad = np.zeros((-(-h // cell) * cell, -(-w // cell) * cell), bool)
    pad[:h, :w] = changed
    blocks = pad.reshape(pad.shape[0] // cell, cell, pad.shape[1] // cell, cell).any(axis=(1, 3)).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(blocks, connectivity=8)
    blobs = stats[1:]
    if len(blobs) <= max_blobs and all(bw * cell <= max_blob and bh * cell <= max_blob
                                       for _, _, bw, bh, _ in blobs):
        return True
    # night13: three large animated stickers (> max_blob after DPI scaling) kept
    # scroll_to_latest busy. A scroll moves the whole list, so some non-zero
    # vertical offset aligns the frames better than none; animation does not.
    if blocks.mean() > max_changed:
        return False
    return unshifted(previous, current)


def unshifted(previous, current, *, min_overlap: int = 80) -> bool:
    """True when no vertical offset aligns ``current`` with ``previous`` better than offset 0."""
    def gray(image):
        image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
        return image[:, ::4].astype(np.float32)
    a, b = gray(previous), gray(current)
    h = a.shape[0]
    still = float(np.abs(a - b).mean())
    for d in range(1, h - min_overlap):
        if float(np.abs(a[:h - d] - b[d:]).mean()) < still or float(np.abs(a[d:] - b[:h - d]).mean()) < still:
            return False
    return True


@gui_entry
def scroll_messages(context: WeChatContext, delta: int, *, settle: float = 2.0, events: int = 1):
    """Wheel the message list (``events`` separate wheel events of ``delta``) and wait
    until it stops animating; returns the settled panel frame."""
    panel = context.is_visible('聊天面板', update=True)
    x, y, w, h = context._shape_box(context.shape('聊天面板', '消息区'), panel.size)
    for index in range(events):
        if index:
            time.sleep(0.02)
        context.windows.scroll(panel.hwnd, x + w / 2, y + h / 2, delta)
    deadline = time.monotonic() + settle
    previous = None
    while True:
        time.sleep(0.15)
        panel = context.is_visible('聊天面板', update=True)
        current = panel.image[y:y + h, x:x + w]
        if frames_still(previous, current) or time.monotonic() > deadline:
            return panel
        previous = current.copy()


SCROLL_NOTCHES = 10  # long bot messages: 3 notches (~100px) is far too slow
PAGE_FRACTION = 0.7  # one "page" moves the content by ~70% of the message area
PAGE_START_NOTCHES = 3  # night11: 10 separate wheel events already overshot a whole page (unmeasurable)
MAX_PAGE_NOTCHES = 80
MAX_PAGE_ROUNDS = 5
LATEST_WHEEL_EVENTS = 20  # scroll_to_latest: separate wheel events per step


def content_shift(before: np.ndarray, after: np.ndarray, direction: int = 1, *,
                  min_overlap: int = 80, max_error: float = 6.0) -> int | None:
    """Pixels the content moved between two message-area crops (0 = still).

    ``direction`` +1: wheel up, older content enters at the top and everything
    moves down (``after[d:] == before[:-d]``); -1 the reverse. ``None`` when no
    shift leaves a matching overlap of ``min_overlap`` rows (moved more than that).
    """
    def gray(image):
        image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
        return image[:, ::4].astype(np.float32)
    a, b = gray(before), gray(after)
    if direction < 0:
        a, b = b, a
    h = min(a.shape[0], b.shape[0])
    best, best_error = None, max_error
    for d in range(0, h - min_overlap):
        error = float(np.abs(a[:h - d] - b[d:h]).mean())
        if error < best_error:
            best, best_error = d, error
            if error < 0.5:
                break
    return best


@gui_entry
def scroll_page(context: WeChatContext, direction: int = 1, *, fraction: float = PAGE_FRACTION,
                notches: int = PAGE_START_NOTCHES, max_notches: int = MAX_PAGE_NOTCHES,
                max_rounds: int = MAX_PAGE_ROUNDS):
    """Scroll about ``fraction`` of the message area, measured, not assumed.

    night10: 10 notches moved only ~50px. Each round wheels, measures the total
    shift against the starting frame and sizes the next round from the observed
    pixels per notch (bounded by ``max_notches`` / ``max_rounds``). Stops early
    when the list no longer moves (end reached). Returns ``(panel, shift)``;
    ``shift`` is None when the move exceeded what the overlap can measure.
    """
    panel = context.is_visible('聊天面板', update=True)
    if panel is None:
        raise SceneNotFound('聊天面板未打开', context.frames)
    x, y, w, h = context._shape_box(context.shape('聊天面板', '消息区'), panel.size)
    start = panel.image[y:y + h, x:x + w].copy()
    target = int(h * fraction)
    shift = 0
    for _ in range(max_rounds):
        panel = scroll_messages(context, 120 * direction, events=notches)
        moved = content_shift(start, panel.image[y:y + h, x:x + w], direction)
        if moved is None or moved >= target:
            return panel, moved
        gained, shift = moved - shift, moved
        if gained <= 0:
            return panel, shift  # the list stopped: top/bottom reached
        per_notch = gained / notches
        notches = max(1, min(max_notches, int(np.ceil((target - shift) / per_notch))))
    return panel, shift


def find_image_bubble(context: WeChatContext, thumbnail: np.ndarray, *, max_pages: int = 80,
                      min_score: float = 0.85, done=None, timeout: float = 180.0):
    """(frame, Match) of the chat bubble showing ``thumbnail``; scrolls up page by page.

    Scrolling renders older images, which WeChat may download on its own: when
    ``done()`` turns true first, returns ``(None, None)`` without clicking.
    """
    previous = None
    deadline = time.monotonic() + timeout
    for _ in range(max_pages):
        if time.monotonic() > deadline:
            break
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
        if frames_still(previous, current):
            break  # the list no longer moves: reached the oldest loaded message
        previous = current.copy()
        scroll_messages(context, 120 * SCROLL_NOTCHES)
    raise SceneNotFound('聊天中没有找到与缩略图一致的图片消息', context.frames)


# File-card clicks can launch a viewer asynchronously if the cache fills just
# before input. Give that ambiguous click a longer observation window than an
# explicit download command. Neither extends the operation's existing deadline.
DOWNLOAD_FOCUS_POLL = 0.5
DOWNLOAD_COMMAND_SETTLE = 1.0
FILE_CARD_SETTLE = 5.0


def _wait_download_result(context, hwnd, probe, *, deadline: float, settle: float = 0):
    """Observe focus while waiting for positive download/scene evidence."""
    stable_after = min(deadline, time.monotonic() + settle)
    value = None
    while True:
        # Probe before restoring focus: probing may reveal the expected viewer.
        if not value:
            value = probe()
        expected = hwnd(value) if callable(hwnd) else hwnd
        changed = context.windows.restore_download_focus(expected)
        now = time.monotonic()
        if changed and settle:
            # The expected window has been recovered. Keep a short quiet
            # period for a second activation, bounded by the current budget.
            stable_after = min(deadline, now + DOWNLOAD_COMMAND_SETTLE)
        if value and now >= stable_after:
            return value
        if now >= deadline:
            return None
        wake = stable_after if value else deadline
        time.sleep(min(DOWNLOAD_FOCUS_POLL, wake - now))


@gui_entry
def open_image_original(context: WeChatContext, frame, bubble, *, complete, timeout: float = 30.0) -> dict:
    """Keep the verified image viewer in focus until archive readback; then return to the chat."""
    deadline = time.monotonic() + timeout
    # A viewer left over from a previous click is not evidence for this image.
    before = {window.hwnd for window in context.observe()}
    viewer = None
    pressed = False

    def find_viewer():
        candidate = context.is_visible('图片查看器', update=True)
        return candidate if candidate and candidate.hwnd not in before else None

    try:
        context.windows.restore_download_focus(frame.hwnd)
        context.click_box(frame, bubble.box)
        viewer = _wait_download_result(context, lambda hit: hit.hwnd if hit else frame.hwnd,
                                       find_viewer, deadline=min(deadline, time.monotonic() + 8))
        if not viewer:
            raise SceneNotFound('点击图片后未打开图片查看器', context.frames)

        def probe_original():
            nonlocal viewer
            if complete():
                return True
            hwnd = viewer.hwnd
            viewer = next((item for item in context.observe() if item.hwnd == hwnd), None)
            if viewer is None:
                raise SceneNotFound('下载原图前图片查看器已关闭', context.frames)
            hits = context.find_text('查看原图', frame=viewer, mode='contains')
            return hits[0] if hits else None

        result = _wait_download_result(context, viewer.hwnd, probe_original, deadline=deadline)
        if isinstance(result, dict):
            context.click_box(viewer, _box(result))
            pressed = True
            result = _wait_download_result(context, viewer.hwnd, complete, deadline=deadline,
                                           settle=DOWNLOAD_COMMAND_SETTLE)
        if not result:
            raise SceneNotFound('原图未在时限内下载完成', context.frames)
    finally:
        with preserve_action_failure():
            if viewer is not None:
                context.windows.close(viewer.hwnd)
                context.wait_until(lambda ctx: all(item.hwnd != viewer.hwnd for item in ctx.frames),
                                   timeout=5, message='图片查看器未关闭')
        with preserve_action_failure():
            context.windows.restore_download_focus(frame.hwnd)
    return {'original_button_pressed': pressed, 'bubble_score': round(bubble.similarity, 1)}


@gui_entry
def scroll_to_latest(context: WeChatContext, *, max_steps: int = 60, timeout: float = 60.0) -> None:
    """Scroll the message list down until it stops moving (newest messages visible).

    Raises ``SceneNotFound`` when the list has not settled within ``max_steps`` /
    ``timeout`` seconds; callers then fail before any click.
    """
    previous = None
    deadline = time.monotonic() + timeout
    for _ in range(max_steps):
        if time.monotonic() > deadline:
            break
        panel = context.is_visible('聊天面板', update=True)
        if panel is None:
            raise SceneNotFound('聊天面板未打开', context.frames)
        x, y, w, h = context._shape_box(context.shape('聊天面板', '消息区'), panel.size)
        current = panel.image[y:y + h, x:x + w]
        if frames_still(previous, current):
            return
        previous = current.copy()
        # night14: one wheel event moves ~50px however large its delta (a chat parked
        # days up never reached the bottom in 60s); separate events add up (~1000px).
        scroll_messages(context, -120 * 3, events=LATEST_WHEEL_EVENTS)
    raise SceneNotFound(f'消息列表 {timeout:.0f}s / {max_steps} 步内未静止，未到底部', context.frames)


def _record_window(context: WeChatContext):
    return context.is_visible('聊天记录窗口', update=True)


@gui_entry
def close_record_window(context: WeChatContext) -> None:
    close_window(context, '聊天记录窗口')


class RecordOpenedWrong(SceneNotFound):
    """The chat-record window that opened is not the requested record; it was closed unread."""
    opened_wrong = True
    committed = False


def ellipsis_free(text: str) -> str:
    return forward_label(text).rstrip('.…')


def forward_label(text: str) -> str:
    """OCR omits decorative emoji in record titles and participant names."""
    return ''.join(ch for ch in norm_text(text)
                   if unicodedata.category(ch) not in {'So', 'Mn', 'Cf'})


def starts_like(text: str, prefix: str, *, min_ratio: float = 0.75) -> bool:
    """``text`` starts with ``prefix`` up to OCR slips (night14 read 考勤机器人 as 考勒机器人)."""
    text, prefix = compact(text), compact(prefix)
    if not prefix or text.startswith(prefix):
        return bool(prefix)
    return len(prefix) >= 3 and difflib.SequenceMatcher(None, text[:len(prefix)], prefix).ratio() >= min_ratio


def forward_cards(lines: list[dict], title: str, first: dict | None = None, *, max_card: int = 320,
                  column: int = 30) -> list[dict]:
    """Merged-forward cards titled ``title`` in OCR ``lines``: [{'title', 'footer', 'body'}].

    A card is the bubble's first line (prefix of ``title``; long titles end in
    an ellipsis) plus the 「聊天记录」 footer of the same bubble: below it within
    ``max_card`` px, left-aligned within ``column`` px, with no other title in
    between. Quote previews (``bubble=False``) never count. With the ``first``
    recorditem the card's first preview line must start with its speaker and,
    for a text item, continue with the item's first characters (night14: G/29
    has several 「群聊的聊天记录」 cards by 考勤机器人; the speaker alone opened the wrong one).
    """
    full = forward_label(title)
    def is_title(line):
        got = ellipsis_free(line['text'])
        return len(got) >= min(4, len(full)) and full.startswith(got) and line.get('bubble', True)
    footers = [l for l in lines if compact(l['text']) == '聊天记录' and l.get('bubble', True)]
    cards = []
    for head in filter(is_title, lines):
        below = sorted((l for l in footers if 0 < l['y'] - head['y'] <= max_card and abs(l['x'] - head['x']) <= column),
                       key=lambda l: l['y'])
        if not below:
            continue
        foot = below[0]
        body = sorted((l for l in lines if head['y'] < l['y'] < foot['y'] and abs(l['x'] - head['x']) <= column),
                      key=lambda l: (l['y'], l['x']))
        if any(is_title(l) for l in body):
            continue  # another card's title sits between: this footer belongs to that card
        if not card_preview_matches(body, first or {}):
            continue
        cards.append({'title': head, 'footer': foot, 'body': body})
    return cards


def card_preview_matches(body: list[dict], first: dict, *, key_chars: int = 8) -> bool:
    """The card preview ``body`` lines start with ``first``'s speaker (and its text, for datatype 1)."""
    speaker = forward_label(first.get('speaker') or '')
    if not speaker:
        return True
    if not (body and starts_like(forward_label(body[0]['text']), speaker)):
        return False
    key = compact(first.get('text') or '')[:key_chars] if first.get('datatype') == 1 else ''
    if not key:
        return True
    preview = forward_label(''.join(line['text'] for line in body[:2]))
    rest = re.split(r'[:：]', preview[len(speaker) - 1:], maxsplit=1)
    return len(rest) == 2 and starts_like(rest[1], key)


def unique_forward_card(lines: list[dict], title: str, first: dict | None = None) -> dict:
    cards = forward_cards(lines, title, first)
    if len(cards) != 1:
        cls = MessageNotVisible if not cards else SceneNotFound
        raise cls(f'合并转发卡片「{title}」在消息区命中 {len(cards)} 张，须恰好 1 张', [])
    return cards[0]


def record_problems(record_title: str, texts: list[str], title: str, first_time: str, first: dict | None) -> list[str]:
    """Reasons a record window (title, first-screen OCR texts in reading order) is not ``title`` starting with ``first``."""
    problems = []
    if forward_label(record_title) != forward_label(title):
        problems.append(f'窗口标题「{record_title}」≠「{title}」')
    texts = [compact(text) for text in texts]
    if first_time:
        source = first_time.strip()
        if source.upper().endswith((' AM', ' PM')):
            stamp = datetime.strptime(source.upper(), '%Y-%m-%d %I:%M %p')
        else:
            stamp = datetime.strptime(source[:16], '%Y-%m-%d %H:%M')
        day = f'{stamp.year}年{stamp.month}月{stamp.day}日'
        wanted = f'{day}{stamp:%H:%M}'
        period = '上午' if stamp.hour < 12 else '下午'
        localized = f'{day}{period}{stamp.hour % 12 or 12}:{stamp:%M}'
        if not any(wanted in text or localized in text for text in texts):
            problems.append(f'首条时间 {wanted} 不在窗口首屏')
    first = first or {}
    speaker = forward_label(first.get('speaker') or '')
    if speaker:
        at = next((i for i, text in enumerate(texts) if starts_like(forward_label(text), speaker)), None)
        key = compact(first.get('text') or '')[:6] if first.get('datatype') == 1 else ''
        if at is None:
            problems.append(f'首条发言人「{first["speaker"]}」不在窗口首屏')
        elif key and not any(key in text for text in texts[at:at + 4]):
            problems.append(f'首条内容「{key}」不在首条发言人之后')
    return problems


@gui_entry
def open_forward_record(context: WeChatContext, title: str, first_time: str, first: dict | None = None, *,
                        max_pages: int = 30):
    """Open the merged-forward record ``title`` whose first recorditem is ``first``; return its window frame.

    The card is located with :func:`locate_message` (bottom first, then measured
    pages upward) and must be the unique :func:`forward_cards` hit; only then is
    its title clicked, once. The window that opens must show ``title``, the
    first entry time and speaker, else it is closed unread and
    :class:`RecordOpenedWrong` (``opened_wrong``) is raised. night13 searched
    footers alone and opened another card.
    """
    close_record_window(context)
    panel, _box, card = locate_message(context, lambda lines: unique_forward_card(lines, title, first),
                                       attempts=2, max_pages=max_pages)
    head = card['title']
    context.click_box(panel, (head['x'], head['y'], head['w'], head['h']))
    try:
        record = context.wait_for('聊天记录窗口', timeout=6)[1]
    except SceneNotFound:
        close_record_window(context)  # a slow window may still open
        raise SceneNotFound(f'点击合并转发卡片「{title}」后没有打开聊天记录窗口', context.frames)
    box = context._shape_box(context.shape('聊天记录窗口', '记录区'), record.size)
    texts = [line['text'] for line in sorted(context.ocr(record, box), key=lambda l: (l['y'], l['x']))]
    problems = record_problems(record.title, texts, title, first_time, first)
    if problems:
        close_record_window(context)
        raise RecordOpenedWrong('打开的聊天记录与源消息不一致，已关闭未读：' + '；'.join(problems), context.frames)
    return record


@gui_entry
def open_nested_forward_record(context: WeChatContext, parent, title: str, first: dict):
    """Find the child card only inside its verified parent and open that window."""
    previous = None
    for _ in range(12):
        frames = context.observe()
        record = next((frame for frame in frames if frame.hwnd == parent.hwnd), None)
        if record is None:
            raise SceneNotFound('上一级聊天记录窗口已关闭', context.frames)
        box = context._shape_box(context.shape('聊天记录窗口', '记录区'), record.size)
        x, y, w, h = box
        current = record.image[y:y + h, x:x + w]
        if frames_still(previous, current):
            break
        previous = current.copy()
        try:
            card = unique_forward_card(context.ocr(record, box), title, first)
        except MessageNotVisible:
            context.windows.scroll(record.hwnd, x + w / 2, y + h / 2, -120 * SCROLL_NOTCHES)
            time.sleep(0.8)
            continue
        before = {frame.hwnd for frame in frames}
        head = card['title']
        context.click_box(record, (head['x'], head['y'], head['w'], head['h']))
        child = context.wait_until(
            lambda ctx: next((frame for frame in ctx.frames
                              if frame.hwnd not in before and frame.cls == record.cls), None),
            timeout=6, message=f'未打开内层聊天记录「{title}」')
        box = context._shape_box(context.shape('聊天记录窗口', '记录区'), child.size)
        lines = sorted(context.ocr(child, box), key=lambda line: (line['y'], line['x']))
        problems = record_problems(child.title, [line['text'] for line in lines], title,
                                   first.get('source_time', ''), first)
        if problems:
            context.windows.close(child.hwnd)
            raise RecordOpenedWrong('内层聊天记录核验失败：' + '；'.join(problems), context.frames)
        return child
    raise MessageNotVisible(f'上一级聊天记录内未找到「{title}」', context.frames)


def _file_line(lines: list[dict], file_name: str) -> dict | None:
    """Match a record file's exact wrapped name, then the existing one-line elision."""
    name = re.sub(r'\s+', '', file_name)
    wanted = name.casefold()
    for i, first in enumerate(lines):
        prefix = re.sub(r'\s+', '', first['text']).casefold()
        if prefix == wanted:
            return first
        if not prefix or not wanted.startswith(prefix) or i + 1 >= len(lines):
            continue
        second = lines[i + 1]
        if (first.get('page') != second.get('page') or
                abs(first['x'] - second['x']) > 12 or
                not -2 <= second['y'] - first['y'] - first['h'] <= 12):
            continue
        if prefix + re.sub(r'\s+', '', second['text']).casefold() != wanted:
            continue
        left, top = min(first['x'], second['x']), first['y']
        right = max(first['x'] + first['w'], second['x'] + second['w'])
        bottom = max(first['y'] + first['h'], second['y'] + second['h'])
        return {**first, 'x': left, 'y': top, 'w': right - left, 'h': bottom - top,
                'text': first['text'] + second['text'], 'source_line': first, 'line_count': 2}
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


@gui_entry
def download_record_files(context: WeChatContext, record, entries: list[dict], complete, *,
                          file_complete, timeout: float = 30.0) -> list[str]:
    """Trigger only files still missing at click time, identified by archive entry.

    ``file_complete(entry)`` reads the provider's current size/checksum-verified
    original. It is checked before OCR and again immediately before input:
    WeChat may auto-download a file while another entry is being handled.
    Wait per entry, not for the whole record (which may contain pending files).
    If the click opens a preview, return to this exact record window.
    Returns the names that were clicked; completion comes from archive readback.
    """
    clicked = []
    for entry in entries:
        if complete():
            break
        if file_complete(entry):
            continue
        file_name = entry['file_name']
        record = next((frame for frame in context.observe() if frame.hwnd == record.hwnd), None)
        if record is None:
            raise SceneNotFound('目标聊天记录窗口已关闭', context.frames)
        box = context._shape_box(context.shape('聊天记录窗口', '记录区'), record.size)
        line = _file_line(context.ocr(record, box), file_name)
        if line is None:
            continue
        context.windows.restore_download_focus(record.hwnd)
        if file_complete(entry):
            continue
        context.click_box(record, (line['x'], line['y'], line['w'], line['h']))
        clicked.append(file_name)
        _wait_download_result(context, record.hwnd, lambda: file_complete(entry),
                              deadline=time.monotonic() + timeout, settle=FILE_CARD_SETTLE)
    return clicked


class RecordMismatch(SceneNotFound):
    """The opened chat-record window does not show the archived entries in order."""


@gui_entry
def read_record_lines(context: WeChatContext, record, *, max_pages: int = 40, timeout: float = 120.0) -> list[dict]:
    """OCR the chat-record window from the top down, one wheel page at a time until it stops.

    Lines come in reading order; overlap between pages repeats lines, which the
    in-order matcher tolerates. Each line carries ``page`` (0 = opened view).
    """
    box = context._shape_box(context.shape('聊天记录窗口', '记录区'), record.size)
    x, y, w, h = box
    lines, previous = [], None
    deadline = time.monotonic() + timeout
    for page in range(max_pages):
        if time.monotonic() > deadline:
            raise SceneNotFound(f'聊天记录窗口 {timeout:.0f}s 内未读到底', context.frames)
        record = _record_window(context) or record
        current = record.image[y:y + h, x:x + w]
        if frames_still(previous, current):
            break
        previous = current.copy()
        lines += [{**line, 'page': page} for line in sorted(context.ocr(record, box), key=lambda l: (l['y'], l['x']))]
        context.windows.scroll(record.hwnd, x + w / 2, y + h / 2, -120 * SCROLL_NOTCHES)
        time.sleep(0.8)
    return lines


RECORD_MEDIA = {2: '图片', 4: '视频', 8: '文件'}


def match_record_entries(entries: list[dict], lines: list[dict]) -> list[dict]:
    """Check archived record ``entries`` (XML order) against the window's OCR ``lines`` in order.

    Text entries (datatype 1) must show their first characters, file entries
    their (possibly middle-elided) name; image/video entries have no text and
    are only checked by their speaker line. Raises :class:`RecordMismatch`
    listing every entry not found; otherwise returns one check per entry.
    """
    cursor, checks = 0, []
    for entry in entries:
        kind, speaker = entry.get('datatype'), compact(entry.get('speaker') or '')
        hit, line_count = None, 1
        if kind == 1 and compact(entry.get('text') or ''):
            text = compact(entry['text'])
            key = text[:8]
            for index in range(cursor, len(lines)):
                got = compact(lines[index]['text'])
                if key in got or (len(got) >= min(4, len(text)) and text.startswith(got)):
                    hit = index
                    break
        elif kind == 8 and entry.get('file_name'):
            line = _file_line(lines[cursor:], entry['file_name'])
            if line is not None:
                hit = lines.index(line.get('source_line', line), cursor)
                line_count = line.get('line_count', 1)
        elif speaker:
            hit = next((index for index in range(cursor, len(lines))
                        if starts_like(lines[index]['text'], speaker)), None)
        check = {'data_index': entry.get('data_index'), 'datatype': kind, 'speaker': entry.get('speaker'),
                 'expected': entry.get('file_name') or entry.get('text') or RECORD_MEDIA.get(kind, ''),
                 'matched': hit is not None, 'by': 'speaker' if kind not in (1, 8) else 'content'}
        if hit is not None:
            check['ocr'] = ''.join(row['text'] for row in lines[hit:hit + line_count])
            cursor = hit + line_count if kind in (1, 8) else hit
        checks.append(check)
    missing = [check for check in checks if not check['matched']]
    if missing:
        raise RecordMismatch('聊天记录窗口与消息 XML 不一致：' + '；'.join(
            f"#{c['data_index']} {c['speaker'] or ''}「{c['expected']}」未找到" for c in missing), [])
    return checks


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


def searched_target_rows(lines: list[dict], name: str) -> list[dict]:
    """Target rows after typing ``name`` into the forward search box: the topmost line is the box echo."""
    top = min((line['y'] for line in lines), default=0)
    return [line for line in forward_target_rows(lines, name) if line['y'] > top + 5]


def bubble_starts(lines: list[dict], key: str, text: str | None = None) -> list[dict]:
    """Lines whose text starts with ``key`` and sit on a bubble (drops quote previews).

    A quote preview under a reply (「发送者: key…」, which OCR may split at the colon)
    lies on the page background; :func:`mark_bubbles` flags it ``bubble=False``.
    With the full message ``text`` the line must also be the bubble's first line:
    its text is a prefix of ``text`` (or the whole text).
    """
    def first_line(line):
        got, full = norm_text(line['text']), norm_text(text)
        return full.startswith(got) or got.startswith(full)
    return [line for line in lines if compact(line['text']).startswith(compact(key)) and line.get('bubble', True)
            and (text is None or first_line(line))]


def mark_bubbles(image, lines: list[dict], *, tolerance: int = 2) -> list[dict]:
    """Set ``bubble`` on each OCR line: the padding just left of its text differs from the page background.

    Sent bubbles are green, received ones white (255) on a 250 grey page; quote
    previews and timestamps sit directly on the page. The page colour is the
    most common colour of an image column near the left edge.
    """
    height, width = image.shape[:2]
    column = image[:, min(3, width - 1)].reshape(-1, image.shape[2]).astype(int)
    colours, counts = np.unique(column, axis=0, return_counts=True)
    page = colours[counts.argmax()]
    for line in lines:
        x, y = int(line['x']) - 4, int(line['y'] + line['h'] / 2)
        if not (0 <= x < width and 0 <= y < height):
            continue
        patch = image[max(0, y - 2):y + 3, max(0, x - 1):x + 1].reshape(-1, image.shape[2]).astype(int)
        line['bubble'] = bool((np.abs(patch - page).max(axis=1) > tolerance).all())
    return lines


class MessageNotVisible(SceneNotFound):
    """0 hits: the message may not be painted yet (just sent / list not refreshed)."""


def unique_message_line(lines: list[dict], key: str) -> dict:
    found = [line for line in lines if compact(key) in compact(line['text'])]
    if len(found) != 1:
        cls = MessageNotVisible if not found else SceneNotFound
        raise cls(f'「{key}」在消息区命中 {len(found)} 处，须恰好 1 处', [])
    return found[0]


def _message_lines(context: WeChatContext, panel, box) -> list[dict]:
    """OCR lines of the message area (panel coordinates) with ``bubble`` flags."""
    lines = context.ocr(panel, box)
    image = getattr(panel, 'image', None)
    if image is None:
        return lines
    x, y, w, h = box
    marked = mark_bubbles(image[y:y + h, x:x + w], [{**l, 'x': l['x'] - x, 'y': l['y'] - y} for l in lines])
    return [{**l, **({'bubble': m['bubble']} if 'bubble' in m else {})} for l, m in zip(lines, marked)]


RECORD_SEARCH_ENTRY = '查找聊天内容'
RECORD_SEARCH_LOCATE = '定位到聊天位置'


def _record_search_frame(context: WeChatContext, chat_name: str, *, group_members: tuple[str, ...] = ()):
    """The chat's own 「"<name>"的聊天记录(N)」 history window, or None."""
    prefix = f'"{chat_name}"的聊天记录'
    def matches(title):
        if not group_members:
            return title.startswith(prefix)
        match = re.match(r'^"(.+)"的聊天记录', title)
        return match is not None and is_member_title(match[1], group_members)

    found = [frame for frame in context.observe() if not frame.main and matches(frame.title)]
    return found[0] if len(found) == 1 else None


def _info_panel_entry(context: WeChatContext):
    """The 「查找聊天内容」 row of the open chat-info side panel (main-window coordinates), or None."""
    frame = context.observe()[0]
    width, height = frame.size
    x = int(width * 0.55)
    found = [line for line in context.ocr(frame, (x, 0, width - x, height))
             if compact(line['text']) == RECORD_SEARCH_ENTRY]
    return found[0] if len(found) == 1 else None


def _info_panel_toggle(context: WeChatContext):
    """``(panel, (x, y))`` of the "..." chat-info button at the right end of the open chat's title row."""
    panel = context.is_visible('聊天面板', update=True)
    _, y, _, h = context._shape_box(context.shape('聊天面板', '聊天标题'), panel.size)
    return panel, (panel.size[0] - 30, y + h / 2)


GROUP_PANEL_FIELDS = {'群聊名称': 'name', '群公告': 'announcement', '备注': 'remark', '我在本群的昵称': 'my_nickname'}
GROUP_PANEL_SWITCHES = {'消息免打扰': 'muted', '置顶聊天': 'pinned', '保存到通讯录': 'saved_to_contacts',
                        '显示群成员昵称': 'show_nicknames'}
GROUP_PANEL_PLACEHOLDERS = {'群主未设置', '未设置', '群聊的备注仅自己可见'}


def switch_on(image: np.ndarray, x: float, y: float, *, half_w: int = 16, half_h: int = 8) -> bool | None:
    """State of a WeChat toggle centred at (x, y): green track = on, grey = off, neither = None."""
    patch = image[max(0, int(y) - half_h):int(y) + half_h, max(0, int(x) - half_w):int(x) + half_w, :3].astype(int)
    if patch.size == 0:
        return None
    b, g, r = patch[..., 0], patch[..., 1], patch[..., 2]
    green = float(((g > 150) & (g - r > 60) & (g - b > 30)).mean())
    grey = float(((abs(r - g) < 12) & (abs(g - b) < 12) & (r > 180) & (r < 245)).mean())
    return True if green > 0.25 else False if grey > 0.15 else None


def parse_group_panel(lines: list[dict], image: np.ndarray | None = None, *, switch_x: float | None = None,
                      row_slack: float = 12) -> dict:
    """Fields of the open group info side panel (main-window OCR lines, panel region).

    A field label (群聊名称/群公告/备注/我在本群的昵称) is followed by its value on
    the next line; placeholders (群主未设置, 群聊的备注仅自己可见) read as ''.
    Switch rows are read from ``image`` at ``switch_x`` on the label's row,
    never clicked. Member names are the avatar captions above 群聊名称.
    """
    rows = sorted(lines, key=lambda line: (line['y'], line['x']))
    labels = {compact(line['text']): line for line in rows}
    result: dict = {}
    for label, key in GROUP_PANEL_FIELDS.items():
        head = labels.get(label)
        if head is None:
            continue
        below = [line for line in rows if 10 < line['y'] - head['y'] < 40 and abs(line['x'] - head['x']) < 30]
        value = below[0]['text'].strip() if below else ''
        result[key] = '' if value in GROUP_PANEL_PLACEHOLDERS else value
    name_label = labels.get('群聊名称')
    if name_label is not None:
        result['member_captions'] = [line['text'].strip() for line in rows
                                     if name_label['y'] - 70 < line['y'] < name_label['y'] - 20
                                     and line['x'] >= name_label['x'] - 10  # chat bubbles left of the panel
                                     and compact(line['text']) != '添加']
    for label, key in GROUP_PANEL_SWITCHES.items():
        head = labels.get(label)
        if head is not None and image is not None and switch_x is not None:
            result[key] = switch_on(image, switch_x, head['y'] + head['h'] / 2)
    return result


@gui_entry
def read_group_panel(context: WeChatContext, chat_name: str, *, timeout: float = 6.0, settle: float = 1.2) -> dict:
    """Open ``chat_name``'s 「…」 group info panel, read it, close it again.

    Returns 群聊名称, 群公告 preview, 备注, 我在本群的昵称, the member count from
    the title 「name (N)」, avatar captions and the 消息免打扰 / 置顶聊天 /
    保存到通讯录 / 显示群成员昵称 switches by colour (green = on). Read-only:
    the only clicks are the chat row and the 「…」 button twice; no switch, field
    or member is touched. Compare with ``wechat_session_states``.
    """
    open_chat(context, chat_name, timeout=timeout)
    panel, toggle = _info_panel_toggle(context)
    box = context._shape_box(context.shape('聊天面板', '聊天标题'), panel.size)
    title = ''.join(line['text'] for line in sorted(context.ocr(panel, box), key=lambda line: line['x']))
    opened = False
    try:
        if _info_panel_entry(context) is None:
            context.windows.click(panel.hwnd, *toggle)
            opened = True
        context.wait_until(_info_panel_entry, timeout=timeout, message=f'「{chat_name}」的群信息面板未打开')
        time.sleep(settle)
        _check_safe(context)
        frame = context.observe()[0]
        width, height = frame.size
        left = int(width * 0.55)
        lines = context.ocr(frame, (left, 0, width - left, height))
        result = parse_group_panel(lines, frame.image, switch_x=width - 38)
    finally:
        with preserve_action_failure():
            if opened and _info_panel_entry(context) is not None:
                context.windows.click(panel.hwnd, *toggle)
                time.sleep(settle / 2)
    return {'chat': chat_name, 'member_count': title_count(title, chat_name), **result}


GRID_SKIP = {'添加', '移出', '查看更多', '收起', '搜索群成员'}


def member_lines(lines: list[dict], *, left: float, top: float, bottom: float, offset: float = 0) -> list[dict]:
    """Grid OCR lines of one frame with ``y`` moved to content coordinates (frame y + scroll ``offset``)."""
    return [{**line, 'y': line['y'] + offset} for line in lines if line['x'] >= left and top < line['y'] < bottom
            and compact(line['text']) not in GRID_SKIP and line['text'].strip()]


def _clusters(values, tol: float) -> list[list[float]]:
    groups: list[list[float]] = []
    for value in sorted(values):
        if groups and value - groups[-1][-1] <= tol:
            groups[-1].append(value)
        else:
            groups.append([value])
    return groups


def member_cells(lines: list[dict], *, row_tol: float = 0.2) -> dict[tuple[int, int], str]:
    """``{(row, col): caption}`` of the member grid from content-coordinate captions of all frames.

    d12: merging caption sequences across pages overcounted (OCR truncates a long
    name differently per frame). Here each caption gets an absolute cell:
    columns are the caption centres shared by many lines, the row pitch the
    median step between rows holding >= 3 captions. Lines off the caption
    baseline (text inside an avatar picture) are dropped; one OCR line spanning
    two captions fills every column it covers. The same cell read on several
    frames counts once.
    """
    if not lines:
        return {}
    centres = [line['x'] + line['w'] / 2 for line in lines]
    cols = [float(np.median(g)) for g in _clusters(centres, 6) if len(g) >= max(3, 0.05 * len(centres))]
    strong = [float(np.median(g)) for g in _clusters([line['y'] for line in lines], 6) if len(g) >= 3]
    steps = np.diff(strong)
    steps = steps[steps > 20]
    if not cols or not len(steps):
        return {}
    pitch, y0 = float(np.median(steps)), strong[0]
    cells: dict[tuple[int, int], str] = {}
    for line in lines:
        k = (line['y'] - y0) / pitch
        if abs(k - round(k)) > row_tol:
            continue
        covered = [i for i, x in enumerate(cols) if line['x'] - 6 <= x <= line['x'] + line['w'] + 6]
        for i in covered or [int(np.argmin([abs(line['x'] + line['w'] / 2 - x) for x in cols]))]:
            cells.setdefault((round(k), i), line['text'].strip())
    return cells


def _member_search(context: WeChatContext):
    """The 「搜索群成员」 box of the open group panel (stays on top while 查找聊天内容 scrolls away), or None."""
    frame = context.observe()[0]
    width, height = frame.size
    x = int(width * 0.55)
    found = [line for line in context.ocr(frame, (x, 0, width - x, height // 3)) if compact(line['text']) == '搜索群成员']
    return found[0] if len(found) == 1 else None


@gui_entry
def read_group_members(context: WeChatContext, chat_name: str, max_pages: int = 20, *, timeout: float = 6.0,
                       settle: float = 0.8, screenshots: Path | None = None) -> dict:
    """Open the group info panel, expand 「查看更多」 and wheel through the member grid.

    Returns ``{chat, member_count, count, captions, pages, complete}``:
    ``member_count`` is the title's 「(N)」, ``count`` the grid cells holding a
    caption (``member_cells``; each frame placed by its measured pixel shift),
    ``captions`` those captions in grid order (OCR, long names truncated with
    「...」), ``complete`` True once the grid reached 群聊名称 below it. Read-only: the clicks are the chat row, the 「…」
    button and 「查看更多」; nothing in the grid (avatars, 添加/移出) is clicked.
    The panel is closed again on any outcome.
    """
    open_chat(context, chat_name, timeout=timeout)
    panel, toggle = _info_panel_toggle(context)
    box = context._shape_box(context.shape('聊天面板', '聊天标题'), panel.size)
    title = ''.join(line['text'] for line in sorted(context.ocr(panel, box), key=lambda line: line['x']))
    grid: list[dict] = []
    complete, pages, offset = False, 0, 0
    try:
        if _member_search(context) is None:
            context.windows.click(panel.hwnd, *toggle)
        context.wait_until(_member_search, timeout=timeout, message=f'「{chat_name}」的群信息面板未打开')
        time.sleep(settle)
        _check_safe(context)
        frame = context.observe()[0]
        width, height = frame.size
        lines = context.ocr(frame, (int(width * 0.55), 0, width - int(width * 0.55), height))
        search = [line for line in lines if compact(line['text']) == '搜索群成员']
        more = [line for line in lines if compact(line['text']) == '查看更多']
        if len(search) != 1:
            raise SceneNotFound('群信息面板没有唯一的「搜索群成员」', context.frames)
        left, top = search[0]['x'] - 40, search[0]['y'] + 20
        if len(more) == 1:
            context.click_box(frame, _box(more[0]))
            time.sleep(settle * 2)
        previous, strip = None, None
        for pages in range(1, max_pages + 1):
            frame = context.observe()[0]
            if screenshots is not None:
                screenshots.mkdir(parents=True, exist_ok=True)
                cv2.imencode('.png', frame.image)[1].tofile(str(screenshots / f'members{pages:02d}.png'))
            _check_safe(context)
            lines = context.ocr(frame, (int(left), 0, width - int(left), height))
            ends = [line for line in lines if compact(line['text']) in ('收起', '群聊名称')]
            bottom = min(line['y'] for line in ends) - 5 if ends else height - 30
            if strip is None:  # between the sticky 搜索群成员 header and 收起 footer
                strip = (int(left), int(top), int(width - left), int(bottom - top))
            x, y, w, h = strip
            if previous is not None:
                shift = content_shift(previous[y:y + h, x:x + w], frame.image[y:y + h, x:x + w], -1)
                if shift is None:
                    break  # moved more than measurable: the count would be a guess
                if shift == 0:
                    break  # stopped moving before 群聊名称 showed up
                offset += shift
            grid += member_lines(lines, left=left, top=top, bottom=bottom, offset=offset)
            # 「收起」 is a sticky footer of the expanded grid; only 群聊名称 marks its real end.
            if any(compact(line['text']) == '群聊名称' for line in ends):
                complete = True
                break
            previous = frame.image
            for _ in range(5):
                context.windows.scroll(frame.hwnd, (left + width) / 2, height * 0.6, -120)
                time.sleep(0.15)
            time.sleep(settle)
    finally:
        with preserve_action_failure():
            if _member_search(context) is not None:
                context.windows.click(panel.hwnd, *toggle)
                time.sleep(settle / 2)
    cells = member_cells(grid)
    return {'chat': chat_name, 'member_count': title_count(title, chat_name), 'count': len(cells),
            'captions': [cells[key] for key in sorted(cells)], 'pages': pages, 'complete': complete}


RECORD_TIME = re.compile(r'\d{1,2}:\d{2}$')


def record_search_hits(lines: list[dict], keyword: str, *, list_top: float = 135) -> list[dict]:
    """History-window result rows containing ``keyword``: below ``list_top`` (search box and
    filter tabs) and right under a sender row ending in a time (「星期五18:05」).

    d7: with no real result the window still echoes the keyword in a
    non-message row; that row has no time above it and is never a hit.
    """
    times = [line for line in lines if RECORD_TIME.search(compact(line['text']))]
    return [line for line in lines if line['y'] > list_top and compact(keyword) in compact(line['text'])
            and any(5 <= line['y'] - stamp['y'] <= 40 for stamp in times)]


def _close_frame(context: WeChatContext, frame) -> None:
    if frame is not None and any(item.hwnd == frame.hwnd for item in context.observe()[1:]):
        context.windows.close(frame.hwnd)
        context.wait_until(lambda ctx: all(item.hwnd != frame.hwnd for item in ctx.observe()[1:]),
                           timeout=5.0, message='聊天记录窗口未关闭')


def _visible_message(context: WeChatContext, keyword: str):
    panel = context.is_visible('聊天面板', update=True)
    if panel is None:
        return None
    box = context._shape_box(context.shape('聊天面板', '消息区'), panel.size)
    # d7: a reply's quote preview under it repeats the text but sits outside any bubble.
    lines = [line for line in _message_lines(context, panel, box) if line.get('bubble') is not False]
    try:
        return unique_message_line(lines, keyword)
    except SceneNotFound:
        return None


@gui_entry
def jump_to_message(context: WeChatContext, chat_name: str, keyword: str, *, timeout: float = 8.0,
                    pause: float = 0.8, group_members: tuple[str, ...] = ()) -> dict:
    """Scroll the main chat to the one message containing ``keyword`` via WeChat's history search.

    d7 (WeChat 4.x): Ctrl+F is *not* in-chat search, it focuses the global
    search box. The path is title-bar 「…」 → chat-info side panel →
    「查找聊天内容」 → a separate 「"<name>"的聊天记录(N)」 window (search box,
    filter tabs, result list) → type ``keyword`` → exactly one result row, at the
    same place in two captures ``pause`` apart → right-click it → 「定位到聊天位置」,
    the only menu item ever clicked (删除/转发 sit next to it). Success is the
    keyword OCR'd exactly once in the main chat's message area. 0 or several
    results, or no readback, raise ``MessageNotVisible`` after closing the
    history window (the typed keyword goes with it) and the side panel.
    """
    options = {'group_members': group_members} if group_members else {}
    open_chat(context, chat_name, timeout=timeout, **options)

    def history_frame(ctx):
        return _record_search_frame(ctx, chat_name, **options)

    panel, toggle = _info_panel_toggle(context)
    record = None

    def close_panel():
        if _info_panel_entry(context) is not None:
            context.windows.click(panel.hwnd, *toggle)
            time.sleep(pause)

    def stable_hit(ctx):
        first = history_frame(ctx)
        hits = record_search_hits(ctx.ocr(first), keyword) if first is not None else []
        if len(hits) != 1:
            return None
        time.sleep(pause)
        second = history_frame(ctx)
        again = record_search_hits(ctx.ocr(second), keyword) if second is not None else []
        return (second, again[0]) if len(again) == 1 and abs(again[0]['y'] - hits[0]['y']) <= 2 else None

    try:
        entry = _info_panel_entry(context)
        if entry is None:
            context.windows.click(panel.hwnd, *toggle)
            entry = context.wait_until(_info_panel_entry, timeout=timeout,
                                       message=f'聊天信息面板中没有「{RECORD_SEARCH_ENTRY}」')
        context.click_box(context.main_frame, _box(entry))
        record = context.wait_until(lambda ctx: history_frame(ctx), timeout=timeout,
                                    message=f'「{chat_name}」的聊天记录窗口未打开')
        def search_box(ctx):
            frame = history_frame(ctx)
            found = [line for line in ctx.ocr(frame) if line['y'] < 90
                     and compact(line['text']).lstrip('Qq') == '搜索'] if frame is not None else []
            return (frame, found[0]) if len(found) == 1 else None
        record, box = context.wait_until(search_box, timeout=timeout, message='聊天记录窗口没有唯一的搜索框')
        context.click_box(record, _box(box))
        context.windows.type_text(record.hwnd, keyword)
        try:
            record, hit = context.wait_until(stable_hit, timeout=timeout)
        except SceneNotFound:
            shown = history_frame(context)
            count = len(record_search_hits(context.ocr(shown), keyword)) if shown is not None else 0
            raise MessageNotVisible(f'聊天记录搜索「{keyword}」命中 {count} 条，须恰好 1 条', context.frames) from None
        context.windows.click(record.hwnd, hit['x'] + min(20, hit['w'] / 2), hit['y'] + hit['h'] / 2, button='right')
        menu = _wait_popup(context, lambda frame: frame.cls.endswith('ToolSaveBits') and any(
            compact(line['text']) == RECORD_SEARCH_LOCATE for line in context.ocr(frame)), timeout=timeout)
        if menu is None:
            raise SceneNotFound(f'结果右键菜单没有「{RECORD_SEARCH_LOCATE}」', context.frames)
        item = [line for line in context.ocr(menu) if compact(line['text']) == RECORD_SEARCH_LOCATE]
        context.click_box(menu, _box(item[0]))
        time.sleep(pause)
    except Exception:
        close_popups(context)
        _close_frame(context, record)
        close_panel()
        raise
    _close_frame(context, history_frame(context))
    close_panel()
    try:
        line = context.wait_until(lambda ctx: _visible_message(ctx, keyword), timeout=timeout)
    except SceneNotFound:
        raise MessageNotVisible(f'定位后主聊天可视区没有唯一的「{keyword}」', context.frames) from None
    return {'chat': chat_name, 'keyword': keyword, 'line': line}


def locate_latest(context: WeChatContext, locate, *, attempts: int = 5, wait: float = 1.0):
    """(panel, box, locate(lines)) at the bottom of the chat; waits for a just-sent message to be painted.

    Only a 0-hit (``MessageNotVisible``) is retried: scroll to the bottom again and
    re-OCR, at most ``attempts`` times. Ambiguous hits fail at once.
    """
    for attempt in range(attempts):
        scroll_to_latest(context)
        panel = context.is_visible('聊天面板', update=True)
        box = context._shape_box(context.shape('聊天面板', '消息区'), panel.size)
        try:
            return panel, box, locate(_message_lines(context, panel, box))
        except MessageNotVisible:
            if attempt == attempts - 1:
                raise
            time.sleep(wait)


def locate_message(context: WeChatContext, locate, *, attempts: int = 5, max_pages: int = 15,
                   timeout: float = 180.0, jump: tuple[str, str] | None = None,
                   group_members: tuple[str, ...] = ()):
    """Like :func:`locate_latest`, but a message not on the bottom screen is searched upward.

    After the bottom attempts find 0 hits, the list is wheeled up one page at a
    time (at most ``max_pages``) with a fresh OCR per page; the first page where
    ``locate`` succeeds wins. Ambiguous hits fail at once. When the list stops
    moving or the page budget runs out, ``jump=(chat_name, keyword)`` falls back
    to :func:`jump_to_message` and runs ``locate`` once where it lands; without
    it (or when that fails) the view is scrolled back to the bottom and
    ``MessageNotVisible`` is raised. Only the jump fallback clicks anything.

    night6 hit a quote preview under a reply on a scrolled page and forwarded the
    reply; callers locate with :func:`bubble_starts` (full text) and the
    「微信发送给」 preview is checked against the full text.
    """
    try:
        return locate_latest(context, locate, attempts=attempts)
    except MessageNotVisible:
        pass
    try:
        previous = None
        deadline = time.monotonic() + timeout
        for _ in range(max_pages):
            if time.monotonic() > deadline:
                break
            panel, _ = scroll_page(context)
            box = context._shape_box(context.shape('聊天面板', '消息区'), panel.size)
            x, y, w, h = box
            current = panel.image[y:y + h, x:x + w]
            if frames_still(previous, current):
                break  # reached the oldest loaded message
            previous = current.copy()
            try:
                return panel, box, locate(_message_lines(context, panel, box))
            except MessageNotVisible:
                continue
    except Exception:
        scroll_to_latest(context)
        raise
    if jump is not None:
        # d7: older than the page budget; WeChat's own history search scrolls the chat there.
        try:
            jump_to_message(context, *jump, **({'group_members': group_members} if group_members else {}))
            panel = context.is_visible('聊天面板', update=True)
            box = context._shape_box(context.shape('聊天面板', '消息区'), panel.size)
            return panel, box, locate(_message_lines(context, panel, box))
        except Exception:
            scroll_to_latest(context)
            raise
    scroll_to_latest(context)
    raise MessageNotVisible(f'上滚 {max_pages} 屏内没有找到目标消息', context.frames)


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


FORWARD_MODES = ('合并转发', '逐条转发')


@gui_entry
def forward_merged(context: WeChatContext, chat_name: str, picks: list, target_name: str, *,
                   mode: str = '合并转发', comment: str | None = None, reset_chat: str = '文件传输助手',
                   timeout: float = 6.0) -> dict:
    """Multi-select the messages matching each of ``picks`` and forward them via bottom-bar ``mode``.

    A pick is a text key (unique bubble line containing it), ``{'file': name}``
    (unique file card, :func:`file_card_line`) or ``{'image': thumbnail,
    'original': original}`` (bubble matched like :func:`find_image_bubble`). All
    picks must be on the bottom screen. ``comment`` is typed into the 留言 box
    (:func:`fill_forward_comment`) and arrives as a separate text after them.

    ``mode`` 合并转发 sends one chat-record card (preview 「聊天记录」); 逐条转发 sends
    each message on its own (preview 「逐条转发」 or the first pick).

    Every pick must hit exactly one OCR line in the visible message area. The
    exception attribute / result key ``committed`` is False before 发送 was
    clicked and True after. On any outcome the dialog is cancelled, multi-select
    is left with ✕ and the chat view is reset by switching to ``reset_chat`` and
    back. Delivery is proven by the caller's archive readback (app_type 19).
    """
    keys = [pick_key(pick) for pick in picks or []]
    if not keys or len(set(keys)) != len(keys):
        raise ValueError('picks 须为非空且互不相同的消息')
    if mode not in FORWARD_MODES:
        raise ValueError(f'mode 须为 {FORWARD_MODES}')
    send = SendOnce()
    try:
        open_chat(context, chat_name, timeout=timeout)
        panel, box, hits = locate_latest(context, lambda lines: [pick_line(context, lines, pick) for pick in picks])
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
        bar = _bottom_bar(context, box)
        if mode not in bar:
            raise SceneNotFound(f'底栏没有「{mode}」', context.frames)
        context.click_box(context.observe()[0], _box(bar[mode]))
        texts = [pick if isinstance(pick, str) else Path(pick['file']).stem[:PREVIEW_PREFIX_CHARS]
                 for pick in picks if isinstance(pick, str) or 'file' in pick]
        oldest = min(zip(hits, picks), key=lambda pair: pair[0]['y'])[1]  # 逐条转发 previews the oldest pick
        preview = '聊天记录' if mode == '合并转发' else ('逐条转发', *texts)
        image = oldest.get('original') if mode == '逐条转发' and isinstance(oldest, dict) else None
        send_in_forward_dialog(context, target_name, send, preview_key=preview, expect_image=image, comment=comment,
                               timeout=timeout)
        return {'transport': 'wechat-vision', 'committed': True, 'chat_name': chat_name, 'mode': mode,
                'target_name': target_name, 'picks': [hit['text'] for hit in hits]}
    except Exception as exc:
        exc.committed = send.clicked
        raise
    finally:
        _restore_after_forward(context, chat_name, reset_chat)


def pick_key(pick) -> str:
    """Hashable identity of a :func:`forward_merged` pick (text / file / image)."""
    if isinstance(pick, str) and pick:
        return 'text:' + pick
    if isinstance(pick, dict) and pick.get('file'):
        return 'file:' + pick['file']
    if isinstance(pick, dict) and isinstance(pick.get('image'), np.ndarray):
        return 'image:' + hashlib.md5(np.ascontiguousarray(pick['image']).tobytes()).hexdigest()
    raise ValueError('pick 须为文字、{"file": 名称} 或 {"image": 缩略图}')


def pick_line(context: WeChatContext, lines: list[dict], pick) -> dict:
    """Hit (panel coordinates) of one pick on the current message screen; 0 hits raise ``MessageNotVisible``."""
    if isinstance(pick, str):
        return unique_message_line([l for l in lines if l.get('bubble', True)], pick)  # skip quote previews
    if 'file' in pick:
        return file_card_line(lines, pick['file'])
    panel = context.is_visible('聊天面板')
    region = context._shape_box(context.shape('聊天面板', '消息区'), panel.size)
    found = scan_scaled(pick['image'], panel.image, region, min_score=0.85)
    if found is None:
        raise MessageNotVisible('消息区没有与缩略图一致的图片', [])
    x, y, w, h = found.box  # the selection circle is level with the bubble centre, not its top
    return {'x': x, 'y': y + h / 2 - 15, 'w': w, 'h': 30, 'text': f'image {found.similarity:.0f}'}


def compact(text: str) -> str:
    """OCR spacing is unreliable: compare text with all whitespace removed."""
    return re.sub(r'\s+', '', text or '')


def send_in_forward_dialog(context: WeChatContext, target_name: str, send: 'SendOnce', *, preview_key: str | None,
                           expect_text: str | None = None, expect_image: np.ndarray | None = None,
                           comment: str | None = None, timeout: float = 6.0) -> None:
    """In 「微信发送给」: pick the unique ``target_name`` row, prove it is the only target, press 发送 once.

    With ``expect_image`` (source original, BGR) the right column must show it
    (:func:`forward_image_similarity` >= ``FORWARD_IMAGE_MIN``); ``preview_key`` None
    bounds the chosen targets by the 留言 box instead of a preview text; with both,
    the image is only checked when no ``preview_key`` text is shown. ``comment``
    is filled in by :func:`fill_forward_comment` before 发送.
    """
    dialog = _wait_popup(context, lambda f: f.title == FORWARD_WINDOW, timeout)
    if dialog is None:
        raise SceneNotFound('没有出现「微信发送给」窗口', context.frames)
    width = dialog.size[0]
    left = lambda frame: [l for l in context.ocr(frame) if l['x'] < width * 0.45]
    rows = forward_target_rows(left(dialog), target_name)
    if not rows:  # not among recent chats: type into the focused search box
        context.windows.type_text(dialog.hwnd, target_name)
        time.sleep(1.2)
        dialog = _wait_popup(context, lambda f: f.title == FORWARD_WINDOW, timeout)
        if dialog is None:
            raise SceneNotFound('搜索转发目标后「微信发送给」窗口消失', context.frames)
        rows = searched_target_rows(left(dialog), target_name)
    if len(rows) != 1:
        raise SceneNotFound(f'转发目标「{target_name}」在列表中命中 {len(rows)} 处，须恰好 1 处', context.frames)
    context.click_box(dialog, _box(rows[0]))
    time.sleep(0.6)
    dialog = _wait_popup(context, lambda f: f.title == FORWARD_WINDOW, timeout)
    if dialog is None:
        raise SceneNotFound('选择目标后「微信发送给」窗口消失', context.frames)
    right = [l for l in context.ocr(dialog) if l['x'] >= width * 0.45]
    if expect_image is not None and not has_preview_text(right, preview_key):
        split = int(width * 0.45)
        score, top = forward_image_similarity(dialog.image, (split, 0, width - split, dialog.size[1]), expect_image)
        if score < FORWARD_IMAGE_MIN:
            raise SceneNotFound(f'转发预览图与源图片不一致（相似度 {score:.0f}%）', context.frames)
        preview_key = top
    verify_forward_selection(right, target_name, preview_key=preview_key, expect_text=expect_text)
    if comment is not None:
        dialog, right = fill_forward_comment(context, dialog, right, comment, timeout=timeout)
    button = [l for l in right if compact(l['text']) == '发送']
    if len(button) != 1:
        raise SceneNotFound('转发窗口「发送」按钮不唯一', context.frames)
    send(lambda: context.click_box(dialog, _box(button[0])))
    context.wait_until(lambda ctx: _wait_popup(ctx, lambda f: f.title == FORWARD_WINDOW, 0) is None,
                       timeout=timeout, message='点「发送」后转发窗口未关闭')


FORWARD_IMAGE_MIN = 70.0
COMMENT_HINT = '留言'


def has_preview_text(right_lines: list[dict], preview_key) -> bool:
    """Some right-column line below 「发送给」 contains one of ``preview_key`` (str or tuple; None: no)."""
    if not isinstance(preview_key, (str, tuple)):
        return False
    keys = [compact(k) for k in ((preview_key,) if isinstance(preview_key, str) else preview_key) if compact(k)]
    header = next((l for l in right_lines if compact(l['text']).startswith('发送给')), None)
    return bool(header) and any(l['y'] > header['y'] and any(k in compact(l['text']) for k in keys) for l in right_lines)


def comment_shown(right_lines: list[dict], comment: str) -> bool:
    """The typed 留言 is visible as one line (OCR spacing / full-width punctuation folded)."""
    fold = lambda text: norm_text(text).replace('【', '[').replace('】', ']')
    return any(fold(l['text']) == fold(comment) for l in right_lines)


def fill_forward_comment(context: WeChatContext, dialog, right: list[dict], comment: str, *, timeout: float = 6.0):
    """Click the unique 留言 placeholder of 「微信发送给」, type ``comment`` and prove it by OCR.

    Returns the fresh (dialog, right-column lines); raises ``SceneNotFound``
    (nothing sent) when the box is not unique or the text did not appear.
    """
    if not comment.strip() or '\n' in comment:
        raise ValueError('留言须为非空单行文本')
    boxes = [l for l in right if COMMENT_HINT in compact(l['text'])]
    if len(boxes) != 1:
        raise SceneNotFound(f'转发窗口「留言」输入框命中 {len(boxes)} 处，须恰好 1 处', context.frames)
    context.click_box(dialog, _box(boxes[0]))
    time.sleep(0.4)
    context.windows.type_text(dialog.hwnd, comment)
    width = dialog.size[0]
    end = time.monotonic() + timeout
    while True:
        time.sleep(0.5)
        dialog = _wait_popup(context, lambda f: f.title == FORWARD_WINDOW, 0)
        if dialog is None:
            raise SceneNotFound('填写留言后「微信发送给」窗口消失', context.frames)
        right = [l for l in context.ocr(dialog) if l['x'] >= width * 0.45]
        if comment_shown(right, comment) and not any(COMMENT_HINT in compact(l['text']) for l in right):
            return dialog, right
        if time.monotonic() >= end:
            raise SceneNotFound(f'留言框 OCR 未见「{comment}」：{[l["text"] for l in right]}', context.frames)


def forward_image_similarity(image: np.ndarray, region: tuple, source: np.ndarray) -> tuple[float, float]:
    """(similarity %, top y) of the image preview inside ``region`` of the 「微信发送给」 window vs ``source``.

    Text drawn inside the image is OCR'd too; the top y bounds the chosen targets above it.
    """
    found = scan_scaled(source, image, region, scales=np.linspace(60 / source.shape[1], 420 / source.shape[1], 37),
                        min_score=0.6)
    if found is None:
        return 0.0, 0.0
    return preview_template_score(source, image, region, min_score=0.6), float(found.box[1])


@gui_entry
def download_file(context: WeChatContext, chat_name: str, file_name: str, complete, *, timeout: float = 60,
                  group_members: tuple[str, ...] = ()) -> dict:
    """Download via the explicit 下载 menu, never by opening a file card.

    History search must identify one result for the full filename. Existing
    files are skipped at action time; success is supplied by archive identity
    verification through ``complete``, rather than by the click itself.
    """
    if not file_name.strip() or '\n' in file_name or '\r' in file_name:
        raise ValueError('文件名须为非空单行文本')
    deadline = time.monotonic() + timeout

    def remaining():
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise SceneNotFound('普通文件下载超时', context.frames)
        return seconds

    if complete():
        return {'already_downloaded': True}
    try:
        # Newest files are already on the current screen. Search their chat
        # first, then let locate_message scroll older history and only use the
        # history index as a final fallback. Forcing history search first
        # incorrectly rejects recent files while WeChat's index is unavailable.
        panel, _, hit = locate_message(
            context,
            lambda lines: file_card_line(lines, file_name),
            timeout=min(8, remaining()),
            jump=(chat_name, file_name),
            **({'group_members': group_members} if group_members else {}),
        )
        if complete():
            return {'already_downloaded': True}
        context.windows.click(panel.hwnd, hit['x'] + hit['w'] / 2, hit['y'] + hit['h'] / 2, button='right')
        menu = _wait_popup(context, lambda frame: any(compact(line['text']) == '下载'
                           for line in context.ocr(frame)), timeout=min(4, remaining()))
        if menu is None:
            raise SceneNotFound('文件菜单没有明确的「下载」入口', context.frames)
        choices = [line for line in context.ocr(menu) if compact(line['text']) == '下载']
        if len(choices) != 1:
            raise SceneNotFound('文件菜单「下载」入口不唯一', context.frames)
        if not complete():
            context.click_box(menu, _box(choices[0]))
            if not _wait_download_result(context, panel.hwnd, complete, deadline=deadline,
                                         settle=DOWNLOAD_COMMAND_SETTLE):
                raise SceneNotFound('普通文件未在时限内下载完成', context.frames)
        return {'already_downloaded': False}
    finally:
        with preserve_action_failure():
            close_popups(context)


def _file_card_text_matches(text: str, file_name: str) -> bool:
    """Match OCR text, including one long filename split across card lines.

    WeChat wraps the title above its metadata. OCR may also compress a middle
    segment into a run of dots. Require the visible prefix and suffix, so a
    different file sharing only a short prefix is not selected.
    """
    wanted = _name_key(file_name)
    seen = _name_key(text)
    if seen == wanted:
        return True
    ellipsis = re.search(r'(?:\.{3,}|…)+', text)
    if not ellipsis:
        return False
    prefix = _name_key(text[:ellipsis.start()])
    suffix = _name_key(text[ellipsis.end():])
    return len(prefix) >= 12 and wanted.startswith(prefix) and (not suffix or wanted.endswith(suffix))


def file_card_line(lines: list[dict], file_name: str) -> dict:
    """The unique file-card target for ``file_name``.

    A long title is commonly wrapped into two adjacent OCR lines; return their
    union so the caller right-clicks the card rather than only one title line.
    A title elided with dots is accepted only when the visible prefix is long
    enough and its final filename suffix also matches. 0 hits raise
    ``MessageNotVisible`` so :func:`locate_message` keeps scrolling up.
    """
    ordered = sorted(lines, key=lambda line: (line['y'], line['x']))
    found = []
    for start, first in enumerate(ordered):
        first_key = _name_key(re.sub(r'(\.{3}|…)+$', '', first['text'].strip()))
        if first_key and not _name_key(file_name).startswith(first_key):
            continue
        # A complete one-line title is already a candidate. Adjacent metadata
        # (e.g. 13B) must not append to it and make the real file disappear.
        if _file_card_text_matches(first['text'], file_name):
            found.append(first)
            continue
        selected = [first]
        for line in ordered[start + 1:start + 4]:
            previous = selected[-1]
            same_card = (abs((line['x'] + line['w'] / 2) - (previous['x'] + previous['w'] / 2)) <= 24
                         and -2 <= line['y'] - (previous['y'] + previous['h']) <= 24)
            if previous.get('bubble') is not None and line.get('bubble') is not None:
                same_card = same_card and previous['bubble'] == line['bubble']
            if not same_card:
                break
            selected.append(line)
            combined = '\n'.join(item['text'].strip() for item in selected)
            if _file_card_text_matches(combined, file_name):
                left = min(item['x'] for item in selected)
                top = min(item['y'] for item in selected)
                right = max(item['x'] + item['w'] for item in selected)
                bottom = max(item['y'] + item['h'] for item in selected)
                found.append({**first, 'x': left, 'y': top, 'w': right - left, 'h': bottom - top,
                              'text': combined})
                break
        else:
            if _file_card_text_matches(first['text'], file_name):
                found.append(first)
    unique = []
    for item in found:
        if not any(abs(item['x'] - other['x']) <= 2 and abs(item['y'] - other['y']) <= 2 for other in unique):
            unique.append(item)
    if len(unique) != 1:
        cls = MessageNotVisible if not unique else SceneNotFound
        raise cls(f'文件卡片「{file_name}」在消息区命中 {len(unique)} 处，须恰好 1 处', [])
    return unique[0]


PREVIEW_PREFIX_CHARS = 20
PREVIEW_CONTROLS = ('发送', '取消', '移除')
FULLWIDTH = str.maketrans({'，': ',', '：': ':', '；': ';', '！': '!', '？': '?', '（': '(', '）': ')', '【': '[', '】': ']'})


def norm_text(text: str | None) -> str:
    """:func:`compact` plus full-width punctuation folded to ASCII (OCR mixes both)."""
    return compact(text).translate(FULLWIDTH)


def preview_matches(preview_lines: list[dict], expect_text: str) -> bool:
    """The 「微信发送给」 preview lines show ``expect_text``.

    Joined in reading order the lines must equal the full text at some line
    boundary (lines below it, e.g. a link description, are ignored), or end in
    an ellipsis after a prefix of at least ``PREVIEW_PREFIX_CHARS`` characters.
    """
    full, joined = norm_text(expect_text), ''
    if not full:
        return False
    for line in sorted(preview_lines, key=lambda l: (l['y'], l['x'])):
        joined += norm_text(line['text'])
        if joined == full:
            return True
        cut = joined.rstrip('.…')
        if cut != joined:
            return len(cut) >= min(len(full) - 1, PREVIEW_PREFIX_CHARS) and full.startswith(cut)
        if not full.startswith(joined):
            return False
    return False


def verify_forward_selection(right_lines: list[dict], target_name: str, *, preview_key: str | tuple = '聊天记录',
                             expect_text: str | None = None) -> None:
    """Right column of 「微信发送给」: between 发送给 and the preview (any of ``preview_key``) only ``target_name``.

    With ``expect_text`` (source message / card title) the preview from its first
    line down to the controls must show that text (:func:`preview_matches`);
    night6 forwarded a neighbour whose preview merely contained the key.
    """
    header = next((l for l in right_lines if compact(l['text']).startswith('发送给')), None)
    if isinstance(preview_key, (int, float)):  # top of an image preview (its OCR'd content is not a target)
        preview = {'y': preview_key, 'text': ''} if header and preview_key > header['y'] else None
    else:
        keys = [compact(k) for k in ((preview_key,) if isinstance(preview_key, str) else preview_key)]
        preview = next((l for l in right_lines if header and l['y'] > header['y']
                        and any(k in compact(l['text']) for k in keys)), None)
    if header is None or preview is None:
        raise SceneNotFound(f'转发窗口右栏未识别（发送给/预览「{preview_key}」）', [])
    chosen = [GROUP_COUNT.sub('', l['text'].strip()).strip() for l in right_lines
              if header['y'] + 5 < l['y'] < preview['y'] - 5 and l['text'].strip() not in ('', '移除')
              and not BARE_COUNT.fullmatch(l['text'].strip())]
    if chosen != [target_name]:
        raise SceneNotFound(f'「发送给」应只有「{target_name}」，实际 {chosen}', [])
    if expect_text is not None:
        shown = [l for l in right_lines if l['y'] >= preview['y'] - 2 and compact(l['text']) not in PREVIEW_CONTROLS
                 and '留言' not in l['text']]
        if not preview_matches(shown, expect_text):
            raise SceneNotFound(f'转发预览与源消息不一致：预览 {[l["text"] for l in shown]}，源「{expect_text[:40]}」', [])


def link_card_line(lines: list[dict], title: str, host: str, *, below: float = 48, bubble: float = 110) -> dict:
    """The title line of the real link card: the line starts with the title (a quote preview
    starts with 「发送者:」), its url host within ~2 lines below, and no 「聊天记录」 footer in
    the same bubble (a merged-forward preview may quote the title). 0 hits raise
    ``MessageNotVisible`` so :func:`locate_message` keeps scrolling up."""
    def near(line, other, limit):
        return 0 < other['y'] - line['y'] <= limit and abs(other['x'] - line['x']) < 60
    host_key = compact(host).lower()
    found = [line for line in lines if compact(line['text']).startswith(compact(title))
             and any(host_key in compact(o['text']).lower() for o in lines if near(line, o, below))
             and not any('聊天记录' in compact(o['text']) for o in lines if near(line, o, bubble))]
    if len(found) != 1:
        cls = MessageNotVisible if not found else SceneNotFound
        raise cls(f'链接卡片「{title}」（{host}）在消息区命中 {len(found)} 处，须恰好 1 处', [])
    return found[0]


@gui_entry
def share_link(context: WeChatContext, chat_name: str, card_key: str, target_name: str, *, card_host: str,
               reset_chat: str = '文件传输助手', timeout: float = 6.0) -> dict:
    """Forward the visible link card whose text contains ``card_key`` (right-click 转发…) to ``target_name``.

    A card above the bottom screen is found by scrolling up at most 15 pages
    (:func:`locate_message`). The menu must offer 转发 exactly once; the 「微信发送给」 preview must show the
    card key. ``committed`` follows the single 发送 click; the caller proves
    delivery by readback (app_type 5, same url).
    """
    receipt = _forward_line(context, chat_name, lambda lines: link_card_line(lines, card_key, card_host), target_name,
                            preview_key=card_key, expect_text=card_key, scroll=True, reset_chat=reset_chat,
                            timeout=timeout)
    return {**receipt, 'card': receipt.pop('line')}


@gui_entry
def forward_text(context: WeChatContext, chat_name: str, key: str, target_name: str, *, text: str | None = None,
                 reset_chat: str = '文件传输助手', timeout: float = 6.0) -> dict:
    """Forward the message whose text contains ``key`` (unique OCR line, right-click 转发…) to ``target_name``.

    A message above the bottom screen is found by scrolling up at most 15 pages
    (:func:`locate_message`). ``text`` is the full body (default ``key``): the hit
    must be the first line of a bubble starting that text, and the 「微信发送给」
    preview must show it (:func:`preview_matches`), else nothing is sent.

    Only lines starting with ``key`` count, so a quote preview (「发送者: key…」) of the
    same message is not a second hit. The 「微信发送给」 preview must show ``key``; ``committed`` follows the single
    发送 click and the caller proves delivery by readback (same text).
    """
    text = text or key
    receipt = _forward_line(context, chat_name, lambda lines: unique_message_line(bubble_starts(lines, key, text), key),
                            target_name, preview_key=key, expect_text=text, scroll=True, reset_chat=reset_chat,
                            timeout=timeout)
    return {**receipt, 'forwarded': receipt.pop('line')}


@gui_entry
def forward_file(context: WeChatContext, chat_name: str, file_name: str, target_name: str, *,
                 reset_chat: str = '文件传输助手', timeout: float = 6.0) -> dict:
    """Forward the file card named ``file_name`` (unique, scrolling up at most 15 pages) to ``target_name``.

    The 「微信发送给」 preview must show the file name; ``committed`` follows the
    single 发送 click and the caller proves delivery by readback (app_type 6,
    same name, size and md5).
    """
    stem = Path(file_name).stem[:PREVIEW_PREFIX_CHARS]
    receipt = _forward_line(context, chat_name, lambda lines: file_card_line(lines, file_name), target_name,
                            preview_key=stem, expect_text=None, scroll=True, reset_chat=reset_chat, timeout=timeout)
    return {**receipt, 'file': receipt.pop('line')}


@gui_entry
def forward_image(context: WeChatContext, chat_name: str, thumbnail: np.ndarray, target_name: str, *,
                  original: np.ndarray, reset_chat: str = '文件传输助手', max_pages: int = 15,
                  timeout: float = 6.0) -> dict:
    """Forward the image bubble matching the archived ``thumbnail`` to ``target_name``.

    The bubble is found by :func:`find_image_bubble` (bottom up, at most ``max_pages``);
    the 「微信发送给」 preview must look like ``original`` (:func:`forward_image_similarity`),
    else nothing is sent. The caller proves delivery by readback (type 3, same md5).
    """
    def finder(ctx):
        scroll_to_latest(ctx)
        frame, bubble = find_image_bubble(ctx, thumbnail, max_pages=max_pages)
        x, y, w, h = bubble.box
        return frame, None, {'x': x, 'y': y, 'w': w, 'h': h, 'text': f'image {bubble.similarity:.0f}'}
    receipt = _forward_line(context, chat_name, None, target_name, preview_key=None, expect_text=None,
                            expect_image=original, finder=finder, reset_chat=reset_chat, timeout=timeout)
    return {**receipt, 'bubble': receipt.pop('line')}


def _forward_line(context: WeChatContext, chat_name: str, locate, target_name: str, *, preview_key: str | None,
                  expect_text: str | None, reset_chat: str, timeout: float, scroll: bool = False,
                  expect_image: np.ndarray | None = None, finder=None) -> dict:
    """Right-click the message ``locate(lines)`` (or ``finder(context)``) picks, choose the single 转发…,
    send to ``target_name`` once."""
    send = SendOnce()
    try:
        open_chat(context, chat_name, timeout=timeout)
        if finder is not None:
            panel, box, hit = finder(context)
        else:
            panel, box, hit = (locate_message if scroll else locate_latest)(context, locate)
        context.windows.click(panel.hwnd, hit['x'] + hit['w'] / 2, hit['y'] + hit['h'] / 2, button='right')
        is_forward = lambda line: compact(line['text']).rstrip('.…') == '转发'
        menu = _wait_popup(context, lambda f: any(is_forward(l) for l in context.ocr(f)), timeout)
        if menu is None:
            raise SceneNotFound('右键后没有出现含「转发…」的菜单', context.frames)
        items = [l for l in context.ocr(menu) if is_forward(l)]
        if len(items) != 1:
            raise SceneNotFound(f'菜单里「转发…」有 {len(items)} 项', context.frames)
        context.windows.click(menu.hwnd, items[0]['x'] + items[0]['w'] / 2, items[0]['y'] + items[0]['h'] / 2)
        send_in_forward_dialog(context, target_name, send, preview_key=preview_key, expect_text=expect_text,
                               expect_image=expect_image, timeout=timeout)
        return {'transport': 'wechat-vision', 'committed': True, 'chat_name': chat_name,
                'target_name': target_name, 'line': hit['text']}
    except Exception as exc:
        exc.committed = send.clicked
        raise
    finally:
        _restore_after_forward(context, chat_name, reset_chat)


def type_lines(context: WeChatContext, text: str) -> None:
    """Type ``text`` at the draft caret; each line break becomes Shift+Enter (soft break, never a send)."""
    hwnd = context.windows.main_hwnd
    for index, line in enumerate(text.replace('\r\n', '\n').replace('\r', '\n').split('\n')):
        if index:
            context.windows.key(hwnd, win32con.VK_RETURN, shift=True)
        if line:
            context.windows.type_text(hwnd, line)


@gui_entry
def send_text(context: WeChatContext, chat_name: str, text: str, *, timeout: float = 6.0,
              group_members: tuple[str, ...] = ()) -> dict:
    """Type ``text`` into the empty draft of ``chat_name`` and press Enter once.

    Line breaks are typed as Shift+Enter (WeChat's send key is Enter, so a bare
    Enter would send the first line alone).

    Refuses to press Enter unless the typed text visibly reached the draft (a
    window Qt still treats as hidden swallows or hides input: night2 reported a
    send while the draft stayed empty); a draft this flow typed into is
    discarded on refusal. ``committed`` follows the single Enter; the caller
    proves delivery by archive readback.
    """
    send, typed = SendOnce(), False
    try:
        if not text.strip():
            raise ValueError('正文须为非空文本')
        open_chat(context, chat_name, timeout=timeout, **({'group_members': group_members} if group_members else {}))
        context.observe()
        if not draft_is_empty(context):
            raise RuntimeError(f'「{chat_name}」输入框已有草稿，未发送')
        context.click_box(*_draft_region(context))
        typed = True
        type_lines(context, text)
        context.wait_until(lambda ctx: not draft_is_empty(ctx), timeout=timeout,
                           message='打字后输入框仍为空（输入未进入微信），拒绝发送')
        unchanged = (is_member_title(chat_title(context), group_members) if group_members
                     else is_title(chat_title(context), chat_name))
        if not unchanged:
            raise SceneNotFound('打字后当前聊天已改变，未发送', context.frames)
        send(lambda: context.windows.key(context.windows.main_hwnd, win32con.VK_RETURN))
        context.wait_until(draft_is_empty, timeout=timeout, message='回车后输入框未清空')
        return {'transport': 'wechat-vision', 'committed': True, 'chat_name': chat_name, 'text': text}
    except Exception as exc:
        exc.committed = send.clicked
        if typed and not send.clicked:
            discard_own_draft(context)
        raise


@gui_entry
def quote_reply(context: WeChatContext, chat_name: str, quote_key: str, text: str, *, timeout: float = 6.0,
                exact: bool = False, forward_first: dict | None = None,
                group_members: tuple[str, ...] = ()) -> dict:
    """Right-click the one visible bubble starting with ``quote_key``, choose 引用, type ``text``, Enter once.

    Bubble starts only (:func:`bubble_starts`): a request or quote preview that
    merely contains the key is never clicked. ``exact``: the key is the whole
    short body, so the bubble line must equal it (a longer neighbour starting
    with it is not a hit).

    The draft must start empty and the menu must offer 引用 exactly once.
    ``committed`` follows the single Enter; the caller proves delivery by
    readback (app_type 57, same title, refer content contains the key).
    """
    send, prepared = SendOnce(), False
    try:
        if not text.strip():
            raise ValueError('引用回复正文须为非空文本')
        open_chat(context, chat_name, timeout=timeout, **({'group_members': group_members} if group_members else {}))
        scroll_to_latest(context)
        context.observe()
        if not draft_is_empty(context):
            raise RuntimeError(f'「{chat_name}」输入框已有草稿，未引用、未发送')
        if forward_first is not None:
            panel, _, card = locate_message(context, lambda lines: unique_forward_card(lines, quote_key, forward_first),
                                            attempts=2, max_pages=8, timeout=25)
            hit = card['title']
        else:
            pick = lambda lines: [line for line in bubble_starts(lines, quote_key)
                                  if not exact or compact(line['text']) == compact(quote_key)]
            panel, _, hit = locate_message(context, lambda lines: unique_message_line(pick(lines), quote_key),
                                            attempts=2, max_pages=3, timeout=12, jump=(chat_name, quote_key),
                                            group_members=group_members)
        context.windows.click(panel.hwnd, hit['x'] + hit['w'] / 2, hit['y'] + hit['h'] / 2, button='right')
        is_quote = lambda line: compact(line['text']) == '引用'
        menu = _wait_popup(context, lambda f: any(is_quote(l) for l in context.ocr(f)), timeout)
        if menu is None:
            raise SceneNotFound('右键后没有出现含「引用」的菜单', context.frames)
        items = [l for l in context.ocr(menu) if is_quote(l)]
        if len(items) != 1:
            raise SceneNotFound(f'菜单里「引用」有 {len(items)} 项', context.frames)
        context.windows.click(menu.hwnd, items[0]['x'] + items[0]['w'] / 2, items[0]['y'] + items[0]['h'] / 2)
        prepared = True
        verify_draft = (lambda ctx: forward_quote_draft_matches(ctx, quote_key)) if forward_first is not None else (
            lambda ctx: quote_draft_matches(ctx, quote_key))
        context.wait_until(verify_draft, timeout=timeout,
                           message='输入框未出现匹配的引用预览，未输入正文、未发送')
        type_lines(context, text)
        context.wait_until(lambda ctx: not draft_is_empty(ctx), timeout=timeout,
                           message='引用后正文未进入输入框，未发送')
        unchanged = (is_member_title(chat_title(context), group_members) if group_members
                     else is_title(chat_title(context), chat_name))
        if not unchanged:
            raise SceneNotFound('引用后当前聊天已改变，未发送', context.frames)
        send(lambda: context.windows.key(context.windows.main_hwnd, win32con.VK_RETURN))
        context.wait_until(draft_is_empty, timeout=timeout, message='回车后输入框未清空')
        return {'transport': 'wechat-vision', 'committed': True, 'chat_name': chat_name, 'quoted': hit['text']}
    except Exception as exc:
        exc.committed = send.clicked
        # A quote selected into the draft is GUI state. Native plain-send
        # fallback would leave it behind and pretend this was a normal reply.
        exc.quote_draft_pending = prepared and not send.clicked
        raise


def quote_draft_matches(context: WeChatContext, key: str) -> bool:
    """Read the quote preview before typing, so reply text cannot satisfy it."""
    frame, box = _draft_region(context)
    lines = context.ocr(frame, box)
    return bool(compact(key)) and compact(key) in compact(''.join(line['text'] for line in lines))


def forward_quote_draft_matches(context: WeChatContext, title: str) -> bool:
    """Before typing, verify the quote chip produced by the selected record card."""
    frame, box = _draft_region(context)
    preview = forward_label(''.join(line['text'] for line in context.ocr(frame, box)))
    key = forward_label(title)
    return bool(key) and (key[:min(12, len(key))] in preview or '[聊天记录]' in preview)


def mention_rows(lines: list[dict], nickname: str) -> list[dict]:
    """Rows of the @ member popup whose whole text is ``nickname`` (exact, whitespace-insensitive)."""
    return [line for line in lines if compact(line['text']) == compact(nickname)]


@gui_entry
def mention_send(context: WeChatContext, chat_name: str, nickname: str | list[str], text: str, *,
                 timeout: float = 6.0, group_members: tuple[str, ...] = ()) -> dict:
    """In group ``chat_name`` @ each of ``nickname`` (one name or a list), type ``text``, Enter once.

    For every name: type @, pick its unique row from the member popup and wait
    for the popup to close. The draft must start empty and each popup must list
    the name exactly once. ``committed`` follows the single Enter; the caller
    proves delivery by readback (atuserlist has every member).
    """
    names = [nickname] if isinstance(nickname, str) else list(nickname or [])
    send, typed = SendOnce(), False
    try:
        if not text.strip() or '\n' in text:
            raise ValueError('@ 正文须为非空单行文本')
        if not names or len(set(map(compact, names))) != len(names) or not all(map(compact, names)):
            raise ValueError('被 @ 的昵称须非空且互不相同')
        open_chat(context, chat_name, timeout=timeout)
        context.observe()
        if not draft_is_empty(context):
            raise RuntimeError(f'「{chat_name}」输入框已有草稿，未发送')
        for name in names:
            before = {item.hwnd for item in context.observe()}
            context.windows.type_text(context.windows.main_hwnd, '@')
            typed = True
            popup = _wait_popup(context, lambda f: f.hwnd not in before and bool(mention_rows(context.ocr(f), name)),
                                timeout)
            if popup is None:
                raise SceneNotFound(f'输入 @ 后成员列表里没有「{name}」', context.frames)
            rows = mention_rows(context.ocr(popup), name)
            if len(rows) != 1:
                raise SceneNotFound(f'成员列表里「{name}」命中 {len(rows)} 处，须恰好 1 处', context.frames)
            context.click_box(popup, _box(rows[0]))
            context.wait_until(lambda ctx: _wait_popup(ctx, lambda f: f.hwnd == popup.hwnd, 0) is None,
                               timeout=timeout, message='选中成员后列表未关闭，未发送')
        context.windows.type_text(context.windows.main_hwnd, text)
        time.sleep(0.4)
        unchanged = (is_member_title(chat_title(context), group_members) if group_members
                     else is_title(chat_title(context), chat_name))
        if not unchanged:
            raise SceneNotFound('@ 后当前聊天已改变，未发送', context.frames)
        send(lambda: context.windows.key(context.windows.main_hwnd, win32con.VK_RETURN))
        context.wait_until(draft_is_empty, timeout=timeout, message='回车后输入框未清空')
        return {'transport': 'wechat-vision', 'committed': True, 'chat_name': chat_name,
                'mentioned': nickname if isinstance(nickname, str) else names}
    except Exception as exc:
        exc.committed = send.clicked
        if typed and not send.clicked:  # only the draft this flow typed
            try:
                close_popups(context)
            except Exception:
                logger.exception('mention_send: 关闭成员列表失败')
            discard_own_draft(context)
        raise


def wait_file_stable(path: Path, *, timeout: float = 60.0, settle: float = 1.5, poll: float = 0.5,
                     clock=time.monotonic, sleep=time.sleep, cancel_check=None) -> int:
    """Wait until ``path`` exists with a nonzero size unchanged for ``settle`` seconds; returns the size."""
    deadline = clock() + timeout
    last, since = None, None
    while True:
        if cancel_check:
            cancel_check()
        size = path.stat().st_size if path.exists() else None
        if size and size == last:
            if clock() - since >= settle:
                return size
        else:
            last, since = size, clock()
        if clock() >= deadline:
            raise SceneNotFound(f'{path.name} 未在 {timeout:.0f} 秒内下载完成（当前 {size}）', [])
        sleep(poll)


@gui_entry
def download_video(context: WeChatContext, chat_name: str, thumbnail: Path, original: Path, *,
                   reset_chat: str = '文件传输助手', timeout: float = 60.0,
                   group_members: tuple[str, ...] = ()) -> dict:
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
    options = {'group_members': group_members} if group_members else {}
    before = set()
    try:
        open_chat(context, chat_name, **options)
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
        size = wait_file_stable(original, timeout=timeout,
                                cancel_check=lambda: raise_if_cancelled(context.windows))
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
            open_chat(context, chat_name, **options)
        except Exception:
            logger.exception('download_video: 复原失败')


MAIN_BLANK = '微信主窗口截图为空'


def _restore_after_forward(context: WeChatContext, chat_name: str, reset_chat: str, *, attempts: int = 2) -> None:
    """Cancel the dialog, leave multi-select with ✕, then reload the chat view.

    Every step is idempotent, so a transient failure (blank repaint right after
    the dialog closes) is retried once before it is logged.
    """
    for attempt in range(attempts):
        try:
            _restore_once(context, chat_name, reset_chat)
            return
        except Exception as exc:
            if attempt < attempts - 1:
                if MAIN_BLANK in str(exc):  # the main window left the screen when the dialog closed: bring it back
                    logger.info('转发后主窗口不可截图（%s），重新显示后复原', context.windows.reshow_main())
                time.sleep(1.0)
            else:
                logger.exception('forward_merged: 复原失败')


def _restore_once(context: WeChatContext, chat_name: str, reset_chat: str) -> None:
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


RECALL_NOTICE = '你撤回了一条消息'


@gui_entry
def recall_message(context: WeChatContext, chat_name: str, key: str, *, timeout: float = 6.0) -> dict:
    """Right-click this account's visible message starting with ``key``, choose the single 撤回.

    The message must be the unique line starting with ``key`` at the bottom of
    the chat. The 撤回 click happens at most once; ``committed`` follows it and
    the caller proves the recall by archive readback (10000 「你撤回了一条消息」
    or the original row gone/changed).
    """
    recall = SendOnce()
    try:
        open_chat(context, chat_name, timeout=timeout)
        panel, box, hit = locate_latest(context, lambda lines: unique_message_line(bubble_starts(lines, key), key))
        context.windows.click(panel.hwnd, hit['x'] + hit['w'] / 2, hit['y'] + hit['h'] / 2, button='right')
        is_recall = lambda line: compact(line['text']) == '撤回'
        menu = _wait_popup(context, lambda f: any(is_recall(l) for l in context.ocr(f)), timeout)
        if menu is None:
            close_popups(context)
            raise SceneNotFound('右键后没有出现含「撤回」的菜单（可能已超过 2 分钟或不是本账号消息）', context.frames)
        items = [l for l in context.ocr(menu) if is_recall(l)]
        if len(items) != 1:
            close_popups(context)
            raise SceneNotFound(f'菜单里「撤回」有 {len(items)} 项', context.frames)
        recall(lambda: context.click_box(menu, _box(items[0])))
        return {'transport': 'wechat-vision', 'committed': True, 'chat_name': chat_name, 'recalled': hit['text']}
    except Exception as exc:
        exc.committed = recall.clicked
        raise


# Sticker panel at the standard layout (live 2026-10-31, WeChat 4.1): the input
# toolbar's ☺ opens a 514x514 Qt popup whose bottom tabs are 搜索 / 小黄脸 /
# ♥收藏 (no store tab); the 收藏 grid is 5 columns at an ~87.5 px pitch and one
# click on a cell sends that sticker at once (archive type 47, emoji md5).
STICKER_BUTTON_X = 366
STICKER_BUTTON_BOTTOM = 35
STICKER_PANEL_SIZE = (514, 514)
STICKER_FAVORITES_TAB = (157, 466)
STICKER_GRID = {'x': 82, 'y': 80, 'pitch': 87.5, 'columns': 5, 'bottom': 440}
EMOJI_MD5 = re.compile(r'<emoji\b[^>]*\bmd5="([0-9a-fA-F]{32})"')


def sticker_cell(index: int) -> tuple[float, float]:
    """Centre of the ``index``-th (0-based, reading order) favourite in the 收藏 grid."""
    row, column = divmod(index, STICKER_GRID['columns'])
    x = STICKER_GRID['x'] + column * STICKER_GRID['pitch']
    y = STICKER_GRID['y'] + row * STICKER_GRID['pitch']
    if index < 0 or y > STICKER_GRID['bottom']:
        raise ValueError(f'收藏表情序号 {index} 超出首屏网格')
    return x, y


def sticker_cell_filled(image: np.ndarray, center: tuple[float, float], *, half: int = 30, min_std: float = 12.0) -> bool:
    """The cell around ``center`` holds a sticker (not the panel's flat background)."""
    x, y = round(center[0]), round(center[1])
    region = image[max(y - half, 0):y + half, max(x - half, 0):x + half]
    return region.size > 0 and float(region.reshape(-1, region.shape[-1]).std(axis=0).max()) >= min_std


def sticker_md5(message: dict) -> str | None:
    """Emoji md5 of an archived type-47 row, or ``None``."""
    found = EMOJI_MD5.search(str(message.get('message_content') or message.get('message_text') or ''))
    return found.group(1).lower() if found else None


def _sticker_panel(context: WeChatContext):
    panels = [frame for frame in context.observe() if not frame.main]
    if len(panels) != 1 or tuple(panels[0].size) != STICKER_PANEL_SIZE:
        raise SceneNotFound(f'表情面板不是唯一的 {STICKER_PANEL_SIZE} 弹窗', context.frames)
    return panels[0]


@gui_entry
def send_sticker(context: WeChatContext, chat_name: str, index: int = 0, *, timeout: float = 6.0) -> dict:
    """Send the ``index``-th favourite sticker (收藏 tab, reading order) to ``chat_name`` with one click.

    Preconditions proven from fresh frames: the chat is open with an empty
    draft, the panel is the single 514x514 popup, the 收藏 tab is showing (no
    「所有表情」 heading) and the target cell holds a sticker. The cell click
    is the send and happens at most once; the caller proves delivery (and the
    expected md5, see :func:`sticker_md5`) by archive readback.
    """
    send = SendOnce()
    try:
        center = sticker_cell(index)
        open_chat(context, chat_name, timeout=timeout)
        context.observe()
        if not draft_is_empty(context):
            raise RuntimeError(f'「{chat_name}」输入框已有草稿，未发送表情')
        frame = context.main_frame
        context.windows.click(frame.hwnd, STICKER_BUTTON_X, frame.size[1] - STICKER_BUTTON_BOTTOM)
        time.sleep(1.0)
        panel = _sticker_panel(context)
        context.windows.click(panel.hwnd, *STICKER_FAVORITES_TAB)
        time.sleep(1.0)
        panel = _sticker_panel(context)
        if any('所有表情' in line['text'] or '最近使用' in line['text'] for line in context.ocr(panel)):
            raise SceneNotFound('表情面板未切到收藏页', context.frames)
        if not sticker_cell_filled(panel.image, center):
            raise SceneNotFound(f'收藏页第 {index + 1} 格没有表情', context.frames)
        if not is_title(chat_title(context), chat_name):
            raise SceneNotFound('打开表情面板后当前聊天已改变，未发送', context.frames)
        send(lambda: context.windows.click(panel.hwnd, *center))
        return {'transport': 'wechat-vision', 'committed': True, 'chat_name': chat_name, 'sticker_index': index}
    except Exception as exc:
        exc.committed = send.clicked
        if not send.clicked:
            close_popups(context)
        raise


# 语音条（type 34）调研结论，未接入：Weixin 4.1.15.56 的 设置（账号与存储/通用/快捷键/通知/插件/关于微信）
# 没有麦克风输入设备选项，只有快捷键「发语音消息 按住 右Alt」；音频只能走系统默认录音设备，
# 而改系统默认设备会影响整机，所以不把 TTS 经 VB-Cable 灌进录音。候选路线：Windows「应用音量和设备
# 首选项」给 Weixin.exe 单独指定输入设备（仅改该进程），验证后再实现。
VOICE_INPUT_BLOCKER = '微信设置无法单独选择麦克风，未验证语音条录入路线，send_voice 未接入'


def send_voice(context: WeChatContext, chat_name: str, *, tts_text: str | None = None,
               wav_path: Path | None = None) -> dict:
    """Send one voice message (type 34) recorded from ``tts_text`` or ``wav_path``. Skeleton only."""
    if (tts_text is None) == (wav_path is None):
        raise ValueError('tts_text 与 wav_path 必须且只能给一个')
    raise NotImplementedError(VOICE_INPUT_BLOCKER)



# -- Moments (朋友圈), read-only -------------------------------------------
#
# WeChat 4.x has no 朋友圈 icon in the nav bar: the compass below 收藏 opens the
# 发现 list (朋友圈/视频号/搜一搜/游戏/小程序) inside the main window, and 朋友圈
# shows its timeline in the right pane. Only the wheel is used on the timeline;
# no post, image, link card, 视频号 tag or the ·· (赞/评论) button is ever clicked.

NAV_X, NAV_Y = 30, {'chat': 110, 'contacts': 159, 'favorites': 207, 'discover': 255}  # client px at the standard size
MOMENTS_LEFT = 404  # measured: the 发现 list is wider than the chat list, the timeline starts here
MOMENT_TIME = re.compile(r'^(刚刚|\d+分钟前|\d+小时前|昨天|\d+天前|\d+月\d+日|\d{4}年\d+月\d+日)')
MOMENT_STOP = ('安全', '下线', '重新登录', '登录异常', '环境异常')


def _nav_icon_center(context: WeChatContext, name: str) -> tuple[float, float]:
    """Nav icon center at the standard window size (WeChatWindows.open aligns it).

    The icons carry no text or UIA name, so each click is proven afterwards
    (发现 title / 搜索 box) instead of beforehand.
    """
    return NAV_X, NAV_Y[name]


def unsafe_prompt(texts: list[str]) -> str | None:
    """First OCR text that looks like a security / offline prompt."""
    return next((text for text in texts if any(word in text for word in MOMENT_STOP)), None)


LOGIN_MARKS = ('扫码登录', '进入微信', '切换账号', '仅传输文件')
DIALOG_BUTTONS = ('确定', '知道了', '我知道了', '重新登录', '去登录', '登录', '取消', '关闭')
NAV_SHAPES = ('菜单图标', '加号按钮')  # nav ≡ (every tab) and the chat list +; the tab icons moved since the asset was drawn
CONTENT_POPUPS = ('搜索结果', '图片查看器', '聊天记录窗口')  # windows that show chat content


def _has_nav(context: WeChatContext, frame) -> bool:
    """The main window shows its normal layout (nav bar); a login page or a dimming mask hides it."""
    return any(context.locate_in(context.shape('主窗口', name), frame) is not None for name in NAV_SHAPES)


def _content_popup(context: WeChatContext, frame) -> bool:
    return any(context._view_matches(context.view(name), frame) for name in CONTENT_POPUPS)


def overlay_prompt(lines: list[dict], size: tuple[int, int]) -> str | None:
    """A stop word centred in the window above a centred dialog button: an in-window mask dialog.

    Chat bubbles sit left/right in the message area and carry no separate button line.
    """
    width, height = size

    def central(line):
        return (abs(line['x'] + line['w'] / 2 - width / 2) < width * 0.15
                and height * 0.15 < line['y'] + line['h'] / 2 < height * 0.85)
    for line in lines:
        if central(line) and unsafe_prompt([line['text']]) and any(
                button is not line and central(button) and compact(button['text']) in DIALOG_BUTTONS
                and 0 < button['y'] - line['y'] < height * 0.4 for button in lines):
            return line['text']
    return None


def safety_prompt(context: WeChatContext) -> str | None:
    """Text of a security / offline prompt on screen, else None.

    Only real prompt carriers count: separate dialog windows (not the content popups),
    a centred mask dialog in the main window, or a main window that lost its nav bar
    (login page: QR code + 登录/进入微信). Text of the message area and the session
    list never counts, so a chat saying 「重新登录」 does not stop GUI actions.
    """
    for frame in context.popup_frames():
        if not _content_popup(context, frame):
            prompt = unsafe_prompt([line['text'] for line in context.ocr(frame)])
            if prompt:
                return prompt
    main = context.main_frame
    lines = context.ocr(main)
    if _has_nav(context, main):
        return overlay_prompt(lines, main.size)
    texts = [line['text'] for line in lines]
    return unsafe_prompt(texts) or next((text for text in texts if any(mark in text for mark in LOGIN_MARKS)), None)


def _check_safe(context: WeChatContext) -> None:
    prompt = safety_prompt(context)
    if prompt:
        raise SceneNotFound(f'出现疑似安全提示「{prompt}」，已停止', context.frames)


def discover_rows(lines: list[dict], name: str) -> list[dict]:
    return [line for line in lines if line['text'].strip() == name and line['x'] < MOMENTS_LEFT]


@gui_entry
def open_moments(context: WeChatContext, *, timeout: float = 6.0) -> None:
    """发现 (compass) -> the unique 朋友圈 row; proven by a timeline footer in the right pane."""
    context.observe()
    context.windows.click(context.main_frame.hwnd, *_nav_icon_center(context, 'discover'))
    time.sleep(2.0)
    context.observe()
    left = context.ocr(context.main_frame, (0, 0, MOMENTS_LEFT, 360))
    if not any(line['text'].strip() == '发现' for line in left):
        raise SceneNotFound('点击罗盘后未进入「发现」', context.frames)
    rows = discover_rows(left, '朋友圈')
    if len(rows) != 1:
        raise SceneNotFound(f'「朋友圈」入口命中 {len(rows)} 处，未点击', context.frames)
    def timeline(ctx):
        ctx.observe()
        _check_safe(ctx)
        frame = ctx.main_frame
        pane = (MOMENTS_LEFT, 0, frame.size[0] - MOMENTS_LEFT, frame.size[1])
        return any(MOMENT_TIME.match(line['text'].strip()) for line in ctx.ocr(frame, pane))
    for attempt in range(2):  # the first click can land while 发现 is still settling
        context.click_box(context.main_frame, _box(rows[0]))
        try:
            context.wait_until(timeline, timeout=timeout, message='朋友圈时间线未出现')
            return
        except SceneNotFound:
            if attempt:
                raise


@gui_entry
def leave_moments(context: WeChatContext) -> None:
    """Back to the chat tab (search box visible) so the sender finds its usual scene."""
    context.observe()
    context.windows.click(context.main_frame.hwnd, *_nav_icon_center(context, 'chat'))
    context.wait_until(lambda ctx: bool(ctx.observe() and ctx.find_text('搜索', frame=ctx.main_frame,
                                                                        box=(60, 0, 280, 90), mode='contains')),
                       timeout=4.0, message='未回到聊天列表')


def media_blocks(image: np.ndarray, box: tuple[int, int, int, int], *, min_side: int = 40) -> list[dict]:
    """Non-white rectangles (images, video covers, link cards) inside ``box`` of a timeline post."""
    x, y, w, h = (int(v) for v in box)
    if w <= 0 or h <= 0:
        return []
    gray = cv2.cvtColor(image[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY)
    mask = cv2.morphologyEx((gray < 246).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    blocks = []
    for index in range(1, count):
        bx, by, bw, bh, _area = (int(v) for v in stats[index])
        if bw >= min_side and bh >= min_side:
            patch = gray[by:by + bh, bx:bx + bw]
            blocks.append({'x': x + bx, 'y': y + by, 'w': bw, 'h': bh,
                           'mean': float(patch.mean()), 'std': float(patch.std())})
    return blocks


def is_link_card(block: dict, lines: list[dict]) -> bool:
    """Link cards are flat light-grey panels with a title inside, unlike photos."""
    inside = any(block['x'] <= line['x'] < block['x'] + block['w'] and block['y'] <= line['y'] < block['y'] + block['h']
                 for line in lines)
    return block['mean'] > 225 and block['std'] < 30 and block['h'] < 120 and inside


def parse_moments_page(image: np.ndarray, lines: list[dict], *, left: int = MOMENTS_LEFT) -> list[dict]:
    """Complete posts (author line through time footer) in one timeline frame.

    A post is the run of lines between two footers; its first line is the
    author, the following left-aligned lines within 30 px of each other are the
    text, everything else down to the footer is media (counted from pixels).
    The run above the first footer is only a post when its author is not cut off.
    """
    width = image.shape[1]
    # author, text and footer share the column right of the avatars; cover owner,
    # poster text inside images and the ·· button lie elsewhere
    stamps = sorted(int(line['x']) for line in lines if line['x'] >= left and MOMENT_TIME.match(line['text'].strip()))
    if not stamps:
        return []
    col = stamps[len(stamps) // 2]
    column = sorted((line for line in lines if abs(line['x'] - col) <= 12),
                    key=lambda line: (line['y'], line['x']))
    posts, start = [], -1
    for index, footer in enumerate(column):
        stamp = footer['text'].strip()
        if not MOMENT_TIME.match(stamp):
            continue
        body, first, start = column[start + 1:index], start < 0, index
        if not body or (first and body[0]['y'] < 40):
            continue
        author, text_lines = body[0], []
        last = author
        for item in body[1:]:
            if abs(item['x'] - author['x']) > 6 or item['y'] - (last['y'] + last['h']) > 30 or item['h'] > 24:
                break
            text_lines.append(item)
            last = item
        media_top = last['y'] + last['h'] + 4
        blocks = media_blocks(image, (author['x'] - 2, media_top, width - 80 - author['x'],
                                      footer['y'] - 6 - media_top))
        cards = [block for block in blocks if is_link_card(block, lines)]
        video = '视频号' in stamp
        posts.append({
            'author': author['text'].strip(),
            'text': '\n'.join(item['text'].strip() for item in text_lines),
            'time': MOMENT_TIME.match(stamp).group(0),
            'image_count': 0 if video else len(blocks) - len(cards),
            'has_link_card': bool(cards),
            'has_video': video,
            'y': int(author['y']),
            'footer_y': int(footer['y'] + footer['h'] / 2),
        })
    return posts


def moment_key(post: dict) -> tuple:
    return post['author'], post['text'][:40], post['time']


def frame_moved(before: np.ndarray, after: np.ndarray) -> bool:
    return before.shape != after.shape or float(np.abs(before.astype(np.int16) - after.astype(np.int16)).mean()) > 1.0


@gui_entry
def read_moments(context: WeChatContext, max_pages: int = 5, *, screenshots: Path | None = None,
                 settle: float = 1.2) -> list[dict]:
    """Open 朋友圈, read ``max_pages`` screens below the first (wheel only), return posts top-down.

    Read-only: the only clicks are the 发现 compass, the unique 朋友圈 row and,
    finally, the chat nav icon. Stops early when the timeline no longer moves
    and at any security/offline prompt.
    """
    posts: dict[tuple, dict] = {}
    try:
        open_moments(context)
        previous = None
        for page in range(max_pages + 1):
            frame = context.main_frame
            if screenshots is not None:
                screenshots.mkdir(parents=True, exist_ok=True)
                cv2.imencode('.png', frame.image)[1].tofile(str(screenshots / f'page{page:02d}.png'))
            _check_safe(context)
            pane = (MOMENTS_LEFT, 0, frame.size[0] - MOMENTS_LEFT, frame.size[1])
            for post in parse_moments_page(frame.image, context.ocr(frame, pane)):
                posts.setdefault(moment_key(post), {**post, 'page': page})
            if page == max_pages or (previous is not None and not frame_moved(previous, frame.image)):
                break
            previous = frame.image
            for _ in range(5):
                context.windows.scroll(frame.hwnd, (MOMENTS_LEFT + frame.size[0]) / 2, frame.size[1] * 0.6, -120)
                time.sleep(0.2)
            time.sleep(settle)
            context.observe()
    finally:
        with preserve_action_failure():
            leave_moments(context)
    return list(posts.values())


# -- 收藏 (favorites), read-only ---------------------------------------------
#
# The cube icon between 通讯录 and 发现 opens 收藏 in the main window: left pane
# 搜索收藏 / 写笔记 / 全部收藏 / 最近使用, right pane (x >= FAVORITES_LEFT) one card
# per favourite, body lines on top and a footer of source (chat or sender) on
# the left and date on the right. Clicking a card opens a 收藏 detail window, so
# read_favorites never clicks a card; it only wheels the list.

FAVORITES_LEFT = 340
FAV_DATE = re.compile(r'^(刚刚|\d+分钟前|\d+小时前|昨天|前天|星期.|\d{1,2}:\d{2}|\d+月\d+日|\d{4}[年/-]\d+[月/-]\d+日?)$')


def parse_favorites_page(lines: list[dict], *, left: int = FAVORITES_LEFT, top: int = 80, row_slack: float = 8) -> list[dict]:
    """Cards of one 收藏 list frame: ``{text, source, date}`` top-down.

    A card ends at its footer: a date on the right with the source on the same
    row. Lines above the first footer of a frame may belong to a card cut off at
    the top, so they still form a card (its body may be partial).
    """
    pane = sorted((line for line in lines if line['x'] >= left and line['y'] >= top), key=lambda line: (line['y'], line['x']))
    dates = [line for line in pane if FAV_DATE.match(line['text'].strip()) and line['x'] > left + 300]
    cards, start = [], top
    for date in dates:
        row = [line for line in pane if abs(line['y'] - date['y']) <= row_slack and line is not date]
        body = [line for line in pane if start <= line['y'] < date['y'] - row_slack]
        cards.append({'text': '\n'.join(line['text'].strip() for line in body),
                      'source': ' '.join(line['text'].strip() for line in sorted(row, key=lambda line: line['x'])),
                      'date': date['text'].strip(), 'y': date['y']})
        start = date['y'] + row_slack
    return cards


def favorite_key(card: dict) -> tuple:
    return card['text'][:40], card['source'], card['date']


@gui_entry
def open_favorites(context: WeChatContext, *, timeout: float = 4.0) -> None:
    """Cube nav icon -> 收藏; proven by the 搜索收藏 box in the left pane."""
    context.observe()
    context.windows.click(context.main_frame.hwnd, *_nav_icon_center(context, 'favorites'))
    context.wait_until(lambda ctx: bool(ctx.observe() and ctx.find_text('搜索收藏', frame=ctx.main_frame,
                                                                        box=(60, 0, 280, 90), mode='contains')),
                       timeout=timeout, message='点击收藏图标后未进入「收藏」')


def read_favorites(context: WeChatContext, max_pages: int = 5, *, screenshots: Path | None = None,
                   settle: float = 1.0) -> list[dict]:
    """Open 收藏, read ``max_pages`` wheel pages below the first, return cards top-down.

    Read-only: the only clicks are the 收藏 and chat nav icons; no card, menu,
    写笔记 or search is touched. Stops early when the list stops moving and at
    any security/offline prompt.
    """
    cards: dict[tuple, dict] = {}
    try:
        open_favorites(context)
        previous = None
        for page in range(max_pages + 1):
            frame = context.main_frame
            if screenshots is not None:
                screenshots.mkdir(parents=True, exist_ok=True)
                cv2.imencode('.png', frame.image)[1].tofile(str(screenshots / f'favorites{page:02d}.png'))
            _check_safe(context)
            for card in parse_favorites_page(context.ocr(frame)):
                cards.setdefault(favorite_key(card), {**card, 'page': page})
            if page == max_pages or (previous is not None and not frame_moved(previous, frame.image)):
                break
            previous = frame.image
            for _ in range(5):
                context.windows.scroll(frame.hwnd, (FAVORITES_LEFT + frame.size[0]) / 2, frame.size[1] * 0.6, -120)
                time.sleep(0.2)
            time.sleep(settle)
            context.observe()
    finally:
        with preserve_action_failure():
            leave_moments(context)
    return list(cards.values())


LIST_X = (58, 335)  # session list between nav_edge_x and divider_x at the standard layout
LIST_NAME_X = (100, 140)  # left edge of row name/preview text (right of the avatar)
LIST_ROW_TIME = re.compile(r'\s*(?:\d{1,2}:\d{2}|昨天\s*\d{1,2}:\d{2}|昨天|前天|星期.|\d{2,4}[/年-]\d+[/月-]\d+日?)$')
LIST_ELLIPSIS = re.compile(r'(?:\.{2,}|…|。{2,}).*$')


def list_row_key(text: str) -> str:
    """Comparable prefix of a session-list name line: time and the ``...`` truncation tail cut off."""
    text = LIST_ROW_TIME.sub('', unicodedata.normalize('NFKC', str(text or '')).strip())
    return re.sub(r'\s+', '', LIST_ELLIPSIS.sub('', text))


def list_name_lines(lines: list[dict]) -> list[dict]:
    """Name lines of the visible session rows: the first text line of each row (previews sit ~20 px below)."""
    column = sorted((line for line in lines if LIST_NAME_X[0] <= line['x'] < LIST_NAME_X[1]),
                    key=lambda line: line['y'])
    names, last = [], None
    for line in column:
        if last is None or line['y'] - last['y'] > 32:
            names.append(line)
        last = line
    return names


def key_matches(key: str, name: str) -> bool:
    name = re.sub(r'\s+', '', unicodedata.normalize('NFKC', name))
    # an emoji/icon in front of the name OCRs as a stray character (♕ -> 曹)
    return len(key) >= 2 and (name.startswith(key) or (len(key) >= 4 and name[1:].startswith(key[1:])))


def list_rows_for(lines: list[dict], name: str, known: list[str]) -> list[dict]:
    """Visible session rows showing ``name``; a truncated row only counts when no other known name fits it."""
    rows = []
    for line in list_name_lines(lines):
        key = list_row_key(line['text'])
        if key_matches(key, name) and not any(other != name and key_matches(key, other) for other in known):
            rows.append(line)
    return rows


def _session_list(context: WeChatContext) -> tuple:
    frame = context.main_frame
    return frame, context.ocr(frame, (LIST_X[0], 0, LIST_X[1] - LIST_X[0], frame.size[1]))


def _scroll_list(context: WeChatContext, notches: int) -> None:
    frame = context.main_frame
    context.windows.scroll(frame.hwnd, sum(LIST_X) / 2, frame.size[1] / 2, -120 * notches)
    time.sleep(0.8)
    context.observe()


def _check_list_safe(context: WeChatContext) -> None:
    """Security/offline prompts appear as dialogs or replace the main window; chat text is not checked
    (articles quoted in chats say 安全 too). Without the session list's 搜索 box nothing is clicked."""
    prompt = unsafe_prompt([line['text'] for frame in context.frames[1:] for line in context.ocr(frame)])
    if prompt:
        raise SceneNotFound(f'出现疑似安全提示「{prompt}」，已停止', context.frames)
    frame = context.main_frame
    if not any(search_box_label(line['text']) == '搜索' for line in context.ocr(frame, (LIST_X[0], 0, LIST_X[1] - LIST_X[0], 90))):
        prompt = unsafe_prompt([line['text'] for line in context.ocr(frame)])
        raise SceneNotFound(f'会话列表不可见{f"，疑似安全提示「{prompt}」" if prompt else ""}，已停止', context.frames)


def find_list_row(context: WeChatContext, name: str, known: list[str], *, max_pages: int = 6) -> dict | None:
    """Scroll the session list from the top until exactly one row shows ``name``; None when absent.

    More than one fitting row is ambiguous and raises; nothing is clicked here.
    """
    _scroll_list(context, -40)
    previous = None
    for _ in range(max_pages + 1):
        _check_list_safe(context)
        frame, lines = _session_list(context)
        rows = list_rows_for(lines, name, known)
        if len(rows) > 1:
            raise SceneNotFound(f'会话列表中有 {len(rows)} 行像「{name}」，不猜测', context.frames)
        if rows:
            return rows[0]
        image = frame.image[:, LIST_X[0]:LIST_X[1]]
        if previous is not None and not frame_moved(previous, image):
            return None
        previous = image
        _scroll_list(context, 5)
    return None


def title_matches(title: str, name: str) -> bool:
    """Chat title vs archived name: icons dropped, either may carry a tail (``@37手游`` corp tag, ``...``)."""
    def norm(text):
        text = list_row_key(text)
        return text[next((i for i, ch in enumerate(text) if ch.isalnum()), len(text)):]
    title, name = norm(title), norm(name)
    return len(min(title, name, key=len)) >= 4 and (title.startswith(name) or name.startswith(title)) or (
        bool(title) and title == name)


@gui_entry
def clear_unread(context: WeChatContext, targets: list[dict], *, readback, known: list[str],
                 max_chats: int = 10, settle: float = 1.2, readback_seconds: float = 10.0) -> list[dict]:
    """Open unread sessions to mark them read; never types in the chat draft or sends.

    A session absent from the bounded list scan can be opened through the
    existing exact, unique contact-search workflow. Text only enters search.

    ``targets`` are ``{'username', 'name', 'kind'}`` dicts, kind ``chat`` (verified by
    the chat title) or ``entry`` (折叠的聊天 / 公众号 / 服务号 folders: only the row is
    clicked; a WeChatAppEx window it may pop is closed at once; ``back`` returns
    to the main list afterwards). ``readback(username)``
    returns the archived unread count; each click is proven by it reaching 0.
    Stops at a security/offline prompt. Results carry ``status`` per target.
    """
    from .window import appex_windows, AppExWindowOpened
    results = []
    for target in targets[:max_chats]:
        name, started = target['name'], time.monotonic()
        result = {**target, 'status': 'skipped'}
        results.append(result)
        row = find_list_row(context, name, known)
        if row is None:
            if target.get('kind', 'chat') != 'chat':
                result['status'] = 'not_visible'
                continue
            if target['username'].endswith('@openim'):
                open_chat(context, name, allow_corporate_suffix=True)
            else:
                open_chat(context, name)
            result['opened_via'] = 'unique_search'
        else:
            context.click_box(context.main_frame, _box(row))
        time.sleep(settle)
        context.observe()
        try:
            context.windows.guard_appex()
        except AppExWindowOpened as exc:
            result['appex_closed'] = str(exc)
            time.sleep(1.0)
            context.windows.appex_baseline = appex_windows()
        context.observe()
        _check_list_safe(context)
        if target.get('kind', 'chat') == 'chat':
            title = chat_title(context)
            if not (is_title(title, name) or title_matches(title, name)):
                result.update(status='wrong_chat', title=title)
                raise SceneNotFound(f'点开的是「{title}」，不是「{name}」，已停止', context.frames)
        deadline = time.monotonic() + readback_seconds
        unread = readback(target['username'])
        while unread and time.monotonic() < deadline:
            time.sleep(1.0)
            unread = readback(target['username'])
        result.update(status='cleared' if not unread else 'still_unread', unread_after=unread,
                      seconds=round(time.monotonic() - started, 1))
        if target.get('back'):
            leave_moments(context)  # a folder entry replaced the session list; the chat nav icon restores it
    return results
