"""An explicit retry restores the failed task, not just its last sentence."""
from functools import partial
from types import SimpleNamespace

import pytest

from backend.core.messaging.wechat_agent_store import AgentStore
from backend.core.messaging.wechat_direct import config
from backend.core.messaging.wechat_direct.store import DirectStore, read_inbox
from backend.tests.test_wechat_direct_worker import build, make_chat, FakeRelay, BOT, OWNER, MEMBER


@pytest.fixture
def task(tmp_path, monkeypatch):
    from backend.core.messaging import wechat_agent
    monkeypatch.setattr(wechat_agent, 'agent_root', lambda: tmp_path)
    relay = FakeRelay({'status': 'ok', 'text': '原件已读'})
    worker, inbox, clock, store, sent, _, chat = build(tmp_path, relay,
        chat=make_chat(tmp_path, debounce_seconds=0))
    monkeypatch.setattr(config, 'load_config', lambda: {'chats': [chat]})
    from backend.core.messaging import wechat_media_delivery
    monkeypatch.setattr(wechat_media_delivery, 'explicit_quote_sender',
                        lambda sender: lambda *args, **kwargs: {'quoted': True})
    inbox.add('<msg><appmsg><type>6</type><title>game.html</title></appmsg></msg>', sender=MEMBER)
    inbox.events[0]['message_type'] = 49
    inbox.add('@管家 看下这个文件', sender=OWNER, mention=True)
    archive = AgentStore(tmp_path / 'events.sqlite')
    archive.ingest(BOT, {'events': inbox.events, 'cursor': {}})
    worker.read_events = partial(read_inbox, archive.path)
    worker.read_turn_inputs = partial(store.turn_input_events, events_path=archive.path)
    worker.enrich = lambda messages, *a, **kw: [{**m, 'attachments': {'kind': 'file', 'status': 'failed',
        'error': '桌面暂不可用'}} if m['local_id'] == 1 else m for m in messages]
    assert worker.step() == 'failed'
    original = store.latest_turn(chat['key'])
    assert original['seqs'] == [1, 2] and original['request_seqs'] == [2]
    return SimpleNamespace(worker=worker, store=store, archive=archive, original=original,
                           chat=chat, relay=relay, sent=sent, events=inbox.events, clock=clock)


def queue(task):
    return task.store.queue_turn_retry(task.chat['key'], task.original['id'], events_path=task.archive.path)


def test_retry_restores_member_file_and_owner_request_without_downgrading_or_replaying_background(task, tmp_path):
    assert queue(task)['turn_id'] is None
    identity = task.store.pending_manual_reply(task.chat['key'])['_manual_reply_attempt']
    assert queue(task)['turn_id'] is None
    assert task.store.pending_manual_reply(task.chat['key'])['_manual_reply_attempt'] == identity
    path = tmp_path / 'game.html'
    path.write_text('<html>真实原件</html>', encoding='utf-8')
    task.worker.enrich = lambda messages, *a, **kw: [{**m, 'attachments': {'kind': 'file', 'status': 'loaded',
        'files': [{'path': str(path)}]}} if m['local_id'] == 1 else m for m in messages]
    assert task.worker.step() == 'replied'
    successor = task.store.latest_turn(task.chat['key'])
    assert successor['replay_of'] == task.original['id']
    assert successor['seqs'] == [1, 2] and successor['request_seqs'] == [2]
    assert str(path) in task.relay.calls[0]['text']
    assert task.relay.calls[0]['allowed_tools'] == ['WRITE']  # 文件发送者不会变成本轮交办者。
    assert '[原任务实际投递记录' in task.relay.calls[0]['text']
    assert task.original['sent_text'] in task.relay.calls[0]['text']
    assert queue(task)['turn_id'] == successor['id']
    assert task.worker.step() == 'idle' and len(task.relay.calls) == 1


def test_retry_does_not_promote_original_member_request_to_owner(task):
    # The original request manifest still belongs to the real member, even
    # though the owner is the one asking the engineering layer to retry it.
    event = {**task.events[1], 'sender_id': MEMBER, 'message_id': 'member-request', 'local_id': 3}
    task.archive.ingest(BOT, {'events': [event], 'cursor': {}})
    turn = task.store.begin_turn(task.chat['key'], session_id='s', seqs=[3], through_seq=3,
                                 prompt='member task', request_seqs=[3])
    task.store.accept_turn(turn)
    for text, status in [('已送达的前半段', 'sent'), ('确认未发出的后半段', 'failed')]:
        send = task.store.begin_send(task.chat['key'], text, kind='reply', turn_id=turn)
        task.store.finish_send(send, status, {'committed': status == 'sent'})
    task.store.finish_turn(turn, status='failed', error='model unavailable')
    task.store.queue_turn_retry(task.chat['key'], turn, events_path=task.archive.path)
    assert task.worker.step() == 'replied'
    assert task.relay.calls[0]['allowed_tools'] == ['READ']
    assert '已送达的前半段' in task.relay.calls[0]['text']
    assert '确认未发出的后半段' in task.relay.calls[0]['text']
    assert '"status": "sent"' in task.relay.calls[0]['text']
    assert '"status": "failed"' in task.relay.calls[0]['text']


def test_repeated_retry_keeps_delivery_from_first_attempt(task, tmp_path):
    first = task.original['id']
    send = task.store.begin_send(task.chat['key'], '首次已发送的成品.html', kind='file', turn_id=first)
    task.store.finish_send(send, 'sent', {'verified': True})
    queue(task)
    assert task.worker.step() == 'failed'  # retry also fails at original-download gate
    second = task.store.latest_turn(task.chat['key'])['id']
    assert second != first and task.relay.calls == []
    path = tmp_path / 'game.html'
    path.write_text('<html>原件恢复</html>', encoding='utf-8')
    task.worker.enrich = lambda messages, *a, **kw: [{**m, 'attachments': {
        'kind': 'file', 'status': 'loaded', 'files': [{'path': str(path)}]}}
        if m['local_id'] == 1 else m for m in messages]
    task.store.queue_turn_retry(task.chat['key'], second, events_path=task.archive.path)
    assert task.worker.step() == 'replied'
    prompt = task.relay.calls[0]['text']
    assert '首次已发送的成品.html' in prompt
    receipts = task.store.retry_delivery_receipts(task.chat['key'], second)
    assert any(r['id'] == send and r['turn_id'] == first and r['status'] == 'sent' for r in receipts)
    assert [r['turn_id'] for r in receipts] == sorted(r['turn_id'] for r in receipts)
    assert task.worker.step() == 'idle' and len(task.relay.calls) == 1


def test_retry_history_rejects_missing_or_cross_chat_provenance(task):
    with pytest.raises(ValueError, match='不属于当前聊天'):
        task.store.retry_delivery_receipts('other-chat', task.original['id'])
    with pytest.raises(ValueError, match='缺失'):
        task.store.retry_delivery_receipts(task.chat['key'], 2**62)


def test_corrupt_retry_cycle_never_returns_partial_delivery_history(task):
    # Simulate persisted corruption; production callers cannot set replay_of.
    with task.store.transaction() as conn:
        conn.execute('UPDATE turns SET replay_of=id WHERE id=?', (task.original['id'],))
    with pytest.raises(ValueError, match='循环'):
        task.store.retry_delivery_receipts(task.chat['key'], task.original['id'])
    with pytest.raises(ValueError, match='循环'):
        queue(task)
    assert task.store.pending_manual_reply(task.chat['key']) is None


def test_uncertain_delivery_blocks_retry_instead_of_duplicate_sending(task):
    send = task.store.begin_send(task.chat['key'], '可能已发出', kind='reply', turn_id=task.original['id'])
    task.store.finish_send(send, 'uncertain')
    with pytest.raises(ValueError, match='核验'):
        queue(task)
    assert task.store.pending_manual_reply(task.chat['key']) is None


def test_changed_archive_after_queue_blocks_model_without_losing_the_pending_task(task):
    queue(task)
    task.worker.read_turn_inputs = lambda *a: []
    assert task.worker.step() == 'failed'
    successor = task.store.latest_turn(task.chat['key'])
    assert successor['replay_of'] == task.original['id'] and '归档不完整' in successor['error']
    assert task.relay.calls == [] and task.worker.step() == 'idle'


def test_replay_rejects_wrong_chat_and_legacy_tasks_without_manifests(task):
    with pytest.raises(ValueError, match='不属于'):
        task.store.queue_turn_retry('another-chat', task.original['id'], events_path=task.archive.path)
    legacy = task.store.begin_turn(task.chat['key'], session_id='old', seqs=[2], through_seq=3, prompt='legacy')
    task.store.finish_turn(legacy, status='failed', error='old task')
    with pytest.raises(ValueError, match='缺少请求清单'):
        task.store.queue_turn_retry(task.chat['key'], legacy, events_path=task.archive.path)


def test_withdrawn_material_blocks_replay_and_quoted_reply_recovery(task):
    task.archive.ingest(BOT, {'events': [{**task.events[0], 'message_type': 10000,
        'text': '<sysmsg><revokemsg>已撤回</revokemsg></sysmsg>'}], 'cursor': {}})
    with pytest.raises(ValueError, match='撤回'):
        queue(task)
    with pytest.raises(ValueError, match='撤回'):
        task.store.reply_inputs(task.chat['key'], task.original['sent_text'], events_path=task.archive.path)
    assert task.store.pending_manual_reply(task.chat['key']) is None


def test_identical_robot_replies_cannot_silently_drop_ambiguous_materials(task):
    another = task.store.begin_turn(task.chat['key'], session_id='s', seqs=[2], through_seq=3,
                                    prompt='another task', request_seqs=[2])
    task.store.finish_turn(another, status='failed', sent_text=task.original['sent_text'])
    with pytest.raises(ValueError, match='多个历史任务'):
        task.store.reply_inputs(task.chat['key'], task.original['sent_text'], events_path=task.archive.path)


def test_quoted_delivered_segment_recovers_whole_task_materials(task):
    for text in ('第一段实际回复', '第二段实际回复'):
        send = task.store.begin_send(task.chat['key'], text, kind='reply', turn_id=task.original['id'])
        task.store.finish_send(send, 'sent', {'ok': True})
    events = task.store.reply_inputs(task.chat['key'], '第二段实际回复', events_path=task.archive.path)
    assert {m['seq'] for m in events} == set(task.original['seqs'])


def test_unsent_or_notice_segment_cannot_claim_original_materials(task):
    for kind, status in [('reply', 'failed'), ('reply', 'uncertain'), ('notice', 'sent')]:
        text = kind + status
        send = task.store.begin_send(task.chat['key'], text, kind=kind, turn_id=task.original['id'])
        task.store.finish_send(send, status, {})
        assert task.store.reply_inputs(task.chat['key'], text, events_path=task.archive.path) == []


def test_full_candidate_does_not_claim_delivery_when_receipts_prove_failure(task):
    turn = task.store.begin_turn(task.chat['key'], session_id='s', seqs=[2], through_seq=3,
                                 prompt='task', request_seqs=[2])
    send = task.store.begin_send(task.chat['key'], '未送达候选', kind='reply', turn_id=turn)
    task.store.finish_send(send, 'failed', {'committed': False})
    task.store.finish_turn(turn, status='failed', sent_text='未送达候选')
    assert task.store.reply_inputs(task.chat['key'], '未送达候选', events_path=task.archive.path) == []


def test_concurrent_store_startup_serializes_schema_upgrades(tmp_path):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    barrier = threading.Barrier(6)
    def open_store(_):
        barrier.wait(timeout=5)
        store = DirectStore(tmp_path / 'direct.sqlite')
        store.ensure_chat('chat', 0)
        return store.cursor('chat')
    with ThreadPoolExecutor(max_workers=6) as pool:
        assert list(pool.map(open_store, range(6))) == [0] * 6


def test_live_supplement_manifest_survives_restart(task):
    task.archive.ingest(BOT, {'events': [{**task.events[1], 'local_id': 3, 'message_id': 'follow-up'}], 'cursor': {}})
    turn = task.store.begin_turn(task.chat['key'], session_id='s', seqs=[1, 2], through_seq=3,
                                 prompt='task', request_seqs=[2])
    assert task.store.steer_turn(turn, seqs=[3], through_seq=4, request_seqs=[3])
    restarted = DirectStore(task.store.path)
    assert restarted.turn(turn)['request_seqs'] == [2, 3]


def test_retry_of_unaccepted_multi_question_task_does_not_leave_duplicate_requests(task):
    extra = [{**task.events[1], 'message_id': 'ask-' + str(n), 'local_id': n} for n in (3, 4)]
    task.archive.ingest(BOT, {'events': extra, 'cursor': {}})
    failed = task.store.begin_turn(task.chat['key'], session_id='s', seqs=[3, 4], through_seq=4,
                                   prompt='multi request', request_seqs=[3, 4])
    task.store.finish_turn(failed, status='failed', error='runtime never accepted')
    task.store.queue_turn_retry(task.chat['key'], failed, events_path=task.archive.path)
    assert task.worker.step() == 'replied'
    assert task.store.manually_accepted_seqs(task.chat['key'], 2) == {3, 4}
    assert task.worker.step() == 'idle'
    assert task.store.cursor(task.chat['key']) == 4
    assert len(task.relay.calls) == 1


def test_retry_api_requires_owner_and_exact_chat(task, monkeypatch):
    from fastapi import HTTPException
    from backend.api.routes.messaging import wechat_archive as api
    from backend.core.messaging import wechat_agent
    monkeypatch.setattr(wechat_agent, 'agent_root', lambda: task.store.path.parent)
    request = api.WechatDirectTurnRetry(chat_id=task.chat['chat_id'], sender_account_id=BOT)
    with pytest.raises(HTTPException) as error:
        api.retry_direct_turn(task.original['id'], request, SimpleNamespace(is_superuser=False))
    assert error.value.status_code == 403
    assert api.retry_direct_turn(task.original['id'], request, SimpleNamespace(is_superuser=True))['status'] == 'queued'
