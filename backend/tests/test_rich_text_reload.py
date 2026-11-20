"""Shared writers and disk locks remain stable across reader HTTP generations."""
from contextlib import asynccontextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import threading
import ast
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session,SQLModel,create_engine
from backend.models import User
from backend.core.library import rich_text_management as management,rich_text_reading as reading
from backend.core import temp_paths
from backend.core.access.auth import get_current_active_user
from backend.db import get_session
from backend.core.services.reload_policy import LOCAL_APIS
from backend.core.services.local_api_reload import LocalApiReload,LocalApiReloadMiddleware

PREFIX='/api/linux-do-books'
@pytest.fixture
def host(tmp_path,monkeypatch):
    book=tmp_path/'book';book.mkdir()
    monkeypatch.setattr(management,'_storage_path',lambda *a:book/'document.json')
    monkeypatch.setattr(reading,'_storage_path',lambda *a:book/'document.json')
    def temp(name):
        p=tmp_path/name;p.mkdir(exist_ok=True);return p
    monkeypatch.setattr(temp_paths,'codeyun_temp_root',temp)
    monkeypatch.setattr(management,'codeyun_temp_root',temp)
    engine=create_engine(f"sqlite:///{tmp_path/'db.sqlite'}",connect_args={'check_same_thread':False})
    SQLModel.metadata.create_all(engine)
    with Session(engine,expire_on_commit=False) as s:
        user=User(id=1,username='owner',hashed_password='test');s.add(user);s.commit()
    actor=[user];events=[]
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
        uploaded=client.post(PREFIX+'/upload',files={'file':('source.txt',b'Original text','text/plain')})
        assert uploaded.status_code==201,uploaded.text
        yield SimpleNamespace(client=client,app=app,source=source,original=original,module=module,actor=actor,user=user,events=events,book=uploaded.json()['id'])
    assert events==['start','stop'];engine.dispose()


def update(host):
    host.source.write_text(host.original.replace('return read_rich_text_book(book_id, session, current_user)',
        "result = read_rich_text_book(book_id, session, current_user)\n    return result.model_copy(update={'title': result.title + ' v2'})"),encoding='utf-8')


def test_real_uploaded_book_update_failure_permissions_and_recovery(host):
    url=PREFIX+'/'+host.book;c=host.client
    first=c.get(url);assert first.status_code==200
    schema=host.app.openapi();update(host)
    new=c.get(url);assert new.json()['title']==first.json()['title']+' v2'
    assert host.app.openapi()==schema
    host.source.write_text('invalid !!!',encoding='utf-8')
    assert c.get(url).json()==new.json() and host.module.describe()['state']=='rejected'
    host.actor[0]=User(id=2,username='other',hashed_password='test')
    assert c.get(url).status_code==404
    host.actor[0]=host.user
    host.source.write_text(host.original+'\n# recovered\n',encoding='utf-8')
    assert c.get(url).json()==first.json() and host.events==['start']


def test_inflight_edit_and_new_generation_share_file_lock_and_revision(host,monkeypatch):
    entered,release=threading.Event(),threading.Event();calls=[]
    original=management.import_ebook
    def importing(*a,**kw):
        calls.append(1);entered.set();assert release.wait(5);return original(*a,**kw)
    monkeypatch.setattr(management,'import_ebook',importing)
    c=host.client;url=PREFIX+'/'+host.book
    revision=c.get(url).json()['revision'];payload={'content':'New text','revision':revision}
    with ThreadPoolExecutor() as pool:
        old=pool.submit(c.put,url+'/source',json=payload)
        try:
            assert entered.wait(3);update(host);host.module.refresh()
            new=pool.submit(c.put,url+'/source',json=payload)
        finally:release.set()
        assert old.result().status_code==200
        assert new.result().status_code==409
    assert calls==[1] and c.get(url+'/source').json()['content']=='New text'
    assert host.events==['start']


def test_shared_application_does_not_import_http():
    from backend.api.routes.library import linux_do_books
    assert linux_do_books.upsert_derived_rich_text_book is management.upsert_derived_rich_text_book
    for node in ast.walk(ast.parse(Path(management.__file__).read_text(encoding='utf-8'))):
        if isinstance(node,ast.ImportFrom):assert not (node.module or '').startswith('backend.api')
