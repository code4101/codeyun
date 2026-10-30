"""微信机器人页：分组即归属、组头设置下级继承、单条单独设置与恢复跟组。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.core.messaging import wechat_bot_overview as overview


@pytest.fixture
def root(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setattr(overview, '_validate', lambda root, kind, data: None)  # 两体系校验器另有测试
    (tmp_path / 'config.json').write_text(json.dumps({'hooks': [
        {'key': 'h1', 'name': '旧群一', 'account_id': 'wxid_a', 'chat_id': '1@chatroom', 'kind': 'group',
         'processor': 'codex', 'trigger_mode': 'follow', 'follow_minutes': 10, 'trigger_manual': False},
        {'key': 'h2', 'name': '旧群二', 'account_id': 'wxid_a', 'chat_id': '2@chatroom', 'kind': 'group',
         'processor': 'codex', 'trigger_mode': 'all', 'follow_minutes': 10, 'trigger_manual': False},
    ]}, ensure_ascii=False), encoding='utf-8')
    (tmp_path / 'direct.json').write_text(json.dumps({'chats': [
        {'key': 'd1', 'title': '直连群', 'account_id': 'wxid_a', 'chat_id': '3@chatroom', 'kind': 'group',
         'agent': 'cc', 'trigger_mode': 'follow', 'follow_minutes': 10, 'trigger_manual': False, 'cwd': ''},
        {'key': 'd2', 'title': '直连私聊', 'account_id': 'wxid_a', 'chat_id': 'wxid_b', 'kind': 'private',
         'agent': 'cc', 'trigger_mode': 'all', 'follow_minutes': 10, 'trigger_manual': False, 'cwd': ''},
    ]}, ensure_ascii=False), encoding='utf-8')
    return tmp_path


def rid(kind: str, key: str) -> str:
    return overview.entry_id(kind, key)


def raw(root: Path, kind: str, key: str) -> dict:
    name, list_key = ('config.json', 'hooks') if kind == 'legacy' else ('direct.json', 'chats')
    data = json.loads((root / name).read_text(encoding='utf-8'))
    return next(e for e in data[list_key] if e['key'] == key)


def rows(root: Path) -> dict[str, dict]:
    annotated = overview.annotate_rows(overview._current_rows(root), overview.load_group_settings(root))
    return {r['id']: r for r in annotated}


def test_new_empty_group_is_listed_in_saved_order(root):
    overview.save_group_order(root, ['空组'])
    assert overview.group_sequence(overview._current_rows(root), overview.load_group_order(root)) == ['空组', '']


def test_assign_group_batch_and_inherit_existing_group_settings(root):
    overview.save_group_order(root, ['值班'])
    overview.set_group_setting(root, '值班', 'trigger_mode', 'mention')
    ids = [rid('legacy', 'h1'), rid('direct', 'd1'), rid('direct', 'd2')]
    result = overview.assign_group(root, ids, '值班', reload=lambda: True)
    assert result['moved'] == 3 and result['failed'] == []
    assert raw(root, 'legacy', 'h1')['group'] == '值班'
    assert raw(root, 'legacy', 'h1')['trigger_mode'] == 'mention'
    assert raw(root, 'legacy', 'h1')['trigger_manual'] is True  # 组值是手动值：人数变化不再覆盖
    assert raw(root, 'direct', 'd1')['trigger_mode'] == 'mention'
    assert raw(root, 'direct', 'd2')['trigger_mode'] == 'all'  # 直连私聊固定全收，不跟组档位
    assert raw(root, 'direct', 'd2')['trigger_manual'] is False


def test_group_change_follows_but_keeps_individual_override(root):
    ids = [rid('legacy', 'h1'), rid('legacy', 'h2')]
    overview.assign_group(root, ids, '组A')
    overview.set_group_setting(root, '组A', 'trigger_mode', 'follow')
    assert raw(root, 'legacy', 'h2')['trigger_mode'] == 'follow'  # 组上首次设值：全组跟组
    overview.update_entry(root, rid('legacy', 'h2'), 'trigger_mode', 'all')  # 单条手动改
    assert rows(root)[rid('legacy', 'h2')]['overrides'] == ['trigger_mode']
    overview.set_group_setting(root, '组A', 'trigger_mode', 'mention')
    assert raw(root, 'legacy', 'h1')['trigger_mode'] == 'mention'
    assert raw(root, 'legacy', 'h2')['trigger_mode'] == 'all'  # 单独设置的保留
    overview.reset_to_group(root, rid('legacy', 'h2'), 'trigger_mode')
    assert raw(root, 'legacy', 'h2')['trigger_mode'] == 'mention'
    assert rows(root)[rid('legacy', 'h2')]['overrides'] == []


def test_agent_and_processor_apply_to_their_own_system(root):
    overview.assign_group(root, [rid('legacy', 'h1'), rid('direct', 'd1')], '混合')
    reloads = []
    result = overview.set_group_setting(root, '混合', 'agent', 'cx', reload=lambda: reloads.append(1) or True)
    assert raw(root, 'direct', 'd1')['agent'] == 'cx' and 'agent' not in raw(root, 'legacy', 'h1')
    assert result['applied'] == 1 and not reloads  # 直连每轮重读，不重载
    processor = next(p for p in overview.edit_options()['legacy']['processor'] if p != 'codex')
    overview.set_group_setting(root, '混合', 'processor', processor, reload=lambda: reloads.append(1) or True)
    assert raw(root, 'legacy', 'h1')['processor'] == processor and reloads == [1]


def test_clearing_group_setting_keeps_member_values(root):
    overview.assign_group(root, [rid('legacy', 'h1')], '组A')
    overview.set_group_setting(root, '组A', 'follow_minutes', 30)
    overview.set_group_setting(root, '组A', 'follow_minutes', None)
    assert overview.load_group_settings(root) == {}
    assert raw(root, 'legacy', 'h1')['follow_minutes'] == 30


def test_rename_and_delete_group(root):
    overview.assign_group(root, [rid('legacy', 'h1')], '旧名')
    overview.set_group_setting(root, '旧名', 'trigger_mode', 'mention')
    overview.rename_group(root, '旧名', '新名')
    assert raw(root, 'legacy', 'h1')['group'] == '新名'
    assert overview.load_group_settings(root) == {'新名': {'trigger_mode': 'mention'}}
    assert overview.load_group_order(root) == ['新名']
    with pytest.raises(overview.EditError):
        overview.rename_group(root, '不存在', 'x')
    overview.delete_group(root, '新名')
    assert 'group' not in raw(root, 'legacy', 'h1')
    assert raw(root, 'legacy', 'h1')['trigger_mode'] == 'mention'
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
    from backend.api import wechat_bots as api
    monkeypatch.setattr(overview, 'default_root', lambda: root)
    monkeypatch.setattr(api, 'default_rows', lambda: overview._current_rows(root))
    app = FastAPI()
    app.include_router(api.router, prefix='/api/wechat-bots')
    for dep in api.router.dependencies:
        app.dependency_overrides[dep.dependency] = lambda: None
    client = TestClient(app)
    h1 = rid('legacy', 'h1')
    assert client.put('/api/wechat-bots/group-order', json={'groups': ['甲']}).status_code == 200
    assert client.put('/api/wechat-bots/groups/settings',
                      json={'group': '甲', 'field': 'trigger_mode', 'value': 'mention'}).status_code == 200
    assert client.patch(f'/api/wechat-bots/{h1}', json={'field': 'group', 'value': '甲'}).json()['moved'] == 1
    assert raw(root, 'legacy', 'h1')['trigger_mode'] == 'mention'  # 单条改组也跟组
    client.patch(f'/api/wechat-bots/{h1}', json={'field': 'trigger_mode', 'value': 'all'})
    listed = client.get('/api/wechat-bots').json()
    assert listed['group_settings'] == {'甲': {'trigger_mode': 'mention'}}
    assert next(r for r in listed['rows'] if r['id'] == h1)['overrides'] == ['trigger_mode']
    assert client.post(f'/api/wechat-bots/{h1}/follow-group', json={'field': 'trigger_mode'}).status_code == 200
    assert client.put('/api/wechat-bots/groups/rename', json={'old': '甲', 'new': '乙'}).status_code == 200
    assert client.put('/api/wechat-bots/groups/rename', json={'old': '甲', 'new': '丙'}).status_code == 400
    assert client.delete('/api/wechat-bots/groups', params={'name': '乙'}).json() == {'ungrouped': 1}
