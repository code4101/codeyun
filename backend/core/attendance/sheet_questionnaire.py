"""Refresh questionnaire sheet projections and own their signature cache.

The cache avoids redundant refreshes within a process; its lock is not a transaction
or a single-flight guarantee. Questionnaire records remain owned by attendance storage."""
from __future__ import annotations

import threading
import time
from backend.core.notes.sheet_access import (
    ATTENDANCE_WJX_DATA_OWNER_KEY,
    ATTENDANCE_WJX_DATA_OWNER_TYPE,
    ATTENDANCE_WJX_DATA_SHEET_KEY,
)
from backend.core.notes.sheet_events import _broadcast_sheet_resource_update
from backend.models import SheetDocument
from copy import deepcopy
from sqlmodel import (
    Session,
    func,
    select,
)
from typing import Any


def _is_attendance_questionnaire_data_sheet(document: SheetDocument) -> bool:
    return (
        document.owner_type == ATTENDANCE_WJX_DATA_OWNER_TYPE
        and document.owner_key == ATTENDANCE_WJX_DATA_OWNER_KEY
        and document.sheet_key == ATTENDANCE_WJX_DATA_SHEET_KEY
    )


def _sync_attendance_questionnaire_course_links(
    session: Session,
    document_json: dict[str, Any],
) -> tuple[dict[str, Any], bool]:
    from backend.core.attendance.wjx_sheet_sync import sync_attendance_wjx_sheet_course_links as _sync_attendance_wjx_sheet_course_links

    return _sync_attendance_wjx_sheet_course_links(session, document_json)


def _sync_attendance_questionnaire_entry_statuses(
    session: Session,
    document_json: dict[str, Any],
) -> int:
    from backend.core.attendance.wjx_sheet_sync import sync_attendance_wjx_entries_from_sheet_document as _sync_attendance_wjx_entries_from_sheet_document

    return _sync_attendance_wjx_entries_from_sheet_document(session, document_json)


_attendance_questionnaire_sync_cache_lock = threading.Lock()


_attendance_questionnaire_sync_cache: dict[str, tuple[Any, ...]] = {}


def _get_attendance_questionnaire_sync_signature(
    session: Session,
    document: SheetDocument,
) -> tuple[Any, ...] | None:
    if not _is_attendance_questionnaire_data_sheet(document):
        return None

    from backend.core.attendance.wjx_sheet_sync import (
        FEEDBACK_COURSE_SOURCE_SHEET_ID,
        FIXED_WJX_TEMPLATE_ACTIVITY_ID,
        LOCAL_FEEDBACK_ACTIVITY_ID,
    )
    from backend.models import AttendanceWjxDataEntry

    activity_ids = [FIXED_WJX_TEMPLATE_ACTIVITY_ID, LOCAL_FEEDBACK_ACTIVITY_ID]
    entry_stats = session.exec(
        select(
            func.count(AttendanceWjxDataEntry.id),
            func.max(AttendanceWjxDataEntry.updated_at),
            func.max(AttendanceWjxDataEntry.synced_at),
        ).where(AttendanceWjxDataEntry.activity_id.in_(activity_ids))
    ).one()
    course_source_stats = session.exec(
        select(SheetDocument.version, SheetDocument.updated_at)
        .where(SheetDocument.numeric_id == FEEDBACK_COURSE_SOURCE_SHEET_ID)
    ).first()
    return (
        str(document.id),
        int(document.version or 0),
        float(document.updated_at or 0.0),
        int(entry_stats[0] or 0),
        float(entry_stats[1] or 0.0),
        float(entry_stats[2] or 0.0),
        int(course_source_stats[0] or 0) if course_source_stats else 0,
        float(course_source_stats[1] or 0.0) if course_source_stats else 0.0,
    )


def _sync_attendance_questionnaire_sheet_document_if_needed(
    session: Session,
    document: SheetDocument,
    *,
    sync_entry_statuses: bool = False,
) -> None:
    signature = _get_attendance_questionnaire_sync_signature(session, document)
    if signature is None:
        return

    cache_key = str(document.id)
    with _attendance_questionnaire_sync_cache_lock:
        if _attendance_questionnaire_sync_cache.get(cache_key) == signature:
            return

    _sync_attendance_questionnaire_sheet_document(
        session,
        document,
        sync_entry_statuses=sync_entry_statuses,
    )

    next_signature = _get_attendance_questionnaire_sync_signature(session, document)
    if next_signature is not None:
        with _attendance_questionnaire_sync_cache_lock:
            _attendance_questionnaire_sync_cache[cache_key] = next_signature


def _sync_attendance_questionnaire_sheet_document(
    session: Session,
    document: SheetDocument,
    *,
    sync_entry_statuses: bool = False,
) -> None:
    if not _is_attendance_questionnaire_data_sheet(document):
        return

    current_document = deepcopy(dict(document.document_json or {}))
    from backend.core.attendance.wjx_sheet_sync import sync_attendance_wjx_sheet_rows_from_entries as _sync_attendance_wjx_sheet_rows_from_entries

    next_document, rows_changed = _sync_attendance_wjx_sheet_rows_from_entries(
        session,
        deepcopy(current_document),
    )
    next_document, links_changed = _sync_attendance_questionnaire_course_links(
        session,
        deepcopy(next_document),
    )
    changed = rows_changed or links_changed
    if changed and next_document != current_document:
        document.document_json = next_document
        document.version = max(int(document.version or 1), 1) + 1
        document.updated_at = time.time()
        session.add(document)
        session.commit()
        session.refresh(document)
        _broadcast_sheet_resource_update(document)
        next_document = dict(document.document_json or {})

    if sync_entry_statuses:
        _sync_attendance_questionnaire_entry_statuses(session, next_document)
