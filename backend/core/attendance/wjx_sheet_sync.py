"""Synchronize questionnaire projections through their existing storage owners.

Independent sheets remain in the attendance engine; this module never creates a
CodeYun copy. Independent writes retain the provider's version check and five
conflict retries. Entry status synchronization commits the supplied CodeYun
Session only when rows change, as the legacy API did. These two stores do not
form a shared transaction. No engine, cache or background worker is created on
import; external attendance storage is loaded only for an explicit operation.
"""
from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any
from fastapi import HTTPException
from sqlmodel import Session, select
from backend.models import AttendanceWjxDataEntry

from .wjx_sheet_document import (
    ATTENDANCE_WJX_DATA_COLUMNS,
    _apply_attendance_wjx_sheet_course_links,
    _entry_to_attendance_wjx_sheet_values,
    _extract_feedback_course_link_map_from_sheet,
    _extract_feedback_course_owner_map_from_sheet,
    _find_attendance_wjx_sheet_row_index,
    _get_attendance_wjx_sheet_cell,
    _get_attendance_wjx_sheet_insert_index,
    _normalize_attendance_wjx_sheet_cell,
    _normalize_attendance_wjx_sheet_document,
    _parse_attendance_wjx_sheet_seq,
    _set_attendance_wjx_sheet_cell,
    _shift_attendance_wjx_sheet_cell_meta_rows_for_insert,
    _sync_attendance_wjx_sheet_course_info_for_row,
    _upsert_attendance_wjx_sheet_values,
)


FIXED_WJX_TEMPLATE_ACTIVITY_ID = "264266843"


LOCAL_FEEDBACK_ACTIVITY_ID = "codeyun-attendance-feedback"


ATTENDANCE_WJX_DATA_WORKBOOK_ID = 2


ATTENDANCE_WJX_DATA_SHEET_ID = 5


FEEDBACK_COURSE_SOURCE_SHEET_ID = 4


def _independent_attendance_wjx_sheet_ref() -> SimpleNamespace:
    return SimpleNamespace(
        sheet_id=ATTENDANCE_WJX_DATA_SHEET_ID,
        workbook_id=ATTENDANCE_WJX_DATA_WORKBOOK_ID,
    )


def is_independent_attendance_wjx_sheet_reference(
    sheet_id: int,
    workbook_id: int | None = None,
) -> bool:
    """Return whether a CodeYun shell reference targets questionnaire data."""
    return (
        int(sheet_id) == ATTENDANCE_WJX_DATA_SHEET_ID
        and (
            workbook_id is None
            or int(workbook_id) == ATTENDANCE_WJX_DATA_WORKBOOK_ID
        )
    )


def _load_independent_attendance_sheet(
    sheet_id: int,
    *,
    workbook_id: int | None = None,
) -> SimpleNamespace:
    """Load one worksheet from the attendance-owned sole database."""
    from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable

    ensure_attendance_engine_importable()
    from xlsln.kq5034.engine.client import AttendanceStorageError, LocalAttendanceSheetClient

    try:
        payload = LocalAttendanceSheetClient().get_document(SimpleNamespace(
            sheet_id=int(sheet_id),
            workbook_id=workbook_id,
        ))
    except AttendanceStorageError as exc:
        raise HTTPException(status_code=503, detail=f"独立考勤工作表不可用：{exc}") from exc
    return SimpleNamespace(
        numeric_id=int(payload.get("id") or sheet_id),
        document_json=dict(payload.get("document_json") or {}),
        version=max(int(payload.get("version") or 1), 1),
        updated_at=float(payload.get("updated_at") or 0.0),
    )


def _load_independent_attendance_wjx_sheet() -> SimpleNamespace:
    return _load_independent_attendance_sheet(
        ATTENDANCE_WJX_DATA_SHEET_ID,
        workbook_id=ATTENDANCE_WJX_DATA_WORKBOOK_ID,
    )


def _mutate_independent_attendance_wjx_sheet(mutator) -> SimpleNamespace:
    """Optimistically mutate sheet 5 without creating a CodeYun-side copy."""
    from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable

    ensure_attendance_engine_importable()
    from xlsln.kq5034.engine.client import (
        AttendanceVersionConflict,
        LocalAttendanceSheetClient,
    )

    client = LocalAttendanceSheetClient()
    sheet_ref = _independent_attendance_wjx_sheet_ref()
    for _attempt in range(5):
        current = _load_independent_attendance_wjx_sheet()
        next_document, changed = mutator(dict(current.document_json or {}))
        if not changed:
            return current
        try:
            payload = client.replace_document(
                sheet_ref,
                next_document,
                expected_version=current.version,
            )
        except AttendanceVersionConflict:
            continue
        return SimpleNamespace(
            numeric_id=int(payload.get("id") or ATTENDANCE_WJX_DATA_SHEET_ID),
            document_json=dict(payload.get("document_json") or {}),
            version=max(int(payload.get("version") or 1), 1),
            updated_at=float(payload.get("updated_at") or 0.0),
        )
    raise HTTPException(status_code=409, detail="问卷数据刚被其他操作更新，请重试")


def reconcile_independent_attendance_wjx_course_fields() -> SimpleNamespace:
    """Align questionnaire course links and owners with the current course sheet.

    Questionnaire course metadata is derived from workbook 2 / sheet 4. Keep
    the reconciliation in the attendance provider so every consumer updates the
    attendance-owned document instead of reviving the retired CodeYun copy.
    Courses no longer present in the current source sheet retain their stored
    historical owner.
    """
    source_sheet = _load_independent_attendance_sheet(
        FEEDBACK_COURSE_SOURCE_SHEET_ID,
        workbook_id=ATTENDANCE_WJX_DATA_WORKBOOK_ID,
    )
    source_document = dict(source_sheet.document_json or {})
    course_link_map = _extract_feedback_course_link_map_from_sheet(source_document)
    course_owner_map = _extract_feedback_course_owner_map_from_sheet(source_document)

    def reconcile(document_json: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        current_document = dict(document_json or {})
        next_document, _changed = _apply_attendance_wjx_sheet_course_links(
            current_document,
            course_link_map,
            course_owner_map,
        )
        next_document = _normalize_attendance_wjx_sheet_document(next_document)
        return next_document, next_document != current_document

    return _mutate_independent_attendance_wjx_sheet(reconcile)


def update_independent_attendance_wjx_status(*, seq: int, process_status: str) -> SimpleNamespace:
    """Record a questionnaire resolution by sequence, preserving all row projections."""
    def update(document_json: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        document = _normalize_attendance_wjx_sheet_document(document_json)
        if _find_attendance_wjx_sheet_row_index(document, int(seq)) is None:
            raise HTTPException(status_code=404, detail=f"问卷数据不存在：{seq}")
        next_document, _inserted, changed = _upsert_attendance_wjx_sheet_values(
            document, {"序号": int(seq), "处理状态": process_status.strip()},
            preserve_process_status=False,
        )
        return next_document, changed

    return _mutate_independent_attendance_wjx_sheet(update)


def correct_independent_attendance_wjx_course(
    *,
    seq: int,
    course_name: str,
) -> SimpleNamespace:
    """Correct one questionnaire course and rebuild all derived course fields."""
    normalized_course_name = _normalize_attendance_wjx_sheet_cell(course_name)
    course_link_map, course_owner_map = _get_feedback_course_maps_from_summary_sheet(None)
    if normalized_course_name not in (course_link_map or {}):
        raise HTTPException(status_code=400, detail=f"当前课程清单不存在：{normalized_course_name}")

    def correct(document_json: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        current_document = dict(document_json or {})
        next_document = _normalize_attendance_wjx_sheet_document(current_document)
        row_index = _find_attendance_wjx_sheet_row_index(next_document, int(seq))
        if row_index is None:
            raise HTTPException(status_code=404, detail=f"问卷数据不存在：{seq}")
        columns = list(next_document["columns"])
        row = next_document["rows"][row_index]
        _set_attendance_wjx_sheet_cell(row, columns, "课程", normalized_course_name)
        _sync_attendance_wjx_sheet_course_info_for_row(
            next_document,
            row_index=row_index,
            row=row,
            columns=columns,
            course_link_map=course_link_map,
            course_owner_map=course_owner_map,
        )
        next_document = _normalize_attendance_wjx_sheet_document(next_document)
        return next_document, next_document != current_document

    return _mutate_independent_attendance_wjx_sheet(correct)


def _sync_attendance_wjx_sheet_rows_from_entries(
    session: Session,
    document_json: dict[str, Any],
) -> tuple[dict[str, Any], bool]:
    """Project supported questionnaire entries into rows, preserving manual status.

    Returns a document and change flag; does not persist the sheet or commit the
    supplied session. Course fields are read from the attendance-owned summary.
    """
    activity_ids = [FIXED_WJX_TEMPLATE_ACTIVITY_ID, LOCAL_FEEDBACK_ACTIVITY_ID]
    entries = session.exec(
        select(AttendanceWjxDataEntry)
        .where(AttendanceWjxDataEntry.activity_id.in_(activity_ids))
        .order_by(AttendanceWjxDataEntry.seq.asc(), AttendanceWjxDataEntry.id.asc())
    ).all()
    if not entries:
        return _normalize_attendance_wjx_sheet_document(document_json), False

    next_document = _normalize_attendance_wjx_sheet_document(document_json)
    columns = list(next_document["columns"])
    rows = [list(row) for row in next_document["rows"]]
    row_index_by_seq: dict[int, int] = {}
    for row_index, row in enumerate(rows):
        seq = _parse_attendance_wjx_sheet_seq(_get_attendance_wjx_sheet_cell(row, columns, "序号"))
        if seq is not None:
            row_index_by_seq.setdefault(seq, row_index)

    course_link_map, course_owner_map = _get_feedback_course_maps_from_summary_sheet(session)
    changed = False
    for entry in entries:
        seq = _parse_attendance_wjx_sheet_seq(entry.seq)
        if seq is None:
            continue
        values = _entry_to_attendance_wjx_sheet_values(entry)
        row_index = row_index_by_seq.get(seq)
        inserted = row_index is None
        if inserted:
            row = [""] * len(columns)
            row_index = _get_attendance_wjx_sheet_insert_index(rows, columns, seq)
            rows.insert(row_index, row)
            row_index_by_seq = {
                current_seq: (current_index + 1 if current_index >= row_index else current_index)
                for current_seq, current_index in row_index_by_seq.items()
            }
            row_index_by_seq[seq] = row_index
            _shift_attendance_wjx_sheet_cell_meta_rows_for_insert(
                next_document,
                insert_index=row_index,
                amount=1,
            )
        else:
            row = list(rows[row_index])

        original_row = list(row)
        existing_process_status = _get_attendance_wjx_sheet_cell(row, columns, "处理状态")
        for header in ATTENDANCE_WJX_DATA_COLUMNS:
            if header == "处理状态" and existing_process_status:
                continue
            if header in values:
                _set_attendance_wjx_sheet_cell(row, columns, header, values.get(header))

        rows[row_index] = row
        next_document["rows"] = rows
        course_info_changed = _sync_attendance_wjx_sheet_course_info_for_row(
            next_document,
            row_index=row_index,
            row=row,
            columns=columns,
            course_link_map=course_link_map,
            course_owner_map=course_owner_map,
        )
        changed = changed or inserted or row != original_row or course_info_changed
    return next_document, changed


def _sync_attendance_wjx_entries_from_sheet_document(
    session: Session,
    document_json: dict[str, Any],
) -> int:
    """Copy sheet statuses to matching supported entry records and commit changes.

    Both legacy activity sources are matched by sequence. Failures propagate;
    the supplied Session's owner remains responsible for rollback.
    """
    document = _normalize_attendance_wjx_sheet_document(document_json)
    columns = list(document["columns"])
    updated_count = 0
    now = time.time()
    for row in document["rows"]:
        seq = _parse_attendance_wjx_sheet_seq(_get_attendance_wjx_sheet_cell(row, columns, "序号"))
        if seq is None:
            continue

        process_status = _get_attendance_wjx_sheet_cell(row, columns, "处理状态")
        entries = session.exec(
            select(AttendanceWjxDataEntry)
            .where(AttendanceWjxDataEntry.activity_id.in_([FIXED_WJX_TEMPLATE_ACTIVITY_ID, LOCAL_FEEDBACK_ACTIVITY_ID]))
            .where(AttendanceWjxDataEntry.seq == seq)
        ).all()
        for entry in entries:
            if entry.process_status == process_status and entry.process_note == process_status:
                continue
            entry.process_status = process_status
            entry.process_note = process_status
            entry.updated_at = now
            session.add(entry)
            updated_count += 1
    if updated_count:
        session.commit()
    return updated_count


def _get_feedback_course_maps_from_summary_sheet(
    session: Session,
) -> tuple[dict[str, str] | None, dict[str, str] | None]:
    source_sheet = _load_independent_attendance_sheet(
        FEEDBACK_COURSE_SOURCE_SHEET_ID,
        workbook_id=ATTENDANCE_WJX_DATA_WORKBOOK_ID,
    )
    document_json = dict(source_sheet.document_json or {})
    return (
        _extract_feedback_course_link_map_from_sheet(document_json),
        _extract_feedback_course_owner_map_from_sheet(document_json),
    )


def _sync_attendance_wjx_sheet_course_links(
    session: Session,
    document_json: dict[str, Any],
) -> tuple[dict[str, Any], bool]:
    """Refresh derived course links and owners without writing the source sheet."""
    course_link_map, course_owner_map = _get_feedback_course_maps_from_summary_sheet(session)
    return _apply_attendance_wjx_sheet_course_links(
        document_json,
        course_link_map,
        course_owner_map,
    )


# Public application operations share the original callable for compatibility.
sync_attendance_wjx_sheet_rows_from_entries = _sync_attendance_wjx_sheet_rows_from_entries
sync_attendance_wjx_entries_from_sheet_document = _sync_attendance_wjx_entries_from_sheet_document
sync_attendance_wjx_sheet_course_links = _sync_attendance_wjx_sheet_course_links
