"""Official-account (公众号/订阅号) pushes received by a WeChat account, read-only.

WeChat 4 stores subscription pushes in ``message/biz_message_0.db`` rather than
``message_0.db``, so the chat list never shows them. Pushes come from pyxllib
``WeChatDbStorage.list_biz_messages`` (decrypted snapshot, never the live DB);
each type-49/app-type-5 push is flattened into one row per article.
``refresh=True`` first publishes a fresh snapshot through ``sync_from_live``.
Full text: ``wechat_articles.read_article(row['url'])`` with the row's full
original URL, one article at a time.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
import xml.etree.ElementTree as ET

from pyxllib.autogui.wechat_db import WeChatDbStorage

APPMSG_TYPE = 49
ARTICLE_APP_TYPE = '5'


def _text(node: ET.Element | None, path: str) -> str:
    found = node.find(path) if node is not None else None
    return (found.text or '').strip() if found is not None else ''


def parse_article_push(xml_text: str) -> list[dict[str, Any]]:
    """Articles inside one ``<msg><appmsg type=5>`` push; [] for anything else."""
    start = xml_text.find('<msg')
    if start < 0:
        return []
    try:
        root = ET.fromstring(xml_text[start:])
    except ET.ParseError:
        return []
    appmsg = root.find('appmsg')
    if appmsg is None or _text(appmsg, 'type') != ARTICLE_APP_TYPE:
        return []
    category = appmsg.find('mmreader/category')
    account_name = _text(category, 'name')
    items = category.findall('item') if category is not None else []
    if not items:
        return [{'title': _text(appmsg, 'title'), 'digest': _text(appmsg, 'des'), 'summary': '',
                 'url': _text(appmsg, 'url'), 'cover': '', 'pub_time': 0,
                 'official_name': account_name, 'index': 0}]
    articles = []
    for index, item in enumerate(items):
        if _text(item, 'del_flag') not in ('', '0'):
            continue
        pub_time = _text(item, 'pub_time')
        articles.append({
            'title': _text(item, 'title') or _text(item, 'title_v2'),
            'digest': _text(item, 'digest'), 'summary': _text(item, 'summary'),
            'url': _text(item, 'url'), 'cover': _text(item, 'cover'),
            'pub_time': int(pub_time) if pub_time.isdigit() else 0,
            'official_name': _text(item, 'sources/source/name') or account_name, 'index': index,
        })
    return articles


def read_official_articles(storage: WeChatDbStorage | Path | str, since: int = 0) -> list[dict[str, Any]]:
    """Every article push in one decrypted snapshot newer than ``since`` (epoch seconds), newest first."""
    if not isinstance(storage, WeChatDbStorage):
        storage = WeChatDbStorage(storage)
    rows: list[dict[str, Any]] = []
    for message in storage.list_biz_messages(since=since, message_type=APPMSG_TYPE):
        for article in parse_article_push(message['message_text']):
            rows.append({
                **article, 'official_username': message['username'],
                'official_name': (message['name'] if message['name'] != message['username'] else '')
                or article['official_name'] or message['username'],
                'local_id': message['local_id'], 'server_id': message['server_id'],
                'create_time': message['create_time'],
                'pub_time': article['pub_time'] or message['create_time'],
            })
    rows.sort(key=lambda row: (row['create_time'], -row['index']), reverse=True)
    return rows


def list_official_articles(account: str, since: int = 0, *, refresh: bool = False) -> list[dict[str, Any]]:
    """Official-account articles the WeChat account ``account`` (wxid) received after ``since``.

    Fields per row: official_username (gh_/企业号 id), official_name, title,
    digest, summary, url, cover, pub_time, create_time, index (position in a
    multi-article push), local_id, server_id.
    """
    from pyxllib.autogui.wechat_accounts import get_account_storage

    storage = get_account_storage(account)
    if refresh:
        storage.sync_from_live(export_media=False)
    return read_official_articles(storage, since)
