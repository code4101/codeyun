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
    monkeypatch.setattr(actions.time, 'sleep', lambda seconds: None)
    panel = SimpleNamespace(hwnd=1, size=(958, 1151), image=np.zeros((1151, 958, 3), np.uint8))
    monkeypatch.setattr(actions, 'scroll_messages', lambda ctx, delta, settle=2.0: panel)  # list never moves
    context = SimpleNamespace(is_visible=lambda *a, **k: panel, shape=lambda *a: None, frames=[],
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


def test_quote_key_from_archived_text_strips_group_prefix():
    from backend.core.messaging import wechat_media_delivery as delivery
    row = {'local_type': '1', 'sender_username': 'wxid_a', 'message_text': 'wxid_a:\n[Mac 逐条B 0902] 逐条转发素材，无需回复'}
    assert delivery.quote_key(row) == '[Mac 逐条B 0902] 逐'
    with pytest.raises(ValueError):
        delivery.quote_key({'local_type': '3', 'message_text': '[图片]'})
    with pytest.raises(ValueError):
        delivery.quote_key({'local_type': '1', 'message_text': '好的'})


def test_quote_readback_requires_title_and_refer():
    import threading
    from backend.core.messaging import wechat_media_delivery as delivery
    stop = threading.Event()
    quote = lambda sid, title, refer, sender='bot': {'server_id': sid, 'local_id': 1, 'sender_username': sender,
                                                     'appmsg': {'app_type': 57, 'title': title, 'refer': {'content': refer}}}
    rows = [quote('old', 'hi', 'K1 x'), quote('new', 'hi', 'K1 x')]
    assert delivery.wait_quote(FakeStorage(rows), 'g', 'bot', {'old'}, 'hi', 'K1', stop, 1)['server_id'] == 'new'
    with pytest.raises(RuntimeError):
        delivery.wait_quote(FakeStorage([quote('new', 'hi', 'other')]), 'g', 'bot', set(), 'hi', 'K1', stop, 1)
    with pytest.raises(TimeoutError):
        delivery.wait_quote(FakeStorage([quote('new', 'hi', 'K1', sender='x')]), 'g', 'bot', set(), 'hi', 'K1', stop, 0.2)


def test_quote_reply_rejects_blank_text_before_any_click():
    with pytest.raises(ValueError) as info:
        actions.quote_reply(SimpleNamespace(), '三机互联', 'K1', ' \n ')
    assert info.value.committed is False


def test_text_readback_requires_same_body_from_sender():
    import threading
    from backend.core.messaging import wechat_media_delivery as delivery
    stop = threading.Event()
    text = lambda sid, body, sender='bot': {'server_id': sid, 'local_id': 1, 'local_type': '1',
                                            'sender_username': sender, 'message_text': body}
    rows = [text('old', 'K1 种子'), text('new', 'K1 种子')]
    assert delivery.wait_text(FakeStorage(rows), 'u', 'bot', {'old'}, 'K1 种子', stop, 1)['server_id'] == 'new'
    group = text('new', 'bot:\nK1 种子')
    assert delivery.wait_text(FakeStorage([group]), 'g', 'bot', set(), 'K1 种子', stop, 1)['server_id'] == 'new'
    with pytest.raises(RuntimeError):
        delivery.wait_text(FakeStorage([text('new', 'K1 别的')]), 'u', 'bot', set(), 'K1 种子', stop, 1)
    with pytest.raises(TimeoutError):
        delivery.wait_text(FakeStorage([text('new', 'K1 种子', sender='x')]), 'u', 'bot', set(), 'K1 种子', stop, 0.2)


def test_forward_text_ambiguous_key_is_uncommitted_and_restores(monkeypatch):
    calls = []
    monkeypatch.setattr(actions, 'open_chat', lambda ctx, name, timeout=8.0: calls.append(('open', name)))
    monkeypatch.setattr(actions, 'scroll_to_latest', lambda ctx: None)
    monkeypatch.setattr(actions, '_restore_after_forward', lambda ctx, chat, reset: calls.append(('restore', chat)))
    panel = SimpleNamespace(hwnd=1, size=(958, 1151))
    context = SimpleNamespace(is_visible=lambda *a, **k: panel, shape=lambda *a: None,
                              _shape_box=lambda shape, size: (337, 122, 621, 669),
                              ocr=lambda frame, box=None: [line('[Win 测试 1830] K1'), line('[Win 测试 1830] K1 again')])
    with pytest.raises(SceneNotFound) as caught:
        actions.forward_text(context, '三机互联', '[Win 测试 1830]', '代号4101')
    assert caught.value.committed is False
    assert calls == [('open', '三机互联'), ('restore', '三机互联')]


def test_searched_target_rows_skip_search_box_echo():
    lines = [line('代号4101', y=40), line('联系人', y=90), line('代号4101', y=130), line('代号41011', y=180)]
    assert [r['y'] for r in actions.searched_target_rows(lines, '代号4101')] == [130]
    assert actions.searched_target_rows([line('代号4101', y=40)], '代号4101') == []


def test_bubble_starts_drops_quote_preview():
    lines = [line('[Win 测试 1830] K1'), line('考勤机器人: [Win 测试 1830] K1')]
    assert [l['text'] for l in actions.bubble_starts(lines, '[Win 测试 1830]')] == ['[Win 测试 1830] K1']


def test_verify_forward_selection_accepts_any_preview_key():
    right = [line('发送给：', y=50), line('代号4101', y=90), line('[逐条转发]共2条消息', y=140)]
    actions.verify_forward_selection(right, '代号4101', preview_key=('逐条转发', 'K1'))
    with pytest.raises(SceneNotFound):
        actions.verify_forward_selection(right, '代号4101', preview_key='聊天记录')


def test_forward_merged_rejects_unknown_mode_before_any_click():
    with pytest.raises(ValueError):
        actions.forward_merged(None, '三机互联', ['a'], '代号4101', mode='转发')


def test_wait_forward_each_order_and_count():
    from backend.core.messaging import wechat_media_delivery as delivery
    stop = SimpleNamespace(is_set=lambda: False, wait=lambda s: None)

    def text(sid, body, seq):
        return {'server_id': sid, 'local_id': seq, 'sort_seq': seq, 'local_type': '1', 'sender_username': 'bot', 'message_text': body}

    storage = lambda rows: SimpleNamespace(poll_updates=lambda: None,
                                           list_messages=lambda *a, **k: {'items': list(reversed(rows))})
    ok = [text('old', 'A 种子', 1), text('n1', 'A 种子', 2), text('n2', 'B 种子', 3)]
    found = delivery.wait_forward_each(storage(ok), 'u', 'bot', {'old'}, ['A', 'B'], stop, 1)
    assert [r['server_id'] for r in found] == ['n1', 'n2']
    with pytest.raises(RuntimeError):
        delivery.wait_forward_each(storage([text('n1', 'B', 2), text('n2', 'A', 3)]), 'u', 'bot', set(), ['A', 'B'], stop, 1)
    with pytest.raises(TimeoutError):
        delivery.wait_forward_each(storage([text('n1', 'A', 2)]), 'u', 'bot', set(), ['A', 'B'], stop, 0.2)


def test_mention_ids_and_nickname():
    from backend.core.messaging import wechat_media_delivery as delivery
    assert delivery.mention_ids('<msgsource><atuserlist><![CDATA[,wxid_b]]></atuserlist></msgsource>') == ['wxid_b']
    assert delivery.mention_ids('<msgsource><atuserlist>wxid_a,wxid_b</atuserlist></msgsource>') == ['wxid_a', 'wxid_b']
    assert delivery.mention_ids('') == []
    members = [{'username': 'me', 'display_name': ''}, {'username': 'b', 'display_name': ''},
               {'username': 'c', 'display_name': '老王'}, {'username': 'd', 'display_name': '老王'}]
    assert delivery.mention_nickname(members, 'b', 'code4103', 'me') == 'code4103'
    for member_id, contact in (('me', 'x'), ('zz', 'x'), ('c', ''), ('b', '')):
        with pytest.raises(ValueError):
            delivery.mention_nickname(members, member_id, contact, 'me')


def test_mention_rows_exact_only():
    lines = [line('code4103'), line('code41031'), line('code 4103')]
    assert len(actions.mention_rows(lines, 'code4103')) == 2


def test_mention_send_rejects_existing_draft_without_typing(monkeypatch):
    monkeypatch.setattr(actions, 'open_chat', lambda ctx, name, timeout=8.0: None)
    monkeypatch.setattr(actions, 'draft_is_empty', lambda ctx: False)
    discarded = []
    monkeypatch.setattr(actions, 'discard_own_draft', lambda ctx: discarded.append(1))
    context = SimpleNamespace(observe=lambda: [])
    with pytest.raises(RuntimeError) as caught:
        actions.mention_send(context, '三机互联', 'code4103', 'hi')
    assert caught.value.committed is False and discarded == []


def test_sticker_readback_waits_for_md5_and_checks_expected():
    import threading
    from backend.core.messaging import wechat_media_delivery as delivery
    stop = threading.Event()
    md5 = 'b7dd73ef75f25fed8b41f50b4d695ed2'

    def sticker(sid, digest=None, sender='bot', kind=47):
        content = '<msg><emoji md5="%s" type="2"/></msg>' % digest if digest else ''
        return {'server_id': sid, 'local_id': 1, 'local_type': kind, 'sender_username': sender, 'message_content': content}

    class Late(FakeStorage):  # row archived first, md5 written on a later poll
        polls = 0

        def poll_updates(self):
            self.polls += 1
            if self.polls >= 2:
                self.rows = [sticker('new', md5)]

    late = Late([sticker('new')])
    assert delivery.wait_sticker(late, 'g', 'bot', set(), stop, 5)['server_id'] == 'new' and late.polls >= 2
    assert delivery.wait_sticker(FakeStorage([sticker('new', md5)]), 'g', 'bot', set(), stop, 1,
                                 expect_md5=md5.upper())['server_id'] == 'new'
    with pytest.raises(RuntimeError):
        delivery.wait_sticker(FakeStorage([sticker('new', md5)]), 'g', 'bot', set(), stop, 1, expect_md5='0' * 32)
    with pytest.raises(RuntimeError):
        delivery.wait_sticker(FakeStorage([sticker('new', kind=1)]), 'g', 'bot', set(), stop, 1)
    with pytest.raises(TimeoutError):
        delivery.wait_sticker(FakeStorage([sticker('old', md5), sticker('new')]), 'g', 'bot', {'old'}, stop, 0.3)


def scroll_context(pages, calls):
    """Fake context whose OCR returns ``pages[i]`` after ``i`` upward scrolls."""
    state = {'page': 0}

    def panel():
        return SimpleNamespace(hwnd=1, size=(958, 1151), image=np.full((1151, 958, 3), state['page'] * 60 % 256, np.uint8))

    def scroll(context, delta, settle=2.0, events=1):
        calls.append(('scroll', delta))
        state['page'] = min(state['page'] + 1, len(pages) - 1)
        return panel()
    context = SimpleNamespace(is_visible=lambda *a, **k: panel(), shape=lambda *a: None, frames=[],
                              _shape_box=lambda shape, size: (337, 122, 621, 669),
                              ocr=lambda frame, box=None: pages[state['page']])
    return scroll, context


def patch_scrolling(monkeypatch, scroll, calls):
    monkeypatch.setattr(actions, 'scroll_messages', scroll)
    monkeypatch.setattr(actions, 'scroll_to_latest', lambda ctx: calls.append(('bottom',)))
    monkeypatch.setattr(actions.time, 'sleep', lambda seconds: None)


def test_locate_message_scrolls_up_until_unique_hit(monkeypatch):
    calls = []
    scroll, context = scroll_context([[line('最新 K9')], [line('中间 K8')], [line('[Win 测试] 唯一码K1')]], calls)
    patch_scrolling(monkeypatch, scroll, calls)
    _, _, hit = actions.locate_message(context, lambda lines: actions.unique_message_line(lines, '唯一码K1'), attempts=1)
    assert hit['text'] == '[Win 测试] 唯一码K1'
    assert [c for c in calls if c[0] == 'scroll'] == [('scroll', 120)] * 2  # scroll_page: one notch per wheel event


def test_locate_message_gives_up_at_top_and_returns_to_bottom(monkeypatch):
    calls = []
    scroll, context = scroll_context([[line('A')], [line('B')]], calls)
    patch_scrolling(monkeypatch, scroll, calls)
    with pytest.raises(actions.MessageNotVisible):
        actions.locate_message(context, lambda lines: actions.unique_message_line(lines, '不存在'), attempts=1)
    assert calls[-1] == ('bottom',) and len([c for c in calls if c[0] == 'scroll']) <= 3


def test_locate_message_ambiguous_on_older_page_fails_and_returns_to_bottom(monkeypatch):
    calls = []
    scroll, context = scroll_context([[line('A')], [line('K1 一'), line('K1 二')]], calls)
    patch_scrolling(monkeypatch, scroll, calls)
    with pytest.raises(SceneNotFound) as caught:
        actions.locate_message(context, lambda lines: actions.unique_message_line(lines, 'K1'), attempts=1)
    assert not isinstance(caught.value, actions.MessageNotVisible) and calls[-1] == ('bottom',)


def test_distinct_key_grows_past_shared_prefix_and_refuses_overlap():
    from backend.core.messaging import wechat_media_delivery as delivery
    text = lambda local_id, body: {'local_id': local_id, 'local_type': '1', 'sender_username': 'bot', 'message_text': body}
    seed, reply = text(48, '[Win 测试 1805] 引用素材Q1805'), text(49, '[Win 测试 1805] 引用回复验证，无需回复')
    quoted = {'local_id': 50, 'local_type': '1', 'message_text': '考勤机器人: [Win 测试 1805] 引用素材Q1805 x'}
    twin = text(51, '[Win 测试 1805] 引用素材Q1805 再发一次')
    assert delivery.distinct_key(seed, [seed, reply, quoted]) == '[Win 测试 1805] 引用素'
    assert delivery.distinct_key(text(1, '[Win 测试 183357] 唯一码YMRUA'), [seed])[:16] == '[Win 测试 183357]'
    with pytest.raises(ValueError):
        delivery.distinct_key(seed, [seed, reply, twin])


SRC48 = '[Win 测试 1805] 引用素材Q1805'
TXT49 = '[Win 测试 1805] 引用回复验证，无需回复'


def test_forward_preview_must_show_source_text_night6():
    right = lambda *texts: [line('发送给：', y=50), line('代号4101', y=90)] + [
        line(t, y=140 + 20 * i) for i, t in enumerate(texts)] + [line('给朋友留言', y=300), line('取消', y=360), line('发送', y=360)]
    # night6: source 48, but the dialog previewed 49 (shares the 16-char key)
    with pytest.raises(SceneNotFound):
        actions.verify_forward_selection(right(TXT49), '代号4101', preview_key='[Win 测试 1805] 引', expect_text=SRC48)
    actions.verify_forward_selection(right(SRC48), '代号4101', preview_key='[Win 测试 1805] 引', expect_text=SRC48)
    long = '[Win 测试 1805] 一条很长很长的消息，用来验证预览截断后仍以足够长前缀开头'
    actions.verify_forward_selection(right(long[:26] + '...'), '代号4101', preview_key='[Win', expect_text=long)
    actions.verify_forward_selection(right(long[:14], long[14:]), '代号4101', preview_key='[Win', expect_text=long)
    with pytest.raises(SceneNotFound):  # ellipsis after a too-short prefix
        actions.verify_forward_selection(right('[Win 测试 1805]...'), '代号4101', preview_key='[Win', expect_text=long)
    with pytest.raises(SceneNotFound):  # source is only a prefix of the previewed text
        actions.verify_forward_selection(right(SRC48 + '追加'), '代号4101', preview_key='[Win', expect_text=SRC48)
    assert actions.preview_matches([line('首页 - CodeYun', y=0), line('code4101.com', y=20)], '首页 - CodeYun')


def test_quote_preview_on_page_background_is_not_a_bubble_start():
    # colours measured on night6/up3.png: page 250, sent bubble (159,242,157) BGR
    image = np.full((200, 600, 3), 250, np.uint8)
    image[10:50, 300:590] = (159, 242, 157)
    lines = [line(TXT49, x=310, y=20, h=18),
             line('考勤机器人:', x=300, y=60, h=14), line(SRC48, x=380, y=60, h=14)]  # quote preview split by OCR
    actions.mark_bubbles(image, lines)
    assert [l['bubble'] for l in lines] == [True, False, False]
    assert actions.bubble_starts(lines, '[Win 测试 1805] 引用素') == []
    # on a bubble but not the first line of the source text: still refused
    assert actions.bubble_starts([{**line(TXT49), 'bubble': True}], '[Win 测试 1805] 引', SRC48) == []
    assert actions.bubble_starts([{**line('[Win 测试 1805] 引用素材'), 'bubble': True}], '[Win 测试 1805] 引', SRC48)


def chat_frame(offset=0, sticker=0):
    """Fake message area: text bars every 60px shifted by ``offset``; an animated 120px sticker at the bottom."""
    image = np.full((669, 621, 3), 240, np.uint8)
    for y in range(20 - offset % 60, 669, 60):
        image[max(y, 0):max(y + 20, 0), 40:520] = 30
    image[520:640, 460:580] = (sticker * 37) % 255
    return image


def test_frames_still_ignores_animated_sticker_but_not_scroll():
    assert actions.frames_still(chat_frame(sticker=1), chat_frame(sticker=2))  # only the sticker repaints
    assert not actions.frames_still(chat_frame(0, 1), chat_frame(30, 2))       # list moved
    assert not actions.frames_still(None, chat_frame())
    full = chat_frame(sticker=1)
    other = full.copy()
    other[100:500, 40:600] = 0                                                  # large repaint is not "still"
    assert not actions.frames_still(full, other)


def animated_context(frames):
    """Fake panel whose message area replays ``frames`` (cycled); the sticker never stops moving."""
    state = {'i': 0}

    def panel():
        image = np.zeros((1151, 958, 3), np.uint8)
        image[122:122 + 669, 337:337 + 621] = frames[state['i'] % len(frames)]
        state['i'] += 1
        return SimpleNamespace(hwnd=1, size=(958, 1151), image=image)
    scrolls = []
    windows = SimpleNamespace(scroll=lambda hwnd, x, y, delta: scrolls.append(delta))
    context = SimpleNamespace(is_visible=lambda *a, **k: panel(), shape=lambda *a: None, frames=[],
                              windows=windows, _shape_box=lambda shape, size: (337, 122, 621, 669))
    return context, scrolls


def test_scroll_to_latest_settles_with_animated_sticker(monkeypatch):
    monkeypatch.setattr(actions.time, 'sleep', lambda seconds: None)
    context, scrolls = animated_context([chat_frame(sticker=i) for i in range(5)])
    actions.scroll_to_latest(context)
    assert len(scrolls) == actions.LATEST_WHEEL_EVENTS  # one step; second look is already "still"
    assert all(delta < 0 for delta in scrolls)  # separate small wheel events, all downward


def test_scroll_to_latest_times_out_instead_of_hanging(monkeypatch):
    monkeypatch.setattr(actions.time, 'sleep', lambda seconds: None)
    context, scrolls = animated_context([chat_frame(offset=i * 7) for i in range(9)])  # list keeps moving
    # Was flaky: the real scroll_messages polls frames for 2s of wall time, so how
    # many of the 9 cycled frames it consumed varied; when the next look landed on
    # the same frame (multiple of 9) the list seemed "still" and no error was raised.
    # One wheel = one frame here, so successive looks always differ.
    monkeypatch.setattr(actions, 'scroll_messages',
                        lambda ctx, delta, **kw: ctx.windows.scroll(1, 0, 0, delta))
    with pytest.raises(SceneNotFound):
        actions.scroll_to_latest(context, max_steps=6)
    assert len(scrolls) == 6


def test_link_card_zero_hits_scrolls_and_quote_preview_is_skipped(monkeypatch):
    quote = [line('考勤机器人: [链接] 首页 - CodeYun', x=460, y=100), line('www.code4101.com', x=460, y=130)]
    with pytest.raises(actions.MessageNotVisible):
        actions.link_card_line(quote, '首页 - CodeYun', 'www.code4101.com')
    card = [line('首页 - CodeYun', x=460, y=300), line('www.code4101.com', x=460, y=330)]
    calls = []
    scroll, context = scroll_context([[line('最新')], quote, card], calls)
    patch_scrolling(monkeypatch, scroll, calls)
    _, _, hit = actions.locate_message(context, lambda lines: actions.link_card_line(lines, '首页 - CodeYun',
                                                                                     'www.code4101.com'), attempts=1)
    assert hit['y'] == 300 and len([c for c in calls if c[0] == 'scroll']) == 2


def test_share_link_searches_upward(monkeypatch):
    seen = {}
    monkeypatch.setattr(actions, '_forward_line', lambda *a, **k: seen.update(k) or {'line': 'x'})
    actions.share_link(SimpleNamespace(), '三机互联', '首页 - CodeYun', '代号4101', card_host='www.code4101.com')
    assert seen['scroll'] is True


def test_pick_key_accepts_text_file_and_image_and_rejects_duplicates():
    image = np.zeros((4, 4, 3), np.uint8)
    keys = [actions.pick_key(p) for p in ('a', {'file': 'x.txt'}, {'image': image})]
    assert len(set(keys)) == 3 and actions.pick_key({'image': image.copy()}) == keys[2]
    with pytest.raises(ValueError):
        actions.forward_merged(None, '群', [{'image': image}, {'image': image.copy()}], '人')
    with pytest.raises(ValueError):
        actions.pick_key({'other': 1})


def test_has_preview_text_and_comment_shown():
    right = [line('发送给', y=10), line('代号4101', y=40), line('逐条转发', y=90), line('[Win 研发 1629]', y=200)]
    assert actions.has_preview_text(right, ('逐条转发', 'x')) and not actions.has_preview_text(right, None)
    assert actions.comment_shown(right, '[Win研发 1629]') and actions.comment_shown([line('【Win 研发 1629】')], '[Win 研发 1629]')
    assert not actions.comment_shown(right, '[Win 研发 1630]')


def test_restore_blank_main_reshows_then_retries(monkeypatch):
    from types import SimpleNamespace
    calls, shown = [], []

    def once(ctx, chat, reset):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError(actions.MAIN_BLANK)

    monkeypatch.setattr(actions, '_restore_once', once)
    monkeypatch.setattr(actions.time, 'sleep', lambda seconds: None)
    context = SimpleNamespace(windows=SimpleNamespace(reshow_main=lambda: shown.append(1) or 'hidden'))
    actions._restore_after_forward(context, '群', '文件传输助手')
    assert calls == [1, 1] and shown == [1]


def test_record_search_hits_need_a_time_row_above():
    lines = [line('引用素材Q1805', y=58), line('考勤机器人', y=159), line('星期五18:05', y=159),
             line('[Win 测试 1805]引用素材Q1805', y=181)]
    assert [hit['y'] for hit in actions.record_search_hits(lines, '引用素材Q1805')] == [181]
    # No result: the window still echoes the keyword below the tabs, with no sender/time row above it.
    assert actions.record_search_hits([line('不存在Z9', y=58), line('搜索不存在Z9', y=200)], '不存在Z9') == []


def test_locate_message_falls_back_to_jump_after_page_budget(monkeypatch):
    calls = []
    scroll, context = scroll_context([[line('A')], [line('B')], [line('C')]], calls)
    patch_scrolling(monkeypatch, scroll, calls)

    def jump(ctx, chat, key):
        calls.append(('jump', chat, key))
        ctx.ocr = lambda frame, box=None: [line('[Win 测试 1805] 引用素材Q1805')]
    monkeypatch.setattr(actions, 'jump_to_message', jump)
    _, _, hit = actions.locate_message(context, lambda lines: actions.unique_message_line(lines, '引用素材Q1805'),
                                       attempts=1, max_pages=1, jump=('三机互联', '引用素材Q1805'))
    assert hit['text'].endswith('Q1805') and ('jump', '三机互联', '引用素材Q1805') in calls and calls[-1][0] == 'jump'


def test_locate_message_jump_failure_returns_to_bottom(monkeypatch):
    calls = []
    scroll, context = scroll_context([[line('A')], [line('B')]], calls)
    patch_scrolling(monkeypatch, scroll, calls)

    def jump(ctx, chat, key):
        raise actions.MessageNotVisible('命中 0 条', [])
    monkeypatch.setattr(actions, 'jump_to_message', jump)
    with pytest.raises(actions.MessageNotVisible):
        actions.locate_message(context, lambda lines: actions.unique_message_line(lines, 'Z'), attempts=1,
                               jump=('三机互联', 'Z'))
    assert calls[-1] == ('bottom',)
