import threading
import time
import uuid

import pytest

from backend.core.agents.session_relay import RelayResult
from backend.core.messaging.wechat_direct import output, worker as direct_worker
from backend.core.messaging.wechat_direct.store import DirectStore

BOT = 'wxid_gxgjjgft1oj722'
OWNER = 'wxid_m1cd4f5aahut22'
MEMBER = 'wxid_p8itfr16szz321'
GROUP = '44812733824@chatroom'


def make_chat(tmp_path, **values):
    return {'key': 'direct-44812733824', 'account_id': BOT, 'chat_id': GROUP, 'kind': 'group', 'title': '未来社区',
            'bot_name': '管家', 'role': '', 'aliases': [], 'cwd': str(tmp_path), 'session_id': str(uuid.uuid4()),
            'summary_limit': 300, 'tell_summary': True, 'debounce_seconds': 4,
            'trigger_mode': 'follow', 'follow_minutes': 10, 'trigger_manual': False,
            'enabled': True, **values}


class Inbox:
    def __init__(self):
        self.events, self.commands = [], set()

    def add(self, text, *, sender=MEMBER, name='影蕴', mention=False, command=False):
        seq = len(self.events) + 1
        self.events.append({'seq': seq, 'message_id': f'{GROUP}:{seq}', 'chat_id': GROUP, 'local_id': seq,
                            'sender_id': sender, 'sender_name': name, 'timestamp': time.time(),
                            'text': f'{sender}:\n{text}', 'source': '<msgsource><membercount>8</membercount></msgsource>',
                            'mentions': [BOT] if mention else [], 'message_type': 1})
        if command:
            self.commands.add(seq)
        return seq

    def read(self, account, chat, after):
        return [e for e in self.events if e['seq'] > after], set(self.commands)

    def latest(self, account, chat):
        return 0


class FakeRelay:
    def __init__(self, *results, during=None, accept=True, hooks=None, delay=0):
        self.results, self.calls = list(results), []
        self.during, self.accept, self.hooks, self.delay = during, accept, hooks, delay

    def run(self, **kwargs):
        self.calls.append(kwargs)
        if self.accept:
            kwargs['on_accepted']()
        if self.hooks:
            self.hooks(kwargs)
        if self.during:
            self.during()
        if self.delay:
            time.sleep(self.delay)
        result = self.results.pop(0)
        return RelayResult(**{'accepted': self.accept, **result})


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def summary_only(summarize, rewrite=None):
    """summarize 替身只管长回复转述；短回复改写默认超时回退原文，传 rewrite 时由它返回改写结果。"""
    def call(system, user, **kwargs):
        if system == output.REWRITE_SYSTEM:
            if rewrite is None:
                raise TimeoutError('5s')
            return rewrite(system, user, **kwargs)
        return summarize(system, user, **kwargs)
    return call


@pytest.mark.parametrize('mode', ['mention', 'follow', 'all'])
def test_attachment_preparation_waits_for_trigger_and_blocks_agent(tmp_path, mode):
    prepared, acquired = False, []
    material = tmp_path / 'received.png'
    material.write_bytes(b'fixture')

    def enrich(messages, *_, private):
        acquired.extend(event['seq'] for event in messages if event['message_type'] == 3)
        return [{**event, 'attachments': {'kind': 'image', 'status': 'loaded' if prepared else 'loading',
                                          'files': [{'kind': 'image', 'path': str(material)}] if prepared else []}}
                if event['message_type'] == 3 else event for event in messages]

    relay = FakeRelay({'status': 'ok', 'text': '收到。'})
    chat = make_chat(tmp_path, trigger_mode=mode, trigger_manual=True)
    w, inbox, clock, _, _, _, _ = build(tmp_path, relay, chat=chat, enrich=enrich)
    picture = inbox.add('[图片]')
    inbox.events[-1]['message_type'] = 3
    if mode != 'all':
        assert w.step() == 'idle'
    inbox.add('@管家 请看上面的截图', mention=True)
    assert w.step() == 'debouncing'
    assert acquired == relay.calls == []
    clock.now += 5
    assert w.step() == 'loading'
    assert acquired == [picture] and relay.calls == []
    prepared = True
    assert w.step() == 'replied'
    assert relay.calls[0]['images'] == [str(material)]


def test_activation_reads_last_twenty_across_cursor_before_agent(tmp_path):
    original = tmp_path / 'ready.png'
    scanned, acquired = [], []

    def enrich(events, *_, private):
        result = []
        for event in events:
            if event['message_type'] == 3 and not event.get('_material_background'):
                acquired.append(event['seq'])
                event = {**event, 'attachments': {'kind': 'image', 'status': 'loaded' if original.exists() else 'loading',
                    'files': [{'kind': 'image', 'path': str(original)}] if original.exists() else []}}
            result.append(event)
        return result

    relay = FakeRelay({'status': 'ok', 'text': '看到了。'})
    chat = make_chat(tmp_path, trigger_mode='mention', trigger_manual=True, debounce_seconds=0)
    worker, inbox, _, store, _, _, _ = build(tmp_path, relay, chat=chat, enrich=enrich)

    def recent(account, room, after, *, through, limit):
        scanned.append((room, through, limit))
        return [e for e in inbox.events if after < e['seq'] <= through][-limit:], set(inbox.commands)

    worker.read_recent = recent
    inbox.add('[旧图片]')
    inbox.events[-1]['message_type'] = 3
    for n in range(19):
        inbox.add(f'旧背景 {n}')
    image = inbox.add('[新图片]', sender=OWNER)
    inbox.events[-1]['message_type'] = 3
    store.ensure_chat(chat['key'], image)
    assert worker.step() == 'idle' and scanned == acquired == []
    request = inbox.add('@管家 看下刚发的图', mention=True)
    assert worker.step() == 'loading' and relay.calls == []
    assert scanned == [(GROUP, request, 20)] and acquired == [image]
    original.write_bytes(b'content')
    assert worker.step() == 'replied'
    assert relay.calls[0]['images'] == [str(original)]
    turn = store.latest_turn(chat['key'])
    assert turn['seqs'] == [image, request] and turn['request_seqs'] == [request]


def test_turn_wall_sends_progress_notice_and_ends_turn(tmp_path, monkeypatch):
    """单轮到时长上限要先回一句进度说明，不能让聊天长时间没有回应。"""
    from backend.core.runtime.resource_leases import ResourceLeaseStore, hold_resource

    lease_store = ResourceLeaseStore(tmp_path / 'leases')
    monkeypatch.setattr(direct_worker, 'hold_resource',
                        lambda resource, owner, **kwargs: hold_resource(resource, owner, store=lease_store, **kwargs))
    relay = FakeRelay({'status': 'ok', 'text': '迟迟不出的答案'}, during=lambda: time.sleep(0.9))
    chat = make_chat(tmp_path, trigger_mode='mention', trigger_manual=True, debounce_seconds=0)
    worker, inbox, clock, store, sent, _, chat = build(
        tmp_path, relay, chat=chat, turn_wall=0.2, monotonic=time.monotonic)
    inbox.add('@管家 帮我把 chemfig 全部实现', mention=True)
    assert worker.step() == 'interrupted'
    assert len(sent) == 1 and '还没做完' in sent[0]
    turn = store.latest_turn(chat['key'])
    assert turn['status'] == 'interrupted' and turn['error'] == 'wall_timeout'
    assert '还没做完' in (turn['sent_text'] or '')


def build(tmp_path, relay, *, chat=None, sender=None, summarize=None, rewrite=None, **options):
    options.setdefault('wake_judge', lambda *a, **k: '否')  # 测试绝不调用真实 qwen
    inbox, clock, sent, sessions = Inbox(), Clock(), [], []
    chat = chat or make_chat(tmp_path)
    store = DirectStore(tmp_path / 'direct.sqlite')

    def default_sender(account, chat_id, text):
        sent.append(text)
        return {'ok': True}
    worker = direct_worker.DirectWorker(
        chat['key'], load_chat=lambda key: chat, store=store, read_events=inbox.read, latest_seq=inbox.latest,
        relay=relay, sender=sender or default_sender, prompt_dir=tmp_path / 'prompts',
        summarize=summary_only(summarize or (lambda *a, **k: '摘要'), rewrite), save_session=lambda *a: sessions.append(a),
        tools=lambda writer: ['WRITE'] if writer else ['READ'],
        monotonic=options.pop('monotonic', clock), **options)
    # 附件回读和等待用替身：测试绝不碰真实微信存储、绝不真等 30 秒
    worker.attachment_options = {'verify': lambda chat, item, since: None, 'wait': lambda stop, seconds: False}
    return worker, inbox, clock, store, sent, sessions, chat


def test_member_group_invite_gets_verified_status_without_giving_archive_access(tmp_path, monkeypatch):
    relay = FakeRelay({'status': 'ok', 'text': '已经入群。'})
    worker, inbox, clock, _, _, _, _ = build(tmp_path, relay)
    worker.step()
    inbox.add('我也有群邀请', sender='wxid_other', name='另一位')
    inbox.add('@管家 您看咱俩聊天记录里加', mention=True)
    requested_at = int(inbox.events[-1]['timestamp'])
    invites = direct_worker.group_invites
    calls = []

    def archive_get(route, account_id, **params):
        calls.append((route, account_id, params))
        if route == 'db-chats':
            return {'items': [{'username': '123@chatroom', 'name': '私聊目标群'}], 'total': 1}
        if params['chat_username'] == MEMBER:
            return {'items': [
                {'sender_username': 'wxid_other', 'create_time': requested_at, 'message_text': '他人私聊'},
                {'sender_username': MEMBER, 'create_time': requested_at + 20, 'appmsg': {
                    'app_type': 5, 'title': '邀请你加入群聊', 'description': '邀请你加入群聊"私聊目标群"',
                    'url': 'https://support.weixin.qq.com/cgi-bin/mmsupport-bin/addchatroombyinvite?ticket=test'}},
            ]}
        assert params['chat_username'] == '123@chatroom'
        return {'items': [{'create_time': requested_at + 30, 'local_type_normalized': 10000,
                           'message_text': '"影蕴"邀请你加入了群聊，群聊参与人还有：其他人'}]}

    monkeypatch.setattr(invites, '_archive_get', archive_get)
    assert worker.step() == 'debouncing'
    clock.now += 4
    assert worker.step() == 'replied'
    assert [params.get('chat_username') for _, _, params in calls] == [MEMBER, None, '123@chatroom']
    assert all(account_id == BOT for _, account_id, _ in calls)
    call = relay.calls[0]
    assert call['allowed_tools'] == ['WRITE']
    assert '微信系统消息已确认机器人加入受邀群聊' in call['text']
    assert all(secret not in call['text'] for secret in ('ticket=test', '私聊目标群', '他人私聊', '其他人'))


def test_expired_delivery_keeps_one_send_and_successor_marks_uncertain(tmp_path, monkeypatch):
    from backend.core.runtime.resource_leases import ResourceLeaseStore, hold_resource

    clock = Clock()
    lease_store = ResourceLeaseStore(tmp_path / 'leases', clock=clock)
    monkeypatch.setattr(direct_worker, 'hold_resource',
                        lambda resource, owner, **kwargs: hold_resource(resource, owner, store=lease_store, **kwargs))
    attempts = []

    def sender(account, chat_id, text):
        attempts.append(text)
        clock.now += 300
        return {'ok': True}

    relay = FakeRelay({'status': 'ok', 'text': '已处理'})
    worker, inbox, debounce, store, _, _, chat = build(tmp_path, relay, sender=sender)
    worker.step()
    inbox.add('@管家 查一下', mention=True)
    assert worker.step() == 'debouncing'
    debounce.now += 4
    assert worker.step() == 'delivering'
    turn = store.ready_reply(chat['key'])
    assert store.sends(turn['id'])[0]['status'] == 'sending'
    assert worker.step() == 'failed'
    assert worker.step() == 'uncertain'
    assert attempts == ['已处理']
    assert [row['status'] for row in store.sends(turn['id'])] == ['uncertain']


def test_expired_model_result_cannot_stage_or_send(tmp_path, monkeypatch):
    from backend.core.runtime.resource_leases import ResourceLeaseStore, hold_resource

    clock = Clock()
    lease_store = ResourceLeaseStore(tmp_path / 'leases', clock=clock)
    monkeypatch.setattr(direct_worker, 'hold_resource',
                        lambda resource, owner, **kwargs: hold_resource(resource, owner, store=lease_store, **kwargs))

    def expire():
        clock.now += direct_worker.EXECUTION_LEASE_SECONDS

    relay = FakeRelay({'status': 'ok', 'text': '过期的结果'}, during=expire)
    worker, inbox, debounce, store, sent, _, chat = build(tmp_path, relay)
    worker.step()
    inbox.add('@管家 查一下', mention=True)
    assert worker.step() == 'debouncing'
    debounce.now += 4
    assert worker.step() == 'stopped'
    assert worker.step() == 'idle'
    turn = store.latest_turn(chat['key'])
    assert turn['status'] == 'interrupted'
    assert turn['error'].startswith('execution_lease_lost:')
    assert store.running_turn(chat['key']) is None
    assert store.ready_reply(chat['key']) is None
    assert sent == []


def test_supervised_execution_uses_same_lease_as_robot(tmp_path, monkeypatch):
    from backend.core.messaging.wechat_direct import control
    from backend.core.runtime.resource_leases import LeaseError, ResourceLeaseStore, hold_resource

    chat = make_chat(tmp_path)
    clock = Clock()
    store = ResourceLeaseStore(tmp_path / 'leases', clock=clock)
    monkeypatch.setattr(control, 'ResourceLeaseStore', lambda: store)
    monkeypatch.setattr(control, 'resolve_chat', lambda key: chat)
    request = {'key': chat['key'], 'supervisor_thread_id': 'supervisor-a', 'thread_id': chat['session_id']}
    grant = control.lease_execution(**request)
    resource = control.execution_resource(chat)
    with pytest.raises(LeaseError, match='resource_busy'):
        with hold_resource(resource, 'wechat-direct-turn', wait_seconds=0, store=store):
            pytest.fail('robot entered an actively supervised session')
    clock.now += 240
    assert control.lease_execution(**request, token=grant['token'])['expires_at'] == clock.now + 300
    clock.now += 300
    with hold_resource(resource, 'wechat-direct-turn', wait_seconds=0, store=store) as robot:
        with pytest.raises(LeaseError, match='not_owner'):
            control.lease_execution(**request, token=grant['token'])
        assert robot.check()['active']


def test_group_turn_debounces_splits_focus_and_moves_cursor_on_accept(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '查好了'})
    worker, inbox, clock, store, sent, _, chat = build(tmp_path, relay)
    assert worker.step() == 'idle'
    inbox.add('今天谁值班', name='甲', sender='wxid_jia0001')
    assert worker.step() == 'idle'  # 没有 @ 不触发
    inbox.add('@管家 查考勤', mention=True, name='乙')
    inbox.add('/status', sender=OWNER, command=True)
    assert worker.step() == 'debouncing'
    clock.now += 4
    assert worker.step() == 'replied'
    call = relay.calls[0]
    assert call['text'] == ('（之前的群聊，仅作背景，不用回应）\n' + call['text'].split('\n')[1] + '\n\n'
                            '（@你的消息，只回答这部分）\n' + call['text'].split('\n')[4])
    assert '/status' not in call['text'] and call['allowed_tools'] == ['WRITE'] and call['resume'] is False
    assert call['session_id'] == chat['session_id'] and 'timeout' not in call
    assert call['idle_timeout'] == 120 and call['tool_idle_timeout'] == 300
    assert '背景段不用回应' in (tmp_path / 'prompts' / f"{chat['key']}.md").read_text(encoding='utf-8')
    assert sent == ['查好了'] and store.cursor(chat['key']) == 3
    turn = store.latest_turn(chat['key'])
    assert turn['status'] == 'replied' and turn['seqs'] == [1, 2] and turn['raw_text'] == '查好了'
    assert worker.step() == 'idle'  # 已提交的永不再提交


def test_ready_result_delivery_is_claimed_before_first_send(tmp_path):
    entered, release = threading.Event(), threading.Event()
    sent, outcomes = [], []
    def sender(account, chat_id, text):
        sent.append(text)
        entered.set()
        assert release.wait(5)
        return {'ok': True}
    relay = FakeRelay({'status': 'ok', 'text': '只发一次'})
    worker, inbox, _, store, _, _, chat = build(tmp_path, relay,
        chat=make_chat(tmp_path, debounce_seconds=0), sender=sender)
    inbox.add('@管家 调研', mention=True)
    first = threading.Thread(target=lambda: outcomes.append(worker.step()))
    first.start()
    try:
        assert entered.wait(5)
        # Simulate a competing ready-result recovery while the original worker
        # is still sending. It must neither resend nor fail the live owner.
        assert worker.step() == 'delivering'
        assert store.latest_turn(chat['key'])['status'] == 'ready'
    finally:
        release.set()
        first.join(5)
    assert outcomes == ['replied'] and sent == ['只发一次']
    assert worker.step() == 'idle'


def test_messages_arriving_during_execution_join_same_task_before_delivery(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '一'}, {'status': 'ok', 'text': '二'})
    worker, inbox, clock, store, sent, _, chat = build(tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('@管家 第一个', mention=True)
    relay.during = lambda: inbox.add('@管家 第二个', mention=True) if len(relay.calls) == 1 else None
    assert worker.step() == 'replied'
    relay.during = None
    assert '第一个' not in relay.calls[1]['text'] and '第二个' in relay.calls[1]['text']
    assert store.latest_turn(chat['key'])['seqs'] == [1, 2] and worker.step() == 'idle' and sent == ['二']


def test_member_uses_configured_chat_workspace_like_owner(tmp_path):
    from pathlib import Path
    from types import SimpleNamespace

    relay = FakeRelay({'status': 'ok', 'text': '做好了'})
    relay.runner = SimpleNamespace(agent='cx')
    configured_cwd = tmp_path / 'shared'
    configured_cwd.mkdir()
    worker, inbox, _, _, sent, _, _ = build(
        tmp_path, relay, chat=make_chat(configured_cwd, debounce_seconds=0))
    inbox.add('@管家 制作文件', mention=True)
    assert worker.step() == 'replied' and sent == ['做好了']
    call, = relay.calls
    assert Path(call['cwd']).resolve() == configured_cwd.resolve()
    assert 'workspace_write' not in call
    assert '工程已为本聊天准备可写交付目录' not in call['text']


def test_manual_reply_runs_once_without_consuming_other_messages(tmp_path, monkeypatch):
    from backend.core.messaging import wechat_media_delivery
    monkeypatch.setattr(wechat_media_delivery, 'find_quote_targets',
                        lambda *a, **k: pytest.fail('silent result must not query live quote targets'))
    relay = FakeRelay({'status': 'ok', 'text': 'CODECLAW_SILENT'}, {'status': 'ok', 'text': '新消息'})
    worker, inbox, _, store, sent, _, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('请补回复这一条')
    inbox.add('@管家 另一条请求', mention=True)
    key = chat['key']
    assert store.queue_manual_reply(key, inbox.events[0])['turn_id'] is None
    attempt = store.pending_manual_reply(key)['_manual_reply_attempt']
    store.queue_manual_reply(key, inbox.events[0])
    assert store.pending_manual_reply(key)['_manual_reply_attempt'] == attempt
    assert worker.step() == 'replied'
    turn = store.latest_turn(key)
    assert turn['seqs'] == [1]
    assert store.cursor(key) == 0
    assert relay.calls[0]['allowed_tools'] == ['WRITE']
    assert store.queue_manual_reply(key, inbox.events[0])['turn_id'] == turn['id']
    assert worker.step() == 'replied'
    assert store.latest_turn(key)['seqs'] == [2]
    assert sent == ['新消息']
    assert store.queue_manual_reply(key, inbox.events[0], retry_turn_id=turn['id'])['turn_id'] is None
    retry_attempt = store.pending_manual_reply(key)['_manual_reply_attempt']
    assert retry_attempt != attempt
    store.queue_manual_reply(key, inbox.events[0], retry_turn_id=turn['id'])
    assert store.pending_manual_reply(key)['_manual_reply_attempt'] == retry_attempt
    relay.results.append({'status': 'ok', 'text': 'CODECLAW_SILENT'})
    assert worker.step() == 'replied'
    retried = store.latest_turn(key)
    assert retried['id'] != turn['id']
    assert store.queue_manual_reply(key, inbox.events[0], retry_turn_id=turn['id'])['turn_id'] == retried['id']


def test_manual_reply_waits_for_attachment_before_accepting(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': 'CODECLAW_SILENT'})
    worker, inbox, _, store, _, _, chat = build(tmp_path, relay)
    inbox.add('<msg><appmsg><type>19</type><title>合并消息</title></appmsg></msg>')
    inbox.events[0]['message_type'] = 49
    store.queue_manual_reply(chat['key'], inbox.events[0])
    state = {'status': 'loading', 'kind': 'merged_forward'}
    worker.enrich = lambda messages, *args, **kwargs: [{**m, 'attachments': state} for m in messages]
    assert worker.step() == 'loading'
    assert relay.calls == []
    assert store.pending_manual_reply(chat['key']) is not None
    path = str(tmp_path / '报告.docx')
    (tmp_path / '报告.docx').write_bytes(b'fixture original')
    state.update(status='loaded', files=[{'path': path}])
    assert worker.step() == 'replied'
    assert path in relay.calls[0]['text']
    assert store.pending_manual_reply(chat['key']) is None


def test_operator_task_instruction_reaches_model_and_requeue_reopens_anchor(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '第一轮'},
                      {'status': 'ok', 'text': '续做完成'},
                      {'status': 'ok', 'text': '第二次续做'})
    worker, inbox, _, store, sent, _, chat = build(tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('@管家 把 chemfig 项目做完', mention=True)
    assert worker.step() == 'replied'
    anchor = inbox.events[0]
    assert store.queue_manual_reply(chat['key'], anchor, instruction='补齐选项和注释', requeue=True)['turn_id'] is None
    assert store.pending_manual_reply(chat['key'])['_operator_instruction'] == '补齐选项和注释'
    assert worker.step() == 'replied'
    assert '工程交办' in relay.calls[1]['text'] and '补齐选项和注释' in relay.calls[1]['text']
    finished = store.latest_turn(chat['key'])
    assert store.queue_manual_reply(chat['key'], anchor)['turn_id'] == finished['id']
    assert worker.step() == 'idle'
    assert store.queue_manual_reply(chat['key'], anchor, instruction='再补 TikZ 样式', requeue=True)['turn_id'] is None
    assert worker.step() == 'replied'
    assert '再补 TikZ 样式' in relay.calls[2]['text']
    assert sent == ['第一轮', '续做完成', '第二次续做']


def test_pending_operator_task_accepts_newer_instruction_but_rejects_running_requeue(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': 'ok'})
    worker, inbox, _, store, _, _, chat = build(tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('@管家 任务', mention=True)
    anchor = inbox.events[0]
    store.ensure_chat(chat['key'], 0)
    store.queue_manual_reply(chat['key'], anchor, instruction='旧指令')
    attempt = store.pending_manual_reply(chat['key'])['_manual_reply_attempt']
    store.queue_manual_reply(chat['key'], anchor, instruction='新指令')
    pending = store.pending_manual_reply(chat['key'])
    assert pending['_operator_instruction'] == '新指令' and pending['_manual_reply_attempt'] != attempt
    attempt = pending['_manual_reply_attempt']
    store.queue_manual_reply(chat['key'], anchor, instruction='新指令')
    assert store.pending_manual_reply(chat['key'])['_manual_reply_attempt'] == attempt
    turn = store.begin_turn(chat['key'], session_id='s', seqs=[anchor['seq']], through_seq=0, prompt='p',
                            manual_local_id=anchor['local_id'], request_seqs=[anchor['seq']])
    with pytest.raises(ValueError, match='仍在执行'):
        store.queue_manual_reply(chat['key'], anchor, instruction='再来', requeue=True)
    store.finish_turn(turn, status='failed', error='fixture')
    assert store.queue_manual_reply(chat['key'], anchor, instruction='再来', requeue=True)['turn_id'] is None


def test_manual_file_wait_is_visible_and_bounded_then_explicit_retry_gets_new_budget(tmp_path):
    relay = FakeRelay()
    cancelled = []
    worker, inbox, clock, store, sent, _, chat = build(tmp_path, relay, attachment_wait=10, file_wait=20,
        cancel_materials=lambda messages, account, chat: cancelled.append((messages, account, chat)))
    inbox.add('<msg><appmsg><type>6</type><title>report.pdf</title></appmsg></msg>')
    inbox.events[0]['message_type'] = 49
    worker.enrich = lambda messages, *args, **kwargs: [
        {**m, 'attachments': {'status': 'loading', 'kind': 'file'}} for m in messages]
    store.queue_manual_reply(chat['key'], inbox.events[0])
    assert worker.step() == 'loading'
    assert worker.runtime_status()['phase'] == 'preparing'
    clock.now += 19
    assert worker.step() == 'loading'
    clock.now += 1
    assert worker.step() == 'failed'
    turn = store.latest_turn(chat['key'])
    assert turn['status'] == 'failed' and relay.calls == []
    assert len(cancelled) == 1 and cancelled[0][0][0]['local_id'] == 1
    assert sent == [] and '20 秒' in turn['error']
    assert worker.runtime_status() is None
    assert worker.step() == 'idle'
    store.queue_manual_reply(chat['key'], inbox.events[0], retry_turn_id=turn['id'])
    assert worker.step() == 'loading'
    assert worker.runtime_status()['elapsed_seconds'] == 0


def test_unaccepted_failure_keeps_cursor_and_retries_without_error_messages(tmp_path):
    relay = FakeRelay({'status': 'fatal', 'error': 'spawn failed'}, {'status': 'fatal', 'error': 'spawn failed'},
                      accept=False)
    worker, inbox, clock, store, sent, _, chat = build(tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('@管家 在吗', mention=True)
    assert worker.step() == 'failed' and store.cursor(chat['key']) == 0
    assert worker.step() == 'backoff'
    clock.now += 61
    assert worker.step() == 'failed'
    assert relay.calls[0]['text'] == relay.calls[1]['text']  # 未接收的消息重新带上
    assert sent == []
    assert store.latest_turn(chat['key'])['error'] == 'spawn failed'
    assert store.operational_notices(chat['key'])


def test_accepted_transport_failure_queues_one_original_task_retry(tmp_path):
    queued = []
    relay = FakeRelay({'status': 'exhausted', 'error': 'codex app-server exited:'})
    worker, inbox, clock, store, sent, _, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0),
        retry_failed=lambda key, turn: queued.append((key, turn)) or {'turn_id': None})
    inbox.add('@管家 做长任务', mention=True)
    assert worker.step() == 'failed'
    turn = store.latest_turn(chat['key'])
    assert queued == [(chat['key'], turn['id'])]
    assert worker.retry_after == clock.now + 2 and sent == []


def test_transport_retry_skips_replays_and_non_transport_errors(tmp_path):
    from types import SimpleNamespace

    queued = []
    worker, inbox, _, store, _, _, chat = build(
        tmp_path, FakeRelay(), chat=make_chat(tmp_path),
        retry_failed=lambda key, turn: queued.append(turn))
    store.ensure_chat(chat['key'], 0)
    store.queue_manual_reply(chat['key'], {'seq': 9, 'local_id': 9, '_retry_turn_id': 3})
    replay = store.begin_turn(chat['key'], session_id='s', seqs=[9], through_seq=0, prompt='p',
                              manual_local_id=9, request_seqs=[9])
    store.finish_turn(replay, status='failed', error='codex app-server exited:')
    result = SimpleNamespace(accepted=True, error='codex app-server exited:')
    assert worker._queue_transport_retry(replay, result) is False

    ordinary = store.begin_turn(chat['key'], session_id='s', seqs=[10], through_seq=10, prompt='p',
                                request_seqs=[10])
    store.finish_turn(ordinary, status='failed', error='业务校验失败')
    assert worker._queue_transport_retry(
        ordinary, SimpleNamespace(accepted=True, error='业务校验失败')) is False
    assert queued == []


def test_runtime_status_tracks_progress_for_status_command(tmp_path):
    seen = {}

    def hooks(kwargs):
        worker.clock = lambda: 2000.0
        kwargs['on_event']({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': '先看日志'}})
        kwargs['on_event']({'type': 'item.started', 'item': {'type': 'command_execution', 'command': 'ls ' + 'x' * 300}})
        kwargs['on_relay'](1, 0, 'stalled')
        worker.clock = lambda: 2000.0 + 600
        seen.update(worker.runtime_status())
    relay = FakeRelay({'status': 'ok', 'text': '好了'}, hooks=hooks)
    worker, inbox, clock, store, sent, _, chat = build(tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0))
    worker.clock = lambda: 1000.0
    assert worker.runtime_status() is None
    inbox.add('@管家 跑个大任务', mention=True)
    assert worker.step() == 'replied'
    assert seen['elapsed_seconds'] == 1600 and seen['idle_seconds'] == 600
    assert seen['relays'] == 1 and seen['max_relays'] == 3 and seen['generation'] == 0
    assert seen['latest'] == '正在运行命令 ls ' + 'x' * 57 + '…'  # 翻译成一句话，不含原始 JSON
    assert worker.runtime_status() is None
    persisted = store.latest_turn(chat['key'])  # 落盘：服务重启后 /status 仍可读
    assert persisted['latest'] == seen['latest'] and persisted['last_event_at'] == 2000.0


def test_bare_mention_extends_debounce_to_fifteen_seconds(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '好'})
    worker, inbox, clock, store, sent, _, chat = build(tmp_path, relay)
    inbox.add('@管家\u2005', mention=True, name='甲')
    assert worker.step() == 'debouncing'
    clock.now += 5
    assert worker.step() == 'debouncing'  # 只有 @：等这个人继续发问题
    inbox.add('iTerm2是做什么用的', name='甲')
    clock.now += 4.5
    assert worker.step() == 'debouncing'
    clock.now += 4.5
    assert worker.step() == 'replied'
    assert relay.calls[0]['text'].count('（@你的消息') == 1 and 'iTerm2' in relay.calls[0]['text'].split('只回答这部分')[1]


def test_retries_keep_session_and_only_send_final_answer(tmp_path):
    def hooks(kwargs):
        kwargs['on_relay'](1, 0, '502')
        kwargs['on_relay'](2, 0, '502')
        assert 'handoff' not in kwargs and 'on_handoff' not in kwargs
    relay = FakeRelay({'status': 'ok', 'text': '接着做完了'}, hooks=hooks)
    worker, inbox, clock, store, sent, sessions, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('@管家 做事', mention=True, sender=OWNER)
    assert worker.step() == 'replied'
    assert sent == ['接着做完了']
    assert sessions == []
    turn = store.latest_turn(chat['key'])
    assert turn['generation'] == 0 and turn['session_id'] == chat['session_id']
    assert relay.calls[0]['allowed_tools'] == ['WRITE']  # 所有触发者都按正常任务处理
    assert [s['kind'] for s in store.sends(turn['id'])] == ['reply']


def test_slow_turn_sends_only_summary_reply(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '长' * 400}, delay=0.3)
    worker, inbox, clock, store, sent, _, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0),
        summarize=lambda *a, **k: '都做完了')
    inbox.add('@管家 做事', mention=True)
    assert worker.step() == 'replied'
    assert sent == ['都做完了']
    turn = store.latest_turn(chat['key'])
    assert turn['summarized'] and store.previous_summary(chat['key']) == '都做完了'


def test_send_exception_is_uncertain_and_not_retried(tmp_path):
    attempts = []

    def broken(account, chat_id, text):
        attempts.append(text)
        raise OSError('gui lost')
    relay = FakeRelay({'status': 'ok', 'text': '好'})
    worker, inbox, clock, store, sent, _, chat = build(tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0),
                                                       sender=broken)
    inbox.add('@管家 在吗', mention=True)
    assert worker.step() == 'uncertain'
    turn = store.latest_turn(chat['key'])
    assert turn['status'] == 'failed' and store.sends(turn['id'])[0]['status'] == 'uncertain'
    assert worker.step() == 'uncertain' and attempts == ['好']


def test_disabled_chat_and_recover(tmp_path):
    relay = FakeRelay()
    worker, inbox, clock, store, sent, _, chat = build(tmp_path, relay, chat=make_chat(tmp_path, enabled=False))
    inbox.add('@管家 在吗', mention=True)
    assert worker.step() == 'disabled' and relay.calls == []
    store.ensure_chat(chat['key'], 0)
    turn = store.begin_turn(chat['key'], session_id='s', seqs=[1], through_seq=1, prompt='p')
    store.begin_send(chat['key'], 'x', kind='reply', turn_id=turn)
    assert store.recover() == {'turns': 1, 'sends': 1}
    stop = threading.Event()
    stop.set()
    worker.stop_event = stop
    worker.run()  # 已停止时立即返回


def test_tell_summary_prefix_quotes_summary_without_suffix(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '长' * 400}, {'status': 'ok', 'text': '好'})
    worker, inbox, clock, store, sent, _, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0), summarize=lambda *a, **k: '都做完了')
    inbox.add('@管家 做事', mention=True)
    assert worker.step() == 'replied'
    inbox.add('@管家 继续', mention=True)
    assert worker.step() == 'replied'
    assert '工程将上一轮候选压缩后发送，实际内容：都做完了' in relay.calls[1]['text']


def test_cx_first_turn_writes_codex_session_id_back(tmp_path):
    codex_id = '01a185aa-a9cd-7362-b2f0-d250229883bd'
    relay = FakeRelay({'status': 'ok', 'text': '好', 'session_id': codex_id})
    worker, inbox, clock, store, sent, sessions, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0, agent='cx'))
    inbox.add('@管家 在吗', mention=True)
    assert worker.step() == 'replied'
    assert sessions == [(chat['key'], chat['session_id'], codex_id)]  # 写回 direct.json
    # 输入未被接收时不写回
    relay2 = FakeRelay({'status': 'fatal', 'error': 'spawn', 'session_id': 'other'}, accept=False)
    worker2, inbox2, _, _, _, sessions2, _ = build(tmp_path / 'b', relay2, chat=make_chat(tmp_path, debounce_seconds=0))
    inbox2.add('@管家 在吗', mention=True)
    assert worker2.step() == 'failed' and sessions2 == []


def test_provider_mismatch_rotates_session_and_retries_with_new_session(tmp_path):
    chat = make_chat(tmp_path, debounce_seconds=0, agent='cx')
    original = chat['session_id']
    error = ("Codex thread/resume: {'code': -32600, 'data': {'type': 'modelProviderMismatch', "
             "'modelProvider': 'openai', 'currentModelProvider': 'codeyun_ds_x'}}")
    relay = FakeRelay({'status': 'fatal', 'error': error, 'accepted': False},
                      {'status': 'ok', 'text': '已经恢复', 'accepted': True})
    worker, inbox, clock, store, sent, sessions, _ = build(tmp_path, relay, chat=chat)
    worker.read_turn_inputs = lambda key, turn_id: [
        e for e in inbox.events if e['seq'] in store.turn(turn_id)['seqs']]
    inbox.add('@管家 看下12月报名表', mention=True)
    assert worker.step() == 'failed'
    assert len(sessions) == 1
    _, old, new = sessions[0]
    assert old == original and new != old and new == chat['session_id']
    clock.now += 5
    assert worker.step() == 'replied'
    assert relay.calls[-1]['session_id'] == new
    assert sent == ['已经恢复']


def test_worker_picks_relay_by_agent(tmp_path):
    cc, cx = FakeRelay({'status': 'ok', 'text': 'cc'}), FakeRelay({'status': 'ok', 'text': 'cx'})
    worker, inbox, _, _, sent, _, _ = build(tmp_path, {'cc': cc, 'cx': cx},
                                            chat=make_chat(tmp_path, debounce_seconds=0, agent='cx'))
    inbox.add('@管家 在吗', mention=True)
    assert worker.step() == 'replied' and sent == ['cx'] and cc.calls == [] and len(cx.calls) == 1


def test_self_request_executes_once_and_normal_own_reply_does_not_trigger(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '已检查'})
    worker, inbox, _, store, sent, _, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0,
                                       trigger_mode='mention', trigger_manual=True))
    inbox.add('@self 看下上面的文件', sender=BOT)
    assert worker.step() == 'replied'
    assert store.cursor(chat['key']) == 1
    inbox.add('已检查', sender=BOT)
    assert worker.step() == 'idle'
    assert len(relay.calls) == 1 and sent == ['已检查']


def test_self_request_waits_for_preceding_own_attachment(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '已读'})
    worker, inbox, _, _, _, _, _ = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0, trigger_mode='mention'))
    inbox.add('<msg><appmsg><type>6</type><title>报告.docx</title></appmsg></msg>', sender=BOT)
    inbox.events[0]['message_type'] = 49
    assert worker.step() == 'idle'  # 自身附件单独不触发
    inbox.add('@self 读取上面的文件', sender=BOT)
    state = {'status': 'loading', 'kind': 'file'}
    worker.enrich = lambda messages, *args, **kwargs: [
        {**m, 'attachments': state} if m['seq'] == 1 else m for m in messages]
    assert worker.step() == 'loading' and relay.calls == []
    path = str(tmp_path / '报告.docx')
    (tmp_path / '报告.docx').write_bytes(b'fixture original')
    state.update(status='loaded', files=[{'path': path}])
    assert worker.step() == 'replied'
    assert path in relay.calls[0]['text']


def test_codex_retry_and_failure_stay_in_diagnostics(tmp_path):
    def hooks(kwargs):
        kwargs['on_relay'](1, 0, '502')
    cc = FakeRelay()
    cx = FakeRelay({'status': 'fatal', 'error': '502'}, hooks=hooks)
    worker, inbox, _, _, sent, _, _ = build(
        tmp_path, {'cc': cc, 'cx': cx},
        chat=make_chat(tmp_path, debounce_seconds=0, agent='cx'))
    inbox.add('@管家 在吗', mention=True)
    assert worker.step() == 'failed'
    assert cc.calls == [] and len(cx.calls) == 1
    assert 'handoff' not in cx.calls[0]
    assert 'on_handoff' not in cx.calls[0]
    assert sent == []


def test_legacy_summary_with_old_suffix_is_quoted_without_it(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '好'})
    worker, inbox, _, store, _, _, chat = build(tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0))
    store.ensure_chat(chat['key'], 0)
    turn = store.begin_turn(chat['key'], session_id='s', seqs=[], through_seq=0 + 1, prompt='p')
    store.finish_turn(turn, status='replied', raw_text='长', sent_text='都做完了（摘要，发 /full 看全文）', summarized=True)
    inbox.add('x')  # 占 seq=1（已在旧轮次之前）
    inbox.add('@管家 继续', mention=True)
    store.accept_turn(turn)
    assert worker.step() == 'replied'
    assert '工程将上一轮候选压缩后发送，实际内容：都做完了' in relay.calls[0]['text']


def test_message_recalled_during_debounce_is_never_submitted(tmp_path):
    from functools import partial
    from backend.core.messaging.wechat_agent_store import AgentStore
    from backend.core.messaging.wechat_direct.store import read_inbox
    events = AgentStore(tmp_path / 'events.sqlite')

    def say(local_id, text, **extra):
        event = {'message_id': f'{GROUP}:{local_id}', 'chat_id': GROUP, 'local_id': local_id, 'sender_id': MEMBER,
                 'sender_name': '影蕴', 'timestamp': time.time(), 'text': MEMBER + ':' + chr(10) + text,
                 'source': '<msgsource><membercount>8</membercount></msgsource>', 'mentions': [BOT],
                 'message_type': 1, **extra}
        events.ingest(BOT, {'events': [event], 'cursor': {'n': local_id}})

    relay = FakeRelay({'status': 'ok', 'text': '查好了'})
    worker, _, clock, store, sent, _, chat = build(tmp_path, relay)
    worker.read_events = partial(read_inbox, events.path)
    assert worker.step() == 'idle'
    say(1, '@管家 查考勤')
    assert worker.step() == 'debouncing'
    say(1, '<sysmsg type="revokemsg"><revokemsg><content>"影蕴" 撤回了一条消息</content></revokemsg></sysmsg>',
        sender_id='', message_type=10000)  # 撤回通知：与原消息同一消息 id
    clock.now += 4
    assert worker.step() == 'idle' and relay.calls == [] and sent == []
    say(2, '@管家 换个问题')
    assert worker.step() == 'debouncing'
    clock.now += 4
    assert worker.step() == 'replied' and '查考勤' not in relay.calls[0]['text']
    assert '换个问题' in relay.calls[0]['text']


def test_qwen_rewrite_applies_to_short_replies_and_can_be_turned_off(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '**查好了**'}, {'status': 'ok', 'text': '**查好了**'})
    worker, inbox, clock, store, sent, _, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0), rewrite=lambda *a, **k: '查好啦')
    inbox.add('@管家 查考勤', mention=True)
    assert worker.step() == 'replied' and sent == ['查好啦']
    assert store.latest_turn(chat['key'])['summarized'] is False  # 改写不是摘要，下一轮不提示
    chat['qwen_rewrite'] = False
    inbox.add('@管家 再查', mention=True)
    assert worker.step() == 'replied' and sent[-1] == '查好了'


def test_initialized_codex_thread_resumes_when_local_record_unavailable(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '继续原会话'})
    relay.session_exists = lambda *args: False
    worker, inbox, _, store, _, sessions, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0, agent='cx'))
    store.ensure_chat(chat['key'], 0)
    old = store.begin_turn(chat['key'], session_id=chat['session_id'], seqs=[1], through_seq=1, prompt='old')
    store.accept_turn(old, model_accepted=True)
    store.finish_turn(old, status='replied', raw_text='old')
    inbox.add('old')
    inbox.add('@管家 继续', mention=True)
    assert worker.step() == 'replied'
    assert relay.calls[0]['resume'] is True
    assert relay.calls[0]['session_id'] == chat['session_id'] and not sessions


def test_task_reply_context_recovers_consumed_attachment_inputs(tmp_path, monkeypatch):
    from backend.core.messaging.wechat_direct import store as store_module
    from backend.core.messaging.wechat_direct import config
    chat = make_chat(tmp_path)
    store = DirectStore(tmp_path / 'direct.sqlite')
    store.ensure_chat(chat['key'], 0)
    turn = store.begin_turn(chat['key'], session_id='s', seqs=[10, 11], through_seq=11, prompt='file question')
    store.accept_turn(turn)
    store.finish_turn(turn, status='replied', sent_text='实际送达的回复')
    inputs = [{'seq': 10, 'local_id': 5, 'message_type': 49}, {'seq': 11, 'local_id': 6, 'message_type': 1}]
    monkeypatch.setattr(config, 'load_config', lambda: {'chats': [chat]})
    monkeypatch.setattr(store_module, 'read_inbox', lambda *args, **kwargs: (inputs, set()))
    assert store.reply_inputs(chat['key'], '实际送达的回复', events_path=tmp_path / 'events') == inputs
    assert store.reply_inputs(chat['key'], '别的回复', events_path=tmp_path / 'events') == []


def test_missing_file_in_live_supplement_never_reaches_model(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '尚未发出的候选'})
    worker, inbox, _, store, sent, _, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('@管家 开始', mention=True)
    def supplement():
        inbox.add('<msg><appmsg><type>6</type><title>source.html</title></appmsg></msg>')
        inbox.events[-1]['message_type'] = 49
    relay.during = supplement
    assert worker.step() == 'failed'
    assert len(relay.calls) == 1 and 'source.html' not in relay.calls[0]['text']
    assert sent == []
    turn = store.latest_turn(chat['key'])
    assert turn['seqs'] == [1, 2] and turn['error'] == '附件材料尚未完成加载'
    assert store.sends(turn['id']) == []
    assert worker.step() == 'idle'


def test_codex_continuation_keeps_bounded_instructions(tmp_path):
    from backend.core.agents.session_relay import SessionRelay, TurnResult

    class Runner:
        agent = 'cx'
        calls = []

        def run_turn(self, **kwargs):
            self.calls.append(kwargs)
            kwargs['on_accepted']()
            if len(self.calls) == 1:
                return TurnResult('retryable', error='timeout', session_id=kwargs['session_id'], accepted=True)
            return TurnResult('ok', '做好了', session_id=kwargs['session_id'])

    runner = Runner()
    relay = SessionRelay(runner, root=tmp_path, retry_delay=0)
    relay.session_exists = lambda *args: False
    w, inbox, _, _, sent, _, _ = build(tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0))
    inbox.add('@管家 制作文件', mention=True)
    assert w.step() == 'replied' and sent == ['做好了']
    assert len(runner.calls) == 2 and '@管家 制作文件' in runner.calls[0]['text']
    assert '只回答本轮用户的最新问题' in runner.calls[1]['text']


def test_short_turn_sends_only_final_answer(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '查好了。'})
    clock = Clock()
    worker, inbox, _, _, sent, _, _ = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0), clock=clock)

    def during():
        clock.now += direct_worker.PROGRESS_NOTICE_SECONDS - 5
        time.sleep(0.8)  # 让 watch 线程跑一轮

    relay.during = during
    worker.step()
    inbox.add('@管家 查一下', mention=True)
    assert worker.step() == 'replied'
    assert sent == ['查好了。']


def test_long_silent_turn_sends_one_progress_notice_before_answer(tmp_path):
    relay = FakeRelay({'status': 'ok', 'text': '查好了。'})
    clock = Clock()
    worker, inbox, _, _, sent, _, _ = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0), clock=clock)

    def during():
        clock.now += direct_worker.PROGRESS_NOTICE_SECONDS + 5
        time.sleep(0.8)
        clock.now += direct_worker.PROGRESS_NOTICE_SECONDS + 5
        time.sleep(0.8)  # 再跑一轮，确认同一轮不会重复回报

    relay.during = during
    worker.step()
    inbox.add('@管家 查一下', mention=True)
    assert worker.step() == 'replied'
    assert sent == ['还在处理中，稍等。', '查好了。']


def test_long_turn_progress_notice_reflects_current_stage(tmp_path):
    def hooks(kwargs):
        kwargs['on_event']({'type': 'item.started', 'item': {'type': 'web_search'}})

    relay = FakeRelay({'status': 'ok', 'text': '查到了。'}, hooks=hooks)
    clock = Clock()
    worker, inbox, _, _, sent, _, _ = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0), clock=clock)

    def during():
        clock.now += direct_worker.PROGRESS_NOTICE_SECONDS + 5
        time.sleep(0.8)

    relay.during = during
    worker.step()
    inbox.add('@管家 查一下', mention=True)
    assert worker.step() == 'replied'
    assert sent == ['正在查资料，稍等。', '查到了。']


def test_long_silent_failed_turn_closes_progress_notice(tmp_path):
    relay = FakeRelay({'status': 'failed', 'text': '', 'error': 'model exploded'})
    clock = Clock()
    worker, inbox, _, _, sent, _, _ = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0), clock=clock)

    def during():
        clock.now += direct_worker.PROGRESS_NOTICE_SECONDS + 5
        time.sleep(0.8)

    relay.during = during
    worker.step()
    inbox.add('@管家 查一下', mention=True)
    assert worker.step() == 'failed'
    assert sent == ['还在处理中，稍等。', '这条没处理成功，麻烦再发一次。']


def test_short_failed_turn_stays_silent_without_progress_notice(tmp_path):
    relay = FakeRelay({'status': 'failed', 'text': '', 'error': 'model exploded'})
    clock = Clock()
    worker, inbox, _, _, sent, _, _ = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0), clock=clock)

    def during():
        clock.now += direct_worker.PROGRESS_NOTICE_SECONDS - 5
        time.sleep(0.8)

    relay.during = during
    worker.step()
    inbox.add('@管家 查一下', mention=True)
    assert worker.step() == 'failed'
    assert sent == []


def test_idle_chat_advances_continuous_goal_and_stops_on_done(tmp_path):
    clock = Clock()
    relay = FakeRelay(
        {'status': 'ok', 'text': '开始处理。'},
        {'status': 'ok', 'text': '第一项已修\nCODECLAW_GOAL_CONTINUE: 继续第二项'},
        {'status': 'ok', 'text': '第二项也修完\nCODECLAW_GOAL_DONE'},
    )
    worker, inbox, _, store, sent, _, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0), clock=clock)
    inbox.add('@管家 开始持续任务', mention=True)
    assert worker.step() == 'replied'
    assert store.goal(chat['key']) is None

    anchor = inbox.events[-1]
    store.set_goal(chat['key'], objective='修复剩余问题', next_instruction='修第一项',
                   max_rounds=3, interval_seconds=10,
                   anchor_local_id=anchor['local_id'], anchor_seq=anchor['seq'])
    clock.now += 11
    assert worker.step() == 'replied'
    assert '持续目标（第 1/3 轮）' in relay.calls[-1]['text']
    goal = store.goal(chat['key'])
    assert goal['rounds'] == 1 and goal['next_instruction'] == '继续第二项'
    assert goal['last_turn_id'] == store.latest_turn(chat['key'])['id']

    clock.now += 11
    assert worker.step() == 'replied'
    goal = store.goal(chat['key'])
    assert goal['status'] == 'done' and goal['rounds'] == 2
    assert sent[-1] == '第二项也修完'

    clock.now += 11
    assert worker.step() == 'idle'


def test_goal_round_limit_stops_without_extra_model_call(tmp_path):
    clock = Clock()
    relay = FakeRelay({'status': 'ok', 'text': '开始处理。'}, {'status': 'ok', 'text': '做了一轮'})
    worker, inbox, _, store, _, _, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0), clock=clock)
    inbox.add('@管家 开始', mention=True)
    assert worker.step() == 'replied'
    anchor = inbox.events[-1]
    store.set_goal(chat['key'], objective='有限目标', next_instruction='一项', max_rounds=1,
                   interval_seconds=10, anchor_local_id=anchor['local_id'], anchor_seq=anchor['seq'])
    clock.now += 11
    assert worker.step() == 'replied'
    assert store.goal(chat['key'])['rounds'] == 1
    clock.now += 11
    assert worker.step() == 'idle'
    assert store.goal(chat['key'])['status'] == 'stopped'
    assert len(relay.calls) == 2


def test_goal_round_does_not_send_user_ack_notice(tmp_path):
    clock = Clock()
    relay = FakeRelay(
        {'status': 'ok', 'text': '开始处理。'},
        {'status': 'ok', 'text': '本轮实际进展\nCODECLAW_GOAL_CONTINUE: 下一项'},
    )
    worker, inbox, _, store, sent, _, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0), clock=clock)
    inbox.add('@管家 开始持续任务', mention=True)
    assert worker.step() == 'replied'
    sent.clear()

    def during():
        clock.now += direct_worker.PROGRESS_NOTICE_SECONDS + 5
        time.sleep(0.8)

    relay.during = during
    anchor = inbox.events[-1]
    store.set_goal(chat['key'], objective='持续修复', next_instruction='修一项',
                   max_rounds=2, interval_seconds=10,
                   anchor_local_id=anchor['local_id'], anchor_seq=anchor['seq'])
    clock.now += 11
    assert worker.step() == 'replied'
    assert sent == ['本轮实际进展']
    assert 'CODECLAW_GOAL_CONTINUE' not in sent[0]


def test_goal_round_wall_cut_keeps_background_flow(tmp_path):
    clock = Clock()
    relay = FakeRelay(
        {'status': 'ok', 'text': '开始处理。'},
        {'status': 'ok', 'text': '迟迟不出的结果'},
    )
    worker, inbox, _, store, sent, _, chat = build(
        tmp_path, relay, chat=make_chat(tmp_path, debounce_seconds=0), clock=clock,
        turn_wall=0.2, monotonic=time.monotonic)
    inbox.add('@管家 开始持续任务', mention=True)
    assert worker.step() == 'replied'
    sent.clear()

    relay.during = lambda: time.sleep(0.9)
    anchor = inbox.events[-1]
    store.set_goal(chat['key'], objective='持续修复', next_instruction='修一项',
                   max_rounds=2, interval_seconds=10,
                   anchor_local_id=anchor['local_id'], anchor_seq=anchor['seq'])
    clock.now += 11
    assert worker.step() == 'interrupted'
    assert sent == ['持续研发本轮运行了 1 分钟，达到单轮上限；当前现场已保留，系统会自动进入下一轮继续。']
    assert '要继续就说' not in sent[0]
