from backend.core.messaging.wechat_media_delivery import unread_targets
from backend.core.messaging.wechat_vision import actions


def line(text, x, y, w=120, h=16):
    return {'text': text, 'x': x, 'y': y, 'w': w, 'h': h}


def test_list_row_key_drops_time_and_truncation():
    assert actions.list_row_key('山中薪单月觉观网课义...昨天21:16') == '山中薪单月觉观网课义'
    assert actions.list_row_key('三清道宗') == '三清道宗'
    assert actions.list_row_key('觉观网课-义工群 昨天19:20') == '觉观网课-义工群'


def test_list_name_lines_skip_previews():
    lines = [line('三清道宗', 116, 159), line('[5条]风雪：我魔道材料', 116, 181),
             line('公众号', 114, 221), line('凡人修仙传', 115, 246), line('13:19', 296, 160)]
    assert [item['text'] for item in actions.list_name_lines(lines)] == ['三清道宗', '公众号']


def test_list_rows_for_requires_unique_name():
    known = ['5034第27届觉观网课', '5034第28届觉观网课', '三清道宗']
    truncated = [line('5034第2...', 116, 100)]
    assert actions.list_rows_for(truncated, '5034第27届觉观网课', known) == []
    full = [line('5034第27届觉观网课', 116, 100), line('三清道宗', 116, 165)]
    assert [row['y'] for row in actions.list_rows_for(full, '5034第27届觉观网课', known)] == [100]
    # a leading icon OCRs as a stray character
    icon = [line('曹修仙阁小助... @37手... 昨天17:04', 118, 875)]
    assert len(actions.list_rows_for(icon, '♕修仙阁小助手-圆圆', known + ['♕修仙阁小助手-圆圆'])) == 1


def test_title_matches_tolerates_icon_and_corp_tail():
    assert actions.title_matches('修仙阁小助手-圆圆@37手游', '♕修仙阁小助手-圆圆')
    assert actions.title_matches('CodeHub', 'CodeHub')
    assert actions.title_matches('25年1月(中心教室)念住初阶网课', '25年1月（中心教室）念住初阶网课')
    assert not actions.title_matches('三清道宗', '未来社微信分部')
    assert not actions.title_matches('', '三清道宗')


def test_unread_targets_order_entries_and_folded_last():
    chats = [{'username': 'a@chatroom', 'name': '甲', 'is_folded': False},
             {'username': 'f@chatroom', 'name': '折叠群', 'is_folded': True},
             {'username': 'z@chatroom', 'name': '已读', 'is_folded': False}]
    sessions = {'f@chatroom': 3, '@placeholder_foldgroup': 3, 'a@chatroom': 2, 'z@chatroom': 0,
                'brandsessionholder': 1, 'gh_x': 1}
    plan = unread_targets(chats, sessions)
    assert [item['name'] for item in plan] == ['甲', '公众号', '折叠的聊天', '折叠群']
    assert plan[1]['back'] and not plan[2]['back'] and plan[3]['kind'] == 'chat'


def test_clear_unread_clicks_once_and_reads_back(monkeypatch):
    clicks, counts = [], {'u': [5, 0]}

    class Frame:
        size = (958, 1151)

    class Windows:
        def guard_appex(self):
            pass

    class Context:
        windows = Windows()
        main_frame = Frame()

        def click_box(self, frame, box):
            clicks.append(box)

        def observe(self):
            return []

    monkeypatch.setattr(actions, 'find_list_row', lambda ctx, name, known: line(name, 116, 100))
    monkeypatch.setattr(actions, '_check_list_safe', lambda ctx: None)
    monkeypatch.setattr(actions, 'chat_title', lambda ctx: '甲')
    monkeypatch.setattr(actions.time, 'sleep', lambda s: None)
    result = actions.clear_unread(Context(), [{'username': 'u', 'name': '甲', 'kind': 'chat'}],
                                  readback=lambda user: counts[user].pop(0), known=['甲'])
    assert len(clicks) == 1 and result[0]['status'] == 'cleared' and result[0]['unread_after'] == 0


def test_clear_unread_stops_on_wrong_chat(monkeypatch):
    import pytest

    class Context:
        class windows:
            @staticmethod
            def guard_appex():
                pass
        main_frame = None
        frames = []

        def click_box(self, frame, box):
            pass

        def observe(self):
            return []

    monkeypatch.setattr(actions, 'find_list_row', lambda ctx, name, known: line(name, 116, 100))
    monkeypatch.setattr(actions, '_check_list_safe', lambda ctx: None)
    monkeypatch.setattr(actions, 'chat_title', lambda ctx: '别的群')
    monkeypatch.setattr(actions.time, 'sleep', lambda s: None)
    with pytest.raises(actions.SceneNotFound):
        actions.clear_unread(Context(), [{'username': 'u', 'name': '甲', 'kind': 'chat'}],
                             readback=lambda user: 1, known=['甲'])


def test_unread_targets_open_folder_even_when_entry_reads_zero():
    chats = [{'username': 'f@chatroom', 'name': '折叠群', 'is_folded': True}]
    assert [item['name'] for item in unread_targets(chats, {'f@chatroom': 2})] == ['折叠的聊天', '折叠群']
    assert unread_targets(chats, {'f@chatroom': 0}) == []


def test_missing_session_uses_unique_search_and_readback(monkeypatch):
    from types import SimpleNamespace
    searched = []
    context = SimpleNamespace(main_frame=None, frames=[], observe=lambda: None,
        windows=SimpleNamespace(guard_appex=lambda: None))
    monkeypatch.setattr(actions, 'find_list_row', lambda *args: None)
    monkeypatch.setattr(actions, 'open_chat', lambda context, name, **kwargs: searched.append((name, kwargs)))
    monkeypatch.setattr(actions, '_check_list_safe', lambda context: None)
    monkeypatch.setattr(actions, 'chat_title', lambda context: '移动 晓金')
    monkeypatch.setattr(actions.time, 'sleep', lambda seconds: None)
    result = actions.clear_unread(context,
        [{'username': 'u@openim', 'name': '移动 晓金', 'kind': 'chat'}],
        readback=lambda username: 0, known=['移动 晓金'])
    assert searched == [('移动 晓金', {'allow_corporate_suffix': True})]
    assert result[0]['opened_via'] == 'unique_search'
    assert result[0]['status'] == 'cleared'


def test_corporate_search_requires_exact_name_boundary_and_contact_section():
    from types import SimpleNamespace
    rows = [line('联系人', 10, 10), line('移动晓金@江洪营业厅', 70, 40),
            line('移动晓金二@其他', 70, 70), line('聊天记录', 10, 100),
            line('移动晓金@聊天记录', 70, 130)]
    context = SimpleNamespace(ocr=lambda popup: rows)
    assert actions.search_rows(context, None, '移动 晓金') == []
    found = actions.search_rows(context, None, '移动 晓金', allow_corporate_suffix=True)
    assert len(found) == 1 and found[0]['text'] == '移动晓金@江洪营业厅'
