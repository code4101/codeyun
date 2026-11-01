import sqlite3

import numpy as np

from backend.core.messaging import wechat_session_states as states
from backend.core.messaging.wechat_vision import actions


def make_root(tmp_path):
    (tmp_path / 'session').mkdir(); (tmp_path / 'contact').mkdir()
    conn = sqlite3.connect(tmp_path / 'session' / 'session.db')
    conn.execute('CREATE TABLE SessionTable(username TEXT PRIMARY KEY, unread_count INTEGER, is_hidden INTEGER, '
                 'last_timestamp INTEGER, sort_timestamp INTEGER)')
    conn.executemany('INSERT INTO SessionTable VALUES (?,?,?,?,?)', [
        ('1@chatroom', 0, 0, 100, 100), ('2@chatroom', 5, 0, 300, 300), ('wxid_a', 0, 0, 200, 200),
        ('@placeholder_foldgroup', 39, 0, 250, 250)])
    conn.commit(); conn.close()
    conn = sqlite3.connect(tmp_path / 'contact' / 'contact.db')
    conn.execute('CREATE TABLE contact(username TEXT, nick_name TEXT, remark TEXT, flag INTEGER, chat_room_notify INTEGER)')
    conn.executemany('INSERT INTO contact VALUES (?,?,?,?,?)', [
        ('1@chatroom', '三机互联', '', 0x2, 1), ('2@chatroom', '网课', '别名', 0x10000002, 0),
        ('wxid_a', '代号4101', '', 0x803, 0)])
    conn.commit(); conn.close()
    return tmp_path


def test_session_states_flags_and_order(tmp_path):
    rows = states.session_states(make_root(tmp_path))
    assert [row['username'] for row in rows] == ['wxid_a', '2@chatroom', '@placeholder_foldgroup', '1@chatroom']  # pinned first
    by = {row['username']: row for row in rows}
    assert by['1@chatroom'] | {} == {**by['1@chatroom'], 'name': '三机互联', 'kind': 'chatroom', 'pinned': False,
                                     'muted': False, 'folded': False, 'saved_to_contacts': False, 'unread_count': 0}
    assert by['2@chatroom']['name'] == '别名' and by['2@chatroom']['muted'] and by['2@chatroom']['folded']
    assert by['wxid_a']['pinned'] and not by['wxid_a']['muted'] and by['wxid_a']['saved_to_contacts']
    folder = by['@placeholder_foldgroup']
    assert folder['kind'] == 'folder' and folder['pinned'] is None and folder['unread_count'] == 39


def line(text, x, y):
    return {'text': text, 'x': x, 'y': y, 'w': 60, 'h': 16}


def test_parse_group_panel_fields_and_switches():
    image = np.full((900, 958, 3), 250, np.uint8)
    image[600:614, 905:935] = (220, 220, 220)  # 消息免打扰 off: grey track
    image[643:657, 905:935] = (220, 220, 220)  # 置顶聊天 off
    image[729:743, 905:935] = (100, 193, 7)    # 显示群成员昵称 on: green track (BGR)
    lines = [line('代号4...', 724, 182), line('考勤机...', 778, 182), line('添加', 890, 183), line('d4-file1-', 642, 184),
             line('群聊名称', 721, 227), line('三机互联', 721, 252), line('群公告', 720, 285), line('群主未设置', 721, 310),
             line('备注', 718, 340), line('群聊的备注仅自己可见', 722, 369), line('我在本群的昵称', 722, 419),
             line('考勤机器人', 721, 442), line('消息免打扰', 719, 599), line('置顶聊天', 721, 642),
             line('保存到通讯录', 722, 685), line('显示群成员昵称', 722, 728)]
    panel = actions.parse_group_panel(lines, image, switch_x=920)
    assert panel == {'name': '三机互联', 'announcement': '', 'remark': '', 'my_nickname': '考勤机器人',
                     'member_captions': ['代号4...', '考勤机...'], 'muted': False, 'pinned': False,
                     'saved_to_contacts': None, 'show_nicknames': True}
