"""Shared reading authorization for annotations, personal notes and question history.

Resource providers own identity and grants; HTTP adapters never own this policy."""
from __future__ import annotations

from fastapi import HTTPException
from sqlmodel import Session
from backend.models import LibraryBookAsset, User

RICH_TEXT_RESOURCE_TYPE = "rich-text"


SKILL_BOOK_RESOURCE_TYPE = "skill-book"


PDF_RESOURCE_TYPE = "pdf"


SUPPORTED_RESOURCE_TYPES = {
    RICH_TEXT_RESOURCE_TYPE,
    SKILL_BOOK_RESOURCE_TYPE,
    PDF_RESOURCE_TYPE,
}


def require_library_user_id(current_user: User) -> int:
    if current_user.id is None:
        raise HTTPException(status_code=403, detail="当前用户无效")
    return current_user.id


def require_library_resource_access(
    session: Session,
    current_user: User,
    resource_type: str,
    resource_id: str,
) -> None:
    if resource_type not in SUPPORTED_RESOURCE_TYPES:
        raise HTTPException(status_code=400, detail="当前资源类型暂不支持批注")
    if resource_type == SKILL_BOOK_RESOURCE_TYPE:
        from backend.core.library.skill_book_access import (
            SKILL_BOOK_ASSET_ID,
            get_local_skill_book_context,
        )

        if resource_id != SKILL_BOOK_ASSET_ID:
            raise HTTPException(status_code=404, detail="图书不存在")
        get_local_skill_book_context(session, current_user)
        return
    if resource_type == PDF_RESOURCE_TYPE:
        from backend.core.library.resource_access import resolve_pdf_resource_access
        from backend.models import PdfDocument

        try:
            pdf_id = int(resource_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="PDF 不存在") from exc
        document = session.get(PdfDocument, pdf_id)
        if (
            document is None
            or not resolve_pdf_resource_access(
                session,
                document,
                current_user,
            ).capabilities.can_read
        ):
            raise HTTPException(status_code=404, detail="PDF 不存在")
        return
    asset = session.get(LibraryBookAsset, resource_id)
    if asset is None or asset.owner_user_id != require_library_user_id(current_user):
        raise HTTPException(status_code=404, detail="图书不存在")
