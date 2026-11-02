import copy
import threading
from types import SimpleNamespace

import pytest

from backend.core.messaging.wechat_agent import ATTENDANCE_ACCOUNT, OWNER_ACCOUNT, WechatAgentService
from backend.core.messaging.wechat_agent_store import AgentStore
from backend.core.messaging import wechat_agent as agent
from backend.core.messaging.wechat_group_registration import registration_scope, register_group, process_group_registrations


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
    {'sender_id':'ordinary-member'}, {'chat_id':OWNER_ACCOUNT}, {'message_type':3}, {'message_type':49},
    {'text':'请创建这个群的机器人功能，这是专门开发 projectgraph 功能的'},
    {'text':'@其他机器人 请创建这个群的机器人功能，这是专门开发 projectgraph 功能的'},
    {'text':'@考勤机器人 怎样创建这个群的机器人功能？'},
    {'text':'@考勤机器人 请创建这个群的机器人'},
])
def test_only_owner_explicit_at_text_and_scope_can_register(changes):
    assert registration_scope(event(**changes), ATTENDANCE_ACCOUNT) is None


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


