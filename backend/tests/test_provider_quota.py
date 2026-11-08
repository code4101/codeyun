from backend.core import provider_quota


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
