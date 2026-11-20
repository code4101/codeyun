"""Questionnaire synchronization uses synthetic documents and isolated storage."""
from __future__ import annotations

import ast
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
from types import ModuleType

import pytest
from fastapi import HTTPException
from sqlmodel import Session, create_engine, select

from backend.core.attendance import wjx_sheet_document as document
from backend.core.attendance import wjx_sheet_sync as sync
from backend.models import AttendanceWjxDataEntry


def sheet(*rows):
    columns = list(document.ATTENDANCE_WJX_DATA_COLUMNS)
    return {"columns": columns, "rows": [
        [values.get(column, "") for column in columns] for values in rows
    ]}


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    AttendanceWjxDataEntry.__table__.create(engine)
    with Session(engine) as current:
        yield current
    engine.dispose()


@pytest.fixture
def provider(monkeypatch):
    from backend.core.attendance import independent_engine_adapter

    class Conflict(Exception):
        pass

    class StorageError(Exception):
        pass

    state = {"document": sheet({"序号": 7, "处理状态": "原状态"}),
             "version": 3, "writes": [], "loads": [], "conflicts": 0,
             "load_error": None, "write_error": None}

    class Client:
        def get_document(self, ref):
            state["loads"].append((ref.sheet_id, ref.workbook_id))
            if state["load_error"]:
                raise state["load_error"]
            return {"id": ref.sheet_id, "version": state["version"],
                    "document_json": deepcopy(state["document"]), "updated_at": 1}

        def replace_document(self, ref, new_document, *, expected_version):
            state["writes"].append((ref.sheet_id, expected_version))
            if state["write_error"]:
                raise state["write_error"]
            if state["conflicts"]:
                state["conflicts"] -= 1
                state["version"] += 1
                raise Conflict("synthetic version conflict")
            assert expected_version == state["version"]
            state["version"] += 1
            state["document"] = deepcopy(new_document)
            return {"id": ref.sheet_id, "version": state["version"],
                    "document_json": deepcopy(new_document), "updated_at": 2}

    module = ModuleType("xlsln.kq5034.engine.client")
    module.LocalAttendanceSheetClient = Client
    module.AttendanceVersionConflict = Conflict
    module.AttendanceStorageError = StorageError
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(independent_engine_adapter, "ensure_attendance_engine_importable", lambda: None)
    state["StorageError"] = StorageError
    return state


@pytest.mark.parametrize("sheet_id,workbook_id,expected", [
    (5, None, True), (5, 2, True), (5, 3, False), (4, 2, False),
])
def test_sheet_identity(sheet_id, workbook_id, expected):
    assert sync.is_independent_attendance_wjx_sheet_reference(sheet_id, workbook_id) is expected


def test_independent_update_reloads_version_after_conflict_and_keeps_neighbor(provider):
    provider["document"] = sheet({"序号": 8, "处理状态": "邻行"}, {"序号": 7})
    provider["conflicts"] = 2
    result = sync.update_independent_attendance_wjx_status(seq=7, process_status="  已核验  ")
    assert result.version == 6
    assert provider["writes"] == [(5, 3), (5, 4), (5, 5)]
    assert provider["loads"] == [(5, 2)] * 3
    rows = result.document_json["rows"]
    columns = result.document_json["columns"]
    assert document._get_attendance_wjx_sheet_cell(rows[0], columns, "处理状态") == "邻行"
    assert document._get_attendance_wjx_sheet_cell(rows[1], columns, "处理状态") == "已核验"


def test_conflict_limit_preserves_document_and_next_operation_recovers(provider):
    before = deepcopy(provider["document"])
    provider["conflicts"] = 5
    with pytest.raises(HTTPException) as caught:
        sync.update_independent_attendance_wjx_status(seq=7, process_status="新状态")
    assert caught.value.status_code == 409
    assert len(provider["writes"]) == 5
    assert provider["document"] == before
    result = sync.update_independent_attendance_wjx_status(seq=7, process_status="恢复")
    assert result.version == 9


def test_unchanged_mutation_never_writes_and_missing_sequence_is_404(provider):
    result = sync._mutate_independent_attendance_wjx_sheet(lambda current: (current, False))
    assert result.version == 3
    with pytest.raises(HTTPException) as caught:
        sync.update_independent_attendance_wjx_status(seq=900, process_status="不存在")
    assert caught.value.status_code == 404
    assert provider["writes"] == []


def test_storage_failure_retains_cause_and_later_load_recovers(provider):
    error = provider["StorageError"]("synthetic offline")
    provider["load_error"] = error
    with pytest.raises(HTTPException) as caught:
        sync._load_independent_attendance_sheet(5, workbook_id=2)
    assert caught.value.status_code == 503
    assert caught.value.__cause__ is error
    provider["load_error"] = None
    assert sync._load_independent_attendance_sheet(5, workbook_id=2).version == 3


def test_write_failure_does_not_hide_error_or_create_a_second_copy(provider):
    before = deepcopy(provider["document"])
    error = OSError("synthetic write failure")
    provider["write_error"] = error
    with pytest.raises(OSError) as caught:
        sync.update_independent_attendance_wjx_status(seq=7, process_status="新状态")
    assert caught.value is error
    assert provider["document"] == before
    provider["write_error"] = None
    assert sync.update_independent_attendance_wjx_status(seq=7, process_status="恢复").version == 4


def test_entries_to_rows_filters_activities_and_preserves_manual_status(session, monkeypatch):
    for activity_id, seq, name in [(sync.FIXED_WJX_TEMPLATE_ACTIVITY_ID, 7, "甲"),
                                  (sync.LOCAL_FEEDBACK_ACTIVITY_ID, 8, "乙"),
                                  ("unrelated", 9, "不属于问卷")]:
        session.add(AttendanceWjxDataEntry(activity_id=activity_id, seq=seq,
            student_name=name, course_name="合成课程", process_note="入库状态"))
    session.commit()
    monkeypatch.setattr(sync, "_get_feedback_course_maps_from_summary_sheet",
                        lambda supplied: ({"合成课程": "/workbook/900"}, {"合成课程": "负责人"}))
    source = sheet({"序号": 7, "处理状态": "人工完成"})
    before = deepcopy(source)
    result, changed = sync._sync_attendance_wjx_sheet_rows_from_entries(session, source)
    assert source == before
    assert changed
    columns = result["columns"]
    by_seq = {row[0]: row for row in result["rows"]}
    assert set(by_seq) == {"7", "8"}
    assert document._get_attendance_wjx_sheet_cell(by_seq["7"], columns, "处理状态") == "人工完成"
    assert document._get_attendance_wjx_sheet_cell(by_seq["8"], columns, "处理状态") == "入库状态"
    assert document._get_attendance_wjx_sheet_cell(by_seq["7"], columns, "考勤负责人") == "负责人"
    assert document._extract_inline_cell_link_url(by_seq["7"][columns.index("课程")]) == "/workbook/900"


def test_empty_entry_sync_does_not_load_independent_course_sheet(session, monkeypatch):
    monkeypatch.setattr(sync, "_get_feedback_course_maps_from_summary_sheet",
                        lambda *_: pytest.fail("empty sync must not load course data"))
    normalized, changed = sync._sync_attendance_wjx_sheet_rows_from_entries(session, {})
    assert normalized["rows"] == []
    assert changed is False


def test_sheet_status_sync_is_activity_scoped_and_idempotent(session, monkeypatch):
    for activity_id in (sync.FIXED_WJX_TEMPLATE_ACTIVITY_ID, sync.LOCAL_FEEDBACK_ACTIVITY_ID, "unrelated"):
        session.add(AttendanceWjxDataEntry(activity_id=activity_id, seq=7,
            process_note="旧状态", process_status="旧状态", updated_at=1))
    session.commit()
    source = sheet({"序号": 7, "处理状态": "已完成"}, {"序号": 999, "处理状态": "无记录"})
    assert sync._sync_attendance_wjx_entries_from_sheet_document(session, source) == 2
    for entry in session.exec(select(AttendanceWjxDataEntry)).all():
        expected = "旧状态" if entry.activity_id == "unrelated" else "已完成"
        assert entry.process_status == entry.process_note == expected
    monkeypatch.setattr(session, "commit", lambda: pytest.fail("unchanged sync must not commit"))
    assert sync._sync_attendance_wjx_entries_from_sheet_document(session, source) == 0


def test_status_commit_failure_uses_caller_rollback_and_recovers(session, monkeypatch):
    entry = AttendanceWjxDataEntry(activity_id=sync.LOCAL_FEEDBACK_ACTIVITY_ID, seq=7,
                                  process_status="已持久化", process_note="已持久化")
    session.add(entry)
    session.commit()
    original_commit = session.commit
    monkeypatch.setattr(session, "commit", lambda: (_ for _ in ()).throw(OSError("synthetic commit")))
    with pytest.raises(OSError, match="synthetic commit"):
        sync._sync_attendance_wjx_entries_from_sheet_document(session, sheet({"序号": 7, "处理状态": "新状态"}))
    session.rollback()
    assert session.exec(select(AttendanceWjxDataEntry)).one().process_status == "已持久化"
    monkeypatch.setattr(session, "commit", original_commit)
    assert sync._sync_attendance_wjx_entries_from_sheet_document(session, sheet({"序号": 7, "处理状态": "恢复"})) == 1


def test_legacy_exports_keep_all_document_and_sync_objects():
    from backend.api.routes.attendance import attendance
    count = 0
    for node in ast.parse(Path(attendance.__file__).read_text(encoding="utf8")).body:
        if isinstance(node, ast.ImportFrom) and node.module in {
            "backend.core.attendance.wjx_sheet_document", "backend.core.attendance.wjx_sheet_sync",
        }:
            owner = document if node.module.endswith("document") else sync
            for name in node.names:
                assert getattr(attendance, name.asname or name.name) is getattr(owner, name.name)
                count += 1
    assert count == 71


def test_fresh_import_does_not_load_api_engine_or_start_background_work():
    code = r'''
import importlib.abc, subprocess, threading, sys
class RejectRuntime(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'backend.api' or fullname.startswith(('backend.api.', 'xlsln.kq5034.engine')):
            raise AssertionError(fullname)
def reject(*a, **k): raise AssertionError('background start')
class RejectProcess(subprocess.Popen):
    def __init__(self, *args, **kwargs): reject()
sys.meta_path.insert(0, RejectRuntime())
threading.Thread.start = reject
subprocess.Popen = RejectProcess
import backend.core.attendance.wjx_sheet_document
import backend.core.attendance.wjx_sheet_sync
'''
    completed = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert completed.returncode == 0, completed.stdout + completed.stderr
