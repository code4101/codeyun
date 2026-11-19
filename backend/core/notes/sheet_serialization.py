"""Sheet resource projections shared by application services and HTTP adapters."""
from __future__ import annotations

from backend.core.attendance.sheet_binding import _bind_independent_attendance_document
from backend.core.notes.sheet_access import (
    NoteSheetResourceAccess,
    _active_sheet_condition,
    _require_sheet_numeric_id,
    _require_workbook_numeric_id,
    _resolve_workbook_resource_access,
    is_generated_attendance_sheet,
)
from backend.core.notes.sheet_page_cache import NoteSheetPaginationResponse
from backend.core.resources.sheet_refs import (
    load_sheets_by_refs,
    load_workbooks_by_refs,
    sheet_ref_aliases,
)
from backend.db import engine
from backend.models import (
    SheetDocument,
    User,
    WorkbookDocument,
    WorkbookSheetLink,
)
from datetime import datetime
from pydantic import (
    BaseModel,
    Field,
)
from sqlalchemy import or_
from sqlalchemy.orm import load_only
from sqlmodel import (
    Session,
    select,
)
from typing import (
    Any,
    Optional,
)


class WorkbookRefItem(BaseModel):
    id: int
    title: str


class NoteSheetSummaryResponse(BaseModel):
    id: int
    title: str
    engine: str
    scope: str
    version: int = 1
    owner_user_id: Optional[int] = None
    created_by_user_id: Optional[int] = None
    updated_by_user_id: Optional[int] = None
    created_at: float
    updated_at: float
    deleted_at: Optional[float] = None
    deleted_by_user_id: Optional[int] = None
    parent_workbook_id: Optional[int] = None
    workbook_items: list[WorkbookRefItem] = Field(default_factory=list)
    access: Optional[NoteSheetResourceAccess] = None


class NoteSheetDetailResponse(NoteSheetSummaryResponse):
    owner_type: str
    owner_key: str
    sheet_key: str
    version: int
    document_json: dict[str, Any] = Field(default_factory=dict)
    pagination: Optional["NoteSheetPaginationResponse"] = None
    defined_names_context: Optional[dict[str, Any]] = None


def _serialize_note_sheet_action_detail(
    session: Session,
    document: SheetDocument,
    access: NoteSheetResourceAccess,
    current_user: User | None,
) -> NoteSheetDetailResponse:
    _bind_independent_attendance_document(
        document, sheet_id=_require_sheet_numeric_id(document),
    )
    workbook_items = _list_workbook_refs_for_sheet_ids(session, [document.id], current_user).get(document.id, [])
    parent_workbook_id = _get_parent_workbook_id_for_sheet(session, document)
    return NoteSheetDetailResponse.model_validate(
        _serialize_sheet_detail(
            document,
            workbook_items=workbook_items,
            parent_workbook_id=parent_workbook_id,
            document_json=dict(document.document_json or {}),
            access=access,
        ),
    )


def _list_workbook_refs_for_sheet_ids(
    session: Session,
    sheet_ids: list[str],
    current_user: User | None,
    *,
    include_deleted: bool = False,
    sheet_map: dict[str, SheetDocument] | None = None,
) -> dict[str, list[WorkbookRefItem]]:
    if not sheet_ids:
        return {}

    if sheet_map is None:
        sheet_map = _load_sheet_summaries_by_refs(session, sheet_ids, include_deleted=include_deleted)
    unique_sheets = {str(sheet.id): sheet for sheet in sheet_map.values()}.values()
    sheet_refs = sorted({ref for sheet in unique_sheets for ref in sheet_ref_aliases(sheet)})
    if not sheet_refs:
        return {sheet_id: [] for sheet_id in sheet_ids}
    links = session.exec(
        select(WorkbookSheetLink)
        .where(WorkbookSheetLink.sheet_id.in_(sheet_refs))
        .order_by(WorkbookSheetLink.order_index, WorkbookSheetLink.created_at)
    ).all()
    if not links:
        return {}

    workbook_ids = sorted({link.workbook_id for link in links})
    workbook_map = load_workbooks_by_refs(session, workbook_ids, include_deleted=include_deleted)
    workbook_readable_cache: dict[str, bool] = {}

    result: dict[str, list[WorkbookRefItem]] = {sheet_id: [] for sheet_id in sheet_ids}
    for link in links:
        workbook = workbook_map.get(str(link.workbook_id))
        sheet = sheet_map.get(str(link.sheet_id))
        if workbook is None or sheet is None:
            continue
        workbook_key = str(workbook.id)
        can_read_workbook = workbook_readable_cache.get(workbook_key)
        if can_read_workbook is None:
            can_read_workbook = _resolve_workbook_resource_access(
                session,
                workbook,
                current_user,
            ).capabilities.can_read
            workbook_readable_cache[workbook_key] = can_read_workbook
        if not can_read_workbook:
            continue
        result.setdefault(str(sheet.id), []).append(
            WorkbookRefItem(id=_require_workbook_numeric_id(workbook), title=workbook.title),
        )
    return result


def _list_parent_workbook_ids_for_sheet_ids(
    session: Session,
    sheet_ids: list[str],
    *,
    include_deleted: bool = False,
) -> dict[str, int]:
    if not sheet_ids:
        return {}

    sheet_map = load_sheets_by_refs(session, sheet_ids, include_deleted=include_deleted)
    unique_sheets = {str(sheet.id): sheet for sheet in sheet_map.values()}.values()
    sheet_refs = sorted({ref for sheet in unique_sheets for ref in sheet_ref_aliases(sheet)})
    if not sheet_refs:
        return {}
    links = session.exec(
        select(WorkbookSheetLink)
        .where(WorkbookSheetLink.sheet_id.in_(sheet_refs))
        .order_by(WorkbookSheetLink.order_index, WorkbookSheetLink.created_at)
    ).all()
    if not links:
        return {}

    workbook_map = load_workbooks_by_refs(session, sorted({link.workbook_id for link in links}), include_deleted=include_deleted)
    result: dict[str, int] = {}
    for link in links:
        sheet = sheet_map.get(str(link.sheet_id))
        workbook = workbook_map.get(str(link.workbook_id))
        if sheet is None or workbook is None:
            continue
        result.setdefault(str(sheet.id), _require_workbook_numeric_id(workbook))
    return result


def _get_parent_workbook_id_for_sheet(session: Session, document: SheetDocument) -> int | None:
    return _list_parent_workbook_ids_for_sheet_ids(session, [document.id]).get(str(document.id))


def _get_sheet_workbook_context(
    session: Session,
    document: SheetDocument,
    current_user: User | None,
    *,
    workbook: WorkbookDocument | None = None,
    include_workbook_context: bool = True,
) -> tuple[list[WorkbookRefItem], int | None]:
    if not include_workbook_context:
        if workbook is None:
            return [], None
        numeric_workbook_id = _require_workbook_numeric_id(workbook)
        return [WorkbookRefItem(id=numeric_workbook_id, title=workbook.title)], numeric_workbook_id

    sheet_refs = sheet_ref_aliases(document)
    if not sheet_refs:
        return [], _require_workbook_numeric_id(workbook) if workbook is not None else None

    links = session.exec(
        select(WorkbookSheetLink)
        .where(WorkbookSheetLink.sheet_id.in_(sheet_refs))
        .order_by(WorkbookSheetLink.order_index, WorkbookSheetLink.created_at)
    ).all()
    parent_workbook_id = _require_workbook_numeric_id(workbook) if workbook is not None else None
    if not links:
        return [], parent_workbook_id

    workbook_map = load_workbooks_by_refs(session, sorted({link.workbook_id for link in links}))
    workbook_readable_cache: dict[str, bool] = {}
    workbook_items: list[WorkbookRefItem] = []
    seen_workbook_ids: set[int] = set()
    for link in links:
        linked_workbook = workbook_map.get(str(link.workbook_id))
        if linked_workbook is None:
            continue
        numeric_workbook_id = _require_workbook_numeric_id(linked_workbook)
        if parent_workbook_id is None:
            parent_workbook_id = numeric_workbook_id
        workbook_key = str(linked_workbook.id)
        can_read_workbook = workbook_readable_cache.get(workbook_key)
        if can_read_workbook is None:
            can_read_workbook = _resolve_workbook_resource_access(
                session,
                linked_workbook,
                current_user,
            ).capabilities.can_read
            workbook_readable_cache[workbook_key] = can_read_workbook
        if numeric_workbook_id in seen_workbook_ids:
            continue
        # Generated attendance sheets are intentionally public (anonymous
        # viewer). Their parent course workbook title is intrinsic course
        # metadata for the sheet, so it must stay available even when the
        # viewer has no read access to the workbook itself.
        if not can_read_workbook and not is_generated_attendance_sheet(document):
            continue
        seen_workbook_ids.add(numeric_workbook_id)
        workbook_items.append(WorkbookRefItem(id=numeric_workbook_id, title=linked_workbook.title))
    return workbook_items, parent_workbook_id


def _serialize_sheet_summary(
    document: SheetDocument,
    *,
    workbook_items: list[WorkbookRefItem] | None = None,
    parent_workbook_id: int | None = None,
    access: NoteSheetResourceAccess | None = None,
) -> dict[str, Any]:
    return {
        "id": _require_sheet_numeric_id(document),
        "title": document.title,
        "engine": document.engine,
        "scope": document.scope,
        "version": int(document.version or 1),
        "owner_user_id": document.owner_user_id,
        "created_by_user_id": document.created_by_user_id,
        "updated_by_user_id": document.updated_by_user_id,
        "created_at": _serialize_sheet_timestamp(document.created_at),
        "updated_at": _serialize_sheet_timestamp(document.updated_at),
        "deleted_at": document.deleted_at,
        "deleted_by_user_id": document.deleted_by_user_id,
        "parent_workbook_id": parent_workbook_id,
        "workbook_items": workbook_items or [],
        "access": access,
    }


def _serialize_sheet_timestamp(value: Any) -> float:
    if value in (None, ""):
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        pass
    if isinstance(value, str):
        normalized = value.strip().replace("T", " ")
        for pattern in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.strptime(normalized, pattern).timestamp()
            except ValueError:
                continue
    return 0.0


def _serialize_sheet_detail(
    document: SheetDocument,
    *,
    workbook_items: list[WorkbookRefItem] | None = None,
    parent_workbook_id: int | None = None,
    document_json: dict[str, Any] | None = None,
    pagination: NoteSheetPaginationResponse | None = None,
    access: NoteSheetResourceAccess | None = None,
    defined_names_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        **_serialize_sheet_summary(
            document,
            workbook_items=workbook_items,
            parent_workbook_id=parent_workbook_id,
            access=access,
        ),
        "owner_type": document.owner_type,
        "owner_key": document.owner_key,
        "sheet_key": document.sheet_key,
        "version": int(document.version or 1),
        "document_json": dict(document_json if document_json is not None else (document.document_json or {})),
        "pagination": pagination,
        "defined_names_context": defined_names_context,
    }


def _load_sheet_summaries_by_refs(
    session: Session,
    refs: list[str],
    *,
    include_deleted: bool = False,
) -> dict[str, SheetDocument]:
    normalized_refs = {str(ref or "").strip() for ref in refs}
    normalized_refs.discard("")
    if not normalized_refs:
        return {}

    legacy_refs = [ref for ref in normalized_refs if not ref.isdecimal()]
    numeric_refs = [int(ref) for ref in normalized_refs if ref.isdecimal()]
    conditions = []
    if legacy_refs:
        conditions.append(SheetDocument.id.in_(legacy_refs))
        conditions.append(SheetDocument.legacy_id.in_(legacy_refs))
    if numeric_refs:
        conditions.append(SheetDocument.numeric_id.in_(numeric_refs))
    if not conditions:
        return {}

    query = select(SheetDocument).options(load_only(
        SheetDocument.id,
        SheetDocument.numeric_id,
        SheetDocument.legacy_id,
        SheetDocument.scope,
        SheetDocument.owner_type,
        SheetDocument.owner_key,
        SheetDocument.sheet_key,
        SheetDocument.title,
        SheetDocument.engine,
        SheetDocument.version,
        SheetDocument.owner_user_id,
        SheetDocument.created_by_user_id,
        SheetDocument.updated_by_user_id,
        SheetDocument.created_at,
        SheetDocument.updated_at,
        SheetDocument.deleted_at,
        SheetDocument.deleted_by_user_id,
    ))
    if not include_deleted:
        query = query.where(_active_sheet_condition())
    query = query.where(or_(*conditions) if len(conditions) > 1 else conditions[0])
    return {
        ref: document
        for document in session.exec(query).all()
        for ref in sheet_ref_aliases(document)
    }
