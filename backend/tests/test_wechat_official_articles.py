import hashlib
import sqlite3

from backend.core.messaging.wechat_official_articles import parse_article_push, read_official_articles

PUSH = '''<msg><appmsg><title>T0</title><des>D0</des><type>5</type><url>http://u0</url>
<mmreader><category type="20" count="2"><name>号名</name>
<item><title>A</title><digest>da</digest><summary>sa</summary><url>http://mp.weixin.qq.com/s?a</url>
<pub_time>100</pub_time><cover>c</cover><sources><source><name>号名</name></source></sources><del_flag>0</del_flag></item>
<item><title>B</title><url>http://b</url><pub_time>0</pub_time><del_flag>1</del_flag></item>
</category></mmreader></appmsg></msg>'''


def test_parse_article_push_flattens_items_and_skips_deleted():
    rows = parse_article_push('gh_x:\n'+PUSH)
    assert [(r['title'], r['url'], r['pub_time'], r['official_name']) for r in rows] == [
        ('A', 'http://mp.weixin.qq.com/s?a', 100, '号名')]
    assert parse_article_push('<msg><appmsg><type>6</type></appmsg></msg>') == []
    assert parse_article_push('plain text') == []


def test_read_official_articles_reads_biz_snapshot(tmp_path):
    (tmp_path/'message').mkdir()
    (tmp_path/'contact').mkdir()
    conn = sqlite3.connect(tmp_path/'message'/'biz_message_0.db')
    table = 'Msg_'+hashlib.md5(b'gh_x').hexdigest()
    conn.execute('CREATE TABLE Name2Id (user_name TEXT, is_session INT)')
    conn.execute("INSERT INTO Name2Id VALUES ('gh_x', 1), ('self', NULL)")
    conn.execute(f'CREATE TABLE "{table}" (local_id INT, server_id INT, local_type INT, create_time INT, message_content)')
    conn.execute(f'INSERT INTO "{table}" VALUES (1, 9, ?, 50, ?), (2, 10, 1, 60, ?)',
                 ((5 << 32) | 49, PUSH.encode(), b'hi'))
    conn.commit()
    conn.close()
    conn = sqlite3.connect(tmp_path/'contact'/'contact.db')
    conn.execute('CREATE TABLE contact (username TEXT, nick_name TEXT, remark TEXT, alias TEXT, '
                 'local_type INT, flag INT, chat_room_type INT)')
    conn.execute("INSERT INTO contact VALUES ('gh_x', '联系人名', '', '', 0, 0, 0)")
    conn.commit()
    conn.close()
    rows = read_official_articles(tmp_path)
    assert len(rows) == 1
    assert rows[0]['official_username'] == 'gh_x' and rows[0]['official_name'] == '联系人名'
    assert rows[0]['create_time'] == 50 and rows[0]['local_id'] == 1
    assert read_official_articles(tmp_path, since=50) == []
    assert read_official_articles(tmp_path/'missing') == []
