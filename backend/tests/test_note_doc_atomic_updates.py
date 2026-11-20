"""Concurrent /api/note-docs saves: atomic version CAS with field-level merges.

Both requests are held after reading the row and checking field conflicts, right
before their version-claiming UPDATE, on a file SQLite database (real locking).
"""
import threading

import pytest
from fastapi import HTTPException
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine, func, select

from backend.api.routes.notes.note_docs import NoteDocUpdateRequest, read_note_doc, update_note_doc
from backend.core.notes.metadata_feedback import NoteMetadataFeedback
from backend.api.routes.notes.notes import update_note
from backend.models import NoteNode, ResourceAccessGrant, User
from backend.schemas import NoteUpdate


@pytest.fixture
def engine(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'docs.db').as_posix()}",
                           connect_args={"check_same_thread": False, "timeout": 30})

    @event.listens_for(engine, "connect")
    def _wal(dbapi_connection, _record):
        dbapi_connection.execute("PRAGMA journal_mode=WAL")

    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(User(id=1, username="owner", hashed_password="x", is_active=True))
        session.add(User(id=2, username="editor", hashed_password="x", is_active=True))
        session.add(User(id=3, username="viewer", hashed_password="x", is_active=True))
        session.commit()
    yield engine
    engine.dispose()


def add_doc(engine, numeric_id, *, version=1):
    with Session(engine) as session:
        session.add(NoteNode(id=f"doc-{numeric_id}", numeric_id=numeric_id, user_id=1,
                             title="T0", content="<p>base</p>", version=version))
        for user_id, role in ((2, "editor"), (3, "viewer")):
            session.add(ResourceAccessGrant(resource_type="note", resource_id=str(numeric_id),
                                            subject_key=f"user:{user_id}", subject_type="user",
                                            subject_user_id=user_id, role=role))
        session.commit()


def save(engine, numeric_id, user_id, **body):
    with Session(engine) as session:
        try:
            result = update_note_doc(str(numeric_id), NoteDocUpdateRequest(**body),
                                     current_user=session.get(User, user_id), session=session)
            return 200, result["version"]
        except HTTPException as exc:
            return exc.status_code, exc.detail


def current(engine, numeric_id):
    with Session(engine) as session:
        return session.exec(select(NoteNode).where(NoteNode.numeric_id == numeric_id)).one()


def race(engine, numeric_id, bodies):
    """Run saves concurrently; each pauses once just before its first note UPDATE."""
    barrier = threading.Barrier(len(bodies), timeout=10)
    local = threading.local()
    held = []

    def hold(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("UPDATE NOTENODE ") and not getattr(local, "held", False):
            local.held = True
            try:
                barrier.wait()
                held.append(1)
            except threading.BrokenBarrierError:
                pass

    event.listen(engine, "before_cursor_execute", hold)
    results = [None] * len(bodies)

    def run(index, user_id, body):
        results[index] = save(engine, numeric_id, user_id, **body)

    threads = [threading.Thread(target=run, args=(i, user_id, body), daemon=True)
               for i, (user_id, body) in enumerate(bodies)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
    finally:
        event.remove(engine, "before_cursor_execute", hold)
        barrier.abort()
    assert not any(thread.is_alive() for thread in threads)
    assert len(held) == len(bodies), "both saves must be held between read and UPDATE"
    return results


def test_same_field_race_one_wins_one_conflicts(engine):
    add_doc(engine, 101)
    expected = {"content": "<p>base</p>"}
    results = race(engine, 101, [
        (1, dict(base_version=1, expected_fields=expected, content="<p>owner</p>")),
        (2, dict(base_version=1, expected_fields=expected, content="<p>editor</p>")),
    ])
    assert sorted(status for status, _ in results) == [200, 409]
    winner = next(i for i, (status, _) in enumerate(results) if status == 200)
    loser = results[1 - winner][1]
    assert loser["conflicting_fields"] == ["content"] and loser["current_version"] == 2
    note = current(engine, 101)
    assert note.content == ("<p>owner</p>", "<p>editor</p>")[winner]
    assert note.version == 2
    assert len([entry for entry in note.history if entry["f"] == "c"]) == 1


def test_disjoint_field_race_keeps_both_and_versions_advance(engine):
    add_doc(engine, 102)
    results = race(engine, 102, [
        (1, dict(base_version=1, expected_fields={"title": "T0"}, title="T-owner")),
        (2, dict(base_version=1, expected_fields={"content": "<p>base</p>"}, content="<p>editor</p>")),
    ])
    assert [status for status, _ in results] == [200, 200]
    assert sorted(version for _, version in results) == [2, 3]
    note = current(engine, 102)
    assert (note.title, note.content, note.version) == ("T-owner", "<p>editor</p>", 3)
    assert {entry["f"] for entry in note.history} >= {"t", "c"}


def test_losing_write_records_no_metadata_feedback(engine):
    add_doc(engine, 103)
    add_doc(engine, 104)
    assert save(engine, 104, 1, base_version=1, expected_fields={"title": "T0"}, title="solo")[0] == 200
    with Session(engine) as session:
        single = session.exec(select(func.count()).select_from(NoteMetadataFeedback)
                              .where(NoteMetadataFeedback.note_id == "104")).one()
    results = race(engine, 103, [
        (1, dict(base_version=1, expected_fields={"title": "T0"}, title="A")),
        (2, dict(base_version=1, expected_fields={"title": "T0"}, title="B")),
    ])
    assert sorted(status for status, _ in results) == [200, 409]
    with Session(engine) as session:
        raced = session.exec(select(func.count()).select_from(NoteMetadataFeedback)
                             .where(NoteMetadataFeedback.note_id == "103")).one()
    assert raced == single


def test_viewer_is_rejected_without_writing(engine):
    add_doc(engine, 105)
    assert save(engine, 105, 3, base_version=1, content="<p>viewer</p>")[0] == 403
    note = current(engine, 105)
    assert (note.content, note.version) == ("<p>base</p>", 1)


def test_sequential_stale_saves_follow_field_rules(engine):
    add_doc(engine, 106)
    assert save(engine, 106, 1, base_version=1, expected_fields={"content": "<p>base</p>"},
                content="<p>first</p>") == (200, 2)
    status, detail = save(engine, 106, 2, base_version=1, expected_fields={"content": "<p>base</p>"},
                          content="<p>stale</p>")
    assert status == 409 and detail["conflicting_fields"] == ["content"]
    # Retrying an already-applied value is idempotent, not a conflict.
    assert save(engine, 106, 2, base_version=1, expected_fields={"content": "<p>base</p>"},
                content="<p>first</p>")[0] == 200
    # A stale version alone is not a conflict for an untouched field.
    assert save(engine, 106, 2, base_version=1, expected_fields={"title": "T0"}, title="T1")[0] == 200
    note = current(engine, 106)
    assert (note.title, note.content) == ("T1", "<p>first</p>")


def test_legacy_caller_without_version_still_saves(engine):
    add_doc(engine, 107, version=None)
    assert save(engine, 107, 1, content="<p>legacy</p>") == (200, 2)
    assert save(engine, 107, 2, title="legacy title") == (200, 3)
    with Session(engine) as session:
        detail = __import__("asyncio").run(read_note_doc("107", current_user=session.get(User, 3), session=session))
    assert (detail["content"], detail["title"], detail["version"]) == ("<p>legacy</p>", "legacy title", 3)


# --- Cross-surface: notes library PUT /api/notes/{id} vs PUT /api/note-docs/{id} ---

def save_via_notes(engine, numeric_id, user_id, **body):
    with Session(engine) as session:
        try:
            result = update_note(str(numeric_id), NoteUpdate(**body),
                                 current_user=session.get(User, user_id), session=session)
            return 200, result["version"]
        except HTTPException as exc:
            return exc.status_code, exc.detail


def race_surfaces(engine, numeric_id, notes_body, doc_body):
    """Owner saves through both surfaces at once; both pause before their first UPDATE."""
    barrier = threading.Barrier(2, timeout=10)
    local = threading.local()
    held = []

    def hold(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("UPDATE NOTENODE ") and not getattr(local, "held", False):
            local.held = True
            try:
                barrier.wait()
                held.append(1)
            except threading.BrokenBarrierError:
                pass

    event.listen(engine, "before_cursor_execute", hold)
    results = [None, None]
    calls = [lambda: save_via_notes(engine, numeric_id, 1, **notes_body),
             lambda: save(engine, numeric_id, 1, **doc_body)]

    def run(index):
        results[index] = calls[index]()

    threads = [threading.Thread(target=run, args=(i,), daemon=True) for i in range(2)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
    finally:
        event.remove(engine, "before_cursor_execute", hold)
        barrier.abort()
    assert not any(thread.is_alive() for thread in threads)
    assert len(held) == 2, "both saves must be held between read and UPDATE"
    return results


def test_notes_and_doc_surfaces_same_field_one_wins(engine):
    add_doc(engine, 201)
    expected = {"content": "<p>base</p>"}
    results = race_surfaces(engine, 201,
                            dict(base_version=1, expected_fields=expected, content="<p>notes</p>"),
                            dict(base_version=1, expected_fields=expected, content="<p>doc</p>"))
    assert sorted(status for status, _ in results) == [200, 409]
    winner = next(i for i, (status, _) in enumerate(results) if status == 200)
    assert results[1 - winner][1]["conflicting_fields"] == ["content"]
    note = current(engine, 201)
    assert (note.content, note.version) == (("<p>notes</p>", "<p>doc</p>")[winner], 2)


def test_notes_and_doc_surfaces_disjoint_fields_both_kept(engine):
    add_doc(engine, 202)
    results = race_surfaces(engine, 202,
                            dict(base_version=1, expected_fields={"title": "T0"}, title="T-notes"),
                            dict(base_version=1, expected_fields={"content": "<p>base</p>"}, content="<p>doc</p>"))
    assert [status for status, _ in results] == [200, 200]
    assert sorted(version for _, version in results) == [2, 3]
    note = current(engine, 202)
    assert (note.title, note.content, note.version) == ("T-notes", "<p>doc</p>", 3)


def test_notes_endpoint_stale_and_legacy_saves(engine):
    add_doc(engine, 203)
    assert save_via_notes(engine, 203, 1, base_version=1, expected_fields={"content": "<p>base</p>"},
                          content="<p>first</p>") == (200, 2)
    status, detail = save_via_notes(engine, 203, 1, base_version=1, expected_fields={"content": "<p>base</p>"},
                                    content="<p>stale</p>")
    assert status == 409 and detail["conflicting_fields"] == ["content"] and detail["current_version"] == 2
    assert save_via_notes(engine, 203, 1, base_version=1, expected_fields={"content": "<p>base</p>"},
                          content="<p>first</p>")[0] == 200
    # Re-sending an applied value still advances the version (existing behaviour), so 3 -> 4.
    assert save_via_notes(engine, 203, 1, title="no-version caller") == (200, 4)
    # The notes library does not honour document grants: a doc editor cannot save here.
    assert save_via_notes(engine, 203, 2, content="<p>editor</p>")[0] == 404
    note = current(engine, 203)
    assert (note.title, note.content, note.version) == ("no-version caller", "<p>first</p>", 4)


def test_shared_mutation_claim_miss_has_no_side_records(engine, monkeypatch):
    from backend.core.notes import mutations
    add_doc(engine, 301)
    with Session(engine) as session:
        note = session.exec(select(NoteNode).where(NoteNode.numeric_id == 301)).one()
        monkeypatch.setattr(mutations, "claim_note_version", lambda *args: False)
        result = mutations.stage_note_update(session, note, NoteUpdate(content="<p>new</p>"), source_kind="test")
        assert result is None
        assert note.content == "<p>base</p>" and note.version == 1
        assert not note.history
        assert not session.new and not session.dirty
        session.rollback()


def test_document_side_record_failure_rolls_back_shared_body_save(engine):
    from backend.api.routes.notes import note_docs
    add_doc(engine, 302)
    with Session(engine) as session:
        note = session.exec(select(NoteNode).where(NoteNode.numeric_id == 302)).one()
        def fail_stage(db):
            assert note.content == "<p>new</p>" and note.version == 2
            raise RuntimeError("side record failed")
        with pytest.raises(RuntimeError, match="side record failed"):
            note_docs.apply_note_doc_update(session, note,
                NoteDocUpdateRequest(content="<p>new</p>"), session.get(User, 1), stage=fail_stage)
    saved = current(engine, 302)
    assert saved.content == "<p>base</p>" and saved.version == 1
    assert not saved.history


def test_note_document_no_longer_imports_note_http_application():
    import ast
    from pathlib import Path
    for filename in ("backend/api/routes/notes/note_docs.py", "backend/core/notes/mutations.py"):
        tree = ast.parse(Path(filename).read_text(encoding="utf-8"))
        imports = [node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
        assert "backend.api.routes.notes.notes" not in imports


@pytest.mark.parametrize("saver", [save, save_via_notes])
def test_progress_clear_uses_the_custom_fields_concurrency_guard(engine, saver):
    from backend.core.notes.progress import get_completion_progress_expr
    add_doc(engine, 401)
    fields = [["url", "string", "example"], ["__completion_progress_expr", "string", "41/83"]]
    with Session(engine) as session:
        note = session.exec(select(NoteNode).where(NoteNode.numeric_id == 401)).one()
        note.custom_fields = fields
        note.lifecycle_stage = "done"
        session.add(note); session.commit()
    assert saver(engine,401,1,base_version=1,expected_fields={"custom_fields":fields},
        custom_fields=fields[:1],completion_progress_expr=None)[0] == 200
    note = current(engine,401)
    assert get_completion_progress_expr(note.custom_fields) is None
    assert note.custom_fields == fields[:1]
    # An older editor still cannot replace a concurrently changed progress value.
    assert saver(engine,401,1,base_version=1,expected_fields={"custom_fields":fields},
        custom_fields=fields[:1],completion_progress_expr="1/2")[0] == 409


def test_semantic_progress_guard_preserves_unrelated_custom_fields(engine):
    from backend.core.notes.progress import get_completion_progress_expr
    add_doc(engine,402)
    assert save_via_notes(engine,402,1,base_version=1,
        expected_fields={"completion_progress_expr":None},completion_progress_expr="1/2")[0] == 200
    assert save_via_notes(engine,402,1,base_version=1,
        expected_fields={"completion_progress_expr":None},completion_progress_expr=None)[0] == 409
    assert get_completion_progress_expr(current(engine,402).custom_fields) == "1/2"
