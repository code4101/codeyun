import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import pytest

from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware
from backend.core.services.reload_policy import LocalApi


def write_source(path, version, extra=''):
    path.write_text(f'''from fastapi import APIRouter
router = APIRouter()
VERSION = {version!r}
@router.get('/value')
async def value():
    return {{'version': VERSION}}
{extra}
''', encoding='utf-8')
    os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 1000000))


def setup_app(tmp_path):
    source = tmp_path / 'example.py'
    write_source(source, 'old')
    app = FastAPI()
    @app.get('/health')
    def health():
        return {'pid': os.getpid()}
    module = LocalApiReload(app, tmp_path, LocalApi('example.py', '/example', 'example'))
    app.add_middleware(LocalApiReloadMiddleware, modules=[module])
    return source, app, module


def test_update_routes_and_schema_without_restarting_and_keep_old_on_bad_source(tmp_path):
    source, app, module = setup_app(tmp_path)
    with TestClient(app) as client:
        pid = client.get('/health').json()
        assert client.get('/example/value').json() == {'version': 'old'}
        assert '/example/added' not in client.get('/openapi.json').json()['paths']
        write_source(source, 'new', "@router.get('/added')\nasync def added(): return 123")
        assert client.get('/example/value').json() == {'version': 'new'}
        assert client.get('/example/added').json() == 123
        assert '/example/added' in client.get('/openapi.json').json()['paths']
        source.write_text('syntax error!', encoding='utf-8')
        assert client.get('/example/value').json() == {'version': 'new'}
        assert module.error.startswith('SyntaxError')
        write_source(source, 'fixed')
        assert client.get('/example/value').json() == {'version': 'fixed'}
        assert client.get('/example/added').status_code == 404
        assert module.error is None
        assert client.get('/health').json() == pid


def test_inflight_request_keeps_old_module_globals(tmp_path):
    async def scenario():
        source, app, module = setup_app(tmp_path)
        app.state.entered, app.state.release = asyncio.Event(), asyncio.Event()
        write_source(source, 'old', '''from fastapi import Request
@router.get('/slow')
async def slow(request: Request):
    request.app.state.entered.set()
    await request.app.state.release.wait()
    return VERSION
''')
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://test') as client:
            pending = asyncio.create_task(client.get('/example/slow'))
            await asyncio.wait_for(app.state.entered.wait(), 5)
            write_source(source, 'new')
            assert (await client.get('/example/value')).json() == {'version': 'new'}
            app.state.release.set()
            assert (await pending).json() == 'old'
    asyncio.run(scenario())


def test_shared_dependency_overrides_survive_replacement(tmp_path):
    from backend.db import get_session
    source, app, module = setup_app(tmp_path)
    app.dependency_overrides[get_session] = lambda: 'isolated'
    for version in ['first', 'second']:
        write_source(source, version, '''from fastapi import Depends
from backend.db import get_session
@router.get('/dependency')
def dependency(session=Depends(get_session)): return session
''')
        with TestClient(app) as client:
            assert client.get('/example/dependency').json() == 'isolated'


def test_pilot_loads_real_card_routes(tmp_path):
    app = FastAPI()
    root = Path(__file__).resolve().parents[2]
    from backend.core.services.local_api_reload import register_local_apis
    register_local_apis(app, root)
    assert {'/api/pokemon-tcg/meta', '/api/pokemon-tcg/cards', '/api/pokemon-tcg/images/{relative_path}'} <= set(app.openapi()['paths'])
    assert {f'/api/resource-leases/{action}' for action in ('status', 'acquire', 'check', 'renew', 'release')} <= set(app.openapi()['paths'])


def test_resource_lease_reload_preserves_authority_auth_and_contract(tmp_path, monkeypatch):
    from backend.core.access.auth import get_current_active_superuser
    from backend.core.runtime import resource_leases as authority
    from backend.api.resource_leases import router

    # Real persistence in an isolated directory; API and CLI-like callers share it.
    now = [1000.0]
    store = authority.ResourceLeaseStore(tmp_path / 'leases', clock=lambda: now[0])
    monkeypatch.setattr(authority, 'ResourceLeaseStore', lambda: store)
    original = (Path(__file__).resolve().parents[1] / 'api/resource_leases.py').read_text(encoding='utf-8')
    source = tmp_path / 'backend/api/resource_leases.py'
    source.parent.mkdir(parents=True)
    source.write_text(original, encoding='utf-8')
    app = FastAPI()
    module = LocalApiReload(app, tmp_path, LocalApi('backend/api/resource_leases.py', '/api/resource-leases', 'resource-leases'))
    app.add_middleware(LocalApiReloadMiddleware, modules=[module])
    static = FastAPI()
    static.include_router(router, prefix='/api/resource-leases', tags=['resource-leases'])
    assert app.openapi() == static.openapi()
    with TestClient(app) as client:
        prefix = '/api/resource-leases'
        assert client.get(prefix + '/status', params={'resource': 'test'}).status_code == 401
        app.dependency_overrides[get_current_active_superuser] = lambda: True
        grant = client.post(prefix + '/acquire', json={'resource': 'test', 'owner': 'task'}).json()
        credentials = {'resource': 'test', 'token': grant['token']}
        old_handler = module.routes[0].endpoint
        # A response change proves the candidate is executing, not just ignored by dev.py.
        updated = original.replace("return call_lease('status', resource)", "return {**call_lease('status', resource), 'revision': 2}")
        source.write_text(updated, encoding='utf-8')
        response = client.get(prefix + '/status', params={'resource': 'test'}).json()
        assert response['revision'] == 2
        assert module.routes[0].endpoint is not old_handler
        assert response['generation'] == grant['generation']
        assert 'token' not in response
        assert store.check(**credentials)['active']
        assert client.post(prefix + '/acquire', json={'resource': 'test', 'owner': 'other'}).status_code == 409
        assert client.post(prefix + '/check', json={'resource': 'test', 'token': ''}).status_code == 422
        assert client.post(prefix + '/renew', json=credentials).status_code == 409
        source.write_text(updated + '\nraise RuntimeError("candidate rejected")', encoding='utf-8')
        assert client.get(prefix + '/status', params={'resource': 'test'}).json()['revision'] == 2
        assert module.error.startswith('RuntimeError')
        app.dependency_overrides.clear()
        assert client.post(prefix + '/release', json=credentials).status_code == 401
        assert store.check(**credentials)['active']
        app.dependency_overrides[get_current_active_superuser] = lambda: True
        source.write_text(original, encoding='utf-8')
        now[0] = 1240
        assert client.post(prefix + '/renew', json=credentials).json()['expires_at'] == 1600
        assert module.error is None
        assert client.post(prefix + '/release', json=credentials).json() == {'released': True}
        assert not store.status('test')['active']


def test_concurrent_modules_do_not_publish_over_each_other(tmp_path):
    app = FastAPI()
    @app.get('/health')
    def health():
        return 'ok'
    modules = []
    for name in ('a', 'b'):
        path = tmp_path / f'{name}.py'
        write_source(path, 'old')
        modules.append(LocalApiReload(app, tmp_path, LocalApi(f'{name}.py', f'/{name}', name)))
        write_source(path, 'new')
    first_read, second_read, release = threading.Event(), threading.Event(), threading.Event()
    reader_lock = threading.Lock()
    reader = []

    class PausedRoutes(list):
        def __iter__(self):
            # Hold A after reading the shared snapshot. B must not read that
            # snapshot until A finishes publication, or one update is lost.
            with reader_lock:
                if not reader:
                    reader.append(threading.get_ident())
                first = reader[0] == threading.get_ident()
            if first:
                first_read.set()
                assert release.wait(5)
            else:
                second_read.set()
            return super().__iter__()

    app.router.routes = PausedRoutes(app.router.routes)
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(modules[0].refresh)
        try:
            assert first_read.wait(5)
            second = executor.submit(modules[1].refresh)
            assert not second_read.wait(.2), 'different modules read the same old route table concurrently'
        finally:
            release.set()
        first.result(timeout=5)
        second.result(timeout=5)
    assert all(module.error is None for module in modules)
    with TestClient(app) as client:
        assert client.get('/health').json() == 'ok'
        for name in ('a', 'b'):
            assert client.get(f'/{name}/value').json() == {'version': 'new'}
        assert {'/health', '/a/value', '/b/value'} <= set(client.get('/openapi.json').json()['paths'])


@pytest.mark.parametrize('extra', [
    "async def start(): pass\nrouter.add_event_handler('startup', start)",
    "async def stop(): pass\nrouter.add_event_handler('shutdown', stop)",
    '''from contextlib import asynccontextmanager
@asynccontextmanager
async def lifecycle(app):
    raise AssertionError('candidate lifecycle must never start')
    yield
router.lifespan_context = lifecycle
''',
    'router.include_router(APIRouter())',  # Composed lifecycle needs explicit review too.
    "@router.websocket('/socket')\nasync def socket(ws): pass",
    "from starlette.routing import Mount\nrouter.routes.append(Mount('/mounted', app=APIRouter()))",
])
def test_reject_unsupported_lifecycle_and_transport_without_publishing(tmp_path, extra):
    source, app, module = setup_app(tmp_path)
    with TestClient(app) as client:
        old_schema = client.get('/openapi.json').json()
        old_routes = list(module.routes)
        write_source(source, 'unsupported', extra)
        assert client.get('/example/value').json() == {'version': 'old'}
        assert module.error.startswith('ValueError')
        assert module.routes == old_routes
        assert client.get('/openapi.json').json() == old_schema
        write_source(source, 'recovered')
        assert client.get('/example/value').json() == {'version': 'recovered'}
        assert module.error is None


def test_startup_rejects_unsupported_module(tmp_path):
    source = tmp_path / 'invalid.py'
    write_source(source, 'invalid', "@router.websocket('/socket')\nasync def socket(ws): pass")
    app = FastAPI()
    original_routes = list(app.routes)
    with pytest.raises(ValueError, match='HTTP'):
        LocalApiReload(app, tmp_path, LocalApi(source.name, '/invalid', 'invalid'))
    assert app.routes == original_routes


def test_local_updates_do_not_replay_plugin_registration_or_host_lifecycle(tmp_path, monkeypatch):
    from contextlib import asynccontextmanager
    from backend.plugins.registry import register_plugin_modules
    import backend.plugins.modules as plugin_package
    import sys

    # Restore the registry's temporary namespace additions after the test.
    monkeypatch.setattr(plugin_package, '__path__', list(plugin_package.__path__))
    monkeypatch.setitem(sys.modules, 'backend.plugins.modules.reload_boundary_fixture', None)
    folder = tmp_path / 'plugins/reload_boundary_fixture'
    folder.mkdir(parents=True)
    (folder / '__init__.py').write_text('''from fastapi import APIRouter
def register(app):
    app.state.registrations += 1
    router = APIRouter()
    @router.get('/stable-plugin')
    def stable(): return 'stable'
    app.include_router(router)
''', encoding='utf-8')
    events = []
    @asynccontextmanager
    async def lifespan(app):
        events.append('start')
        yield
        events.append('stop')
    app = FastAPI(lifespan=lifespan)
    app.state.registrations = 0
    assert register_plugin_modules(app, tmp_path / 'plugins') == ('reload_boundary_fixture',)
    source = tmp_path / 'example.py'
    write_source(source, 'old')
    module = LocalApiReload(app, tmp_path, LocalApi(source.name, '/example', 'example'))
    app.add_middleware(LocalApiReloadMiddleware, modules=[module])
    with TestClient(app) as client:
        for version in ('new', 'newer'):
            write_source(source, version)
            assert client.get('/example/value').json() == {'version': version}
            assert client.get('/stable-plugin').json() == 'stable'
            assert app.state.registrations == 1
            assert events == ['start']
    assert events == ['start', 'stop']


def test_candidate_keeps_its_own_annotation_semantics(tmp_path):
    source, app, module = setup_app(tmp_path)
    write_source(source, 'new', "assert value.__annotations__ == {}\ndef typed(x: int): pass\nassert typed.__annotations__['x'] is int")
    module.refresh()
    assert module.error is None
