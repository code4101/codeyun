"""Reader identity lock and PDF query provider survive adapter generations."""
import ast
from pathlib import Path
from types import SimpleNamespace
from contextlib import asynccontextmanager
from concurrent.futures import ThreadPoolExecutor
import threading
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine
from backend.models import User, ResourceIdentity, LibraryBookAsset
from backend.core.access.auth import get_optional_current_user_from_token
from backend.core.library import reader_resources, pdf_reading
from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware
from backend.core.services.reload_policy import LOCAL_APIS
from backend.db import get_session

PREFIX='/api/reader-workspace'

@pytest.fixture
def host(tmp_path):
    engine=create_engine(f'sqlite:///{tmp_path / "reader.sqlite"}',connect_args={'check_same_thread':False})
    for model in [ResourceIdentity,LibraryBookAsset]:model.__table__.create(engine)
    with Session(engine) as session:
        session.add(LibraryBookAsset(id='book',owner_user_id=1,source_kind='test',title='Book'));session.commit()
    actor=[User(id=1,username='owner',hashed_password='pw')];lifecycle=[]
    @asynccontextmanager
    async def lifespan(app):
        lifecycle.append('start');yield;lifecycle.append('stop')
    app=FastAPI(lifespan=lifespan)
    def session():
        with Session(engine) as value:yield value
    app.dependency_overrides[get_session]=session
    app.dependency_overrides[get_optional_current_user_from_token]=lambda:actor[0]
    spec=next(s for s in LOCAL_APIS if s.prefix==PREFIX)
    source=tmp_path/spec.source;source.parent.mkdir(parents=True)
    original=(Path(__file__).resolve().parents[2]/spec.source).read_text(encoding='utf-8')
    source.write_text(original,encoding='utf-8')
    module=LocalApiReload(app,tmp_path,spec)
    app.add_middleware(LocalApiReloadMiddleware,modules=[module])
    with TestClient(app) as client:
        yield SimpleNamespace(client=client,actor=actor,source=source,original=original,module=module,
                              app=app,lifecycle=lifecycle,engine=engine)
    assert lifecycle==['start','stop'];engine.dispose()


def changed(source):
    return source.replace('return reader_resources.identify_reader_resource(tab, session, user)',
        "result = reader_resources.identify_reader_resource(tab, session, user)\n    result.title += ' v2'\n    return result")


def test_identity_and_access_survive_update_failure_recovery(host):
    c=host.client;data={'kind':'ebook','id':'book'}
    first=c.post(PREFIX+'/resources',json=data);assert first.status_code==200
    number=first.json()['publicId'];schema=host.app.openapi()
    host.source.write_text(changed(host.original),encoding='utf-8')
    result=c.post(PREFIX+'/resources',json=data).json()
    assert result['title']=='Book v2' and result['publicId']==number
    assert host.app.openapi()==schema
    host.source.write_text('broken python !!!',encoding='utf-8')
    assert c.post(PREFIX+'/resources',json=data).json()==result
    assert host.module.describe()['state']=='rejected'
    host.actor[0]=User(id=2,username='outsider',hashed_password='pw')
    assert c.get(f'{PREFIX}/resources/{number}').status_code==404
    assert c.post(PREFIX+'/resources',json=data).status_code==404
    host.actor[0]=None
    assert c.post(PREFIX+'/resources',json=data).status_code==401
    host.source.write_text(host.original+'\n# repaired\n',encoding='utf-8')
    host.actor[0]=User(id=1,username='owner',hashed_password='pw')
    assert c.post(PREFIX+'/resources',json=data).json()['publicId']==number
    assert host.module.describe()['state']=='active' and host.lifecycle==['start']


def test_old_and_new_requests_share_one_allocation_lock(host,monkeypatch):
    entered,release=threading.Event(),threading.Event();calls=[];active=[0];maximum=[0]
    original=reader_resources.allocate_resource_id
    def allocate(*args,**kwargs):
        active[0]+=1;maximum[0]=max(maximum[0],active[0]);calls.append(1)
        try:
            entered.set();assert release.wait(10)
            return original(*args,**kwargs)
        finally:active[0]-=1
    monkeypatch.setattr(reader_resources,'allocate_resource_id',allocate)
    data={'kind':'ebook','id':'book'}
    with ThreadPoolExecutor() as pool:
        old=pool.submit(host.client.post,PREFIX+'/resources',json=data)
        try:
            assert entered.wait(5)
            host.source.write_text(changed(host.original),encoding='utf-8');host.module.refresh()
            new=pool.submit(host.client.post,PREFIX+'/resources',json=data)
        finally:release.set()
        a,b=old.result().json(),new.result().json()
    assert a['publicId']==b['publicId'] and a['title']=='Book' and b['title']=='Book v2'
    assert len(calls)==2 and maximum==[1] and host.lifecycle==['start']


def test_providers_do_not_import_http_and_pdf_handler_delegates(monkeypatch):
    from backend.api.routes.library import pdf_documents
    seen=[]
    monkeypatch.setattr(pdf_documents,'read_pdf_document',lambda *args:seen.append(args) or 'detail')
    assert pdf_documents.get_pdf_document(7,None,None)=='detail'
    assert seen==[(7,None,None)]
    for module in [pdf_reading,reader_resources]:
        for node in ast.walk(ast.parse(Path(module.__file__).read_text(encoding='utf-8'))):
            if isinstance(node,ast.ImportFrom):assert not (node.module or '').startswith('backend.api')
