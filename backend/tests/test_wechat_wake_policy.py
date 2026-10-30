import pytest

from backend.core.messaging.wechat_wake_policy import admit_messages


@pytest.mark.parametrize('mode', ['default', 'all_members', 'mentions'])
def test_at_human_does_not_wake_even_in_focus_window(mode):
    hook = {'account_id': 'bot', 'wake_mode': mode, 'priority_sender_ids': ['owner'],
            'mention_aliases': ['Code4102'], 'followup_seconds': 300}
    state = {'thread_id': 'daily', 'awake_until': 9999999999}
    message = {'sender_id': 'owner', 'text': '@Code4101 请开权限', 'mentions': ['human']}
    assert not admit_messages([message], hook, state)
    assert not admit_messages([{**message, 'mentions': []}], hook, state)
    assert admit_messages([{**message, 'mentions': ['human', 'bot']}], hook, state)
    # 原生@真人时不能通过冒用机器人昵称获得明确@待遇。
    assert not admit_messages([{**message, 'text': '@Code4102 请开权限'}], hook, state)


@pytest.mark.parametrize('processor', ['codex', 'claude', 'lingnet', 'device_agent'])
@pytest.mark.parametrize('sender', ['owner', 'member'])
def test_mentions_mode_requires_at_even_for_owner_and_awake_session(processor, sender):
    hook = {'account_id': 'bot', 'processor': processor, 'wake_mode': 'mentions',
            'mention_aliases': ['Code4102'], 'priority_sender_ids': ['owner']}
    state = {'thread_id': 'existing', 'awake_until': 9999999999}
    message = {'sender_id': sender, 'text': '你好', 'mentions': []}
    assert not admit_messages([message], hook, state)
    assert admit_messages([{**message, 'mentions': ['bot']}], hook, state)
    assert admit_messages([{**message, 'text': '@Code4102 你好'}], hook, state)
    assert not admit_messages([{**message, 'text': '@Code41020 你好'}], hook, state)


def test_modes_and_bot_self_never_wakes():
    hook = {'account_id': 'bot', 'trigger_mode': 'mention'}
    assert not admit_messages([{'sender_id': 'owner'}], {**hook, 'priority_sender_ids': ['owner']}, {})
    assert admit_messages([{'sender_id': 'member', 'mentions': ['bot']}], hook, {})
    assert admit_messages([{'sender_id': 'member'}], {**hook, 'trigger_mode': 'all'}, {})
    assert not admit_messages([{'sender_id': 'bot', 'mentions': ['bot']}], {**hook, 'trigger_mode': 'all'}, {})
    quoted = {'sender_id': 'member', 'text': 'member:\n<msg><appmsg><refermsg><chatusr>bot</chatusr></refermsg></appmsg></msg>'}
    assert admit_messages([quoted], hook, {})  # 引用回复机器人 = 点名


def test_quick_reply_focus_does_not_require_a_main_thread():
    hook = {'account_id': 'bot', 'trigger_mode': 'follow'}
    assert admit_messages([{'sender_id': 'member', 'text': '那下一步呢？'}], hook,
                          {'awake_until': 9999999999})


@pytest.mark.parametrize('sender', ['owner', 'member'])
def test_finite_window_applies_to_owner_and_member(sender):
    import time
    hook = {'account_id': 'bot', 'trigger_mode': 'follow', 'priority_sender_ids': ['owner']}
    message = {'sender_id': sender, 'text': '机器人已经处理好了'}
    state = {'thread_id': 'existing', 'awake_until': time.time() - 7200}
    assert not admit_messages([message], hook, state)
    assert admit_messages([{**message, 'mentions': ['bot']}], hook, state)
    assert admit_messages([message], hook, {**state, 'awake_until': time.time() + 300})
    assert admit_messages([message], {**hook, 'trigger_mode': 'all'}, state)
