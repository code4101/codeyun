import copy
import threading
from types import SimpleNamespace

import pytest

from backend.core.messaging.wechat_agent import ATTENDANCE_ACCOUNT, OWNER_ACCOUNT, WechatAgentService
from backend.core.messaging.wechat_agent_store import AgentStore
from backend.core.messaging import wechat_agent as agent
from backend.core.messaging.wechat_group_registration import registration_scope, register_group, process_group_registrations
from backend.core.messaging.wechat_group_registration import is_self_join_notice


def event(identity='create', **changes):
    return {'message_id':identity, 'chat_id':'12345@chatroom', 'sender_id':OWNER_ACCOUNT,
        'timestamp':1, 'message_type':1, 'text':'@考勤机器人\u2005请创建这个群的机器人功能，这是专门开发 projectgraph 功能的', **changes}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    store = AgentStore(tmp_path/'events.sqlite')
    config = {'enabled':True, 'accounts':[ATTENDANCE_ACCOUNT], 'hooks':[]}
    monkeypatch.setattr(agent, 'load_config', lambda:copy.deepcopy(config))
    def save(value, **kwargs):
        assert kwargs['expected_config']==config
        config.clear(); config.update(copy.deepcopy(value))
        return value
    monkeypatch.setattr(agent, 'save_config', save)
    source = SimpleNamespace(list_chats=lambda **kwargs:[{'username':'12345@chatroom','name':'pgragh 流程图'}])
    return store, config, source


@pytest.mark.parametrize('changes', [
    {'chat_id':OWNER_ACCOUNT}, {'message_type':3}, {'message_type':49},
    {'text':'请创建这个群的机器人功能，这是专门开发 projectgraph 功能的'},
    {'text':'@其他机器人 请创建这个群的机器人功能，这是专门开发 projectgraph 功能的'},
    {'text':'@考勤机器人 怎样创建这个群的机器人功能？'},
    {'text':'@考勤机器人 请创建这个群的机器人'},
])
def test_explicit_at_text_and_scope_can_register(changes):
    assert registration_scope(event(**changes), ATTENDANCE_ACCOUNT) is None


def test_ordinary_member_request_can_register_group():
    e = event(sender_id='ordinary-member')
    assert 'projectgraph' in registration_scope(e, ATTENDANCE_ACCOUNT)


def test_native_mention_and_provider_sender_prefix_are_supported():
    e = event(text=OWNER_ACCOUNT+':\n'+event()['text'])
    assert 'projectgraph' in registration_scope(e, ATTENDANCE_ACCOUNT)
    e = event(text='请创建本群机器人，负责产品讨论和研发', mentions=[ATTENDANCE_ACCOUNT])
    assert registration_scope(e, ATTENDANCE_ACCOUNT)=='负责产品讨论和研发'


def test_retired_runtime_registers_only_direct_and_keeps_creation_message(setup, monkeypatch):
    from backend.core.messaging.wechat_direct import config as direct
    from backend.core.messaging.wechat_direct.store import DirectStore
    store, legacy, source = setup
    monkeypatch.setattr(agent, 'agent_root', lambda: store.path.parent)
    store.set_meta('wechat_runtime', 'direct')
    result = register_group(event(seq=42), ATTENDANCE_ACCOUNT, source, store)
    assert result['created'] and result['direct']
    assert legacy['hooks'] == []
    chat = direct.find_chat(ATTENDANCE_ACCOUNT, '12345@chatroom')
    assert chat['agent'] == 'cx' and chat['trigger_mode'] == 'follow'
    assert DirectStore(store.path.parent / 'direct.sqlite').cursor(chat['key']) == 41
    assert not register_group(event(seq=42), ATTENDANCE_ACCOUNT, source, store)['created']


def join_event(**changes):
    return event('join', **{'sender_id': '', 'message_type': 10000, 'timestamp': 1000,
        'text': '"群友"邀请你加入了群聊，群聊参与人还有：甲、乙', **changes})


@pytest.mark.parametrize('text', [
    '"群友"邀请你加入了群聊，群聊参与人还有：甲、乙',
    '你通过扫描"群友"分享的二维码加入群聊',
    '12345@chatroom:\n<sysmsg type="sysmsgtemplate"><sysmsgtemplate><content_template>'
    '<template><![CDATA["$username$"邀请你加入了群聊，群聊参与人还有：$others$]]></template>'
    '</content_template></sysmsgtemplate></sysmsg>',
])
def test_native_self_join_formats(text):
    assert is_self_join_notice(join_event(text=text))


@pytest.mark.parametrize('changes', [
    {'message_type': 1}, {'message_type': 49}, {'message_type': 10002},
    {'chat_id': OWNER_ACCOUNT}, {'text': '你邀请"甲"加入了群聊'},
    {'text': '"甲"通过扫描你分享的二维码加入群聊'},
    {'text': '"甲"邀请"乙"加入了群聊'}, {'text': '<sysmsg>broken'},
    {'text': '"群友"修改群名为“邀请你加入了群聊”'},
])
def test_non_join_events_do_not_register(changes):
    assert not is_self_join_notice(join_event(**changes))


def test_join_pins_follow_and_preserves_subsequent_input_for_any_configured_account(setup, monkeypatch):
    from backend.core.messaging.wechat_direct import config as direct
    from backend.core.messaging.wechat_direct.store import DirectStore
    store, _, source = setup
    monkeypatch.setattr(agent, 'agent_root', lambda: store.path.parent)
    account = 'wxid_otherbot'
    result = register_group(join_event(seq=42, source='<membercount>2</membercount>'), account, source, store)
    chat = result['hook']
    assert result['created'] and chat['enabled'] and chat['agent'] == 'cx'
    assert chat['trigger_mode'] == 'follow' and chat['trigger_manual'] is True
    state = DirectStore(store.path.parent / 'direct.sqlite')
    assert state.cursor(chat['key']) == 42 and state.follow_until(chat['key']) == 1600
    # A duplicate/rejoin must not undo explicit disable or another trigger mode.
    current = direct.load_config()
    current['chats'][0].update(enabled=False, trigger_mode='mention')
    direct.save_config(current)
    assert not register_group(join_event(seq=43), account, source, store)['created']
    existing = direct.find_chat(account, chat['chat_id'])
    assert not existing['enabled'] and existing['trigger_mode'] == 'mention'


def test_listener_registers_join_and_starts_worker_in_same_sweep(setup, monkeypatch):
    from backend.core.messaging.wechat_direct import runtime, config as direct
    from backend.core.messaging.wechat_direct.store import DirectStore
    store, _, source = setup
    monkeypatch.setattr(agent, 'agent_root', lambda: store.path.parent)
    service = SimpleNamespace(store=store, source=lambda account: source)
    key = 'group_registration_cursor:' + ATTENDANCE_ACCOUNT
    store.set_meta(key, 0)
    store.ingest(ATTENDANCE_ACCOUNT, {'cursor': {}, 'events': [join_event(),
        event('question', sender_id='member', text='@机器人 帮我看看这个文件')]})
    synced = []
    monkeypatch.setattr(runtime, 'ensure_direct_runtime',
        lambda svc: SimpleNamespace(sync=lambda: synced.append(svc)))
    assert process_group_registrations(service, ATTENDANCE_ACCOUNT) == ['direct-12345']
    chat = direct.find_chat(ATTENDANCE_ACCOUNT, '12345@chatroom')
    assert synced == [service]
    assert DirectStore(store.path.parent / 'direct.sqlite').cursor(chat['key']) == 1
    assert store.get_meta(key) == 2
    assert process_group_registrations(service, ATTENDANCE_ACCOUNT) == []


JOINT_JOIN_NOTICE = (
    '12345@chatroom:\n<sysmsg type="sysmsgtemplate"><sysmsgtemplate><content_template>'
    '<template><![CDATA["$username$"邀请你和"$names$"加入了群聊]]></template>'
    '</content_template></sysmsgtemplate></sysmsg>'
)


def test_joint_invite_registers_and_admits_attendance_bot_mention():
    from backend.core.messaging.wechat_direct import compose

    assert is_self_join_notice(join_event(text=JOINT_JOIN_NOTICE))
    assert not is_self_join_notice(join_event(text=JOINT_JOIN_NOTICE.replace('邀请你和', '邀请"甲"和')))
    assert not is_self_join_notice(join_event(text=JOINT_JOIN_NOTICE, message_type=1))
    assert compose.triggers([event(seq=2, text='@考勤机器人\u2005看一下文件')], {
        'chat_id': '12345@chatroom', 'kind': 'group', 'account_id': ATTENDANCE_ACCOUNT,
        'bot_name': '机器人', 'aliases': ['考勤机器人'], 'trigger_mode': 'follow',
    })


def test_recover_missed_join_uses_original_cursor_only_for_target_group(setup, monkeypatch):
    from backend.core.messaging.wechat_direct import compose, config as direct
    from backend.core.messaging.wechat_direct.store import DirectStore, read_inbox
    from backend.core.messaging.wechat_group_registration import recover_group_registration

    store, config, source = setup
    monkeypatch.setattr(agent, 'agent_root', lambda: store.path.parent)
    store.ingest(ATTENDANCE_ACCOUNT, {'cursor': {}, 'events': [
        join_event(text=JOINT_JOIN_NOTICE, local_id=7),
        event('question', local_id=8, text='@考勤机器人\u2005看一下文件'),
    ]})
    service = WechatAgentService(config, store=store, source_factory=lambda account: source)
    assert process_group_registrations(service, ATTENDANCE_ACCOUNT) == []
    with pytest.raises(ValueError, match='唯一入群系统通知'):
        recover_group_registration(service, ATTENDANCE_ACCOUNT, '12345@chatroom', 8)
    assert direct.load_config()['chats'] == []
    result = recover_group_registration(service, ATTENDANCE_ACCOUNT, '12345@chatroom', 7)
    assert result['created']
    chat = result['hook']
    cursor = DirectStore(store.path.parent / 'direct.sqlite').cursor(chat['key'])
    events, commands = read_inbox(store.path, ATTENDANCE_ACCOUNT, chat['chat_id'], cursor)
    assert [m['local_id'] for m in compose.triggers(events, chat, commands)] == [8]
    assert not recover_group_registration(service, ATTENDANCE_ACCOUNT, '12345@chatroom', 7)['created']


def test_join_publication_failure_retries_without_consuming_notice(setup, monkeypatch):
    from backend.core.messaging.wechat_direct import runtime, config as direct
    store, _, source = setup
    monkeypatch.setattr(agent, 'agent_root', lambda: store.path.parent)
    service = SimpleNamespace(store=store, source=lambda account: source)
    key = 'group_registration_cursor:' + ATTENDANCE_ACCOUNT
    store.set_meta(key, 0)
    store.ingest(ATTENDANCE_ACCOUNT, {'cursor': {}, 'events': [join_event()]})
    save = direct.save_config
    monkeypatch.setattr(direct, 'save_config', lambda *a, **kw: (_ for _ in ()).throw(OSError('publication busy')))
    with pytest.raises(OSError, match='publication busy'):
        process_group_registrations(service, ATTENDANCE_ACCOUNT)
    assert store.get_meta(key) == 0 and direct.load_config()['chats'] == []
    monkeypatch.setattr(direct, 'save_config', save)
    monkeypatch.setattr(runtime, 'ensure_direct_runtime', lambda svc: SimpleNamespace(sync=lambda: None))
    assert process_group_registrations(service, ATTENDANCE_ACCOUNT) == ['direct-12345']
    assert store.get_meta(key) == 1 and len(direct.load_config()['chats']) == 1


def test_cold_start_does_not_register_historical_join_notices(setup, monkeypatch):
    from backend.core.messaging.wechat_direct import config as direct
    store, config, source = setup
    monkeypatch.setattr(agent, 'agent_root', lambda: store.path.parent)
    store.ingest(ATTENDANCE_ACCOUNT, {'cursor': {}, 'events': [join_event()]})
    service = WechatAgentService(config, store=store, source_factory=lambda account: source)
    assert process_group_registrations(service, ATTENDANCE_ACCOUNT) == []
    assert direct.load_config()['chats'] == []


def test_group_rename_updates_real_config_and_table_without_changing_identity(setup, monkeypatch):
    from backend.core.messaging.wechat_direct import config as direct
    from backend.core.messaging.wechat_bot_overview import build_rows
    store, _, source = setup
    monkeypatch.setattr(agent, 'agent_root', lambda: store.path.parent)
    register_group(join_event(seq=1), ATTENDANCE_ACCOUNT, source, store)
    current = direct.load_config()
    current['chats'][0].update(enabled=False, trigger_mode='mention', trigger_manual=True)
    direct.save_config(current)
    original = direct.load_config()['chats'][0]
    rows_before = build_rows(store.path.parent, codex_config=store.path.parent / 'missing.toml')
    # A listener refresh after an offline rename must work without replaying
    # the old system notice, and without matching the previous display name.
    source.group_names = lambda ids: {'12345@chatroom': '新群名', '99999@chatroom': '不应注册'}
    service = SimpleNamespace(store=store, source=lambda account: source)
    assert process_group_registrations(service, ATTENDANCE_ACCOUNT) == []
    updated = direct.load_config()['chats'][0]
    assert updated == {**original, 'title': '新群名'}
    rows_after = build_rows(store.path.parent, codex_config=store.path.parent / 'missing.toml')
    assert rows_after[0]['id'] == rows_before[0]['id'] and rows_after[0]['name'] == '新群名'
    assert len(rows_after) == 1 and rows_after[0]['values']['trigger_mode'] == 'mention'
    assert direct.sync_group_names('wxid_otherbot', {'12345@chatroom': '不应串号'}) == []
    assert direct.sync_group_names(ATTENDANCE_ACCOUNT, {'12345@chatroom': ''}) == []


