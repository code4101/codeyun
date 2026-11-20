"""Shared job application semantics through both authenticated HTTP entry points."""
from types import SimpleNamespace
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest

from backend.api.routes.admin import admin_jobs
from backend.api.routes.runtime import runtime_management
from backend.core.access.auth import get_current_active_superuser, verify_api_token
from backend.core.jobs import management as jobs
from backend.db import get_session


@pytest.fixture
def host(monkeypatch):
    calls=[]
    spec=SimpleNamespace(key='test', title='Test', category='test', description='',
                         schedule_label='', retry_label='', action=lambda: 'run-1')
    monkeypatch.setattr(jobs, 'BACKGROUND_TASK_SPECS', [spec])
    monkeypatch.setattr(jobs, 'get_background_task_spec', lambda key: spec if key=='test' else None)
    monkeypatch.setattr(jobs, 'is_background_task_visible', lambda key, session: True)
    for name in ('set_background_task_enabled','set_background_task_schedule_policy',
                 'set_background_task_deleted','refresh_background_task_schedule_states',
                 'reset_background_task_schedule','set_background_task_next_run_at'):
        def operation(*args, _name=name):
            calls.append((_name,args))
            return args[-1] if _name=='set_background_task_next_run_at' else True
        monkeypatch.setattr(jobs,name,operation)
    app=FastAPI()
    app.include_router(admin_jobs.router,prefix='/admin/background-tasks')
    app.include_router(runtime_management.router,prefix='/runtime')
    app.dependency_overrides[get_session]=lambda: object()
    app.dependency_overrides[get_current_active_superuser]=lambda: SimpleNamespace(id=1)
    app.dependency_overrides[verify_api_token]=lambda: SimpleNamespace(id='device')
    with TestClient(app) as client:
        yield SimpleNamespace(client=client,app=app,calls=calls,spec=spec)


@pytest.mark.parametrize('payload', [{}, {'next_run_at':None}, {'next_run_at':'2026-12-01T10:00:00'},
    {'schedule_policy':{'enabled':True,'trigger':{'type':'manual'}}},
    {'schedule_policy':{'enabled':False}}])
def test_schedule_application_identical_across_entries(host,payload):
    c=host.client
    a=c.post('/admin/background-tasks/test/schedule',json=payload)
    first=list(host.calls);host.calls.clear()
    b=c.post('/runtime/jobs/test/schedule',json=payload)
    assert a.status_code==b.status_code==200
    assert a.json()==b.json()
    assert host.calls==first
    names=[x[0] for x in first]
    assert ('set_background_task_next_run_at' in names)==('next_run_at' in payload)
    assert ('reset_background_task_schedule' in names)==('next_run_at' not in payload)
    assert names.count('refresh_background_task_schedule_states')==1


def test_catalog_toggle_delete_and_unknown_contract(host,monkeypatch):
    queue_calls=[]
    monkeypatch.setattr(jobs,'background_task_queue',SimpleNamespace(delete_pending_by_name=lambda key:queue_calls.append(key) or 2))
    c=host.client
    for base in ('/admin/background-tasks','/runtime/jobs'):
        assert c.get(base+'/catalog').json()['items'][0]['added'] is True
        assert c.post(base+'/test/toggle',json={'enabled':False}).json()=={'success':True,'enabled':False}
        assert c.post(base+'/test/add').json()['added'] is True
        assert c.delete(base+'/test').json()['deleted_pending_count']==2
        assert c.post(base+'/test/reset-schedule').json()['changed'] is True
        count=len(host.calls)
        for suffix in ('trigger','add','toggle','schedule','reset-schedule'):
            response=c.post(base+'/missing/'+suffix,json={'enabled':True})
            assert response.status_code==404
        assert len(host.calls)==count
    assert queue_calls==['test','test']


@pytest.mark.parametrize('status,code',[('missing',404),('running',409),('deleted',200)])
def test_queue_delete_keeps_running_job_and_error_contract(host,monkeypatch,status,code):
    seen=[]
    monkeypatch.setattr(jobs,'background_task_queue',SimpleNamespace(delete=lambda key:seen.append(key) or status))
    a=host.client.delete('/admin/background-tasks/queue/q')
    b=host.client.delete('/runtime/jobs/queue/q')
    assert a.status_code==b.status_code==code
    assert a.json()==b.json()
    assert seen==['q','q']


def test_storage_submission_reuses_active_run_and_permissions_precede_actions(host,monkeypatch):
    monkeypatch.setattr(jobs,'find_active_local_job_run',lambda kind:SimpleNamespace(id='active'))
    monkeypatch.setattr(jobs,'submit_local_job',lambda **kw:pytest.fail('duplicate submission'))
    for path in ('/admin/background-tasks/storage_analysis/trigger','/runtime/jobs/storage_analysis/trigger'):
        assert host.client.post(path).json()['queue_task_id']=='active'
    def denied(): raise HTTPException(403,'denied')
    host.app.dependency_overrides[get_current_active_superuser]=denied
    assert host.client.post('/admin/background-tasks/test/trigger').status_code==403
    host.app.dependency_overrides.pop(verify_api_token)
    assert host.client.post('/runtime/jobs/test/trigger').status_code==401
    assert host.calls==[]


def test_generic_trigger_keeps_queued_false_and_provider_errors(host):
    host.spec.action=lambda:None
    for path in ('/admin/background-tasks/test/trigger','/runtime/jobs/test/trigger'):
        assert host.client.post(path).json()['queued'] is False
    def conflict(): raise HTTPException(409,'busy')
    host.spec.action=conflict
    for path in ('/admin/background-tasks/test/trigger','/runtime/jobs/test/trigger'):
        response=host.client.post(path)
        assert response.status_code==409 and response.json()=={'detail':'busy'}


def test_storage_new_run_submitted_once_with_unchanged_payload(host,monkeypatch):
    calls=[]
    monkeypatch.setattr(jobs,'find_active_local_job_run',lambda kind:None)
    monkeypatch.setattr(jobs,'submit_local_job',lambda **kw:calls.append(kw) or SimpleNamespace(id='new'))
    response=host.client.post('/runtime/jobs/storage_analysis/trigger')
    assert response.json()['queue_task_id']=='new'
    assert calls==[{'job_type':'maintenance.storage-analysis','payload':{}}]


def test_application_import_has_no_admin_or_lifecycle_dependency(tmp_path):
    import os, subprocess, sys
    from pathlib import Path
    script='''
import builtins, threading
original=builtins.__import__
def guarded(name,*args,**kwargs):
    assert name!='backend.api.routes.admin.admin', 'application imported its HTTP owner'
    return original(name,*args,**kwargs)
builtins.__import__=guarded
def no_start(*args,**kwargs):
    raise AssertionError('application import started a thread')
threading.Thread.start=no_start
from backend.core.jobs import management
from backend.core.jobs import executor
assert management.background_task_queue is executor.background_task_queue
assert not executor.background_task_queue.snapshot()['running']
'''
    env=dict(os.environ,CODEYUN_ENV='test',CODEYUN_LOAD_DOTENV='0',CODEYUN_DATA_DIR=str(tmp_path))
    result=subprocess.run([sys.executable,'-c',script],cwd=Path(__file__).resolve().parents[2],
        env=env,capture_output=True,text=True,timeout=30,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    assert result.returncode==0,result.stdout+result.stderr
