"""Document HTTP generations preserve host connections and shared transactions."""
from contextlib import asynccontextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import threading
import ast
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from backend.models import User, NoteNode
from backend.db import get_session
from backend.core.access.auth import get_current_active_user, get_optional_current_user_from_token
from backend.core.notes import documents
from backend.core.runtime import note_documents as connections
from backend.core.services.reload_policy import LOCAL_APIS
from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware


@pytest.fixture
def host(tmp_path):
    engine=create_engine(f"sqlite:///{tmp_path / 'documents.db'}",connect_args={"check_same_thread":False})
    SQLModel.metadata.create_all(engine)
    with Session(engine,expire_on_commit=False) as session:
        user=User(id=1,username="owner",hashed_password="test")
        session.add(user)
        session.add(NoteNode(id="test-document",numeric_id=7711,user_id=1,title="Original",content="<p>old</p>"))
        session.commit()
    events=[];actor=[user]
    @asynccontextmanager
    async def lifespan(app):
        events.append("start");yield;events.append("stop")
    app=FastAPI(lifespan=lifespan)
    app.include_router(connections.router,prefix="/api/note-docs")
    def db():
        with Session(engine) as session:yield session
    app.dependency_overrides[get_session]=db
    for dep in (get_current_active_user,get_optional_current_user_from_token):
        app.dependency_overrides[dep]=lambda:actor[0]
    spec=next(x for x in LOCAL_APIS if x.prefix=="/api/note-docs")
    original=(Path(__file__).resolve().parents[2]/spec.source).read_text(encoding="utf-8")
    source=tmp_path/spec.source;source.parent.mkdir(parents=True);source.write_text(original,encoding="utf-8")
    module=LocalApiReload(app,tmp_path,spec);app.add_middleware(LocalApiReloadMiddleware,modules=[module])
    with TestClient(app) as client:
        yield SimpleNamespace(app=app,client=client,module=module,source=source,original=original,actor=actor,user=user,events=events)
    assert events==["start","stop"]
    engine.dispose()


def replace(host):
    old="return _serialize_doc_note_detail(session, note, current_user=current_user, access=access)"
    assert old in host.original
    host.source.write_text(host.original.replace(old,
        "result = _serialize_doc_note_detail(session, note, current_user=current_user, access=access)\n    return {**result, 'title': result['title'] + ' v2'}"),encoding="utf-8")


def test_websocket_survives_http_success_failure_recovery(host):
    client=host.client;url="/api/note-docs/7711";room=connections.note_resource_room("7711")
    assert client.get(url).json()["title"]=="Original"
    schema=host.app.openapi()
    with client.websocket_connect("/api/note-docs/ws/resources/note/7711") as websocket:
        original_connections=set(connections.ws_manager.rooms[room])
        replace(host)
        assert client.get(url).json()["title"]=="Original v2"
        assert host.app.openapi()==schema
        assert set(connections.ws_manager.rooms[room])==original_connections
        assert client.put(url,json={"title":"Saved","base_version":1}).status_code==200
        message=websocket.receive_json()
        assert message["type"]=="resource-updated" and message["version"]==2
        host.source.write_text("invalid !!!",encoding="utf-8")
        assert client.get(url).json()["title"]=="Saved v2"
        assert host.module.describe()["state"]=="rejected"
        host.actor[0]=User(id=2,username="stranger",hashed_password="x")
        assert client.get(url).status_code==403
        host.actor[0]=host.user
        host.source.write_text(host.original,encoding="utf-8")
        assert client.get(url).json()["title"]=="Saved"
        assert client.put(url,json={"title":"Recovered","base_version":2}).status_code==200
        assert websocket.receive_json()["version"]==3
        assert set(connections.ws_manager.rooms[room])==original_connections
    assert room not in connections.ws_manager.rooms and host.events==["start"]


def test_inflight_body_save_not_replayed(host,monkeypatch):
    entered=threading.Event();release=threading.Event();calls=[]
    original=documents.stage_note_update
    def staged(*args,**kwargs):
        calls.append(1);entered.set();assert release.wait(5)
        return original(*args,**kwargs)
    monkeypatch.setattr(documents,"stage_note_update",staged)
    host.client.get("/api/note-docs/7711")
    with ThreadPoolExecutor() as pool:
        future=pool.submit(host.client.put,"/api/note-docs/7711",json={"content":"<p>new</p>","base_version":1})
        try:
            assert entered.wait(3);replace(host);host.module.refresh()
        finally:release.set()
        assert future.result().status_code==200
    saved=host.client.get("/api/note-docs/7711").json()
    assert saved["content"]=="<p>new</p>" and saved["version"]==2 and calls==[1]
    assert host.events==["start"]


def test_application_callers_do_not_import_http():
    root=Path(__file__).resolve().parents[2]
    for path in ("backend/core/notes/documents.py","backend/core/task_pool/submissions.py",
                 "backend/core/project_graph/agent_sources.py","backend/api/routes/project_graph/project_graph_documents.py",
                 "backend/api/routes/project_graph/project_graph_agent_view.py","backend/api/routes/agents/agent_tasks.py"):
        tree=ast.parse((root/path).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node,ast.ImportFrom):
                assert node.module!="backend.api.routes.notes.note_docs"
                assert not (node.module=="backend.api" and any(a.name=="note_docs" for a in node.names))
