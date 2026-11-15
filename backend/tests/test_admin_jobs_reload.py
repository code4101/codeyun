"""Admin job adapter updates preserve privilege checks and single command dispatch."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
import threading

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest

from backend.api import admin
from backend.core.access.auth import get_current_user_from_token
from backend.core.jobs import management as jobs
from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware
from backend.core.services.reload_policy import LOCAL_APIS
from backend.db import get_session

PREFIX='/api/admin/background-tasks'


@pytest.fixture
def host(tmp_path, monkeypatch):
    calls=[]
    actor=SimpleNamespace(is_active=True,is_superuser=True)
    monkeypatch.setattr(jobs,'get_background_task_catalog',lambda session:jobs.BackgroundTaskCatalogResponse(
        items=[jobs.BackgroundTaskCatalogItem(key='old',title='old',category='test')]))
    def submit(**kwargs):
        calls.append(kwargs)
        return jobs.BackgroundTaskTriggerResponse(task_key=kwargs['task_key'],queue_task_id='run-1')
    monkeypatch.setattr(jobs,'trigger_background_task',submit)
    lifecycle=[]
    @asynccontextmanager
    async def lifespan(app):
        lifecycle.append('start')
        yield
        lifecycle.append('stop')
    app=FastAPI(lifespan=lifespan)
    app.include_router(admin.accounts_router,prefix='/api/admin',tags=['admin'])
    app.include_router(admin.images_router,prefix='/api/admin',tags=['admin'])
    static=tuple(app.routes)
    app.dependency_overrides[get_current_user_from_token]=lambda:actor
    app.dependency_overrides[get_session]=lambda:None
    spec=next(s for s in LOCAL_APIS if s.prefix==PREFIX)
    original=(Path(__file__).resolve().parents[2]/spec.source).read_text(encoding='utf-8')
    source=tmp_path/spec.source
    source.parent.mkdir(parents=True)
    source.write_text(original,encoding='utf-8')
    module=LocalApiReload(app,tmp_path,spec)
    app.add_middleware(LocalApiReloadMiddleware,modules=[module])
    with TestClient(app) as client:
        yield SimpleNamespace(client=client,app=app,source=source,original=original,module=module,
                              calls=calls,actor=actor,lifecycle=lifecycle,static=static)
    assert lifecycle==['start','stop']


def changed(source):
    return source.replace('return job_management.get_background_task_catalog(session=session)',
        'return {"items": [{"key": "new", "title": "new", "category": "test"}]}')


def test_new_code_failure_recovery_and_real_superuser_guard(host):
    c=host.client
    assert c.get(PREFIX+'/catalog').json()['items'][0]['key']=='old'
    host.source.write_text(changed(host.original),encoding='utf-8')
    assert c.get(PREFIX+'/catalog').json()['items'][0]['key']=='new'
    host.source.write_text('invalid python !!!',encoding='utf-8')
    assert c.get(PREFIX+'/catalog').json()['items'][0]['key']=='new'
    assert host.module.describe()['state']=='rejected'
    host.actor.is_superuser=False
    for path in ('/catalog','/status'):
        assert c.get(PREFIX+path).status_code==400
    assert c.post(PREFIX+'/test/trigger').status_code==400
    host.actor.is_superuser=True
    host.actor.is_active=False
    assert c.post(PREFIX+'/test/trigger').json()=={'detail':'Inactive user'}
    assert host.calls==[]
    host.actor.is_active=True
    host.source.write_text(host.original+'\n# restored\n',encoding='utf-8')
    assert c.get(PREFIX+'/catalog').json()['items'][0]['key']=='old'
    assert host.module.describe()['state']=='active'
    host.app.dependency_overrides.pop(get_current_user_from_token)
    assert c.post(PREFIX+'/test/trigger').status_code==401
    assert host.calls==[]
    assert host.lifecycle==['start']
    assert all(r in host.app.routes for r in host.static)


def test_inflight_submit_finishes_once_under_original_handler(host,monkeypatch):
    entered,release=threading.Event(),threading.Event()
    calls=[]
    def submit(**kwargs):
        calls.append(kwargs['task_key']);entered.set()
        assert release.wait(10)
        return jobs.BackgroundTaskTriggerResponse(task_key=kwargs['task_key'],queue_task_id='run-1')
    monkeypatch.setattr(jobs,'trigger_background_task',submit)
    queue=jobs.background_task_queue
    with ThreadPoolExecutor() as pool:
        request=pool.submit(host.client.post,PREFIX+'/test/trigger')
        try:
            assert entered.wait(5)
            source=changed(host.original).replace(
                'return job_management.trigger_background_task(task_key=task_key, session=session)',
                'return job_management.trigger_background_task(task_key=task_key, session=session).model_copy(update={"queued": False})')
            host.source.write_text(source,encoding='utf-8')
            assert host.client.get(PREFIX+'/catalog').json()['items'][0]['key']=='new'
        finally:
            release.set()
        assert request.result().json()['queued'] is True
    assert calls==['test']
    assert host.client.post(PREFIX+'/test/trigger').json()['queued'] is False
    assert calls==['test','test']
    assert jobs.background_task_queue is queue
    assert host.lifecycle==['start']


def test_updated_routes_preserve_validation_schedule_presence_and_queue_errors(host,monkeypatch):
    captured=[]
    monkeypatch.setattr(jobs,'configure_background_task_schedule',lambda **kw:captured.append(kw['payload']) or {'success':True})
    def delete(**kwargs):raise HTTPException(409,'正在运行的任务不能删除')
    monkeypatch.setattr(jobs,'delete_background_queue_task',delete)
    host.source.write_text(changed(host.original),encoding='utf-8')
    c=host.client
    assert c.post(PREFIX+'/test/toggle',json={}).status_code==422
    for payload in ({},{'next_run_at':None},{'next_run_at':'2026-12-01T10:00:00'}):
        assert c.post(PREFIX+'/test/schedule',json=payload).status_code==200
        assert captured[-1].model_dump(exclude_unset=True)==payload
        assert isinstance(captured[-1],jobs.BackgroundTaskScheduleRequest)
    response=c.delete(PREFIX+'/queue/run-1')
    assert response.status_code==409
    assert response.json()=={'detail':'正在运行的任务不能删除'}
