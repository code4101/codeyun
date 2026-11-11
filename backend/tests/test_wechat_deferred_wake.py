"""A later hard mention cannot dispose of an unavailable wake decision."""
import pytest
import threading

from backend.tests.test_wechat_direct_wake import Judge, T0, say, setup


@pytest.mark.parametrize('answer', ['是', '否', TimeoutError('late timeout')])
def test_reset_during_classifier_rejects_late_result_without_reviving_task(tmp_path, answer):
    worker, inbox, relay, store, sent, chat = setup(tmp_path, Judge(), '一')
    say(inbox, '@管家 在吗', T0, mention=True)
    worker.step()
    say(inbox, '旧任务追问', T0 + 10)
    def judge(*a, **kw):
        worker.reset_wake(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    worker.wake_judge = judge
    assert worker.step() == 'stopped'
    assert not store.deferred_wakes(chat['key']) and not worker.implicit
    assert store.follow_until(chat['key']) == 0 and len(relay.calls) == 1
    assert worker.step() == 'idle' and len(relay.calls) == 1


def test_plain_recovered_followup_restores_exact_prior_task_file_before_model(tmp_path):
    from backend.core.messaging.wechat_content import MessageContentResolver
    worker, inbox, relay, store, sent, chat = setup(tmp_path, Judge(TimeoutError('offline'), '是'),
                                                   '第一轮', '另一任务', 'CODECLAW_SILENT')
    path = tmp_path / 'original.html'
    path.write_text('original', encoding='utf-8')
    file_seq = say(inbox, '<msg><appmsg><type>6</type><title>original.html</title></appmsg></msg>', T0)
    inbox.events[-1].update(message_type=49, attachments={
        'kind': 'file', 'status': 'loaded', 'files': [{'path': str(path)}]})
    say(inbox, '@管家 看文件', T0, mention=True)
    assert worker.step() == 'replied'
    path.unlink()
    question = say(inbox, '刚才那个文件呢？', T0 + 10)
    assert worker.step() == 'idle'
    say(inbox, '@管家 另一个问题', T0 + 20, mention=True, sender='wxid_other_member')
    assert worker.step() == 'replied'
    worker.monotonic.now += 31
    calls = []
    def acquire(account, room, local_id):
        calls.append(local_id)
        path.write_text('restored original', encoding='utf-8')
        return {'status': 'loaded', 'files': [{'path': str(path)}]}
    resolver = MessageContentResolver(clock=lambda: T0 + 3600, attachment_reader=acquire)
    worker.enrich = resolver.enrich
    try:
        assert worker.step() in {'loading', 'replied'}
        for future, _ in resolver.attachment_jobs.values():
            future.result(timeout=3)
        if len(relay.calls) == 2:
            assert worker.step() == 'replied'
        assert calls == [file_seq] and str(path) in relay.calls[-1]['text']
        assert store.latest_turn(chat['key'])['request_seqs'] == [question]
        assert store.latest_turn(chat['key'])['seqs'] == [file_seq, 2, question]
    finally:
        resolver.close()


def test_durable_candidate_status_is_bounded_and_excludes_context_without_worker(tmp_path):
    from backend.core.messaging.wechat_direct.store import DirectStore
    store = DirectStore(tmp_path / 'direct.sqlite')
    for seq in range(1, 26):
        store.defer_wake('chat', seq, bot_name='private name', last_reply='private reply', recent=['private context'])
    status = store.chat_status([{'key': 'chat', 'title': 'group', 'enabled': True}])[0]['pending_wake']
    assert status['count'] == 25 and status['seqs'] == list(range(1, 21)) and status['truncated']
    assert status['oldest_at'] > 0 and 'private' not in str(status)
    assert DirectStore(store.path).deferred_wake_status('chat') == status


@pytest.mark.parametrize('available', [True, False])
def test_recovered_quote_must_acquire_original_before_model(tmp_path, available):
    from backend.core.messaging.wechat_content import MessageContentResolver
    worker, inbox, relay, store, sent, chat = setup(tmp_path, Judge(TimeoutError('offline'), '是'),
                                                   '一', '二', 'CODECLAW_SILENT')
    say(inbox, '@管家 在吗', T0, mention=True)
    worker.step()
    seq = say(inbox, '<msg><appmsg><type>57</type><title>请先读取真实文件</title>'
              '<refermsg><svrid>123</svrid><type>49</type><displayname>童浩</displayname>'
              '<content>文件资料</content></refermsg></appmsg></msg>', T0 + 10)
    inbox.events[-1]['message_type'] = 49
    worker.step()
    say(inbox, '@管家 新问题', T0 + 20, mention=True, sender='wxid_other_member')
    worker.step()
    worker.monotonic.now += 31
    release, entered = threading.Event(), threading.Event()
    path = tmp_path / 'original.html'
    source = {'local_id': 99, 'timestamp': 1, 'message_type': 49,
              'text': '<msg><appmsg><type>6</type><title>original.html</title></appmsg></msg>'}
    calls = []
    def acquire(account, room, local_id, **kwargs):
        calls.append((account, room, local_id))
        entered.set()
        assert release.wait(5)
        if not available:
            return {'status': 'failed', 'error': '原件下载失败'}
        path.write_text('<html>真实原件</html>', encoding='utf-8')
        return {'status': 'loaded', 'files': [{'path': str(path)}]}
    resolver = MessageContentResolver(clock=lambda: T0 + 3600, quote_reader=lambda *a: source,
                                      attachment_reader=acquire)
    worker.enrich = resolver.enrich
    worker.cancel_materials, worker.cancel_request = resolver.cancel_attachments, resolver.cancel_request
    try:
        assert worker.step() == 'loading'
        list(resolver.quote_jobs.values())[0].result(timeout=3)
        assert worker.step() == 'loading' and entered.wait(3)
        assert len(relay.calls) == 2  # No model call while original bytes are unavailable.
        release.set()
        list(resolver.attachment_jobs.values())[0][0].result(timeout=3)
        assert worker.step() == ('replied' if available else 'failed')
        assert len(relay.calls) == (3 if available else 2)
        assert calls == [(chat['account_id'], chat['chat_id'], 99)]
        if available:
            assert str(path) in relay.calls[-1]['text']
        else:
            assert '原件下载失败' in store.latest_turn(chat['key'])['error']
        assert store.latest_turn(chat['key'])['request_seqs'] == [seq]
    finally:
        release.set()
        resolver.close()


@pytest.mark.parametrize('manual', [False, True])
def test_old_candidate_never_blocks_new_hard_request_or_explicit_replay(tmp_path, manual):
    judge = Judge(TimeoutError('offline'), '是')
    worker, inbox, relay, store, sent, chat = setup(tmp_path, judge, '一', '二', '三', 'CODECLAW_SILENT')
    say(inbox, '@管家 在吗', T0, mention=True)
    worker.step()
    seq = say(inbox, '前一个问题', T0 + 10)
    worker.step()
    say(inbox, '@管家 新问题', T0 + 20, mention=True)
    worker.step()
    worker.monotonic.now += 31
    say(inbox, '@管家 再一个新问题', T0 + 30, mention=True)
    if manual:
        store.queue_manual_reply(chat['key'], inbox.events[-1])
        relay.results[0]['text'] = 'CODECLAW_SILENT'  # No real quote transport in this scheduling test.
    assert worker.step() == 'replied' and len(judge.calls) == 1
    assert sent == (['一', '二'] if manual else ['一', '二', '三'])
    assert store.deferred_wakes(chat['key'])[0]['seq'] == seq
    status = worker.runtime_status()
    assert not status['judge_unavailable'] and status['pending_count'] == 1
    assert worker.step() == 'replied' and len(judge.calls) == 2
    assert store.latest_turn(chat['key'])['request_seqs'] == [seq]
    assert not store.deferred_wakes(chat['key'])


@pytest.mark.parametrize('case', ['eligible', 'expired', 'addressed_elsewhere'])
def test_same_batch_followup_is_deferred_without_delaying_hard_request(tmp_path, case):
    judge = Judge('否')
    worker, inbox, relay, store, sent, chat = setup(tmp_path, judge, '一', '明确请求答案')
    say(inbox, '@管家 在吗', T0, mention=True)
    worker.step()
    seq = say(inbox, '前面的文件呢', T0 + (600 if case == 'expired' else 10))
    if case == 'addressed_elsewhere':
        inbox.events[-1]['mentions'] = ['wxid_someone_else']
    say(inbox, '@管家 另一人的问题', T0 + (610 if case == 'expired' else 20),
        mention=True, sender='wxid_another_member')
    assert worker.step() == 'replied' and judge.calls == []
    assert sent == ['一', '明确请求答案'] and store.cursor(chat['key']) == 3
    pending = store.deferred_wakes(chat['key'])
    assert [item['seq'] for item in pending] == ([seq] if case == 'eligible' else [])
    assert worker.step() == 'idle'
    assert len(judge.calls) == (1 if case == 'eligible' else 0)
    assert not store.deferred_wakes(chat['key'])


@pytest.mark.parametrize('answer', ['是', '否'])
def test_deferred_question_survives_hard_mention_restart_and_original_window(tmp_path, monkeypatch, answer):
    from backend.core.messaging import wechat_media_delivery
    monkeypatch.setattr(wechat_media_delivery, 'find_quote_targets', lambda *a, **kw: {
        'status': 'found', 'target': {'local_id': 2}})
    monkeypatch.setattr(wechat_media_delivery, 'explicit_quote_sender', lambda sender: lambda *a, **kw: None)
    worker, inbox, relay, store, sent, chat = setup(tmp_path, Judge(TimeoutError('offline')), '一', '新请求答案')
    say(inbox, '@管家 在吗', T0, mention=True)
    assert worker.step() == 'replied'
    seq = say(inbox, '刚才那个文件你还没读啊', T0 + 10)
    assert worker.step() == 'idle'
    original = store.deferred_wakes(chat['key'])[0]
    assert original['seq'] == seq and original['last_reply'] == '一'
    say(inbox, '@管家 另一个明确问题', T0 + 20, mention=True)
    assert worker.step() == 'replied' and store.cursor(chat['key']) == 3
    assert store.deferred_wakes(chat['key']) == [original]
    assert seq not in worker.judged  # Unavailable did not become a negative.
    judge = Judge(answer)
    restored, new_inbox, new_relay, new_store, new_sent, _ = setup(tmp_path, judge, '恢复回复')
    new_inbox.events = list(inbox.events)
    restored.clock = lambda: T0 + 3600
    assert '1 条候选消息' in restored.runtime_status()['latest']
    assert restored.step() == ('replied' if answer == '是' else 'idle')
    assert not new_store.deferred_wakes(chat['key'])
    assert '机器人上一条回复：一' in judge.calls[0]  # Judge against original context.
    assert new_sent == (['恢复回复'] if answer == '是' else [])
    if answer == '是':
        assert '工程恢复' in new_relay.calls[0]['text'] and '所有者指定补回复' not in new_relay.calls[0]['text']
        assert new_store.latest_turn(chat['key'])['request_seqs'] == [seq]
    assert restored.step() == 'idle'  # Repeated polls never replay the recovered request.
    assert new_store.cursor(chat['key']) == 3


@pytest.mark.parametrize('withdrawn', [True, False])
def test_deferred_recovery_revalidates_withdrawal_and_command_classification(tmp_path, withdrawn):
    worker, inbox, relay, store, sent, chat = setup(tmp_path, Judge(TimeoutError('offline')), '一', '二')
    say(inbox, '@管家 在吗', T0, mention=True)
    worker.step()
    seq = say(inbox, '追问', T0 + 10)
    worker.step()
    say(inbox, '@管家 新问题', T0 + 20, mention=True)
    worker.step()
    if withdrawn:
        inbox.events = [e for e in inbox.events if e['seq'] != seq]
    else:
        inbox.commands.add(seq)
    worker.monotonic.now += 31
    worker.wake_judge = Judge('是')
    assert worker.step() == 'idle' and worker.wake_judge.calls == []
    assert store.deferred_wakes(chat['key']) == [] and len(relay.calls) == 2


def test_resolution_does_not_duplicate_already_accepted_request_or_replace_explicit_replay(tmp_path):
    from backend.core.messaging.wechat_direct.store import DirectStore
    store = DirectStore(tmp_path / 'direct.sqlite')
    store.ensure_chat('chat', 0)
    event = {'seq': 2, 'local_id': 20, 'sender_id': 'member', 'text': 'question'}
    def defer():
        store.defer_wake('chat', 2, bot_name='bot', last_reply='original', recent=[])
    defer()
    store.queue_manual_reply('chat', event)
    identity = store.pending_manual_reply('chat')['_manual_reply_attempt']
    store.resolve_deferred_wake('chat', 2, event=event)
    assert store.pending_manual_reply('chat')['_manual_reply_attempt'] == identity
    assert not store.pending_manual_reply('chat').get('_wake_recovery')
    turn = store.begin_turn('chat', session_id='s', seqs=[2], through_seq=0, prompt='q',
                             manual_local_id=20, request_seqs=[2])
    store.accept_turn(turn)
    store.finish_turn(turn, status='replied')
    defer()
    store.resolve_deferred_wake('chat', 2, event=event)
    assert store.pending_manual_reply('chat') is None and not store.deferred_wakes('chat')


def test_explicit_follow_disable_discards_pending_decisions(tmp_path):
    worker, inbox, relay, store, sent, chat = setup(tmp_path, Judge(TimeoutError('offline')), '一')
    say(inbox, '@管家 在吗', T0, mention=True)
    worker.step()
    say(inbox, '追问', T0 + 10)
    worker.step()
    assert store.deferred_wakes(chat['key'])
    worker.reset_wake(0)
    assert not store.deferred_wakes(chat['key']) and not worker.wake_retry_after


def test_owner_reset_cancels_queued_automatic_recovery_but_preserves_explicit_replay(tmp_path):
    from types import SimpleNamespace
    from backend.core.messaging.wechat_direct.runtime import DirectRuntime
    from backend.core.messaging.wechat_direct.store import DirectStore
    store = DirectStore(tmp_path / 'direct.sqlite')
    store.ensure_chat('chat', 0)
    store.set_follow_until('chat', T0 + 360)
    store.defer_wake('chat', 2, bot_name='bot', last_reply='old', recent=[])
    store.resolve_deferred_wake('chat', 2, event={'seq': 2, 'local_id': 2, 'text': 'automatic'})
    store.queue_manual_reply('chat', {'seq': 3, 'local_id': 3, 'text': 'explicit'})
    store.defer_wake('chat', 4, bot_name='bot', last_reply='old', recent=[])
    calls = []
    runtime = SimpleNamespace(store=store, workers={'chat': SimpleNamespace(
        reset_wake=lambda n: calls.append(('reset', n)), cancel=lambda: calls.append(('cancel',)))})
    DirectRuntime.cancel_turn(runtime, 'chat')
    assert not store.deferred_wakes('chat') and store.follow_until('chat') == 0
    assert store.pending_manual_reply('chat')['local_id'] == 3
    assert calls == [('reset', 0), ('cancel',)]
