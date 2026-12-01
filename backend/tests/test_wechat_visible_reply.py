from backend.core.messaging.wechat_direct.store import DirectStore


def test_deferred_followup_anchors_to_material_failure_instead_of_older_success(tmp_path):
    from backend.tests.test_wechat_direct_wake import Judge, T0, say, setup
    worker, inbox, relay, store, sent, chat = setup(tmp_path, Judge(TimeoutError('offline')), 'earlier answer')
    say(inbox, '@管家 在吗', T0, mention=True)
    worker.step()
    say(inbox, '<msg><appmsg><type>6</type><title>missing.html</title></appmsg></msg>', T0 + 10, mention=True)
    inbox.events[-1]['message_type'] = 49
    assert worker.step() == 'failed'
    failed = store.latest_turn(chat['key'])['id']
    say(inbox, '你还没读取刚才那个文件呢', T0 + 20)
    assert worker.step() == 'idle'
    candidate = store.deferred_wakes(chat['key'])[0]
    assert candidate['source_turn_id'] == failed
    assert candidate['last_reply']  # 群聊不发送失败详情，但判断上下文保留失败原因
    assert len(relay.calls) == 1


def test_follow_context_tracks_delivered_failure_reply_and_omits_unsent_segments(tmp_path):
    store = DirectStore(tmp_path / 'direct.sqlite')
    store.ensure_chat('chat', 0)
    def turn(seq, status, segments):
        tid = store.begin_turn('chat', session_id='s', seqs=[seq], through_seq=seq, prompt='q', request_seqs=[seq])
        store.accept_turn(tid)
        for kind, text, delivery in segments:
            send = store.begin_send('chat', text, kind=kind, turn_id=tid)
            store.finish_send(send, delivery)
        store.finish_turn(tid, status=status, sent_text='unsent complete draft')
        return tid
    turn(1, 'replied', [('reply', 'earlier answer', 'sent')])
    failed = turn(2, 'failed', [('reply', 'file download failed', 'sent'), ('reply', 'unsent suffix', 'uncertain')])
    assert store.last_visible_reply('chat') == {'id': failed, 'sent_text': 'file download failed'}
    turn(3, 'failed', [('reply', 'not delivered', 'failed')])
    turn(4, 'replied', [('notice', 'operational notice', 'sent')])
    assert store.last_visible_reply('chat') == {'id': failed, 'sent_text': 'file download failed'}
