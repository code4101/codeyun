import sqlite3

import pytest

from backend.core.messaging import wechat_contacts as contacts
from backend.core.messaging import wechat_media_delivery as delivery


def test_contact_rows_kinds_and_labels(tmp_path):
    (tmp_path / 'contact').mkdir()
    conn = sqlite3.connect(tmp_path / 'contact' / 'contact.db')
    conn.execute('CREATE TABLE contact(username TEXT, alias TEXT, remark TEXT, nick_name TEXT, flag INTEGER, '
                 'verify_flag INTEGER, local_type INTEGER, delete_flag INTEGER)')
    conn.execute('CREATE TABLE contact_label(label_id_ INTEGER PRIMARY KEY, label_name_ TEXT, sort_order_ INTEGER)')
    conn.executemany('INSERT INTO contact VALUES (?,?,?,?,?,?,?,?)', [
        ('wxid_f', 'al', '备注', '昵称', 3, 0, 1, 0), ('wxid_s', '', '', '路人', 0, 0, 3, 0),
        ('1@chatroom', '', '', '群', 2, 0, 2, 0), ('gh_x', '', '', '号', 3, 8, 1, 0), ('a@openim', '', '', '企', 1, 0, 5, 0)])
    conn.execute("INSERT INTO contact_label VALUES (2, '同事', 1)")
    conn.commit(); conn.close()
    rows, labels = contacts.contact_rows(tmp_path)
    assert {row['username']: row['kind'] for row in rows} == {
        'wxid_f': 'friend', 'wxid_s': 'stranger', '1@chatroom': 'chatroom', 'gh_x': 'official', 'a@openim': 'openim'}
    friend = rows[0]
    assert friend['name'] == '备注' and friend['alias'] == 'al' and friend['in_contacts'] and not friend['verified']
    assert labels == [{'id': 2, 'name': '同事', 'sort_order': 1}]
    with pytest.raises(ValueError):
        contacts.list_contacts('acc', 'group')


def test_favorite_sticker_md5_order_and_index(tmp_path):
    (tmp_path / 'emoticon').mkdir()
    conn = sqlite3.connect(tmp_path / 'emoticon' / 'emoticon.db')
    conn.execute('CREATE TABLE kFavEmoticonOrderTable(md5 TEXT)')
    conn.executemany('INSERT INTO kFavEmoticonOrderTable VALUES (?)', [('A' * 32,), ('b' * 32,), ('c' * 32,)])
    conn.commit(); conn.close()
    md5s = delivery.favorite_sticker_md5s(tmp_path)
    assert md5s == ['c' * 32, 'b' * 32, 'a' * 32]  # panel: newest favourite first
    assert delivery.favorite_sticker_index(md5s, 'A' * 32) == 2
    with pytest.raises(ValueError):
        delivery.favorite_sticker_index(md5s, 'd' * 32)
    with pytest.raises(ValueError):
        delivery.send_sticker('g', 1, sender_account_id='acc', md5='a' * 32)
