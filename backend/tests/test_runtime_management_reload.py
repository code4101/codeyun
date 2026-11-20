"""Runtime HTTP replacement retains shared contracts and never replays commands."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import threading

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest

from backend.core.access.auth import verify_api_token
from backend.core.runtime import contracts, management
from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware
from backend.core.services.reload_policy import LOCAL_APIS
from backend.db import get_session


@pytest.fixture
def host(tmp_path, monkeypatch):
    calls = []
    def record(name):
        def call(*args, **kwargs):
            calls.append((name, args, kwargs))
            return {'operation': name}
        return call
    for name in ('trigger_builtin_runtime_job', 'stop_builtin_runtime_item',
                 'delete_builtin_runtime_queue_task', 'configure_builtin_runtime_job_schedule',
                 'configure_builtin_runtime_item_autostart'):
        monkeypatch.setattr(management, name, record(name))
    monkeypatch.setattr(management, 'list_builtin_runtime_job_catalog', lambda session: {'jobs': []})
    # Host startup/service ownership must never be exercised by loading HTTP code.
    for name in ('ensure_local_builtin_services_on_startup', 'ensure_fanxiu_kernel_scheduler_service_on_startup',
                 'start_ocr_service', 'start_game_window_service'):
        monkeypatch.setattr(management, name, lambda *a, **kw: pytest.fail('runtime restarted during API update'))
    spec = next(s for s in LOCAL_APIS if s.prefix == '/api/runtime')
    original = (Path(__file__).resolve().parents[2] / spec.source).read_text(encoding='utf-8')
    source = tmp_path / spec.source
    source.parent.mkdir(parents=True)
    source.write_text(original, encoding='utf-8')
    app = FastAPI()
    session = object()
    app.dependency_overrides[verify_api_token] = lambda: SimpleNamespace(id='device-test')
    app.dependency_overrides[get_session] = lambda: session
    module = LocalApiReload(app, tmp_path, spec)
    app.add_middleware(LocalApiReloadMiddleware, modules=[module])
    with TestClient(app) as client:
        yield SimpleNamespace(app=app, client=client, source=source, original=original,
                              module=module, calls=calls, session=session)


def revised(source):
    return source.replace('return list_builtin_runtime_job_catalog(session)',
                          "return dict(list_builtin_runtime_job_catalog(session), revision=2)")


def test_update_failure_recovery_auth_and_command_ownership(host):
    c = host.client
    assert c.get('/api/runtime/jobs/catalog').json() == {'jobs': []}
    host.source.write_text(revised(host.original), encoding='utf-8')
    assert c.get('/api/runtime/jobs/catalog').json() == {'jobs': [], 'revision': 2}
    host.source.write_text('this is not valid python !!!', encoding='utf-8')
    assert c.get('/api/runtime/jobs/catalog').json()['revision'] == 2
    assert host.module.describe()['error']
    assert host.calls == []
    host.source.write_text(host.original + '\n# restored\n', encoding='utf-8')
    assert c.get('/api/runtime/jobs/catalog').json() == {'jobs': []}
    assert not host.module.describe()['error']
    assert c.post('/api/runtime/items/unknown/test/stop').status_code == 400
    assert c.post('/api/runtime/jobs/test/schedule', json={'schedule_policy': []}).status_code == 422
    assert host.calls == []
    assert c.post('/api/runtime/items/builtin/test/stop').status_code == 200
    assert c.delete('/api/runtime/jobs/queue/queued-test').status_code == 200
    assert [x[0] for x in host.calls] == ['stop_builtin_runtime_item', 'delete_builtin_runtime_queue_task']
    host.app.dependency_overrides.pop(verify_api_token)
    assert c.post('/api/runtime/jobs/test/trigger').status_code == 401
    assert len(host.calls) == 2


def test_inflight_submission_completes_once_with_old_handler(host, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    submitted = []
    def submit(key, session):
        submitted.append(key)
        entered.set()
        assert release.wait(10)
        return {'run_id': 'same-run'}
    monkeypatch.setattr(management, 'trigger_builtin_runtime_job', submit)
    host.source.write_text(host.original + '\n# bind submission provider\n', encoding='utf-8')
    host.module.refresh()
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(host.client.post, '/api/runtime/jobs/test/trigger')
        try:
            assert entered.wait(5)
            source = revised(host.original).replace('return trigger_builtin_runtime_job(job_key, session)',
                'return dict(trigger_builtin_runtime_job(job_key, session), revision=2)')
            host.source.write_text(source, encoding='utf-8')
            assert host.client.get('/api/runtime/jobs/catalog').json()['revision'] == 2
        finally:
            release.set()
        assert pending.result().json() == {'run_id': 'same-run'}
    assert submitted == ['test']
    assert host.client.post('/api/runtime/jobs/test/trigger').json() == {'run_id': 'same-run', 'revision': 2}
    assert submitted == ['test', 'test']  # second explicit request, not a reload retry


@pytest.mark.parametrize('payload,provided', [({}, False), ({'next_run_at': None}, True),
    ({'next_run_at': '2026-12-01T10:00:00'}, True)])
def test_schedule_contract_shared_by_device_entry_and_live_api(host, monkeypatch, payload, provided):
    from backend.api.routes.devices import device_entries
    assert device_entries.RuntimeJobScheduleRequest is contracts.RuntimeJobScheduleRequest
    host.source.write_text(revised(host.original), encoding='utf-8')
    assert host.client.post('/api/runtime/jobs/test/schedule', json=payload).status_code == 200
    _, args, kw = host.calls.pop()
    assert args == ('test', None, host.session)
    assert kw == {'next_run_at': payload.get('next_run_at'), 'next_run_at_provided': provided}
    entry = SimpleNamespace(device_id='local')
    monkeypatch.setattr(device_entries, '_get_entry_or_404', lambda *a: entry)
    monkeypatch.setattr(device_entries, '_is_local_runtime_entry', lambda e: False)
    forwarded = []
    monkeypatch.setattr(device_entries, '_proxy_request', lambda *a, **kw: forwarded.append((a, kw)) or {})
    device_entries.configure_runtime_job_schedule_for_entry('entry', 'test', contracts.RuntimeJobScheduleRequest(**payload), host.session, object())
    assert forwarded[0][1]['json_body'] == payload
    monkeypatch.setattr(device_entries, '_is_local_runtime_entry', lambda e: True)
    monkeypatch.setattr(device_entries, 'configure_builtin_runtime_job_schedule', lambda *a, **kw: kw)
    result = device_entries.configure_runtime_job_schedule_for_entry('entry', 'test', contracts.RuntimeJobScheduleRequest(**payload), host.session, object())
    assert result == kw


def test_provider_error_is_preserved_after_replacement(host, monkeypatch):
    def rejected(*a):
        raise HTTPException(409, 'already running')
    monkeypatch.setattr(management, 'trigger_builtin_runtime_job', rejected)
    host.source.write_text(revised(host.original), encoding='utf-8')
    response = host.client.post('/api/runtime/jobs/test/trigger')
    assert response.status_code == 409
    assert response.json() == {'detail': 'already running'}
