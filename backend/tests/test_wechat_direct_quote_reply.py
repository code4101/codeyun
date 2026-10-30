"""直连群回复复用 reply_quoting：首段交给 quote_sender 决定是否引用，私聊不引用。"""
from backend.tests.test_wechat_direct_worker import FakeRelay, build, make_chat


def committed_error(value):
    exc = RuntimeError('quote failed')
    exc.committed = value
    return exc


def run(tmp_path, quote, *, chat=None):
    quoted = []

    def quote_sender(chat_id, local_id, text, **kw):
        quoted.append((chat_id, local_id, text, kw['sender_account_id']))
        if isinstance(quote, Exception):
            raise quote
        return quote

    relay = FakeRelay({'status': 'ok', 'text': '查好了'})
    worker, inbox, clock, store, sent, _, chat = build(tmp_path, relay, quote_sender=quote_sender,
                                                       chat=chat or make_chat(tmp_path, debounce_seconds=0))
    inbox.add('今天谁值班', name='甲', sender='wxid_jia0001')
    asked = inbox.add('@管家 查考勤', mention=True, name='乙')
    return worker.step(), sent, quoted, asked, chat


def test_group_reply_quotes_the_question_via_quote_sender(tmp_path):
    outcome, sent, quoted, asked, chat = run(tmp_path, {'quoted': True})
    assert outcome == 'replied' and sent == []
    assert quoted == [(chat['chat_id'], asked, '查好了', chat['account_id'])]


def test_quote_not_needed_sends_normally(tmp_path):
    outcome, sent, quoted, _, _ = run(tmp_path, None)
    assert outcome == 'replied' and len(quoted) == 1 and sent == ['查好了']


def test_quote_definitely_unsent_falls_back_to_normal_send(tmp_path):
    outcome, sent, quoted, _, _ = run(tmp_path, committed_error(False))
    assert outcome == 'replied' and len(quoted) == 1 and sent == ['查好了']


def test_quote_possibly_sent_is_uncertain_and_not_resent(tmp_path):
    outcome, sent, quoted, _, _ = run(tmp_path, committed_error(True))
    assert outcome == 'uncertain' and len(quoted) == 1 and sent == []


def test_private_reply_never_quotes(tmp_path):
    chat = make_chat(tmp_path, kind='private', debounce_seconds=0)
    outcome, sent, quoted, _, _ = run(tmp_path, {'quoted': True}, chat=chat)
    assert outcome == 'replied' and quoted == [] and sent == ['查好了']
