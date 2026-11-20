import datetime as dt

import pytest

from backend.core.codex import weekly_quota as quota


def test_failure_keeps_reading_and_survives_get_until_success(tmp_path, monkeypatch):
    path = tmp_path / 'quota.json'
    monkeypatch.setattr(quota, 'get_codex_quota_snapshot_path', lambda: path)
    observed = dt.datetime(2026, 11, 11, 16)
    quota.save_codex_quota_snapshot([{'id': 'codex'}], observed)
    def fail():
        raise RuntimeError('connection failed')
    monkeypatch.setattr(quota, 'read_codex_quota_groups', fail)
    with pytest.raises(RuntimeError):
        quota.collect_codex_quota_snapshot(now=observed + dt.timedelta(hours=2))
    saved = quota.load_codex_quota_snapshot()
    assert saved['observed_at'] == observed.isoformat()
    assert saved['groups'] == [{'id': 'codex'}]
    assert quota.codex_quota_snapshot_warning(saved) == 'connection failed'
    quota.save_codex_quota_snapshot([{'id': 'codex'}], observed + dt.timedelta(hours=3))
    assert quota.codex_quota_snapshot_warning(quota.load_codex_quota_snapshot(), now=observed + dt.timedelta(hours=3)) == ''


def test_stopped_scheduler_cannot_leave_old_data_without_warning():
    observed = dt.datetime(2026, 11, 11, 16)
    saved = {'observed_at': observed.isoformat()}
    assert quota.codex_quota_snapshot_warning(saved, now=observed + dt.timedelta(hours=2)) == ''
    assert '历史快照' in quota.codex_quota_snapshot_warning(saved, now=observed + dt.timedelta(hours=4))


def test_cached_quota_get_exposes_collection_failure_to_status_dot(monkeypatch):
    from backend.api.routes.codex import codex_setup as api
    monkeypatch.setattr(api, '_ensure_codex_setup_access', lambda user: None)
    monkeypatch.setattr(api, 'load_codex_quota_snapshot', lambda: {
        'observed_at': '2026-11-11T16:00:14',
        'groups': [{'id': 'codex', 'name': '通用使用限额', 'windows': []}],
        'last_error': 'connection failed',
    })
    monkeypatch.setattr(api, 'list_codex_weekly_quota_snapshots', lambda: [])
    result = api.get_codex_quota(current_user=None)
    assert result.error == 'connection failed'
    assert result.observed_at == '2026-11-11T16:00:14'
    assert result.groups[0].id == 'codex'
