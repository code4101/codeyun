import hashlib

import pytest

from backend.core.messaging.wechat_media_delivery import record_downloads, record_items
from backend.core.messaging.wechat_vision.actions import RecordMismatch, match_record_entries

FILE = b'hello record'


def message(items: str, app_type: int = 19) -> dict:
    return {'message_content': f'wxid_x:\n<msg><appmsg><title>群聊的聊天记录</title><type>{app_type}</type>'
                               f'<recorditem><![CDATA[<recordinfo><datalist>{items}</datalist></recordinfo>]]>'
                               '</recorditem></appmsg></msg>'}


ITEMS = ('<dataitem datatype="1"><sourcename>考勤机器人</sourcename><sourcetime>2026-10-30 01:12</sourcetime>'
         '<datadesc>[Win 测试 011230] 唯一码ABC，无需回复</datadesc></dataitem>'
         '<dataitem datatype="2"><sourcename>代号4101</sourcename><datadesc>[图片]</datadesc></dataitem>'
         f'<dataitem datatype="8"><sourcename>代号4101</sourcename><datatitle>night_report.txt</datatitle>'
         f'<datasize>{len(FILE)}</datasize><fullmd5>{hashlib.md5(FILE).hexdigest().upper()}</fullmd5></dataitem>')


def lines(*texts):
    return [{'text': text, 'x': 10, 'y': 30 * i, 'w': 100, 'h': 20} for i, text in enumerate(texts)]


def test_record_items_parse_recorditem_xml_in_order():
    items = record_items(message(ITEMS))
    assert [item['datatype'] for item in items] == [1, 2, 8]
    assert items[0] == {'data_index': 0, 'datatype': 1, 'speaker': '考勤机器人', 'source_time': '2026-10-30 01:12',
                        'text': '[Win 测试 011230] 唯一码ABC，无需回复'}
    assert items[2]['file_name'] == 'night_report.txt' and items[2]['data_size'] == len(FILE)
    assert items[2]['full_md5'] == hashlib.md5(FILE).hexdigest()


def test_record_items_reject_other_messages():
    with pytest.raises(ValueError, match='app_type 19'):
        record_items(message(ITEMS, app_type=5))
    with pytest.raises(ValueError, match='无法解析'):
        record_items({'message_content': '<msg><appmsg><type>19</type><recorditem>&lt;broken</recorditem></appmsg></msg>'})


def test_match_record_entries_in_order_with_wrapped_text_and_elided_file_name():
    items = record_items(message(ITEMS))
    checks = match_record_entries(items, lines('考勤机器人', '2026年10月30日 01:12', '[Win 测试 011230] 唯一码',
                                               'ABC，无需回复', '代号4101', '代号4101', 'night_re...rt.txt', '12B'))
    assert [check['matched'] for check in checks] == [True, True, True]
    assert [check['by'] for check in checks] == ['content', 'speaker', 'content']
    assert checks[2]['ocr'] == 'night_re...rt.txt'


def test_record_file_wrap_requires_adjacent_lines_on_the_same_page():
    entry = {'datatype': 8, 'file_name': '课程活动报告修订版.docx'}
    page = [{'text': '课程活动报告修订', 'x': 81, 'y': 212, 'w': 130, 'h': 14, 'page': 0},
            {'text': '版.docx', 'x': 78, 'y': 229, 'w': 55, 'h': 14, 'page': 0}]
    assert match_record_entries([entry], page)[0]['ocr'] == entry['file_name']
    with pytest.raises(RecordMismatch):
        match_record_entries([entry], [page[0], {**page[1], 'page': 1}])


def test_match_record_entries_reports_missing_or_out_of_order_entries():
    items = record_items(message(ITEMS))
    with pytest.raises(RecordMismatch, match='night_report.txt'):
        match_record_entries(items, lines('考勤机器人', '[Win 测试 011230] 唯一码ABC', '代号4101'))
    with pytest.raises(RecordMismatch, match='night_report.txt'):  # file shown before the text: order matters
        match_record_entries(items, lines('代号4101', 'night_report.txt', '考勤机器人', '[Win 测试 011230] 唯一码ABC'))


def resources(path, kind='file', index=2):
    return {'items': [{'data_index': str(index), 'export': {'readable': True, 'kind': kind, 'stored_path': str(path)}}]}


def test_record_downloads_rehash_against_xml(tmp_path):
    items = [item for item in record_items(message(ITEMS)) if item['datatype'] == 8]
    path = tmp_path / 'night_report.txt'
    path.write_bytes(FILE)
    [row] = record_downloads(items, resources(path))
    assert row['verified'] and row['md5'] == hashlib.md5(FILE).hexdigest() and row['size'] == len(FILE)


def test_record_downloads_refuse_missing_or_different_bytes(tmp_path):
    items = [item for item in record_items(message(ITEMS)) if item['datatype'] == 8]
    path = tmp_path / 'night_report.txt'
    path.write_bytes(FILE[:-1] + b'X')
    with pytest.raises(ValueError, match='md5/大小与 XML 不符'):
        record_downloads(items, resources(path))
    with pytest.raises(ValueError, match='未下载'):
        record_downloads(items, {'items': []})


# -- night14: card location, opened-wrong guard, animation-insensitive stillness --

import numpy as np

from backend.core.messaging.wechat_vision import actions
from backend.core.messaging.wechat_vision.actions import (MessageNotVisible, RecordOpenedWrong, forward_cards,
                                                          frames_still, record_problems, unique_forward_card)

FIRST = {'datatype': 1, 'speaker': '考勤机器人', 'text': '[Win 测试 011230] 唯一码ABC，无需回复'}


def at(text, x, y, bubble=True):
    return {'text': text, 'x': x, 'y': y, 'w': 120, 'h': 18, 'bubble': bubble}


def card(x, y, title='群聊的聊天记录', speaker='考勤机器人'):
    return [at(title, x, y), at(f'{speaker}: [Win 测试 0112', x, y + 30), at('30] 唯一码ABC', x, y + 50), at('聊天记录', x, y + 90)]


def test_forward_cards_need_title_and_footer_of_same_bubble():
    lines = card(100, 100) + [at('聊天记录', 400, 400)]  # a stray footer of another card type
    found = unique_forward_card(lines, '群聊的聊天记录', FIRST)
    assert found['title']['y'] == 100 and found['footer']['y'] == 190
    # A quote preview of the title is not a card; a footer alone is not a card.
    with pytest.raises(MessageNotVisible):
        unique_forward_card([at('群聊的聊天记录', 100, 100, bubble=False), at('聊天记录', 100, 190)], '群聊的聊天记录')


def test_forward_cards_pick_the_card_whose_preview_starts_with_first_speaker():
    lines = card(100, 100, speaker='Judy') + card(100, 400)
    assert [c['title']['y'] for c in forward_cards(lines, '群聊的聊天记录')] == [100, 400]
    assert unique_forward_card(lines, '群聊的聊天记录', FIRST)['title']['y'] == 400
    with pytest.raises(actions.SceneNotFound) as error:  # two equal cards: ambiguous, nothing is clicked
        unique_forward_card(card(100, 100) + card(100, 400), '群聊的聊天记录', FIRST)
    assert not isinstance(error.value, MessageNotVisible)


def test_forward_cards_accept_elided_long_title_and_skip_footer_of_next_card():
    title = '代号4101和Judy在三机互联群里的聊天记录'
    lines = [at('代号4101和Judy在三机…', 50, 10), at('考勤机器人：[Win 测试 01123', 50, 40), at('聊天记录', 50, 100)]
    assert unique_forward_card(lines, title, FIRST)['footer']['y'] == 100
    lines = [at(title, 50, 10)] + card(50, 60, title='别的聊天记录')  # first card cut off, footer belongs to next
    with pytest.raises(MessageNotVisible):
        unique_forward_card(lines, title, FIRST)


def test_forward_card_ocr_can_drop_emoji_from_title_and_speaker():
    title = '代号4101与Judy chen🦄的聊天记录'
    first = {'speaker': 'Judy chen🦄', 'datatype': 2}
    lines = [at('代号4101与Judy chen的聊天...', 278, 447),
             at('Judy chen[片]', 277, 463), at('聊天记录', 277, 511)]
    assert unique_forward_card(lines, title, first)['title'] == lines[0]
    assert record_problems('陈心如意的聊天记录', ['2026年11月22日 17:32', '陈心如意'],
                           '陈心如意的聊天记录', '2026-11-22 05:32 PM', {}) == []


def test_record_problems_reject_a_different_record():
    ok = ['2026年10月30日 01:12', '考勤机器人', '[Win 测试 011230] 唯一码ABC']
    assert record_problems('群聊的聊天记录', ok, '群聊的聊天记录', '2026-10-30 01:12', FIRST) == []
    assert record_problems('Judy和代号4101的聊天记录', ok, '群聊的聊天记录', '2026-10-30 01:12', FIRST)
    assert record_problems('群聊的聊天记录', ['2026年10月30日 01:12', 'Judy', '唯一码ABC'], '群聊的聊天记录',
                           '2026-10-30 01:12', FIRST)
    assert record_problems('群聊的聊天记录', ['2026年10月29日 08:00'] + ok[1:], '群聊的聊天记录', '2026-10-30 01:12', FIRST)


class Frame:
    def __init__(self, title='', hwnd=1):
        self.title, self.hwnd, self.size, self.image = title, hwnd, (800, 600), None


def test_open_forward_record_closes_wrong_window_unread(monkeypatch):
    clicks, closed = [], []
    record = Frame('Judy和代号4101的聊天记录', hwnd=7)
    context = type('C', (), {'frames': [], 'click_box': lambda self, f, box: clicks.append(box),
                             'wait_for': lambda self, name, timeout: (None, record),
                             'shape': lambda self, *a: None, '_shape_box': lambda self, shape, size: (0, 0, 800, 600),
                             'ocr': lambda self, frame, box: lines('2026年10月30日 01:12', 'Judy', 'x')})()
    monkeypatch.setattr(actions, 'close_record_window', lambda ctx: closed.append(1))
    monkeypatch.setattr(actions, 'locate_message',
                        lambda ctx, locate, **kw: (Frame(), None, locate(card(100, 100, speaker='考勤机器人'))))
    with pytest.raises(RecordOpenedWrong) as error:
        actions.open_forward_record(context, '群聊的聊天记录', '2026-10-30 01:12', FIRST)
    assert error.value.opened_wrong and not error.value.committed
    assert len(clicks) == 1 and len(closed) == 2  # closed before searching and after the wrong window


def page(offset=0, stickers=()):
    rng = np.random.default_rng(1)
    content = (rng.random((1400, 600)) > 0.97).astype(np.uint8) * 200 + 30
    image = np.repeat(content[offset:offset + 800, :, None], 3, axis=2).copy()
    for x, y, seed in stickers:  # one animation frame: a textured block that differs per frame
        image[y:y + 280, x:x + 280] = np.random.default_rng(seed).integers(0, 256, (280, 280, 1), dtype=np.uint8)
    return image


def test_frames_still_ignores_three_large_animated_stickers_but_not_a_scroll():
    a = page(stickers=[(10, 10, 1), (300, 300, 2), (10, 500, 3)])
    b = page(stickers=[(10, 10, 4), (300, 300, 5), (10, 500, 6)])
    assert frames_still(a, b)
    assert not frames_still(page(0), page(40))
    assert not frames_still(a, page(3, stickers=[(10, 10, 4), (300, 300, 5), (10, 500, 6)]))


def test_forward_cards_tolerate_ocr_slip_in_speaker_but_not_another_speaker():
    # night14 live 622: OCR read 考勤机器人 as 考勒机器人; a Judy card above must still be rejected.
    lines = card(100, 100, speaker='Judy chen') + card(100, 400, speaker='考勒机器人')
    assert unique_forward_card(lines, '群聊的聊天记录', FIRST)['title']['y'] == 400
    ok = ['2026年10月30日 01:12', '考勒机器人', '[Win 测试 011230] 唯一码ABC']
    assert record_problems('群聊的聊天记录', ok, '群聊的聊天记录', '2026-10-30 01:12', FIRST) == []


def test_sparse_white_record_window_is_not_dropped_as_blank():
    from backend.core.devices.window_capture_preview import looks_blank
    from backend.core.messaging.wechat_vision.window import popup_blank
    image = np.full((720, 560, 3), 255, np.uint8)
    image[100:112, 40:300] = 30  # two short entries on a white record window (night14: 98% white)
    image[140:152, 40:260] = 30
    assert looks_blank(image) and not popup_blank(image)
    assert popup_blank(np.full((720, 560, 3), 255, np.uint8))  # not painted yet


def test_forward_cards_reject_same_title_and_speaker_with_other_first_text():
    # night14 live G/29: the 01:45 card (考勤机器人: https://...) sat below the wanted 01:12 one.
    first = {'datatype': 1, 'speaker': '考勤机器人', 'text': '[Win fwd A 0111] 合并转发素材，无需回复'}
    link = [at('群聊的聊天记录', 415, 319), at('考勤机器人: https://', 415, 343), at('www.code4101.com', 414, 361),
            at('聊天记录', 414, 399)]
    with pytest.raises(MessageNotVisible):
        unique_forward_card(link, '群聊的聊天记录', first)
    wanted = [at('群聊的聊天记录', 415, 19), at('考勒机器人:[Win fwd A 0', 415, 43), at('111] 合并转发素材', 415, 60),
              at('聊天记录', 414, 99)]
    assert unique_forward_card(wanted + link, '群聊的聊天记录', first)['title']['y'] == 19
