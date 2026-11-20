"""Storage governance uses one scheduler owner and never cleans as a config side effect."""
from types import SimpleNamespace
from apscheduler.schedulers.background import BackgroundScheduler
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import SQLModel, Session, create_engine, select
from sqlalchemy.pool import StaticPool

from backend import db
from backend.api.routes.admin import admin_storage
from backend.core.access.auth import get_current_user_from_token
from backend.core.resources import storage_governance as governance
from backend.core.jobs import scheduler
from backend.models import AppSetting


@pytest.fixture
def host(monkeypatch,tmp_path):
    engine=create_engine('sqlite://',connect_args={'check_same_thread':False},poolclass=StaticPool)
    SQLModel.metadata.create_all(engine,tables=[AppSetting.__table__])
    monkeypatch.setattr(db,'engine',engine)
    monkeypatch.setattr(governance,'engine',engine)
    monkeypatch.setattr(governance,'LEGACY_STORAGE_CONFIG_FILE',str(tmp_path/'missing.json'))
    refreshed=[]
    monkeypatch.setattr(governance,'refresh_background_task_schedule_states',refreshed.append)
    cleanups=[]
    monkeypatch.setattr(governance,'run_resource_backup_storage_cleanup',lambda **kw:cleanups.append(kw) or {'ok':True})
    actor=SimpleNamespace(is_active=True,is_superuser=True)
    app=FastAPI();app.include_router(admin_storage.router,prefix='/admin/storage')
    app.dependency_overrides[get_current_user_from_token]=lambda:actor
    with Session(engine) as session:
        app.dependency_overrides[db.get_session]=lambda:session
        with TestClient(app) as client:
            yield SimpleNamespace(client=client,session=session,refreshed=refreshed,cleanups=cleanups,actor=actor)
    engine.dispose()


def test_save_and_disable_use_only_shared_scheduler_without_threads_or_cleanup(host,monkeypatch):
    monkeypatch.setattr(BackgroundScheduler,'start',lambda *a,**kw:pytest.fail('configuration started legacy scheduler'))
    monkeypatch.setattr(scheduler.BackgroundTaskRunner,'start',lambda *a,**kw:pytest.fail('configuration restarted host runner'))
    c=host.client
    payload={'enabled':True,'cron_expression':'15 2 * * *','cleanup_enabled':False,
             'max_storage_bytes':2000000000,'trash_grace_days':3,'vacuum_sqlite':False}
    for _ in range(2):
        response=c.post('/admin/storage/schedule',json=payload)
        assert response.status_code==200 and response.json()==payload
    assert scheduler.is_background_task_enabled('storage_analysis') is True
    assert host.refreshed==['storage_analysis','storage_analysis']
    assert c.get('/admin/storage/schedule').json()==payload
    row=host.session.get(AppSetting,'background_task.storage_analysis.schedule_policy')
    assert row.value['policy']['trigger']=={'type':'cron','expression':'15 2 * * *'}
    payload['enabled']=False
    assert c.post('/admin/storage/schedule',json=payload).json()==payload
    assert scheduler.is_background_task_enabled('storage_analysis') is False
    host.session.expire_all()
    assert host.session.get(AppSetting,'background_task.storage_analysis.schedule_policy') is None
    assert host.cleanups==[]


def test_invalid_cron_is_rejected_before_any_config_write(host):
    response=host.client.post('/admin/storage/schedule',json={'enabled':True,'cron_expression':'bad cron'})
    assert response.status_code==400
    assert response.json()['detail'].startswith('Invalid cron expression:')
    assert host.session.exec(select(AppSetting)).all()==[]
    assert host.refreshed==host.cleanups==[]


def test_permissions_and_manual_cleanup_flags_unchanged(host):
    c=host.client
    host.actor.is_superuser=False
    assert c.post('/admin/storage/schedule',json={'enabled':True,'cron_expression':'0 1 * * *'}).status_code==400
    assert c.post('/admin/storage/cleanup/run',json={}).status_code==400
    assert host.refreshed==host.cleanups==[]
    host.actor.is_superuser=True
    assert c.post('/admin/storage/cleanup/run',json={'dry_run':True,'force':True}).json()=={'ok':True}
    assert host.cleanups==[{'dry_run':True,'force':True}]
    host.actor.is_active=False
    assert c.post('/admin/storage/cleanup/run',json={}).status_code==400
    assert len(host.cleanups)==1


def test_local_job_calls_stable_cleanup_and_checks_cancellation(host):
    from backend.core.jobs.local_handlers import run_storage_analysis
    calls=[]
    context=SimpleNamespace(raise_if_cancelled=lambda:calls.append('check'),
                            heartbeat=lambda **kw:calls.append(kw['stage']))
    assert run_storage_analysis(context,{})=={'ok':True}
    assert calls==['check','storage-analysis']
    assert host.cleanups==[{}]
    def cancelled():raise RuntimeError('cancelled')
    context.raise_if_cancelled=cancelled
    with pytest.raises(RuntimeError,match='cancelled'):run_storage_analysis(context,{})
    assert host.cleanups==[{}]


def test_cleanup_provider_failure_is_not_retried(host,monkeypatch):
    calls=[]
    def fail(**kw):
        calls.append(kw)
        raise RuntimeError('provider failure')
    monkeypatch.setattr(governance,'run_resource_backup_storage_cleanup',fail)
    with pytest.raises(RuntimeError,match='provider failure'):governance.scheduled_analysis_job()
    assert calls==[{}]
