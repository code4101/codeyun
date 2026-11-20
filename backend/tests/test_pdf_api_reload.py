"""PDF adapter replacement preserves uploads, streamed transfers and worker owners."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
import threading
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from backend.models import User, UserDevice, PdfDocument, ResourceAccessGrant
from backend.api.routes.library import pdf_documents as api
from backend.core.library import pdf_uploads, pdf_titles
from backend.core.access.auth import get_current_active_user
from backend.db import get_session
from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware
from backend.core.services.reload_policy import LOCAL_APIS

PREFIX='/api/pdf-documents'
@pytest.fixture
def host(tmp_path,monkeypatch):
    def temp(name):
        p=tmp_path/name;p.mkdir(exist_ok=True);return p
    monkeypatch.setattr(pdf_uploads,'codeyun_temp_root',temp)
    engine=create_engine(f"sqlite:///{tmp_path/'db.sqlite'}",connect_args={'check_same_thread':False})
    SQLModel.metadata.create_all(engine,tables=[m.__table__ for m in (User,UserDevice,PdfDocument,ResourceAccessGrant)])
    with Session(engine,expire_on_commit=False) as session:
        owner=User(id=1,username='owner',hashed_password='test')
        doc=PdfDocument(id=1,numeric_id=1,owner_user_id=1,title='test.pdf',source_entry_id='remote',source_absolute_path='/test.pdf')
        session.add_all([owner,doc,UserDevice(entry_id='remote',device_id='test',user_id=1,name='test',token='test',server_url='http://isolated.invalid')]);session.commit()
        token=api._create_pdf_content_token(doc,owner)
    events=[];actor=[owner]
    @asynccontextmanager
    async def lifespan(app):
        events.append('start');yield;events.append('stop')
    app=FastAPI(lifespan=lifespan)
    def db():
        with Session(engine) as s:yield s
    app.dependency_overrides[get_session]=db
    app.dependency_overrides[get_current_active_user]=lambda:actor[0]
    spec=next(s for s in LOCAL_APIS if s.prefix==PREFIX)
    original=(Path(__file__).resolve().parents[2]/spec.source).read_text(encoding='utf-8')
    source=tmp_path/spec.source;source.parent.mkdir(parents=True);source.write_text(original,encoding='utf-8')
    module=LocalApiReload(app,tmp_path,spec);app.add_middleware(LocalApiReloadMiddleware,modules=[module])
    with TestClient(app) as client:
        yield SimpleNamespace(client=client,app=app,source=source,original=original,module=module,actor=actor,owner=owner,events=events,token=token)
    assert events==['start','stop'];engine.dispose()


def update(host):
    host.source.write_text(host.original.replace('return pdf_uploads.create(payload, current_user)',
        "result = pdf_uploads.create(payload, current_user)\n    result.chunk_size += 1\n    return result"),encoding='utf-8')


def test_partial_upload_survives_updates_errors_and_owner_checks(host):
    c=host.client;url=PREFIX+'/upload-sessions';payload={'filename':'a.pdf','size_bytes':8}
    first=c.post(url,json=payload).json();identity=first['upload_id'];schema=host.app.openapi();lock=pdf_uploads._lock
    assert c.put(f'{url}/{identity}/chunk?offset=0',content=b'%PDF-').status_code==200
    update(host)
    assert c.post(url,json=payload).json()['chunk_size']==first['chunk_size']+1
    assert c.put(f'{url}/{identity}/chunk?offset=5',content=b'123').json()['received_bytes']==8
    assert host.app.openapi()==schema and pdf_uploads._lock is lock
    host.source.write_text('invalid syntax !!!',encoding='utf-8')
    assert c.post(url,json=payload).json()['chunk_size']==first['chunk_size']+1
    assert host.module.describe()['state']=='rejected'
    host.actor[0]=User(id=2,username='outsider',hashed_password='test')
    assert c.delete(f'{url}/{identity}').status_code==404
    host.actor[0]=host.owner
    host.source.write_text(host.original+'\n# restored\n',encoding='utf-8')
    assert c.post(url,json=payload).json()['chunk_size']==first['chunk_size']
    assert c.delete(f'{url}/{identity}').status_code==204
    assert host.events==['start']


def test_remote_range_stream_finishes_once_across_update(host,monkeypatch):
    entered,release=threading.Event(),threading.Event();calls=[];closed=[]
    class Remote:
        status_code=206
        headers={'content-range':'bytes 0-7/8','content-length':'8','accept-ranges':'bytes'}
        def iter_content(self,**kw):
            yield b'%PDF-';entered.set();assert release.wait(5);yield b'123'
        def close(self):closed.append(1)
    def get(*args,**kw):calls.append(kw);return Remote()
    monkeypatch.setattr(api.requests,'get',get)
    with ThreadPoolExecutor() as pool:
        pending=pool.submit(host.client.get,PREFIX+'/1/content',params={'token':host.token},headers={'Range':'bytes=0-7'})
        try:
            assert entered.wait(3);update(host);host.module.refresh()
        finally:release.set()
        response=pending.result()
    assert response.status_code==206 and response.content==b'%PDF-123'
    assert response.headers['content-range']=='bytes 0-7/8'
    assert len(calls)==1 and calls[0]['headers']['Range']=='bytes=0-7' and closed==[1]
    assert host.events==['start']


def test_upload_append_is_serialized_and_completion_failure_keeps_input(host):
    upload=pdf_uploads.create(pdf_uploads.PdfUploadSessionCreateRequest(filename='a.pdf',size_bytes=8),host.owner)
    def append():
        try:return pdf_uploads.append(upload.upload_id,b'%PDF-',0,host.owner).received_bytes
        except HTTPException as e:return e.status_code
    with ThreadPoolExecutor() as pool:results=list(pool.map(lambda _:append(),range(2)))
    assert sorted(results)==[5,409]
    with pytest.raises(RuntimeError):
        with pdf_uploads.completing(upload.upload_id,host.owner):raise RuntimeError('database failure')
    assert pdf_uploads.append(upload.upload_id,b'123',5,host.owner).received_bytes==8
    with pdf_uploads.completing(upload.upload_id,host.owner) as (_,meta,content):assert content.read_bytes()==b'%PDF-123'
    assert not meta.exists() and not content.exists()


def test_worker_calls_stable_title_provider(monkeypatch):
    from backend.core.jobs import local_handlers
    seen=[]
    monkeypatch.setattr(pdf_titles,'run_pdf_title_generation',lambda bind,ids:seen.append(ids))
    context=SimpleNamespace(raise_if_cancelled=lambda:None,heartbeat=lambda **kw:None)
    assert local_handlers.run_pdf_display_title_generation(context,{'pdf_ids':[1]})['processed_count']==1
    assert seen==[[1]]
