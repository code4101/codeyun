from backend.core.library import pdf_storage, storage as library_storage
from types import SimpleNamespace

import pymupdf
import pytest
from fastapi import HTTPException
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from backend.api.routes.library import pdf_documents as api
from backend.core.library.pdf_outline import OutlineEntry, OutlineUpdate, read_outline, save_outline, embed_outline
from backend.models import PdfDocument, User, LibraryAnnotation, ResourceAccessGrant, PdfBookshelfPlacement


@pytest.fixture
def book(tmp_path, monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    for model in (User, PdfDocument, LibraryAnnotation, ResourceAccessGrant, PdfBookshelfPlacement):
        model.__table__.create(engine)
    from backend.core.library import pdf_reading
    monkeypatch.setattr(api, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(pdf_storage, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(library_storage, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(pdf_reading, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    path = tmp_path / "source.pdf"
    with pymupdf.open() as pdf:
        for i in range(3):
            pdf.new_page().insert_text((40, 40), f"page {i}")
        pdf[0].add_text_annot((60, 60), "preserve me")
        pdf.set_toc([[1, "Original", 1]])
        pdf.save(path)
    with Session(engine) as session:
        user = User(id=1, username="owner", hashed_password="test")
        doc = PdfDocument(id=1, numeric_id=1, owner_user_id=1, source_entry_id=api.PDF_HOSTED_ENTRY_ID,
                          source_absolute_path=str(path), content_hash="old", metadata_json={"page_count": 3})
        session.add(user)
        session.add(doc)
        session.commit()
        yield session, user, doc, path


def test_edit_is_small_and_embedding_preserves_content(book):
    session, user, doc, source = book
    original_bytes = source.read_bytes()
    state = read_outline(session, doc)
    assert state["entries"][0]["title"] == "Original"
    entries = [OutlineEntry(id="a", title="Part", page=1, level=0),
               OutlineEntry(id="b", title="New chapter", page=3, level=1)]
    updated = save_outline(session, doc, OutlineUpdate(revision=state["revision"], entries=entries))
    assert source.read_bytes() == original_bytes
    assert updated["entries"][1]["page"] == 3
    with pytest.raises(HTTPException) as error:
        save_outline(session, doc, OutlineUpdate(revision=state["revision"], entries=[]))
    assert error.value.status_code == 409
    embedded = embed_outline(session, doc, updated["revision"], user)
    assert embedded["revision"] == updated["revision"]  # File sync doesn't change editable content.
    with pymupdf.open(doc.source_absolute_path) as output, pymupdf.open(stream=original_bytes, filetype="pdf") as old:
        assert output.get_toc() == [[1, "Part", 1], [2, "New chapter", 3]]
        assert len(list(output[0].annots())) == 1
        assert [p.get_pixmap().digest for p in output] == [p.get_pixmap().digest for p in old]


def test_outline_route_enforces_editor_access_and_revision(book):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.core.access.auth import get_current_active_user, get_optional_current_user_from_token
    from backend.db import get_session

    session, _, _, _ = book
    viewer = User(id=2, username="outline-viewer", hashed_password="fixture", is_active=True)
    editor = User(id=3, username="outline-editor", hashed_password="fixture", is_active=True)
    session.add_all([viewer, editor])
    for actor_id, role in ((2, "viewer"), (3, "editor")):
        session.add(ResourceAccessGrant(resource_type="pdf", resource_id="1", subject_key=f"user:{actor_id}",
            subject_type="user", subject_user_id=actor_id, role=role))
    session.commit()
    session.refresh(viewer)
    session.refresh(editor)
    app = FastAPI()
    app.include_router(api.router, prefix="/api/pdf-documents")
    actor = viewer
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_current_active_user] = lambda: actor
    app.dependency_overrides[get_optional_current_user_from_token] = lambda: actor
    with TestClient(app) as client:
        url = "/api/pdf-documents/1/outline"
        result = client.get(url)
        assert result.status_code == 200, result.text
        original = result.json()
        payload = {"revision": original["revision"], "entries": [dict(id="a", title="Updated", page=2, level=0)]}
        assert client.put(url, json=payload).status_code == 403
        assert client.get(url).json()["entries"] == original["entries"]
        actor = editor
        saved = client.put(url, json=payload)
        assert saved.status_code == 200, saved.text
        assert saved.json()["entries"] == payload["entries"]
        assert client.put(url, json={**payload, "entries": []}).status_code == 409


def test_front_matter_is_grouped_once_without_changing_existing_targets(book):
    session, _, doc, source = book
    with pymupdf.open(source) as pdf:
        pdf.set_toc([[1, "封面", 1], [1, "卷首", 1], [2, "前言", 2],
                     [1, "目录", 2], [1, "第一章", 3], [2, "正文小节", 3],
                     [1, "致谢", 3]])
        pdf.saveIncr()
    original = source.read_bytes()
    outline = read_outline(session, doc)
    assert [(row["title"], row["level"]) for row in outline["entries"]] == [
        ("书前资料", 0), ("封面", 1), ("卷首", 1), ("前言", 2), ("目录", 1),
        ("第一章", 0), ("正文小节", 1), ("致谢", 0),
    ]
    assert [row["id"] for row in outline["entries"][1:]] == [f"bookmark-{i}" for i in range(7)]
    assert [row["page"] for row in outline["entries"][1:]] == [1, 1, 2, 2, 3, 3, 3]
    saved = save_outline(session, doc, OutlineUpdate(revision=outline["revision"], entries=outline["entries"]))
    assert saved["entries"] == outline["entries"]
    assert source.read_bytes() == original


@pytest.mark.parametrize("entries", [
    [dict(id="a", title="Bad", page=1, level=1)],
    [dict(id="a", title="Bad", page=4, level=0)],
    [dict(id="a", title=" ", page=1, level=0)],
    [dict(id="a", title="A", page=1, level=0), dict(id="a", title="B", page=2, level=0)],
])
def test_invalid_outline_rejected(book, entries):
    session, user, doc, source = book
    state = read_outline(session, doc)
    with pytest.raises(HTTPException) as error:
        save_outline(session, doc, OutlineUpdate(revision=state["revision"], entries=entries))
    assert error.value.status_code == 422
    assert "editable_outline" not in doc.metadata_json


def test_empty_outline_is_intentional(book):
    session, user, doc, source = book
    state = read_outline(session, doc)
    saved = save_outline(session, doc, OutlineUpdate(revision=state["revision"], entries=[]))
    embed_outline(session, doc, saved["revision"], user)
    with pymupdf.open(doc.source_absolute_path) as pdf:
        assert pdf.get_toc() == []


def test_auto_sync_waits_for_edit_idle_and_reader_then_runs_once(book, monkeypatch):
    import time
    from backend.core.library import pdf_outline_sync as sync
    session, user, doc, source = book
    monkeypatch.setattr(sync, "_readers", {})
    state = read_outline(session, doc)
    saved = save_outline(session, doc, OutlineUpdate(revision=state["revision"], entries=[
        OutlineEntry(id="one", title="Auto", page=2, level=0)]))
    due = doc.metadata_json["outline_sync_after"]
    assert not sync.sync_pending_outline(session, now=due - 1)
    sync.renew_outline_reader(doc.id)
    assert not sync.sync_pending_outline(session, now=due + 1)
    # The pending due time lives in metadata, so a new DB session/process can resume it.
    session.expire_all()
    assert sync.sync_pending_outline(session, now=time.time() + sync.READER_GRACE + 601)
    assert "outline_sync_after" not in doc.metadata_json
    assert read_outline(session, doc)["revision"] == saved["revision"]
    assert not sync.sync_pending_outline(session, now=due + 10000)
    with pymupdf.open(doc.source_absolute_path) as pdf:
        assert pdf.get_toc() == [[1, "Auto", 2]]


def test_auto_sync_failure_preserves_edit_and_backs_off(book, monkeypatch):
    from backend.core.library import pdf_outline_sync as sync
    session, user, doc, source = book
    monkeypatch.setattr(sync, "_readers", {})
    saved = save_outline(session, doc, OutlineUpdate(revision=read_outline(session, doc)["revision"], entries=[]))
    due = doc.metadata_json["outline_sync_after"]
    def fail(*args):
        raise OSError("temporary write failure")
    monkeypatch.setattr(sync, "embed_outline", fail)
    assert sync.sync_pending_outline(session, now=due + 1)
    session.refresh(doc)
    assert doc.metadata_json["outline_sync_after"] == due + 1801
    assert doc.metadata_json["editable_outline"] == []
    assert read_outline(session, doc)["revision"] == saved["revision"]
