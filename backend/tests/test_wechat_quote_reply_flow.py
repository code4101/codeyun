"""Group replies quote a superseded question; GUI locating waits for fresh messages."""
from types import SimpleNamespace

import pytest

from backend.core.messaging import wechat_media_delivery as media
from backend.core.messaging.wechat_delivery import prepare_reply, deliver_reply
from backend.core.messaging.wechat_vision import actions
from backend.core.messaging.wechat_vision.context import SceneNotFound
from backend.tests.test_wechat_message_routing import fixture_store, ingest, HOOK


def committed_error(value):
    exc = RuntimeError('quote failed')
    exc.committed = value
    return exc


def run(tmp_path, quote, text='第一段\n' + 'x' * 900):
    store = fixture_store(tmp_path)
    ingest(store, 1, '问题')
    store.record_message_route('group', 1, 'main')
    sent, quoted = [], []

    def quote_sender(chat_id, local_id, part, **kw):
        quoted.append((local_id, part))
        if isinstance(quote, Exception):
            raise quote
        return quote

    plan = prepare_reply(text, [], private=False)
    outcome = deliver_reply(store, HOOK, 1, text, plan, quote_local_id=7, quote_sender=quote_sender,
                            sender=lambda _, body, **kw: sent.append(body) or {'normal': True})
    return outcome, sent, quoted, plan


def test_quote_replaces_only_first_text_part(tmp_path):
    outcome, sent, quoted, plan = run(tmp_path, {'quoted': True})
    assert outcome == 'sent' and len(plan.parts) == 2
    assert quoted == [(7, plan.parts[0][1])] and sent == [plan.parts[1][1]]


def test_quote_not_needed_sends_normally(tmp_path):
    outcome, sent, quoted, plan = run(tmp_path, None)
    assert outcome == 'sent' and len(quoted) == 1 and sent == [part for _, part in plan.parts]


def test_uncommitted_quote_falls_back_to_normal_send(tmp_path):
    outcome, sent, quoted, plan = run(tmp_path, committed_error(False))
    assert outcome == 'sent' and sent == [part for _, part in plan.parts]


@pytest.mark.parametrize('committed', [True, None])
def test_possibly_sent_quote_is_never_resent(tmp_path, committed):
    exc = committed_error(committed) if committed is not None else RuntimeError('unknown')
    outcome, sent, quoted, _ = run(tmp_path, exc)
    assert outcome == 'uncertain' and sent == []


def test_no_quote_without_target(tmp_path):
    store = fixture_store(tmp_path)
    ingest(store, 1, '问题')
    store.record_message_route('group', 1, 'main')
    sent = []
    plan = prepare_reply('好', [], private=False)
    assert deliver_reply(store, HOOK, 1, '好', plan, quote_sender=lambda *a, **k: pytest.fail('quoted'),
                         sender=lambda _, body, **kw: sent.append(body) or {}) == 'sent'
    assert sent == ['好']


class Storage:
    def __init__(self, rows):
        self.rows = rows

    def list_messages(self, chat, limit=30, include_resources=False):
        return {'items': self.rows}


def msg(local_id, sender, at):
    return {'local_id': local_id, 'sender_username': sender, 'create_time': at}


@pytest.fixture
def archive(monkeypatch):
    import pyxllib.autogui.wechat_accounts as accounts
    from backend.core.messaging import wechat_resource_acquisition
    state = {'rows': [], 'quoted': []}
    monkeypatch.setattr(accounts, 'get_account_storage', lambda account: Storage(state['rows']))
    monkeypatch.setattr(wechat_resource_acquisition, 'poll_archive', lambda storage: None)
    monkeypatch.setattr(media, 'quote_reply', lambda chat, local_id, text, **kw: state['quoted'].append(local_id) or {'q': 1})
    return state


def test_reply_quoting_only_when_others_spoke_since(archive):
    archive['rows'][:] = [msg(5, 'alice', 1), msg(6, 'bot', 2)]
    assert media.reply_quoting('1@chatroom', 5, '答复', sender_account_id='bot') is None
    archive['rows'].append(msg(7, 'carol', 3))
    assert media.reply_quoting('1@chatroom', 5, '答复', sender_account_id='bot') == {'q': 1}
    assert archive['quoted'] == [5]


def test_reply_quoting_supports_multiline(archive):
    archive['rows'][:] = [msg(5, 'alice', 1), msg(7, 'carol', 3)]
    assert media.reply_quoting('1@chatroom', 5, '一\n二', sender_account_id='bot') == {'q': 1}
    assert archive['quoted'] == [5]


def test_reply_quoting_archive_error_is_uncommitted(monkeypatch):
    import pyxllib.autogui.wechat_accounts as accounts

    def broken(account):
        raise OSError('db')

    monkeypatch.setattr(accounts, 'get_account_storage', broken)
    with pytest.raises(OSError) as caught:
        media.reply_quoting('1@chatroom', 5, '答复', sender_account_id='bot')
    assert caught.value.committed is False


def line(text):
    return {'text': text, 'x': 0, 'y': 0, 'w': 40, 'h': 16}


def fake_context(frames):
    panel = SimpleNamespace(hwnd=1, size=(958, 1151))
    seen = iter(frames)
    return SimpleNamespace(is_visible=lambda *a, **k: panel, shape=lambda *a: None,
                           _shape_box=lambda shape, size: (0, 0, 10, 10), ocr=lambda frame, box=None: next(seen))


def test_locate_latest_waits_for_fresh_message(monkeypatch):
    scrolls = []
    monkeypatch.setattr(actions, 'scroll_to_latest', lambda ctx: scrolls.append(1))
    monkeypatch.setattr(actions.time, 'sleep', lambda seconds: None)
    context = fake_context([[line('旧消息')], [line('旧消息')], [line('刚发的 K1')]])
    _, _, hit = actions.locate_latest(context, lambda lines: actions.unique_message_line(lines, 'K1'))
    assert hit['text'] == '刚发的 K1' and len(scrolls) == 3


def test_locate_latest_fails_fast_on_ambiguous(monkeypatch):
    monkeypatch.setattr(actions, 'scroll_to_latest', lambda ctx: None)
    monkeypatch.setattr(actions.time, 'sleep', lambda seconds: pytest.fail('retried'))
    context = fake_context([[line('K1'), line('K1 again')]])
    with pytest.raises(SceneNotFound) as caught:
        actions.locate_latest(context, lambda lines: actions.unique_message_line(lines, 'K1'))
    assert not isinstance(caught.value, actions.MessageNotVisible)


def test_restore_retries_once(monkeypatch):
    calls = []

    def once(ctx, chat, reset):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError('微信主窗口截图为空')

    monkeypatch.setattr(actions, '_restore_once', once)
    monkeypatch.setattr(actions.time, 'sleep', lambda seconds: None)
    from types import SimpleNamespace
    actions._restore_after_forward(SimpleNamespace(windows=SimpleNamespace(reshow_main=lambda: 'shown')), '群', '文件传输助手')
    assert calls == [1, 1]
