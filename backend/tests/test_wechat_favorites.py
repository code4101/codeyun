import sqlite3

from backend.core.messaging import wechat_favorites as fav
from backend.core.messaging.wechat_vision import actions

TEXT_ITEM = ('<favitem type="1"><desc>之前不需要普通程序员，极少数顶尖程序员就够了</desc>'
             '<source sourceid="6885802726071084189" sourcetype="22"><createtime>1770869682</createtime>'
             '<tousr>49833586675@chatroom</tousr><fromusr>wxid_self</fromusr><msgid>6885802726071084189</msgid>'
             '</source><ctrlflag>127</ctrlflag><taglist></taglist></favitem>')
FILE_ITEM = ('<favitem type="8"><source sourcetype="1"><createtime>1770000000</createtime><tousr>wxid_b</tousr>'
             '<fromusr>wxid_a</fromusr></source><datalist count="1"><dataitem datatype="8" dataid="x">'
             '<datatitle>报告.pdf</datatitle><datafmt>pdf</datafmt><fullmd5>ABC</fullmd5><datasize>1234</datasize>'
             '</dataitem></datalist></favitem>')


def test_parse_favitem_text_and_file():
    text = fav.parse_favitem(TEXT_ITEM)
    assert text['desc'].startswith('之前不需要') and text['source_chat'] == '49833586675@chatroom'
    assert text['source_time'] == 1770869682 and text['source_type'] == 22 and 'items' not in text
    item = fav.parse_favitem(FILE_ITEM)['items'][0]
    assert item == {'datatype': 8, 'title': '报告.pdf', 'full_md5': 'ABC', 'size': 1234, 'ext': 'pdf'}
    assert fav.parse_favitem('not xml') == {}


def test_favorite_rows_newest_first(tmp_path):
    db = tmp_path / 'favorite.db'
    conn = sqlite3.connect(db)
    conn.execute('CREATE TABLE fav_db_item(local_id INTEGER PRIMARY KEY, server_id INTEGER, type INTEGER, '
                 'update_time INTEGER, fromusr TEXT, realchatname TEXT, content TEXT)')
    conn.executemany('INSERT INTO fav_db_item VALUES (?,?,?,?,?,?,?)', [
        (1, 11, 1, 100, 'wxid_self', '', TEXT_ITEM), (2, 12, 8, 200, 'wxid_a', '', FILE_ITEM)])
    conn.commit(); conn.close()
    rows = fav.favorite_rows(db)
    assert [(row['local_id'], row['kind']) for row in rows] == [(2, 'file'), (1, 'text')]
    assert rows[0]['server_id'] == '12' and rows[1]['chat_username'] is None


def line(text, x, y):
    return {'text': text, 'x': x, 'y': y, 'w': 100, 'h': 18}


def test_parse_favorites_page_reads_cards():
    # measured 收藏 frame (958x1151) of the d8 probe, plus a second card
    lines = [line('Q 搜索收藏', 77, 47), line('全部收藏', 357, 47), line('写笔记', 186, 89),
             line('之前不需要普通程序员，极少数顶尖程序员就够了', 391, 112), line('全部收藏', 99, 143),
             line('一剑霜寒十四州', 391, 143), line('2月12日', 850, 141),
             line('报告.pdf', 391, 210), line('1.2K', 391, 232), line('三机互联', 391, 262), line('昨天', 862, 262)]
    cards = actions.parse_favorites_page(lines)
    assert [(c['text'], c['source'], c['date']) for c in cards] == [
        ('之前不需要普通程序员，极少数顶尖程序员就够了', '一剑霜寒十四州', '2月12日'),
        ('报告.pdf\n1.2K', '三机互联', '昨天')]


def test_parse_favorites_page_empty_without_footer():
    assert actions.parse_favorites_page([line('全部收藏', 357, 47), line('一些文字', 391, 112)]) == []
