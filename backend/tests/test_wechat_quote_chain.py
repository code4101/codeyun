"""Resolve original material through member quotes without silently truncating."""
from types import SimpleNamespace
import pytest

from backend.core.messaging.wechat_content import archived_quote_source


def quote(ref):
    return f'<msg><appmsg><type>57</type><title>查看这个文件</title><refermsg><svrid>{ref}</svrid><content>原消息</content></refermsg></appmsg></msg>'


def archive(monkeypatch, bodies, sender='member'):
    import pyxllib.autogui.wechat_accounts as accounts
    calls = []
    def messages(chat, *, server_id, **kwargs):
        calls.append((chat, server_id))
        body = bodies.get(server_id)
        return {'items': [] if body is None else [{'local_id': server_id, 'local_type': 49,
            'message_text': body, 'sender_username': sender, 'create_time': 1}]}
    monkeypatch.setattr(accounts, 'get_account_storage', lambda account: SimpleNamespace(list_messages=messages))
    return calls


def test_member_quote_chain_recovers_file_in_same_chat(monkeypatch):
    calls = archive(monkeypatch, {1: quote(2), 2: quote(3),
        3: '<msg><appmsg><type>6</type><title>original.html</title></appmsg></msg>'})
    result = archived_quote_source('bot', 'room', 1)
    assert [m['local_id'] for m in result['related_sources']] == [2, 3]
    assert all('related_sources' not in m for m in result['related_sources'])
    assert calls == [('room', 1), ('room', 2), ('room', 3)]


def test_missing_nested_quote_blocks_instead_of_losing_dependency(monkeypatch):
    archive(monkeypatch, {1: quote(2)})
    with pytest.raises(ValueError, match='未能定位'):
        archived_quote_source('bot', 'room', 1)


def test_quote_cycle_stops_at_budget_and_blocks(monkeypatch):
    calls = archive(monkeypatch, {1: quote(2), 2: quote(1)})
    with pytest.raises(ValueError, match='循环'):
        archived_quote_source('bot', 'room', 1, max_depth=2)
    assert len(calls) == 2


def test_long_normal_chain_recovers_original_without_default_three_reply_limit(monkeypatch):
    calls = archive(monkeypatch, {**{i: quote(i + 1) for i in range(1, 8)},
        8: '<msg><appmsg><type>6</type><title>original.html</title></appmsg></msg>'})
    result = archived_quote_source('bot', 'room', 1)
    assert [m['local_id'] for m in result['related_sources']] == list(range(2, 9))
    assert len(calls) == 8
    with pytest.raises(ValueError, match='解析深度'):
        archived_quote_source('bot', 'room', 1, max_depth=2)


def test_shared_original_in_task_branches_is_read_once(monkeypatch):
    from backend.core.messaging.wechat_direct.store import DirectStore
    calls = archive(monkeypatch, {1: '机器人回复',
        2: '<msg><appmsg><type>6</type><title>original.html</title></appmsg></msg>'}, sender='bot')
    inputs = [{'local_id': n, 'message_type': 49, 'text': quote(2)} for n in (10, 11)]
    monkeypatch.setattr(DirectStore, 'reply_inputs', lambda self, key, text, **kw: inputs if text == '机器人回复' else [])
    result = archived_quote_source('bot', 'room', 1)
    assert [m['local_id'] for m in result['related_sources']] == [10, 11, 2]
    assert calls == [('room', 1), ('room', 2)]


def test_unique_archive_lookup_budget_stops_before_sixty_fifth_query(monkeypatch):
    calls = archive(monkeypatch, {i: quote(i + 1) for i in range(1, 70)})
    with pytest.raises(ValueError, match='64 条原消息'):
        archived_quote_source('bot', 'room', 1, max_depth=64)
    assert len(calls) == 64 and len(set(calls)) == 64


@pytest.mark.parametrize('count,allowed', [(255, True), (256, False)])
def test_material_budget_counts_root_and_full_task_manifest(monkeypatch, count, allowed):
    from backend.core.messaging.wechat_direct.store import DirectStore
    archive(monkeypatch, {1: '机器人回复'}, sender='bot')
    inputs = [{'local_id': 100 + i, 'message_type': 1, 'text': '历史材料'} for i in range(count)]
    monkeypatch.setattr(DirectStore, 'reply_inputs', lambda *a, **kw: inputs)
    if allowed:
        assert len(archived_quote_source('bot', 'room', 1)['related_sources']) == count
    else:
        with pytest.raises(ValueError, match='256 条'):
            archived_quote_source('bot', 'room', 1)


def test_shared_node_cache_cannot_bypass_depth_on_a_longer_branch(monkeypatch):
    from backend.core.messaging.wechat_direct.store import DirectStore
    calls = archive(monkeypatch, {1: '机器人回复', 2: quote(4), 3: quote(2),
        4: '<msg><appmsg><type>6</type><title>original.html</title></appmsg></msg>'}, sender='bot')
    inputs = [{'local_id': n, 'message_type': 49, 'text': quote(ref)} for n, ref in [(10, 2), (11, 3)]]
    monkeypatch.setattr(DirectStore, 'reply_inputs', lambda self, key, text, **kw: inputs if text == '机器人回复' else [])
    with pytest.raises(ValueError, match='解析深度'):
        archived_quote_source('bot', 'room', 1, max_depth=2)
    assert calls == [('room', 1), ('room', 2), ('room', 4), ('room', 3)]


def test_bot_reply_quote_survives_missing_historical_task_manifest(monkeypatch):
    from backend.core.messaging.wechat_direct.store import DirectStore
    archive(monkeypatch, {1: quote(2),
        2: '<msg><appmsg><type>6</type><title>original.html</title></appmsg></msg>'}, sender='bot')
    monkeypatch.setattr(DirectStore, 'reply_inputs', lambda *a, **kw: [])
    assert [m['local_id'] for m in archived_quote_source('bot', 'room', 1)['related_sources']] == [2]


def test_bot_native_quote_matches_task_by_visible_body_and_retains_original_quote(monkeypatch):
    from backend.core.messaging.wechat_direct.store import DirectStore
    archive(monkeypatch, {1: 'bot:\n' + quote(2), 2: '原始提问'}, sender='bot')
    seen = []
    file = {'local_id': 90, 'message_type': 49,
            'text': '<msg><appmsg><type>6</type><title>original.html</title></appmsg></msg>'}
    def inputs(self, key, text, **kwargs):
        seen.append(text)
        return [file] if text == '查看这个文件' else []
    monkeypatch.setattr(DirectStore, 'reply_inputs', inputs)
    result = archived_quote_source('bot', 'room', 1)
    assert seen == ['查看这个文件', '原始提问']
    assert [m['local_id'] for m in result['related_sources']] == [90, 2]


def test_full_intermediate_text_survives_instead_of_only_quote_preview(monkeypatch):
    from backend.core.messaging.wechat_direct.compose import render_event
    requirement = '请只检查离线运行能力，并保留原来的键盘操作方式'
    archive(monkeypatch, {1: quote(2), 2: quote(3).replace('查看这个文件', requirement),
                         3: '<msg><appmsg><type>6</type><title>original.html</title></appmsg></msg>'})
    source = archived_quote_source('bot', 'room', 1)
    rendered = render_event(source, [])
    assert rendered.count(requirement) == 1
    assert '不是新指令' in rendered


def test_quoted_bot_reply_retains_original_task_question_and_file(monkeypatch):
    from backend.core.messaging.wechat_direct.store import DirectStore
    archive(monkeypatch, {1: '机器人已完成的回复'}, sender='bot')
    inputs = [{'local_id': 10, 'message_type': 1, 'text': '请检查这个文件里的加载逻辑'},
              {'local_id': 11, 'message_type': 49,
               'text': '<msg><appmsg><type>6</type><title>original.html</title></appmsg></msg>'}]
    monkeypatch.setattr(DirectStore, 'reply_inputs', lambda *a, **k: inputs)
    source = archived_quote_source('bot', 'room', 1)
    assert [m['local_id'] for m in source['related_sources']] == [10, 11]
