import datetime as dt

import pytest

from backend.core.ai.providers import hahamodel_errors as errors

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
    {'total': 1, 'items': [{**row(0), 'type': 2, 'other': 'invalid json'}]},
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


def test_billed_stream_failures_count_before_later_success_and_deduplicate():
    failed_stream = {**row(0), 'type': 2, 'request_id': 'failed-request',
                     'other': '{"stream_status":{"status":"error","end_reason":"client_gone","end_error":"context canceled"}}'}
    explicit_error = {**row(0), 'request_id': 'failed-request'}
    success = {**row(0), 'type': 2, 'request_id': 'retry-succeeded',
               'other': '{"stream_status":{"status":"ok","end_reason":"done"}}'}
    second_failure = {**row(0), 'request_id': 'second-attempt'}
    for items in ([failed_stream, explicit_error, success, second_failure],
                  [explicit_error, failed_stream, second_failure, success]):
        result = errors.aggregate_error_pages(lambda _: {'total': 4, 'page': 1, 'items': items}, start=START, end=END)
        assert result[0]['total'] == 2
        assert result[0]['categories'] == {'http_499': 2}
        assert 'context canceled' not in str(result)


def test_schema_upgrade_rebuilds_window_before_incremental_collection(tmp_path, monkeypatch):
    path = tmp_path / 'errors.json'
    monkeypatch.setattr(errors, 'error_history_path', lambda: path)
    path.write_text('{"days":[{"date":"2026-11-04","total":0}],"observed_at":"old"}')
    starts = []
    def fetch(**kw):
        starts.append(kw['start'])
        return {'error_days': [{'date': (kw['start'] + dt.timedelta(days=n)).date().isoformat(),
                               'total': 1, 'categories': {'http_499': 1}, 'keys': {'claude': 1}}
                              for n in range((kw['end'] - kw['start']).days)]}
    monkeypatch.setattr(errors, 'fetch_hahamodel_browser_account', fetch)
    saved = errors.collect_hahamodel_errors(now=END)
    assert starts == [END - dt.timedelta(days=n) for n in range(1, 15)]
    assert saved['days'][-1]['total'] == 1
    assert saved['schema_version'] == errors.ERRORS_SCHEMA_VERSION
    errors.collect_hahamodel_errors(now=END + dt.timedelta(days=1))
    assert starts[-1] == END - dt.timedelta(days=1)


def test_backfill_checkpoints_yesterday_and_resumes_after_older_day_failure(tmp_path, monkeypatch):
    path = tmp_path / 'errors.json'
    monkeypatch.setattr(errors, 'error_history_path', lambda: path)
    path.write_text('{"days":[{"date":"2026-11-04","total":0}],"observed_at":"old"}')
    calls = []
    def fetch(**kw):
        calls.append(kw['start'])
        if len(calls) == 2:
            raise ValueError('offline')
        return {'error_days': [{'date': kw['start'].date().isoformat(), 'total': 51,
                               'categories': {'http_499': 51}, 'keys': {'claude': 51}}]}
    monkeypatch.setattr(errors, 'fetch_hahamodel_browser_account', fetch)
    with pytest.raises(ValueError):
        errors.collect_hahamodel_errors(now=END)
    saved = errors.read_hahamodel_errors()
    assert saved['days'][-1]['total'] == 51
    assert saved.get('schema_version') != errors.ERRORS_SCHEMA_VERSION
    errors.collect_hahamodel_errors(now=END)
    assert calls[2] == END - dt.timedelta(days=2)
    assert errors.read_hahamodel_errors()['schema_version'] == errors.ERRORS_SCHEMA_VERSION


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


def test_daily_collection_keeps_sources_independent(monkeypatch):
    called = []
    monkeypatch.setattr(errors, 'collect_hahamodel_errors', lambda: {'observed_at': 'ok'})
    monkeypatch.setattr(errors, 'collect_codehub_errors', lambda: called.append(True) or {'observed_at': 'ok'})
    assert errors.collect_hahamodel_daily_errors() == {'website': 'ok', 'codehub': 'ok'}
    assert called == [True]
    monkeypatch.setattr(errors, 'collect_hahamodel_errors', lambda: (_ for _ in ()).throw(ValueError('offline')))
    with pytest.raises(RuntimeError, match='website'):
        errors.collect_hahamodel_daily_errors()
    assert called == [True, True]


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
           'by_status': {'499': 3}, 'by_kind': {}, 'by_entrypoint': {}, 'by_model': {},
           'error_total': 8, 'error_categories': {'http_499': 3, 'connection': 5}}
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
        assert saved['days'][0]['error_total'] == 8
        assert saved['days'][0]['error_categories'] == {'http_499': 3, 'connection': 5}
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
    from backend.api.routes.codex import codex_setup as api
    app = FastAPI()
    app.include_router(api.router, prefix='/api/codex-setup')
    app.dependency_overrides[api.get_optional_current_user_from_token] = lambda: SimpleNamespace(is_active=True, is_superuser=True)
    monkeypatch.setattr(api, 'load_hahamodel_snapshot', lambda: {
        'payload': {'available': True, 'source': 'account'}, 'observed_at': END.isoformat()})
    monkeypatch.setattr(errors, 'read_hahamodel_errors', lambda: {
        'days': [{'date': '2026-11-04', 'total': 21}], 'observed_at': END.isoformat()})
    monkeypatch.setattr(errors, 'read_codehub_errors', lambda: {
        'days': [{'date': '2026-11-04', 'final_errors': 81, 'retries': 7,
                  'error_total': 88, 'error_categories': {'http_499': 76, 'connection': 12}}], 'observed_at': END.isoformat()})
    response = TestClient(app).get('/api/codex-setup/hahamodel-usage')
    assert response.status_code == 200
    data = response.json()
    assert data['daily_errors'][-1]['total'] == 21
    assert data['codehub_errors'][-1]['final_errors'] == 81
    assert data['codehub_errors'][-1]['retries'] == 7
    assert data['codehub_errors'][-1]['error_total'] == 88


def test_midnight_job_is_registered_with_retry():
    from backend.core.jobs import scheduler, local_handlers
    spec = scheduler.get_background_task_spec(errors.HAHAMODEL_ERRORS_TASK_KEY)
    assert spec is not None and spec.schedule_label == '每天 00:00'
    policy = scheduler._default_background_task_schedule_policy(errors.HAHAMODEL_ERRORS_TASK_KEY)
    assert policy['trigger'] == {'type': 'daily', 'time': '00:00'}
