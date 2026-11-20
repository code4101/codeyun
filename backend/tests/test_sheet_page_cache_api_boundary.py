"""Sheet HTTP orchestration keeps authorization ahead of shared derived caches."""
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from backend.api.routes.notes import note_sheets as api
from backend.models import SheetDocument, SheetPageSnapshot


@pytest.fixture
def boundary(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SheetDocument.__table__.create(engine)
    SheetPageSnapshot.__table__.create(engine)
    with Session(engine) as session:
        document = SheetDocument(
            numeric_id=17, scope="notes", owner_type="note_sheet", owner_key="synthetic",
            sheet_key="data", title="cache boundary", version=1, updated_at=100.0,
            document_json={"schema_version": 1, "columns": ["value"], "rows": [["old"]]},
        )
        session.add(document)
        session.commit()
        session.refresh(document)
        user = SimpleNamespace(id=7)
        access = api.NoteSheetResourceAccess(
            role="editor", capabilities=api.NoteSheetAccessCapabilities(can_read=True, can_edit_data=True),
        )
        calls = []

        def resolve(got_session, got_user, sheet_id, **kwargs):
            calls.append(("authorize", sheet_id, kwargs))
            assert got_session is session and got_user is user
            return document, access, None

        monkeypatch.setattr(api, "_get_note_sheet_or_404", resolve)
        monkeypatch.setattr(api, "_bind_independent_attendance_document", lambda *a, **k: None)
        monkeypatch.setattr(api, "_broadcast_sheet_resource_update", lambda *a, **k: calls.append(("broadcast",)))
        app = FastAPI()
        app.include_router(api.router)
        app.dependency_overrides[api.get_session] = lambda: session
        app.dependency_overrides[api.get_optional_current_user_from_token] = lambda: user
        with TestClient(app) as client:
            yield client, session, document, access, calls
    engine.dispose()


def _payload(document, access, *, value="cached"):
    return {
        "id": document.numeric_id, "title": document.title, "engine": document.engine,
        "scope": document.scope, "owner_type": document.owner_type,
        "owner_key": document.owner_key, "sheet_key": document.sheet_key,
        "version": document.version, "created_at": document.created_at,
        "updated_at": document.updated_at, "access": access,
        "document_json": {"rows": [[value]]},
        "pagination": api.NoteSheetPaginationResponse(total_rows=1, loaded_row_count=1),
    }


def _store(session, document, payload):
    api._store_sheet_page_snapshot(
        session, document, workbook=None, page=1, page_size=None, paginate=None,
        include_workbook_context=True, payload=payload,
    )


@pytest.mark.parametrize("role", ["viewer", "editor"])
def test_http_snapshot_hit_authorizes_before_skipping_json_and_payload_build(boundary, monkeypatch, role):
    client, session, document, access, calls = boundary
    payload = _payload(document, access)
    _store(session, document, payload)
    # The cached page was built for an editor; access is resolved on every read.
    access.role = role
    access.capabilities.can_edit_data = role == "editor"
    real_get = api._get_sheet_page_snapshot

    def get_snapshot(*args, **kwargs):
        assert calls and calls[0][0] == "authorize"
        calls.append(("snapshot",))
        return real_get(*args, **kwargs)

    monkeypatch.setattr(api, "_get_sheet_page_snapshot", get_snapshot)
    monkeypatch.setattr(api, "_get_cached_sheet_document_json", lambda *a, **k: pytest.fail("snapshot hit read JSON"))
    monkeypatch.setattr(api, "_build_note_sheet_detail_payload", lambda *a, **k: pytest.fail("snapshot hit rebuilt payload"))
    response = client.get("/sheets/17", headers={"X-CodeYun-BootPerf": "1"})
    assert response.status_code == 200
    assert response.json()["document_json"] == {"rows": [["cached"]]}
    assert response.json()["pagination"]["total_rows"] == 1
    assert response.json()["access"]["role"] == role
    assert response.json()["access"]["capabilities"]["can_edit_data"] is (role == "editor")
    assert "Server-Timing" in response.headers
    assert [call[0] for call in calls] == ["authorize", "snapshot"]
    assert calls[0][2]["include_document_json"] is False


def test_http_cache_miss_reads_json_builds_and_persists_snapshot(boundary, monkeypatch):
    client, session, document, access, calls = boundary
    real_get_json = api._get_cached_sheet_document_json

    def get_json(*args, **kwargs):
        calls.append(("json",))
        return real_get_json(*args, **kwargs)

    def build(*args, **kwargs):
        calls.append(("build",))
        assert document.document_json["rows"] == [["old"]]
        assert kwargs["page"] == 2 and kwargs["page_size"] == 10
        return _payload(document, access, value="built")

    monkeypatch.setattr(api, "_get_cached_sheet_document_json", get_json)
    monkeypatch.setattr(api, "_build_note_sheet_detail_payload", build)
    response = client.get("/sheets/17", params={"page": 2, "page_size": 10, "paginate": True})
    assert response.status_code == 200
    assert [call[0] for call in calls] == ["authorize", "json", "build"]
    snapshot = session.exec(select(SheetPageSnapshot)).one()
    assert (snapshot.page, snapshot.page_size_key, snapshot.paginate_key) == (2, 10, "true")
    assert snapshot.document_json == response.json()["document_json"] == {"rows": [["built"]]}


def test_http_denial_and_invalid_page_never_reach_cache(boundary, monkeypatch):
    client = boundary[0]

    def denied(*args, **kwargs):
        raise HTTPException(403, "synthetic denied")

    monkeypatch.setattr(api, "_get_note_sheet_or_404", denied)
    monkeypatch.setattr(api, "_get_sheet_page_snapshot", lambda *a, **k: pytest.fail("unauthorized cache read"))
    monkeypatch.setattr(api, "_get_cached_sheet_document_json", lambda *a, **k: pytest.fail("unauthorized JSON read"))
    assert client.get("/sheets/17").status_code == 403
    assert client.get("/sheets/17", params={"page": 0}).status_code == 422
    assert client.get("/sheets/17", params={"page_size": 1001}).status_code == 422


@pytest.mark.parametrize("value, expected_version, snapshot_count", [("new", 2, 0), ("old", 1, 1)])
def test_http_cell_write_invalidates_only_changed_sheet_in_same_transaction(
    boundary, monkeypatch, value, expected_version, snapshot_count,
):
    client, session, document, access, calls = boundary
    _store(session, document, _payload(document, access))
    monkeypatch.setattr(api, "_normalize_attendance_dual_clockin_refund_formulas", lambda value: (value, 0))
    monkeypatch.setattr(api, "_is_registration_sheet", lambda document: False)
    monkeypatch.setattr(api, "_is_attendance_questionnaire_data_sheet", lambda document: False)
    real_invalidate = api._invalidate_sheet_page_snapshots

    def invalidate(got_session, got_document):
        calls.append(("invalidate", got_document.version))
        assert got_session is session
        assert got_document in session.dirty
        real_invalidate(got_session, got_document)

    monkeypatch.setattr(api, "_invalidate_sheet_page_snapshots", invalidate)
    response = client.patch("/sheets/17/cells", json={
        "base_version": 1, "operations": [{"row_index": 0, "column_index": 0, "value": value}],
    })
    assert response.status_code == 200, response.text
    assert response.json()["version"] == expected_version
    assert len(session.exec(select(SheetPageSnapshot)).all()) == snapshot_count
    assert any(call[0] == "invalidate" for call in calls) is (value == "new")
    assert any(call[0] == "broadcast" for call in calls) is (value == "new")


def test_http_failed_version_check_preserves_snapshot_and_document(boundary):
    client, session, document, access, calls = boundary
    _store(session, document, _payload(document, access))
    response = client.patch("/sheets/17/cells", json={
        "base_version": 9, "operations": [{"row_index": 0, "column_index": 0, "value": "new"}],
    })
    assert response.status_code == 409
    assert document.version == 1 and document.document_json["rows"] == [["old"]]
    assert len(session.exec(select(SheetPageSnapshot)).all()) == 1
    assert [call[0] for call in calls] == ["authorize"]
