"""WeChat 4.x 收藏 (favorites), read-only, archive first.

``db_storage/favorite/favorite.db`` is decrypted by the same account sync as
the message databases (same key, WAL merged). ``fav_db_item`` holds one row per
favourite: ``type`` (below), ``update_time`` (epoch s), ``fromusr`` /
``realchatname`` and ``content`` = ``<favitem>`` XML with ``<desc>`` (text),
``<source>`` (sourcetype, createtime, tousr = source chat, fromusr, msgid) and,
for media/notes/records, ``<datalist><dataitem>`` entries.
"""
from __future__ import annotations

from pathlib import Path
import sqlite3
import xml.etree.ElementTree as ET

# favitem type; only 1 (文字) is verified on a real account, the rest follow WeChat's favitem numbering
FAV_TYPES = {1: 'text', 2: 'image', 3: 'voice', 4: 'video', 5: 'link', 6: 'location', 7: 'music', 8: 'file',
             14: 'chat_history', 16: 'video', 18: 'note'}


def _text(node, path: str) -> str | None:
    found = node.find(path) if node is not None else None
    return found.text.strip() if found is not None and found.text and found.text.strip() else None


def parse_favitem(content: str | None) -> dict:
    """Fields of one ``<favitem>`` XML: desc, title/url (links), source, data items."""
    try:
        root = ET.fromstring(content or '')
    except ET.ParseError:
        return {}
    source = root.find('source')
    items = [{key: value for key, value in {
        'datatype': int(item.get('datatype')) if str(item.get('datatype') or '').isdigit() else None,
        'title': _text(item, 'datatitle'), 'desc': _text(item, 'datadesc'), 'full_md5': _text(item, 'fullmd5'),
        'size': int(_text(item, 'datasize')) if str(_text(item, 'datasize') or '').isdigit() else None,
        'ext': _text(item, 'datafmt'), 'source_time': _text(item, 'dataitemsource/createtime'),
    }.items() if value is not None} for item in root.findall('datalist/dataitem')]
    return {key: value for key, value in {
        'desc': _text(root, 'desc'), 'title': _text(root, 'weburlitem/pagetitle') or _text(root, 'title'),
        'url': _text(root, 'weburlitem/clean_url') or _text(root, 'link'),
        'source_type': int(source.get('sourcetype')) if source is not None and str(source.get('sourcetype') or '').isdigit() else None,
        'source_time': int(_text(source, 'createtime')) if str(_text(source, 'createtime') or '').isdigit() else None,
        'source_chat': _text(source, 'tousr'), 'source_sender': _text(source, 'fromusr'),
        'source_msgid': _text(source, 'msgid'), 'items': items,
    }.items() if value not in (None, [])}


def favorite_rows(db_path: Path, *, limit: int = 200) -> list[dict]:
    """Rows of a decrypted favorite.db, newest first, content parsed."""
    conn = sqlite3.connect(f'{Path(db_path).as_uri()}?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute('SELECT local_id, server_id, type, update_time, fromusr, realchatname, content '
                            'FROM fav_db_item ORDER BY update_time DESC, local_id DESC LIMIT ?', (limit,)).fetchall()
    finally:
        conn.close()
    return [{'local_id': row['local_id'], 'server_id': str(row['server_id']), 'type': row['type'],
             'kind': FAV_TYPES.get(row['type'], 'other'), 'update_time': row['update_time'],
             'from_username': row['fromusr'] or None, 'chat_username': row['realchatname'] or None,
             **parse_favitem(row['content'])} for row in rows]


def list_favorites(account_id: str, *, limit: int = 200, sync: bool = True) -> list[dict]:
    """收藏 of ``account_id`` from its archive (newest first), source chat / sender names resolved.

    ``sync`` first refreshes the account's decrypted snapshot. Read-only: nothing
    in WeChat is opened, edited or forwarded.
    """
    from pyxllib.autogui.wechat_accounts import get_account_storage
    from backend.core.messaging.wechat_resource_acquisition import poll_archive
    storage = get_account_storage(account_id)
    if sync:
        poll_archive(storage)
    db_path = Path(storage.root) / 'favorite' / 'favorite.db'
    if not db_path.exists():
        raise FileNotFoundError(f'账号 {account_id} 没有已解密的 favorite.db')
    rows = favorite_rows(db_path, limit=limit)
    names: dict[str, str | None] = {}

    def name(username: str | None) -> str | None:
        if username and username not in names:
            hits = [row for row in storage.list_chats(q=username) if row['username'] == username]
            names[username] = hits[0].get('name') if len(hits) == 1 else None
        return names.get(username) if username else None
    for row in rows:
        row['source_chat_name'] = name(row.get('source_chat'))
        row['source_sender_name'] = name(row.get('source_sender'))
    return rows
