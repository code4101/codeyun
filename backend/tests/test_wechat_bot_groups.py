"""组头批量赋值覆盖成员；单条随后可独立修改，不存在继承或单独状态。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.core.messaging import wechat_bot_overview as overview


@pytest.fixture
def root(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setattr(overview, '_validate', lambda root, kind, data: None)  # 两体系校验器另有测试
    (tmp_path / 'direct.json').write_text(json.dumps({'chats': [
        {'key': 'h1', 'title': '群一', 'account_id': 'wxid_a', 'chat_id': '1@chatroom', 'kind': 'group',
         'agent': 'cx', 'trigger_mode': 'follow', 'follow_minutes': 10, 'trigger_manual': False, 'cwd': ''},
        {'key': 'h2', 'title': '群二', 'account_id': 'wxid_a', 'chat_id': '2@chatroom', 'kind': 'group',
         'agent': 'cx', 'trigger_mode': 'all', 'follow_minutes': 10, 'trigger_manual': False, 'cwd': ''},
        {'key': 'd1', 'title': '群三', 'account_id': 'wxid_a', 'chat_id': '3@chatroom', 'kind': 'group',
         'agent': 'cc', 'trigger_mode': 'follow', 'follow_minutes': 10, 'trigger_manual': False, 'cwd': ''},
        {'key': 'd2', 'title': '私聊', 'account_id': 'wxid_a', 'chat_id': 'wxid_b', 'kind': 'private',
         'agent': 'cc', 'trigger_mode': 'all', 'follow_minutes': 10, 'trigger_manual': False, 'cwd': ''},
    ]}, ensure_ascii=False), encoding='utf-8')
    return tmp_path


def rid(kind: str, key: str) -> str:
    return overview.entry_id(kind, key)


def raw(root: Path, kind: str, key: str) -> dict:
    name, list_key = 'direct.json', 'chats'
    data = json.loads((root / name).read_text(encoding='utf-8'))
    return next(e for e in data[list_key] if e['key'] == key)


def rows(root: Path) -> dict[str, dict]:
    return {r['id']: r for r in overview._current_rows(root)}


def test_new_empty_group_is_listed_in_saved_order(root):
    overview.save_group_order(root, ['空组'])
    assert overview.group_sequence(overview._current_rows(root), overview.load_group_order(root)) == ['空组', '']


def test_assign_group_batch_and_inherit_existing_group_settings(root):
    overview.save_group_order(root, ['值班'])
    overview.set_group_setting(root, '值班', 'trigger_mode', 'mention')
    ids = [rid('direct', 'h1'), rid('direct', 'd1'), rid('direct', 'd2')]
    result = overview.assign_group(root, ids, '值班', reload=lambda: True)
    assert result['moved'] == 3 and result['failed'] == []
    assert raw(root, 'direct', 'h1')['group'] == '值班'
    assert raw(root, 'direct', 'h1')['trigger_mode'] == 'mention'
    assert raw(root, 'direct', 'h1')['trigger_manual'] is True  # 组值是手动值：人数变化不再覆盖
    assert raw(root, 'direct', 'd1')['trigger_mode'] == 'mention'
    assert raw(root, 'direct', 'd2')['trigger_mode'] == 'all'  # 直连私聊固定全收，不跟组档位
    assert raw(root, 'direct', 'd2')['trigger_manual'] is False


def test_group_change_overwrites_individual_edits_and_can_be_reapplied(root):
    ids = [rid('direct', 'h1'), rid('direct', 'h2')]
    overview.assign_group(root, ids, '组A')
    overview.set_group_setting(root, '组A', 'trigger_mode', 'follow')
    assert raw(root, 'direct', 'h2')['trigger_mode'] == 'follow'  # 组上首次设值：全组跟组
    overview.update_entry(root, rid('direct', 'h2'), 'trigger_mode', 'all')  # 单条手动改
    assert raw(root, 'direct', 'h1')['trigger_mode'] == 'follow'  # 单改不影响其他成员
    overview.set_group_setting(root, '组A', 'trigger_mode', 'mention')
    assert raw(root, 'direct', 'h1')['trigger_mode'] == 'mention'
    assert raw(root, 'direct', 'h2')['trigger_mode'] == 'mention'  # 组头覆盖此前的单改
    overview.update_entry(root, rid('direct', 'h2'), 'trigger_mode', 'all')
    overview.set_group_setting(root, '组A', 'trigger_mode', 'mention')  # 相同组值也重应用
    assert raw(root, 'direct', 'h2')['trigger_mode'] == 'mention'
    assert 'overrides' not in rows(root)[rid('direct', 'h2')]


def test_only_direct_agent_field_is_editable(root):
    overview.assign_group(root, [rid('direct', 'h1'), rid('direct', 'd1')], '共同组')
    out = overview.set_group_setting(root, '共同组', 'agent', 'cx')
    assert out['failed'] == []
    assert raw(root, 'direct', 'h1')['agent'] == 'cx'
    with pytest.raises(overview.EditError):
        overview.set_group_setting(root, '共同组', 'processor', 'codex')


def test_clearing_group_setting_keeps_member_values(root):
    overview.assign_group(root, [rid('direct', 'h1')], '组A')
    overview.set_group_setting(root, '组A', 'follow_minutes', 30)
    overview.set_group_setting(root, '组A', 'follow_minutes', None)
    assert overview.load_group_settings(root) == {}
    assert raw(root, 'direct', 'h1')['follow_minutes'] == 30


def test_rename_and_delete_group(root):
    overview.assign_group(root, [rid('direct', 'h1')], '旧名')
    overview.set_group_setting(root, '旧名', 'trigger_mode', 'mention')
    overview.rename_group(root, '旧名', '新名')
    assert raw(root, 'direct', 'h1')['group'] == '新名'
    assert overview.load_group_settings(root) == {'新名': {'trigger_mode': 'mention'}}
    assert overview.load_group_order(root) == ['新名']
    with pytest.raises(overview.EditError):
        overview.rename_group(root, '不存在', 'x')
    overview.delete_group(root, '新名')
    assert 'group' not in raw(root, 'direct', 'h1')
    assert raw(root, 'direct', 'h1')['trigger_mode'] == 'mention'
    assert overview.load_group_order(root) == [] and overview.load_group_settings(root) == {}


def test_rename_rejects_existing_name(root):
    overview.save_group_order(root, ['甲', '乙'])
    with pytest.raises(overview.EditError, match='已有分组'):
        overview.rename_group(root, '甲', '乙')


def test_invalid_group_setting_rejected(root):
    overview.save_group_order(root, ['甲'])
    with pytest.raises(overview.EditError):
        overview.set_group_setting(root, '甲', 'enabled', False)  # 启用每条各不相同，不设在组上
    with pytest.raises(overview.EditError):
        overview.set_group_setting(root, '甲', 'trigger_mode', 'loud')
    with pytest.raises(overview.EditError):
        overview.set_group_setting(root, '不存在', 'trigger_mode', 'all')


def test_api_routes_group_operations(root, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.api.routes.messaging import wechat_bots as api
    monkeypatch.setattr(overview, 'default_root', lambda: root)
    monkeypatch.setattr(overview, 'default_rows', lambda: overview._current_rows(root))
    app = FastAPI()
    app.include_router(api.router, prefix='/api/wechat-bots')
    for dep in api.router.dependencies:
        app.dependency_overrides[dep.dependency] = lambda: None
    client = TestClient(app)
    h1 = rid('direct', 'h1')
    assert client.put('/api/wechat-bots/group-order', json={'groups': ['甲']}).status_code == 200
    assert client.put('/api/wechat-bots/groups/settings',
                      json={'group': '甲', 'field': 'trigger_mode', 'value': 'mention'}).status_code == 200
    assert client.patch(f'/api/wechat-bots/{h1}', json={'field': 'group', 'value': '甲'}).json()['moved'] == 1
    assert raw(root, 'direct', 'h1')['trigger_mode'] == 'mention'  # 单条改组也跟组
    client.patch(f'/api/wechat-bots/{h1}', json={'field': 'trigger_mode', 'value': 'all'})
    listed = client.get('/api/wechat-bots').json()
    assert 'dot' in listed['options']['direct']['agent']
    assert client.patch(f'/api/wechat-bots/{h1}', json={'field': 'agent', 'value': 'dot'}).status_code == 200
    dot_row = next(r for r in client.get('/api/wechat-bots').json()['rows'] if r['id'] == h1)
    assert dot_row['values']['agent'] == 'dot' and dot_row['model'] == 'Codex Dot（跟随你的 Dot）'
    assert listed['group_settings'] == {'甲': {'trigger_mode': 'mention'}}
    assert next(r for r in listed['rows'] if r['id'] == h1)['values']['trigger_mode'] == 'all'
    assert 'overrides' not in next(r for r in listed['rows'] if r['id'] == h1)
    assert client.put('/api/wechat-bots/groups/settings',
                      json={'group': '甲', 'field': 'trigger_mode', 'value': 'mention'}).status_code == 200
    assert raw(root, 'direct', 'h1')['trigger_mode'] == 'mention'
    assert client.put('/api/wechat-bots/groups/rename', json={'old': '甲', 'new': '乙'}).status_code == 200
    assert client.put('/api/wechat-bots/groups/rename', json={'old': '甲', 'new': '丙'}).status_code == 400
    assert client.delete('/api/wechat-bots/groups', params={'name': '乙'}).json() == {'ungrouped': 1}


def test_peer_edit_resets_session_and_rejects_dot(root, monkeypatch):
    monkeypatch.setattr(overview, 'lingnet_peers', lambda: [{'value': 'peer-a', 'label': 'CodeHub'}])
    before = raw(root, 'direct', 'h1').get('session_id')
    overview.update_entry(root, rid('direct', 'h1'), 'peer', 'peer-a')
    assert raw(root, 'direct', 'h1')['peer'] == 'peer-a'
    assert raw(root, 'direct', 'h1')['session_id'] != before
    assert rows(root)[rid('direct', 'h1')]['values']['peer'] == 'peer-a'
    with pytest.raises(overview.EditError):
        overview.update_entry(root, rid('direct', 'h2'), 'peer', 'unknown')
    overview.update_entry(root, rid('direct', 'h1'), 'agent', 'dot')
    assert raw(root, 'direct', 'h1')['peer'] == ''  # Dot 不转交
    with pytest.raises(overview.EditError):
        overview.update_entry(root, rid('direct', 'h1'), 'peer', 'peer-a')
    overview.assign_group(root, [rid('direct', 'h2')], '转交')
    assert overview.set_group_setting(root, '转交', 'peer', 'peer-a')['failed'] == []
    assert raw(root, 'direct', 'h2')['peer'] == 'peer-a'
