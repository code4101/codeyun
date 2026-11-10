"""Quota collection chooses one CLI runtime and makes one account request."""
from backend.core.codex import weekly_quota as quota


def test_quota_uses_cli_runtime_once_with_chatgpt_auth(monkeypatch):
    calls = []
    monkeypatch.setattr(quota, 'resolve_codex_executable', lambda: 'installed-cli.exe')
    def read(**kwargs):
        calls.append(kwargs)
        return {'rateLimits': {'primary': {'usedPercent': 54, 'windowDurationMins': 10080}}}
    monkeypatch.setattr(quota, 'read_codex_rate_limits', read)
    groups = quota.read_codex_quota_groups()
    assert len(calls) == 1
    assert calls[0]['executable'] == 'installed-cli.exe'
    assert calls[0]['config_overrides'] == quota.CODEX_CHATGPT_AUTH_OVERRIDE
    assert groups[0]['windows'][0]['remaining_percent'] == 46
