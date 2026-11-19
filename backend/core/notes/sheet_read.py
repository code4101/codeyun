"""Sheet read application and default page snapshot warming.

Normalization and attendance projection providers run before paging. SheetDocument
is authoritative; sheet_page_cache owns derived snapshots and its cache state."""
from __future__ import annotations

import contextlib
import time
from backend.core.attendance.sheet_normalization import (
    _apply_course_attendance_header_links_for_response,
    _normalize_attendance_dual_clockin_refund_formulas_persisted,
    _normalize_attendance_managed_refund_formulas_persisted,
    _normalize_registration_sheet_header_persisted,
)
from backend.core.attendance.sheet_questionnaire import _sync_attendance_questionnaire_sheet_document_if_needed
from backend.core.notes.sheet_access import (
    NoteSheetAccessCapabilities,
    NoteSheetResourceAccess,
    _active_sheet_condition,
    _get_workbooks_for_sheet,
    _record_note_sheet_timing,
)
from backend.core.notes.sheet_defined_names import _build_sheet_defined_names_context
from backend.core.notes.sheet_document import (
    DEFAULT_NOTE_SHEET_PAGE_SIZE,
    _extract_document_entity_rows,
    _extract_document_grid_rows,
    _get_document_entity_row_id,
    _new_sheet_column_id,
    _new_sheet_row_id,
    _normalize_document_json,
    _parse_cell_meta_key,
    extract_document_rows as _extract_document_rows,
    normalize_document_columns as _normalize_document_columns,
    normalize_document_data_start_row as _normalize_document_data_start_row,
)
from backend.core.notes.sheet_page_cache import (
    NoteSheetPaginationResponse,
    get_sheet_page_snapshot as _get_sheet_page_snapshot,
    is_sheet_page_snapshot_enabled as _is_sheet_page_snapshot_enabled,
    store_sheet_page_snapshot as _store_sheet_page_snapshot,
)
from backend.core.notes.sheet_serialization import (
    _get_sheet_workbook_context,
    _serialize_sheet_detail,
)
from backend.models import (
    SheetDocument,
    User,
    WorkbookDocument,
)
from math import ceil
from sqlalchemy.orm import attributes
from sqlmodel import (
    Session,
    func,
    select,
)
from typing import Any


MAX_NOTE_SHEET_PAGE_SIZE = 1000


def _normalize_page_size(value: int | None) -> int:
    numeric = int(value or DEFAULT_NOTE_SHEET_PAGE_SIZE)
    return min(max(numeric, 1), MAX_NOTE_SHEET_PAGE_SIZE)


def _normalize_sheet_identity_list(source: Any, *, count: int, prefix: str) -> tuple[list[str], bool]:
    raw_values = list(source) if isinstance(source, list) else []
    ids: list[str] = []
    seen: set[str] = set()
    changed = not isinstance(source, list) or len(raw_values) != count
    generator = _new_sheet_row_id if prefix == "row" else _new_sheet_column_id

    for index in range(count):
        candidate = str(raw_values[index]).strip() if index < len(raw_values) else ""
        if not candidate or candidate in seen:
            candidate = generator()
            changed = True
        seen.add(candidate)
        ids.append(candidate)
    return ids, changed


def _sheet_identity_list_is_complete(source: Any, *, count: int) -> bool:
    if not isinstance(source, list) or len(source) != count:
        return False
    seen: set[str] = set()
    for value in source:
        identity = str(value).strip()
        if not identity or identity in seen:
            return False
        seen.add(identity)
    return True


def _ensure_sheet_document_identity(document_json: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    normalized = _normalize_document_json(document_json)
    columns = _normalize_document_columns(normalized)
    rows = _extract_document_rows(normalized)
    row_ids, row_changed = _normalize_sheet_identity_list(normalized.get("row_ids"), count=len(rows), prefix="row")
    column_ids, column_changed = _normalize_sheet_identity_list(
        normalized.get("column_ids"),
        count=len(columns),
        prefix="column",
    )
    if not row_changed and not column_changed:
        return normalized, False
    return {
        **normalized,
        "row_ids": row_ids,
        "column_ids": column_ids,
    }, True


def _ensure_sheet_document_identity_persisted(session: Session, document: SheetDocument) -> dict[str, Any]:
    source_document = dict(document.document_json or {})
    if isinstance(source_document, dict):
        columns = _normalize_document_columns(source_document)
        rows = _extract_document_rows(source_document)
        if (
            _sheet_identity_list_is_complete(source_document.get("row_ids"), count=len(rows))
            and _sheet_identity_list_is_complete(source_document.get("column_ids"), count=len(columns))
        ):
            return source_document

    next_document, changed = _ensure_sheet_document_identity(source_document)
    if changed:
        document.document_json = next_document
        document.updated_at = time.time()
        session.add(document)
        session.commit()
        session.refresh(document)
        return dict(document.document_json or {})
    return next_document


def _get_document_pagination_settings(document_json: dict[str, Any]) -> tuple[bool, int]:
    normalized = _normalize_document_json(document_json)
    return _get_normalized_document_pagination_settings(normalized)


def _get_normalized_document_pagination_settings(normalized: dict[str, Any]) -> tuple[bool, int]:
    view_settings = normalized.get("view_settings")
    if not isinstance(view_settings, dict):
        return False, DEFAULT_NOTE_SHEET_PAGE_SIZE

    pagination = view_settings.get("pagination")
    if not isinstance(pagination, dict):
        return False, DEFAULT_NOTE_SHEET_PAGE_SIZE

    enabled = pagination.get("enabled") is True
    page_size = _normalize_page_size(pagination.get("page_size"))
    return enabled, page_size


def _build_paged_document(
    document_json: dict[str, Any],
    *,
    page: int,
    page_size: int,
    assume_normalized: bool = False,
) -> tuple[dict[str, Any], NoteSheetPaginationResponse]:
    normalized = document_json if assume_normalized else _normalize_document_json(document_json)
    all_rows = _extract_document_rows(normalized)
    safe_page_size = _normalize_page_size(page_size)
    actual_page_count = max(1, ceil(len(all_rows) / safe_page_size) if all_rows else 1)
    safe_page = min(max(int(page or 1), 1), actual_page_count)
    row_offset = min((safe_page - 1) * safe_page_size, len(all_rows))
    page_rows = all_rows[row_offset: row_offset + safe_page_size]
    page_document = _slice_paged_document_row_metadata(
        normalized,
        page_rows=page_rows,
        page_data_indexes=list(range(row_offset, row_offset + len(page_rows))),
    )
    grid_rows = _extract_document_grid_rows(normalized)
    if grid_rows:
        data_start_row = min(_normalize_document_data_start_row(normalized), len(grid_rows))
        page_document["grid_rows"] = [*grid_rows[:data_start_row], *page_rows]

    return (
        page_document,
        NoteSheetPaginationResponse(
            page=safe_page,
            page_size=safe_page_size,
            total_rows=len(all_rows),
            page_count=actual_page_count,
            row_offset=row_offset,
            loaded_row_count=len(page_rows),
        ),
    )


def _slice_paged_document_row_metadata(
    normalized: dict[str, Any],
    *,
    page_rows: list[Any],
    page_data_indexes: list[int],
) -> dict[str, Any]:
    """裁剪分页文档里的行级元数据。

    ``rows`` 本身只返回当前页，但历史实现会继续把整表的
    ``cell_meta``、``entity_rows`` 和 ``entity_cells`` 一并带回前端。
    这些字段在大表里可能远大于可见数据，所以分页响应只保留：

    - 表头区，也就是 ``data_start_row`` 之前的文档行；
    - 当前页实际包含的数据行，行号仍使用完整文档里的绝对行号；
    - 当前页实体行引用到的实体单元格。

    ``merged_cells`` 等结构字段暂时保持完整返回，因为分页保存合并仍依赖
    客户端把结构配置原样带回，贸然裁剪会有丢失未加载结构的风险。
    """
    page_document = {
        **normalized,
        "rows": page_rows,
    }
    data_start_row = _normalize_document_data_start_row(normalized)
    page_document_rows = {data_start_row + index for index in page_data_indexes if index >= 0}

    row_ids = normalized.get("row_ids")
    if isinstance(row_ids, list):
        page_document["row_ids"] = [
            row_ids[index]
            for index in page_data_indexes
            if 0 <= index < len(row_ids)
        ]

    cell_meta = normalized.get("cell_meta")
    if isinstance(cell_meta, dict):
        next_cell_meta: dict[str, Any] = {}
        for key, value in cell_meta.items():
            position = _parse_cell_meta_key(key)
            if position is None:
                next_cell_meta[str(key)] = value
                continue
            row_index, _column_index = position
            if row_index < data_start_row or row_index in page_document_rows:
                next_cell_meta[str(key)] = value
        page_document["cell_meta"] = next_cell_meta

    entity_rows = _extract_document_entity_rows(normalized)
    if entity_rows:
        next_entity_rows = [
            entity_rows[index]
            for index in range(min(data_start_row, len(entity_rows)))
        ]
        for data_index in page_data_indexes:
            entity_index = data_start_row + data_index
            if 0 <= entity_index < len(entity_rows):
                next_entity_rows.append(entity_rows[entity_index])
        page_document["entity_rows"] = next_entity_rows

        entity_cells = normalized.get("entity_cells")
        if isinstance(entity_cells, dict):
            visible_row_ids = {
                row_id
                for row_id in (_get_document_entity_row_id(row) for row in next_entity_rows)
                if row_id
            }
            page_document["entity_cells"] = {
                row_id: cells
                for row_id, cells in entity_cells.items()
                if str(row_id) in visible_row_ids
            }

    return page_document


def _prewarm_default_sheet_page_snapshot(
    session: Session,
    document: SheetDocument,
    *,
    access: NoteSheetResourceAccess,
    workbook: WorkbookDocument | None,
    current_user: User | None,
    document_json: dict[str, Any] | None = None,
) -> None:
    if not _is_sheet_page_snapshot_enabled(document):
        return
    if document_json is not None:
        attributes.set_committed_value(document, "document_json", dict(document_json))
    with contextlib.suppress(Exception):
        payload = _build_note_sheet_detail_payload(
            session,
            document,
            access=access,
            workbook=workbook,
            current_user=current_user,
            page=1,
            page_size=None,
            paginate=None,
            include_workbook_context=False,
        )
        _store_sheet_page_snapshot(
            session,
            document,
            workbook=workbook,
            page=1,
            page_size=None,
            paginate=None,
            include_workbook_context=False,
            payload=payload,
        )


def backfill_default_sheet_page_snapshots(
    session: Session,
    *,
    sheet_ids: list[int] | None = None,
    limit: int = 20,
    min_document_json_bytes: int = 1_000_000,
    include_existing: bool = False,
) -> dict[str, Any]:
    safe_limit = max(1, min(int(limit or 20), 200))
    query = (
        select(SheetDocument)
        .where(SheetDocument.scope == "notes")
        .where(_active_sheet_condition())
        .where(SheetDocument.sheet_key != "attendance")
        .order_by(SheetDocument.updated_at.desc(), SheetDocument.numeric_id.desc())
        .limit(safe_limit)
    )
    if sheet_ids:
        query = query.where(SheetDocument.numeric_id.in_([int(item) for item in sheet_ids]))
    elif min_document_json_bytes > 0:
        query = query.where(func.length(SheetDocument.document_json) >= int(min_document_json_bytes))

    documents = session.exec(query).all()
    access = NoteSheetResourceAccess(role="manager", capabilities=NoteSheetAccessCapabilities(
        can_read=True,
        can_edit_metadata=True,
        can_edit_data=True,
        can_edit_config=True,
        can_run_sheet_actions=True,
        can_manage_access=True,
    ))
    processed: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    created = 0
    refreshed = 0

    for document in documents:
        if not _is_sheet_page_snapshot_enabled(document):
            skipped.append({"sheet_id": document.numeric_id, "reason": "snapshot_disabled"})
            continue
        document_json = dict(document.document_json or {})
        paginate_enabled, _page_size = _get_document_pagination_settings(document_json)
        if not paginate_enabled:
            skipped.append({"sheet_id": document.numeric_id, "reason": "pagination_disabled"})
            continue

        workbooks = _get_workbooks_for_sheet(session, document)
        workbook_targets: list[WorkbookDocument | None] = workbooks or [None]
        sheet_created = 0
        sheet_refreshed = 0
        for workbook in workbook_targets:
            existing = _get_sheet_page_snapshot(
                session,
                document,
                workbook=workbook,
                page=1,
                page_size=None,
                paginate=None,
                include_workbook_context=False,
            )
            if existing is not None and not include_existing:
                continue
            _prewarm_default_sheet_page_snapshot(
                session,
                document,
                access=access,
                workbook=workbook,
                current_user=None,
                document_json=document_json,
            )
            if existing is None:
                sheet_created += 1
            else:
                sheet_refreshed += 1

        created += sheet_created
        refreshed += sheet_refreshed
        processed.append({
            "sheet_id": document.numeric_id,
            "title": document.title,
            "workbook_count": len(workbook_targets),
            "created": sheet_created,
            "refreshed": sheet_refreshed,
        })

    return {
        "candidate_count": len(documents),
        "processed": processed,
        "skipped": skipped,
        "created": created,
        "refreshed": refreshed,
    }


def _build_note_sheet_detail_payload(
    session: Session,
    document: SheetDocument,
    *,
    access: NoteSheetResourceAccess,
    workbook: WorkbookDocument | None,
    current_user: User | None,
    page: int = 1,
    page_size: int | None = None,
    paginate: bool | None = None,
    include_workbook_context: bool = True,
    timings: list[tuple[str, float]] | None = None,
) -> dict[str, Any]:
    checkpoint = time.perf_counter()
    _sync_attendance_questionnaire_sheet_document_if_needed(session, document)
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "sync")
    stored_document = _ensure_sheet_document_identity_persisted(session, document)
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "identity")
    stored_document = _normalize_registration_sheet_header_persisted(session, document, stored_document)
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "registration")
    stored_document = _normalize_attendance_dual_clockin_refund_formulas_persisted(session, document, stored_document)
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "dual")
    stored_document = _normalize_attendance_managed_refund_formulas_persisted(session, document, stored_document)
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "managed")
    workbook_items, parent_workbook_id = _get_sheet_workbook_context(
        session,
        document,
        current_user,
        workbook=workbook,
        include_workbook_context=include_workbook_context,
    )
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "workbook")
    full_document = dict(stored_document)
    full_document, _header_link_count = _apply_course_attendance_header_links_for_response(session, document, full_document)
    if _header_link_count:
        full_document = _normalize_document_json(full_document)
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "links")
    # A/B/C attendance cell styles are Step3 output. Read paths must preserve
    # the persisted styles instead of deriving colors from progress text.
    document_paginate_enabled, document_page_size = _get_normalized_document_pagination_settings(full_document)
    effective_paginate = document_paginate_enabled if paginate is None else paginate

    if effective_paginate:
        page_document, pagination = _build_paged_document(
            full_document,
            page=page,
            page_size=page_size if page_size is not None else document_page_size,
            assume_normalized=True,
        )
    else:
        page_document = full_document
        pagination = None
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "paginate")

    defined_names_context = _build_sheet_defined_names_context(
        session,
        document,
        workbook,
    )
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "names")
    return _serialize_sheet_detail(
        document,
        workbook_items=workbook_items,
        parent_workbook_id=parent_workbook_id,
        document_json=page_document,
        pagination=pagination,
        access=access,
        defined_names_context=defined_names_context,
    )
