from backend.core.ai.providers import quota as provider_quota
import datetime as dt


def test_selected_resource_maps_account_and_api_separately(monkeypatch):
    calls = []
    monkeypatch.setattr(provider_quota, 'read_quota_data', lambda provider: calls.append(provider) or {})
    resources = [
        {'id': 'openai-key', 'label': 'OpenAI', 'base_url': 'https://api.openai.com/v1'},
        {'id': 'ds-key', 'label': 'DeepSeek', 'base_url': 'https://api.deepseek.com'},
        {'id': 'go-key', 'label': 'Go', 'base_url': 'https://opencode.ai/zen/go/v1'},
        {'id': 'custom-key', 'label': 'Other', 'base_url': 'https://openai.example.org'},
    ]
    for rid in ['account:codex', 'openai-key', 'ds-key', 'go-key', 'custom-key']:
        assert provider_quota.resource_quota(rid, resources)['resource'] == rid
    assert calls == ['codex', 'openai', 'deepseek', 'opencode', '']
    assert provider_quota.resource_quota('account:claude-code', resources) is None
    assert provider_quota.resource_quota('missing', resources) is None


def test_missing_observation_is_stale(monkeypatch):
    monkeypatch.setattr(provider_quota, 'read_quota_data', lambda _: {'groups': []})
    result = provider_quota.resource_quota('account:codex', [])
    assert result['stale'] is True
    assert result['scope'] == '账号'


def test_manual_switch_reuses_recent_snapshot(monkeypatch):
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    monkeypatch.setattr(provider_quota, 'read_quota_data', lambda _: {'balance': 10, 'observed_at': now})
    calls = []
    monkeypatch.setattr('backend.core.ai.providers.openai_credit_usage.collect_openai_credit_snapshot', lambda: calls.append(1))
    resources = [{'id': 'api-key', 'base_url': 'https://api.openai.com/v1'}]
    assert provider_quota.refresh_resource_quota('api-key', resources)['data']['balance'] == 10
    assert calls == []


def test_forced_refresh_deduplicates_across_same_provider(monkeypatch):
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    monkeypatch.setattr(provider_quota, 'read_quota_data', lambda _: {'balance': 0, 'observed_at': now})
    monkeypatch.setattr(provider_quota, '_refresh_attempts', {})
    calls = []
    monkeypatch.setattr('backend.core.ai.providers.openai_credit_usage.collect_openai_credit_snapshot', lambda: calls.append(1))
    resources = [{'id': rid, 'base_url': 'https://api.openai.com/v1'} for rid in ('a', 'b')]
    provider_quota.refresh_resource_quota('a', resources, force=True)
    provider_quota.refresh_resource_quota('b', resources, force=True)
    assert calls == [1]


def test_opencode_resource_reads_its_own_credential(monkeypatch):
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    calls = []
    monkeypatch.setattr(provider_quota, 'read_quota_data', lambda provider: calls.append(provider) or {'observed_at': now})
    monkeypatch.setattr(provider_quota, '_quota_cache', {})
    monkeypatch.setattr(
        'backend.core.ai.providers.opencode_usage.find_opencode_go_account',
        lambda resource_id: {'credential_id': 'google-branch'} if resource_id == 'go1' else None,
    )
    resources = [{'id': 'go1', 'label': 'OpenCode Go1', 'base_url': 'https://opencode.ai/inference/go/openai/v1'}]

    result = provider_quota.resource_quota('go1', resources)

    assert result['provider'] == 'opencode'
    assert calls == ['opencode:google-branch']
    assert result['stale'] is False
