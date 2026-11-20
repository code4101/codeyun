"""HTTP adapters preserve Labelme rename contracts without accessing real files."""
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
from backend.core.resources import labelme_files as core
from backend.core.resources.filesystem_contracts import LabelmeRenameRequest, filesystem_payload
from backend.models import UserDevice


@pytest.fixture
def boundary(monkeypatch):
    entry = UserDevice(entry_id='entry', device_id='device', user_id=7, mode='local', token='synthetic', is_active=True)
    app = FastAPI(); app.include_router(fs.router,prefix='/fs');app.include_router(devices.router,prefix='/devices')
    app.dependency_overrides[devices.get_session] = lambda: SimpleNamespace(get=lambda *a: entry)
    app.dependency_overrides[devices.get_current_user_from_token] = lambda: SimpleNamespace(id=7)
    calls=[]
    def fake(req):calls.append(req.model_dump());return {'ok':True}
    for module in (fs,devices):monkeypatch.setattr(module,'rename_labelme_annotation_pair',fake)
    monkeypatch.setattr(devices,'_proxy_request',lambda *a,**k:pytest.fail('unexpected network'))
    with TestClient(app) as client:yield client,entry,calls,app


PAYLOAD={'root':'synthetic','path':'old.jpg','base_root':'synthetic','base_path':'data','target_relative_path':'next.jpg','overwrite':True,'encoding':'utf-8'}
URLS=['/fs/labelme/rename','/devices/entry/files/labelme/rename']


def test_local_dto_and_remote_projection(boundary,monkeypatch):
    client,entry,calls,_=boundary
    for url in URLS:assert client.post(url,json=PAYLOAD).status_code==200
    dto=LabelmeRenameRequest(**PAYLOAD)
    assert calls==[dto.model_dump(),dto.model_dump()]
    entry.mode='remote';remote=[]
    def proxy(e,method,path,**kwargs):remote.append((e,method,path,kwargs));return {'remote':True}
    monkeypatch.setattr(devices,'_proxy_request',proxy)
    assert client.post(URLS[1],json=PAYLOAD).json()=={'remote':True}
    assert remote==[(entry,'POST','/fs/labelme/rename',{'json_body':filesystem_payload(dto)})]


@pytest.mark.parametrize('owner,active,status',[(8,True,404),(7,False,400)])
def test_device_guards(boundary,owner,active,status):
    client,entry,calls,_=boundary;entry.user_id=owner;entry.is_active=active
    for mode in ('local','remote'):
        entry.mode=mode;assert client.post(URLS[1],json=PAYLOAD).status_code==status
    assert not calls


def test_auth_and_validation(boundary):
    client,entry,calls,app=boundary
    for url in URLS:assert client.post(url,json={'overwrite':'not-bool'}).status_code==422
    def denied():raise HTTPException(401,'synthetic')
    app.dependency_overrides[devices.get_current_user_from_token]=denied
    assert client.post(URLS[1],json=PAYLOAD).status_code==401
    assert not calls


@pytest.mark.parametrize('status',[400,403,409,500])
def test_errors_pass_through(boundary,monkeypatch,status):
    client,_,calls,_=boundary
    detail={'message':'conflict','target_image_exists':True} if status==409 else 'original detail'
    def fail(req):raise HTTPException(status,detail)
    for module in (fs,devices):monkeypatch.setattr(module,'rename_labelme_annotation_pair',fail)
    for url in URLS:
        response=client.post(url,json=PAYLOAD)
        assert response.status_code==status and response.json()=={'detail':detail}
    assert not calls


def test_legacy_exports_are_single_provider():
    assert fs.rename_labelme_annotation_pair is devices.rename_labelme_annotation_pair is core.rename_labelme_annotation_pair
    assert fs._paths_equal is core._paths_equal
    assert fs.LabelmeRenameRequest is devices.LabelmeRenameRequest is core.LabelmeRenameRequest is LabelmeRenameRequest


def test_fresh_core_import_without_http_or_background(tmp_path):
    script='''
import importlib.abc,sys,threading,subprocess
from unittest.mock import patch
class Guard(importlib.abc.MetaPathFinder):
 def find_spec(self,fullname,path=None,target=None):
  if fullname=='backend.api' or fullname.startswith('backend.api.'):raise AssertionError(fullname)
sys.meta_path.insert(0,Guard())
with patch.object(threading.Thread,'start',side_effect=AssertionError('thread')),patch.object(subprocess,'Popen',side_effect=AssertionError('process')):
 from backend.core.resources.labelme_files import rename_labelme_annotation_pair
 assert callable(rename_labelme_annotation_pair)
'''
    result=subprocess.run([sys.executable,'-c',script],cwd=Path(__file__).resolve().parents[2],env={**os.environ,'CODEYUN_DATA_DIR':str(tmp_path/'data'),'CODEYUN_MACHINE_STATE_DIR':str(tmp_path/'machine'),'CODEYUN_ENV':'test','CODEYUN_LOAD_DOTENV':'0'},capture_output=True,text=True,timeout=40,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    assert result.returncode==0,result.stdout+result.stderr
