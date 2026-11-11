from types import SimpleNamespace
from pathlib import Path
from backend.core.messaging import wechat_agent as agent
from pyxllib.autogui import weixin4_instrumentation as provider


def test_observation_never_enumerates_handles(monkeypatch):
    process = SimpleNamespace(pid=12, name=lambda: 'Weixin.exe', create_time=lambda: 1,
        memory_maps=lambda: [SimpleNamespace(path=str(Path('C:/xwechat_files/wxid_bot_abcd/db_storage/contact/contact.db')))],
        open_files=lambda: (_ for _ in ()).throw(AssertionError('must not scan handles')))
    monkeypatch.setattr(provider.psutil, 'process_iter', lambda: [process])
    result = provider.observe_live_accounts()
    assert result['accounts'][0]['account_id'] == 'wxid_bot'
    assert result['pids'] == [12] and not result['errors']
    assert result['mapping_evidence'] == [{'pid': 12, 'mapped_regions': 1,
        'profile_mappings': 1, 'business_database_roots': 1}]


def test_cached_profile_evidence_does_not_become_an_online_account(monkeypatch):
    process = SimpleNamespace(pid=12, name=lambda: 'Weixin.exe', create_time=lambda: 1,
        memory_maps=lambda: [SimpleNamespace(path='C:/xwechat_files/wxid_bot_abcd/db_storage/MMKV/cache'),
                            SimpleNamespace(path='C:/xwechat_files/all_users/login/wxid_bot/key_info.db-shm')],
        open_files=lambda: (_ for _ in ()).throw(AssertionError('must not scan handles')))
    monkeypatch.setattr(provider.psutil, 'process_iter', lambda: [process])
    result = provider.observe_live_accounts()
    assert result['accounts'] == []
    assert result['mapping_evidence'] == [{'pid': 12, 'mapped_regions': 2,
        'profile_mappings': 2, 'business_database_roots': 0}]
    assert 'wxid_bot' not in str(result)  # operational summary contains no profile paths


def test_native_health_caches_evidence_and_rechecks_config(monkeypatch):
    monkeypatch.setattr(agent, '_native_transport_cache', None)
    calls = []
    def observe():
        calls.append(True)
        return {'accounts': [{'account_id': 'bot', 'pid': 1}], 'pids': [1], 'errors': []}
    monkeypatch.setattr(provider, 'observe_live_accounts', observe)
    monkeypatch.setattr(agent, 'load_config', lambda: {'accounts': ['bot']})
    assert agent.native_transport_status()['state'] == 'present'
    monkeypatch.setattr(agent, 'load_config', lambda: {'accounts': ['other']})
    assert agent.native_transport_status()['unverified_accounts'] == ['other']
    assert calls == [True]


def test_ambiguous_process_never_proves_account_identity(monkeypatch):
    monkeypatch.setattr(agent, '_native_transport_cache', None)
    monkeypatch.setattr(agent, 'load_config', lambda: {'accounts': ['bot']})
    monkeypatch.setattr(provider, 'observe_live_accounts', lambda: {
        'accounts': [{'account_id': 'bot', 'pid': 1}, {'account_id': 'old', 'pid': 1}],
        'pids': [1], 'errors': []})
    assert agent.native_transport_status()['unverified_accounts'] == ['bot']
