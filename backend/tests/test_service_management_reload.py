"""Device HTTP updates must not replace cluster business or token/runtime owners."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import threading

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from backend.api.routes.runtime import cluster_services
from backend.core.access.auth import verify_api_token, get_current_user_from_token
from backend.core.access import feature_access_guard
from backend.core.services import management
from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware
from backend.core.services.reload_policy import LOCAL_APIS, LocalApi
from backend.db import get_session
from backend.models import User, UserDevice


@pytest.fixture
def host(tmp_path, monkeypatch):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        admin = User(id=1, username='admin', hashed_password='x', is_superuser=True)
        session.add(admin)
        session.add(UserDevice(entry_id='local', user_id=1, device_id='test', name='local', mode='local', token='test-token'))
        session.add(UserDevice(entry_id='remote', user_id=1, device_id='remote-test', name='remote', mode='remote', server_url='https://test.invalid', token='test-token'))
        session.commit()
        actor = [admin]
        features = []
        allowed = [True]
        def feature_access(*args, **kwargs):
            features.append(kwargs['feature_key'])
            if not allowed[0]:
                raise HTTPException(403, 'feature denied')
        monkeypatch.setattr(feature_access_guard, 'ensure_feature_access', feature_access)
        monkeypatch.setattr(management, 'ensure_legacy_service_tokens', lambda session: None)
        monkeypatch.setattr(management, 'get_ocr_service_status', lambda: {'key': 'ocr', 'pid': 123})
        monkeypatch.setattr(management, 'get_game_window_service_status', lambda: {'key': 'fanxiu-game-window', 'pid': 456})
        app = FastAPI()
        app.dependency_overrides[get_session] = lambda: session
        app.dependency_overrides[verify_api_token] = lambda: True
        app.dependency_overrides[get_current_user_from_token] = lambda: actor[0]
        spec = next(s for s in LOCAL_APIS if s.prefix == '/api/service-control')
        original = (Path(__file__).resolve().parents[2] / spec.source).read_text(encoding='utf-8')
        source = tmp_path / spec.source
        source.parent.mkdir(parents=True)
        source.write_text(original, encoding='utf-8')
        module = LocalApiReload(app, tmp_path, spec)
        cluster_spec = next(s for s in LOCAL_APIS if s.source.endswith('/cluster_services.py'))
        cluster_original = (Path(__file__).resolve().parents[2] / cluster_spec.source).read_text(encoding='utf-8')
        cluster_source = tmp_path / cluster_spec.source
        cluster_source.write_text(cluster_original, encoding='utf-8')
        cluster_module = LocalApiReload(app, tmp_path, LocalApi(cluster_spec.source, '/cluster', cluster_spec.tag))
        app.add_middleware(LocalApiReloadMiddleware, modules=[module, cluster_module])
        with TestClient(app) as client:
            yield SimpleNamespace(client=client, app=app, module=module, source=source, original=original,
                                  actor=actor, session=session, features=features, allowed=allowed,
                                  cluster_source=cluster_source, cluster_original=cluster_original,
                                  cluster_module=cluster_module)
    engine.dispose()


def test_token_crud_crosses_adapters_without_changing_errors_or_permissions(host, monkeypatch):
    c = host.client
    created = c.post('/api/service-control/tokens', json={'label': 'test'}).json()['token']
    token_id = created['id']
    listed = c.get('/cluster/local/tokens').json()['tokens']
    assert listed[0]['id'] == token_id
    assert 'plaintext_value' not in listed[0]
    assert c.get(f'/cluster/local/tokens/{token_id}/reveal').json()['token']['plaintext_value'] == created['plaintext_value']
    assert c.patch(f'/cluster/local/tokens/{token_id}', json={'enabled': False}).status_code == 200
    assert c.get('/api/service-control/tokens').json()['tokens'][0]['enabled'] is False
    assert c.delete(f'/cluster/local/tokens/{token_id}').json() == {'ok': True}
    assert c.get(f'/api/service-control/tokens/{token_id}/reveal').status_code == 404
    assert c.get(f'/cluster/local/tokens/{token_id}/reveal').status_code == 404
    def reject_create(*args, **kwargs):
        raise management.ServiceTokenError('provider rejected request')
    with monkeypatch.context() as patch:
        patch.setattr(management, 'create_service_access_token', reject_create)
        for prefix in ('/api/service-control', '/cluster/local'):
            response = c.post(prefix + '/tokens', json={})
            assert response.status_code == 400
            assert response.json()['detail'] == 'provider rejected request'
    assert host.features and set(host.features) == {'cluster.services'}
    host.actor[0] = User(id=1, username='reader', hashed_password='x', is_superuser=False)
    for entry in ('local', 'remote'):
        assert c.post(f'/cluster/{entry}/tokens', json={}).status_code == 403
        assert c.post(f'/cluster/{entry}/ocr/reset').status_code == 403
    host.actor[0] = User(id=2, username='other', hashed_password='x', is_superuser=True)
    assert c.get('/cluster/local').status_code == 404
    host.actor[0] = User(id=1, username='admin', hashed_password='x', is_superuser=True)
    entry = host.session.get(UserDevice, 'remote')
    entry.is_active = False
    host.session.add(entry)
    host.session.commit()
    assert c.get('/cluster/remote/docs').status_code == 400
    host.app.dependency_overrides.pop(verify_api_token)
    assert c.get('/api/service-control/tokens').status_code == 401


def test_remote_controls_keep_forwarding_contract_and_failures(host, monkeypatch):
    calls = []
    response = SimpleNamespace(status_code=200, text='', json=lambda: {'ok': True})
    def request(**kwargs):
        calls.append(kwargs)
        return response
    monkeypatch.setattr(cluster_services.requests, 'request', request)
    c = host.client
    assert c.patch('/cluster/remote/tokens/abc', json={'enabled': False}).json() == {'ok': True}
    assert calls[-1]['method'] == 'PATCH'
    assert calls[-1]['url'] == 'https://test.invalid/api/service-control/tokens/abc'
    assert calls[-1]['json'] == {'enabled': False}
    assert calls[-1]['headers']['X-Device-Token'] == 'test-token'
    assert c.get('/cluster/remote', params={'keys': 'ocr'}).status_code == 200
    assert calls[-1]['url'].endswith('/summary?keys=ocr')
    response.status_code = 403
    response.json = lambda: {'detail': 'remote denied'}
    assert c.get('/cluster/remote/docs').json() == {'detail': 'remote denied'}
    assert c.get('/cluster/remote/docs').status_code == 403
    response.status_code = 200
    def invalid_json():
        raise ValueError('not json')
    response.json = invalid_json
    assert c.get('/cluster/remote/docs').status_code == 502
    def unavailable(**kwargs):
        raise cluster_services.requests.ConnectionError('offline')
    monkeypatch.setattr(cluster_services.requests, 'request', unavailable)
    assert c.get('/cluster/remote/docs').status_code == 502


def test_cluster_contract_matches_static_assembly(host):
    original = FastAPI()
    original.include_router(cluster_services.router, prefix='/cluster', tags=['cluster-services'])
    expected = original.openapi()
    actual = host.app.openapi()
    assert {p: v for p, v in actual['paths'].items() if p.startswith('/cluster/')} == expected['paths']
    assert actual['components'] == expected['components']


def test_cluster_update_finishes_remote_submission_once_and_preserves_guards(host, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    calls = []
    def remote(**kwargs):
        calls.append(kwargs)
        if kwargs['method'] == 'POST':
            entered.set()
            assert release.wait(10)
        return SimpleNamespace(status_code=200, text='', json=lambda: {'ok': True})
    monkeypatch.setattr(cluster_services.requests, 'request', remote)
    c = host.client
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(c.post, '/cluster/remote/ocr/reset')
        try:
            assert entered.wait(10)
            updated = host.cluster_original.replace('return resp.json()', "return {**resp.json(), 'revision': 2}")
            assert updated != host.cluster_original
            host.cluster_source.write_text(updated, encoding='utf-8')
            # A local read loads the replacement without replaying the remote POST.
            assert c.get('/cluster/local', params={'keys': 'ocr'}).status_code == 200
            assert host.cluster_module.error is None
            assert len(calls) == 1
        finally:
            release.set()
        assert pending.result(timeout=10).json() == {'ok': True}
    assert c.get('/cluster/remote/docs').json() == {'ok': True, 'revision': 2}
    assert len(calls) == 2
    host.cluster_source.write_text(updated + '\nraise RuntimeError("reject candidate")', encoding='utf-8')
    assert c.get('/cluster/remote/docs').json()['revision'] == 2
    assert host.cluster_module.describe()['state'] == 'rejected'
    count = len(calls)
    host.allowed[0] = False
    assert c.post('/cluster/remote/ocr/reset').status_code == 403
    host.allowed[0] = True
    host.actor[0] = User(id=1, username='reader', hashed_password='x', is_superuser=False)
    assert c.post('/cluster/remote/ocr/reset').status_code == 403
    host.actor[0] = User(id=2, username='other', hashed_password='x', is_superuser=True)
    assert c.get('/cluster/remote/docs').status_code == 404
    host.actor[0] = User(id=1, username='admin', hashed_password='x', is_superuser=True)
    entry = host.session.get(UserDevice, 'remote')
    entry.is_active = False
    host.session.add(entry); host.session.commit()
    assert c.get('/cluster/remote/docs').status_code == 400
    host.app.dependency_overrides.pop(get_current_user_from_token)
    assert c.get('/cluster/remote/docs').status_code == 401
    assert len(calls) == count  # no denied request reaches the remote service
    host.app.dependency_overrides[get_current_user_from_token] = lambda: host.actor[0]
    entry.is_active = True
    host.session.add(entry); host.session.commit()
    host.cluster_source.write_text(host.cluster_original, encoding='utf-8')
    assert c.get('/cluster/remote/docs').json() == {'ok': True}
    assert host.cluster_module.error is None
    assert len([call for call in calls if call['method'] == 'POST']) == 1


def test_update_keeps_inflight_shared_provider_tokens_and_cluster_routes(host, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    def docs():
        entered.set()
        assert release.wait(10)
        return {'ok': True}
    monkeypatch.setattr(management, 'build_service_docs_response', docs)
    resets = []
    monkeypatch.setattr(management, 'reset_ocr_service', lambda: resets.append(True) or {'pid': 123})
    c = host.client
    created = c.post('/api/service-control/tokens', json={'label': 'persistent'}).json()['token']
    cluster_routes = [r for r in host.app.routes if r.path.startswith('/cluster/')]
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(c.get, '/api/service-control/docs')
        try:
            assert entered.wait(10)
            updated = host.original.replace('return management.build_service_docs_response()',
                                            "return {**management.build_service_docs_response(), 'revision': 2}")
            host.source.write_text(updated, encoding='utf-8')
            assert c.get('/api/service-control/summary', params={'keys': 'ocr'}).status_code == 200
        finally:
            release.set()
        assert pending.result(timeout=10).json() == {'ok': True}
    assert c.get('/api/service-control/docs').json()['revision'] == 2
    assert c.get('/cluster/local/docs').json() == {'ok': True}
    assert c.get('/cluster/local/tokens').json()['tokens'][0]['id'] == created['id']
    host.source.write_text(updated + '\nraise RuntimeError("bad candidate")', encoding='utf-8')
    assert c.get('/api/service-control/docs').json()['revision'] == 2
    assert host.module.describe()['state'] == 'rejected'
    assert all(r in host.app.routes for r in cluster_routes)
    assert resets == []
    host.source.write_text(host.original, encoding='utf-8')
    assert c.get('/api/service-control/docs').json() == {'ok': True}
    assert host.module.error is None
    assert c.post('/cluster/local/ocr/reset').json() == {'ok': True, 'service': {'pid': 123}}
    assert resets == [True]
