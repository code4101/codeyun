from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import threading
from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from backend.core.access.auth import get_current_user_from_token
from backend.core.resources import storage_management as storage, storage_governance
from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware
from backend.core.services.reload_policy import LOCAL_APIS
from backend.db import get_session


@pytest.fixture
def host(tmp_path,monkeypatch):
    scans=[];repairs=[]
    monkeypatch.setattr(storage,'_workspace_usage_cache_by_scope',{})
    monkeypatch.setattr(storage,'_workspace_usage_cache_at_by_scope',{})
    monkeypatch.setattr(storage,'_workspace_usage_cache_top_limit_by_scope',{})
    def scan(*a,**kw):
        scans.append(kw['top_limit'])
        return SimpleNamespace(to_dict=lambda:dict(root_path=str(tmp_path),logical_size_bytes=10,
            allocated_size_bytes=10,file_count=1,directory_count=0,symlink_count=0,
            inaccessible_count=0,top_entries=[],scan_started_at=123.0,elapsed_ms=1,source='test'))
    monkeypatch.setattr(storage,'collect_directory_usage',scan)
    monkeypatch.setattr(storage,'build_storage_health_report',lambda **kw:SimpleNamespace(to_dict=lambda:dict(
        expected_role='data',health_score=100,health_status='ok',issues=[],slimming_candidates=[])))
    monkeypatch.setattr(storage,'fix_broken_links',lambda **kw:repairs.append('repair') or {'fixed_links_count':0})
    monkeypatch.setattr(storage_governance,'run_storage_cleanup',lambda **kw:pytest.fail('unexpected cleanup'))
    app=FastAPI();actor=SimpleNamespace(is_superuser=True,is_active=True)
    app.dependency_overrides[get_current_user_from_token]=lambda:actor
    app.dependency_overrides[get_session]=lambda:None
    spec=next(s for s in LOCAL_APIS if s.prefix=='/api/admin/storage')
    source=tmp_path/spec.source;source.parent.mkdir(parents=True)
    original=(Path(__file__).resolve().parents[2]/spec.source).read_text(encoding='utf-8')
    source.write_text(original,encoding='utf-8')
    module=LocalApiReload(app,tmp_path,spec)
    app.add_middleware(LocalApiReloadMiddleware,modules=[module])
    with TestClient(app) as client:
        yield SimpleNamespace(client=client,actor=actor,app=app,source=source,original=original,
            module=module,scans=scans,repairs=repairs)


def changed(s):
    return s.replace('return storage_management.get_storage_workspace_usage(scope=scope, refresh=refresh, top_limit=top_limit, session=session)',
        'return dict(storage_management.get_storage_workspace_usage(scope=scope, refresh=refresh, top_limit=top_limit, session=session), source="new-http")')


def test_cache_retained_and_candidate_failure_recovery(host):
    path='/api/admin/storage/workspace-usage'
    c=host.client
    first=c.get(path).json();assert first['source']=='test'
    host.source.write_text(changed(host.original),encoding='utf-8')
    second=c.get(path).json();assert second['source']=='new-http'
    assert first['scan_started_at']==second['scan_started_at'] and host.scans==[20]
    host.source.write_text('invalid python !!!',encoding='utf-8')
    assert c.get(path).json()['source']=='new-http'
    assert host.module.describe()['state']=='rejected'
    host.source.write_text(host.original+'\n# recovery\n',encoding='utf-8')
    assert c.get(path).json()['source']=='test'
    assert host.module.describe()['state']=='active' and host.scans==[20]
    assert c.get(path+'?top_limit=40').status_code==200 and host.scans==[20,40]
    assert c.get(path+'?refresh=true').status_code==200 and host.scans==[20,40,20]
    assert host.repairs==[]


def test_inflight_repair_not_replayed(host,monkeypatch):
    entered,release=threading.Event(),threading.Event();calls=[]
    def repair(**kw):
        calls.append('repair');entered.set();assert release.wait(10)
        return {'fixed_links_count':1}
    monkeypatch.setattr(storage,'fix_broken_links',repair)
    with ThreadPoolExecutor() as pool:
        request=pool.submit(host.client.post,'/api/admin/storage/fix-links')
        try:
            assert entered.wait(5)
            host.source.write_text(changed(host.original),encoding='utf-8')
            assert host.client.get('/api/admin/storage/workspace-usage').json()['source']=='new-http'
        finally:release.set()
        assert request.result().json()=={'fixed_links_count':1}
    assert calls==['repair']


def test_permissions_survive_update_without_mutation(host):
    host.source.write_text(changed(host.original),encoding='utf-8')
    host.actor.is_superuser=False
    for path in ('fix-links','cleanup/run'):
        assert host.client.post('/api/admin/storage/'+path,json={}).status_code==400
    assert host.client.get('/api/admin/storage/workspace-usage').status_code==400
    assert host.scans==host.repairs==[]
    host.actor.is_superuser=True;host.actor.is_active=False
    assert host.client.get('/api/admin/storage/workspace-usage').status_code==400
    host.app.dependency_overrides.pop(get_current_user_from_token)
    assert host.client.get('/api/admin/storage/workspace-usage').status_code==401


def test_storage_queries_keep_projection_without_modifying_notes(tmp_path,monkeypatch):
    from sqlmodel import SQLModel,Session,create_engine
    from backend.models import NoteNode
    engine=create_engine('sqlite://')
    SQLModel.metadata.create_all(engine,tables=[NoteNode.__table__])
    monkeypatch.setattr(storage,'ATTACHMENTS_ABS_PATH',str(tmp_path))
    monkeypatch.setattr(storage,'attachment_device_file_ids',lambda *a,**kw:{'same.png':17})
    (tmp_path/'same.png').write_bytes(b'1234')
    (tmp_path/'unused.txt').write_bytes(b'12')
    with Session(engine) as session:
        note=NoteNode(id='test-note',user_id=1,title='sample',numeric_id=123,
                      content='<img src="/static/uploads/same.jpg"> <img src="/static/uploads/missing.jpg">',updated_at=100.0)
        session.add(note);session.commit()
        dashboard=storage.get_storage_dashboard(session)
        assert dashboard.total_file_count==2 and dashboard.total_size_bytes==6
        assert dashboard.total_note_count==1
        analysis=storage.get_storage_analysis(session)
        assert analysis.top_files[0].device_file_id==17
        assert analysis.top_nodes[0].id==123
        maintenance=storage.get_maintenance_status(session)
        assert maintenance.fixable_links[0].note_id==123
        assert maintenance.dead_links[0].link.endswith('missing.jpg')
        session.refresh(note)
        assert note.updated_at==100.0 and 'same.jpg' in note.content
    engine.dispose()

