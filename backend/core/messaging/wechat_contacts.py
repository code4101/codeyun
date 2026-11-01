"""WeChat 4.x 通讯录 (contacts), read-only, archive first.

``contact/contact.db`` ``contact`` holds every known username: friends, chatrooms,
public accounts, 企业微信 contacts and strangers met in groups (d10 on a real
account). Kind follows the username and ``flag & 0x1`` (in 通讯录):

- ``chatroom``  ``…@chatroom``
- ``official``  ``gh_…`` (公众号 / 服务号, ``verify_flag`` set when certified)
- ``openim``    ``…@openim`` (企业微信联系人)
- ``friend``    any other username with ``flag & 0x1``
- ``stranger``  the rest (group members never added, ``local_type`` 3)

``contact_label(label_id_, label_name_, sort_order_)`` lists the 标签.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import sqlite3

KINDS = ('friend', 'chatroom', 'official', 'openim', 'stranger')
IN_CONTACTS = 0x1


def contact_kind(username: str, flag: int) -> str:
    if username.endswith('@chatroom'):
        return 'chatroom'
    if username.startswith('gh_'):
        return 'official'
    if username.endswith('@openim'):
        return 'openim'
    return 'friend' if int(flag or 0) & IN_CONTACTS else 'stranger'


def contact_rows(db_root: Path) -> tuple[list[dict], list[dict]]:
    """(contacts, labels) of a decrypted ``db_storage`` root."""
    conn = sqlite3.connect(f"{(Path(db_root) / 'contact' / 'contact.db').as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = [dict(row) for row in conn.execute(
            'SELECT username, alias, remark, nick_name, flag, verify_flag, local_type, delete_flag FROM contact')]
        labels = [{'id': row['label_id_'], 'name': row['label_name_'], 'sort_order': row['sort_order_']}
                  for row in conn.execute('SELECT label_id_, label_name_, sort_order_ FROM contact_label ORDER BY sort_order_')]
    finally:
        conn.close()
    contacts = [{
        'username': row['username'], 'kind': contact_kind(row['username'], row['flag']),
        'name': row['remark'] or row['nick_name'] or None, 'remark': row['remark'] or None,
        'nick_name': row['nick_name'] or None, 'alias': row['alias'] or None,
        'in_contacts': bool(int(row['flag'] or 0) & IN_CONTACTS), 'verified': bool(row['verify_flag']),
        'deleted': bool(row['delete_flag']),
    } for row in rows if row['username']]
    return contacts, labels


def list_contacts(account_id: str, kind: str | None = None, *, sync: bool = True) -> dict:
    """通讯录 of ``account_id``: ``counts`` per kind, ``labels`` and the ``items`` of ``kind`` (all when None).

    ``sync`` first refreshes the account's decrypted snapshot. Read-only.
    """
    if kind is not None and kind not in KINDS:
        raise ValueError(f'kind 只能是 {KINDS}')
    from pyxllib.autogui.wechat_accounts import get_account_storage
    from backend.core.messaging.wechat_resource_acquisition import poll_archive
    storage = get_account_storage(account_id)
    if sync:
        poll_archive(storage)
    contacts, labels = contact_rows(Path(storage.root))
    counts = Counter(row['kind'] for row in contacts)
    return {'counts': {name: counts.get(name, 0) for name in KINDS}, 'labels': labels,
            'items': [row for row in contacts if kind is None or row['kind'] == kind]}
