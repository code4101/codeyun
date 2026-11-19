from __future__ import annotations

import time
from backend.core.resources.identity import RESOURCE_TYPE_SHEET
from backend.core.resources.sheet_refs import (
    load_workbooks_by_refs,
    sheet_public_id,
    sheet_ref_aliases,
    workbook_public_id,
    workbook_ref_aliases,
)
from backend.models import (
    ResourceAccessGrant,
    SheetDocument,
    User,
    WorkbookDocument,
    WorkbookSheetLink,
)
from fastapi import HTTPException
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
    Literal,
)


RESOURCE_ACCESS_SUBJECT_ANONYMOUS = "anonymous"
RESOURCE_ACCESS_ROLE_VIEWER = "viewer"


def is_generated_attendance_sheet(document: SheetDocument | None) -> bool:
    if document is None:
        return False
    title = str(document.title or "").strip()
    sheet_key = str(document.sheet_key or "").strip()
    return (
        document.scope == "notes"
        and document.owner_type == "course_workbook"
        and (sheet_key == "attendance" or title == "考勤表")
    )


def ensure_sheet_anonymous_viewer(
    session: Session,
    document: SheetDocument,
) -> ResourceAccessGrant:
    resource_id = sheet_public_id(document)
    if not resource_id:
        raise ValueError("表格资源编号缺失")

    grant = session.exec(
        select(ResourceAccessGrant)
        .where(ResourceAccessGrant.resource_type == RESOURCE_TYPE_SHEET)
        .where(ResourceAccessGrant.resource_id == resource_id)
        .where(ResourceAccessGrant.subject_key == RESOURCE_ACCESS_SUBJECT_ANONYMOUS)
    ).first()
    now = time.time()
    if grant is None:
        grant = ResourceAccessGrant(
            resource_type=RESOURCE_TYPE_SHEET,
            resource_id=resource_id,
            subject_key=RESOURCE_ACCESS_SUBJECT_ANONYMOUS,
            subject_type=RESOURCE_ACCESS_SUBJECT_ANONYMOUS,
            subject_user_id=None,
            role=RESOURCE_ACCESS_ROLE_VIEWER,
            created_at=now,
            updated_at=now,
        )
        session.add(grant)
        return grant

    if (
        grant.subject_type != RESOURCE_ACCESS_SUBJECT_ANONYMOUS
        or grant.subject_user_id is not None
        or grant.role != RESOURCE_ACCESS_ROLE_VIEWER
    ):
        grant.subject_type = RESOURCE_ACCESS_SUBJECT_ANONYMOUS
        grant.subject_user_id = None
        grant.role = RESOURCE_ACCESS_ROLE_VIEWER
        grant.updated_at = now
        session.add(grant)
    return grant


def ensure_attendance_sheet_anonymous_viewer(
    session: Session,
    document: SheetDocument | None,
) -> ResourceAccessGrant | None:
    if not is_generated_attendance_sheet(document):
        return None
    return ensure_sheet_anonymous_viewer(session, document)


RESOURCE_ACCESS_ROLE_RANK = {"deny": 0, "viewer": 1, "editor": 2, "manager": 3}


RESOURCE_ACCESS_SUBJECT_USER = "user"


RESOURCE_TYPE_WORKBOOK = "workbook"


RESOURCE_TYPE_SHEET = "sheet"


ATTENDANCE_WJX_DATA_OWNER_TYPE = "attendance_questionnaire"


ATTENDANCE_WJX_DATA_OWNER_KEY = "wjx-data"


ATTENDANCE_WJX_DATA_SHEET_KEY = "data"


ATTENDANCE_WJX_DATA_PUBLIC_EDITABLE_COLUMN_INDEXES = (9,)


class NoteSheetAccessCapabilities(BaseModel):
    can_read: bool = False
    can_use_local_view: bool = False
    can_edit_data: bool = False
    editable_data_columns: list[int] = Field(default_factory=list)
    can_edit_config: bool = False
    can_run_sheet_actions: bool = False
    can_manage_access: bool = False


class NoteSheetResourceAccess(BaseModel):
    role: Literal["none", "deny", "viewer", "editor", "manager"] = "none"
    capabilities: NoteSheetAccessCapabilities = Field(default_factory=NoteSheetAccessCapabilities)


def _require_sheet_numeric_id(document: SheetDocument) -> int:
    numeric_id = int(document.numeric_id or 0)
    if numeric_id <= 0:
        raise HTTPException(status_code=500, detail="表格编号缺失")
    return numeric_id


def _require_workbook_numeric_id(workbook: WorkbookDocument) -> int:
    numeric_id = int(workbook.numeric_id or 0)
    if numeric_id <= 0:
        raise HTTPException(status_code=500, detail="工作簿编号缺失")
    return numeric_id


def _sheet_resource_id(document: SheetDocument) -> str:
    return sheet_public_id(document)


def _workbook_resource_id(workbook: WorkbookDocument) -> str:
    return workbook_public_id(workbook)


def _normalize_resource_role(value: Any) -> Literal["deny", "viewer", "editor", "manager"] | None:
    role = str(value or "").strip()
    if role in RESOURCE_ACCESS_ROLE_RANK:
        return role  # type: ignore[return-value]
    return None


def _build_resource_access(role: str | None) -> NoteSheetResourceAccess:
    normalized_role = _normalize_resource_role(role) if role else None
    if normalized_role is None:
        return NoteSheetResourceAccess(role="none")

    rank = RESOURCE_ACCESS_ROLE_RANK[normalized_role]
    return NoteSheetResourceAccess(
        role=normalized_role,
        capabilities=NoteSheetAccessCapabilities(
            can_read=rank >= RESOURCE_ACCESS_ROLE_RANK["viewer"],
            can_use_local_view=rank >= RESOURCE_ACCESS_ROLE_RANK["viewer"],
            can_edit_data=rank >= RESOURCE_ACCESS_ROLE_RANK["editor"],
            can_edit_config=rank >= RESOURCE_ACCESS_ROLE_RANK["editor"],
            can_run_sheet_actions=rank >= RESOURCE_ACCESS_ROLE_RANK["editor"],
            can_manage_access=rank >= RESOURCE_ACCESS_ROLE_RANK["manager"],
        ),
    )


def _is_attendance_wjx_data_sheet(document: SheetDocument) -> bool:
    return (
        document.scope == "notes"
        and document.owner_type == ATTENDANCE_WJX_DATA_OWNER_TYPE
        and document.owner_key == ATTENDANCE_WJX_DATA_OWNER_KEY
        and document.sheet_key == ATTENDANCE_WJX_DATA_SHEET_KEY
    )


def _apply_sheet_specific_access_capabilities(
    access: NoteSheetResourceAccess,
    document: SheetDocument,
) -> NoteSheetResourceAccess:
    if (
        access.capabilities.can_read
        and not access.capabilities.can_edit_data
        and _is_attendance_wjx_data_sheet(document)
    ):
        access.capabilities.editable_data_columns = list(ATTENDANCE_WJX_DATA_PUBLIC_EDITABLE_COLUMN_INDEXES)
    return access


def _resource_role_allows(role: str | None, required_role: Literal["viewer", "editor", "manager"]) -> bool:
    normalized_role = _normalize_resource_role(role)
    if normalized_role is None:
        return False
    return RESOURCE_ACCESS_ROLE_RANK[normalized_role] >= RESOURCE_ACCESS_ROLE_RANK[required_role]


def _active_sheet_condition():
    return or_(SheetDocument.deleted_at.is_(None), SheetDocument.deleted_at <= 0)


def _active_workbook_condition():
    return or_(WorkbookDocument.deleted_at.is_(None), WorkbookDocument.deleted_at <= 0)


def _highest_resource_role(left: str | None, right: str | None) -> str | None:
    left_role = _normalize_resource_role(left) if left else None
    right_role = _normalize_resource_role(right) if right else None
    if left_role is None:
        return right_role
    if right_role is None:
        return left_role
    return left_role if RESOURCE_ACCESS_ROLE_RANK[left_role] >= RESOURCE_ACCESS_ROLE_RANK[right_role] else right_role


def _build_resource_subject_key(subject_type: str, subject_user_id: int | None = None) -> str:
    if subject_type == RESOURCE_ACCESS_SUBJECT_ANONYMOUS:
        return RESOURCE_ACCESS_SUBJECT_ANONYMOUS
    if subject_type == RESOURCE_ACCESS_SUBJECT_USER and subject_user_id is not None:
        return f"user:{subject_user_id}"
    raise HTTPException(status_code=400, detail="非法权限主体")


def _current_user_subject_keys(current_user: User | None) -> list[str]:
    if current_user is None:
        return [RESOURCE_ACCESS_SUBJECT_ANONYMOUS]
    return [
        _build_resource_subject_key(RESOURCE_ACCESS_SUBJECT_USER, current_user.id),
        RESOURCE_ACCESS_SUBJECT_ANONYMOUS,
    ]


def _fetch_resource_grants(session: Session, resource_type: str, resource_id: str) -> list[ResourceAccessGrant]:
    return list(session.exec(
        select(ResourceAccessGrant)
        .where(ResourceAccessGrant.resource_type == resource_type)
        .where(ResourceAccessGrant.resource_id == resource_id)
    ).all())


def _resolve_subject_grant_role(
    grants: list[ResourceAccessGrant],
    current_user: User | None,
) -> str | None:
    grant_map = {grant.subject_key: grant for grant in grants}
    for subject_key in _current_user_subject_keys(current_user):
        grant = grant_map.get(subject_key)
        if grant is not None:
            return _normalize_resource_role(grant.role)
    return None


def _get_workbooks_for_sheet(session: Session, document: SheetDocument) -> list[WorkbookDocument]:
    links = session.exec(
        select(WorkbookSheetLink).where(WorkbookSheetLink.sheet_id.in_(sheet_ref_aliases(document)))
    ).all()
    workbook_ids = [link.workbook_id for link in links]
    if not workbook_ids:
        return []
    workbook_map = load_workbooks_by_refs(session, workbook_ids)
    return list({str(workbook.id): workbook for workbook in workbook_map.values()}.values())


def _get_workbook_by_numeric_id_or_404(
    session: Session,
    workbook_id: int,
    *,
    include_deleted: bool = False,
) -> WorkbookDocument:
    query = select(WorkbookDocument).where(WorkbookDocument.numeric_id == workbook_id)
    if not include_deleted:
        query = query.where(_active_workbook_condition())
    workbook = session.exec(query).first()
    if workbook is None:
        from backend.core.attendance.workbook_registry import reconcile_monthly_course_registry
        reconcile_monthly_course_registry()
        workbook = session.exec(query).first()
    if workbook is None:
        raise HTTPException(status_code=404, detail="工作簿不存在")
    return workbook


def _get_sheet_by_numeric_id_or_404(
    session: Session,
    sheet_id: int,
    *,
    include_deleted: bool = False,
    include_document_json: bool = True,
) -> SheetDocument:
    query = select(SheetDocument).where(SheetDocument.numeric_id == sheet_id)
    if not include_document_json:
        query = query.options(
            load_only(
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
            ),
        )
    if not include_deleted:
        query = query.where(_active_sheet_condition())
    document = session.exec(query).first()
    if document is None:
        from backend.core.attendance.workbook_registry import reconcile_monthly_course_registry
        reconcile_monthly_course_registry()
        document = session.exec(query).first()
    if document is None or document.scope != "notes":
        raise HTTPException(status_code=404, detail="表格不存在")
    return document


def _is_superuser_or_user_id(current_user: User | None, *user_ids: int | None) -> bool:
    if current_user is None:
        return False
    if current_user.is_superuser:
        return True
    return any(user_id == current_user.id for user_id in user_ids if user_id is not None)


def _is_workbook_resource_principal(current_user: User | None, workbook: WorkbookDocument) -> bool:
    return _is_superuser_or_user_id(
        current_user,
        workbook.owner_user_id,
        workbook.created_by_user_id,
    )


def _sheet_owner_key_user_id(document: SheetDocument) -> int | None:
    if document.owner_type != "user":
        return None
    try:
        return int(str(document.owner_key).strip())
    except (TypeError, ValueError):
        return None


def _is_sheet_resource_principal(current_user: User | None, document: SheetDocument) -> bool:
    return _is_superuser_or_user_id(
        current_user,
        document.owner_user_id,
        document.created_by_user_id,
        _sheet_owner_key_user_id(document),
    )


def _resolve_workbook_resource_access(
    session: Session,
    workbook: WorkbookDocument,
    current_user: User | None,
) -> NoteSheetResourceAccess:
    if _is_workbook_resource_principal(current_user, workbook):
        return _build_resource_access("manager")

    role = _resolve_subject_grant_role(
        _fetch_resource_grants(session, RESOURCE_TYPE_WORKBOOK, _workbook_resource_id(workbook)),
        current_user,
    )
    return _build_resource_access(role)


def _resolve_sheet_resource_access(
    session: Session,
    document: SheetDocument,
    current_user: User | None,
    *,
    workbook: WorkbookDocument | None = None,
    workbook_access: NoteSheetResourceAccess | None = None,
) -> NoteSheetResourceAccess:
    if _is_sheet_resource_principal(current_user, document):
        return _apply_sheet_specific_access_capabilities(_build_resource_access("manager"), document)
    if workbook is not None and _is_workbook_resource_principal(current_user, workbook):
        return _apply_sheet_specific_access_capabilities(_build_resource_access("manager"), document)
    if workbook is None and any(
        _is_workbook_resource_principal(current_user, item)
        for item in _get_workbooks_for_sheet(session, document)
    ):
        return _apply_sheet_specific_access_capabilities(_build_resource_access("manager"), document)

    direct_role = _resolve_subject_grant_role(
        _fetch_resource_grants(session, RESOURCE_TYPE_SHEET, _sheet_resource_id(document)),
        current_user,
    )
    if direct_role == "deny":
        return _apply_sheet_specific_access_capabilities(_build_resource_access(direct_role), document)

    inherited_role: str | None = None
    if workbook is not None:
        inherited_role = (
            workbook_access.role
            if workbook_access is not None
            else _resolve_workbook_resource_access(session, workbook, current_user).role
        )
    else:
        for candidate in _get_workbooks_for_sheet(session, document):
            candidate_access = _resolve_workbook_resource_access(session, candidate, current_user)
            inherited_role = _highest_resource_role(inherited_role, candidate_access.role)
    return _apply_sheet_specific_access_capabilities(_build_resource_access(
        _highest_resource_role(direct_role, inherited_role),
    ), document)


def _require_resource_access(
    access: NoteSheetResourceAccess,
    required_role: Literal["viewer", "editor", "manager"],
) -> None:
    if not _resource_role_allows(access.role, required_role):
        raise HTTPException(status_code=403, detail="没有该资源权限")


def _get_note_sheet_or_404(
    session: Session,
    current_user: User | None,
    sheet_id: int,
    *,
    required_role: Literal["viewer", "editor", "manager"] = "viewer",
    workbook_id: int | None = None,
    include_document_json: bool = True,
    timings: list[tuple[str, float]] | None = None,
) -> tuple[SheetDocument, NoteSheetResourceAccess, WorkbookDocument | None]:
    checkpoint = time.perf_counter()
    document = _get_sheet_by_numeric_id_or_404(
        session,
        sheet_id,
        include_document_json=include_document_json,
    )
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "resolve_sheet")
    workbook = _get_workbook_by_numeric_id_or_404(session, workbook_id) if workbook_id is not None else None
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "resolve_workbook")
    if workbook is not None:
        link = session.exec(
            select(WorkbookSheetLink)
            .where(WorkbookSheetLink.workbook_id.in_(workbook_ref_aliases(workbook)))
            .where(WorkbookSheetLink.sheet_id.in_(sheet_ref_aliases(document)))
        ).first()
        if link is None:
            raise HTTPException(status_code=404, detail="工作簿中不存在该工作表")
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "resolve_link")

    access = _resolve_sheet_resource_access(session, document, current_user, workbook=workbook)
    checkpoint = _record_note_sheet_timing(timings, checkpoint, "resolve_access")
    _require_resource_access(access, required_role)
    _record_note_sheet_timing(timings, checkpoint, "resolve_require")
    return document, access, workbook


def _record_note_sheet_timing(
    timings: list[tuple[str, float]] | None,
    previous: float,
    name: str,
) -> float:
    now = time.perf_counter()
    if timings is not None:
        timings.append((name, (now - previous) * 1000))
    return now
