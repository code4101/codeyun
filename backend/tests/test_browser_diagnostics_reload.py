"""Browser diagnostics keeps one host-owned run across HTTP adapter updates."""
import asyncio
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import pytest

from backend.api.routes.runtime.browser_diagnostics import router as static_router
from backend.core.access.auth import get_current_active_superuser, get_current_active_user
from backend.core.runtime.browser_diagnostics import (
    BrowserDiagnostics, HEADER, install_browser_diagnostics,
)
from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware
from backend.core.services.reload_policy import LOCAL_APIS
from backend.models import User


PREFIX = '/api/browser-diagnostics'


def make_host(tmp_path):
    spec = next(s for s in LOCAL_APIS if s.prefix == PREFIX)
    original = (Path(__file__).resolve().parents[2] / spec.source).read_text(encoding='utf-8')
    source = tmp_path / spec.source
    source.parent.mkdir(parents=True)
    source.write_text(original, encoding='utf-8')
    now = [1000.0]
    store = BrowserDiagnostics(clock=lambda: now[0])
    app = FastAPI()
    install_browser_diagnostics(app, store=store)
    @app.get('/api/book')
    def book():
        return {'ok': True}
    module = LocalApiReload(app, tmp_path, spec)
    app.add_middleware(LocalApiReloadMiddleware, modules=[module])
    app.dependency_overrides[get_current_active_superuser] = lambda: User(id=2, username='admin', hashed_password='x', is_superuser=True)
    app.dependency_overrides[get_current_active_user] = lambda: User(id=3, username='reader', hashed_password='x')
    return app, source, original, module, store, now


def test_update_keeps_run_events_limits_expiry_and_auth(tmp_path):
    app, source, original, module, store, now = make_host(tmp_path)
    static = FastAPI()
    static.include_router(static_router, prefix=PREFIX, tags=['browser-diagnostics'])
    # Shared dependency injection must not change the public API contract.
    actual = app.openapi()
    expected = static.openapi()
    assert {p: v for p, v in actual['paths'].items() if p.startswith(PREFIX)} == expected['paths']
    assert actual['components'] == expected['components']
    with TestClient(app) as client:
        run = client.put(PREFIX + '/control', json={'enabled': True, 'ttl_seconds': 60}).json()
        headers = {'user-agent': 'QAXBrowser test'}
        assert client.get('/api/book', headers=headers).headers[HEADER].startswith(run['run_id'])
        before = store.snapshot()
        assert len(before['events']) == 1
        for _ in range(99):
            assert store.report(run['run_id'], 3, [{'kind': 'snapshot'}])
        original_store = app.state.browser_diagnostics
        middleware_count = len(app.user_middleware)
        revised = original.replace('return diagnostics.snapshot()', "return {**diagnostics.snapshot(), 'revision': 2}")
        source.write_text(revised, encoding='utf-8')
        current = client.get(PREFIX).json()
        assert current['revision'] == 2
        assert (current['run_id'], current['expires_at']) == (run['run_id'], run['expires_at'])
        assert current['events'][0] == before['events'][0]
        assert store.report_count == 99
        assert app.state.browser_diagnostics is original_store
        assert len(app.user_middleware) == middleware_count
        count = len(current['events'])
        client.get('/api/book', headers=headers)
        assert len(store.snapshot()['events']) == count + 1  # collector was not installed twice
        report = {'run_id': run['run_id'], 'events': [{'kind': 'resize', 'values': {'height': 900}}]}
        assert client.post(PREFIX + '/events', json=report).status_code == 200
        assert client.post(PREFIX + '/events', json=report).status_code == 410
        source.write_text(revised + '\nraise RuntimeError("invalid candidate")', encoding='utf-8')
        assert client.get(PREFIX).json()['revision'] == 2
        assert module.describe()['state'] == 'rejected'
        assert store.report_count == 100
        app.dependency_overrides.clear()
        assert client.get(PREFIX).status_code == 401
        assert client.put(PREFIX + '/control', json={'enabled': False}).status_code == 401
        assert client.post(PREFIX + '/events', json=report).status_code == 401
        assert store.active()
        app.dependency_overrides[get_current_active_user] = lambda: User(id=3, username='reader', hashed_password='x')
        # Preserve the shared auth provider's existing insufficient-privilege contract.
        assert client.get(PREFIX).status_code == 400
        assert client.put(PREFIX + '/control', json={'enabled': False}).status_code == 400
        assert store.active()
        app.dependency_overrides[get_current_active_superuser] = lambda: True
        source.write_text(original, encoding='utf-8')
        now[0] += 61
        assert not client.get(PREFIX).json()['enabled']
        assert module.error is None
        assert HEADER not in client.get('/api/book', headers=headers).headers
        assert store.run_id == run['run_id']


def test_inflight_report_finishes_with_old_handler_and_same_store(tmp_path):
    async def scenario():
        app, source, original, module, store, _ = make_host(tmp_path)
        run = store.configure(True)
        entered, release = asyncio.Event(), asyncio.Event()
        async def user():
            entered.set()
            await release.wait()
            return User(id=3, username='reader', hashed_password='x')
        app.dependency_overrides[get_current_active_user] = user
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://test') as client:
            report = {'run_id': run['run_id'], 'events': [{'kind': 'snapshot'}]}
            pending = asyncio.create_task(client.post(PREFIX + '/events', json=report))
            try:
                await asyncio.wait_for(entered.wait(), 5)
                revised = original.replace("return {'accepted': True}", "return {'accepted': True, 'revision': 2}")
                source.write_text(revised, encoding='utf-8')
                assert (await client.get(PREFIX)).json()['run_id'] == run['run_id']
                assert module.error is None
            finally:
                release.set()
            assert (await pending).json() == {'accepted': True}
            assert (await client.post(PREFIX + '/events', json=report)).json() == {'accepted': True, 'revision': 2}
            assert store.report_count == 2
            assert len(store.snapshot()['events']) == 2
    asyncio.run(scenario())


def test_hosts_own_separate_stores_and_duplicate_install_cannot_reset_run():
    a, b = FastAPI(), FastAPI()
    install_browser_diagnostics(a)
    install_browser_diagnostics(b)
    assert a.state.browser_diagnostics is not b.state.browser_diagnostics
    run = a.state.browser_diagnostics.configure(True)
    assert not b.state.browser_diagnostics.active()
    with pytest.raises(ValueError, match='already installed'):
        install_browser_diagnostics(a)
    assert a.state.browser_diagnostics.run_id == run['run_id']
    assert len(a.user_middleware) == 1
