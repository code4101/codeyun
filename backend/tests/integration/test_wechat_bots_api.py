"""Robot management uses direct chats only; retired hooks never reappear as active rows."""
import json
from contextlib import contextmanager

import pytest

from backend.api.routes.messaging import wechat_bots
from backend.app import app
from backend.core.access.auth import get_current_user_from_token, get_optional_current_user_from_token
from backend.core.messaging import wechat_bot_overview as overview
from backend.core.messaging.wechat_direct.config import create_chat
from backend.core.messaging.wechat_direct.store import DirectStore
from backend.models import User


def _root(tmp_path, monkeypatch):
    from backend.core.messaging import wechat_agent
    root = tmp_path / 'wechat-agent'
    root.mkdir()
    monkeypatch.setattr(wechat_agent, 'agent_root', lambda: root)
    account = wechat_agent.ATTENDANCE_ACCOUNT
    chats = [create_chat(account, f'{number}@chatroom', name, bot_name='机器人',
                         cwd=str(tmp_path), owner=wechat_agent.OWNER_ACCOUNT, member_count=8)
             for number, name in [(111, '通用群'), (222, '通用群2'), (333, '直连')]]
    chats[-1]['follow_minutes'] = 6
    legacy = {'enabled': True, 'accounts': [account], 'hooks': [], 'zz_extra': {'keep': [1, 2]}}
    (root / 'config.json').write_text(json.dumps(legacy), encoding='utf-8')
    (root / 'direct.json').write_text(json.dumps({'chats': chats, 'model': None}), encoding='utf-8')
    codex = tmp_path / 'config.toml'
    codex.write_text('model = "gpt-y"\napi_key = "sk-secret"\n', encoding='utf-8')
    return root, codex


def _rows(root, codex):
    rows = overview.build_rows(root, codex_config=codex)
    return {r['name']: r['id'] for r in rows}, rows


@contextmanager
def _user(superuser=True):
    user = User(id=1, username='admin', hashed_password='pw', is_active=True, is_superuser=superuser)
    dependencies = (get_current_user_from_token, get_optional_current_user_from_token)
    previous = {dep: app.dependency_overrides.get(dep) for dep in dependencies}
    try:
        for dep in dependencies:
            app.dependency_overrides[dep] = lambda: user
        yield
    finally:
        for dep, value in previous.items():
            if value is None:
                app.dependency_overrides.pop(dep, None)
            else:
                app.dependency_overrides[dep] = value


def test_build_rows_excludes_retired_hooks_and_secrets(tmp_path, monkeypatch):
    root, codex = _root(tmp_path, monkeypatch)
    (root / 'config.json').write_text(json.dumps({'hooks': [{'key': 'retired', 'name': '旧 CC 群',
        'processor': 'claude', 'api_key': 'legacy-secret'}]}), encoding='utf-8')
    _, rows = _rows(root, codex)
    assert [r['name'] for r in rows] == ['通用群', '通用群2', '直连']
    assert all(r['agent'] == 'cx' and r['model'] == 'GPT（gpt-y）' for r in rows)
    assert rows[-1]['router'] == '跟聊判断 qwen3.5:4b（6 分钟）'
    dumped = json.dumps(rows)
    assert 'sk-secret' not in dumped and 'legacy-secret' not in dumped and 'claude' not in dumped


def test_build_rows_tolerates_missing_files(tmp_path):
    assert overview.build_rows(tmp_path / 'missing', codex_config=tmp_path / 'missing.toml') == []


def test_wechat_bots_api_requires_admin(client, tmp_path, monkeypatch):
    root, codex = _root(tmp_path, monkeypatch)
    monkeypatch.setattr(overview, 'default_rows', lambda: overview.build_rows(root, codex_config=codex))
    with _user():
        response = client.get('/api/wechat-bots')
        xlsx = client.get('/api/wechat-bots/xlsx')
    with _user(False):
        denied = client.get('/api/wechat-bots')
    assert response.status_code == 200 and len(response.json()['rows']) == 3
    assert xlsx.status_code == 200 and xlsx.content[:2] == b'PK'
    assert denied.status_code == 403


def test_update_entry_changes_one_field_without_reloading_or_touching_legacy(tmp_path, monkeypatch):
    root, codex = _root(tmp_path, monkeypatch)
    ids, _ = _rows(root, codex)
    legacy = (root / 'config.json').read_bytes()
    before = json.loads((root / 'direct.json').read_text(encoding='utf-8'))
    reloads = []
    assert overview.update_entry(root, ids['通用群'], 'trigger_mode', 'follow') == {'changed': False}
    assert overview.update_entry(root, ids['通用群'], 'trigger_mode', 'mention',
        reload=lambda: reloads.append(1)) == {'changed': True}
    before['chats'][0].update(trigger_mode='mention', trigger_manual=True)
    assert json.loads((root / 'direct.json').read_text(encoding='utf-8')) == before
    assert (root / 'config.json').read_bytes() == legacy and not reloads
    session = before['chats'][-1]['session_id']
    overview.update_entry(root, ids['直连'], 'agent', 'dot')
    after = json.loads((root / 'direct.json').read_text(encoding='utf-8'))
    assert after['chats'][-1]['agent'] == 'dot' and after['chats'][-1]['session_id'] != session


def test_invalid_updates_are_atomic_and_busy_runtime_cannot_switch(tmp_path, monkeypatch):
    root, codex = _root(tmp_path, monkeypatch)
    ids, _ = _rows(root, codex)
    original = (root / 'direct.json').read_bytes()
    for field, value in [('agent', 'cc'), ('agent', 'codex'), ('enabled', 'yes'),
                         ('follow_minutes', 0), ('wake_minutes', 6), ('cwd', str(tmp_path / 'missing'))]:
        with pytest.raises(overview.EditError):
            overview.update_entry(root, ids['直连'], field, value)
    assert (root / 'direct.json').read_bytes() == original
    store = DirectStore(root / 'direct.sqlite')
    store.ensure_chat('direct-333', 0)
    store.begin_turn('direct-333', session_id='s', seqs=[1], through_seq=1, prompt='task')
    with pytest.raises(overview.EditError, match='正在处理'):
        overview.update_entry(root, ids['直连'], 'agent', 'dot')


def test_order_covers_all_current_direct_rows(tmp_path, monkeypatch):
    root, codex = _root(tmp_path, monkeypatch)
    ids, _ = _rows(root, codex)
    legacy = (root / 'config.json').read_bytes()
    overview.save_order(root, [ids['直连'], ids['通用群2'], ids['通用群']])
    assert [r['name'] for r in _rows(root, codex)[1]] == ['直连', '通用群2', '通用群']
    assert (root / 'config.json').read_bytes() == legacy
    with pytest.raises(overview.EditError):
        overview.save_order(root, [ids['直连']])


def test_wechat_bots_write_api(client, tmp_path, monkeypatch):
    root, codex = _root(tmp_path, monkeypatch)
    ids, _ = _rows(root, codex)
    monkeypatch.setattr(overview, 'default_root', lambda: root)
    with _user():
        bad = client.patch(f"/api/wechat-bots/{ids['直连']}", json={'field': 'agent', 'value': 'cc'})
        ok = client.patch(f"/api/wechat-bots/{ids['直连']}", json={'field': 'enabled', 'value': False})
        order = client.put('/api/wechat-bots/order', json={'ids': list(ids.values())})
    assert bad.status_code == 400 and 'agent' in bad.json()['detail']
    assert ok.status_code == 200 and ok.json() == {'changed': True}
    assert order.status_code == 200


def test_group_edit_keeps_legacy_untouched_and_validates_names(tmp_path, monkeypatch):
    root, codex = _root(tmp_path, monkeypatch)
    ids, _ = _rows(root, codex)
    before = (root / 'config.json').read_bytes()
    overview.update_entry(root, ids['通用群'], 'group', ' 考勤 ')
    assert overview.update_entry(root, ids['通用群'], 'group', '考勤') == {'changed': False}
    assert _rows(root, codex)[1][0]['group'] == '考勤'
    overview.update_entry(root, ids['通用群'], 'group', '')
    assert 'group' not in json.loads((root / 'direct.json').read_text(encoding='utf-8'))['chats'][0]
    for bad in ['长' * 41, 3]:
        with pytest.raises(overview.EditError):
            overview.update_entry(root, ids['直连'], 'group', bad)
    assert (root / 'config.json').read_bytes() == before


def test_group_order_and_export(tmp_path, monkeypatch):
    root, codex = _root(tmp_path, monkeypatch)
    ids, _ = _rows(root, codex)
    overview.update_entry(root, ids['通用群'], 'group', '凡修')
    overview.update_entry(root, ids['直连'], 'group', '考勤')
    overview.save_group_order(root, ['考勤', '凡修'])
    _, rows = _rows(root, codex)
    assert [r['name'] for r in overview.grouped_rows(rows, overview.load_group_order(root))] == ['直连', '通用群', '通用群2']
    assert overview.rows_to_xlsx(rows)[:2] == b'PK'
    for bad in [['考勤', '考勤'], [''], '考勤']:
        with pytest.raises(overview.EditError):
            overview.save_group_order(root, bad)
    assert overview.load_group_order(root) == ['考勤', '凡修']
