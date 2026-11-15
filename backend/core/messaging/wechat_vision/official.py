"""公众号 (official account) pages through deterministic WeChat OCR/UIA.

* :func:`open_official_profile` reaches a followed account by exact name:
  通讯录 -> 公众号、服务号 -> the unique row -> 查看历史消息. The profile opens in
  a WeChatAppEx (Chromium) window; the page is proven by its UIA document
  (``SubscriptionProfile/profile.html`` named after the account).
* :func:`read_history` reads the profile's message list from that document's
  UIA text (date, title, 阅读/赞 stats), scrolling to load older items.
* :func:`open_history_article` clicks one title and returns the article
  document: the mp.weixin.qq.com URL WeChat used and the full page text.

``search_official_profile`` also reaches accounts not yet followed;
``ensure_followed`` accepts an exact verified gh_ ID and confirms one follow.
No likes, shares or messages are sent. Callers run inside
``WeChatWindows.appex_pages()``, which closes every page opened here.
"""
from __future__ import annotations

from dataclasses import dataclass
from _ctypes import COMError
from urllib.parse import urlsplit, parse_qs
import re
import time
import unicodedata

from .actions import NAV_X, NAV_Y, _box, gui_entry
from .context import SceneNotFound, WeChatContext
from .window import raise_if_cancelled

LIST_RIGHT = 335  # contacts list column at the standard layout
FOLDER = '公众号、服务号'
HISTORY = '查看历史消息'
PROFILE_URL = 'weixin://resourceid/SubscriptionProfile/profile.html'
ARTICLE_HOST = 'https://mp.weixin.qq.com/'
SEARCH_URL = 'weixin://resourceid/Search/app.html'
DATE = re.compile(r'^(?:今天|昨天|前天|星期.|\d{1,2}月\d{1,2}日|\d{4}年\d{1,2}月\d{1,2}日)$')
DURATION = re.compile(r'^\d{1,2}:\d{2}(?::\d{2})?$')
STATS = re.compile(r'^阅读\s*([\d.]+万?\+?)(?:\s*赞\s*([\d.]+万?\+?))?')
LOADING = ('正在加载...', '正在加载…', '加载中...', '没有更多了')
PROFILE_TABS = ('全部',)  # first tab; the others vary per account (文章/视频号/贴图...)
KIND_TAGS = {'文章', '视频号', '贴图', '图片', '视频', '音频', '音乐'}  # tab labels, and per-item type tags


def norm(text: str) -> str:
    """NFKC with every kind of space (UIA keeps \\xa0 and thin spaces) removed."""
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', str(text or '')))


def profile_identity(page: PageText) -> dict:
    """Identity comes from the observed profile URL, never the search snippet."""
    query = parse_qs(urlsplit(page.url).query)
    username = query.get('userName', [''])[0]
    if not re.fullmatch(r'gh_[A-Za-z0-9]+', username):
        raise ValueError('公众号资料页缺少唯一 userName')
    return {'name': page.name, 'username': username,
            'followed': query.get('subscribed', [''])[0] == '1',
            'profile_text': [text for _, text in page.controls][:15]}


def _uia_controls(hwnd, document):
    import uiautomation as auto
    return [c for c, _ in auto.WalkControl(document, maxDepth=60)]


def _click_control(context, hwnd, control):
    point = _client_point(hwnd, control.BoundingRectangle)
    if point is None:
        raise SceneNotFound('目标控件不在可点击区域', context.frames)
    context.windows.appex_click(hwnd, *point)


def same_title_bounds(a: tuple, b: tuple) -> bool:
    """A cover's text and heading overlay: same line, >90% of the smaller rect overlaps."""
    if max(abs(a[1]-b[1]), abs(a[3]-b[3])) > 4:
        return False
    intersection = max(0, min(a[2], b[2])-max(a[0], b[0])) * max(0, min(a[3], b[3])-max(a[1], b[1]))
    area = min((a[2]-a[0])*(a[3]-a[1]), (b[2]-b[0])*(b[3]-b[1]))
    return area > 0 and intersection / area >= 0.9


@gui_entry
def search_official_profile(context: WeChatContext, name: str, *, timeout: float = 18) -> PageText:
    """搜一搜 -> exact named 公众号 card -> observed profile. No model calls or fixed click coordinates."""
    from . import actions
    actions.close_popups(context)
    context.observe()
    frame = context.main_frame
    box = actions.search_box_by_text(context.ocr(frame, (0, 0, frame.size[0] // 2, 100)))
    if box is None:
        raise SceneNotFound('未识别到微信主窗口搜索框', context.frames)
    context.click_box(frame, box)
    context.windows.type_text(context.windows.main_hwnd, name)

    def suggestion(ctx):
        popup = ctx.is_visible('搜索结果', update=True)
        if popup is None:
            return None
        lines = sorted(ctx.ocr(popup), key=lambda x: x['y'])
        header = next((x for x in lines if norm(x['text']) == '搜索网络结果'), None)
        end = next((x['y'] for x in lines if header and x['y'] > header['y']
                    and norm(x['text']) in (actions.CHAT_SECTIONS | actions.OTHER_SECTIONS)
                    and norm(x['text']) != '搜索网络结果'), float('inf'))
        hits = [x for x in lines if norm(x['text']) == norm(name) and header
                and header['y'] < x['y'] < end]
        return (popup, hits[0]) if len(hits) == 1 else None
    popup, row = context.wait_until(suggestion, timeout=timeout, message='未找到唯一搜一搜关键词行')
    context.click_box(popup, _box(row))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        raise_if_cancelled(context.windows)
        for hwnd in context.windows.appex_opened():
            doc = page_document(hwnd, SEARCH_URL)
            if doc is None:
                continue
            try:
                hits = [c for c in _uia_controls(hwnd, doc) if c.ControlTypeName == 'ButtonControl'
                        and re.match(r'^' + re.escape(name) + r'\s+公众号(?:\s|$)', str(c.Name or ''))]
            except COMError:
                continue  # Chromium 正在替换搜索结果控件树；只重读，不重复点击。
            if len(hits) > 1:
                raise SceneNotFound('搜一搜同名公众号不唯一', context.frames)
            if hits:
                _click_control(context, hwnd, hits[0])
                return wait_profile_page(context.windows, name, timeout=timeout)
        time.sleep(0.3)
    raise SceneNotFound('未出现唯一公众号搜索结果', context.frames)


def ensure_followed(context: WeChatContext, page: PageText, expected_username: str, *, timeout=12) -> dict:
    """Click 关注 once after exact identity verification; read back UI state, never blind retry."""
    identity = profile_identity(page)
    if identity['username'] != expected_username:
        raise ValueError('公众号 ID 与预期不符，未关注')
    doc = page_document(page.hwnd, PROFILE_URL)
    controls = _uia_controls(page.hwnd, doc)
    if any(norm(c.Name) == '已关注' for c in controls):
        return {**identity, 'followed': True, 'changed': False}
    buttons = [c for c in controls if c.ControlTypeName == 'ButtonControl' and norm(c.Name) == '关注']
    if len(buttons) != 1:
        raise SceneNotFound('未找到唯一关注按钮', context.frames)
    _click_control(context, page.hwnd, buttons[0])
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        raise_if_cancelled(context.windows)
        doc = page_document(page.hwnd, PROFILE_URL)
        if doc and any(norm(c.Name) == '已关注' for c in _uia_controls(page.hwnd, doc)):
            return {**identity, 'followed': True, 'changed': True}
        time.sleep(0.3)
    return {**identity, 'followed': None, 'changed': None, 'status': 'unconfirmed'}


def folder_accounts(lines: list[dict]) -> tuple[dict | None, list[dict]]:
    """The 公众号、服务号 header line and the account rows listed under it (expanded folder only).

    Rows sit right of their avatar (x >= 110); the A-Z index letters and the
    next folder header (``>企业微信联系人``) end the run.
    """
    column = sorted((line for line in lines if line['x'] < LIST_RIGHT), key=lambda line: line['y'])
    header = next((line for line in column if norm(line['text']).lstrip('>') == FOLDER), None)
    if header is None:
        return None, []
    rows = []
    for line in column:
        if line['y'] <= header['y'] + 10:
            continue
        text = line['text'].strip()
        if text.startswith('>') or norm(text) in ('联系人', '群聊', '标签'):
            break
        if line['x'] >= 110:
            rows.append(line)
    return header, rows


def _contacts_lines(context: WeChatContext) -> list[dict]:
    frame = context.main_frame
    return context.ocr(frame, (58, 0, LIST_RIGHT - 58, frame.size[1]))


@gui_entry
def open_official_row(context: WeChatContext, name: str, *, timeout: float = 6.0, max_pages: int = 4) -> None:
    """通讯录 -> expanded 公众号、服务号 -> click the unique row named ``name``; proven by 查看历史消息."""
    context.observe()
    context.windows.click(context.main_frame.hwnd, NAV_X, NAV_Y['contacts'])
    context.wait_until(lambda ctx: any(norm(line['text']) == '通讯录管理' for line in _contacts_lines(ctx)),
                       timeout=timeout, message='点击通讯录图标后未进入通讯录')
    header, rows = folder_accounts(_contacts_lines(context))
    if header is None:
        raise SceneNotFound(f'通讯录中没有「{FOLDER}」', context.frames)
    if not rows:  # collapsed: one click on its header expands it
        context.click_box(context.main_frame, _box(header))
        header, rows = context.wait_until(
            lambda ctx: (found := folder_accounts(_contacts_lines(ctx)))[1] and found,
            timeout=timeout, message=f'「{FOLDER}」未展开')
    for page in range(max_pages):
        hits = [row for row in rows if norm(row['text']) == norm(name)]
        if len(hits) > 1:
            raise SceneNotFound(f'「{name}」在公众号列表中有 {len(hits)} 行，不猜测', context.frames)
        if hits:
            break
        frame = context.main_frame
        if not rows or page == max_pages - 1:
            raise SceneNotFound(f'已关注的公众号中没有「{name}」', context.frames)
        for _ in range(5):
            context.windows.scroll(frame.hwnd, LIST_RIGHT / 2, frame.size[1] * 0.6, -120)
            time.sleep(0.1)
        time.sleep(0.6)
        context.observe()
        _header, rows = folder_accounts(_contacts_lines(context))
    context.click_box(context.main_frame, _box(hits[0]))

    def profile(ctx):
        frame = ctx.main_frame
        right = ctx.ocr(frame, (LIST_RIGHT, 0, frame.size[0] - LIST_RIGHT, frame.size[1] // 2))
        return (any(norm(line['text']) == norm(name) for line in right)
                and next((line for line in right if norm(line['text']) == HISTORY), None))
    context.wait_until(profile, timeout=timeout, message=f'右侧未出现「{name}」资料与「{HISTORY}」')


# -- UIA view of an AppEx page -------------------------------------------------

@dataclass
class PageText:
    hwnd: int
    name: str
    url: str
    controls: list  # (control, text) of TextControls in document order


def _documents(hwnd: int) -> list:
    import uiautomation as auto
    return [control for control, _depth in auto.WalkControl(auto.ControlFromHandle(hwnd), maxDepth=30)
            if control.ControlTypeName == 'DocumentControl']


def _document_url(document) -> str:
    try:
        pattern = document.GetValuePattern()
        return str(pattern.Value or '') if pattern else ''
    except Exception:
        return ''


def page_document(hwnd: int, prefix: str):
    """The visible UIA document of ``hwnd`` whose URL starts with ``prefix``; None while loading."""
    try:
        for document in _documents(hwnd):
            if _document_url(document).startswith(prefix) and not document.IsOffscreen:
                return document
    except COMError:
        return None  # 页面切换中的旧控件树已失效，由上层有界轮询重新读取。
    return None


def page_texts(hwnd: int, document) -> PageText:
    import uiautomation as auto
    name, url = str(document.Name or ''), _document_url(document)
    controls = []
    for control, _depth in auto.WalkControl(document, maxDepth=60):
        if control.ControlTypeName == 'TextControl':
            text = str(control.Name or '').strip()
            if text:
                controls.append((control, text))
    # A UIA node is a live proxy, not an immutable page. Reject a tree that
    # navigated while walking rather than joining controls from two pages.
    if str(document.Name or '') != name or _document_url(document) != url:
        raise COMError(-2147220991, '页面在读取期间已切换', None)
    return PageText(hwnd, name, url, controls)


def wait_profile_page(windows, name: str, *, timeout: float = 12.0) -> PageText:
    """The single AppEx page opened in this block showing ``name``'s profile document."""
    deadline = time.monotonic() + timeout
    while True:
        raise_if_cancelled(windows)
        opened = windows.appex_opened()
        for hwnd in opened:
            try:
                document = page_document(hwnd, PROFILE_URL)
                if document is not None and norm(document.Name) == norm(name):
                    page = page_texts(hwnd, document)
                    if any(norm(text) in PROFILE_TABS for _control, text in page.controls):
                        return page
            except COMError:
                continue  # Discard the entire stale tree; next bounded poll reacquires it.
        if time.monotonic() >= deadline:
            raise TimeoutError(f'未出现「{name}」的公众号主页（新 AppEx 窗口 {len(opened)} 个）')
        time.sleep(0.4)


def parse_history(texts: list[str]) -> list[dict]:
    """History items from the profile's text run, top-down.

    After the tabs (全部, then 文章/视频号/贴图... per account) each push is a
    date line followed by one or more titles, each title optionally followed by
    its 阅读/赞 line; a video adds a duration line and a 贴图 post a type tag
    before its title.
    """
    items, date, started = [], '', False
    for text in texts:
        flat, plain = norm(text), re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', text)).strip()
        if not started:
            started = flat == PROFILE_TABS[0]
            continue
        if DATE.match(flat):
            date = flat
        elif DURATION.match(flat) or flat in LOADING or flat in KIND_TAGS:
            continue
        elif match := STATS.match(plain):
            if items and 'reads' not in items[-1]:
                items[-1].update(reads=match.group(1), likes=match.group(2) or '', stats=plain)
        elif date:
            if items and items[-1]['date'] == date and items[-1]['title'] == plain and 'reads' not in items[-1]:
                continue  # a secondary article shows its title twice (cover caption + list line)
            items.append({'date': date, 'title': plain})
    return items


def _client_point(hwnd: int, rect) -> tuple[float, float] | None:
    """Client pixel of a UIA screen rect's center, None when outside the client area."""
    from backend.core.devices.window_capture_preview import get_capture_rect
    left, top, right, bottom = get_capture_rect(hwnd, 'client')
    x, y = (rect.left + rect.right) / 2 - left, (rect.top + rect.bottom) / 2 - top
    if rect.right <= rect.left or not (0 <= x < right - left and 40 <= y < bottom - top - 10):
        return None
    return x, y


def read_history(context: WeChatContext, page: PageText, *, max_items: int = 20,
                 max_scrolls: int = 12, settle: float = 1.2) -> list[dict]:
    """Up to ``max_items`` history items of an open profile page, wheel-scrolling for older ones."""
    from backend.core.devices.window_capture_preview import get_capture_rect
    items: list[dict] = parse_history([text for _control, text in page.controls])
    left, top, right, bottom = get_capture_rect(page.hwnd, 'client')
    stalled = 0
    for _ in range(max_scrolls):
        if len(items) >= max_items or stalled >= 2:
            break
        for _notch in range(6):
            context.windows.appex_scroll(page.hwnd, (right - left) / 2, (bottom - top) * 0.6, -120)
            time.sleep(0.1)
        time.sleep(settle)
        page = wait_profile_page(context.windows, page.name)
        more = parse_history([text for _control, text in page.controls])
        # UIA may expose only the current viewport. Merge identities across
        # scrolls; comparing page lengths loses equally sized virtual pages.
        previous_count = len(items)
        collected = {(item['date'], item['title']): item for item in items}
        for item in more:
            key = (item['date'], item['title'])
            collected[key] = {**collected.get(key, {}), **item}
        items = list(collected.values())
        stalled = stalled + 1 if len(items) == previous_count else 0
    return items[:max_items]


def wait_article(windows, hwnd: int, title: str, *, timeout: float = 15.0, stable: float = 1.0) -> dict:
    """Read one exact article, whether the click navigates the profile or opens another owned page."""
    deadline, last, since = time.monotonic() + timeout, None, 0.0
    observed = []
    while True:
        raise_if_cancelled(windows)
        matches, observed = [], []
        for handle in sorted(set(windows.appex_opened()) | {hwnd}):
            document = page_document(handle, ARTICLE_HOST) or page_document(handle, 'http://mp.weixin.qq.com/')
            if document is not None:
                try:
                    observed.append(str(document.Name or '')[:200])
                    if norm(document.Name) == norm(title):
                        matches.append(document)
                except COMError:
                    continue  # navigation replaced the control between reads
        if len(matches) > 1:
            raise ValueError(f'本次窗口中有多篇同名文章「{title}」，未猜测原文')
        if matches:
            document = matches[0]
            try:
                name, url = str(document.Name or ''), _document_url(document)
                text = document.GetTextPattern().DocumentRange.GetText(-1)
                same_page = norm(document.Name) == norm(name) and _document_url(document) == url
            except (COMError, AttributeError):
                text, same_page = '', False
            if same_page and norm(name) == norm(title) and url.startswith((ARTICLE_HOST, 'http://mp.weixin.qq.com/')):
                text = text.replace('￼', '').strip()
                signature = (name, url, text)
                if text and signature == last and time.monotonic() - since >= stable:
                    return {'title': unicodedata.normalize('NFKC', name).strip(),
                            'observed_url': url, 'text': unicodedata.normalize('NFKC', text)}
                if signature != last:
                    last, since = signature, time.monotonic()
            else:
                last = None
        if time.monotonic() >= deadline:
            detail = '；实际文章标题：' + '、'.join(observed) if observed else '；未出现可读文章文档'
            raise TimeoutError(f'文章「{title}」未在 {timeout:.0f} 秒内完整打开{detail}')
        time.sleep(0.4)


@gui_entry
def open_history_article(context: WeChatContext, page: PageText, title: str, *, max_scrolls: int = 12) -> dict:
    """Click the unique history title equal to ``title`` and return the article document."""
    for _ in range(max_scrolls + 1):
        hits = [control for control, text in page.controls if norm(text) == norm(title)]
        # Chromium may expose the same title twice at identical bounds (cover caption + heading).
        unique = {}
        for control in hits:
            rect = control.BoundingRectangle
            bounds = (rect.left, rect.top, rect.right, rect.bottom)
            if not any(same_title_bounds(bounds, previous) for previous in unique):
                unique[bounds] = control
        hits = list(unique.values())
        if len(hits) > 1:
            raise SceneNotFound(f'主页中有 {len(hits)} 篇「{title}」，位置 {list(unique)}，不猜测', context.frames)
        if hits:
            point = _client_point(page.hwnd, hits[0].BoundingRectangle)
            if point is not None:
                context.windows.appex_click(page.hwnd, *point)
                return wait_article(context.windows, page.hwnd, title)
            from backend.core.devices.window_capture_preview import get_capture_rect
            left, top, right, bottom = get_capture_rect(page.hwnd, 'client')
            down = hits[0].BoundingRectangle.top > bottom
            context.windows.appex_scroll(page.hwnd, (right - left) / 2, (bottom - top) / 2, -240 if down else 240)
        else:
            from backend.core.devices.window_capture_preview import get_capture_rect
            left, top, right, bottom = get_capture_rect(page.hwnd, 'client')
            for _notch in range(6):
                context.windows.appex_scroll(page.hwnd, (right - left) / 2, (bottom - top) * 0.6, -120)
                time.sleep(0.1)
        time.sleep(1.0)
        document = page_document(page.hwnd, PROFILE_URL)
        if document is None:
            raise SceneNotFound('公众号主页不见了', context.frames)
        page = page_texts(page.hwnd, document)
    raise SceneNotFound(f'主页中找不到「{title}」', context.frames)


@gui_entry
def open_official_profile(context: WeChatContext, name: str, *, timeout: float = 12.0) -> PageText:
    """Contacts row -> 查看历史消息 -> the profile page; call inside ``windows.appex_pages()``."""
    open_official_row(context, name)
    frame = context.main_frame
    right = context.ocr(frame, (LIST_RIGHT, 0, frame.size[0] - LIST_RIGHT, frame.size[1] // 2))
    history = [line for line in right if norm(line['text']) == HISTORY]
    if len(history) != 1:
        raise SceneNotFound(f'「{HISTORY}」命中 {len(history)} 处，未点击', context.frames)
    context.click_box(frame, _box(history[0]))
    return wait_profile_page(context.windows, name, timeout=timeout)
