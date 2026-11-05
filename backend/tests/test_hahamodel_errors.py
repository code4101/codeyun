import datetime as dt

import pytest

from backend.core import hahamodel_errors as errors

TZ = dt.timezone(dt.timedelta(hours=8))
START = dt.datetime(2026, 11, 3, tzinfo=TZ)
END = START + dt.timedelta(days=2)


def row(day, content='status_code=499, closed', key='claude'):
    return {'created_at': int((START + dt.timedelta(days=day)).timestamp()),
            'type': 5, 'content': content, 'token_name': key}


def test_closed_day_boundaries_and_categories_without_raw_content():
    captured = []
    def get(path):
        captured.append(path)
        return {'total': 3, 'page': 1, 'items': [row(0), row(0, 'timeout secret', 'other-key'), row(1, 'status_code=500')]}
    result = errors.aggregate_error_pages(get, start=START, end=END)
    assert result[0] == {'date': '2026-11-03', 'total': 2, 'categories': {'http_499': 1, 'timeout': 1}, 'keys': {'claude': 1, 'other': 1}}
    assert result[1]['total'] == 1
    assert 'secret' not in str(result)
    assert f'end_timestamp={int(END.timestamp()) - 1}' in captured[0]
    assert '&p=1&' in captured[0]


@pytest.mark.parametrize('data', [
    {'total': 2, 'items': []},
    {'total': 0, 'items': [row(0)]},
    {'total': 1, 'items': [row(2)]},
    {'total': 1, 'items': [{**row(0), 'type': 2}]},
    {'total': 1, 'page': 0, 'items': [row(0)]},
])
def test_incomplete_or_wrong_range_never_becomes_zero(data):
    with pytest.raises(ValueError):
        errors.aggregate_error_pages(lambda _: data, start=START, end=END)


def test_one_based_pagination_and_total_changes():
    paths = []
    def get(path):
        paths.append(path)
        return {'total': 101, 'page': len(paths), 'items': [row(0)] * (100 if len(paths) == 1 else 1)}
    result = errors.aggregate_error_pages(get, start=START, end=END)
    assert result[0]['total'] == 101
    assert '&p=2&' in paths[1]
    assert result[1]['total'] == 0


def test_collection_catches_up_and_failed_read_keeps_success(tmp_path, monkeypatch):
    monkeypatch.setattr(errors, 'error_history_path', lambda: tmp_path / 'errors.json')
    calls = []
    def fetch(**kw):
        calls.append(kw)
        days = []
        day = kw['start']
        while day < kw['end']:
            days.append({'date': day.date().isoformat(), 'total': 7, 'categories': {'other': 7}, 'keys': {'claude': 7}})
            day += dt.timedelta(days=1)
        return {'error_days': days}
    monkeypatch.setattr(errors, 'fetch_hahamodel_browser_account', fetch)
    first = errors.collect_hahamodel_errors(now=END)
    assert len(first['days']) == 14
    assert first['days'][-1]['date'] == '2026-11-04'
    errors.collect_hahamodel_errors(now=END + dt.timedelta(days=3))
    assert calls[-1]['start'].date().isoformat() == '2026-11-04'
    previous = errors.read_hahamodel_errors()
    monkeypatch.setattr(errors, 'fetch_hahamodel_browser_account', lambda **kw: (_ for _ in ()).throw(ValueError('offline')))
    with pytest.raises(ValueError):
        errors.collect_hahamodel_errors(now=END + dt.timedelta(days=4))
    saved = errors.read_hahamodel_errors()
    assert saved['days'] == previous['days']
    assert saved['observed_at'] == previous['observed_at']
    assert saved['error']


def test_daily_collection_ignores_final_client_failures(monkeypatch):
    called = []
    monkeypatch.setattr(errors, 'collect_hahamodel_errors', lambda: {'observed_at': 'ok'})
    monkeypatch.setattr(errors, 'collect_codehub_errors', lambda: called.append(True) or {'observed_at': 'ok'})
    assert errors.collect_hahamodel_daily_errors() == {'website': 'ok'}
    assert called == []
    monkeypatch.setattr(errors, 'collect_hahamodel_errors', lambda: (_ for _ in ()).throw(ValueError('offline')))
    with pytest.raises(ValueError, match='offline'):
        errors.collect_hahamodel_daily_errors()


@pytest.mark.parametrize('status', [200, 503])
def test_codehub_aggregates_and_failure_preservation(monkeypatch, tmp_path, status):
    from types import SimpleNamespace
    import lingnet.config
    import requests
    monkeypatch.setattr(errors, 'codehub_history_path', lambda: tmp_path / 'codehub.json')
    previous = {'days': [{'date': '2026-11-03', 'final_errors': 8}], 'observed_at': 'old', 'error': ''}
    errors._save(tmp_path / 'codehub.json', previous)
    monkeypatch.setattr(lingnet.config, 'ConfigStore', lambda _: SimpleNamespace(peer=lambda _: {
        'url': 'https://example.com/api/lingnet', 'token': 'test-token'}))
    day = {'date': '2026-11-04', 'requests': 100, 'final_errors': 3, 'retries': 5,
           'by_status': {'499': 3}, 'by_kind': {}, 'by_entrypoint': {}, 'by_model': {}}
    class Http:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def get(self, url, **kwargs):
            assert url == 'https://example.com/api/model-usage/hahamodel-errors'
            assert kwargs['params'] == {'days': 14}
            assert kwargs['allow_redirects'] is False
            return SimpleNamespace(status_code=status, json=lambda: {
                'device': 'codehub', 'source': 'claude-code-jsonl', 'days': [day], 'coverage': {}})
    monkeypatch.setattr(requests, 'Session', Http)
    if status == 200:
        saved = errors.collect_codehub_errors()
        assert saved['days'][0]['final_errors'] == 3  # retries are separate
        assert saved['days'][0]['retries'] == 5
    else:
        with pytest.raises(ValueError): errors.collect_codehub_errors()
        saved = errors.read_codehub_errors()
        assert saved['days'] == previous['days']
        assert saved['observed_at'] == 'old'
        assert saved['error']


def test_usage_api_exposes_two_distinct_measures(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    from backend.api import codex_setup as api
    app = FastAPI()
    app.include_router(api.router, prefix='/api/codex-setup')
    app.dependency_overrides[api.get_optional_current_user_from_token] = lambda: SimpleNamespace(is_superuser=True)
    monkeypatch.setattr(api, 'load_hahamodel_snapshot', lambda: {
        'payload': {'available': True, 'source': 'account'}, 'observed_at': END.isoformat()})
    monkeypatch.setattr(errors, 'read_hahamodel_errors', lambda: {
        'days': [{'date': '2026-11-04', 'total': 21}], 'observed_at': END.isoformat()})
    monkeypatch.setattr(errors, 'read_codehub_errors', lambda: {
        'days': [{'date': '2026-11-04', 'final_errors': 81, 'retries': 7}], 'observed_at': END.isoformat()})
    response = TestClient(app).get('/api/codex-setup/hahamodel-usage')
    assert response.status_code == 200
    data = response.json()
    assert data['daily_errors'][-1]['total'] == 21
    assert data['codehub_errors'][-1]['final_errors'] == 81
    assert data['codehub_errors'][-1]['retries'] == 7


def test_midnight_job_is_registered_with_retry():
    from backend.core.jobs import scheduler, local_handlers
    spec = scheduler.get_background_task_spec(errors.HAHAMODEL_ERRORS_TASK_KEY)
    assert spec is not None and spec.schedule_label == '每天 00:00'
    policy = scheduler._default_background_task_schedule_policy(errors.HAHAMODEL_ERRORS_TASK_KEY)
    assert policy['trigger'] == {'type': 'daily', 'time': '00:00'}
