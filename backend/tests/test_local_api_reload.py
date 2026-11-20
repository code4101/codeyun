import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import pytest


@pytest.mark.parametrize('path', ['/example/value', '/example/new', '/example/{name}', '/{rest:path}', '/ex{name}'])
def test_static_route_ownership_rejected_before_loading(tmp_path, monkeypatch, path):
    from backend.core.services import local_api_reload as reload
    app = FastAPI()
    app.add_api_route(path, lambda: 'static')
    monkeypatch.setattr(reload, 'LOCAL_APIS', (LocalApi('missing.py', '/example', 'example'),))
    original = app.router.routes
    with pytest.raises(ValueError, match='归属冲突'):
        reload.register_local_apis(app, tmp_path)
    assert app.router.routes is original
    assert not hasattr(app.state, 'local_api_reload')


@pytest.mark.parametrize('prefix', ['/example', '/example/nested'])
def test_overlapping_module_specs_rejected_before_loading(tmp_path, monkeypatch, prefix):
    from backend.core.services import local_api_reload as reload
    monkeypatch.setattr(reload, 'LOCAL_APIS', (
        LocalApi('a.py', '/example', 'a'), LocalApi('b.py', prefix, 'b')))
    with pytest.raises(ValueError, match='重叠'):
        reload.register_local_apis(FastAPI(), tmp_path)


def test_same_source_cannot_have_two_owners(tmp_path, monkeypatch):
    from backend.core.services import local_api_reload as reload
    monkeypatch.setattr(reload, 'LOCAL_APIS', (
        LocalApi('api/example.py', '/a', 'a'), LocalApi('API\\EXAMPLE.py', '/b', 'b')))
    with pytest.raises(ValueError, match='重复来源'):
        reload.register_local_apis(FastAPI(), tmp_path)


def test_failed_batch_restores_static_routes_and_can_retry(tmp_path, monkeypatch):
    from backend.core.services import local_api_reload as reload
    app = FastAPI()
    app.add_api_route('/stable', lambda: 'stable')
    original_routes, original_schema = app.router.routes, app.openapi()
    write_source(tmp_path / 'a.py', 'a')
    (tmp_path / 'b.py').write_text('invalid syntax!', encoding='utf-8')
    monkeypatch.setattr(reload, 'LOCAL_APIS', (
        LocalApi('a.py', '/a', 'a'), LocalApi('b.py', '/b', 'b')))
    with pytest.raises(SyntaxError):
        reload.register_local_apis(app, tmp_path)
    assert app.router.routes is original_routes
    assert app.openapi_schema is original_schema
    assert not app.user_middleware
    write_source(tmp_path / 'b.py', 'b')
    reload.register_local_apis(app, tmp_path)
    with pytest.raises(ValueError, match='重复注册'):
        reload.register_local_apis(app, tmp_path)
    with TestClient(app) as client:
        assert client.get('/stable').json() == 'stable'
        assert client.get('/a/value').json() == {'version': 'a'}
        assert client.get('/b/value').json() == {'version': 'b'}


def test_late_foreign_route_blocks_update_without_losing_old_handler(tmp_path):
    source, app, module = setup_app(tmp_path)
    app.add_api_route('/example/foreign', lambda: 'foreign', methods=['POST'])
    before = list(app.routes)
    write_source(source, 'new')
    with TestClient(app) as client:
        assert client.get('/example/value').json() == {'version': 'old'}
        assert '归属冲突' in module.error
        assert app.routes == before
        assert client.post('/example/foreign').json() == 'foreign'


def test_mount_ancestor_conflicts_but_sibling_namespace_is_allowed(tmp_path):
    from backend.core.services.local_api_reload import validate_route_ownership
    app = FastAPI()
    app.mount('/example-other', FastAPI())
    validate_route_ownership(app.routes, '/example')
    app.mount('/example', FastAPI())
    with pytest.raises(ValueError, match='归属冲突'):
        validate_route_ownership(app.routes, '/example/child')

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


def test_status_distinguishes_disk_attempted_and_active_without_executing(tmp_path):
    source, app, module = setup_app(tmp_path)
    before = module.describe()
    assert before['state'] == 'active'
    write_source(source, 'next')
    assert module.describe()['state'] == 'pending'
    assert module.describe()['active_revision'] == before['active_revision']
    with TestClient(app) as client:
        assert client.get('/example/value').json() == {'version': 'next'}
        active = module.describe()
        assert active['state'] == 'active'
        assert active['active_revision'] != before['active_revision']
        source.write_text('invalid syntax!', encoding='utf-8')
        assert module.describe()['state'] == 'pending'
        assert client.get('/example/value').json() == {'version': 'next'}
        rejected = module.describe()
        assert rejected['state'] == 'rejected'
        assert rejected['active_revision'] == active['active_revision']
        assert rejected['attempted_revision'] == rejected['disk_revision']
        source.unlink()
        assert module.describe()['state'] == 'missing'
        assert client.get('/example/value').json() == {'version': 'next'}
        write_source(source, 'recovered')
        assert client.get('/example/value').json() == {'version': 'recovered'}
        assert module.describe()['state'] == 'active'
        assert module.describe()['error'] is None


def test_restoring_same_active_source_clears_read_failure(tmp_path):
    source, app, module = setup_app(tmp_path)
    original = source.read_bytes()
    source.unlink()
    module.refresh()
    assert module.error
    source.write_bytes(original)
    module.refresh()
    assert module.describe()['state'] == 'active'
    assert module.error is None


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
    from backend.api.routes.runtime.resource_leases import router

    # Real persistence in an isolated directory; API and CLI-like callers share it.
    now = [1000.0]
    store = authority.ResourceLeaseStore(tmp_path / 'leases', clock=lambda: now[0])
    monkeypatch.setattr(authority, 'ResourceLeaseStore', lambda: store)
    original = (Path(__file__).resolve().parents[1] / 'api/routes/runtime/resource_leases.py').read_text(encoding='utf-8')
    source = tmp_path / 'backend/api/routes/runtime/resource_leases.py'
    source.parent.mkdir(parents=True)
    source.write_text(original, encoding='utf-8')
    app = FastAPI()
    module = LocalApiReload(app, tmp_path, LocalApi('backend/api/routes/runtime/resource_leases.py', '/api/resource-leases', 'resource-leases'))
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

def test_group_rejects_duplicate_sources_and_routes(tmp_path):
    from backend.core.services.local_api_reload import validate_local_specs
    spec = LocalApi('backend/api/first.py', '/example', 'group', ('backend/api/second.py',))
    with pytest.raises(ValueError):
        validate_local_specs([spec, LocalApi('backend/api/second.py', '/other', 'other')])
    source = "from fastapi import APIRouter\nrouter=APIRouter()\n@router.get('/value')\ndef value(): return 1\n"
    for name in spec.sources:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding='utf-8')
    app = FastAPI()
    before = list(app.routes)
    with pytest.raises(ValueError, match='组内路由重复'):
        LocalApiReload(app, tmp_path, spec)
    assert app.routes == before


def test_group_construction_race_retries(tmp_path, monkeypatch):
    import backend.core.services.local_api_reload as loader
    spec = LocalApi('backend/api/first.py', '/example', 'group', ('backend/api/second.py',))
    for i, name in enumerate(spec.sources):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"from fastapi import APIRouter\nrouter=APIRouter()\n@router.get('/value{i}')\ndef value(): return 1\n", encoding='utf-8')
    app = FastAPI()
    module = LocalApiReload(app, tmp_path, spec)
    old = list(module.routes)
    first, second = module.paths
    first.write_text(first.read_text().replace('return 1','return 2'), encoding='utf-8')
    original = loader.validate_local_router
    touched = []
    def validate(router):
        original(router)
        if not touched:
            touched.append(1)
            second.write_text(second.read_text().replace('return 1','return 3'), encoding='utf-8')
    monkeypatch.setattr(loader,'validate_local_router',validate)
    module.refresh()
    assert module.routes == old and module.error
    module.refresh()
    assert module.describe()['state'] == 'active'
    with TestClient(app) as client:
        assert client.get('/example/value0').json() == 2
        assert client.get('/example/value1').json() == 3
