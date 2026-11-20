"""聊天标题核对：群人数「(N)」与群备注「备注(N)群名」。"""
from backend.core.messaging.wechat_vision import actions


def test_plain_titles():
    assert actions.is_title('CodeHub', 'CodeHub')
    assert actions.is_title('CodeHub (3)', 'CodeHub')
    assert actions.is_title('CodeHub（3）', 'CodeHub')
    assert not actions.is_title('CodeHub (3)', 'Code')
    assert not actions.is_title('别的群(3)', '群')
    assert not actions.is_title('', '群') and not actions.is_title('群', '')


def test_remark_title_matches_remark_or_group_name():
    title = '觉观网课-义工群(224)山中薪教室义工群（网课班委群）'
    assert actions.is_title(title, '觉观网课-义工群')
    assert actions.is_title(title, '山中薪教室义工群(网课班委群)')
    assert not actions.is_title(title, '觉观网课')
    assert actions.title_count(title, '觉观网课-义工群') == 224


def test_names_holding_bracketed_digits():
    assert actions.is_title('25年1月(2)班(30)', '25年1月(2)班')
    assert actions.title_count('25年1月(2)班(30)', '25年1月(2)班') == 30
    # 备注 and 群名 both with digits in brackets: every (N) is tried.
    title = '2408第(26)届(318)5034第27届觉观网课旁听教室（原26）'
    assert actions.is_title(title, '2408第(26)届')
    assert actions.title_count(title, '2408第(26)届') == 318
    assert actions.is_title('培训(3)', '培训(3)')  # private chat whose name ends in (3)
    assert actions.title_count('培训', '培训') is None


def test_open_chat_accepts_remark_title_without_searching(monkeypatch):
    monkeypatch.setattr(actions, 'chat_title', lambda ctx: '2404禅宗2期4阶(57)CZ普及班四阶中心教室')

    class Context:
        def observe(self):
            return []

        def go_scene(self, *args, **kwargs):
            raise AssertionError('already open: no search')

    actions.open_chat(Context(), '2404禅宗2期4阶')


def test_open_chat_types_query_before_waiting_for_search_results(monkeypatch):
    from types import SimpleNamespace

    frame = SimpleNamespace(size=(958, 1151))
    calls = []
    field = {'text': '搜索', 'x': 80, 'y': 20, 'w': 24, 'h': 15}
    results = SimpleNamespace()
    row = {'x': 20, 'y': 30, 'w': 70, 'h': 20}

    def wait_until(predicate, **kwargs):
        assert ('type', 'dzsw') in calls
        return predicate(ctx)

    ctx = SimpleNamespace(
        observe=lambda: None, main_frame=frame, ocr=lambda *args: [field],
        click_box=lambda target, box: calls.append((target, box)),
        windows=SimpleNamespace(main_hwnd=1, type_text=lambda hwnd, text: calls.append(('type', text))),
        wait_until=wait_until,
        wait_for=lambda name, **kwargs: calls.append(('absent', name)) if kwargs['absent'] else None,
    )
    monkeypatch.setattr(actions, 'close_popups', lambda context: None)
    monkeypatch.setattr(actions, 'chat_title', lambda context: 'dzsw (3)' if len(calls) >= 3 else '其他群')
    monkeypatch.setattr(actions, 'stable_search_row', lambda context, name: (results, row))
    actions.open_chat(ctx, 'dzsw')
    assert calls == [(frame, (80, 20, 24, 15)), ('type', 'dzsw'),
                     (results, (20, 30, 70, 20)), ('absent', '搜索结果')]
