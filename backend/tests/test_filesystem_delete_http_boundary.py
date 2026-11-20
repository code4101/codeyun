"""Deletion HTTP contracts use synthetic devices and never execute deletion."""
import ast
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.api.routes.resources import filesystem as fs
from backend.api.routes.devices import device_entries as devices
from backend.core.resources import filesystem_delete as core
from backend.core.resources.filesystem_contracts import DeleteEntryRequest, filesystem_payload
from backend.models import UserDevice


CASES = [
    ('POST', '/delete', 'delete_scoped_entry', 900),
    ('POST', '/delete/async', 'enqueue_delete_scoped_entry', 20),
    ('GET', '/delete-tasks', 'list_delete_task_snapshots', 20),
    ('GET', '/delete-tasks/synthetic-task', 'get_delete_task_snapshot', 20),
]
PAYLOAD = {'root': 'synthetic', 'path': 'nested/file', 'absolute_path': '', 'recursive': True}


@pytest.fixture
def boundary(monkeypatch):
    entry = UserDevice(entry_id='entry', device_id='synthetic-device', user_id=7,
                       mode='local', token='synthetic', is_active=True)
    session = SimpleNamespace(get=lambda *args: entry)
    app = FastAPI()
    app.include_router(fs.router, prefix='/fs')
    app.include_router(devices.router, prefix='/devices')
    app.dependency_overrides[devices.get_session] = lambda: session
    app.dependency_overrides[devices.get_current_user_from_token] = lambda: SimpleNamespace(id=7)
    calls = []
    for module in (fs, devices):
        for _, _, name, _ in CASES:
            def fake(*args, _name=name, **kwargs):
                calls.append((_name, args, kwargs))
                return {'synthetic': _name}
            monkeypatch.setattr(module, name, fake)
    # Fail closed if an adapter unexpectedly bypasses its substituted application.
    monkeypatch.setattr(core, '_delete_path_with_permission_retry', lambda *a: pytest.fail('unexpected deletion'))
    monkeypatch.setattr(core, 'popen_service', lambda *a, **k: pytest.fail('unexpected process'))
    monkeypatch.setattr(devices, '_proxy_request', lambda *a, **k: pytest.fail('unexpected peer'))
    with TestClient(app) as client:
        yield client, entry, calls, app


def request(client, method, path):
    return client.request(method, path, **({'json': PAYLOAD} if method == 'POST' else {}))


@pytest.mark.parametrize('method,suffix,name,timeout', CASES)
def test_local_routes_preserve_arguments_and_device_metadata(boundary, method, suffix, name, timeout):
    client, entry, calls, _ = boundary
    for prefix in ('/fs', '/devices/entry/files'):
        response = request(client, method, prefix + suffix)
        assert response.status_code == 200, response.text
        assert response.json() == {'synthetic': name}
        if method == 'POST':
            args = ('synthetic', 'nested/file')
            kwargs = {'absolute_path': '', 'recursive': True}
            if prefix.startswith('/devices'):
                kwargs['metadata'] = {'entry_id': entry.entry_id, 'device_id': entry.device_id}
        else:
            args = ('synthetic-task',) if name == 'get_delete_task_snapshot' else ()
            kwargs = {'entry_id': entry.entry_id} if prefix.startswith('/devices') else {}
        assert calls.pop() == (name, args, kwargs)
    assert not calls


@pytest.mark.parametrize('method,suffix,name,timeout', CASES)
def test_remote_routes_preserve_method_path_payload_and_timeout(boundary, monkeypatch, method, suffix, name, timeout):
    client, entry, calls, _ = boundary
    entry.mode = 'remote'
    proxied = []
    def proxy(got_entry, got_method, path, **kwargs):
        assert got_entry is entry
        proxied.append((got_method, path, kwargs))
        return {'remote': True}
    monkeypatch.setattr(devices, '_proxy_request', proxy)
    response = request(client, method, '/devices/entry/files' + suffix)
    assert response.status_code == 200 and response.json() == {'remote': True}
    expected = {'timeout': timeout}
    if method == 'POST':
        expected['json_body'] = filesystem_payload(DeleteEntryRequest(**PAYLOAD))
    assert proxied == [(method, '/fs' + suffix, expected)]
    assert not calls


@pytest.mark.parametrize('owner,active,status', [(8, True, 404), (7, False, 400)])
def test_device_guards_precede_local_and_remote_execution(boundary, owner, active, status):
    client, entry, calls, _ = boundary
    entry.user_id, entry.is_active = owner, active
    for mode in ('local', 'remote'):
        entry.mode = mode
        for method, suffix, _, _ in CASES:
            assert request(client, method, '/devices/entry/files' + suffix).status_code == status
    assert not calls


def test_missing_auth_precedes_execution(boundary):
    client, _, calls, app = boundary
    def denied():
        raise HTTPException(401, 'synthetic unauthenticated')
    app.dependency_overrides[devices.get_current_user_from_token] = denied
    for method, suffix, _, _ in CASES:
        assert request(client, method, '/devices/entry/files' + suffix).status_code == 401
    assert not calls


def test_invalid_request_contract_never_reaches_provider(boundary):
    client, _, calls, _ = boundary
    for prefix in ('/fs', '/devices/entry/files'):
        for suffix in ('/delete', '/delete/async'):
            for payload in ({'recursive': 'not-a-bool'}, {'path': []}):
                assert client.post(prefix + suffix, json=payload).status_code == 422
    assert not calls


@pytest.mark.parametrize('status', [400, 403, 404, 409, 500])
def test_existing_application_exceptions_pass_through(boundary, monkeypatch, status):
    client, _, calls, _ = boundary
    def fail(*args, **kwargs):
        raise HTTPException(status, 'synthetic retained detail')
    for module in (fs, devices):
        for _, _, name, _ in CASES:
            monkeypatch.setattr(module, name, fail)
    for prefix in ('/fs', '/devices/entry/files'):
        for method, suffix, _, _ in CASES:
            response = request(client, method, prefix + suffix)
            assert response.status_code == status
            assert response.json() == {'detail': 'synthetic retained detail'}
    assert not calls


def test_all_legacy_exports_share_provider_objects():
    path = Path(fs.__file__)
    tree = ast.parse(path.read_text(encoding='utf-8'))
    imports = [node for node in tree.body if isinstance(node, ast.ImportFrom)
               and node.module == 'backend.core.resources.filesystem_delete']
    assert len(imports) == 1 and len(imports[0].names) == 31
    for alias in imports[0].names:
        assert getattr(fs, alias.asname or alias.name) is getattr(core, alias.name)
    for _, _, name, _ in CASES:
        assert getattr(devices, name) is getattr(core, name)
    assert fs.DeleteEntryRequest is DeleteEntryRequest
    assert devices.DeleteEntryRequest is DeleteEntryRequest
