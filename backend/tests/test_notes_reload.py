"""HTTP generations share diary ownership and note save transactions."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
import threading
import ast
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import SQLModel, Session, create_engine
from backend.models import User, NoteNode
from backend.db import get_session
from backend.core.access.auth import get_current_active_user, get_optional_current_user_from_token
from backend.core.notes.guest import get_current_active_or_guest_notes_user
from backend.core.notes import management, diary_management as diary
from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware
from backend.core.services.reload_policy import LOCAL_APIS


@pytest.fixture
def host(tmp_path):
    engine=create_engine(f"sqlite:///{tmp_path / 'notes.db'}",connect_args={"check_same_thread":False})
    SQLModel.metadata.create_all(engine)
    with Session(engine,expire_on_commit=False) as session:
        user=User(id=1,username="owner",hashed_password="x")
        session.add(user)
        session.add(NoteNode(id="test-note",numeric_id=991,user_id=1,title="Original",content="<p>old</p>"))
        session.commit()
    events=[];actor=[user]
    @asynccontextmanager
    async def lifespan(app):
        events.append("start");yield;events.append("stop")
    app=FastAPI(lifespan=lifespan)
    def db():
        with Session(engine) as session:yield session
    app.dependency_overrides[get_session]=db
    for dep in (get_current_active_user,get_optional_current_user_from_token,get_current_active_or_guest_notes_user):
        app.dependency_overrides[dep]=lambda:actor[0]
    spec=next(x for x in LOCAL_APIS if x.prefix=="/api/notes")
    original=(Path(__file__).resolve().parents[2]/spec.source).read_text(encoding="utf-8")
    source=tmp_path/spec.source;source.parent.mkdir(parents=True);source.write_text(original,encoding="utf-8")
    module=LocalApiReload(app,tmp_path,spec)
    app.add_middleware(LocalApiReloadMiddleware,modules=[module])
    with TestClient(app) as client:
        yield SimpleNamespace(app=app,client=client,module=module,source=source,original=original,actor=actor,events=events)
    assert events==["start","stop"]
    engine.dispose()


def replace(host):
    old="return get_note(note_id, current_user, session)"
    assert old in host.original
    host.source.write_text(host.original.replace(old,
        "result = get_note(note_id, current_user, session)\n    return {**result, 'title': result['title'] + ' v2'}"),encoding="utf-8")


def test_update_failure_recovery_permissions_and_stable_lifecycle(host,monkeypatch):
    c=host.client;url="/api/notes/991"
    assert c.get(url).json()["title"]=="Original"
    schema=host.app.openapi();queue=diary.background_task_queue
    replace(host)
    # Only reload the router while starts are forbidden; TestClient's own threads
    # are outside this guard. Importing a new HTTP generation starts no services.
    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread,"start",lambda *a:pytest.fail("reload started a thread"))
        host.module.refresh()
    assert c.get(url).json()["title"]=="Original v2"
    assert host.app.openapi()==schema
    assert diary.background_task_queue is queue and host.events==["start"]
    host.source.write_text("invalid !!!",encoding="utf-8")
    assert c.get(url).json()["title"]=="Original v2"
    assert host.module.describe()["state"]=="rejected"
    host.actor[0]=User(id=2,username="stranger",hashed_password="x")
    assert c.get(url).status_code==404
    host.actor[0]=User(id=1,username="owner",hashed_password="x")
    host.source.write_text(host.original,encoding="utf-8")
    assert c.get(url).json()["title"]=="Original"


def test_inflight_save_survives_update_without_replay(host,monkeypatch):
    entered=threading.Event();release=threading.Event();calls=[]
    original=management.stage_note_update
    def staged(*args,**kwargs):
        calls.append(1);entered.set();assert release.wait(5)
        return original(*args,**kwargs)
    monkeypatch.setattr(management,"stage_note_update",staged)
    assert host.client.get("/api/notes/991").status_code==200
    with ThreadPoolExecutor() as pool:
        future=pool.submit(host.client.put,"/api/notes/991",json={"content":"<p>new</p>","base_version":1})
        try:
            assert entered.wait(3);replace(host);host.module.refresh()
        finally:release.set()
        assert future.result().status_code==200
    result=host.client.get("/api/notes/991").json()
    assert result["content"]=="<p>new</p>" and result["version"]==2
    assert calls==[1] and host.events==["start"]


def test_inflight_diary_submission_is_not_replayed(host,monkeypatch):
    entered=threading.Event();release=threading.Event();calls=[]
    def submit(request,user,session):
        calls.append(request.source_kind);entered.set();assert release.wait(5)
        return diary.CodexDiaryImportRunRead(id="one",date=request.date,timezone="Asia/Shanghai",scope_key="one",
            status="pending",stage="queued",stage_label="queued",created_at=1,updated_at=1)
    monkeypatch.setattr(diary,"submit_diary_import",submit)
    host.source.write_text(host.original + "\n# bind test submission provider\n", encoding="utf-8")
    host.module.refresh()
    host.client.get("/api/notes/991")
    with ThreadPoolExecutor() as pool:
        future=pool.submit(host.client.post,"/api/notes/diary/import-runs",json={"date":"2026-11-13"})
        try:
            assert entered.wait(3);replace(host);host.module.refresh()
        finally:release.set()
        assert future.result().json()["id"]=="one"
    assert calls==["lingnet"] and host.events==["start"]


def test_workers_and_diary_have_no_note_http_dependency():
    root=Path(__file__).resolve().parents[2]
    for path in ("backend/core/jobs/local_handlers.py","backend/core/jobs/scheduler.py",
                 "backend/core/jobs/management.py","backend/core/notes/diary_management.py",
                 "backend/core/notes/management.py","backend/core/notes/queries.py","backend/core/notes/preparation.py"):
        tree=ast.parse((root/path).read_text(encoding="utf-8"))
        assert not any(isinstance(n,ast.ImportFrom) and n.module=="backend.api.routes.notes.notes" for n in ast.walk(tree))
    assert not hasattr(diary,"codex_diary_import_scheduler")
