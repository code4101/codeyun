"""Desktop-file HTTP contracts; launchers and network are always substituted."""
from pathlib import Path
from types import SimpleNamespace
import os
import subprocess
import sys

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from backend.api.routes.resources import filesystem as fs
from backend.api.routes.devices import device_entries as devices
from backend.core.resources import filesystem_desktop as core
from backend.core.resources.filesystem_contracts import RootScopedRequest, RevealEntryResponse, filesystem_payload
from backend.models import UserDevice


PAYLOAD = {'root': 'synthetic', 'path': 'nested/file.html', 'absolute_path': ''}
CASES = [('/fs/reveal', 'reveal_scoped_entry'),
         ('/devices/entry/files/reveal', 'reveal_scoped_entry'),
         ('/devices/entry/files/open-local-browser', 'open_scoped_file_in_local_browser')]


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
        for name in ('reveal_scoped_entry', 'open_scoped_file_in_local_browser'):
            def fake(*args, _name=name, **kwargs):
                calls.append((_name, args, kwargs))
                return {'operation': _name}
            monkeypatch.setattr(module, name, fake)
    for name in ('_launch_path_in_file_manager', '_launch_file_in_local_browser'):
        monkeypatch.setattr(core, name, lambda *a, **k: pytest.fail('unexpected desktop launch'))
    monkeypatch.setattr(devices, '_proxy_request', lambda *a, **k: pytest.fail('unexpected peer request'))
    with TestClient(app) as client:
        yield client, entry, calls, app


@pytest.mark.parametrize('url,name', CASES)
def test_local_adapters_preserve_request_arguments(boundary, url, name):
    client, _, calls, _ = boundary
    response = client.post(url, json=PAYLOAD)
    assert response.status_code == 200 and response.json() == {'operation': name}
    assert calls == [(name, ('synthetic', 'nested/file.html'), {'absolute_path': ''})]


def test_remote_reveal_delegates_original_payload(boundary, monkeypatch):
    client, entry, calls, _ = boundary
    entry.mode = 'remote'
    seen = []
    def proxy(e, method, path, **kwargs):
        seen.append((e, method, path, kwargs))
        return {'remote': True}
    monkeypatch.setattr(devices, '_proxy_request', proxy)
    assert client.post('/devices/entry/files/reveal', json=PAYLOAD).json() == {'remote': True}
    assert seen == [(entry, 'POST', '/fs/reveal', {'json_body': filesystem_payload(RootScopedRequest(**PAYLOAD))})]
    assert not calls


def test_remote_browser_open_reports_unsupported_without_proxy(boundary):
    client, entry, calls, _ = boundary
    entry.mode = 'remote'
    response = client.post('/devices/entry/files/open-local-browser', json=PAYLOAD)
    assert response.status_code == 200
    assert response.json() == {
        'ok': False, 'supported': False, 'launched': False, 'method': '',
        'detail': '只有本机设备文件支持直接用本地浏览器打开',
        'root': 'synthetic', 'path': 'nested/file.html', 'absolute_path': '',
        'target_path': 'nested/file.html', 'directory_path': '',
    }
    assert not calls


@pytest.mark.parametrize('owner,active,status', [(8, True, 404), (7, False, 400)])
def test_device_guards_precede_launch_or_proxy(boundary, owner, active, status):
    client, entry, calls, _ = boundary
    entry.user_id, entry.is_active = owner, active
    for mode in ('local', 'remote'):
        entry.mode = mode
        for url, _ in CASES[1:]:
            assert client.post(url, json=PAYLOAD).status_code == status
    assert not calls


def test_auth_and_validation_precede_launch(boundary):
    client, _, calls, app = boundary
    for url, _ in CASES:
        assert client.post(url, json={'path': []}).status_code == 422
    def denied():
        raise HTTPException(401, 'synthetic')
    app.dependency_overrides[devices.get_current_user_from_token] = denied
    for url, _ in CASES[1:]:
        assert client.post(url, json=PAYLOAD).status_code == 401
    assert not calls


@pytest.mark.parametrize('status', [400, 404, 500])
def test_application_errors_preserve_status_and_detail(boundary, monkeypatch, status):
    client, _, calls, _ = boundary
    def fail(*a, **k):
        raise HTTPException(status, 'retained detail')
    for module in (fs, devices):
        for name in ('reveal_scoped_entry', 'open_scoped_file_in_local_browser'):
            monkeypatch.setattr(module, name, fail)
    for url, _ in CASES:
        response = client.post(url, json=PAYLOAD)
        assert response.status_code == status and response.json() == {'detail': 'retained detail'}
    assert not calls


def test_legacy_exports_and_dto_share_one_provider():
    for name in ('_has_desktop_session', '_launch_path_in_file_manager', '_launch_file_in_local_browser', 'reveal_scoped_entry', 'open_scoped_file_in_local_browser'):
        assert getattr(fs, name) is getattr(core, name)
    assert devices.reveal_scoped_entry is core.reveal_scoped_entry
    assert devices.open_scoped_file_in_local_browser is core.open_scoped_file_in_local_browser
    assert fs.RootScopedRequest is devices.RootScopedRequest is RootScopedRequest
    assert fs.RevealEntryResponse is core.RevealEntryResponse is RevealEntryResponse


def test_fresh_core_import_has_no_http_or_desktop_side_effects(tmp_path):
    script = '''
import importlib.abc,sys,threading,subprocess,os,webbrowser
from unittest.mock import patch
class Guard(importlib.abc.MetaPathFinder):
 def find_spec(self,fullname,path=None,target=None):
  if fullname=='backend.api' or fullname.startswith('backend.api.'):raise AssertionError(fullname)
sys.meta_path.insert(0,Guard())
with patch.object(threading.Thread,'start',side_effect=AssertionError('thread')),patch.object(subprocess,'Popen',side_effect=AssertionError('process')),patch.object(webbrowser,'open_new_tab',side_effect=AssertionError('browser')),patch.object(os,'startfile',side_effect=AssertionError('desktop'),create=True):
 from backend.core.resources.filesystem_desktop import reveal_scoped_entry,open_scoped_file_in_local_browser
 assert callable(reveal_scoped_entry) and callable(open_scoped_file_in_local_browser)
'''
    result = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, 'CODEYUN_DATA_DIR': str(tmp_path/'data'), 'CODEYUN_MACHINE_STATE_DIR': str(tmp_path/'machine'), 'CODEYUN_ENV': 'test', 'CODEYUN_LOAD_DOTENV': '0'},
        capture_output=True, text=True, timeout=40, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert result.returncode == 0, result.stdout + result.stderr
