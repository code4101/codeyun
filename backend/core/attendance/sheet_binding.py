"""Bind CodeYun sheet shells to the independent attendance storage owner."""
from __future__ import annotations

from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable
from backend.core.notes.sheet_events import _broadcast_sheet_resource_update
from backend.db import engine
from backend.models import SheetDocument
from fastapi import HTTPException
from sqlalchemy.orm import attributes
from typing import Any


def _bind_independent_attendance_document(
    document: SheetDocument,
    *,
    sheet_id: int,
    workbook_id: int | None = None,
) -> dict[str, Any] | None:
    """Bind the one attendance-owned document after CodeYun access checks.

    CodeYun owns the page, access policy and API shell. Attendance sheet data
    itself lives only in ``attendance.sqlite3``; the legacy CodeYun copy must
    never be served or mutated as a fallback once that database owns a sheet.
    """
    from types import SimpleNamespace

    from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable

    ensure_attendance_engine_importable()
    from xlsln.kq5034.engine.client import AttendanceStorageError, LocalAttendanceSheetClient

    try:
        from backend.core.attendance.wjx_sheet_sync import (
            is_independent_attendance_wjx_sheet_reference,
            reconcile_independent_attendance_wjx_course_fields,
        )

        if is_independent_attendance_wjx_sheet_reference(sheet_id, workbook_id):
            reconcile_independent_attendance_wjx_course_fields()
        payload = LocalAttendanceSheetClient().get_document(
            SimpleNamespace(sheet_id=sheet_id, workbook_id=workbook_id)
        )
    except AttendanceStorageError:
        return None

    attributes.set_committed_value(document, "title", payload["title"])
    attributes.set_committed_value(document, "engine", payload["engine"])
    attributes.set_committed_value(document, "version", payload["version"])
    attributes.set_committed_value(document, "updated_at", payload["updated_at"])
    attributes.set_committed_value(document, "document_json", payload["document_json"])
    document._attendance_source = payload
    return payload


def _replace_independent_attendance_summary_document(
    document: SheetDocument,
    source: dict[str, Any],
    next_document: dict[str, Any],
    *,
    sheet_id: int,
    workbook_id: int | None,
) -> dict[str, Any]:
    """Persist a summary mutation to the attendance-owned source of truth."""
    from types import SimpleNamespace

    from xlsln.kq5034.engine.client import (
        AttendanceStorageError,
        AttendanceVersionConflict,
        LocalAttendanceSheetClient,
    )

    try:
        result = LocalAttendanceSheetClient().replace_document(
            SimpleNamespace(sheet_id=sheet_id, workbook_id=workbook_id),
            next_document,
            expected_version=max(int(source.get("version") or 1), 1),
        )
    except AttendanceVersionConflict as exc:
        raise HTTPException(status_code=409, detail="工作表数据已更新，请刷新后重试") from exc
    except AttendanceStorageError as exc:
        raise HTTPException(status_code=503, detail=f"独立考勤工作表不可用：{exc}") from exc

    # ``replace_document`` intentionally returns only the mutable document
    # fields. Keep immutable display metadata from the authoritative read
    # payload instead of assuming the write response repeats it.
    authoritative_result = {
        **source,
        **result,
        "title": result.get("title") or source.get("title") or document.title,
        "engine": result.get("engine") or source.get("engine") or document.engine,
    }
    attributes.set_committed_value(document, "title", authoritative_result["title"])
    attributes.set_committed_value(document, "engine", authoritative_result["engine"])
    attributes.set_committed_value(document, "version", int(authoritative_result["version"]))
    attributes.set_committed_value(document, "updated_at", float(authoritative_result["updated_at"]))
    attributes.set_committed_value(document, "document_json", authoritative_result["document_json"])
    _broadcast_sheet_resource_update(document)
    return authoritative_result
