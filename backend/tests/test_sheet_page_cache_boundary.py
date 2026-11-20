"""The sheet cache owns derived state; tests use synthetic documents and SQLite only."""
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from backend.core.notes import sheet_page_cache as cache
from backend.models import SheetDocument, SheetPageSnapshot, WorkbookDocument


@pytest.fixture(autouse=True)
def isolated_json_cache():
    with cache._NOTE_SHEET_DOCUMENT_JSON_CACHE_LOCK:
        saved = cache._NOTE_SHEET_DOCUMENT_JSON_CACHE.copy()
        cache._NOTE_SHEET_DOCUMENT_JSON_CACHE.clear()
    try:
        yield
    finally:
        with cache._NOTE_SHEET_DOCUMENT_JSON_CACHE_LOCK:
            cache._NOTE_SHEET_DOCUMENT_JSON_CACHE.clear()
            cache._NOTE_SHEET_DOCUMENT_JSON_CACHE.update(saved)


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SheetDocument.__table__.create(engine)
    SheetPageSnapshot.__table__.create(engine)
    try:
        with Session(engine) as value:
            yield value
    finally:
        engine.dispose()


def document(key="synthetic", **kwargs):
    return SheetDocument(id=key, scope="notes", owner_type="note_sheet", owner_key=key,
                         sheet_key="data", version=2, updated_at=2000.0, **kwargs)


def query_options(**kwargs):
    return dict(workbook=None, page=1, page_size=None, paginate=None,
                include_workbook_context=False) | kwargs


def payload(value="synthetic"):
    return {"document_json": {"rows": [[value]]},
            "pagination": cache.NoteSheetPaginationResponse(total_rows=1, loaded_row_count=1),
            "workbook_items": [{"id": 7, "title": "synthetic"}],
            "parent_workbook_id": 7, "defined_names_context": {"names": []}}


def test_json_read_through_uses_real_storage_and_returns_independent_top_level_dict(session, monkeypatch):
    doc = document(document_json={"title": "saved", "rows": [[1]]})
    session.add(doc)
    session.commit()
    session.refresh(doc)
    first = cache.get_cached_sheet_document_json(session, doc)
    first["title"] = "caller-only"
    monkeypatch.setattr(session, "exec", lambda *a, **k: pytest.fail("Cache hit queried storage"))
    second = cache.get_cached_sheet_document_json(session, doc)
    assert second == {"title": "saved", "rows": [[1]]}
    assert second is not first
    assert not session.is_modified(doc)


def test_json_cache_ttl_and_revision_invalidation(monkeypatch):
    clock, reads = [1000.0], []
    monkeypatch.setattr(cache, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    def read(statement):
        reads.append(statement)
        return SimpleNamespace(first=lambda: {"generation": len(reads)})
    session = SimpleNamespace(exec=read)
    doc = document()
    assert cache.get_cached_sheet_document_json(session, doc)["generation"] == 1
    clock[0] += 300
    assert cache.get_cached_sheet_document_json(session, doc)["generation"] == 1
    clock[0] += .01
    assert cache.get_cached_sheet_document_json(session, doc)["generation"] == 2
    doc.version += 1
    assert cache.get_cached_sheet_document_json(session, doc)["generation"] == 3
    doc.updated_at += 1
    assert cache.get_cached_sheet_document_json(session, doc)["generation"] == 4


def test_json_cache_lru_eviction_and_sheet_isolation():
    reads = []
    def read(statement):
        reads.append(statement)
        return SimpleNamespace(first=lambda: {"read": len(reads)})
    session = SimpleNamespace(exec=read)
    docs = [document(str(i)) for i in range(4)]
    for doc in docs[:3]:
        cache.get_cached_sheet_document_json(session, doc)
    assert cache.get_cached_sheet_document_json(session, docs[0])["read"] == 1
    cache.get_cached_sheet_document_json(session, docs[3])
    assert len(cache._NOTE_SHEET_DOCUMENT_JSON_CACHE) == 3
    assert cache.get_cached_sheet_document_json(session, docs[0])["read"] == 1
    assert cache.get_cached_sheet_document_json(session, docs[1])["read"] == 5


def test_json_read_failure_does_not_cache_failure_and_next_request_recovers():
    doc = document()
    def fail(statement):
        raise RuntimeError("synthetic storage failure")
    with pytest.raises(RuntimeError, match="synthetic storage failure"):
        cache.get_cached_sheet_document_json(SimpleNamespace(exec=fail), doc)
    result = cache.get_cached_sheet_document_json(
        SimpleNamespace(exec=lambda statement: SimpleNamespace(first=lambda: {"ok": True})), doc)
    assert result == {"ok": True}


def test_snapshot_roundtrip_serializes_dto_and_updates_one_existing_record(session):
    doc = document()
    cache.store_sheet_page_snapshot(session, doc, **query_options(), payload=payload("first"))
    first = cache.get_sheet_page_snapshot(session, doc, **query_options())
    assert first.pagination_json == payload()["pagination"].model_dump()
    assert first.workbook_items_json == [{"id": 7, "title": "synthetic"}]
    assert first.parent_workbook_id == 7
    assert first.defined_names_context_json == {"names": []}
    first_id = first.id
    cache.store_sheet_page_snapshot(session, doc, **query_options(), payload=payload("second"))
    updated = cache.get_sheet_page_snapshot(session, doc, **query_options())
    assert updated.id == first_id
    assert updated.document_json == {"rows": [["second"]]}
    assert len(session.exec(select(SheetPageSnapshot)).all()) == 1


@pytest.mark.parametrize("changed", [
    {"workbook": WorkbookDocument(numeric_id=9)}, {"page": 2}, {"page_size": 50},
    {"paginate": True}, {"paginate": False}, {"include_workbook_context": True},
])
def test_snapshot_keys_keep_different_request_contexts_separate(session, changed):
    doc = document()
    cache.store_sheet_page_snapshot(session, doc, **query_options(), payload=payload("original"))
    assert cache.get_sheet_page_snapshot(session, doc, **query_options(**changed)) is None
    cache.store_sheet_page_snapshot(session, doc, **query_options(**changed), payload=payload("other"))
    assert cache.get_sheet_page_snapshot(session, doc, **query_options()).document_json == {"rows": [["original"]]}
    assert cache.get_sheet_page_snapshot(session, doc, **query_options(**changed)).document_json == {"rows": [["other"]]}


def test_snapshot_lookup_rejects_other_sheet_or_revision(session):
    doc = document()
    cache.store_sheet_page_snapshot(session, doc, **query_options(), payload=payload())
    assert cache.get_sheet_page_snapshot(session, document("other"), **query_options()) is None
    doc.version += 1
    assert cache.get_sheet_page_snapshot(session, doc, **query_options()) is None
    doc.version -= 1
    doc.updated_at += 1
    assert cache.get_sheet_page_snapshot(session, doc, **query_options()) is None


def test_snapshot_retention_discards_old_revisions_and_bounds_current_pages(session, monkeypatch):
    doc = document()
    for page in range(1, 21):
        session.add(SheetPageSnapshot(sheet_id=doc.id, sheet_version=2, sheet_updated_at=2000.,
            page=page, updated_at=float(page)))
    session.add_all([
        SheetPageSnapshot(sheet_id=doc.id, sheet_version=1, sheet_updated_at=2000.),
        SheetPageSnapshot(sheet_id=doc.id, sheet_version=2, sheet_updated_at=1999.),
        SheetPageSnapshot(sheet_id="untouched", sheet_version=1, sheet_updated_at=1000.),
    ])
    session.commit()
    monkeypatch.setattr(cache, "time", SimpleNamespace(time=lambda: 1000.))
    cache.store_sheet_page_snapshot(session, doc, **query_options(page=21), payload=payload())
    remaining = session.exec(select(SheetPageSnapshot).where(SheetPageSnapshot.sheet_id == doc.id)).all()
    assert len(remaining) == 16
    assert {x.page for x in remaining} == set(range(6, 22))
    assert {(x.sheet_version, x.sheet_updated_at) for x in remaining} == {(2, 2000.)}
    assert session.exec(select(SheetPageSnapshot).where(SheetPageSnapshot.sheet_id == "untouched")).first()


def test_invalidation_participates_in_callers_transaction_and_is_scoped(session):
    doc, other = document(), document("other")
    for value in (doc, other):
        cache.store_sheet_page_snapshot(session, value, **query_options(), payload=payload())
    cache.invalidate_sheet_page_snapshots(session, doc)
    assert cache.get_sheet_page_snapshot(session, doc, **query_options()) is None
    assert cache.get_sheet_page_snapshot(session, other, **query_options()) is not None
    session.rollback()
    assert cache.get_sheet_page_snapshot(session, doc, **query_options()) is not None
    cache.invalidate_sheet_page_snapshots(session, doc)
    session.commit()
    assert cache.get_sheet_page_snapshot(session, doc, **query_options()) is None


def test_snapshot_store_commit_failure_can_rollback_and_recover(session, monkeypatch):
    doc = document()
    cache.store_sheet_page_snapshot(session, doc, **query_options(), payload=payload("success"))
    original_commit = session.commit
    def fail():
        raise RuntimeError("synthetic commit failure")
    monkeypatch.setattr(session, "commit", fail)
    with pytest.raises(RuntimeError, match="synthetic commit failure"):
        cache.store_sheet_page_snapshot(session, doc, **query_options(), payload=payload("failed"))
    session.rollback()
    assert cache.get_sheet_page_snapshot(session, doc, **query_options()).document_json == {"rows": [["success"]]}
    monkeypatch.setattr(session, "commit", original_commit)
    cache.store_sheet_page_snapshot(session, doc, **query_options(), payload=payload("recovered"))
    assert cache.get_sheet_page_snapshot(session, doc, **query_options()).document_json == {"rows": [["recovered"]]}


def test_attendance_or_missing_pagination_does_not_open_snapshot_storage():
    class ForbiddenSession:
        def __getattr__(self, name):
            pytest.fail("Disabled snapshot touched storage: " + name)
    session = ForbiddenSession()
    doc = document()
    doc.sheet_key = " attendance "
    assert not cache.is_sheet_page_snapshot_enabled(doc)
    assert cache.get_sheet_page_snapshot(session, doc, **query_options()) is None
    cache.store_sheet_page_snapshot(session, doc, **query_options(), payload=payload())
    cache.invalidate_sheet_page_snapshots(session, doc)
    doc.sheet_key = "data"
    cache.store_sheet_page_snapshot(session, doc, **query_options(), payload={"document_json": {}})


def test_legacy_imports_share_functions_dto_and_single_cache_owner():
    from backend.api.routes.notes import note_sheets as api
    for name in ("get_cached_sheet_document_json", "is_sheet_page_snapshot_enabled",
                 "invalidate_sheet_page_snapshots", "get_sheet_page_snapshot", "store_sheet_page_snapshot"):
        assert getattr(api, "_" + name) is getattr(cache, name), name
    for name in ("_sheet_document_json_cache_key", "_sheet_page_snapshot_page_size_key",
                 "_sheet_page_snapshot_paginate_key", "_sheet_page_snapshot_workbook_id",
                 "_prune_sheet_page_snapshots", "NoteSheetPaginationResponse",
                 "_NOTE_SHEET_DOCUMENT_JSON_CACHE", "_NOTE_SHEET_DOCUMENT_JSON_CACHE_LOCK",
                 "NOTE_SHEET_DOCUMENT_JSON_CACHE_TTL_SECONDS", "NOTE_SHEET_DOCUMENT_JSON_CACHE_MAX_ITEMS",
                 "NOTE_SHEET_PAGE_SNAPSHOT_MAX_ITEMS_PER_SHEET"):
        assert getattr(api, name) is getattr(cache, name), name


def test_core_import_does_not_load_http_attendance_or_start_background(tmp_path):
    script = '''
import importlib.abc, subprocess, sys, threading
from unittest.mock import patch
class DenyAdapters(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'backend.api' or fullname.startswith(('backend.api.', 'backend.core.attendance', 'xlsln.kq5034')):
            raise AssertionError('Cache imported adapter: ' + fullname)
sys.meta_path.insert(0, DenyAdapters())
with patch.object(threading.Thread, 'start', side_effect=AssertionError('Started thread')), patch.object(subprocess, 'Popen', side_effect=AssertionError('Started process')):
    from backend.core.notes import sheet_page_cache as cache
    assert callable(cache.get_cached_sheet_document_json)
    assert callable(cache.store_sheet_page_snapshot)
'''
    result = subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "CODEYUN_ENV": "test", "CODEYUN_LOAD_DOTENV": "0",
             "CODEYUN_DATA_DIR": str(tmp_path / "data"), "CODEYUN_MACHINE_STATE_DIR": str(tmp_path / "machine"),
             "KQ_DATABASE_PATH": str(tmp_path / "attendance.sqlite3")},
        capture_output=True, text=True, timeout=40, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert result.returncode == 0, result.stdout + result.stderr
