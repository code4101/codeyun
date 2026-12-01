"""Native adapter failures release the chat without losing acceptance provenance."""
import pytest

from backend.tests.test_wechat_direct_worker import FakeRelay, build, make_chat


@pytest.mark.parametrize('accepted', [False, True])
def test_native_exception_finishes_turn_and_next_task_can_run(tmp_path, accepted):
    relay = FakeRelay({'status': 'ok', 'text': '恢复完成'}, accept=accepted)
    worker, inbox, clock, store, sent, _, chat = build(tmp_path, relay,
        chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('@管家 原任务', mention=True)
    def broken(kwargs):
        raise OSError('native connection lost')
    relay.hooks = broken
    assert worker.step() == 'failed'
    failed = store.latest_turn(chat['key'])
    assert failed['status'] == 'failed' and 'native connection lost' in failed['error']
    assert failed['model_accepted'] == int(accepted)
    assert store.running_turn(chat['key']) is None and worker.attempt is None
    assert sent == []  # 执行异常只记工程记录，不向群聊发送诊断信息
    relay.hooks = None
    if not accepted:
        assert worker.step() == 'backoff'
        clock.now += 100
    else:
        inbox.add('@管家 下一任务', mention=True)
    assert worker.step() == 'replied' and sent[-1] == '恢复完成'


def test_session_probe_failure_is_recorded_before_model_launch(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '已恢复'})
    worker, inbox, clock, store, sent, _, chat = build(tmp_path, relay,
        chat=make_chat(tmp_path, debounce_seconds=0))
    def broken(*args):
        raise OSError('session index unavailable')
    relay.session_exists = broken
    inbox.add('@管家 检查任务', mention=True)
    assert worker.step() == 'failed'
    turn = store.latest_turn(chat['key'])
    assert turn['status'] == 'failed' and turn['model_accepted'] == 0
    assert turn['accepted'] is None and not relay.calls
    assert store.running_turn(chat['key']) is None
    relay.session_exists = lambda *args: False
    clock.now += 100
    assert worker.step() == 'replied'


def test_cancelled_native_exception_does_not_send_failure_notice(tmp_path):
    relay = FakeRelay(accept=True)
    worker, inbox, _, store, sent, _, chat = build(tmp_path, relay,
        chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('@管家 任务', mention=True)
    def cancel_and_raise(kwargs):
        assert worker.cancel()
        raise OSError('connection closed on cancellation')
    relay.hooks = cancel_and_raise
    assert worker.step() == 'stopped'
    assert store.latest_turn(chat['key'])['status'] == 'interrupted'
    assert not sent and worker.step() == 'idle'
