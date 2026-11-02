import pytest

from backend.core.messaging.wechat_direct.migration import build_chat


@pytest.mark.parametrize('processor,agent', [('claude', 'cc'), ('codex', 'cx'), ('ds', 'cx'), ('lingnet', 'cx')])
@pytest.mark.parametrize('mode', ['mention', 'follow', 'all'])
def test_migration_preserves_trigger_identity_and_owner_permissions(tmp_path, processor, agent, mode):
    hook = {'key': 'example', 'account_id': 'wxid_bot', 'chat_id': '123@chatroom',
            'name': '示例', 'processor': processor, 'trigger_mode': mode, 'follow_minutes': 23,
            'trigger_manual': True, 'mention_aliases': ['管家', '助手'], 'group': '业务', 'order': 4,
            'description': '业务范围', 'priority_sender_ids': []}
    chat = build_chat(hook, cwd=tmp_path, owner='wxid_owner')
    assert chat['agent'] == agent
    assert (chat['trigger_mode'], chat['follow_minutes'], chat['trigger_manual']) == (mode, 23, True)
    assert chat['key'] == 'direct-123' and chat['chat_id'] == hook['chat_id']
    assert chat['writers'] == ['wxid_owner']
    assert chat['group'] == '业务' and chat['order'] == 4
    assert chat['bot_name'] == '管家' and chat['aliases'] == ['助手']
    if processor in {'claude', 'codex'}:
        assert '业务范围' in chat['role']


def test_business_role_cannot_override_trigger_mode(tmp_path):
    from backend.core.messaging.wechat_direct.compose import system_prompt, TRIGGER_HINT
    chat = build_chat({'key': 'example', 'account_id': 'wxid_bot', 'chat_id': '123@chatroom',
                       'description': '未 @ 一律静默', 'trigger_mode': 'follow'},
                      cwd=tmp_path, owner='wxid_owner')
    assert system_prompt(chat, private=False).endswith(TRIGGER_HINT)
