"""Real sheet applications and Local Job dispatch, using only temporary data."""
from copy import deepcopy
from types import SimpleNamespace
import threading

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine, select

from backend.core.attendance import clockin_detection as clockin, sheet_job_state as state
from backend.core.jobs import local_handlers
from backend.core.jobs.local_runtime import LocalJobCancelledError
from backend.core.notes import sheet_read, sheet_page_cache
from backend.models import SheetDocument, SheetPageSnapshot, WorkbookDocument, WorkbookSheetLink, ResourceAccessGrant, User


@pytest.fixture
def database():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    for model in (User, SheetDocument, SheetPageSnapshot, WorkbookDocument, WorkbookSheetLink, ResourceAccessGrant):
        model.__table__.create(engine)
    try:
        yield engine
    finally:
        engine.dispose()


def make_sheet(key="clockin", **kwargs):
    document = {
        "columns": ["name", "url"], "column_ids": ["name", "url"],
        "rows": [["合成课程打卡", "https://synthetic.invalid/old"]], "row_ids": ["one"],
        "defined_names": [{"name": "打卡根目录", "formula": '= "https://synthetic.invalid/root"'}],
    }
    return SheetDocument(id=key, numeric_id=9101, scope="notes", owner_type="user", owner_key="7",
                         owner_user_id=7, title="合成测试", sheet_key="data", version=1,
                         document_json=kwargs.pop("document_json", document), **kwargs)


@pytest.fixture
def runtime(database, tmp_path, monkeypatch):
    monkeypatch.setattr(clockin, "engine", database)
    monkeypatch.setattr(state, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(state, "_CLOCKIN_LINK_DETECTION_RUNS", {})
    monkeypatch.setattr(state, "_CLOCKIN_LINK_DETECTION_ACTIVE_BY_SHEET", {})
    monkeypatch.setattr(clockin, "_bind_independent_attendance_document", lambda *a, **kw: None)
    monkeypatch.setattr(clockin, "_broadcast_sheet_resource_update", lambda *a, **kw: None)
    calls = []
    outcome = {"value": "https://synthetic.invalid/new", "cancel": False, "error": None}
    active = [""]
    def detect(*args, **kwargs):
        calls.append(kwargs)
        if outcome["cancel"]:
            state.request_cancel_clockin_link_detection_run(active[0])
        if outcome["error"]:
            raise outcome["error"]
        return {"results": [{"target": "合成课程", "url": outcome["value"]}]}
    monkeypatch.setattr(clockin, "_detect_clockin_links_with_attendance_browser", detect)
    watchers = []
    class Watcher:
        def __init__(self, **kwargs): self.joined = False; watchers.append(self)
        def start(self): pass
        def join(self, **kwargs): self.joined = True
    monkeypatch.setattr(threading, "Thread", Watcher)
    with Session(database) as session:
        session.add(make_sheet()); session.commit()
    beats = []
    context = SimpleNamespace(heartbeat=lambda **kw: beats.append(kw), raise_if_cancelled=lambda: None)
    def run(run_id, *, cancel=False):
        active[0] = run_id
        state._CLOCKIN_LINK_DETECTION_RUNS[run_id] = dict(run_id=run_id, sheet_id=9101, status="pending")
        state.update_clockin_link_detection_run(run_id, status="pending")
        if cancel: state.request_cancel_clockin_link_detection_run(run_id)
        return local_handlers.run_attendance_clockin_link_detection(context, {
            "run_id": run_id, "sheet_id": 9101, "current_user_snapshot": {"id": 7, "username": "synthetic"},
            "provider_id": "synthetic", "model": "synthetic-model",
        })
    def saved():
        with Session(database) as session:
            doc = session.get(SheetDocument, "clockin")
            return deepcopy(doc.document_json), doc.version
    return SimpleNamespace(run=run, saved=saved, outcome=outcome, calls=calls, watchers=watchers, beats=beats)


def test_real_dispatch_success_failure_preserves_success_and_recovers(runtime):
    result = runtime.run("success1")
    assert result["status"] == "completed" and result["updated_count"] == 1
    first, version = runtime.saved()
    assert first["rows"][0][1] == "https://synthetic.invalid/new" and version == 2
    runtime.outcome["error"] = RuntimeError("synthetic browser unavailable")
    with pytest.raises(RuntimeError, match="synthetic browser unavailable"):
        runtime.run("failed")
    assert runtime.saved() == (first, version)
    assert state.get_clockin_link_detection_run_snapshot("success1")["status"] == "completed"
    assert state.get_clockin_link_detection_run_snapshot("failed")["status"] == "failed"
    runtime.outcome.update(error=None, value="https://synthetic.invalid/recovered")
    assert runtime.run("recovered")["status"] == "completed"
    assert runtime.saved()[0]["rows"][0][1] == "https://synthetic.invalid/recovered"
    assert runtime.saved()[1] == 3
    assert all(w.joined for w in runtime.watchers) and len(runtime.beats) == 3
    assert runtime.calls[0]["targets"] == ["合成课程"]
    assert runtime.calls[0]["provider_id"] == "synthetic"


@pytest.mark.parametrize("during_detection", [False, True])
def test_dispatch_cancellation_preserves_sheet(runtime, during_detection):
    before = runtime.saved()
    runtime.outcome["cancel"] = during_detection
    with pytest.raises(LocalJobCancelledError):
        runtime.run("cancelled", cancel=not during_detection)
    assert runtime.saved() == before
    assert len(runtime.calls) == int(during_detection)
    assert state.get_clockin_link_detection_run_snapshot("cancelled")["status"] == "cancelled"
    assert all(w.joined for w in runtime.watchers)


def test_backfill_builds_real_snapshot_and_skips_existing(database):
    rows = [[f"row-{i}", i] for i in range(4)]
    data = {"columns": ["label", "value"], "column_ids": ["label", "value"],
            "rows": rows, "row_ids": [f"r{i}" for i in range(4)],
            "view_settings": {"pagination": {"enabled": True, "page_size": 2}}}
    with Session(database) as session:
        doc = make_sheet("page", document_json=data)
        session.add(doc); session.commit()
        result = sheet_read.backfill_default_sheet_page_snapshots(session, sheet_ids=[9101])
        assert result["created"] == 1
        snapshots = session.exec(select(SheetPageSnapshot)).all()
        assert len(snapshots) == 1
        snapshot = snapshots[0]
        assert snapshot.document_json["rows"] == rows[:2]
        assert snapshot.pagination_json["total_rows"] == 4
        assert snapshot.pagination_json["loaded_row_count"] == 2
        assert sheet_read.backfill_default_sheet_page_snapshots(session, sheet_ids=[9101])["created"] == 0
        assert sheet_read.backfill_default_sheet_page_snapshots(session, sheet_ids=[9101], include_existing=True)["refreshed"] == 1
        assert len(session.exec(select(SheetPageSnapshot)).all()) == 1
        assert session.get(SheetDocument, "page").document_json == data


def test_backfill_failed_projection_leaves_previous_snapshot_and_can_retry(database, monkeypatch):
    data = {"columns": ["value"], "column_ids": ["value"], "rows": [[1], [2]], "row_ids": ["r1", "r2"],
            "view_settings": {"pagination": {"enabled": True, "page_size": 1}}}
    with Session(database) as session:
        session.add(make_sheet("page", document_json=data)); session.commit()
        sheet_read.backfill_default_sheet_page_snapshots(session, sheet_ids=[9101])
        snapshot = session.exec(select(SheetPageSnapshot)).one()
        original = deepcopy(snapshot.document_json)
        build = sheet_read._build_note_sheet_detail_payload
        def fail(*a, **kw): raise RuntimeError("synthetic projection failure")
        monkeypatch.setattr(sheet_read, "_build_note_sheet_detail_payload", fail)
        # The original prewarmer suppresses projection errors. Its counters are
        # attempted refreshes, so persistence is verified independently here.
        sheet_read.backfill_default_sheet_page_snapshots(session, sheet_ids=[9101], include_existing=True)
        session.refresh(snapshot)
        assert snapshot.document_json == original
        monkeypatch.setattr(sheet_read, "_build_note_sheet_detail_payload", build)
        result = sheet_read.backfill_default_sheet_page_snapshots(session, sheet_ids=[9101], include_existing=True)
        assert result["refreshed"] == 1
        assert len(session.exec(select(SheetPageSnapshot)).all()) == 1
