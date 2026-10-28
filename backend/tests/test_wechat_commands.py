import copy
import json

import pytest

from backend.core.messaging import wechat_agent as agent
from backend.core.messaging.wechat_agent import ATTENDANCE_ACCOUNT, OWNER_ACCOUNT, WechatAgentService, save_config
from backend.core.messaging.wechat_agent_store import AgentStore
from backend.core.messaging.wechat_commands import DEFAULT_COMMANDS, command_matcher, parse_command

GROUP = '12345@chatroom'
OTHER = '67890@chatroom'


def event(identity, text, *, chat=GROUP, sender='member', **changes):
    return {'message_id': identity, 'chat_id': chat, 'sender_id': sender, 'timestamp': 1_800_000_000,
            'message_type': 1, 'text': text, **changes}


def hook(**changes):
    return {'key': 'group-12345', 'account_id': ATTENDANCE_ACCOUNT, 'chat_id': GROUP, 'name': '测试群',
            'domain': 'general', 'description': '测试', **changes}


class Source:
    def __init__(self):
        self.pending = []

    def poll_updates(self, cursor):
        events, self.pending = self.pending, []
        return {'events': events, 'cursor': {'n': (cursor or {}).get('n', 0) + len(events)}, 'has_more': False}

    def list_chats(self, **kwargs):
        return []


def service(tmp_path, *, hooks=(), sender=None, commands=None):
    config = {'enabled': True, 'accounts': [ATTENDANCE_ACCOUNT], 'hooks': list(hooks)}
    if commands:
        config['commands'] = commands
    source = Source()
    sent = []
    svc = WechatAgentService(config, store=AgentStore(tmp_path / 'events.sqlite'), source_factory=lambda _: source,
                             sender=sender or (lambda chat, text, **kw: sent.append((chat, text, kw)) or {'ok': True}))
    return svc, source, sent


@pytest.mark.parametrize('text,args', [
    ('/status', []),
    ('@考勤机器人 /status all', ['all']),
    ('@考勤机器人 @另一人 /状态', []),
    ('member:\n/help', []),
    ('/status   x  y', ['x', 'y']),
])
def test_parse_registered_commands(text, args):
    parsed = parse_command(event('m', text), ATTENDANCE_ACCOUNT, DEFAULT_COMMANDS)
    assert parsed and parsed['args'] == args


@pytest.mark.parametrize('text,changes', [
    ('/unknown', {}), ('/statusx', {}), ('/ status', {}), ('请看 /status', {}),
    ('/status', {'sender_id': ATTENDANCE_ACCOUNT}), ('/status', {'message_type': 3}),
])
def test_parse_rejects_non_commands(text, changes):
    assert parse_command(event('m', text, **changes), ATTENDANCE_ACCOUNT, DEFAULT_COMMANDS) is None


def test_ingest_claims_command_in_same_transaction_and_hides_it_from_hooks(tmp_path):
    store = AgentStore(tmp_path / 'events.sqlite')
    store.ensure_hook('h', ATTENDANCE_ACCOUNT, GROUP)
    store.ingest(ATTENDANCE_ACCOUNT, {'events': [event('a', '你好'), event('b', '/status'), event('c', '/xxx')],
                                      'cursor': {}}, command_matcher(ATTENDANCE_ACCOUNT, {}))
    assert [m['message_id'] for m in store.pending_messages('h')] == ['a', 'c']
    assert [m['message_id'] for m in store.messages('h')] == ['a', 'b', 'c']  # History unchanged.
    assert [(r['name'], r['status']) for r in store.pending_commands(ATTENDANCE_ACCOUNT)] == [('status', 'pending')]
    # Replay does not duplicate.
    store.ingest(ATTENDANCE_ACCOUNT, {'events': [event('b', '/status')], 'cursor': {}},
                 command_matcher(ATTENDANCE_ACCOUNT, {}))
    assert len(store.pending_commands(ATTENDANCE_ACCOUNT)) == 1


def test_status_in_hook_chat_replies_without_model(tmp_path):
    svc, source, sent = service(tmp_path, hooks=[hook(wake_mode='mentions')])
    source.pending = [event('s', '/status')]
    svc.poll_once()
    assert len(sent) == 1
    text = sent[0][1]
    assert '测试群' in text and 'mentions' in text and '状态：idle' in text
    assert 'wxid' not in text and GROUP not in text
    assert svc.store.pending_messages('group-12345') == []


def test_status_without_hook_and_help(tmp_path):
    svc, source, sent = service(tmp_path)
    source.pending = [event('s', '/status', chat=OTHER), event('h', '/帮助', chat=OTHER)]
    svc.poll_once()
    assert '本聊天未开启 AI 机器人' in sent[0][1] and '服务心跳' in sent[0][1]
    assert '/status' in sent[1][1] and '/bot' not in sent[1][1]
    assert all(chat == OTHER and kw == {'sender_account_id': ATTENDANCE_ACCOUNT} for chat, _, kw in sent)


def test_owner_status_all_lists_hooks_failed_first(tmp_path):
    svc, source, sent = service(tmp_path, hooks=[hook(), hook(key='group-2', chat_id='222@chatroom', name='二群')])
    svc.store.update_hook('group-2', status='failed', last_error='boom')
    source.pending = [event('s', '/status all', sender=OWNER_ACCOUNT)]
    svc.poll_once()
    lines = sent[0][1].splitlines()
    assert lines[1].startswith('二群：failed') and lines[2].startswith('测试群：idle')


def test_denied_command_is_silent(tmp_path):
    svc, source, sent = service(tmp_path)
    source.pending = [event('b', '/bot')]
    svc.poll_once()
    assert sent == []
    assert svc.store.command(1)['status'] == 'denied'


def test_sender_failure_is_uncertain_and_never_resent(tmp_path):
    calls = []

    def boom(chat, text, **kw):
        calls.append(text)
        raise RuntimeError('ui lost')
    svc, source, _ = service(tmp_path, sender=boom)
    source.pending = [event('s', '/status')]
    svc.poll_once()
    svc.poll_once()
    assert len(calls) == 1
    row = svc.store.command(1)
    assert row['status'] == 'uncertain' and 'ui lost' in json.loads(row['receipt'])['error']
    assert svc.store.get_meta('command_error:' + ATTENDANCE_ACCOUNT) is None


def test_config_overrides_alias_and_permission(tmp_path):
    commands = copy.deepcopy(DEFAULT_COMMANDS)
    commands['items'][1].update(aliases=['zt'], allow='owner')
    svc, source, sent = service(tmp_path, commands=commands)
    source.pending = [event('a', '/zt'), event('b', '/状态'), event('c', '/zt', sender=OWNER_ACCOUNT)]
    svc.poll_once()
    assert [svc.store.command(s) for s in (2,)] == [None]  # Old alias no longer a command.
    assert svc.store.command(1)['status'] == 'denied'
    assert svc.store.command(3)['status'] == 'done' and len(sent) == 1


@pytest.mark.parametrize('items,error', [
    ([{'name': 'a', 'aliases': ['x'], 'action': 'help', 'allow': 'members'},
      {'name': 'b', 'aliases': ['x'], 'action': 'status', 'allow': 'members'}], 'Duplicate'),
    ([{'name': 'a', 'aliases': [], 'action': 'rm', 'allow': 'members'}], 'action'),
    ([{'name': 'a', 'aliases': [], 'action': 'help', 'allow': 'all'}], 'allow'),
])
def test_save_config_rejects_invalid_commands(tmp_path, monkeypatch, items, error):
    monkeypatch.setattr(agent, 'agent_root', lambda: tmp_path)
    with pytest.raises(ValueError, match=error):
        save_config({'accounts': [ATTENDANCE_ACCOUNT], 'hooks': [], 'commands': {'prefix': '/', 'items': items}})
    assert not (tmp_path / 'config.json').exists()


# --- /bot (step 2) ---------------------------------------------------------

@pytest.fixture
def disk(tmp_path, monkeypatch):
    """Real save_config/load_config against tmp_path; never touches backend/."""
    monkeypatch.setattr(agent, 'agent_root', lambda: tmp_path)
    reloads = []
    monkeypatch.setattr(agent, 'request_wechat_agent_reload', lambda: reloads.append(1) or {'status': 'scheduled'})

    def make(hooks=()):
        config = {'enabled': True, 'accounts': [ATTENDANCE_ACCOUNT], 'hooks': list(hooks)}
        save_config(config)
        svc, source, sent = service(tmp_path, hooks=hooks)
        return svc, source, sent
    return make, reloads


def owner(identity, text, **changes):
    return event(identity, text, sender=OWNER_ACCOUNT, **changes)


def test_bot_requires_owner(disk):
    make, _ = disk
    svc, source, sent = make([hook()])
    source.pending = [event('x', '/bot off')]
    svc.poll_once()
    assert sent == [] and svc.store.command(1)['status'] == 'denied'
    assert agent.load_config()['hooks'][0].get('enabled', True) is True


def test_bot_off_ignores_messages_and_on_does_not_replay(disk):
    make, _ = disk
    svc, source, sent = make([hook()])
    source.pending = [owner('off', '/bot off')]
    svc.poll_once()
    assert sent[-1][1].startswith('已关闭')
    assert agent.load_config()['hooks'][0]['enabled'] is False
    assert svc.current_hook({'key': 'group-12345'})['enabled'] is False and svc.hook_paused(svc.current_hook(hook()))
    source.pending = [event('m1', '有人吗'), event('m2', '在吗')]
    svc.poll_once()
    assert svc.store.pending_messages('group-12345') == []
    source.pending = [owner('on', '/bot on')]
    svc.poll_once()
    assert sent[-1][1] == '已开启' and svc.current_hook(hook())['enabled'] is True
    assert svc.store.pending_messages('group-12345') == []
    source.pending = [event('m3', '新问题')]
    svc.poll_once()
    assert [m['message_id'] for m in svc.store.pending_messages('group-12345')] == ['m3']


def test_bot_mode_applies_to_live_config(disk):
    make, _ = disk
    svc, source, sent = make([hook()])
    source.pending = [owner('m', '/bot mode all'), owner('bad', '/bot mode loud')]
    svc.poll_once()
    assert sent[0][1] == '已改为 all 模式' and sent[1][1].startswith('子命令')
    assert svc.current_hook(hook())['wake_mode'] == 'all_members'
    assert agent.load_config()['hooks'][0]['wake_mode'] == 'all_members'


def test_bot_on_without_hook_creates_hook_and_requests_reload(disk):
    make, reloads = disk
    svc, source, sent = make()
    source.list_chats = lambda **kw: [{'username': GROUP, 'name': '新群'}]
    svc.workers = [object()]  # Running service: reload must be requested.
    source.pending = [event('old', '旧消息'), owner('on', '/bot on 课程答疑')]
    svc.poll_once()
    assert '正在重载' in sent[-1][1] and reloads == [1]
    created = agent.load_config()['hooks'][0]
    assert created['chat_id'] == GROUP and '课程答疑' in created['description'] and created['name'] == '新群'
    assert svc.current_hook(created)['key'] == created['key']
    assert svc.store.pending_messages(created['key'], svc.store.hook(created['key'])['consumed_seq']) == []


def test_bot_on_private_chat_is_refused(disk):
    make, _ = disk
    svc, source, sent = make()
    source.pending = [owner('on', '/bot on', chat='wxid_someone')]
    svc.poll_once()
    assert sent[-1][1] == '私聊暂不支持开启' and agent.load_config()['hooks'] == []


def test_bot_reset_refuses_uncertain_reply_and_resets_failed(disk):
    make, _ = disk
    svc, source, sent = make([hook()])
    store = svc.store
    store.ingest(ATTENDANCE_ACCOUNT, {'events': [event('q', '问题')], 'cursor': {}})
    reply_id = store.reserve_reply('group-12345', 1, '答复')
    store.finish_reply(reply_id, 'uncertain', {'error': 'lost'})
    store.update_hook('group-12345', status='failed', last_error='boom', retry_at=9e9)
    source.pending = [owner('r1', '/bot reset')]
    svc.poll_once()
    assert sent[-1][1].startswith('未重置') and store.hook('group-12345')['status'] == 'failed'
    store.reconcile_reply(reply_id, sent=True, evidence='test')
    store.update_hook('group-12345', status='failed', last_error='boom', retry_at=9e9)
    source.pending = [owner('r2', '/bot reset')]
    svc.poll_once()
    state = store.hook('group-12345')
    assert sent[-1][1].startswith('已重置') and (state['status'], state['last_error'], state['retry_at']) == ('idle', None, 0)


def test_action_exception_does_not_block_later_commands(disk, monkeypatch):
    from backend.core.messaging import wechat_commands
    make, _ = disk
    svc, source, sent = make()
    monkeypatch.setattr(wechat_commands, 'action_status', lambda *a: (_ for _ in ()).throw(RuntimeError('db gone')))
    source.pending = [event('s', '/status'), event('h', '/help')]
    svc.poll_once()
    assert [t for _, t, _ in sent][0] == '命令执行失败：RuntimeError' and sent[1][1].startswith('可用命令')
    assert svc.store.command(1)['status'] == 'done' and svc.store.command(2)['status'] == 'done'
    assert svc.store.get_meta('command_failure:1')['error'] == 'db gone'
