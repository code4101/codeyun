"""Shared protocol/transport boundaries; no native Codex or remote device access."""
import ast
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException, Response
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError

from backend.api.routes.codex import codex_sessions as codex
from backend.api.routes.devices import device_entries as devices
from backend.api.routes.resources import filesystem as fs
from backend.api.protocols.codex import translate_codex_error
from backend.api.protocols.filesystem import build_file_response
from backend.core.ai.chat import OllamaClientError
from backend.core.codex import session_contracts as contracts
from backend.models import UserDevice


def test_legacy_models_and_error_exports_have_one_owner():
    classes = [value for value in vars(contracts).values()
               if isinstance(value, type) and issubclass(value, BaseModel) and value is not BaseModel]
    assert len(classes) == 17
    for model in classes:
        assert getattr(codex, model.__name__) is model
    for name in ('CodexDailySummaryGenerateRequest', 'CodexDailySummaryRunRequest', 'CodexDailySummaryRunRead'):
        assert getattr(devices, name) is getattr(contracts, name)
    assert codex._translate_codex_error is devices._translate_codex_error is translate_codex_error
    assert fs.build_file_response is devices.build_file_response is build_file_response


def test_protocol_defaults_are_independent_and_nested_models_preserved():
    request = contracts.CodexDailySummaryRunRequest(date='2026-11-19')
    assert request.model_dump() == {'date': '2026-11-19', 'root_dir': None, 'model': None, 'force': False}
    with pytest.raises(ValidationError):
        contracts.CodexDailySummaryRunRequest.model_validate({})
    values = dict(root_dir='synthetic', total_threads=0, total_turns=0, turns=[], segments=[])
    left = contracts.CodexWorkloadResponse(**values)
    right = contracts.CodexWorkloadResponse(**values)
    left.day_seconds['day'] = 5
    assert right.day_seconds == {}
    schema = contracts.CodexDailySummaryRunRead.model_json_schema()
    assert 'CodexDailySummaryResponse' in schema['$defs']
    assert 'CodexDailySummaryThread' in schema['$defs']
    assert 'CodexDailySummaryTypeItem' in schema['$defs']


@pytest.mark.parametrize('error,status,detail', [
    (FileNotFoundError('missing'), 404, 'missing'),
    (NotADirectoryError('directory required'), 400, 'directory required'),
    (KeyError('unknown'), 404, "'unknown'"),
    (ValueError('invalid'), 400, 'invalid'),
    (OllamaClientError('provider rejected'), 400, 'provider rejected'),
    (RuntimeError('private source detail'), 500, '读取 Codex 会话失败'),
])
def test_error_classification_keeps_legacy_contract(error, status, detail):
    result = translate_codex_error(error)
    assert result.status_code == status and result.detail == detail


@pytest.fixture
def boundary(monkeypatch):
    entry = UserDevice(entry_id='entry', user_id=7, device_id='peer', mode='local', is_active=True)
    session = SimpleNamespace(get=lambda *args: entry)
    app = FastAPI()
    app.include_router(codex.router, prefix='/codex')
    app.include_router(fs.router, prefix='/fs')
    app.include_router(devices.router, prefix='/devices')
    app.dependency_overrides[devices.get_session] = lambda: session
    app.dependency_overrides[devices.get_current_user_from_token] = lambda: SimpleNamespace(id=7)
    app.dependency_overrides[codex.verify_api_token] = lambda: SimpleNamespace(device_id='host')
    monkeypatch.setattr(devices, '_proxy_request', lambda *args, **kwargs: pytest.fail('unexpected remote request'))
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, entry=entry, session=session, app=app)


def run_payload():
    return dict(id='run', root_dir='synthetic', date='2026-11-19', timezone='Asia/Shanghai',
                provider='synthetic', generated_by='empty', prompt_version='v1', status='queued',
                stage='queued', stage_label='Queued', created_at=1.0, updated_at=1.0)


@pytest.mark.parametrize('prefix,module,scope,user_id', [
    ('/codex', codex, 'device:host', None),
    ('/devices/entry/codex', devices, 'entry:entry', 7),
])
def test_daily_summary_submission_retains_scope_and_protocol(boundary, monkeypatch, prefix, module, scope, user_id):
    calls = []
    monkeypatch.setattr(module, 'start_codex_daily_summary_run', lambda *a, **kw: calls.append((a, kw)) or run_payload())
    response = boundary.client.post(prefix+'/daily-summary/runs', json={
        'date': '2026-11-19', 'root_dir': 'synthetic', 'model': 'synthetic-model', 'force': True,
    })
    assert response.status_code == 200
    assert response.json() == contracts.CodexDailySummaryRunRead(**run_payload()).model_dump()
    assert calls[0][0] == (scope, 'synthetic', '2026-11-19')
    assert calls[0][1] == dict(model='synthetic-model', force=True, session=boundary.session,
                               **({'user_id': user_id} if user_id is not None else {}))
    assert boundary.client.post(prefix+'/daily-summary/runs', json={}).status_code == 422
    assert len(calls) == 1


@pytest.mark.parametrize('prefix,module,scope', [
    ('/codex', codex, 'device:host'), ('/devices/entry/codex', devices, 'entry:entry'),
])
def test_daily_summary_lookup_retains_owner_scope(boundary, monkeypatch, prefix, module, scope):
    calls = []
    monkeypatch.setattr(module, 'get_codex_daily_summary_run', lambda *a, **kw: calls.append((a, kw)) or run_payload())
    assert boundary.client.get(prefix+'/daily-summary/runs/run').status_code == 200
    assert calls == [((scope, 'run'), {'session': boundary.session})]


def test_remote_daily_summary_request_keeps_payload_and_timeout(boundary, monkeypatch):
    boundary.entry.mode = 'remote'
    calls = []
    monkeypatch.setattr(devices, '_proxy_request', lambda *a, **kw: calls.append((a, kw)) or run_payload())
    response = boundary.client.post('/devices/entry/codex/daily-summary/runs', json={'date': '2026-11-19'})
    assert response.status_code == 200
    assert calls == [((boundary.entry, 'POST', '/codex/daily-summary/runs'), {
        'json_body': {'date': '2026-11-19', 'root_dir': None, 'model': None, 'force': False}, 'timeout': 20,
    })]


@pytest.mark.parametrize('url', ['/fs/content', '/devices/entry/files/content'])
def test_file_content_streams_temporary_file_and_preserves_ranges(boundary, tmp_path, url):
    source = tmp_path/'input'/'样例.txt'
    source.parent.mkdir()
    source.write_bytes(b'0123456789')
    params = {'absolute_path': str(source)}
    response = boundary.client.get(url, params=params)
    assert response.status_code == 200 and response.content == b'0123456789'
    assert response.headers['content-type'].startswith('text/plain')
    assert response.headers['content-disposition'].startswith('inline;')
    partial = boundary.client.get(url, params=params, headers={'Range': 'bytes=2-5'})
    assert partial.status_code == 206 and partial.content == b'2345'
    assert partial.headers['content-range'] == 'bytes 2-5/10'
    assert source.read_bytes() == b'0123456789'


@pytest.mark.parametrize('kind,status', [('missing',404), ('directory',400)])
def test_file_content_path_errors_precede_response(boundary, tmp_path, kind, status):
    target = tmp_path if kind == 'directory' else tmp_path/'missing'
    for url in ('/fs/content','/devices/entry/files/content'):
        response = boundary.client.get(url, params={'absolute_path': str(target)})
        assert response.status_code == status


def test_file_unknown_mime_and_relative_scope_validation(tmp_path, monkeypatch):
    from backend.core.resources import filesystem_paths as paths
    root = tmp_path/'input';root.mkdir()
    source = root/'sample.no-known-mime-test';source.write_bytes(b'content')
    response = build_file_response(absolute_path=str(source))
    assert response.media_type == 'application/octet-stream'
    monkeypatch.setattr(paths, 'list_available_roots', lambda: [{'key':'test','path':str(root)}])
    with pytest.raises(HTTPException) as error:
        build_file_response('test','../outside')
    assert error.value.status_code == 400


def test_remote_file_content_forwards_range_without_local_file_access(boundary, monkeypatch):
    boundary.entry.mode = 'remote'
    calls = []
    monkeypatch.setattr(devices, '_proxy_request', lambda *a, **kw: calls.append((a, kw)) or Response(b'peer',status_code=206))
    response = boundary.client.get('/devices/entry/files/content',
        params={'root':'r','path':'file','absolute_path':'C:/synthetic/file'},
        headers={'Range':'bytes=2-5','If-Range':'etag'})
    assert response.status_code == 206 and response.content == b'peer'
    assert calls == [((boundary.entry,'GET','/fs/content'), {
        'params': {'root':'r','path':'file','absolute_path':'C:/synthetic/file'},
        'forwarded_headers': {'Range':'bytes=2-5','If-Range':'etag'},'stream_response':True,
    })]


@pytest.mark.parametrize('owner,active,status', [(8,True,404),(7,False,400)])
def test_device_permission_precedes_shared_adapters(boundary, monkeypatch, owner, active, status):
    boundary.entry.user_id, boundary.entry.is_active = owner, active
    monkeypatch.setattr(devices, 'build_file_response', lambda *a, **kw: pytest.fail('no local access'))
    monkeypatch.setattr(devices, 'start_codex_daily_summary_run', lambda *a, **kw: pytest.fail('no summary'))
    for mode in ('local','remote'):
        boundary.entry.mode = mode
        assert boundary.client.get('/devices/entry/files/content').status_code == status
        assert boundary.client.post('/devices/entry/codex/daily-summary/runs',json={'date':'2026-11-19'}).status_code == status


def test_nontransport_consumers_import_original_core_providers():
    from backend.api.routes.ai import ai_git_repos
    from backend.api.routes.library import pdf_documents
    from backend.core.ai.git_contracts import GitToolInspectRequest, GitToolInspectResponse
    from backend.core.resources.filesystem_paths import resolve_request_path
    assert ai_git_repos.GitToolInspectRequest is GitToolInspectRequest
    assert ai_git_repos.GitToolInspectResponse is GitToolInspectResponse
    assert pdf_documents.resolve_request_path is resolve_request_path
    tree = ast.parse((Path(__file__).parents[1]/'api'/'wechat_archive.py').read_text(encoding='utf-8'))
    imports = [n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and
               any(a.name == 'list_directory_items' for a in n.names)]
    assert len(imports) == 1 and imports[0].module == 'backend.core.resources.filesystem_directory'


@pytest.mark.parametrize('mode', ['contracts','device-adapter'])
def test_fresh_import_has_no_router_coupling_or_background(tmp_path, mode):
    script = '''
import importlib.abc,sys,threading,subprocess
from unittest.mock import patch
class Guard(importlib.abc.MetaPathFinder):
 def find_spec(self,fullname,path=None,target=None):
  if MODE=='contracts':
   blocked=fullname=='backend.api' or fullname.startswith('backend.api.') or fullname in ('backend.db','backend.core.codex.sessions')
  else:
   blocked=fullname in ('backend.api.routes.resources.filesystem','backend.api.routes.codex.codex_sessions','backend.api.routes.ai.git_tools')
  if blocked:raise AssertionError(fullname)
sys.meta_path.insert(0,Guard())
with patch.object(threading.Thread,'start',side_effect=AssertionError('thread')),patch.object(subprocess,'Popen',side_effect=AssertionError('process')):
 if MODE=='contracts':
  from backend.core.codex.session_contracts import CodexDailySummaryRunRead
  assert CodexDailySummaryRunRead.model_json_schema()['title']=='CodexDailySummaryRunRead'
 else:
  from backend.api import device_entries
  assert device_entries.router.routes
'''.replace('MODE', repr(mode))
    result = subprocess.run([sys.executable,'-c',script],cwd=Path(__file__).resolve().parents[2],
        env={**os.environ,'CODEYUN_DATA_DIR':str(tmp_path/'data'),'CODEYUN_MACHINE_STATE_DIR':str(tmp_path/'machine'),
             'CODEYUN_ENV':'test','CODEYUN_LOAD_DOTENV':'0'},capture_output=True,text=True,timeout=40,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    assert result.returncode == 0, result.stdout+result.stderr


@pytest.mark.parametrize('script_name', ['build_wechat_chat_book', 'import_wechat_daily_notes'])
def test_wechat_maintenance_script_imports_core_without_io(tmp_path, script_name):
    script = '''
import importlib.abc,importlib.util,sys,threading,subprocess,sqlite3,socket
from pathlib import Path
from unittest.mock import patch
from sqlalchemy.engine import Engine
import requests
class Guard(importlib.abc.MetaPathFinder):
 def find_spec(self,fullname,path=None,target=None):
  if fullname=='backend.api' or fullname.startswith('backend.api.'):
   raise AssertionError('HTTP router imported: '+fullname)
sys.meta_path.insert(0,Guard())
with patch.object(threading.Thread,'start',side_effect=AssertionError('thread')), \\
     patch.object(subprocess,'Popen',side_effect=AssertionError('process')), \\
     patch.object(sqlite3,'connect',side_effect=AssertionError('SQLite connection')), \\
     patch.object(Engine,'connect',side_effect=AssertionError('database connection')), \\
     patch.object(requests.sessions.Session,'request',side_effect=AssertionError('HTTP request')), \\
     patch.object(socket.socket,'connect',side_effect=AssertionError('network connection')):
 spec=importlib.util.spec_from_file_location(SCRIPT_NAME,Path('scripts')/(SCRIPT_NAME+'.py'))
 module=importlib.util.module_from_spec(spec)
 sys.modules[SCRIPT_NAME]=module
 spec.loader.exec_module(module)
 from backend.core.messaging import wechat_archive_storage as storage
 if SCRIPT_NAME=='build_wechat_chat_book':
  from backend.core.library.rich_text_management import upsert_derived_rich_text_book
  assert module._open_wechat_db_storage is storage.open_wechat_db_storage
  assert module.upsert_derived_rich_text_book is upsert_derived_rich_text_book
 else:
  assert module._settings_wechat_db_storage_path is storage._settings_wechat_db_storage_path
 assert callable(module.main)
 assert not any(name=='backend.api' or name.startswith('backend.api.') for name in sys.modules)
'''.replace('SCRIPT_NAME', repr(script_name))
    result = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, 'CODEYUN_DATA_DIR':str(tmp_path/'data'),
             'CODEYUN_MACHINE_STATE_DIR':str(tmp_path/'machine'),
             'CODEYUN_ENV':'test', 'CODEYUN_LOAD_DOTENV':'0'},
        capture_output=True, text=True, timeout=40,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert result.returncode == 0, result.stdout+result.stderr
