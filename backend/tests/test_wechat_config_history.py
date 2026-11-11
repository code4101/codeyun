"""Configuration mistakes must be recoverable without transcripts or guessed robot settings."""
import json

import pytest

from backend.core.messaging import wechat_agent, wechat_bot_overview as overview
from backend.core.messaging.wechat_direct import config


@pytest.fixture
def registry(tmp_path, monkeypatch):
    monkeypatch.setattr(wechat_agent, 'load_config', lambda: {'hooks': []})
    chat = config.create_chat('wxid_robot', '123@chatroom', '原群名', bot_name='管家',
                              cwd=str(tmp_path), owner='wxid_owner', role='原职责', member_count=8)
    return config.save_config({'chats': [chat], 'model': None})


def test_exact_registry_restore_preserves_role_session_and_runtime(registry):
    retained = config.snapshot_config()
    modified = json.loads(json.dumps(registry))
    modified['chats'][0].update(title='错误名称', role='错误职责', session_id='00000000-0000-4000-8000-000000000001')
    config.save_config(modified, expected_config=registry)
    restored = config.restore_config_snapshot(retained['id'], expected_config=config.load_config())
    assert restored == registry == config.load_config()
    assert len(config.list_config_snapshots()) == 2


def test_management_edits_share_the_same_previous_version_archive(registry):
    chat = registry['chats'][0]
    root = config.config_path().parent
    overview.update_entry(root, overview.entry_id('direct', chat['key']), 'enabled', False)
    snapshots = config.list_config_snapshots()
    assert len(snapshots) == 1
    assert config.load_config()['chats'][0]['enabled'] is False
    assert config.restore_config_snapshot(snapshots[0]['id']) == registry


def test_history_is_bounded_and_identical_save_is_a_no_op(registry, monkeypatch):
    monkeypatch.setattr(config, 'CONFIG_HISTORY_LIMIT', 3)
    for index in range(6):
        latest = config.load_config()
        latest['chats'][0]['title'] = f'群名{index}'
        config.save_config(latest)
    config.snapshot_config()
    before = config.config_path().stat().st_mtime_ns
    history = config.list_config_snapshots()
    assert len(history) == 3
    config.save_config(config.load_config())
    assert config.config_path().stat().st_mtime_ns == before
    assert config.list_config_snapshots() == history


def test_backup_failure_keeps_original_registry_intact(registry):
    original = config.config_path().read_bytes()
    (config.config_path().parent / 'direct-history').write_text('not a directory', encoding='utf-8')
    modified = config.load_config()
    modified['chats'][0]['role'] = 'new role'
    with pytest.raises(OSError):
        config.save_config(modified)
    assert config.config_path().read_bytes() == original


def test_corrupt_snapshot_cannot_replace_the_live_registry(registry):
    retained = config.snapshot_config()
    path = config.config_path().parent / 'direct-history' / (retained['id'] + '.json')
    path.write_text('{}', encoding='utf-8')
    with pytest.raises(ValueError, match='校验失败'):
        config.restore_config_snapshot(retained['id'])
    assert config.load_config() == registry


def test_optimistic_write_checks_locked_file_independently_of_read_adapter(registry, monkeypatch):
    original = config.config_path().read_bytes()
    fake = json.loads(json.dumps(registry))
    fake['chats'][0]['role'] = 'stale or mocked view'
    monkeypatch.setattr(config, 'load_config', lambda: fake)
    with pytest.raises(RuntimeError, match='已被其他操作更新'):
        config.save_config(fake, expected_config=fake)
    assert config.config_path().read_bytes() == original
