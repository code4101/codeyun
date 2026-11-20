"""Text-file HTTP contracts with synthetic devices and substituted I/O."""
from pathlib import Path
from types import SimpleNamespace
import os
import subprocess
import sys

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from backend.api.routes.resources import filesystem as fs
from backend.api.routes.devices import device_entries as devices
from backend.core.resources import filesystem_text as core
from backend.core.resources.filesystem_contracts import TextFileWriteRequest, filesystem_payload
from backend.models import UserDevice


@pytest.fixture
def boundary(monkeypatch):
    entry = UserDevice(entry_id='entry', device_id='device', user_id=7, mode='local', token='synthetic', is_active=True)
    app = FastAPI()
    app.include_router(fs.router, prefix='/fs')
    app.include_router(devices.router, prefix='/devices')
    app.dependency_overrides[devices.get_session] = lambda: SimpleNamespace(get=lambda *a: entry)
    app.dependency_overrides[devices.get_current_user_from_token] = lambda: SimpleNamespace(id=7)
    calls = []
    for module in (fs, devices):
        for name in ('read_text_file', 'write_text_file'):
            def fake(*args, _name=name, **kwargs):
                calls.append((_name, args, kwargs))
                return {'operation': _name}
            monkeypatch.setattr(module, name, fake)
    monkeypatch.setattr(devices, '_fetch_remote_json', lambda *a, **k: pytest.fail('unexpected network'))
    with TestClient(app) as client:
        yield client, entry, calls, app


URLS = ['/fs/text', '/devices/entry/files/text']
PARAMS = {'root': 'synthetic', 'path': 'nested/a.txt', 'absolute_path': '', 'encoding': 'utf-16'}
PAYLOAD = {**PARAMS, 'text': '保留文本\nsecond line'}


@pytest.mark.parametrize('method', ['GET', 'POST'])
def test_local_arguments_and_dto_are_preserved(boundary, method):
    client, _, calls, _ = boundary
    for url in URLS:
        response = client.request(method, url, **({'params': PARAMS} if method == 'GET' else {'json': PAYLOAD}))
        assert response.status_code == 200
        name = 'read_text_file' if method == 'GET' else 'write_text_file'
        kwargs = {'absolute_path': '', 'encoding': 'utf-16'}
        if method == 'POST':
            kwargs['text'] = PAYLOAD['text']
        assert calls.pop() == (name, ('synthetic', 'nested/a.txt'), kwargs)
    assert not calls


@pytest.mark.parametrize('method', ['GET', 'POST'])
def test_remote_projection_preserves_query_and_payload(boundary, monkeypatch, method):
    client, entry, calls, _ = boundary
    entry.mode = 'remote'
    seen = []
    def fetch(e, verb, path, **kwargs):
        seen.append((e, verb, path, kwargs))
        return {'remote': True}, None
    monkeypatch.setattr(devices, '_fetch_remote_json', fetch)
    request_args = {'params': PARAMS} if method == 'GET' else {'json': PAYLOAD}
    assert client.request(method, URLS[1], **request_args).json() == {'remote': True}
    expected = {'params': {'path': 'nested/a.txt', 'encoding': 'utf-16', 'root': 'synthetic'}} if method == 'GET' else {'json_body': filesystem_payload(TextFileWriteRequest(**PAYLOAD))}
    # Both routes retain the transport provider's default timeout.
    assert seen == [(entry, method, '/fs/text', expected)]
    assert not calls


def test_remote_absolute_query_and_error_response_pass_through(boundary, monkeypatch):
    client, entry, calls, _ = boundary
    entry.mode = 'remote'
    seen = []
    sentinel = object()
    def fetch(e, method, path, **kwargs):
        seen.append(kwargs)
        return None, sentinel
    monkeypatch.setattr(devices, '_fetch_remote_json', fetch)
    monkeypatch.setattr(devices, '_proxy_response', lambda response: JSONResponse({'remote_error': response is sentinel}, status_code=503))
    response = client.get(URLS[1], params={'absolute_path': 'C:/synthetic/a.txt'})
    assert response.status_code == 503 and response.json() == {'remote_error': True}
    assert seen == [{'params': {'path': '', 'encoding': 'utf-8', 'absolute_path': 'C:/synthetic/a.txt'}}]
    response = client.post(URLS[1], json=PAYLOAD)
    assert response.status_code == 503
    assert not calls


@pytest.mark.parametrize('owner,active,status', [(8, True, 404), (7, False, 400)])
def test_device_guards_precede_io(boundary, owner, active, status):
    client, entry, calls, _ = boundary
    entry.user_id, entry.is_active = owner, active
    for mode in ('local', 'remote'):
        entry.mode = mode
        assert client.get(URLS[1]).status_code == status
        assert client.post(URLS[1], json=PAYLOAD).status_code == status
    assert not calls


def test_auth_and_request_validation(boundary):
    client, _, calls, app = boundary
    for url in URLS:
        assert client.post(url, json={'text': []}).status_code == 422
    def denied():
        raise HTTPException(401, 'synthetic')
    app.dependency_overrides[devices.get_current_user_from_token] = denied
    assert client.get(URLS[1]).status_code == 401
    assert client.post(URLS[1], json=PAYLOAD).status_code == 401
    assert not calls


@pytest.mark.parametrize('status', [400, 404, 500])
def test_original_error_details_are_preserved(boundary, monkeypatch, status):
    client, _, calls, _ = boundary
    def fail(*a, **k):
        raise HTTPException(status, 'retained error detail')
    for module in (fs, devices):
        for name in ('read_text_file', 'write_text_file'):
            monkeypatch.setattr(module, name, fail)
    for url in URLS:
        for response in (client.get(url), client.post(url, json=PAYLOAD)):
            assert response.status_code == status
            assert response.json() == {'detail': 'retained error detail'}
    assert not calls


def test_legacy_exports_and_dto_have_one_owner():
    assert fs.read_text_file is devices.read_text_file is core.read_text_file
    assert fs.write_text_file is devices.write_text_file is core.write_text_file
    assert fs.TextFileWriteRequest is devices.TextFileWriteRequest is TextFileWriteRequest


def test_fresh_core_import_has_no_http_or_background(tmp_path):
    script = '''
import importlib.abc,sys,threading,subprocess
from unittest.mock import patch
class Guard(importlib.abc.MetaPathFinder):
 def find_spec(self,fullname,path=None,target=None):
  if fullname=='backend.api' or fullname.startswith('backend.api.'):raise AssertionError(fullname)
sys.meta_path.insert(0,Guard())
with patch.object(threading.Thread,'start',side_effect=AssertionError('thread')),patch.object(subprocess,'Popen',side_effect=AssertionError('process')):
 from backend.core.resources.filesystem_text import read_text_file,write_text_file
 assert callable(read_text_file) and callable(write_text_file)
'''
    result = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, 'CODEYUN_DATA_DIR': str(tmp_path/'data'), 'CODEYUN_MACHINE_STATE_DIR': str(tmp_path/'machine'), 'CODEYUN_ENV': 'test', 'CODEYUN_LOAD_DOTENV': '0'},
        capture_output=True, text=True, timeout=40, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert result.returncode == 0, result.stdout + result.stderr
