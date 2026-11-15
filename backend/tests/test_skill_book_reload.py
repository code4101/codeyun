"""Skill HTTP generations share scans and submit each in-flight job once."""
import ast
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from backend.models import (User, ResourceAccessGrant, LibraryReadingState, LibraryBookAsset,
    ResourceIdentity, LibraryBookPlacement, PdfLibraryBookshelf, PdfBookshelfPlacement)
from backend.core.library import skill_book_management as management
from backend.core.access.auth import get_current_active_user
from backend.db import get_session
from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware
from backend.core.services.reload_policy import LOCAL_APIS

PREFIX = "/api/skill-books"

@pytest.fixture
def host(tmp_path, monkeypatch):
    root = tmp_path / "skills"
    root.mkdir()
    skill = root / "example"
    skill.mkdir()
    source_markdown = skill / "SKILL.md"
    source_markdown.write_text("# Example\n\nThis guide explains how to install and configure the application. " * 10, encoding="utf-8")
    monkeypatch.setenv("CODEYUN_SKILLS_ROOT", str(root))
    monkeypatch.setattr(management, "translation_state", lambda **kw: {"status": "pending"})
    engine = create_engine(f"sqlite:///{tmp_path / 'skill.sqlite'}", connect_args={"check_same_thread": False})
    tables = [m.__table__ for m in (User, ResourceAccessGrant, LibraryReadingState, LibraryBookAsset,
        ResourceIdentity, LibraryBookPlacement, PdfLibraryBookshelf, PdfBookshelfPlacement)]
    SQLModel.metadata.create_all(engine, tables=tables)
    with Session(engine, expire_on_commit=False) as session:
        owner = User(username="code4101", hashed_password="test")
        outsider = User(username="outsider", hashed_password="test")
        session.add(owner); session.add(outsider); session.commit()
        _, _, shelf, _ = management._ensure_local_skill_book_asset(session)
        shelf_id = shelf.id
    actor = [owner]
    lifecycle = []
    @asynccontextmanager
    async def lifespan(app):
        lifecycle.append("start")
        yield
        lifecycle.append("stop")
    app = FastAPI(lifespan=lifespan)
    def db_session():
        with Session(engine) as session:
            yield session
    app.dependency_overrides[get_session] = db_session
    app.dependency_overrides[get_current_active_user] = lambda: actor[0]
    spec = next(s for s in LOCAL_APIS if s.prefix == PREFIX)
    original = (Path(__file__).resolve().parents[2] / spec.source).read_text(encoding="utf-8")
    source = tmp_path / spec.source
    source.parent.mkdir(parents=True)
    source.write_text(original, encoding="utf-8")
    module = LocalApiReload(app, tmp_path, spec)
    app.add_middleware(LocalApiReloadMiddleware, modules=[module])
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, app=app, module=module, original=original,
            source=source, actor=actor, owner=owner, outsider=outsider, shelf_id=shelf_id,
            root=root, markdown=source_markdown, lifecycle=lifecycle, engine=engine)
    assert lifecycle == ["start", "stop"]
    engine.dispose()


def revised(source):
    return source.replace('response.headers["Pragma"] = "no-cache"',
        'response.headers["Pragma"] = "no-cache"\n    response.headers["X-Skill-Version"] = "2"')


def test_scan_cache_and_permissions_survive_generation_failure_recovery(host, monkeypatch):
    calls = []
    scan = management._scan_skill_book
    def counted(*args, **kwargs):
        calls.append(1)
        return scan(*args, **kwargs)
    monkeypatch.setattr(management, "_scan_skill_book", counted)
    url = PREFIX + "/local/catalog"
    params = {"bookshelf_id": host.shelf_id}
    first = host.client.get(url, params=params)
    assert first.status_code == 200 and len(calls) == 1
    cache = management._SKILL_BOOK_SCAN_CACHE
    lock = management._SKILL_BOOK_SCAN_CACHE_LOCK
    schema = host.app.openapi()
    host.source.write_text(revised(host.original), encoding="utf-8")
    new = host.client.get(url, params=params)
    assert new.headers["X-Skill-Version"] == "2" and new.json() == first.json()
    assert len(calls) == 1 and management._SKILL_BOOK_SCAN_CACHE is cache
    assert management._SKILL_BOOK_SCAN_CACHE_LOCK is lock and host.app.openapi() == schema
    host.source.write_text("invalid python !!!", encoding="utf-8")
    assert host.client.get(url, params=params).headers["X-Skill-Version"] == "2"
    assert host.module.describe()["state"] == "rejected"
    host.actor[0] = host.outsider
    assert host.client.get(url, params=params).status_code == 404
    assert host.client.put(PREFIX + "/local/metadata", json={"page_format": "A5"}).status_code == 404
    host.actor[0] = host.owner
    host.source.write_text(host.original + "\n# recovered\n", encoding="utf-8")
    assert "X-Skill-Version" not in host.client.get(url, params=params).headers
    host.markdown.write_text(host.markdown.read_text(encoding="utf-8") + "\nSource changed", encoding="utf-8")
    changed = host.client.get(url, params=params)
    assert changed.json()["revision"] != first.json()["revision"] and len(calls) == 2
    assert host.module.describe()["state"] == "active" and host.lifecycle == ["start"]


def test_inflight_translation_submission_not_replayed(host, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    calls = []
    monkeypatch.setattr(management, "resolve_ai_app_runtime_config", lambda **kw: {"test": True})
    def submit(**kw):
        calls.append(kw)
        entered.set()
        assert release.wait(10)
        return SimpleNamespace(id="existing-run"), False
    monkeypatch.setattr(management, "submit_local_job_once", submit)
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(host.client.post, PREFIX + "/local/translations/sync")
        try:
            assert entered.wait(5)
            host.source.write_text(revised(host.original), encoding="utf-8")
            host.module.refresh()
            current = host.client.get(PREFIX + "/local/catalog", params={"bookshelf_id": host.shelf_id})
            assert current.headers["X-Skill-Version"] == "2"
        finally:
            release.set()
        result = pending.result()
    assert result.status_code == 200 and result.json()["task_id"] == "existing-run"
    assert result.json()["status"] == "running" and len(calls) == 1
    assert calls[0]["payload"] == {"user_id": host.owner.id}
    assert host.lifecycle == ["start"]


def test_worker_uses_shared_application_without_http_import(host, monkeypatch):
    from backend.core.jobs import local_handlers
    calls = []
    monkeypatch.setattr(management, "run_skill_book_translation_local_job_payload",
        lambda **kw: calls.append(kw) or {"queued_count": 0})
    heartbeats = []
    result = local_handlers.run_skill_book_translation(
        SimpleNamespace(heartbeat=lambda **kw: heartbeats.append(kw)), {"user_id": host.owner.id})
    assert result == {"queued_count": 0} and len(calls) == 1
    assert calls[0]["user_id"] == host.owner.id
    calls[0]["progress_callback"](1, 2)
    assert heartbeats[-1]["progress_current"] == 1
    tree = ast.parse(Path(management.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("backend.api")
