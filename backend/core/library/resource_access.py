"""Shared PDF/bookshelf permission policy. No HTTP imports, startup work or mutable runtime state.

PDF HTTP and reading consumers use the same grant and reshare rules. This is a
stable dependency; changing policy requires a complete publication."""
from __future__ import annotations

from typing import Any, Literal
from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select
from backend.models import PdfBookshelfPlacement, PdfDocument, PdfLibraryBookshelf, ResourceAccessGrant, User

PDF_RESOURCE_TYPE = "pdf"


LIBRARY_BOOKSHELF_RESOURCE_TYPE = "library-bookshelf"


RESOURCE_ACCESS_SUBJECT_ANONYMOUS = "anonymous"


RESOURCE_ACCESS_SUBJECT_USER = "user"


RESOURCE_ACCESS_ROLE_RANK = {
    "deny": 0,
    "viewer": 1,
    "editor": 2,
    "manager": 3,
}


class PdfAccessCapabilities(BaseModel):
    can_read: bool = False
    can_update_state: bool = False
    can_update_page_notes: bool = False
    can_copy_to_library: bool = False
    can_manage_access: bool = False


class PdfResourceAccess(BaseModel):
    role: Literal["none", "deny", "viewer", "editor", "manager"] = "none"
    capabilities: PdfAccessCapabilities = Field(default_factory=PdfAccessCapabilities)


def _require_pdf_numeric_id(document: PdfDocument) -> int:
    numeric_id = int(document.numeric_id or 0)
    if numeric_id <= 0:
        raise HTTPException(status_code=500, detail="PDF 编号缺失")
    return numeric_id


def _pdf_resource_id(document: PdfDocument) -> str:
    return str(_require_pdf_numeric_id(document))


def _pdf_document_ref_candidates(document: PdfDocument) -> list[str]:
    refs = [_pdf_resource_id(document)]
    legacy_id = str(getattr(document, "legacy_id", None) or "").strip()
    if legacy_id and legacy_id not in refs:
        refs.append(legacy_id)
    return refs


def _normalize_resource_role(value: Any) -> Literal["deny", "viewer", "editor", "manager"] | None:
    role = str(value or "").strip()
    if role in RESOURCE_ACCESS_ROLE_RANK:
        return role  # type: ignore[return-value]
    return None


def _build_resource_access(role: str | None, current_user: User | None) -> PdfResourceAccess:
    normalized_role = _normalize_resource_role(role) if role else None
    if normalized_role is None:
        return PdfResourceAccess(role="none")
    rank = RESOURCE_ACCESS_ROLE_RANK[normalized_role]
    can_read = rank >= RESOURCE_ACCESS_ROLE_RANK["viewer"]
    return PdfResourceAccess(
        role=normalized_role,
        capabilities=PdfAccessCapabilities(
            can_read=can_read,
            can_update_state=can_read and current_user is not None,
            can_update_page_notes=can_read and current_user is not None,
            can_copy_to_library=can_read and current_user is not None,
            can_manage_access=rank >= RESOURCE_ACCESS_ROLE_RANK["manager"],
        ),
    )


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


def _fetch_resource_grants(
    session: Session,
    resource_id: str,
    *,
    resource_type: str = PDF_RESOURCE_TYPE,
) -> list[ResourceAccessGrant]:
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


def _is_superuser_or_owner(current_user: User | None, owner_user_id: int | None) -> bool:
    return bool(
        current_user is not None
        and (current_user.is_superuser or owner_user_id == current_user.id)
    )


def _resolve_direct_pdf_resource_access(
    session: Session,
    document: PdfDocument,
    current_user: User | None,
) -> PdfResourceAccess:
    if _is_superuser_or_owner(current_user, document.owner_user_id):
        return _build_resource_access("manager", current_user)
    role = _resolve_subject_grant_role(_fetch_resource_grants(session, _pdf_resource_id(document)), current_user)
    return _build_resource_access(role, current_user)


def resolve_bookshelf_resource_access(
    session: Session,
    bookshelf: PdfLibraryBookshelf,
    current_user: User | None,
) -> PdfResourceAccess:
    if _is_superuser_or_owner(current_user, bookshelf.user_id):
        return _build_resource_access("manager", current_user)
    role = _resolve_subject_grant_role(
        _fetch_resource_grants(
            session,
            bookshelf.id,
            resource_type=LIBRARY_BOOKSHELF_RESOURCE_TYPE,
        ),
        current_user,
    )
    return _build_resource_access(role, current_user)


def _bookshelf_owner_can_reshare_pdf(
    session: Session,
    bookshelf: PdfLibraryBookshelf,
    document: PdfDocument,
) -> bool:
    if bookshelf.user_id == document.owner_user_id:
        return True
    owner = session.get(User, bookshelf.user_id)
    if owner is None:
        return False
    owner_access = _resolve_direct_pdf_resource_access(session, document, owner)
    return owner_access.capabilities.can_manage_access


def resolve_pdf_resource_access(
    session: Session,
    document: PdfDocument,
    current_user: User | None,
) -> PdfResourceAccess:
    direct_access = _resolve_direct_pdf_resource_access(session, document, current_user)
    if direct_access.role == "deny" or direct_access.capabilities.can_read:
        return direct_access

    placements = session.exec(
        select(PdfBookshelfPlacement).where(
            PdfBookshelfPlacement.pdf_document_id.in_(_pdf_document_ref_candidates(document))
        )
    ).all()
    if not placements:
        return direct_access
    bookshelf_ids = {placement.bookshelf_id for placement in placements if placement.bookshelf_id}
    if not bookshelf_ids:
        return direct_access
    bookshelves = session.exec(
        select(PdfLibraryBookshelf).where(PdfLibraryBookshelf.id.in_(bookshelf_ids))
    ).all()
    bookshelf_map = {bookshelf.id: bookshelf for bookshelf in bookshelves}
    for placement in placements:
        bookshelf = bookshelf_map.get(placement.bookshelf_id or "")
        if bookshelf is None or not _bookshelf_owner_can_reshare_pdf(session, bookshelf, document):
            continue
        shelf_access = resolve_bookshelf_resource_access(session, bookshelf, current_user)
        if shelf_access.capabilities.can_read:
            return _build_resource_access("viewer", current_user)
    return direct_access
