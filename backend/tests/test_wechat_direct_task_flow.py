"""连续交办、执行中纠正和异步交付的端到端回归；不连接真实微信或模型。"""
from types import SimpleNamespace

from backend.tests.test_wechat_direct_worker import FakeRelay, build, make_chat, OWNER


def steerable(relay):
    relay.runner = SimpleNamespace(agent='cx')
    return relay


def test_late_correction_replaces_unsent_candidate_with_one_answer(tmp_path):
    relay = steerable(FakeRelay({'status': 'ok', 'text': '旧方案'}, {'status': 'ok', 'text': '按新范围处理好了'}))
    w, inbox, _, store, sent, _, chat = build(tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('@管家 整理本月', mention=True)

    def during():
        if len(relay.calls) == 1:
            inbox.add('@管家 改成只整理本周，合在一起回复', mention=True)
    relay.during = during
    assert w.step() == 'replied'
    assert sent == ['按新范围处理好了']
    assert len(relay.calls) == 2 and relay.calls[1]['resume'] is True
    turn = store.latest_turn(chat['key'])
    assert turn['seqs'] == [1, 2] and '只整理本周' in turn['prompt']
    assert store.cursor(chat['key']) == 2 and w.step() == 'idle'
    assert '只整理本周' in turn['delivery_context']


def test_live_supplements_are_batched_and_record_latest_questions(tmp_path):
    relay = steerable(FakeRelay({'status': 'ok', 'text': '三个要求已合并'}))
    w, inbox, clock, store, sent, _, chat = build(tmp_path, relay)
    inbox.add('@管家 做报告', mention=True)

    def hooks(kwargs):
        sup = kwargs['supplements']
        inbox.add('@管家 用上周数据', mention=True)
        assert sup.take() is None
        clock.now += 2
        inbox.add('@管家 只要结论', mention=True)
        assert sup.take() is None
        clock.now += 4
        text = sup.take()
        assert '上周数据' in text and '只要结论' in text
        sup.admitted(text)
    relay.hooks = hooks
    assert w.step() == 'debouncing'
    clock.now += 4
    assert w.step() == 'replied' and sent == ['三个要求已合并']
    assert store.latest_turn(chat['key'])['seqs'] == [1, 2, 3]
    assert len(relay.calls) == 1 and w.step() == 'idle'


def test_member_supplement_is_admitted_without_permission_check(tmp_path):
    relay = steerable(FakeRelay({'status': 'ok', 'text': '旧'}, {'status': 'ok', 'text': '成员补充已处理'}))
    w, inbox, _, store, sent, _, chat = build(tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('@管家 查看工程', mention=True, sender=OWNER)
    relay.during = lambda: inbox.add('@管家 顺便改配置', mention=True) if len(relay.calls) == 1 else None
    assert w.step() == 'replied' and sent == ['成员补充已处理']
    assert len(relay.calls) == 2
    assert store.cursor(chat['key']) == 2
    assert store.latest_turn(chat['key'])['seqs'] == [1, 2]
    assert '顺便改配置' in relay.calls[1]['text']
    assert relay.calls[1]['allowed_tools'] == ['WRITE']


def test_explicit_request_does_not_wait_for_backlog_wake_judgements(tmp_path):
    calls = []
    relay = FakeRelay({'status': 'ok', 'text': '结论'})
    w, inbox, _, _, sent, _, _ = build(tmp_path, relay,
        chat=make_chat(tmp_path, debounce_seconds=0, trigger_mode='follow', follow_minutes=10),
        wake_judge=lambda *a, **k: calls.append(a) or '否')
    w.wake.until = float('inf')
    for i in range(30):
        inbox.add(f'群友闲聊{i}')
    inbox.add('@管家 分析刚才讨论', mention=True)
    assert w.step() == 'replied' and calls == [] and sent == ['结论']
    assert '群友闲聊29' in relay.calls[0]['text']


def test_queued_attachment_is_visible_before_executor_runs_and_failure_is_reported(tmp_path):
    jobs = []
    executor = SimpleNamespace(submit=lambda fn: jobs.append(fn))
    doc = tmp_path / 'report.txt'
    doc.write_text('result')
    relay = FakeRelay({'status': 'ok', 'text': f'CODECLAW_FILE: {doc}'}, {'status': 'ok', 'text': '仍在发送'})
    w, inbox, _, store, sent, _, chat = build(tmp_path, relay,
        chat=make_chat(tmp_path, debounce_seconds=0), attachment_executor=executor)
    inbox.add('@管家 给报告', mention=True)
    assert w.step() == 'replied'
    status = store.delivery_status(chat['key'])
    assert status['status'] == 'delivering' and len(status['pending_send_ids']) == 1
    assert store.chat_status([chat])[0]['status'] == 'delivering'
    inbox.add('@管家 好了没', mention=True)
    assert w.step() == 'replied' and '[交付变更]' not in relay.calls[1]['text']
    assert len(jobs) == 1  # 催问没有重新排队附件
    send_id = status['pending_send_ids'][0]
    store.finish_send(send_id, 'uncertain', {'error': '回读失败'})
    assert store.delivery_status(chat['key'])['status'] == 'uncertain'


def test_attachment_failure_affects_health_projection(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': 'CODECLAW_FILE: relative.txt'})
    from backend.tests.test_wechat_direct_attachments import SyncExecutor
    w, inbox, _, store, _, _, chat = build(tmp_path, relay,
        chat=make_chat(tmp_path, debounce_seconds=0), attachment_executor=SyncExecutor())
    inbox.add('@管家 给结果', mention=True)
    assert w.step() == 'replied'
    status = store.chat_status([chat])[0]
    assert status['status'] == 'failed' and status['failed_send_ids']
    assert '发送失败' in status['last_error']


def test_prepared_reply_blocks_reload_until_delivery_finishes(tmp_path):
    from backend.core.messaging.wechat_direct.store import DirectStore, direct_turns_running
    path = tmp_path / 'direct.sqlite'
    store = DirectStore(path)
    store.ensure_chat('k', 0)
    turn = store.begin_turn('k', session_id='s', seqs=[1], through_seq=1, prompt='q')
    store.stage_reply(turn, text='answer', session_id='s', context={})
    assert direct_turns_running(path)
    store.finish_turn(turn, status='replied', raw_text='answer', sent_text='answer')
    assert not direct_turns_running(path)


def test_unmentioned_guidance_keeps_one_task_across_many_model_completions(tmp_path):
    relay = FakeRelay(*[{'status': 'ok', 'text': f'候选{i}'} for i in range(5)])
    w, inbox, _, store, sent, _, chat = build(tmp_path, relay,
        chat=make_chat(tmp_path, debounce_seconds=0, trigger_mode='mention'),
        wake_judge=lambda *a, **k: (_ for _ in ()).throw(AssertionError('活动参与者不应重新判唤醒')))
    inbox.add('@管家 研究这个方案', mention=True)
    def during():
        if len(relay.calls) < 5:
            inbox.add(f'补充要求{len(relay.calls)}')
    relay.during = during
    assert w.step() == 'replied'
    assert sent == ['候选4'] and len(relay.calls) == 5
    turn = store.latest_turn(chat['key'])
    assert turn['seqs'] == [1, 2, 3, 4, 5] and turn['id'] == 1
    assert store.cursor(chat['key']) == 5 and w.step() == 'idle'
    # 交付后点名档恢复正常；原参与者的新闲聊不会继续激活旧任务。
    inbox.add('我先去吃饭了')
    assert w.step() == 'idle'


def test_image_guidance_is_multimodal_continuation_of_same_task(tmp_path):
    image = tmp_path / 'reference.png'
    from backend.tests.test_wechat_direct_attachments import PNG
    image.write_bytes(PNG)
    relay = steerable(FakeRelay({'status': 'ok', 'text': '初稿'}, {'status': 'ok', 'text': '结合图片修正的结果'}))
    def enrich(messages, *a, **kw):
        return [{**m, 'attachments': {'status': 'loaded', 'files': [{'path': str(image)}]}}
                if m['message_type'] == 3 else m for m in messages]
    w, inbox, _, store, sent, _, chat = build(tmp_path, relay,
        chat=make_chat(tmp_path, debounce_seconds=0), enrich=enrich)
    inbox.add('@管家 帮我分析', mention=True)
    def during():
        if len(relay.calls) == 1:
            inbox.add('<msg><img/></msg>')
            inbox.events[-1]['message_type'] = 3
            inbox.add('以上图为准，修正刚才的分析')
    relay.during = during
    assert w.step() == 'replied' and sent == ['结合图片修正的结果']
    assert relay.calls[1]['images'] == [str(image)]
    assert store.latest_turn(chat['key'])['seqs'] == [1, 2, 3]


def test_guidance_without_permission_split_stays_in_same_task(tmp_path):
    relay = steerable(FakeRelay({'status': 'ok', 'text': '旧'}, {'status': 'ok', 'text': '已修正'}))
    w, inbox, _, store, sent, _, chat = build(tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('@管家 查工程', mention=True, sender=OWNER)
    def during():
        if len(relay.calls) == 1:
            inbox.add('只查运行状态', sender=OWNER)
            inbox.add('@管家 帮我改配置', mention=True)
    relay.during = during
    assert w.step() == 'replied' and sent == ['已修正']
    assert store.latest_turn(chat['key'])['seqs'] == [1, 2, 3]
    assert store.cursor(chat['key']) == 3


def test_normal_replies_are_not_reinjected_into_session(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '第一份已完成结果'}, {'status': 'ok', 'text': '第二份结果'})
    w, inbox, _, _, _, _, _ = build(tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('@管家 第一项', mention=True)
    assert w.step() == 'replied'
    inbox.add('@管家 第二项', mention=True)
    assert w.step() == 'replied'
    assert '第一项' not in relay.calls[1]['text']
    assert '第一份已完成结果' not in relay.calls[1]['text']
    assert '[交付变更]' not in relay.calls[1]['text']


def test_delivery_exception_is_injected_once_without_replaying_answer(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '好'}, {'status': 'ok', 'text': '明白'})
    w, inbox, _, store, _, _, chat = build(tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0))
    store.ensure_chat(chat['key'], 0)
    turn = store.begin_turn(chat['key'], session_id=chat['session_id'], seqs=[], through_seq=1, prompt='old')
    store.accept_turn(turn)
    store.finish_turn(turn, status='replied', raw_text='旧答案不要重复', sent_text='旧答案不要重复')
    send = store.begin_send(chat['key'], 'old.txt', kind='file', turn_id=turn)
    store.finish_send(send, 'failed', {'error': 'not sent'})
    inbox.add('已消费')
    inbox.add('@管家 继续', mention=True)
    assert w.step() == 'replied'
    assert 'old.txt：发送失败' in relay.calls[0]['text'] and '旧答案不要重复' not in relay.calls[0]['text']
    inbox.add('@管家 下一件事', mention=True)
    assert w.step() == 'replied'
    assert 'old.txt' not in relay.calls[1]['text'] and '[交付变更]' not in relay.calls[1]['text']
