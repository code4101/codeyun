import datetime as dt

import pytest

from backend.core.ai.providers import hahamodel_retirement as monitor


def test_zero_usage_is_observed_and_new_charges_fail_without_rewriting_history(tmp_path, monkeypatch):
    from backend.core.ai.providers import hahamodel_usage as usage
    monkeypatch.setattr(monitor, 'retirement_path', lambda: tmp_path / 'retirement.json')
    monkeypatch.setattr(usage, 'load_hahamodel_snapshot', lambda: {
        'observed_at': '2026-11-08T12:00:00+08:00',
        'payload': {'available': True, 'source': 'account', 'used_total': 15000}})
    now = dt.datetime.fromisoformat('2026-11-08T12:01:00+08:00')
    first = monitor.start_retirement_monitor(now=now)
    assert not monitor.monitor_expired(now + dt.timedelta(days=6))
    assert monitor.monitor_expired(now + dt.timedelta(days=7))
    monitor.record_retirement_observation({'source': 'account', 'used_total': 15000}, now)
    assert monitor.read_retirement_monitor()['status'] == 'zero_usage'
    with pytest.raises(RuntimeError, match='新增消耗'):
        monitor.record_retirement_observation({'source': 'account', 'used_total': 15001}, now)
    saved = monitor.read_retirement_monitor()
    assert saved['baseline_used_total'] == 15000
    assert saved['observations'][-1]['delta_since_shutdown'] == 1
    assert saved['status'] == 'unexpected_usage'
    assert monitor.start_retirement_monitor(now=now)['baseline_used_total'] == first['baseline_used_total']
    with pytest.raises(RuntimeError, match='新增消耗'):
        monitor.record_retirement_observation({'source': 'account', 'used_total': 15000.0001}, now)
    with pytest.raises(RuntimeError, match='累计用量下降'):
        monitor.record_retirement_observation({'source': 'account', 'used_total': 14999}, now)


def test_expired_monitor_does_not_contact_provider(tmp_path, monkeypatch):
    from backend.core.ai.providers import hahamodel_usage as usage
    monkeypatch.setattr(monitor, 'retirement_path', lambda: tmp_path / 'retirement.json')
    monitor._save({'until': '2026-11-15T00:00:00+08:00'})
    monkeypatch.setattr(usage, 'load_hahamodel_snapshot', lambda: {'payload': {'available': True}})
    monkeypatch.setattr(usage, 'read_hahamodel_usage', lambda **kw: pytest.fail('expired monitor must not contact provider'))
    assert usage.collect_hahamodel_usage_snapshot(now=dt.datetime.fromisoformat('2026-11-16T00:00:00+08:00'))['skipped']


def test_disabled_cc_does_not_spawn_a_cli(tmp_path, monkeypatch):
    from backend.core.agents import cli, policy
    config = policy.load_config()
    config['resources']['cc']['enabled'] = False
    monkeypatch.setattr(cli, 'load_config', lambda: config)
    monkeypatch.setattr(cli, '_run_cli', lambda *a, **kw: pytest.fail('disabled CC must not launch'))
    assert cli.run_agent(resource='cc', prompt='noop', directory=tmp_path)['status'] == 'disabled'


def test_disabled_cc_rejects_background_work_before_creating_incident(tmp_path, monkeypatch):
    from backend.core.agents import background, policy
    from backend.core.agents.contracts import AgentTaskRequest
    config = policy.load_config()
    config['resources']['cc']['enabled'] = False
    monkeypatch.setattr(policy, 'load_config', lambda: config)
    monkeypatch.setattr(background, 'incident_root', lambda *a, **kw: pytest.fail('disabled CC must not enqueue work'))
    request = AgentTaskRequest('disabled probe', 'no inference', 'no process', pair='cc', mode='smoke')
    with pytest.raises(ValueError):
        background.dispatch_claude(request, workspace_dir=tmp_path)
