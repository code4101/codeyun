"""User-specified quote: locate a history message in this chat/account, then reply with a native quote card."""
import copy
import json
import threading
import time
from types import SimpleNamespace

import pytest

from backend.core.ai import steward
from backend.core.messaging import wechat_ds
from backend.core.messaging import wechat_media_delivery as media
from backend.core.messaging.wechat_agent_store import AgentStore
from backend.tests.test_ds_steward import setup, reply  # noqa: F401  (privacy fixture)

TARGET = '示例目标短句'


def row(local_id, text, sender='player', kind=1):
    return {'local_id': local_id, 'server_id': 1000 + local_id, 'local_type': kind, 'sender_username': sender,
            'create_time': local_id, 'message_text': text}


ARCHIVES = {
    'bot': {'1@chatroom': [row(3, TARGET), row(4, '示例目标短句以外的补充'), row(5, '另一句：示例目标短句也在这'),
                           row(6, '好'), row(7, '<img/>', kind=3),
                           row(9, f'@机器人 请引用历史消息“{TARGET}”回复“我学会引用回复了”', sender='owner')],
            '2@chatroom': [row(3, '只在别的聊天里的独特句子')]},
    'other-bot': {'1@chatroom': [row(3, '只在别的账号里的独特句子')]},
}


class FakeStorage:
    def __init__(self, account):
        self.account = account

    def poll_updates(self):
        pass

    queries = []

    def list_messages(self, chat_id, q=None, message_type=None, limit=50, include_resources=True, local_id=None):
        # Like the archive, ``q`` only sees plain message_text (never a compressed card body).
        FakeStorage.queries.append(q)
        rows = sorted(ARCHIVES[self.account].get(chat_id, []), key=lambda r: -r['local_id'])
        rows = [r for r in rows if (local_id is None or r['local_id'] == local_id)
                and (q is None or q in r['message_text'])
                and (message_type is None or str(r['local_type']) == message_type)]
        return {'items': rows[:limit]}


@pytest.fixture
def archive(monkeypatch):
    import pyxllib.autogui.wechat_accounts as accounts
    monkeypatch.setattr(accounts, 'get_account_storage', FakeStorage)


def find(chat='1@chatroom', **kw):
    return media.find_quote_targets(chat, sender_account_id=kw.pop('account', 'bot'), **kw)


def test_text_exact_match_wins_and_excludes_request(archive):
    result = find(text=TARGET, exclude_local_ids=[9])
    assert result['status'] == 'found' and result['target']['local_id'] == 3


def test_text_ambiguous_returns_candidates(archive):
    result = find(text='示例目标', exclude_local_ids=[9])
    assert result['status'] == 'ambiguous' and result['total'] == 3
    assert [c['local_id'] for c in result['candidates']] == [5, 4, 3]


def test_missing_and_scoped_to_chat_and_account(archive):
    assert find(text='不存在的句子')['status'] == 'missing'
    assert find(text='只在别的聊天里的独特句子')['status'] == 'missing'
    assert find(text='只在别的账号里的独特句子')['status'] == 'missing'
    assert find(account='other-bot', text='只在别的账号里的独特句子')['status'] == 'found'


def test_local_id_lookup(archive):
    assert find(local_id=4)['target']['text'] == '示例目标短句以外的补充'
    assert find(local_id=99)['status'] == 'missing'
    assert find(local_id=6)['status'] == 'unquotable'  # 少于 4 字
    assert find(local_id=7)['status'] == 'unquotable'  # 非文本
    with pytest.raises(ValueError):
        find(local_id=3, text=TARGET)
    with pytest.raises(ValueError):
        find()


def failing(committed):
    def quote(*a, **kw):
        exc = RuntimeError('输入框已有草稿')
        exc.committed = committed
        raise exc
    return quote


def test_explicit_quote_never_silently_degrades():
    plain = []
    sender = lambda chat, text, **kw: plain.append(text) or {'plain': True}
    ok = media.explicit_quote_sender(sender, lambda *a, **kw: {'quoted': True})
    assert ok('1@chatroom', 3, '好的', sender_account_id='bot') == {'quoted': True} and plain == []
    result = media.explicit_quote_sender(sender, failing(False))('1@chatroom', 3, '好的', sender_account_id='bot')
    assert result['quote_failed'] and plain == ['（未能引用指定的历史消息：输入框已有草稿）\n好的']
    for committed in (True, None):
        with pytest.raises(RuntimeError):
            media.explicit_quote_sender(sender, failing(committed))('1@chatroom', 3, '好的', sender_account_id='bot')
    assert len(plain) == 1


def quote_call(args, call_id='q1'):
    call = {'id': call_id, 'type': 'function', 'function': {
        'name': 'quote_history_message', 'arguments': json.dumps(args, ensure_ascii=False)}}
    return {'provider': 'deepseek-official', 'content': '', 'tool_calls': [call],
            'message': {'role': 'assistant', 'content': '', 'tool_calls': [call]}}


def ds_turn(tmp_path, monkeypatch, args, answer, *, calls=None, quote=None, sender=None):
    store = AgentStore(tmp_path / 'events.sqlite')
    store.ensure_hook('ds', 'bot', '1@chatroom')
    store.ingest('bot', {'events': [{'message_id': '9', 'local_id': 9, 'chat_id': '1@chatroom', 'sender_id': 'owner',
        'timestamp': time.time(), 'text': f'@机器人 请引用历史消息“{TARGET}”回复“我学会引用回复了”',
        'message_type': 1, 'mentions': ['bot']}], 'cursor': {'n': 9}})
    monkeypatch.setattr(wechat_ds, 'chat_with_provider', lambda **kw: {'content': '{"respond": true}'})
    seen, responses = [], iter([*(calls or [quote_call(args)]), reply(answer)])
    def ds(**kw):
        seen.append(copy.deepcopy(kw))
        return next(responses)
    monkeypatch.setattr(steward, 'chat_with_provider', ds)
    quoted, plain = [], []
    monkeypatch.setattr(media, 'quote_reply', quote or (lambda chat, local_id, text, **kw:
                        quoted.append((chat, local_id, text, kw['sender_account_id'])) or {'quoted': True}))
    service = SimpleNamespace(store=store, stop_event=threading.Event(), workers=[], last_poll_at=None,
                              last_error=None, poll_once=lambda: None, config={},
                              sender=sender or (lambda chat, text, **kw: plain.append(text) or {'plain': True}))
    done = wechat_ds.process_ds_hook(service, {'key': 'ds', 'account_id': 'bot', 'chat_id': '1@chatroom'})
    assert done is (sender is None)
    return seen, quoted, plain, store


def test_ds_quotes_user_specified_history_message(setup, archive, tmp_path, monkeypatch):
    seen, quoted, plain, store = ds_turn(tmp_path, monkeypatch, {'text': TARGET}, '我学会引用回复了')
    # Visible to DS even without execution authority; the request itself is excluded from matching.
    assert 'quote_history_message' in [t['function']['name'] for t in seen[0]['tools']]
    assert json.loads(seen[1]['messages'][-1]['content'])['target']['local_id'] == 3
    assert quoted == [('1@chatroom', 3, '我学会引用回复了', 'bot')] and plain == []
    assert store.get_meta('ds_steward:ds').get('pending') is None


def test_ds_ambiguous_target_is_not_quoted(setup, archive, tmp_path, monkeypatch):
    seen, quoted, plain, _ = ds_turn(tmp_path, monkeypatch, {'text': '示例目标'}, '找到多条，请指明是哪一条？')
    assert json.loads(seen[1]['messages'][-1]['content'])['status'] == 'ambiguous'
    assert quoted == [] and plain == ['找到多条，请指明是哪一条？']


def test_ds_multiline_answer_quotes_first_line_only(setup, archive, tmp_path, monkeypatch):
    _, quoted, plain, _ = ds_turn(tmp_path, monkeypatch, {'local_id': 3}, '我学会引用回复了\n补充说明')
    assert [q[2] for q in quoted] == ['我学会引用回复了'] and plain == ['补充说明']


def test_native_quote_removes_duplicate_textual_question_header():
    from backend.core.messaging.wechat_delivery import prepare_reply, quote_first_line
    plan = prepare_reply('CODECLAW_REPLY_TO: 1\n明天下午三点\n请准时参加',
                         [{'seq': 1, 'local_id': 3, 'text': '会议什么时候开始？'}], private=True)
    quote_first_line(plan)
    assert plan.parts == [('text', '明天下午三点'), ('text', '请准时参加')]
    assert plan.groups[0]['quote_mode'] == 'native'


# --- quote cards, recent-scan text lookup, readback identity, strict failure ---

CARD_TYPE = (57 << 32) | 49  # archive local_type: base type 49 in the low 32 bits


def card(local_id, title, refer, sender='player', kind=CARD_TYPE):
    # message_text stays empty: the archive keeps the card body compressed, so ``q`` cannot see the title.
    return {**row(local_id, '', sender=sender, kind=kind),
            'appmsg': {'app_type': 57, 'title': title, 'refer': {'content': refer, 'svrid': '1020'}}}


ARCHIVES['bot']['3@chatroom'] = [
    row(20, '明天几点开会'), card(21, '好的收到了', '明天几点开会'),
    row(22, '上面那条“好的收到了”是回复开会时间的'), card(23, '普通卡片的标题', '', kind=49),
    row(24, '重复的一句话'), row(25, '重复的一句话'),
    row(26, '今天下午三点开会'), row(27, '今天下午三点开会改到四点'),
    row(28, '@机器人 引用“好的收到了”回复', sender='owner')]


def test_text_lookup_scans_recent_messages_unfiltered_and_prefers_exact_card_title(archive):
    FakeStorage.queries.clear()
    result = find('3@chatroom', text='好的收到了', exclude_local_ids=[28])
    # The explanation also contains the phrase; the card's exact title wins.
    assert result['status'] == 'found' and result['target']['local_id'] == 21
    assert result['target']['server_id'] == '1021' and set(FakeStorage.queries) == {None}
    # A card's refer is an older message, never the card's own body.
    assert find('3@chatroom', text='明天几点开会')['target']['local_id'] == 20


def test_card_requires_base_type_49_and_app_type_57(archive):
    assert media.quotable_body(card(1, '标题', '', kind=49)) == '标题'
    assert media.quotable_body(card(1, '标题', '', kind=CARD_TYPE)) == '标题'
    assert media.quotable_body(card(1, '标题', '', kind=(57 << 32) | 3)) == ''
    assert media.quotable_body({**card(1, '标题', ''), 'appmsg': {'app_type': 5, 'title': '标题'}}) == ''
    assert find('3@chatroom', local_id=21)['status'] == 'found'  # 5-char card title is its own key


def test_older_than_scan_is_missing_with_local_id_hint(archive):
    result = find('3@chatroom', text='明天几点开会', scan=3)
    assert result['status'] == 'missing' and '最近 3 条' in result['reason'] and 'local_id' in result['reason']
    assert find('3@chatroom', local_id=20, scan=3)['status'] == 'found'


def test_duplicates_are_ambiguous_and_same_prefix_exact_wins(archive):
    assert find('3@chatroom', text='重复的一句话')['status'] == 'ambiguous'
    assert find('3@chatroom', local_id=24)['status'] == 'unquotable'  # GUI cannot tell the twins apart
    assert find('3@chatroom', text='今天下午三点开会')['target']['local_id'] == 26
    assert find('3@chatroom', text='三点开会', exclude_local_ids=[28])['status'] == 'ambiguous'


class Readback:
    def __init__(self, *rows):
        self.rows = list(rows)

    def poll_updates(self):
        pass

    def list_messages(self, chat_id, limit=30, include_resources=True, **kw):
        return {'items': self.rows[:limit]}


def test_readback_rejects_quote_of_wrong_server_id():
    sent = {**card(30, '我学会引用回复了', '好的收到了', sender='bot'), 'server_id': 2030}
    wait = lambda source: media.wait_quote(Readback(sent), '3@chatroom', 'bot', set(), '我学会引用回复了',
                                           '好的收到了', threading.Event(), 1, source_server_id=source)
    assert wait(1020)['local_id'] == 30
    with pytest.raises(RuntimeError, match='server_id=1020'):
        wait(1021)  # same refer text, but another message was quoted


def test_strict_quote_failure_whose_notice_also_fails_never_sends_plain_body(setup, archive, tmp_path, monkeypatch):
    attempts = []
    def sender(chat, text, **kw):
        attempts.append(text)
        exc = RuntimeError('发送失败')
        exc.committed = False
        raise exc
    *_, store = ds_turn(tmp_path, monkeypatch, {'text': TARGET}, '我学会引用回复了',
                        quote=failing(False), sender=sender)
    assert attempts == ['（未能引用指定的历史消息：输入框已有草稿）\n我学会引用回复了']
    assert store.uncertain_replies('ds')


def test_failed_lookup_disarms_earlier_quote(setup, archive, tmp_path, monkeypatch):
    real = media.find_quote_targets
    def flaky(*a, **kw):
        if kw.get('local_id') == 4:
            raise RuntimeError('归档不可读')
        return real(*a, **kw)
    monkeypatch.setattr(wechat_ds, 'find_quote_targets', flaky)
    seen, quoted, plain, _ = ds_turn(tmp_path, monkeypatch, None, '没能定位，未引用',
                                     calls=[quote_call({'text': TARGET}), quote_call({'local_id': 4}, 'q2')])
    assert json.loads(seen[2]['messages'][-1]['content'])['ok'] is False
    assert quoted == [] and plain == ['没能定位，未引用']


def test_http_quote_reply_text_must_be_single_line():
    from pydantic import ValidationError
    from backend.api.wechat_archive import WeChatQuoteReplyRequest
    body = {'chat_id': '1@chatroom', 'source_local_id': 3, 'sender_account_id': 'bot'}
    assert WeChatQuoteReplyRequest(**body, text='单行回复').text == '单行回复'
    for text in ('第一行\n第二行', '回车\r', '   '):
        with pytest.raises(ValidationError):
            WeChatQuoteReplyRequest(**body, text=text)


def test_codex_hook_strips_directive_and_quotes_the_named_message(tmp_path, monkeypatch):
    from backend.core.messaging.wechat_agent import ATTENDANCE_ACCOUNT, OWNER_ACCOUNT
    from backend.tests.test_wechat_agent import PlainClient, ingest, owner_event, private_service
    import pyxllib.autogui.wechat_accounts as accounts
    store = AgentStore(tmp_path / 'events.sqlite')
    store.ensure_hook(key='owner', account_id=ATTENDANCE_ACCOUNT, chat_id=OWNER_ACCOUNT)
    archive_rows = [row(4, '示例目标短句以外的补充'), row(3, TARGET)]
    monkeypatch.setattr(accounts, 'get_account_storage', lambda account: SimpleNamespace(
        poll_updates=lambda: None,
        list_messages=lambda chat, limit=50, local_id=None, **kw: {'items': [
            r for r in archive_rows if chat == OWNER_ACCOUNT and local_id in (None, r['local_id'])][:limit]}))
    quoted, sent = [], []
    monkeypatch.setattr(media, 'quote_reply', lambda chat, local_id, text, **kw:
                        quoted.append((chat, local_id, text)) or {'quoted': True})
    svc, hook = private_service(store, lambda _, text, **kw: sent.append(text) or {})
    ingest(store, owner_event(1, f'请引用“{TARGET}”回复'))
    assert svc.process_hook(hook, PlainClient('CODECLAW_QUOTE: 3\n我学会引用回复了\n补充说明'))
    assert quoted == [(OWNER_ACCOUNT, 3, '我学会引用回复了')]
    assert sent == ['补充说明']
