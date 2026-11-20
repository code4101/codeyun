"""Catalog HTTP contracts use synthetic devices and never scan or contact peers."""
import ast
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.api.routes.resources import filesystem as fs
from backend.api.routes.devices import device_entries as devices
from backend.core.devices import file_catalog as core
from backend.core.resources.filesystem_contracts import (
    DeviceFileSyncRequest, DeviceFileScanRequest, DeviceFileWeightUpdateRequest, filesystem_payload,
)
from backend.models import UserDevice


CASES = [
    ('sync', 'device-files/sync', 'sync_device_file_records', DeviceFileSyncRequest,
     {'items': [{'absolute_path': 'synthetic/file', 'file_size': 7}], 'mark_missing_as_dangling': True, 'scope_prefixes': ['synthetic']}),
    ('scan', 'device-files/scan', 'scan_device_file_records', DeviceFileScanRequest,
     {'absolute_path': 'synthetic', 'recursive': False, 'hash_mode': 'never', 'mark_missing_as_dangling': False}),
    ('weight', 'weight', 'update_device_file_weight_for_request', DeviceFileWeightUpdateRequest,
     {'absolute_path': 'synthetic/file', 'weight': 4}),
]


@pytest.fixture
def boundary(monkeypatch):
    entry = UserDevice(entry_id='entry', device_id='synthetic-device', user_id=7,
                       mode='local', token='synthetic', is_active=True)
    session = SimpleNamespace(get=lambda *a: entry)
    app = FastAPI()
    app.include_router(fs.router, prefix='/fs')
    app.include_router(devices.router, prefix='/devices')
    app.dependency_overrides[devices.get_session] = lambda: session
    app.dependency_overrides[devices.get_current_user_from_token] = lambda: SimpleNamespace(id=7)
    monkeypatch.setattr(fs, 'get_device_id', lambda: 'local-device')
    calls = []
    for module in (fs, devices):
        for _, _, name, _, _ in CASES:
            def invoke(req, got_session, *, device_id, _name=name):
                assert got_session is session
                calls.append((_name, req.model_dump(), device_id))
                return {'operation': _name}
            monkeypatch.setattr(module, name, invoke)
    with TestClient(app) as client:
        yield client, entry, calls, app, session


@pytest.mark.parametrize('operation,fs_path,name,dto,payload', CASES)
def test_local_http_and_device_routes_delegate_complete_request(boundary, operation, fs_path, name, dto, payload):
    client, _, calls, _, _ = boundary
    for path, device_id in [(f'/fs/{fs_path}', 'local-device'),
                            (f'/devices/entry/files/{operation}', 'synthetic-device')]:
        response = client.post(path, json=payload)
        assert response.status_code == 200, response.text
        assert response.json() == {'operation': name}
        assert calls.pop() == (name, dto(**payload).model_dump(), device_id)
    assert not calls


@pytest.mark.parametrize('operation,fs_path,name,dto,payload', CASES)
def test_remote_request_preserves_proxy_and_local_mirror(boundary, monkeypatch, operation, fs_path, name, dto, payload):
    client, entry, calls, _, session = boundary
    entry.mode = 'remote'
    remote, mirrors = [], []
    def fetch(got_entry, method, path, **kwargs):
        assert got_entry is entry
        remote.append((method, path, kwargs))
        return {'remote': True, 'weight': 4, 'items': []}, None
    monkeypatch.setattr(devices, '_fetch_remote_json', fetch)
    monkeypatch.setattr(devices, '_mirror_scanned_device_files_to_cache', lambda *args: mirrors.append(args))
    monkeypatch.setattr(devices, '_resolve_device_file_identity', lambda *a: 'synthetic/file')
    monkeypatch.setattr(devices, 'update_device_file_weight', lambda *a, **kw: mirrors.append((a, kw)))
    response = client.post(f'/devices/entry/files/{operation}', json=payload)
    assert response.status_code == 200 and response.json()['remote']
    kwargs = {'json_body': filesystem_payload(dto(**payload))}
    if operation == 'scan':
        kwargs['timeout'] = 30
    assert remote == [('POST', f'/fs/{fs_path}', kwargs)]
    if operation == 'sync':
        assert calls == [(name, dto(**payload).model_dump(), entry.device_id)]
        assert not mirrors
    else:
        assert not calls and len(mirrors) == 1


def test_device_access_and_auth_reject_before_catalog_or_peer(boundary, monkeypatch):
    client, entry, calls, app, _ = boundary
    monkeypatch.setattr(devices, '_fetch_remote_json', lambda *a, **k: pytest.fail('Denied peer access'))
    for owner, active, status in [(8, True, 404), (7, False, 400)]:
        entry.user_id, entry.is_active = owner, active
        for mode in ('local', 'remote'):
            entry.mode = mode
            for operation, _, _, _, payload in CASES:
                assert client.post(f'/devices/entry/files/{operation}', json=payload).status_code == status
    def denied():
        raise HTTPException(401, 'synthetic')
    app.dependency_overrides[devices.get_current_user_from_token] = denied
    for operation, _, _, _, payload in CASES:
        assert client.post(f'/devices/entry/files/{operation}', json=payload).status_code == 401
    assert not calls


def test_invalid_contracts_do_not_call_catalog(boundary):
    client, _, calls, _, _ = boundary
    for prefix in ('/fs/device-files', '/devices/entry/files'):
        assert client.post(prefix + '/sync', json={'items': [{}]}).status_code == 422
        assert client.post(prefix + '/scan', json={'hash_mode': 'bad'}).status_code == 422
    for prefix in ('/fs', '/devices/entry/files'):
        assert client.post(prefix + '/weight', json={'weight': 'bad'}).status_code == 422
    assert not calls


def test_core_aliases_and_maintenance_import_contract():
    for _, _, name, _, _ in CASES:
        assert getattr(fs, name) is getattr(core, name)
        assert getattr(devices, name) is getattr(core, name)
    script = Path(__file__).resolve().parents[2] / 'scripts/resources/rebuild_mn_media_indexes.py'
    tree = ast.parse(script.read_text(encoding='utf-8'))
    imports = [node.module for node in tree.body if isinstance(node, ast.ImportFrom)]
    assert not any(name.startswith('backend.api') for name in imports)
    assert 'backend.core.devices.file_catalog' in imports


def test_maintenance_script_imports_without_http_database_or_work(tmp_path):
    script = '''
import importlib.abc, runpy, subprocess, sys, threading
from unittest.mock import patch
from sqlalchemy.engine import Engine
class NoApi(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'backend.api' or fullname.startswith('backend.api.'):
            raise AssertionError(fullname)
sys.meta_path.insert(0, NoApi())
with patch.object(Engine, 'connect', side_effect=AssertionError('database opened')), patch.object(threading.Thread, 'start', side_effect=AssertionError('thread started')), patch.object(subprocess, 'Popen', side_effect=AssertionError('process started')):
    namespace = runpy.run_path('scripts/resources/rebuild_mn_media_indexes.py', run_name='catalog_import_probe')
    from backend.core.devices.file_catalog import scan_device_file_records
    assert namespace['scan_device_file_records'] is scan_device_file_records
    assert callable(namespace['main'])
'''
    result = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, 'CODEYUN_ENV': 'test', 'CODEYUN_LOAD_DOTENV': '0',
             'CODEYUN_DATA_DIR': str(tmp_path / 'data'), 'CODEYUN_MACHINE_STATE_DIR': str(tmp_path / 'machine')},
        capture_output=True, text=True, timeout=40,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert result.returncode == 0, result.stdout + result.stderr
