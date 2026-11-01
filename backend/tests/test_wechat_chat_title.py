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
