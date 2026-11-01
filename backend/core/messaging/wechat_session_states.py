"""Per-session UI state of a WeChat 4.x account, read-only, archive first.

``session/session.db`` ``SessionTable`` gives one row per session in the list
(unread_count, last_timestamp, sort_timestamp; folder holders such as
``@placeholder_foldgroup`` included). ``contact/contact.db`` ``contact`` gives
the switches (d9, checked against the group info panel of 三机互联):

- ``flag & 0x800``       置顶 (pinned; d10: the grey block at the very top of the
                         list matched exactly these rows, newest sort_timestamp first)
- ``flag & 0x10000000``  折叠 (folded into 折叠的聊天; WeChat requires 免打扰 first)
- ``flag & 0x1``         保存到通讯录 for a chatroom / 好友 for a person
- 免打扰: ``chat_room_notify == 0`` for a chatroom, ``flag & 0x200`` for a person
"""
from __future__ import annotations

from pathlib import Path
import sqlite3

PINNED, SAVED, MUTED_CONTACT, FOLDED = 0x800, 0x1, 0x200, 0x10000000
FOLDER_HOLDERS = {'@placeholder_foldgroup', 'brandsessionholder', 'brandservicesessionholder'}


def _ro(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f'{Path(path).as_uri()}?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def session_state(session: dict, contact: dict | None) -> dict:
    """State of one session row given its contact row (None for folder holders / unknown)."""
    username = session['username']
    room = username.endswith('@chatroom')
    flag = int((contact or {}).get('flag') or 0)
    known = contact is not None
    return {
        'username': username,
        'name': ((contact or {}).get('remark') or (contact or {}).get('nick_name') or None),
        'kind': 'folder' if username in FOLDER_HOLDERS else ('chatroom' if room else 'contact'),
        'pinned': bool(flag & PINNED) if known else None,
        'muted': (int(contact.get('chat_room_notify') or 0) == 0 if room else bool(flag & MUTED_CONTACT)) if known else None,
        'folded': bool(flag & FOLDED) if known else None,
        'saved_to_contacts': bool(flag & SAVED) if known else None,
        'unread_count': int(session.get('unread_count') or 0),
        'last_timestamp': int(session.get('last_timestamp') or 0) or None,
        'sort_timestamp': int(session.get('sort_timestamp') or 0),
        'hidden': bool(session.get('is_hidden')),
        'contact_flag': flag if known else None,
    }


def session_states(db_root: Path) -> list[dict]:
    """States of every SessionTable row under a decrypted ``db_storage`` root, list order.

    List order is the GUI's: pinned rows first, each block by sort_timestamp desc
    (folder holders are placed by WeChat itself and only approximate here).
    """
    conn = _ro(Path(db_root) / 'session' / 'session.db')
    try:
        sessions = [dict(row) for row in conn.execute(
            'SELECT username, unread_count, is_hidden, last_timestamp, sort_timestamp FROM SessionTable')]
    finally:
        conn.close()
    conn = _ro(Path(db_root) / 'contact' / 'contact.db')
    try:
        contacts = {row['username']: dict(row) for row in conn.execute(
            'SELECT username, nick_name, remark, flag, chat_room_notify FROM contact')}
    finally:
        conn.close()
    states = [session_state(row, contacts.get(row['username'])) for row in sessions]
    return sorted(states, key=lambda state: (bool(state['pinned']), state['sort_timestamp']), reverse=True)


def list_session_states(account_id: str, *, sync: bool = True) -> list[dict]:
    """置顶 / 免打扰 / 折叠 / 保存到通讯录 / 未读 / 最后消息时间 of every session of ``account_id``.

    ``sync`` first refreshes the account's decrypted snapshot. Read-only: no
    switch in WeChat is touched; GUI cross-check is ``actions.read_group_panel``.
    """
    from pyxllib.autogui.wechat_accounts import get_account_storage
    from backend.core.messaging.wechat_resource_acquisition import poll_archive
    storage = get_account_storage(account_id)
    if sync:
        poll_archive(storage)
    return session_states(Path(storage.root))
