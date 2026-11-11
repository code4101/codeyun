import pytest
import json
from backend.tests.test_wechat_direct_worker import FakeRelay, build, make_chat
from pyxllib.autogui.weixin4_instrumentation import WeixinInstrumentationUnavailable, WeixinInstrumentationError


@pytest.mark.parametrize('committed,status', [(False, 'failed'), (None, 'uncertain'), (True, 'uncertain')])
def test_negative_text_receipt_preserves_commit_evidence_and_blocks_false_success(tmp_path, committed, status):
    receipt = {'verified': False, 'committed': committed, 'diagnostics': {'reason': 'foreground_refused'}}
    calls = []
    def send(*a):
        calls.append(a)
        return receipt
    worker, inbox, _, store, _, _, chat = build(tmp_path, FakeRelay({'status': 'ok', 'text': '回答'}),
        sender=send, chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('@管家 检查', mention=True)
    assert worker.step() == ('failed' if status == 'failed' else 'uncertain')
    rows = store.sends(store.latest_turn(chat['key'])['id'])
    assert len(calls) == 1 and rows[0]['status'] == status
    result = json.loads(rows[0]['result'])
    assert result['receipt'] == receipt
    assert result['diagnostics'] == receipt['diagnostics']


@pytest.mark.parametrize('error,status', [
    (WeixinInstrumentationUnavailable('account offline'), 'failed'),
    (WeixinInstrumentationError('native call interrupted'), 'uncertain'),
    (OSError('transport lost'), 'uncertain'),
])
def test_rejected_preflight_does_not_require_delivery_reconciliation(tmp_path, error, status):
    def send(*args):
        raise error
    worker, inbox, _, store, sent, _, chat = build(tmp_path,
        FakeRelay({'status': 'ok', 'text': '回答'}), sender=send,
        chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('@管家 检查', mention=True)
    assert worker.step() == ('failed' if status == 'failed' else 'uncertain')
    turn = store.latest_turn(chat['key'])
    assert store.sends(turn['id'])[0]['status'] == status
    assert bool(store.uncertain_sends(chat['key'])) == (status == 'uncertain')
