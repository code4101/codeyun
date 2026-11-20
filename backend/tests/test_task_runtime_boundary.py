"""Host state survives adapter imports; tests never start real service commands."""
import ast
import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace

from backend.core.services import task_runtime as runtime
from backend.core.runtime import websocket_connections as connections


def test_adapter_generations_share_host_state():
    from backend.api.routes.runtime import task_manager as legacy
    from backend.core.runtime.websocket_connections import manager
    from backend.core.services import task_contracts
    assert legacy.task_manager is runtime.task_manager
    assert legacy.CreateTaskRequest is task_contracts.CreateTaskRequest
    assert manager is connections.manager
    # Loading fresh adapters must not recreate schedulers or connection rooms.
    for name in ('task_manager', 'websocket_manager'):
        path = Path(__file__).parents[1] / 'api' / (name + '.py')
        spec = importlib.util.spec_from_file_location('isolated_' + name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if name == 'task_manager':
            assert module.task_manager is runtime.task_manager
        else:
            assert module.manager is manager
    assert not runtime.task_manager.scheduler.running


def test_lifespan_starts_once_and_stops_scheduler(monkeypatch):
    events = []
    class Scheduler:
        running = False
        def start(self):
            self.running = True
            events.append('start')
        def shutdown(self, wait):
            self.running = False
            events.append('stop')
    fake = SimpleNamespace(scheduler=Scheduler(), _runtime_state_initialized=False,
        _get_local_device_id=lambda: 'fake',
        initialize_runtime_state=lambda **kw: events.append('initialize'))
    monkeypatch.setattr(runtime, 'task_manager', fake)
    monkeypatch.setattr(runtime.device_manager, 'get_device', lambda _: None)
    monkeypatch.setattr(runtime, '_status_broadcaster_task', None)
    async def scenario():
        await runtime.start_task_manager_services()
        first = runtime._status_broadcaster_task
        await runtime.start_task_manager_services()
        assert runtime._status_broadcaster_task is first
        await runtime.stop_task_manager_services()
        await asyncio.sleep(0)
        assert first.cancelled()
        await runtime.stop_task_manager_services()
        assert runtime._status_broadcaster_task is None
    asyncio.run(scenario())
    assert events == ['start', 'initialize', 'stop']


def test_connection_registry_preserves_protocol_and_broadcast():
    registry = connections.ConnectionManager()
    received = []
    class Socket:
        headers = {'sec-websocket-protocol': 'token, second'}
        async def accept(self, **kwargs): received.append(kwargs)
        async def send_json(self, payload): received.append(payload)
    socket = Socket()
    async def scenario():
        await registry.connect(socket, 'task_logs:sample')
        await registry.broadcast_log('sample', 'line')
        registry.disconnect(socket, 'task_logs:sample')
    asyncio.run(scenario())
    assert received == [{'subprotocol': 'token'}, {'type': 'log', 'data': 'line'}]
    assert not registry.rooms


def test_selected_core_owners_do_not_import_http_adapters():
    root = Path(__file__).parents[1]
    for path in ('core/services/task_runtime.py', 'core/services/task_contracts.py',
                 'core/services/monitor.py', 'core/runtime/management.py',
                 'core/runtime/websocket_connections.py', 'core/runtime/note_documents.py',
                 'core/notes/management.py', 'core/access/feature_access_events.py'):
        tree = ast.parse((root / path).read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or '').startswith('backend.api'), path
            elif isinstance(node, ast.Import):
                assert not any(a.name.startswith('backend.api') for a in node.names), path
