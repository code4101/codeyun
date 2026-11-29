import threading
import time
import uuid

import pytest

from backend.core.agents.session_relay import RelayResult
from backend.core.messaging import wechat_agent
from backend.core.messaging.wechat_agent_store import AgentStore
from backend.core.messaging.wechat_commands import command_matcher, process_commands
from backend.core.messaging.wechat_direct import commands as direct_commands
from backend.core.messaging.wechat_direct import config as direct_config
from backend.core.messaging.wechat_direct import runtime as direct_runtime
from backend.core.messaging.wechat_direct.store import DirectStore
from backend.tests.test_wechat_direct_worker import summary_only

BOT = 'wxid_gxgjjgft1oj722'
OWNER = 'wxid_m1cd4f5aahut22'
MEMBER = 'wxid_p8itfr16szz321'
GROUP = '44812733824@chatroom'
OTHER_GROUP = '51653518650@chatroom'


class FakeRelay:
    max_relays = 3

    def __init__(self, text='答复'):
        self.text, self.calls = text, []

    def run(self, **kwargs):
        self.calls.append(kwargs)
        return RelayResult('ok', self.text, accepted=True)


class FakeSource:
    def list_chats(self, limit, offset):
        return [{'username': GROUP, 'name': '未来社区'}, {'username': OTHER_GROUP, 'name': '测试群'},
                {'username': OWNER, 'name': '代号4101'}]


class FakeService:
    def __init__(self, tmp_path):
        self.store = AgentStore(tmp_path / 'events.sqlite')
        self.config = {'accounts': [BOT], 'hooks': []}
        self.sent = []
        self.sender = lambda chat, text, sender_account_id: self.sent.append((chat, text)) or {'ok': True}
        self.stop_event = threading.Event()
        self.workers = []
        self.content = type('C', (), {'enrich': staticmethod(lambda m, a, c, private: m)})()
        self.direct = None
        self.seq = 0

    def source(self, account):
        return FakeSource()

    def say(self, text, *, sender=MEMBER, chat=GROUP, mention=False):
        self.seq += 1
        body = f'{sender}:\n{text}' if chat.endswith('@chatroom') else text
        event = {'message_id': f'{chat}:{self.seq}', 'chat_id': chat, 'local_id': self.seq, 'sender_id': sender,
                 'sender_name': 'x', 'timestamp': time.time(), 'text': body, 'source': '<msgsource/>',
                 'mentions': [BOT] if mention else [], 'message_type': 1}
        self.store.ingest(BOT, {'events': [event], 'cursor': {}}, command_matcher(BOT, self.config))
        process_commands(self, BOT)
        return self.sent[-1][1] if self.sent else None


def direct_chat(tmp_path, **values):
    return {'key': 'direct-44812733824', 'account_id': BOT, 'chat_id': GROUP, 'kind': 'group', 'title': '未来社区',
            'bot_name': '管家', 'role': '', 'aliases': [], 'cwd': str(tmp_path), 'session_id': str(uuid.uuid4()),
            'writers': [OWNER], 'summary_limit': 300, 'tell_summary': True, 'debounce_seconds': 4,
            'enabled': True, **values}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(wechat_agent, 'agent_root', lambda: tmp_path)
    service = FakeService(tmp_path)
    relay = FakeRelay()
    service.direct = direct_runtime.DirectRuntime(service, store=DirectStore(tmp_path / 'direct.sqlite'), relay=relay,
                                                  summarize=summary_only(lambda *a, **k: '摘要'), start_threads=False,
                                                  wake_judge=lambda *a, **k: '否')
    service.direct.attachment_options = {'verify': lambda chat, item, since: None, 'wait': lambda stop, seconds: False}
    return service, relay, tmp_path


def wait_for(predicate, seconds=3):
    deadline = time.time() + seconds
    while time.time() < deadline and not predicate():
        time.sleep(0.02)
    return predicate()


def test_command_routing_does_not_use_ai_trigger_mode(env):
    service, _, tmp = env
    direct_config.save_config({'chats': [direct_chat(tmp, trigger_mode='mention', trigger_manual=True)], 'model': None},
                              legacy_config={'hooks': []})
    match = command_matcher(BOT, service.config)
    event = lambda text, chat=GROUP, mentions=(): {'chat_id': chat, 'sender_id': MEMBER, 'message_type': 1,
                                                    'text': f'{MEMBER}:\n{text}', 'mentions': list(mentions)}
    assert match(event('/status'))['action'] == 'status'
    assert match(event('@管家 /status', mentions=[BOT]))['action'] == 'status'
    assert match(event('@管家 /status', mentions=[MEMBER])) is None  # 原生 ID 优先
    assert match(event('@别人 /status')) is None
    assert match(event('@管家 /btw 这是什么', mentions=[BOT]))['action'] == 'btw'
    pair = {**event('/status'), 'source': '<msgsource><membercount>2</membercount></msgsource>'}
    assert match(pair)['action'] == 'status'  # 两人群与对话流一致，免 @
    assert match(event('/new', chat=OTHER_GROUP)) is None  # 非直连聊天：/new 不是旧命令，照旧
    assert match(event('/status', chat=OTHER_GROUP))['action'] == 'status'  # 旧行为不变


def test_unaddressed_command_reaches_both_bots_but_native_mention_selects_one(tmp_path):
    other = 'wxid_otherbot'
    first = direct_chat(tmp_path, trigger_mode='mention')
    second = direct_chat(tmp_path, account_id=other, bot_name='助手', trigger_mode='all')
    matchers = [direct_commands.direct_matcher(a, {'chats': [first, second]}) for a in (BOT, other)]
    event = {'chat_id': GROUP, 'sender_id': MEMBER, 'message_type': 1, 'text': '/status'}
    assert [m(event)['name'] for m in matchers] == ['status', 'status']
    target = {**event, 'text': '@助手 /status', 'mentions': [other]}
    assert matchers[0](target) is None and matchers[1](target)['name'] == 'status'


def test_status_help_new_and_permissions(env):
    service, relay, tmp = env
    chat = direct_chat(tmp)
    direct_config.save_config({'chats': [chat], 'model': None}, legacy_config={'hooks': []})
    service.direct.sync()
    reply = service.say('/status')
    assert reply.split('\n') == ['直连机器人：未来社区（已启用）', '智能体：cx', f'工作目录：{tmp}', '未唤醒（@ 唤醒）',
                                 '状态：空闲，还没有回复过']
    assert chat['session_id'][:8] not in reply and '职责' not in reply and '续流' not in reply
    assert not relay.calls
    assert '直连机器人命令' in service.say('@管家 /help', mention=True)
    count = len(service.sent)
    service.say('@管家 /new', mention=True)  # 成员不能 /new，静默
    assert len(service.sent) == count and direct_config.find_chat(BOT, GROUP)['session_id'] == chat['session_id']
    assert '已换新会话' in service.say('@管家 /new', sender=OWNER, mention=True)
    assert direct_config.find_chat(BOT, GROUP)['session_id'] != chat['session_id']
    assert service.say('@管家 /bot off', sender=OWNER, mention=True).startswith('已关闭')
    assert direct_config.find_chat(BOT, GROUP)['enabled'] is False
    assert service.say('@管家 /bot name 小管', sender=OWNER, mention=True) == '称呼已设为 小管'
    assert '目录不存在' in service.say('@小管 /bot cwd Z:/nope', sender=OWNER, mention=True)
    assert '称呼：小管' in service.say('@小管 /bot', sender=OWNER, mention=True)


def test_retry_command_is_owner_only_and_validates_task_id(env, monkeypatch):
    service, _, tmp = env
    direct_config.save_config({'chats': [direct_chat(tmp)], 'model': None}, legacy_config={'hooks': []})
    service.direct.sync()
    calls = []
    monkeypatch.setattr(service.direct, 'retry_turn', lambda chat, turn_id: calls.append(turn_id) or '已排队')
    service.say('@管家 /retry', mention=True)
    assert calls == [] and service.sent == []
    assert service.say('@管家 /retry', sender=OWNER, mention=True) == '已排队'
    assert service.say('@管家 /retry 123', sender=OWNER, mention=True) == '已排队'
    for invalid in ['0', '-1', 'abc', '1 2', '9223372036854775808', '9' * 5000]:
        assert '用法' in service.say('@管家 /retry ' + invalid, sender=OWNER, mention=True)
    assert calls == [None, 123]


def test_full_sends_previous_raw_reply_split_at_800(env):
    service, _, tmp = env
    chat = direct_chat(tmp)
    direct_config.save_config({'chats': [chat], 'model': None}, legacy_config={'hooks': []})
    store = service.direct.store
    store.ensure_chat(chat['key'], 0)
    turn = store.begin_turn(chat['key'], session_id='s', seqs=[1], through_seq=1, prompt='p')
    store.finish_turn(turn, status='replied', raw_text='长文。' * 400, sent_text='摘要', summarized=True)
    service.say('@管家 /full', mention=True)
    parts = [text for _, text in service.sent]
    assert len(parts) == 2 and ''.join(parts).replace('\n', '') == '长文。' * 400


def test_bot_direct_registration_requires_mention_owner_and_no_legacy_hook(env, monkeypatch):
    service, relay, tmp = env
    monkeypatch.setattr(wechat_agent, 'ROOT_DIR', tmp)
    assert service.say('/bot direct', sender=OWNER, chat=OTHER_GROUP) is None  # 未 @：静默
    assert service.say('@管家 /bot direct', sender=MEMBER, chat=OTHER_GROUP, mention=True) is None  # 非主人
    reply = service.say('@管家 /bot direct', sender=OWNER, chat=OTHER_GROUP, mention=True)
    assert reply.startswith('已登记为直连机器人（称呼：管家')
    chat = direct_config.find_chat(BOT, OTHER_GROUP)
    assert chat['title'] == '测试群' and chat['kind'] == 'group' and chat['cwd'] == str(tmp)
    assert chat['key'] in service.direct.workers
    assert service.direct.store.cursor(chat['key']) == service.seq  # 不补历史
    with pytest.raises(ValueError, match='已退役'):  # 反向冲突：旧 hook 不能再建
        wechat_agent.save_config({'accounts': [BOT], 'hooks': [
            {'key': 'x', 'account_id': BOT, 'chat_id': OTHER_GROUP, 'domain': 'attendance'}]})
    # 私聊登记：title 用对方备注；/bot direct 带职责说明时异步生成预设
    reply = service.say('/bot direct 负责考勤', sender=OWNER, chat=OWNER)
    assert wait_for(lambda: any('职责预设已更新' in t for _, t in service.sent))
    private = direct_config.find_chat(BOT, OWNER)
    assert private['title'] == '代号4101' and private['kind'] == 'private' and private['role'] == '答复'
    assert relay.calls[-1]['allowed_tools'] == ['Read', 'Grep', 'Glob', 'WebSearch', 'WebFetch']
    assert '负责考勤' in relay.calls[-1]['text'] and relay.calls[-1]['resume'] is False


def test_bot_direct_rejects_chat_with_legacy_hook(env, monkeypatch):
    service, _, tmp = env
    monkeypatch.setattr(wechat_agent, 'load_config', lambda: {'hooks': [{'account_id': BOT, 'chat_id': OTHER_GROUP}]})
    assert '命令执行失败' in service.say('@管家 /bot direct', sender=OWNER, chat=OTHER_GROUP, mention=True)
    assert direct_config.find_chat(BOT, OTHER_GROUP) is None


def test_btw_forks_read_only_never_enters_main_and_is_serial(env, monkeypatch):
    service, relay, tmp = env
    chat = direct_chat(tmp)
    direct_config.save_config({'chats': [chat], 'model': None}, legacy_config={'hooks': []})
    monkeypatch.setattr(relay, 'session_exists', lambda *a: True, raising=False)
    service.say('@管家 /btw 这个文件是做什么的', mention=True)
    assert wait_for(lambda: service.sent)
    call = relay.calls[0]
    assert call['fork'] is True and call['resume'] is True and 'handoff' not in call
    assert call['session_id'] == chat['session_id'] and call['allowed_tools'] == ['Read', 'Grep', 'Glob']
    assert call['idle_timeout'] == 180 and call['text'] == '这个文件是做什么的'
    assert service.sent[-1][1] == '（插话）答复'
    assert direct_config.find_chat(BOT, GROUP)['session_id'] == chat['session_id']  # 不回写主线
    records = service.direct.store.btw_records(chat['key'])
    assert records[0]['question'] == '这个文件是做什么的' and records[0]['raw_text'] == '答复'
    events, commands = direct_runtime.read_inbox(service.store.path, BOT, GROUP, 0)
    assert {e['seq'] for e in events} == commands  # /btw 在排除表里，主线读不到
    assert service.direct.store.last_replied_turn(chat['key']) is None  # /full 不读插话


def test_start_runtime_only_with_enabled_chats_and_shares_stop_event(env, monkeypatch):
    service, _, tmp = env
    assert direct_runtime.start_direct_runtime(service) is None
    direct_config.save_config({'chats': [direct_chat(tmp)], 'model': None}, legacy_config={'hooks': []})
    created = []
    monkeypatch.setattr(direct_runtime, 'DirectRuntime',
                        lambda svc: created.append(svc) or type('R', (), {'sync': lambda self: None})())
    assert direct_runtime.start_direct_runtime(service) is not None and created == [service]
    service.direct.sync()
    worker = service.direct.workers['direct-44812733824']
    assert worker.stop_event is service.stop_event and service.workers == []  # start_threads=False


def test_registered_chat_downloads_recent_image_only_after_mention(env, monkeypatch):
    from backend.core.messaging.wechat_content import MessageContentResolver

    service, relay, tmp = env
    chat = direct_chat(tmp, trigger_mode='mention', trigger_manual=True, debounce_seconds=0)
    direct_config.save_config({'chats': [chat], 'model': None}, legacy_config={'hooks': []})
    began, release = threading.Event(), threading.Event()
    material = tmp / 'received.png'
    material.write_bytes(b'fixture')

    def download(*_):
        began.set()
        assert release.wait(3)
        return {'status': 'loaded', 'files': [{'path': str(material), 'kind': 'image'}]}

    with monkeypatch.context() as m:
        content = MessageContentResolver(attachment_reader=download)
        m.setattr(service.direct, 'content', content)
        try:
            service.direct.sync()
            worker = service.direct.workers[chat['key']]
            assert worker.step() == 'idle'
            event = {'message_id': f'{GROUP}:17', 'chat_id': GROUP, 'local_id': 17, 'sender_id': MEMBER,
                     'timestamp': time.time(), 'text': '', 'mentions': [], 'message_type': 3}
            service.store.ingest(BOT, {'events': [event], 'cursor': {}})
            assert worker.step() == 'idle'
            assert content.attachment_jobs == {} and relay.calls == []

            service.say('@管家 看前一张图', mention=True)
            assert worker.step() == 'loading'
            assert began.wait(3)
            assert set(content.attachment_jobs) == {(BOT, GROUP, 17)} and relay.calls == []
            release.set()
            assert wait_for(lambda: not any(not job[0].done() for job in content.attachment_jobs.values()))
            assert worker.step() == 'replied'
            assert relay.calls[0]['images'] == [str(material)]
        finally:
            release.set()
            content.close()


def test_bot_agent_switch_owner_only_respects_recipient_and_changes_session(env):
    service, _, tmp = env
    chat = direct_chat(tmp)
    direct_config.save_config({'chats': [chat], 'model': None}, legacy_config={'hooks': []})
    service.direct.sync()
    count = len(service.sent)
    service.say('@管家 /bot agent cx', mention=True)  # 成员：静默
    service.say('@别人 /bot agent dot', sender=OWNER)  # 只执行发给本机器人的指令
    assert len(service.sent) == count and direct_config.find_chat(BOT, GROUP)['agent'] == 'cx'
    assert service.say('@管家 /bot agent gpt', sender=OWNER, mention=True).startswith('用法：/bot agent cx')
    assert service.say('@管家 /bot agent', sender=OWNER, mention=True).startswith('用法：')
    assert service.say('@管家 /bot agent cx', sender=OWNER, mention=True) == '已经是 cx'
    assert service.say('/bot agent dot', sender=OWNER) == '已切换到 dot，从下一条消息起用新会话'
    switched = direct_config.find_chat(BOT, GROUP)
    assert switched['agent'] == 'dot' and switched['session_id'] != chat['session_id']  # 会话清空
    assert '智能体：dot' in service.say('@管家 /status', mention=True)
    assert '智能体：dot' in service.say('@管家 /bot', sender=OWNER, mention=True)


def test_bot_agent_refuses_while_a_turn_is_running(env):
    service, _, tmp = env
    chat = direct_chat(tmp)
    direct_config.save_config({'chats': [chat], 'model': None}, legacy_config={'hooks': []})
    service.direct.sync()
    service.direct.workers[chat['key']].runtime = {'turn_id': 1}  # 模拟执行中
    assert '等它结束后再切换' in service.say('@管家 /bot agent dot', sender=OWNER, mention=True)
    assert direct_config.find_chat(BOT, GROUP)['agent'] == 'cx'  # 不打断、不切换


def test_bot_direct_accepts_agent(env, monkeypatch):
    service, _, tmp = env
    monkeypatch.setattr(wechat_agent, 'ROOT_DIR', tmp)
    reply = service.say('@管家 /bot direct cx', sender=OWNER, chat=OTHER_GROUP, mention=True)
    assert reply == '已登记为直连机器人（称呼：管家，智能体：cx）'
    assert direct_config.find_chat(BOT, OTHER_GROUP)['agent'] == 'cx'
    assert direct_commands.split_agent('负责考勤') == ('cx', '负责考勤')
    assert direct_commands.split_agent('CX 负责考勤') == ('cx', '负责考勤')


def test_btw_long_reply_has_prefix_but_no_trailing_note(env, monkeypatch):
    service, relay, tmp = env
    relay.text = '很长的插话回答。' * 80
    direct_config.save_config({'chats': [direct_chat(tmp)], 'model': None}, legacy_config={'hooks': []})
    service.say('@管家 /btw 说说看', mention=True)
    assert wait_for(lambda: service.sent)
    assert service.sent[-1][1] == '（插话）摘要'  # summarize 替身返回「摘要」，末尾无附注


def test_config_agent_field_defaults_to_cc_and_rejects_others(env):
    _, _, tmp = env
    base = direct_chat(tmp)
    base.pop('agent', None)
    saved = direct_config.save_config({'chats': [base], 'model': None}, legacy_config={'hooks': []})
    assert saved['chats'][0]['agent'] == 'cx'
    assert direct_config.save_config({'chats': [{**base, 'agent': 'cx'}], 'model': None},
                                     legacy_config={'hooks': []})['chats'][0]['agent'] == 'cx'
    assert direct_config.save_config({'chats': [{**base, 'agent': 'dot'}], 'model': None},
                                     legacy_config={'hooks': []})['chats'][0]['agent'] == 'dot'
    with pytest.raises(ValueError, match='agent must be cx or dot'):
        direct_config.save_config({'chats': [{**base, 'agent': 'gpt'}], 'model': None}, legacy_config={'hooks': []})


def test_bot_mode_owner_only_respects_recipient_and_persists(env):
    service, _, tmp = env
    chat = direct_chat(tmp)
    direct_config.save_config({'chats': [chat], 'model': None}, legacy_config={'hooks': []})
    service.direct.sync()
    worker = service.direct.workers[chat['key']]
    mode = lambda: (direct_config.find_chat(BOT, GROUP)['trigger_mode'], direct_config.find_chat(BOT, GROUP)['follow_minutes'])
    before = mode()
    count = len(service.sent)
    service.say('@管家 /bot mode 全收', mention=True)  # 成员：静默
    service.say('@别人 /bot mode 全收', sender=OWNER)
    assert len(service.sent) == count and mode() == before
    for bad in ['乱写', '跟聊 0', '跟聊 abc', '跟聊 2000', '']:
        reply = service.say(f'@管家 /bot mode {bad}'.strip(), sender=OWNER, mention=True)
        assert reply.startswith('用法：/bot mode'), bad
    assert mode() == before
    worker.wake.until = worker.clock() + 60  # 跟聊窗口中，还剩 1 分钟
    assert service.say('@管家 /bot mode 跟聊 20', sender=OWNER, mention=True) == '触发档位已设为跟聊（20 分钟）'
    assert mode() == ('follow', 20)
    assert worker.wake.until - worker.clock() > 19 * 60  # 按新值从现在起计满
    assert service.say('/bot mode 点名', sender=OWNER) == '触发档位已设为点名'
    assert mode()[0] == 'mention' and worker.wake.until == 0
    assert '/bot mode 点名|跟聊|全收' in service.say('@管家 /help', mention=True)


def test_bot_mode_does_not_start_wake_when_idle(env):
    service, _, tmp = env
    chat = direct_chat(tmp)
    direct_config.save_config({'chats': [chat], 'model': None}, legacy_config={'hooks': []})
    service.direct.sync()
    worker = service.direct.workers[chat['key']]
    assert service.say('@管家 /bot mode 跟聊 30', sender=OWNER, mention=True) == '触发档位已设为跟聊（30 分钟）'
    assert worker.wake.until == 0  # 未唤醒的等下一次 @
