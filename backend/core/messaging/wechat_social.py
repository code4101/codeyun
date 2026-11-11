"""朋友圈 and 公众号 actions of one WeChat account, GUI executed and archive proven.

Write actions (:func:`post_moment`, :func:`like_moment`, :func:`comment_moment`)
hold ``DESKTOP_GUI_RESOURCE`` only for the GUI part, click the committing
button at most once, then prove the effect from the account's sns.db snapshot
(``sync_account_moments``): the own post / own like / own comment appearing on
the matching archived moment. ``dry_run=True`` exercises the whole GUI path up
to that button and undoes it. A timeout after the click is ``unconfirmed``,
never a reason to click again.

Read actions (:func:`read_official_history`, :func:`read_official_article_gui`)
open a followed 公众号's 查看历史消息 page in WeChat's own browser, read it
through UIA and close it again. Article text read this way is cached through
``wechat_articles.record_browser_article`` so ``read_article`` reuses it.
"""
from __future__ import annotations

import logging
from pathlib import Path
import re
import shutil
import threading
import time
import uuid
from typing import Any, Callable

from backend.core.runtime.resource_leases import DESKTOP_GUI_RESOURCE, hold_resource

logger = logging.getLogger(__name__)


def retain_scene_failure(error: Exception, owner: str) -> str | None:
    """Save the already observed scene before cleanup; eight bounded rotating slots.

    This performs no fresh GUI observation. Reusing fixed filenames bounds the
    cache even when repeated failures occur; metadata names only current frames.
    """
    frames = getattr(error, 'frames', None)
    if not frames:
        return None
    import json
    from PIL import Image
    from backend.core.temp_paths import codeyun_temp_root
    root = codeyun_temp_root('wechat-gui-failures') / f'slot-{int(time.time()) % 8}'
    root.mkdir(parents=True, exist_ok=True)
    items = []
    for index, frame in enumerate(frames[:4]):
        image = Image.fromarray(frame.image[:, :, :3][:, :, ::-1])
        image.thumbnail((1024, 768))
        path = root / f'frame-{index}.jpg'
        image.save(path, quality=75)
        items.append({'hwnd': frame.hwnd, 'title': frame.title, 'class': frame.cls,
                      'main': frame.main, 'path': str(path)})
    path = root / 'failure.json'
    path.write_text(json.dumps({'observed_at': time.time(), 'owner': owner,
        'error': str(error)[:2000], 'frames': items}, ensure_ascii=False), encoding='utf-8')
    return str(path)


class _CancellationSignal:
    """Event interface for durable job cancellation, without a polling thread.

    The callback's original exception propagates, preserving the job runtime's
    cancellation type instead of converting it into a generic GUI failure.
    """
    def __init__(self, event, check):
        self.event, self.check = event, check

    def is_set(self):
        self.check()
        return self.event.is_set()

    def wait(self, timeout):
        if self.is_set():
            return True
        self.event.wait(timeout)
        return self.is_set()


def _run_gui(sender_account_id: str, owner: str, action: Callable, *, stop_event: threading.Event | None = None,
             appex: bool = False, cancel_check: Callable | None = None) -> Any:
    """``action(context)`` on the verified account's windows; back on the chat tab afterwards."""
    from pyxllib.autogui.wechat_accounts import check_account
    from backend.core.devices.ui_automation import ensure_ui_automation_thread_context
    from backend.core.messaging.wechat_vision import actions
    from backend.core.messaging.wechat_vision.context import WeChatContext
    from backend.core.messaging.wechat_vision.window import WeChatWindows

    stop = stop_event or threading.Event()
    if cancel_check:
        stop = _CancellationSignal(stop, cancel_check)
    with hold_resource(DESKTOP_GUI_RESOURCE, f'{owner}:{sender_account_id}', stop_event=stop) as lease:
        checked = check_account(sender_account_id, [])
        lease.check()
        with ensure_ui_automation_thread_context(), \
                WeChatWindows.open(sender_account_id, pid=checked["sender"]["pid"], stop_event=stop) as windows:
            context = WeChatContext(windows)
            try:
                if appex:
                    with windows.appex_pages():
                        return action(context)
                return action(context)
            except Exception as exc:
                try:
                    if evidence := retain_scene_failure(exc, owner):
                        exc.add_note(f'GUI 失败现场：{evidence}')
                        logger.warning('微信 GUI 失败现场：%s', evidence)
                except Exception:
                    logger.warning('保存微信 GUI 失败现场异常', exc_info=True)
                raise
            finally:
                try:
                    actions.leave_moments(context)
                except Exception:  # never mask the action's own outcome
                    logger.warning('回到聊天列表失败', exc_info=True)


# -- archive readback ----------------------------------------------------------

def archived_moments(sender_account_id: str, *, limit: int = 80) -> list[dict]:
    """Sync the account's sns.db snapshot, then its latest archived moments with likes/comments."""
    from pyxllib.autogui.wechat_accounts import get_account_storage
    from sqlalchemy import or_
    from sqlmodel import Session, select
    from backend.db import engine
    from backend.models import WeChatMoment
    from backend.core.wechat_moments import sync_account_moments

    sync_account_moments(get_account_storage(sender_account_id), download_media=False)
    with Session(engine) as session:
        rows = session.exec(select(WeChatMoment).where(or_(
            WeChatMoment.account_key == sender_account_id,
            WeChatMoment.account_key.startswith(sender_account_id + '_'),
        )).order_by(WeChatMoment.published_at.desc()).limit(limit)).all()
    return [{'moment_id': row.moment_id, 'author_username': row.author_username,
             'author': row.author_nickname, 'text': row.content_text, 'published_at': row.published_at,
             'likes': list(row.likes_json or []), 'comments': list(row.comments_json or [])} for row in rows]


def wait_archive(sender_account_id: str, predicate: Callable[[dict], bool], *, timeout: float = 90.0,
                 interval: float = 5.0) -> dict | None:
    """First archived moment satisfying ``predicate`` within ``timeout``; None when it never shows."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            row = next((row for row in archived_moments(sender_account_id) if predicate(row)), None)
        except Exception:
            logger.warning('朋友圈归档回读失败', exc_info=True)
            row = None
        if row is not None or time.monotonic() >= deadline:
            return row
        time.sleep(interval)


def _same_moment(row: dict, author: str, text: str) -> bool:
    from backend.core.messaging.wechat_vision.moments import same_post
    return same_post({'author': row['author'], 'text': row['text']}, author, text)


# -- 朋友圈 --------------------------------------------------------------------

def _stage_images(images: list[str | Path]) -> tuple[list[Path], Path | None]:
    """Copy images into one fresh folder with plain names (the file dialog takes one folder)."""
    from backend.core.temp_paths import codeyun_temp_root
    paths = [Path(path) for path in images]
    if not paths:
        return [], None
    folder = codeyun_temp_root('wechat-moments-upload', uuid.uuid4().hex[:12])
    staged = []
    for index, path in enumerate(paths, 1):
        if not path.is_file():
            raise ValueError(f'图片不存在：{path}')
        target = folder / f'{index:02d}{path.suffix.lower()}'
        shutil.copyfile(path, target)
        staged.append(target)
    return staged, folder


def post_moment(text: str, images: list[str | Path] = (), *, sender_account_id: str, visibility: str = 'private',
                dry_run: bool = False, confirm_timeout: float = 90.0,
                stop_event: threading.Event | None = None) -> dict:
    """Publish a 朋友圈 post (single-line text, up to 9 png/jpg, ``private`` or ``public``).

    Defaults to ``private`` (仅自己可见). ``confirmed`` means the own post with
    this text appeared in the sns.db archive after the click.
    """
    from backend.core.messaging.wechat_vision import moments
    started = time.time()
    staged, folder = _stage_images(list(images))
    try:
        result = _run_gui(sender_account_id, 'wechat-post-moment', lambda context: moments.post_moment(
            context, text, staged, visibility=visibility, dry_run=dry_run), stop_event=stop_event)
    finally:
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
    if dry_run:
        return result
    wanted = moments.compact(text)
    row = wait_archive(sender_account_id, lambda row: row['author_username'] == sender_account_id
                       and moments.compact(row['text']) == wanted and row['published_at'] >= started - 120,
                       timeout=confirm_timeout)
    return {**result, 'confirmed': row is not None, 'moment_id': row['moment_id'] if row else None}


def like_moment(author: str, text: str, *, sender_account_id: str, dry_run: bool = False,
                confirm_timeout: float = 60.0, stop_event: threading.Event | None = None) -> dict:
    """Like the timeline post of ``author`` (nickname as shown) whose text starts with ``text``."""
    from backend.core.messaging.wechat_vision import moments
    result = _run_gui(sender_account_id, 'wechat-like-moment', lambda context: moments.like_moment(
        context, author, text, dry_run=dry_run), stop_event=stop_event)
    if not result['committed']:
        return result
    row = wait_archive(sender_account_id, lambda row: _same_moment(row, author, text) and any(
        like.get('username') == sender_account_id for like in row['likes']), timeout=confirm_timeout)
    return {**result, 'confirmed': row is not None, 'moment_id': row['moment_id'] if row else None}


def comment_moment(author: str, text: str, comment: str, *, sender_account_id: str, dry_run: bool = False,
                   confirm_timeout: float = 60.0, stop_event: threading.Event | None = None) -> dict:
    """Comment single-line ``comment`` on the timeline post of ``author`` starting with ``text``."""
    from backend.core.messaging.wechat_vision import moments
    result = _run_gui(sender_account_id, 'wechat-comment-moment', lambda context: moments.comment_moment(
        context, author, text, comment, dry_run=dry_run), stop_event=stop_event)
    if not result['committed']:
        return result
    wanted = moments.compact(comment)
    row = wait_archive(sender_account_id, lambda row: _same_moment(row, author, text) and any(
        item.get('username') == sender_account_id and moments.compact(item.get('content')) == wanted
        for item in row['comments']), timeout=confirm_timeout)
    return {**result, 'confirmed': row is not None, 'moment_id': row['moment_id'] if row else None}


# -- 公众号 --------------------------------------------------------------------

def validate_official_target(name: str, username: str | None, max_items: int, *, limit: int = 10) -> None:
    """Reject incomplete identities/counts before acquiring the desktop or opening pages."""
    if not isinstance(name, str) or not name.strip() or len(name) > 100:
        raise ValueError('公众号名称须为 1–100 个字符')
    if username is not None and (not isinstance(username, str) or not re.fullmatch(r'gh_[A-Za-z0-9]+', username)):
        raise ValueError('公众号身份须为已核验的 gh_ ID')
    if type(max_items) is not int or not 1 <= max_items <= limit:
        raise ValueError(f'max_items 须为 1–{limit}')


def inspect_official_account(name: str, *, sender_account_id: str, max_items: int = 3,
                             follow_username: str | None = None) -> dict:
    """Search a public account and read newest history with deterministic OCR/UIA.

    Passing its previously verified gh_ ID explicitly authorizes an idempotent follow.
    No agent is involved; ambiguous identities fail before clicking 关注.
    """
    from backend.core.messaging.wechat_vision import official
    validate_official_target(name, follow_username, max_items, limit=20)
    def action(context):
        page = official.search_official_profile(context, name)
        identity = official.profile_identity(page)
        if follow_username:
            identity = official.ensure_followed(context, page, follow_username)
        return {**identity, 'items': official.read_history(context, page, max_items=max_items),
                'transport': 'wechat-ocr-uia'}
    return _run_gui(sender_account_id, 'wechat-official-inspect', action, appex=True)


def read_latest_official_articles(name: str, *, sender_account_id: str,
                                  expected_username: str, max_items: int = 3,
                                  cancel_check: Callable | None = None, progress: Callable | None = None) -> dict:
    """Read newest article bodies through deterministic GUI, pinning the gh_ identity.

    Each title is opened from its verified profile, full UIA text is cached through
    the normal article provider. Windows opened by this run are always closed.
    After at least one cached article, a later read failure returns complete=False
    with its error and pending_titles. Initial failures and cancellation still raise.
    """
    from backend.core.messaging.wechat_vision import official
    from backend.core.messaging.wechat_articles import fetch_url, record_browser_article
    validate_official_target(name, expected_username, max_items)
    if expected_username is None:
        raise ValueError('读取最新文章必须指定已核验的 gh_ ID')
    if cancel_check:
        cancel_check()
    def action(context):
        page = official.search_official_profile(context, name)
        identity = official.profile_identity(page)
        if identity['username'] != expected_username:
            raise ValueError('公众号 ID 与预期不符')
        items = official.read_history(context, page, max_items=max_items)
        if not items:
            raise ValueError('公众号历史列表未读取到文章，无法确认最新文章')
        titles = [official.norm(item['title']) for item in items]
        if len(set(titles)) != len(titles):
            raise ValueError('历史列表存在同名文章，当前标题定位无法唯一核验，未打开文章')
        result = []
        for index, item in enumerate(items):
            if cancel_check:
                cancel_check()
            if progress:
                progress(index, len(items), item['title'])
            try:
                # read_history may have scrolled/virtualized the initial page.
                # Reopen even for the first title; never click stale UIA controls.
                page = official.search_official_profile(context, name)
                if official.profile_identity(page)['username'] != expected_username:
                    raise ValueError('公众号身份发生变化')
                article = official.open_history_article(context, page, item['title'])
                url = fetch_url(article['observed_url'])
                saved = record_browser_article(url, article['text'], observed_url=url,
                                                title=article['title'], scope=sender_account_id)
                result.append({**item, **saved})
            except InterruptedError:
                # Cancellation can originate inside a GUI/read provider, not
                # only from the explicit checks between articles.
                raise
            except Exception as exc:
                if not result:
                    raise
                if cancel_check:
                    cancel_check()  # provider/input cancellation must remain job cancellation
                # Earlier originals are already durably cached. Return their
                # manifest and stop; never silently claim the batch completed.
                evidence = None
                try:
                    evidence = retain_scene_failure(exc, 'wechat-official-latest')
                except Exception:
                    logger.warning('保存公众号批量读取失败现场异常', exc_info=True)
                return {**identity, 'articles': result, 'transport': 'wechat-ocr-uia',
                        'complete': False, 'requested_count': max_items,
                        'error': f'{type(exc).__name__}: {exc}'[:1000],
                        'pending_titles': [m['title'] for m in items[index:]],
                        **({'evidence_path': evidence} if evidence else {})}
        if progress:
            progress(len(items), len(items), '')
        return {**identity, 'articles': result, 'transport': 'wechat-ocr-uia',
                'complete': True, 'requested_count': max_items, 'pending_titles': []}
    return _run_gui(sender_account_id, 'wechat-official-latest', action, appex=True, cancel_check=cancel_check)

def read_official_history(name: str, *, sender_account_id: str, max_items: int = 20,
                          stop_event: threading.Event | None = None) -> dict:
    """Latest ``max_items`` entries (date, title, reads, likes) of followed 公众号 ``name``."""
    from backend.core.messaging.wechat_vision import official

    def action(context):
        page = official.open_official_profile(context, name)
        return official.read_history(context, page, max_items=max_items)
    items = _run_gui(sender_account_id, 'wechat-official-history', action, stop_event=stop_event, appex=True)
    return {'account': name, 'items': items, 'transport': 'wechat-appex-uia'}


def read_official_article_gui(name: str, title: str, *, sender_account_id: str,
                              stop_event: threading.Event | None = None) -> dict:
    """Open history article ``title`` of 公众号 ``name`` in WeChat's browser; cache and return its text.

    For articles the public reader cannot fetch (verification page) or that
    are no longer in the push archive. Session credentials in the observed URL
    are dropped before anything is stored.
    """
    from backend.core.messaging.wechat_articles import fetch_url, record_browser_article
    from backend.core.messaging.wechat_vision import official

    def action(context):
        page = official.open_official_profile(context, name)
        return official.open_history_article(context, page, title)
    article = _run_gui(sender_account_id, 'wechat-official-article', action, stop_event=stop_event, appex=True)
    url = fetch_url(article['observed_url'])
    saved = record_browser_article(url, article['text'], observed_url=url, title=article['title'],
                                   scope=sender_account_id)
    return {**saved, 'account': name}
