"""朋友圈 write actions: publish, like, comment.

Each action reaches the exact control it needs, proves it from fresh frames
and clicks the committing button (发表 / 赞 / 发送) at most once. With
``dry_run=True`` everything up to that button is done and proven, then undone
(draft discarded with 不保留, menu closed, typed comment cleared), so the
flow can be exercised against the live account without publishing anything.
Delivery itself is proven by the caller's sns.db readback.

* publisher: right-click the timeline camera -> 发表文字 / 选照片或视频 (the
  native 选择文件 dialog is filled through its own edit control) -> the
  ``朋友圈`` publisher window; 谁可以看 is set before any text goes in.
* post menu: a post's ``··`` button sits on its time footer at the right
  edge; it opens a ``赞 | 评论`` popover (``取消`` instead of ``赞`` when
  already liked) whose row must match the clicked footer.
"""
from __future__ import annotations

from pathlib import Path
import time
import unicodedata

import win32con

from .actions import (SendOnce, _box, _check_safe, _wait_popup, frame_moved, gui_entry, media_blocks,
                      open_moments, parse_moments_page, MOMENTS_LEFT)
from .context import SceneNotFound, WeChatContext
from .window import WindowFrame, require_gui_lease

CAMERA_RIGHT, CAMERA_Y = 80, 56  # timeline camera icon: client px from the right edge / top
DOTS_RIGHT = 74  # a post's ·· button: client px from the right edge, on its footer line
MENU_TEXT, MENU_IMAGES = '发表文字', '选照片或视频'
VISIBILITY = {'private': '私密', 'public': '公开'}
MAX_IMAGES = 9
IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg'}


def compact(text: str, size: int | None = None) -> str:
    """Letters and digits only: OCR mixes full/half-width punctuation and drops spaces."""
    kept = ''.join(ch for ch in unicodedata.normalize('NFKC', str(text or '')) if unicodedata.category(ch)[0] in 'LN')
    return kept if size is None else kept[:size]


def _lines(context: WeChatContext, frame: WindowFrame, box=None) -> dict[str, dict]:
    return {line['text'].strip(): line for line in context.ocr(frame, box)}


def is_publisher(context: WeChatContext, frame: WindowFrame) -> bool:
    texts = _lines(context, frame)
    return frame.title == '朋友圈' and not frame.main and '发表' in texts and '取消' in texts


def publisher_frame(context: WeChatContext) -> WindowFrame | None:
    return next((frame for frame in context.popup_frames() if is_publisher(context, frame)), None)


# -- publisher ---------------------------------------------------------------

def _file_dialog_edit(dialog: int) -> int:
    import win32gui
    edits = []
    win32gui.EnumChildWindows(dialog, lambda hwnd, _: edits.append(hwnd) if win32gui.GetClassName(hwnd) == 'Edit' else None, None)
    if not edits:
        raise SceneNotFound('选择文件对话框没有文件名输入框', [])
    return edits[0]  # the 文件名(N) combo's edit comes first; the address bar edit is created later


def choose_files(context: WeChatContext, images: list[Path], *, timeout: float = 6.0) -> None:
    """Fill the native 选择文件 dialog with ``images`` (one folder) and press 打开 through its controls."""
    import win32gui
    require_gui_lease()
    dialog = _wait_popup(context, lambda frame: frame.cls == '#32770' and frame.title == '选择文件', timeout)
    if dialog is None:
        raise SceneNotFound('未出现「选择文件」对话框', context.frames)
    context.windows._require_owned(dialog.hwnd)
    folders = {path.parent for path in images}
    if len(folders) != 1:
        raise ValueError('朋友圈图片须在同一目录')
    edit, ok = _file_dialog_edit(dialog.hwnd), win32gui.GetDlgItem(dialog.hwnd, win32con.IDOK)
    names = str(images[0]) if len(images) == 1 else ' '.join(f'"{path.name}"' for path in images)
    if len(images) > 1:  # quoted names resolve against the current folder: enter it first
        win32gui.SendMessage(edit, win32con.WM_SETTEXT, 0, str(images[0].parent))
        win32gui.SendMessage(ok, win32con.BM_CLICK, 0, 0)
        time.sleep(1.0)
    win32gui.SendMessage(edit, win32con.WM_SETTEXT, 0, names)
    win32gui.SendMessage(ok, win32con.BM_CLICK, 0, 0)


def draft_tiles(context: WeChatContext, publisher: WindowFrame) -> list[dict]:
    """Image tiles, then the + tile, between the text area and the rows below them, in reading order.

    Nine tiles push AI 帮写 and 提醒谁看 out of the fixed-size window; 发表 always stays.
    """
    below = [line['y'] for text, line in _lines(context, publisher).items()
             if '帮写' in text or text in ('提醒谁看', '发表')]
    bottom = int(min(below, default=publisher.size[1] - 90)) - 8
    blocks = media_blocks(publisher.image, (40, 140, publisher.size[0] - 80, bottom - 140), min_side=80)
    return sorted((block for block in blocks if block['w'] < 140 and block['h'] < 140),
                  key=lambda block: (block['y'] // 40, block['x']))


def check_tiles(context: WeChatContext, publisher: WindowFrame, count: int) -> list[dict]:
    tiles = draft_tiles(context, publisher)
    expected = count + (count < MAX_IMAGES)  # the + tile shows below the 9-image limit
    if len(tiles) != expected:
        raise SceneNotFound(f'发表窗口显示 {len(tiles)} 个图块，应为 {count} 张图'
                            f'{"加 + 号" if count < MAX_IMAGES else ""}', [publisher])
    return tiles


def add_images(context: WeChatContext, publisher: WindowFrame, images: list[Path], total: int, *,
               timeout: float = 8.0) -> WindowFrame:
    """The + tile -> 选择文件 -> ``images``; proven by the tile count reaching ``total``."""
    plus = check_tiles(context, publisher, total - len(images))[-1]
    if plus['std'] > 20:
        raise SceneNotFound('最后一个图块不是 + 号', [publisher])
    context.click_box(publisher, (plus['x'], plus['y'], plus['w'], plus['h']))
    choose_files(context, images)

    def added(ctx):
        frame = publisher_frame(ctx)
        return frame if frame is not None and len(draft_tiles(ctx, frame)) == total + (total < MAX_IMAGES) else None
    return context.wait_until(added, timeout=timeout, message=f'追加图片后图块数不是 {total}')


def open_publisher(context: WeChatContext, images: list[Path], *, timeout: float = 8.0) -> WindowFrame:
    """From the timeline: camera menu -> publisher window, images attached and counted."""
    if publisher_frame(context) is not None:
        raise RuntimeError('已有未关闭的朋友圈发表窗口，不覆盖')
    frame = context.main_frame
    context.windows.click(frame.hwnd, frame.size[0] - CAMERA_RIGHT, CAMERA_Y, button='right')
    menu = _wait_popup(context, lambda item: {MENU_TEXT, MENU_IMAGES} <= set(_lines(context, item)))
    if menu is None:
        raise SceneNotFound('右击相机后未出现「发表文字 / 选照片或视频」菜单', context.frames)
    context.click_box(menu, _box(_lines(context, menu)[MENU_IMAGES if images else MENU_TEXT]))
    if images:
        choose_files(context, images)
    publisher = _wait_popup(context, lambda item: is_publisher(context, item), timeout)
    if publisher is None:
        raise SceneNotFound('未出现朋友圈发表窗口', context.frames)
    if images:
        check_tiles(context, publisher, len(images))
    return publisher


def set_visibility(context: WeChatContext, publisher: WindowFrame, visibility: str, *, timeout: float = 4.0) -> WindowFrame:
    """谁可以看 -> 公开/私密 -> 确定; proven by the label next to 谁可以看."""
    label = VISIBILITY[visibility]
    row = _lines(context, publisher)['谁可以看']

    def current(frame: WindowFrame) -> str:
        right = [line for line in context.ocr(frame) if abs(line['y'] - row['y']) < 14 and line['x'] > row['x'] + 60]
        return compact(''.join(line['text'] for line in right))
    if current(publisher) == label:
        return publisher
    context.click_box(publisher, _box(row))
    picker = _wait_popup(context, lambda frame: '仅自己可见' in _lines(context, frame) and frame.hwnd != publisher.hwnd, timeout)
    if picker is None:
        raise SceneNotFound('未出现「谁可以看」选项', context.frames)
    options = _lines(context, picker)
    context.click_box(picker, _box(options[label]))
    time.sleep(0.4)
    context.observe()
    picker = next((frame for frame in context.popup_frames() if frame.hwnd == picker.hwnd), None)
    if picker is None:
        raise SceneNotFound('选项窗口提前关闭', context.frames)
    context.click_box(picker, _box(_lines(context, picker)['确定']))
    publisher = context.wait_until(lambda ctx: (frame := publisher_frame(ctx)) and current(frame) == label and frame,
                                   timeout=timeout, message=f'「谁可以看」未变为「{label}」')
    return publisher


def fill_text(context: WeChatContext, publisher: WindowFrame, text: str, *, timeout: float = 4.0) -> WindowFrame:
    """Type single-line ``text`` into the empty 这一刻的想法 area; proven by its first characters."""
    lines = _lines(context, publisher)
    placeholder = next((line for key, line in lines.items() if key.startswith('这一刻的想法')), None)
    if placeholder is None:
        raise RuntimeError('发表窗口的文字区不是空的，不覆盖')
    context.click_box(publisher, _box(placeholder))
    context.windows.type_text(publisher.hwnd, text)
    key = compact(text, 8)

    def shown(ctx):
        frame = publisher_frame(ctx)
        top = [line for line in ctx.ocr(frame, (0, 0, frame.size[0], 140))] if frame else []
        return frame if any(compact(line['text']).startswith(key) for line in top) else None
    return context.wait_until(shown, timeout=timeout, message='打字后文字区未显示正文，拒绝发表')


def close_publisher(context: WeChatContext, publisher: WindowFrame, *, timeout: float = 4.0) -> None:
    """取消, then 不保留 when WeChat offers to keep the draft; proven by the window closing."""
    context.click_box(publisher, _box(_lines(context, publisher)['取消']))
    keep = _wait_popup(context, lambda frame: '不保留' in _lines(context, frame), 2.0)
    if keep is not None:
        context.click_box(keep, _box(_lines(context, keep)['不保留']))
    context.wait_until(lambda ctx: publisher_frame(ctx) is None, timeout=timeout, message='发表窗口未关闭')


@gui_entry
def post_moment(context: WeChatContext, text: str, images: list[Path] = (), *, visibility: str = 'private',
                dry_run: bool = False, timeout: float = 15.0) -> dict:
    """Publish one 朋友圈 post: optional images (<= 9, one folder), single-line text, 公开/私密.

    Visibility is set before the text is typed. ``committed`` follows the one
    发表 click; the publisher closing proves WeChat took it, the caller proves
    the post by sns.db readback.
    """
    images = [Path(path) for path in images]
    if '\n' in text or (not text.strip() and not images):
        raise ValueError('正文须为单行；纯文字动态正文不能为空')
    if visibility not in VISIBILITY:
        raise ValueError(f'visibility 只支持 {sorted(VISIBILITY)}')
    if len(images) > MAX_IMAGES or any(not path.is_file() or path.suffix.lower() not in IMAGE_SUFFIXES for path in images):
        raise ValueError(f'图片须为最多 {MAX_IMAGES} 个已存在的 png/jpg 文件')
    send, publisher = SendOnce(), None
    try:
        open_moments(context)
        # from the second row of tiles on WeChat collapses the 谁可以看 row to zero height,
        # so it is set while only the first image is attached; the rest come through +
        publisher = open_publisher(context, images[:1])
        publisher = set_visibility(context, publisher, visibility)
        if len(images) > 1:
            publisher = add_images(context, publisher, images[1:], len(images))
        if text.strip():
            publisher = fill_text(context, publisher, text)
        if dry_run:
            close_publisher(context, publisher)
            return {'committed': False, 'dry_run': True, 'visibility': visibility, 'images': len(images)}
        _check_safe(context)
        send(lambda: context.click_box(publisher, _box(_lines(context, publisher)['发表'])))
        context.wait_until(lambda ctx: publisher_frame(ctx) is None, timeout=timeout, message='点击发表后发表窗口未关闭')
        return {'committed': True, 'visibility': visibility, 'images': len(images)}
    except Exception as exc:
        exc.committed = send.clicked
        if publisher is not None and not send.clicked:
            context.observe()
            frame = publisher_frame(context)
            if frame is not None:
                close_publisher(context, frame)
        raise


# -- like / comment ----------------------------------------------------------

def same_post(post: dict, author: str, text: str) -> bool:
    """Author equal and text prefix-equal after compaction (OCR shows only the first lines)."""
    if compact(post['author']) != compact(author):
        return False
    shown, wanted = compact(post['text'], 24), compact(text, 24)
    return bool(shown) and (shown.startswith(wanted) or wanted.startswith(shown)) if wanted else not shown


def find_post(context: WeChatContext, author: str, text: str, *, max_pages: int = 8, settle: float = 1.2) -> dict:
    """Scroll the open timeline until exactly one fully visible post matches; its footer y included."""
    def visible(ctx) -> list[dict]:
        frame = ctx.main_frame
        pane = (MOMENTS_LEFT, 0, frame.size[0] - MOMENTS_LEFT, frame.size[1])
        hits = [post for post in parse_moments_page(frame.image, ctx.ocr(frame, pane))
                if same_post(post, author, text) and post['footer_y'] < frame.size[1] - 140]
        if len(hits) > 1:
            raise SceneNotFound(f'时间线上有 {len(hits)} 条像「{author}」的动态，不猜测', ctx.frames)
        return hits

    previous = None
    for _page in range(max_pages + 1):
        _check_safe(context)
        hits = visible(context)
        # a freshly opened timeline still loads and shifts: the footer must hold still
        for _check in range(4):
            if not hits:
                break
            last = hits[0]
            time.sleep(settle)
            context.observe()
            hits = visible(context)
            if hits and abs(last['footer_y'] - hits[0]['footer_y']) <= 3:
                return hits[0]
        if hits:
            raise SceneNotFound(f'「{author}」的动态位置一直在变，未点击', context.frames)
        frame = context.main_frame
        if previous is not None and not frame_moved(previous, frame.image):
            break
        previous = frame.image
        for _ in range(5):
            context.windows.scroll(frame.hwnd, (MOMENTS_LEFT + frame.size[0]) / 2, frame.size[1] * 0.6, -120)
            time.sleep(0.2)
        time.sleep(settle)
        context.observe()
    raise SceneNotFound(f'时间线上找不到「{author}」的这条动态', context.frames)


def open_post_menu(context: WeChatContext, post: dict, *, timeout: float = 3.0) -> WindowFrame:
    """Click the post's ·· and return its 赞/评论 popover, proven to sit on that footer row."""
    frame = context.main_frame
    context.windows.click(frame.hwnd, frame.size[0] - DOTS_RIGHT, post['footer_y'])
    row_y = frame.client[1] + post['footer_y'] * (frame.client[3] - frame.client[1]) / frame.size[1]

    def menu(item: WindowFrame) -> bool:
        texts = _lines(context, item)
        return (item.cls.endswith('ToolSaveBits') and '评论' in texts and ('赞' in texts or '取消' in texts)
                and abs((item.client[1] + item.client[3]) / 2 - row_y) < 30)
    popover = _wait_popup(context, menu, timeout)
    if popover is None:
        raise SceneNotFound('点击 ·· 后未在这条动态旁出现「赞 / 评论」', context.frames)
    return popover


def _close_menu(context: WeChatContext, popover: WindowFrame) -> None:
    context.windows.key(popover.hwnd, win32con.VK_ESCAPE)
    context.wait_until(lambda ctx: all(frame.hwnd != popover.hwnd for frame in ctx.popup_frames()),
                       timeout=3.0, message='「赞 / 评论」菜单未关闭')


@gui_entry
def like_moment(context: WeChatContext, author: str, text: str, *, dry_run: bool = False, max_pages: int = 8) -> dict:
    """Like the unique timeline post of ``author`` starting with ``text``; ``already`` when liked before."""
    send = SendOnce()
    try:
        open_moments(context)
        post = find_post(context, author, text, max_pages=max_pages)
        popover = open_post_menu(context, post)
        texts = _lines(context, popover)
        if '取消' in texts or dry_run:
            _close_menu(context, popover)
            return {'committed': False, 'already': '取消' in texts, 'dry_run': dry_run, 'post': post}
        send(lambda: context.click_box(popover, _box(texts['赞'])))
        return {'committed': True, 'already': False, 'post': post}
    except Exception as exc:
        exc.committed = send.clicked
        raise


def comment_box(context: WeChatContext, post: dict) -> dict | None:
    """The inline comment box under ``post``: its 发送 button line, or None."""
    frame = context.main_frame
    lines = context.ocr(frame, (MOMENTS_LEFT, post['footer_y'], frame.size[0] - MOMENTS_LEFT, 220))
    return next((line for line in lines if line['text'].strip() == '发送'), None)


@gui_entry
def comment_moment(context: WeChatContext, author: str, text: str, comment: str, *, dry_run: bool = False,
                   max_pages: int = 8, timeout: float = 4.0) -> dict:
    """Comment single-line ``comment`` on the unique post of ``author`` starting with ``text``."""
    if not comment.strip() or '\n' in comment:
        raise ValueError('评论须为非空单行文本')
    send, typed = SendOnce(), False
    try:
        open_moments(context)
        post = find_post(context, author, text, max_pages=max_pages)
        popover = open_post_menu(context, post)
        context.click_box(popover, _box(_lines(context, popover)['评论']))
        context.wait_until(lambda ctx: comment_box(ctx, post), timeout=timeout, message='点击评论后未出现评论框')
        typed = True
        context.windows.type_text(context.windows.main_hwnd, comment)
        key = compact(comment, 8)

        def shown(ctx):
            frame = ctx.main_frame
            lines = ctx.ocr(frame, (MOMENTS_LEFT, post['footer_y'], frame.size[0] - MOMENTS_LEFT, 220))
            return any(compact(line['text']).startswith(key) for line in lines) and comment_box(ctx, post)
        button = context.wait_until(shown, timeout=timeout, message='打字后评论框未显示内容，拒绝发送')
        if dry_run:
            clear_comment(context, post)
            return {'committed': False, 'dry_run': True, 'post': post}
        send(lambda: context.click_box(context.main_frame, _box(button)))
        context.wait_until(lambda ctx: not comment_box(ctx, post), timeout=timeout, message='点击发送后评论框未收起')
        return {'committed': True, 'post': post}
    except Exception as exc:
        exc.committed = send.clicked
        if typed and not send.clicked:
            clear_comment(context, post)
        raise


def clear_comment(context: WeChatContext, post: dict) -> None:
    """Select-all + Delete in the focused comment box; proven by the 评论 placeholder."""
    hwnd = context.windows.main_hwnd
    context.windows.key(hwnd, ord('A'), ctrl=True)
    context.windows.key(hwnd, win32con.VK_DELETE)

    def empty(ctx):
        frame = ctx.main_frame
        lines = ctx.ocr(frame, (MOMENTS_LEFT, post['footer_y'], frame.size[0] - MOMENTS_LEFT, 220))
        return any(line['text'].strip() == '评论' for line in lines)
    context.wait_until(empty, timeout=3.0, message='评论框未清空')
