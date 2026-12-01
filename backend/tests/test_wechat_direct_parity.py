import pytest

from backend.tests.test_wechat_direct_worker import FakeRelay, build, make_chat


def setup(tmp_path, *texts, **kwargs):
    relay = FakeRelay(*[{'status': 'ok', 'text': t} for t in texts])
    result = build(tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0, qwen_rewrite=False), **kwargs)
    return relay, result


def test_silent_completion_consumes_input_without_a_wechat_message(tmp_path):
    relay, (worker, inbox, _, store, sent, _, chat) = setup(tmp_path, 'CODECLAW_SILENT')
    inbox.add('@管家 记录好了不用回', mention=True)
    assert worker.step() == 'replied' and sent == []
    assert store.cursor(chat['key']) == 1
    assert store.latest_turn(chat['key'])['sent_text'] == ''


def test_operational_note_is_recorded_once_and_removed_from_reply(tmp_path):
    text = '完成\nCODECLAW_OPS_NOTE: {"category":"routine_housekeeping","message":"待清理临时文件"}'
    relay, (worker, inbox, _, store, sent, _, chat) = setup(tmp_path, text)
    inbox.add('@管家 查一下', mention=True)
    assert worker.step() == 'replied' and sent == ['完成']
    store.record_operational_notice(chat['key'], category='routine_housekeeping', message='待清理临时文件')
    assert len(store.operational_notices(chat['key'])) == 1


def test_uncertain_delivery_blocks_new_input_until_evidence_is_recorded(tmp_path):
    calls = []
    def sender(*args):
        calls.append(args)
        if len(calls) == 1:
            raise OSError('unknown delivery')
        return {'ok': True}
    relay, (worker, inbox, _, store, _, _, chat) = setup(tmp_path, '一', '二', sender=sender)
    inbox.add('@管家 第一个', mention=True)
    assert worker.step() == 'uncertain'
    inbox.add('@管家 第二个', mention=True)
    assert worker.step() == 'uncertain' and len(relay.calls) == 1
    row = store.uncertain_sends(chat['key'])[0]
    with pytest.raises(ValueError):
        store.reconcile_send(row['id'], sent=True, evidence='')
    store.reconcile_send(row['id'], sent=True, evidence='verified archive server id')
    assert worker.step() == 'replied' and len(calls) == 2


def test_explicit_history_quote_is_verified_and_never_leaks_directive(tmp_path, monkeypatch):
    from backend.core.messaging import wechat_media_delivery as media
    seen = []
    monkeypatch.setattr(media, 'find_quote_targets', lambda chat_id, **kw: seen.append(kw['local_id']) or {'status': 'found'})
    monkeypatch.setattr(media, 'explicit_quote_sender', lambda sender: lambda *args, **kw: {'ok': True})
    relay, (worker, inbox, _, store, sent, _, chat) = setup(tmp_path, '学会了\nCODECLAW_QUOTE: 42')
    inbox.add('@管家 引用历史消息', mention=True)
    assert worker.step() == 'replied' and seen == [42] and sent == []
    assert store.latest_turn(chat['key'])['sent_text'] == '学会了'


def test_missing_history_quote_still_sends_clean_body_without_visible_failure(tmp_path, monkeypatch):
    from backend.core.messaging import wechat_media_delivery as media
    monkeypatch.setattr(media, 'find_quote_targets', lambda *a, **k: {'status': 'missing', 'reason': '消息不存在'})
    relay, (worker, inbox, _, store, sent, _, chat) = setup(tmp_path, '答复\nCODECLAW_QUOTE: 42')
    inbox.add('@管家 引用历史消息', mention=True)
    assert worker.step() == 'replied'
    assert sent == ['答复'] and '未能引用' not in sent[0] and 'CODECLAW' not in sent[0]
    assert '未附引用' in store.operational_notices(chat['key'])[0]['message']


def test_engineering_diary_uses_verified_recorder_without_model(tmp_path, monkeypatch):
    from backend.core.messaging.wechat_direct import diary
    monkeypatch.setattr(diary, 'record', lambda *a: {'summary': '已核验日记版本'})
    relay, (worker, inbox, _, store, sent, _, chat) = setup(tmp_path)
    inbox.add('@管家 记录日记', mention=True)
    assert worker.step() == 'replied' and not relay.calls and not sent
    assert store.cursor(chat['key']) == 1


def test_disabled_period_is_not_replayed_after_reenable(tmp_path):
    relay, (worker, inbox, _, store, sent, _, chat) = setup(tmp_path, '新回复')
    worker.latest_seq = lambda *a: len(inbox.events)
    worker.step()
    chat['enabled'] = False
    inbox.add('@管家 关闭时的消息', mention=True)
    assert worker.step() == 'disabled' and store.cursor(chat['key']) == 1
    chat['enabled'] = True
    assert worker.step() == 'idle'
    inbox.add('@管家 新消息', mention=True)
    assert worker.step() == 'replied' and sent == ['新回复']


def test_follow_window_survives_worker_recreation(tmp_path):
    relay, (worker, inbox, _, store, _, _, chat) = setup(tmp_path, '回复')
    chat.update(trigger_mode='follow', follow_minutes=10)
    inbox.add('@管家 开始跟聊', mention=True)
    assert worker.step() == 'replied'
    expected = worker.wake.until
    recreated, *_ = build(tmp_path, FakeRelay(), chat=chat)
    assert recreated.wake.until == expected and expected > 0


def test_small_group_manual_mention_is_respected(tmp_path):
    from backend.core.messaging.wechat_direct.compose import triggers
    chat = make_chat(tmp_path, trigger_mode='mention', trigger_manual=True)
    event = {'seq': 1, 'chat_id': chat['chat_id'], 'sender_id': 'member', 'text': '普通聊天',
             'message_type': 1, 'source': '<msgsource><membercount>2</membercount></msgsource>'}
    assert triggers([event], chat) == []


def test_malformed_internal_directive_finishes_turn_as_failed(tmp_path):
    relay, (worker, inbox, _, store, sent, _, chat) = setup(tmp_path, 'CODECLAW_OPS_NOTE: {}')
    inbox.add('@管家 查询', mention=True)
    assert worker.step() == 'failed'
    assert store.latest_turn(chat['key'])['status'] == 'failed'
    assert sent == []
    assert '回复处理失败' in store.latest_turn(chat['key'])['error']


def test_staged_model_result_survives_restart_without_reexecution(tmp_path):
    relay, (worker, inbox, _, store, sent, _, chat) = setup(tmp_path)
    store.ensure_chat(chat['key'], 0)
    inbox.add('@管家 问题', mention=True)
    turn = store.begin_turn(chat['key'], session_id='native', seqs=[1], through_seq=1, prompt='问题')
    store.accept_turn(turn)
    store.stage_reply(turn, text='已完成的答案', session_id='native', context={
        'payload': {'text': '问题'}, 'asked': inbox.events, 'writer': False, 'private': False})
    store.recover()
    assert worker.step() == 'replied' and sent == ['已完成的答案'] and not relay.calls
    assert worker.step() == 'idle' and len(sent) == 1


def test_session_config_failure_cannot_lose_completed_answer(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '结果', 'session_id': 'native-session'})
    worker, inbox, _, store, sent, _, chat = build(tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0))
    def broken(*args):
        raise ValueError('config schema changed')
    worker.save_session = broken
    inbox.add('@管家 问题', mention=True)
    assert worker.step() == 'replied' and sent == ['结果']
    assert store.latest_turn(chat['key'])['session_id'] == 'native-session'
    assert store.operational_notices(chat['key'])


def test_text_history_quote_sends_multiline_reply_once(tmp_path, monkeypatch):
    from backend.core.messaging import wechat_media_delivery as media
    seen, quoted = [], []
    monkeypatch.setattr(media, 'find_quote_targets', lambda chat_id, **kw:
                        seen.append(kw) or {'status': 'found', 'target': {'local_id': 42}})
    monkeypatch.setattr(media, 'explicit_quote_sender', lambda sender:
                        lambda room, local_id, text, **kw: quoted.append((local_id, text)) or {'ok': True})
    relay, (worker, inbox, _, _, sent, _, _) = setup(tmp_path, '第一行\n第二行\nCODECLAW_QUOTE_TEXT: 历史原文')
    inbox.add('@管家 引用历史原文', mention=True)
    assert worker.step() == 'replied'
    assert seen[0]['text'] == '历史原文' and seen[0]['exclude_local_ids'] == [1]
    assert quoted == [(42, '第一行\n第二行')] and sent == []


def test_delivery_confirmation_requires_all_parts_and_never_resends(tmp_path):
    from backend.core.messaging.wechat_media_delivery import quote_text_matches
    assert quote_text_matches('😂答复', '答复😂')
    assert not quote_text_matches('😂别的答复', '答复😂')
    assert quote_text_matches('第一段\n\n第二段', '第一段\r\n\r\n第二段\n')
    assert not quote_text_matches('第一段\n第二段', '第一段\n\n第二段\n')
    relay, (worker, inbox, _, store, _, _, chat) = setup(tmp_path, '答复',
        sender=lambda *a: (_ for _ in ()).throw(TimeoutError('readback pending')))
    inbox.add('@管家 问题', mention=True)
    assert worker.step() == 'uncertain'
    turn = store.latest_turn(chat['key'])
    with pytest.raises(ValueError):
        store.confirm_delivered_turn(turn['id'], evidence='not yet verified')
    send = store.sends(turn['id'])[0]
    store.reconcile_send(send['id'], sent=True, evidence='unique native source and text match')
    store.confirm_delivered_turn(turn['id'], evidence='complete body and attachments verified')
    assert store.turn(turn['id'])['status'] == 'replied' and len(relay.calls) == 1


@pytest.mark.parametrize('body,allowed', [('结果\n• 完整', True), ('结果', False),
                                        ('结果\n• 完整\n结果\n• 完整', False)])
def test_confirm_staged_reply_after_historical_delivery_race(tmp_path, body, allowed):
    from backend.core.messaging.wechat_direct.store import DirectStore
    store = DirectStore(tmp_path / 'direct.sqlite')
    store.ensure_chat('group', 0)
    turn = store.begin_turn('group', session_id='session', seqs=[1], through_seq=1, prompt='request')
    store.stage_reply(turn, text='结果\n- 完整', session_id='session', context={})
    send = store.begin_send('group', body, kind='reply', turn_id=turn)
    store.finish_turn(turn, status='failed', raw_text='结果\n- 完整',
                      error='回复投递曾被中断；保留原文待核验，不重复发送')
    store.finish_send(send, 'sent', {'server_id': 'verified'})
    if allowed:
        store.confirm_delivered_turn(turn, evidence='archive full body verified')
        assert store.turn(turn)['status'] == 'replied'
        assert store.turn(turn)['sent_text'] == body
        assert len(store.sends(turn)) == 1
    else:
        with pytest.raises(ValueError):
            store.confirm_delivered_turn(turn, evidence='not a complete unique delivery')
        assert store.turn(turn)['status'] == 'failed'


def test_manual_reply_bare_mention_uses_clean_plain_text(tmp_path, monkeypatch):
    from backend.core.messaging import wechat_media_delivery as media
    monkeypatch.setattr(media, 'find_quote_targets', lambda *a, **k: {'status': 'missing', 'reason': 'too short'})
    _, (worker, inbox, _, store, sent, _, chat) = setup(tmp_path, '附件已核对')
    inbox.add('@考勤', mention=True)
    store.queue_manual_reply(chat['key'], inbox.events[0])
    assert worker.step() == 'replied'
    assert sent == ['附件已核对']
    assert 'too short' in store.operational_notices(chat['key'])[0]['message']
