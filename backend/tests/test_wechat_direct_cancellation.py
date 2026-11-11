"""Owner cancellation covers preparation, late model success and unsubmitted file guidance."""
from types import SimpleNamespace

import pytest

from backend.tests.test_wechat_direct_worker import FakeRelay, build, make_chat


def test_reset_between_selection_and_task_registration_cannot_admit_old_input(tmp_path, monkeypatch):
    from backend.core.messaging.wechat_direct import compose
    relay = FakeRelay()
    worker, inbox, _, store, sent, _, chat = build(tmp_path, relay,
        chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('@管家 旧请求', mention=True)
    original = compose.select_submission
    def select(*a, **kw):
        selected = original(*a, **kw)
        worker.reset_wake(0)
        return selected
    monkeypatch.setattr(compose, 'select_submission', select)
    assert worker.step() == 'stopped'
    assert worker.attempt is None and not relay.calls and not sent
    assert store.latest_turn(chat['key']) is None


FILE = '<msg><appmsg><type>6</type><title>report.html</title></appmsg></msg>'


def pending_file(tmp_path, *, manual=False):
    cancelled = []
    relay = FakeRelay()
    worker, inbox, _, store, sent, _, chat = build(tmp_path, relay,
        chat=make_chat(tmp_path, debounce_seconds=0),
        cancel_request=lambda account, room, token: cancelled.append(token))
    inbox.add(FILE)
    inbox.events[0]['message_type'] = 49
    if manual:
        store.queue_manual_reply(chat['key'], inbox.events[0])
    else:
        inbox.add('@管家 读取原文件', mention=True)
    worker.enrich = lambda messages, *a, **k: [
        {**m, 'attachments': {'status': 'loading', 'kind': 'file'}} if m['local_id'] == 1 else m
        for m in messages]
    assert worker.step() == 'loading'
    return worker, inbox, store, sent, chat, relay, cancelled


@pytest.mark.parametrize('manual', [False, True])
def test_owner_can_stop_preparation_without_starting_model_or_replaying_old_input(tmp_path, manual):
    worker, inbox, store, sent, chat, relay, cancelled = pending_file(tmp_path, manual=manual)
    token = worker.attempt.token
    assert worker.cancel()
    # Cancellation is already durable before the worker gets its next tick.
    assert store.latest_turn(chat['key'])['status'] == 'interrupted'
    assert store.latest_turn(chat['key'])['model_accepted'] == 0
    assert not store.session_initialized(chat['key'], chat['session_id'])
    assert worker.step() == 'stopped'
    turn = store.latest_turn(chat['key'])
    assert turn['status'] == 'interrupted' and turn['accepted'] is not None
    assert cancelled == [token] and not relay.calls and not sent
    assert worker.runtime_status() is None and worker.attempt is None
    assert worker.step() == 'idle'
    if manual:
        assert store.pending_manual_reply(chat['key']) is None


def test_cancellation_freezes_boundary_before_later_message_arrives(tmp_path):
    worker, inbox, store, sent, chat, relay, _ = pending_file(tmp_path)
    original_read = worker.read_events
    def concurrent_cancel(*args):
        assert worker.cancel()
        inbox.add('@管家 这是取消后的新问题', mention=True)
        return original_read(*args)
    worker.read_events = concurrent_cancel
    assert worker.step() == 'loading'
    worker.read_events = original_read
    assert worker.step() == 'stopped'
    assert store.latest_turn(chat['key'])['seqs'] == [1, 2]
    relay.results.append({'status': 'ok', 'text': '新问题已处理'})
    assert worker.step() == 'replied'
    assert store.latest_turn(chat['key'])['seqs'] == [3] and sent == ['新问题已处理']


def test_cleanup_failure_cannot_prevent_durable_cancel_or_other_cleanup(tmp_path, caplog):
    worker, inbox, store, sent, chat, relay, _ = pending_file(tmp_path)
    cleaned = []
    def broken(*args):
        assert store.latest_turn(chat['key'])['status'] == 'interrupted'
        raise OSError('download adapter unavailable')
    worker.cancel_request = broken
    worker.cancel_materials = lambda *args: cleaned.append(True)
    assert worker.cancel()
    assert cleaned == [True] and 'download adapter unavailable' in caplog.text
    assert worker.step() == 'stopped' and worker.step() == 'idle'
    assert not relay.calls and not sent


@pytest.mark.parametrize('accepted', [False, True])
def test_late_success_after_cancel_is_never_delivered_and_unaccepted_task_is_not_restarted(tmp_path, accepted):
    relay = FakeRelay({'status': 'ok', 'text': '取消前生成但没有交付的候选'}, accept=accepted)
    worker, inbox, _, store, sent, _, chat = build(tmp_path, relay,
        chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('@管家 执行任务', mention=True)
    relay.hooks = lambda kwargs: worker.cancel()
    assert worker.step() == 'stopped'
    turn = store.latest_turn(chat['key'])
    assert turn['status'] == 'interrupted' and turn['sent_text'] is None
    assert not sent and worker.step() == 'idle' and len(relay.calls) == 1


def test_cancellation_discards_only_the_task_owned_pending_files_not_a_later_question(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '旧候选'}, {'status': 'ok', 'text': '新任务结果'})
    relay.runner = SimpleNamespace(agent='cx')
    tokens = []
    worker, inbox, _, store, sent, _, chat = build(tmp_path, relay,
        chat=make_chat(tmp_path, debounce_seconds=0), cancel_request=lambda a, c, token: tokens.append(token))
    worker.enrich = lambda messages, *a, **k: [
        {**m, 'attachments': {'status': 'loading', 'kind': 'file'}} if m['message_type'] == 49 else m
        for m in messages]
    inbox.add('@管家 先研究', mention=True)
    def during(kwargs):
        inbox.add(FILE)
        inbox.events[-1]['message_type'] = 49
        inbox.add('补充：先读取这个文件')
        assert kwargs['supplements'].take(flush=True, include_images=True) is None
        assert worker.attempt.pending_messages[0]['_attachment_request_id'] == worker.attempt.token
        assert worker.cancel()
        inbox.add('@管家 取消后的独立新任务', mention=True)
    relay.hooks = during
    assert worker.step() == 'stopped'
    cancelled = store.latest_turn(chat['key'])
    assert cancelled['seqs'] == [1, 2, 3] and store.cursor(chat['key']) == 3 and not sent
    assert len(tokens) == 1
    relay.hooks = None
    assert worker.step() == 'replied' and sent == ['新任务结果']
    assert store.latest_turn(chat['key'])['seqs'] == [4]


def test_pre_model_cancellation_does_not_force_resume_of_a_nonexistent_session(tmp_path):
    worker, inbox, store, _, chat, relay, _ = pending_file(tmp_path)
    chat['agent'] = 'cx'
    relay.session_exists = lambda *args: False
    assert worker.cancel() and worker.step() == 'stopped'
    inbox.add('@管家 新问题', mention=True)
    relay.results.append({'status': 'ok', 'text': '新问题结果'})
    assert worker.step() == 'replied'
    assert relay.calls[0]['resume'] is False
    assert store.latest_turn(chat['key'])['model_accepted'] == 1


def test_restart_after_preparation_cancel_does_not_resurrect_the_old_task(tmp_path):
    from backend.core.messaging.wechat_direct.worker import DirectWorker
    worker, inbox, store, sent, chat, relay, _ = pending_file(tmp_path)
    assert worker.cancel()
    restarted = DirectWorker(chat['key'], load_chat=lambda key: chat, store=store,
        read_events=inbox.read, latest_seq=inbox.latest, relay=relay,
        sender=lambda *args: sent.append(args), prompt_dir=tmp_path / 'new-prompts', wake_judge=lambda *a, **k: '否')
    assert restarted.step() == 'idle' and not relay.calls and not sent
