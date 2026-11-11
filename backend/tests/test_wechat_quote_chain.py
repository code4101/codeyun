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
    with pytest.raises(ValueError, match='解析深度'):
        archived_quote_source('bot', 'room', 1, max_depth=2)
    assert len(calls) == 3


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
