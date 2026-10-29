"""Multi-select → merged forward: selection circles, target check, send once, restore on failure."""
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from backend.core.messaging.wechat_vision import actions
from backend.core.messaging.wechat_vision.context import SceneNotFound


def panel_with_circles(checked_rows):
    image = np.full((800, 600, 3), 245, np.uint8)
    for y, checked in checked_rows:
        if checked:
            cv2.circle(image, (25, y), 9, actions.CHECK_GREEN, -1)
            cv2.line(image, (21, y), (24, y + 3), (255, 255, 255), 2)
        else:
            cv2.circle(image, (25, y), 9, (170, 170, 170), 1)
    return image


def line(text, x=0, y=0, w=40, h=16):
    return {'text': text, 'x': x, 'y': y, 'w': w, 'h': h}


def test_circles_found_with_checked_state_and_first_row_alignment():
    image = panel_with_circles([(100, True), (300, False), (520, False)])
    circles = actions.find_circles(image, (0, 0, 48, 800))
    assert [(round(c['y']), c['checked']) for c in circles] == [(100, True), (300, False), (520, False)]
    # A pick's OCR line sits below its circle (bubble text under the sender row).
    assert round(actions.circle_for(circles, 340)['y']) == 300
    assert round(actions.circle_for(circles, 110)['y']) == 100
    assert actions.circle_for(circles, 50) is None


def test_pick_must_hit_exactly_one_line():
    lines = [line('[Mac GUI 实验 00:4x] 引用'), line('代号4101: [Mac GUI 实验 00:4x] 引用'), line('纯文本 01:0x')]
    assert actions.unique_message_line(lines, '纯文本 01:0x')['text'] == '纯文本 01:0x'
    with pytest.raises(SceneNotFound):
        actions.unique_message_line(lines, 'Mac GUI 实验 00:4x')
    with pytest.raises(SceneNotFound):
        actions.unique_message_line(lines, '不存在')


def test_target_rows_strip_member_count_and_reject_near_names():
    rows = [line('三机互联(3)'), line('三机互联测试 (5)'), line('三机互...')]
    assert [r['text'] for r in actions.forward_target_rows(rows, '三机互联')] == ['三机互联(3)']


def test_forward_selection_requires_only_target_between_header_and_preview():
    ok = [line('发送给', y=50), line('三机互联(3)', y=120), line('移除', y=120), line('群聊的聊天记录', y=390)]
    actions.verify_forward_selection(ok, '三机互联')
    two = ok[:2] + [line('文件传输助手', y=160)] + ok[2:]
    with pytest.raises(SceneNotFound):
        actions.verify_forward_selection(two, '三机互联')
    with pytest.raises(SceneNotFound):
        actions.verify_forward_selection([line('发送给', y=50), line('群聊的聊天记录', y=390)], '三机互联')


def test_send_click_happens_at_most_once():
    clicks = []
    send = actions.SendOnce()
    send(lambda: clicks.append(1))
    with pytest.raises(RuntimeError):
        send(lambda: clicks.append(2))
    assert clicks == [1] and send.clicked


def test_failure_before_send_is_uncommitted_and_restores(monkeypatch):
    calls = []
    monkeypatch.setattr(actions, 'open_chat', lambda ctx, name, timeout=8.0: calls.append(('open', name)))
    monkeypatch.setattr(actions, 'scroll_to_latest', lambda ctx: None)
    monkeypatch.setattr(actions, '_restore_after_forward', lambda ctx, chat, reset: calls.append(('restore', chat, reset)))
    panel = SimpleNamespace(hwnd=1, size=(958, 1151))
    context = SimpleNamespace(is_visible=lambda *a, **k: panel, shape=lambda *a: None,
                              _shape_box=lambda shape, size: (337, 122, 621, 669),
                              ocr=lambda frame, box=None: [line('只有一条')])
    with pytest.raises(SceneNotFound) as caught:
        actions.forward_merged(context, '三机互联', ['不存在的消息'], '三机互联')
    assert caught.value.committed is False
    assert calls == [('open', '三机互联'), ('restore', '三机互联', '文件传输助手')]


def test_picks_must_be_distinct():
    with pytest.raises(ValueError):
        actions.forward_merged(None, '三机互联', ['a', 'a'], '三机互联')


class FakeStorage:
    def __init__(self, rows):
        self.rows = rows

    def poll_updates(self):
        pass

    def list_messages(self, chat, limit=30, include_resources=False):
        return {'items': self.rows}


def record(server_id, texts, sender='bot'):
    return {'server_id': server_id, 'local_id': 1, 'sender_username': sender,
            'appmsg': {'app_type': 19, 'forwarded_items': [{'datatype': 1, 'text': t} for t in texts]}}


def test_forward_readback_requires_new_matching_record():
    import threading
    from backend.core.messaging import wechat_media_delivery as delivery
    stop = threading.Event()
    rows = [record('old', ['[Win fwd A]', '[Win fwd B]']), record('new', ['[Win fwd A] x', '[Win fwd B] y'])]
    found = delivery.wait_forward_record(FakeStorage(rows), 'g', 'bot', {'old'}, ['Win fwd A', 'Win fwd B'], stop, 1)
    assert found['server_id'] == 'new'
    with pytest.raises(RuntimeError):
        delivery.wait_forward_record(FakeStorage([record('new', ['[Win fwd B]', '[Win fwd A]'])]), 'g', 'bot', set(),
                                     ['Win fwd A', 'Win fwd B'], stop, 1)
    with pytest.raises(TimeoutError):
        delivery.wait_forward_record(FakeStorage([record('new', ['A', 'B'], sender='other')]), 'g', 'bot', set(),
                                     ['A', 'B'], stop, 0.2)
    assert not delivery.forward_items_match([{'text': 'A'}], ['A', 'B'])


def test_ocr_spacing_and_prefix_noise_in_matching():
    assert actions.unique_message_line([line('首页 -  CodeYun'), line('别的')], '首页 - CodeYun')['text'] == '首页 -  CodeYun'
    assert [r['text'] for r in actions.forward_target_rows([line('三机 互联 (3)'), line('o三机互联')], '三机互联')] == ['三机 互联 (3)']


def test_link_preview_bounds_target_column():
    ok = [line('发送给', y=50), line('三机互联(3)', y=120), line('首页 - CodeYun', y=390)]
    actions.verify_forward_selection(ok, '三机互联', preview_key='首页-CodeYun')
    with pytest.raises(SceneNotFound):
        actions.verify_forward_selection(ok, '三机互联')  # no 聊天记录 preview for a link card


def test_link_readback_requires_same_url():
    import threading
    from backend.core.messaging import wechat_media_delivery as delivery
    stop = threading.Event()
    card = lambda sid, url, sender='bot': {'server_id': sid, 'local_id': 1, 'sender_username': sender,
                                           'appmsg': {'app_type': 5, 'url': url, 'title': 't'}}
    assert delivery.wait_link_card(FakeStorage([card('old', 'u'), card('new', 'u')]), 'g', 'bot', {'old'}, 'u', stop, 1)['server_id'] == 'new'
    with pytest.raises(RuntimeError):
        delivery.wait_link_card(FakeStorage([card('new', 'other')]), 'g', 'bot', set(), 'u', stop, 1)
    with pytest.raises(TimeoutError):
        delivery.wait_link_card(FakeStorage([card('new', 'u', sender='x')]), 'g', 'bot', set(), 'u', stop, 0.2)


def test_link_card_needs_host_below_and_no_record_footer():
    lines = [line('我: [链接] 首页 - CodeYun', x=460, y=100), line('聊天记录', x=460, y=160),  # merged-forward preview
             line('首页 - CodeYun', x=460, y=300), line('www.code4101.com', x=460, y=330)]          # real card
    assert actions.link_card_line(lines, '首页 - CodeYun', 'www.code4101.com')['y'] == 300
    with pytest.raises(SceneNotFound):
        actions.link_card_line(lines[:2], '首页 - CodeYun', 'www.code4101.com')
    twin = lines + [line('首页 - CodeYun', x=460, y=500), line('www.code4101.com', x=460, y=530)]
    with pytest.raises(SceneNotFound):
        actions.link_card_line(twin, '首页 - CodeYun', 'www.code4101.com')
