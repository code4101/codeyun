"""Reading permissions are shared; HTTP replacement preserves user edits and CAS."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
import threading
import ast
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine
from backend.models import User, LibraryBookAsset, LibraryAnnotation, LibraryReadingNote
from backend.core.access.auth import get_current_user_from_token
from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware
from backend.core.services.reload_policy import LOCAL_APIS
from backend.db import get_session

A='/api/library-annotations'
N='/api/library-reading-notes'

@pytest.fixture
def host(tmp_path):
    engine=create_engine('sqlite://',connect_args={'check_same_thread':False},poolclass=StaticPool)
    SQLModel.metadata.create_all(engine,tables=[c.__table__ for c in (User,LibraryBookAsset,LibraryAnnotation,LibraryReadingNote)])
    with Session(engine) as session:
        owner=User(username='owner',hashed_password='pw');other=User(username='other',hashed_password='pw')
        session.add(owner);session.add(other);session.commit();session.refresh(owner);session.refresh(other)
        session.add(LibraryBookAsset(id='book',owner_user_id=owner.id,source_kind='test',title='Book'));session.commit()
        actor=[owner];lifecycle=[]
        @asynccontextmanager
        async def lifespan(app):
            lifecycle.append('start');yield;lifecycle.append('stop')
        app=FastAPI(lifespan=lifespan)
        app.dependency_overrides[get_current_user_from_token]=lambda:actor[0]
        app.dependency_overrides[get_session]=lambda:session
        modules={};sources={};originals={}
        for spec in LOCAL_APIS:
            if spec.prefix not in (A,N):continue
            original=(Path(__file__).resolve().parents[2]/spec.source).read_text(encoding='utf-8')
            source=tmp_path/spec.source;source.parent.mkdir(parents=True,exist_ok=True);source.write_text(original,encoding='utf-8')
            originals[spec.prefix]=original;sources[spec.prefix]=source
            modules[spec.prefix]=LocalApiReload(app,tmp_path,spec)
        app.add_middleware(LocalApiReloadMiddleware,modules=list(modules.values()))
        with TestClient(app) as client:
            yield SimpleNamespace(client=client,app=app,session=session,actor=actor,owner=owner,other=other,
                lifecycle=lifecycle,modules=modules,sources=sources,originals=originals)
        assert lifecycle==['start','stop']
    engine.dispose()


def update(host,prefix):
    s=host.originals[prefix]
    if prefix==A:s=s.replace('comment_text=annotation.comment_text,',"comment_text=annotation.comment_text + '!',")
    else:s=s.replace("content=row.content if row else '',", "content=(row.content if row else '') + '!',")
    assert s!=host.originals[prefix]
    host.sources[prefix].write_text(s,encoding='utf-8')


def test_permission_and_revisions_across_both_updates(host):
    c=host.client;query={'resource_id':'book'}
    annotation=c.post(A,json={**query,'quote_text':'quote','comment_text':'memo'});assert annotation.status_code==201
    identity=annotation.json()['id']
    assert c.put(N,json={**query,'content':'first'}).json()['revision']==1
    schema=host.app.openapi()
    for p in (A,N):update(host,p)
    assert c.get(A,params=query).json()[0]['comment_text']=='memo!'
    assert c.get(N,params=query).json()['content']=='first!'
    assert host.app.openapi()==schema
    host.sources[A].write_text('broken python !!!',encoding='utf-8')
    assert c.get(A,params=query).json()[0]['comment_text']=='memo!'
    assert host.modules[A].describe()['state']=='rejected'
    assert c.put(N,json={**query,'content':'second','revision':1}).json()['revision']==2
    assert c.put(N,json={**query,'content':'stale','revision':1}).status_code==409
    host.actor[0]=host.other
    assert c.get(A,params=query).status_code==404
    assert c.get(N,params=query).status_code==404
    assert c.patch(A+'/'+identity,json={'comment_text':'intrusion'}).status_code==404
    host.actor[0]=host.owner
    host.sources[A].write_text(host.originals[A]+'\n# repaired\n',encoding='utf-8')
    assert c.get(A,params=query).json()[0]['comment_text']=='memo'
    assert host.modules[A].describe()['state']=='active'
    assert c.get(N,params=query).json()['content']=='second!'
    assert host.lifecycle==['start']


def test_inflight_note_write_commits_once_after_update(host,monkeypatch):
    c=host.client;query={'resource_id':'book'}
    assert c.put(N,json={**query,'content':'first'}).json()['revision']==1
    entered,release=threading.Event(),threading.Event();commits=[]
    original=host.session.commit
    def commit():
        commits.append(1);entered.set();assert release.wait(10);return original()
    with monkeypatch.context() as patch, ThreadPoolExecutor() as pool:
        patch.setattr(host.session,'commit',commit)
        request=pool.submit(c.put,N,json={**query,'content':'saved','revision':1})
        try:
            assert entered.wait(5)
            update(host,N);host.modules[N].refresh()
            assert host.modules[N].describe()['state']=='active'
        finally:release.set()
        assert request.result().json()['revision']==2
    assert commits==[1]
    assert c.get(N,params=query).json()['content']=='saved!'
    assert host.lifecycle==['start']


def test_permission_providers_have_no_reverse_http_imports():
    from backend.core.library import resource_access,skill_book_access,reading_access
    from backend.api.routes.library import pdf_documents
    from backend.api.routes.library import skill_books
    assert pdf_documents._resolve_pdf_resource_access is resource_access.resolve_pdf_resource_access
    assert skill_books._get_local_skill_book_context is skill_book_access.get_local_skill_book_context
    for module in (resource_access,skill_book_access,reading_access):
        tree=ast.parse(Path(module.__file__).read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if isinstance(node,ast.ImportFrom):assert not (node.module or '').startswith('backend.api')
