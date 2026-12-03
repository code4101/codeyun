from __future__ import annotations
from backend.core.library import pdf_uploads
from starlette.concurrency import run_in_threadpool
from backend.core.library.pdf_uploads import (
    PDF_UPLOAD_CHUNK_BYTES,
    PDF_UPLOAD_MAX_BYTES,
    PDF_UPLOAD_SESSION_MAX_AGE_SECONDS,
    PdfUploadSessionCreateRequest,
    PdfUploadSessionPayload,
    _basename,
    _cleanup_stale_pdf_upload_sessions,
    _delete_pdf_upload_session,
    _load_pdf_upload_session,
    _looks_like_pdf,
    _pdf_upload_session_paths,
)
from backend.core.library.pdf_titles import (
    PDF_TITLE_NAMING_MODEL,
    PDF_TITLE_NAMING_PROVIDER_ID,
    _extract_pdf_title_naming_payload,
    _generate_pdf_display_titles,
    run_pdf_title_generation as _generate_pdf_display_titles_in_background,
    _prepare_pdf_display_title_generation,
    schedule_pdf_title_generation as _schedule_pdf_display_title_generation,
)
from backend.core.library.pdf_storage import (
    _hosted_pdf_root,
    _sha256_file,
    copy_pdf_to_hosted_storage as _copy_pdf_to_hosted_storage,
)
from backend.core.library import pdf_reading

import mimetypes
import os
import re
import time
import html as html_module
import hashlib
import json
import shutil
import stat
import uuid
from collections import Counter
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator, Literal

import requests
import pymupdf
import pypdfium2 as pdfium
from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from jose import JWTError, jwt
from PIL import Image
from pydantic import BaseModel, Field, field_validator
from pypdf import PdfReader
from sqlmodel import Session, select
from starlette.background import BackgroundTask

from backend.core.resources.filesystem_paths import resolve_request_path
from backend.core.access.auth import (
    ALGORITHM,
    SECRET_KEY,
    create_access_token,
    get_current_active_user,
    get_optional_current_user_from_token,
)
from backend.core.ai.chat import chat_with_provider
from backend.core.devices.files import ensure_device_file_resource_identity
from backend.core.settings import get_settings
from backend.core.services.gateway_snapshots import accepts_local_gateway_snapshot, uses_safe_json_numbers
from backend.core.temp_paths import codeyun_temp_root
from backend.db import get_session
from backend.models import (
    DeviceFile,
    LibraryBookAsset,
    LibraryBookPlacement,
    LibraryFolder,
    PdfBookshelfPlacement,
    PdfBookshelfViewSetting,
    PdfDocument,
    PdfLibraryBookshelf,
    PdfPageNote,
    PdfUserState,
    ResourceAccessGrant,
    User,
    UserDevice,
    generate_sheet_document_id,
)
from backend.core.resources.identity import RESOURCE_TYPE_PDF, allocate_resource_id
from backend.core.library.book_metadata import normalize_book_start_date
from backend.core.library.pdf_outline import OutlineUpdate

if TYPE_CHECKING:
    from backend.core.library.pdf_search import PdfSearchScope


router = APIRouter()

from backend.core.library.storage import PDF_HOSTED_ENTRY_ID, library_owner_roots

from backend.core.library.resource_access import (
    LIBRARY_BOOKSHELF_RESOURCE_TYPE,
    PDF_RESOURCE_TYPE,
    PdfAccessCapabilities,
    PdfResourceAccess,
    RESOURCE_ACCESS_ROLE_RANK,
    RESOURCE_ACCESS_SUBJECT_ANONYMOUS,
    RESOURCE_ACCESS_SUBJECT_USER,
    _bookshelf_owner_can_reshare_pdf,
    _build_resource_access,
    _build_resource_subject_key,
    _current_user_subject_keys,
    _fetch_resource_grants,
    _is_superuser_or_owner,
    _normalize_resource_role,
    _pdf_document_ref_candidates,
    _pdf_resource_id,
    _require_pdf_numeric_id,
    resolve_bookshelf_resource_access as _resolve_bookshelf_resource_access,
    _resolve_direct_pdf_resource_access,
    resolve_pdf_resource_access as _resolve_pdf_resource_access,
    _resolve_subject_grant_role,
)

from backend.core.library.pdf_reading import (
    PDF_METADATA_SCHEMA_VERSION,
    PDF_TITLE_NAMING_SCHEMA_VERSION,
    PdfBookAppearancePayload,
    PdfBookshelfPlacementPayload,
    PdfDocumentDetail,
    PdfDocumentMetadata,
    PdfUserStatePayload,
    _ensure_pdf_metadata,
    _fallback_pdf_display_title,
    _get_bookshelf_placement,
    _get_pdf_by_numeric_id_or_404,
    _get_pdf_document_or_404,
    _get_user_state,
    _is_relative_to,
    _materialize_pdf_for_metadata,
    _normalize_manual_pdf_display_title,
    _pdf_display_author,
    _pdf_display_title,
    _pdf_display_title_status,
    pdf_export_filename,
    _pdf_metadata_needs_scan,
    _pdf_metadata_source_fingerprint,
    _pdf_title_source_fingerprint,
    _read_pdf_cover_average_color,
    _read_pdf_metadata,
    _require_resource_access,
    _resolve_hosted_pdf_path,
    _resource_role_allows,
    _sanitize_pdf_display_author,
    _sanitize_pdf_display_title,
    _serialize_pdf_detail,
    _serialize_pdf_metadata,
    _serialize_user_state,
    _strip_pdf_title_display_noise,
    read_pdf_document,
)
PDF_HOSTED_DEVICE_ID = "codeyun-pdf-store"
PDF_CONTENT_TOKEN_SCOPE = "pdf-document-content"
PDF_CONTENT_TOKEN_EXPIRE_MINUTES = 15
PDF_PAGE_PREVIEW_MAX_WIDTH = 1280
PDF_PAGE_PREVIEW_RENDER_VERSION = 2
DEFAULT_PDF_BOOKSHELF_NAMES = ("1", "2", "4", "5")


class PdfFileSelector(BaseModel):
    entry_id: str
    root: str | None = None
    path: str = ""
    absolute_path: str = ""


class PdfLocalImportRequest(BaseModel):
    absolute_path: str






class PdfUserStateUpdateRequest(BaseModel):
    current_page: int = Field(default=1, ge=1)
    zoom: str = "auto"
    sidebar_open: bool = True
    state_json: dict[str, Any] = Field(default_factory=dict)


class PdfBookshelfLayoutUpdateRequest(BaseModel):
    placements: list[PdfBookshelfPlacementPayload] = Field(default_factory=list, max_length=10000)


class LibraryBookshelfLayoutItemPayload(BaseModel):
    resource_type: Literal["pdf", "book_asset", "folder"]
    resource_id: str
    shelf_index: int = Field(ge=0, le=9999)
    position_index: int = Field(ge=0, le=999999)


class LibraryBookshelfLayoutUpdateRequest(BaseModel):
    bookshelf_id: str
    items: list[LibraryBookshelfLayoutItemPayload] = Field(default_factory=list, max_length=10000)


class PdfLibraryBookshelfPayload(BaseModel):
    id: str
    name: str
    sort_index: int
    logical_page_target_characters: int = 1600
    article_reading_mode: Literal["scroll", "paginated"] = "scroll"
    book_count: int = 0
    folder_count: int = 0
    owner_user_id: int
    owner_username: str = ""
    is_owned: bool = True
    access: PdfResourceAccess = Field(default_factory=PdfResourceAccess)


class PdfLibraryBookshelfCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    logical_page_target_characters: int = Field(default=1600, ge=500, le=5000)
    article_reading_mode: Literal["scroll", "paginated"] = "scroll"


class PdfLibraryBookshelfUpdateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    logical_page_target_characters: int | None = Field(default=None, ge=500, le=5000)
    article_reading_mode: Literal["scroll", "paginated"] | None = None


class PdfMoveToBookshelfRequest(BaseModel):
    bookshelf_id: str = Field(min_length=1, max_length=64)


class PdfMetadataUpdateRequest(BaseModel):
    display_title: str = Field(min_length=1, max_length=80)
    display_author: str = Field(default="", max_length=60)
    start_date: str = Field(default="", max_length=10)
    display_subtitle: str = Field(default="", max_length=120)
    display_translator: str = Field(default="", max_length=60)
    display_edition: str = Field(default="", max_length=60)
    display_volume: str = Field(default="", max_length=60)
    source_display_name: str | None = Field(default=None, max_length=512)
    description: str = Field(default="", max_length=4000)
    tags: list[str] = Field(default_factory=list, max_length=30)
    cover_color_override: str | None = Field(default=None, max_length=32)

    @field_validator("start_date")
    @classmethod
    def validate_start_date(cls, value: str) -> str:
        return normalize_book_start_date(value)


class PdfBookCopyRequest(BaseModel):
    target_bookshelf_id: str = Field(min_length=1, max_length=64)
    shelf_index: int = Field(default=0, ge=0, le=9999)
    include_notes: bool = True
    include_reading_progress: bool = False


class PdfPageNotesClearResult(BaseModel):
    deleted_count: int = 0


class LibraryFolderCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    shelf_index: int = Field(default=0, ge=0, le=9999)


class LibraryFolderUpdateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    color_override: str | None = Field(default=None, max_length=32)
    min_thickness_mm: float | None = Field(default=None, ge=0.1, le=200)
    fixed_thickness_mm: float | None = Field(default=None, ge=0.1, le=200)


class LibraryFolderMoveItemRequest(BaseModel):
    folder_id: str | None = None
    shelf_index: int = Field(default=0, ge=0, le=9999)


class LibraryFolderPayload(BaseModel):
    id: str
    bookshelf_id: str
    name: str
    color_override: str | None = None
    min_thickness_mm: float | None = None
    fixed_thickness_mm: float | None = None
    shelf_index: int = 0
    position_index: int = 0
    orientation: Literal["spine_vertical", "spine_horizontal", "cover_front"] = "spine_vertical"
    member_count: int = 0


class PdfDocumentSummary(PdfDocumentDetail):
    pass


class PdfContentUrlResponse(BaseModel):
    url: str
    expires_in: int


class PdfReadingManifestPayload(BaseModel):
    mode: Literal["original", "segments"]
    page_count: int = Field(ge=0)
    revision: str
    block_pages: int = Field(ge=1, le=32)
    target_bytes: int = Field(ge=1)
    max_bytes: int = Field(ge=1)


class PdfReadingSegmentPayload(BaseModel):
    start: int = Field(ge=1)
    end: int = Field(ge=1)
    size_bytes: int = Field(ge=1)
    oversized_page: bool
    revision: str
    url: str


class PdfAccessGrantItem(BaseModel):
    subject_type: Literal["anonymous", "user"]
    subject_key: str
    subject_user_id: int | None = None
    username: str = ""
    nickname: str = ""
    role: Literal["deny", "viewer", "editor", "manager"]


class PdfAccessGrantUpdate(BaseModel):
    subject_type: Literal["anonymous", "user"]
    username: str | None = None
    subject_user_id: int | None = None
    role: Literal["none", "deny", "viewer", "editor", "manager"]


class PdfAccessUpdateRequest(BaseModel):
    grants: list[PdfAccessGrantUpdate] = Field(default_factory=list)


class PdfAccessResponse(BaseModel):
    resource_type: Literal["pdf"] = "pdf"
    resource_id: int
    access: PdfResourceAccess
    grants: list[PdfAccessGrantItem] = Field(default_factory=list)


class PdfBookshelfAccessResponse(BaseModel):
    resource_type: Literal["library-bookshelf"] = LIBRARY_BOOKSHELF_RESOURCE_TYPE
    resource_id: str
    access: PdfResourceAccess
    grants: list[PdfAccessGrantItem] = Field(default_factory=list)


class PdfPageNotePayload(BaseModel):
    id: str | None = None
    pdf_id: int
    page_number: int
    content_html: str = ""
    exists: bool = False
    can_edit: bool = False
    created_at: float | None = None
    updated_at: float | None = None


class PdfPageNoteUpdateRequest(BaseModel):
    content_html: str = ""


class PdfOfflineMetadataPayload(BaseModel):
    document: PdfDocumentDetail
    outline: dict[str, Any]
    notes: list[PdfPageNotePayload]
    reading_pages: list[dict[str, Any]]


def _get_next_pdf_numeric_id(session: Session, legacy_pk: str) -> int:
    return allocate_resource_id(session, RESOURCE_TYPE_PDF, legacy_pk)


def _normalize_bookshelf_name(value: Any) -> str:
    name = re.sub(r"\s+", " ", str(value or "")).strip()
    if not name:
        raise HTTPException(status_code=400, detail="书柜名称不能为空")
    if len(name) > 80:
        raise HTTPException(status_code=400, detail="书柜名称不能超过 80 个字符")
    return name


def _list_accessible_pdf_documents(
    session: Session,
    current_user: User,
) -> list[tuple[PdfDocument, PdfResourceAccess]]:
    if current_user.is_superuser:
        candidate_documents = session.exec(select(PdfDocument)).all()
    else:
        owned_documents = session.exec(
            select(PdfDocument).where(PdfDocument.owner_user_id == current_user.id)
        ).all()
        subject_keys = _current_user_subject_keys(current_user)
        grants = session.exec(
            select(ResourceAccessGrant)
            .where(ResourceAccessGrant.resource_type == PDF_RESOURCE_TYPE)
            .where(ResourceAccessGrant.subject_key.in_(subject_keys))
        ).all()
        granted_pdf_ids = sorted(
            {int(grant.resource_id) for grant in grants if str(grant.resource_id).isdigit()}
        )
        granted_documents = (
            session.exec(
                select(PdfDocument).where(PdfDocument.numeric_id.in_(granted_pdf_ids))
            ).all()
            if granted_pdf_ids
            else []
        )
        document_map = {
            document.id: document
            for document in [*owned_documents, *granted_documents]
        }
        candidate_documents = list(document_map.values())

    document_access_items = [
        (document, _resolve_pdf_resource_access(session, document, current_user))
        for document in candidate_documents
    ]
    return [
        (document, access)
        for document, access in document_access_items
        if access.capabilities.can_read
    ]


def _ensure_pdf_library_bookshelves(
    session: Session,
    current_user: User,
) -> list[PdfLibraryBookshelf]:
    bookshelves = list(
        session.exec(
            select(PdfLibraryBookshelf)
            .where(PdfLibraryBookshelf.user_id == current_user.id)
            .order_by(PdfLibraryBookshelf.sort_index, PdfLibraryBookshelf.created_at)
        ).all()
    )
    if bookshelves:
        return bookshelves

    now = time.time()
    for sort_index, name in enumerate(DEFAULT_PDF_BOOKSHELF_NAMES):
        session.add(
            PdfLibraryBookshelf(
                user_id=current_user.id,
                name=name,
                sort_index=sort_index,
                created_at=now,
                updated_at=now,
            )
        )
    session.commit()
    return list(
        session.exec(
            select(PdfLibraryBookshelf)
            .where(PdfLibraryBookshelf.user_id == current_user.id)
            .order_by(PdfLibraryBookshelf.sort_index, PdfLibraryBookshelf.created_at)
        ).all()
    )


def _get_pdf_library_bookshelf_or_404(
    session: Session,
    current_user: User,
    bookshelf_id: str,
) -> PdfLibraryBookshelf:
    bookshelf = session.exec(
        select(PdfLibraryBookshelf)
        .where(PdfLibraryBookshelf.id == bookshelf_id)
        .where(PdfLibraryBookshelf.user_id == current_user.id)
    ).first()
    if bookshelf is None:
        raise HTTPException(status_code=404, detail="书柜不存在")
    return bookshelf


def _get_accessible_pdf_library_bookshelf_or_404(
    session: Session,
    current_user: User,
    bookshelf_id: str,
    *,
    required_role: Literal["viewer", "editor", "manager"] = "viewer",
) -> tuple[PdfLibraryBookshelf, PdfResourceAccess]:
    bookshelf = session.get(PdfLibraryBookshelf, bookshelf_id)
    if bookshelf is None:
        raise HTTPException(status_code=404, detail="书柜不存在")
    access = _resolve_bookshelf_resource_access(session, bookshelf, current_user)
    _require_resource_access(access, required_role)
    return bookshelf, access


def _ensure_pdf_library_memberships(
    session: Session,
    current_user: User,
    documents: list[PdfDocument],
    bookshelves: list[PdfLibraryBookshelf],
) -> dict[str, PdfBookshelfPlacement]:
    if not bookshelves:
        return {}
    placements = list(
        session.exec(
            select(PdfBookshelfPlacement).where(
                PdfBookshelfPlacement.user_id == current_user.id
            )
        ).all()
    )
    placement_by_ref = {placement.pdf_document_id: placement for placement in placements}
    valid_bookshelf_ids = {bookshelf.id for bookshelf in bookshelves}
    default_bookshelf = bookshelves[0]
    next_position = max(
        (
            int(placement.position_index or 0)
            for placement in placements
            if placement.bookshelf_id == default_bookshelf.id
            and int(placement.shelf_index or 0) == 0
        ),
        default=-1,
    ) + 1
    changed = False
    result: dict[str, PdfBookshelfPlacement] = {}
    now = time.time()
    for document in documents:
        placement_changed = False
        public_ref = _pdf_resource_id(document)
        placement = next(
            (
                placement_by_ref[ref]
                for ref in _pdf_document_ref_candidates(document)
                if ref in placement_by_ref
            ),
            None,
        )
        if placement is None:
            placement = PdfBookshelfPlacement(
                pdf_document_id=public_ref,
                user_id=current_user.id,
                bookshelf_id=default_bookshelf.id,
                shelf_index=0,
                position_index=next_position,
                created_at=now,
                updated_at=now,
            )
            next_position += 1
            placement_changed = True
        else:
            if placement.pdf_document_id != public_ref:
                placement.pdf_document_id = public_ref
                placement_changed = True
            if placement.bookshelf_id not in valid_bookshelf_ids:
                placement.bookshelf_id = default_bookshelf.id
                placement.updated_at = now
                placement_changed = True
        if placement_changed:
            session.add(placement)
            changed = True
        result[public_ref] = placement

    if changed:
        session.commit()
    return result


def _serialize_library_bookshelves(
    session: Session,
    bookshelves: list[PdfLibraryBookshelf],
    placements: dict[str, PdfBookshelfPlacement],
    *,
    current_user: User,
) -> list[PdfLibraryBookshelfPayload]:
    counts = Counter(
        placement.bookshelf_id
        for placement in placements.values()
        if placement.bookshelf_id is not None
    )
    counts.update(
        placement.bookshelf_id
        for placement in session.exec(
            select(LibraryBookPlacement).where(LibraryBookPlacement.user_id == current_user.id)
        ).all()
        if placement.bookshelf_id is not None
    )
    folder_counts = Counter(
        folder.bookshelf_id
        for folder in session.exec(
            select(LibraryFolder).where(LibraryFolder.owner_user_id == current_user.id)
        ).all()
    )
    return [
        PdfLibraryBookshelfPayload(
            id=bookshelf.id,
            name=bookshelf.name,
            sort_index=bookshelf.sort_index,
            logical_page_target_characters=bookshelf.logical_page_target_characters,
            article_reading_mode=bookshelf.article_reading_mode,
            book_count=counts[bookshelf.id],
            folder_count=folder_counts[bookshelf.id],
            owner_user_id=bookshelf.user_id,
            owner_username=current_user.username,
            is_owned=True,
            access=_build_resource_access("manager", current_user),
        )
        for bookshelf in bookshelves
    ]


def _list_bookshelf_document_rows(
    session: Session,
    bookshelf: PdfLibraryBookshelf,
) -> list[tuple[PdfBookshelfPlacement, PdfDocument]]:
    placements = list(session.exec(
        select(PdfBookshelfPlacement)
        .where(PdfBookshelfPlacement.user_id == bookshelf.user_id)
        .where(PdfBookshelfPlacement.bookshelf_id == bookshelf.id)
        .order_by(PdfBookshelfPlacement.shelf_index, PdfBookshelfPlacement.position_index)
    ).all())
    numeric_ids = sorted({
        int(placement.pdf_document_id)
        for placement in placements
        if str(placement.pdf_document_id).isdigit()
    })
    documents = list(session.exec(
        select(PdfDocument).where(PdfDocument.numeric_id.in_(numeric_ids))
    ).all()) if numeric_ids else []
    document_by_ref: dict[str, PdfDocument] = {}
    for document in documents:
        for ref in _pdf_document_ref_candidates(document):
            document_by_ref[ref] = document
    return [
        (placement, document_by_ref[placement.pdf_document_id])
        for placement in placements
        if placement.pdf_document_id in document_by_ref
    ]


def _serialize_shared_bookshelf(
    session: Session,
    bookshelf: PdfLibraryBookshelf,
    current_user: User,
    access: PdfResourceAccess,
) -> PdfLibraryBookshelfPayload:
    owner = session.get(User, bookshelf.user_id)
    book_count = sum(
        1
        for _placement, document in _list_bookshelf_document_rows(session, bookshelf)
        if _bookshelf_owner_can_reshare_pdf(session, bookshelf, document)
    )
    dynamic_asset_ids = {
        asset.id
        for asset in session.exec(
            select(LibraryBookAsset).where(LibraryBookAsset.owner_user_id == bookshelf.user_id)
        ).all()
    }
    book_count += sum(
        1
        for placement in session.exec(
            select(LibraryBookPlacement)
            .where(LibraryBookPlacement.user_id == bookshelf.user_id)
            .where(LibraryBookPlacement.bookshelf_id == bookshelf.id)
        ).all()
        if placement.book_asset_id in dynamic_asset_ids
    )
    folder_count = len(session.exec(
        select(LibraryFolder).where(LibraryFolder.bookshelf_id == bookshelf.id)
    ).all())
    return PdfLibraryBookshelfPayload(
        id=bookshelf.id,
        name=bookshelf.name,
        sort_index=bookshelf.sort_index,
        logical_page_target_characters=bookshelf.logical_page_target_characters,
        article_reading_mode=bookshelf.article_reading_mode,
        book_count=book_count,
        folder_count=folder_count,
        owner_user_id=bookshelf.user_id,
        owner_username=owner.username if owner is not None else "",
        is_owned=bookshelf.user_id == current_user.id,
        access=access,
    )


def _serialize_library_folder(session: Session, folder: LibraryFolder) -> LibraryFolderPayload:
    member_count = len(session.exec(
        select(PdfBookshelfPlacement)
        .where(PdfBookshelfPlacement.folder_id == folder.id)
        .where(PdfBookshelfPlacement.user_id == folder.owner_user_id)
    ).all())
    member_count += len(session.exec(
        select(LibraryBookPlacement)
        .where(LibraryBookPlacement.folder_id == folder.id)
        .where(LibraryBookPlacement.user_id == folder.owner_user_id)
    ).all())
    orientation = folder.orientation if folder.orientation in {
        "spine_vertical", "spine_horizontal", "cover_front"
    } else "spine_vertical"
    return LibraryFolderPayload(
        id=folder.id,
        bookshelf_id=folder.bookshelf_id,
        name=folder.name,
        color_override=folder.color_override,
        min_thickness_mm=folder.min_thickness_mm,
        fixed_thickness_mm=folder.fixed_thickness_mm,
        shelf_index=max(int(folder.shelf_index or 0), 0),
        position_index=max(int(folder.position_index or 0), 0),
        orientation=orientation,
        member_count=member_count,
    )


def _serialize_pdf_summary(
    session: Session,
    document: PdfDocument,
    *,
    current_user: User,
    access: PdfResourceAccess,
    placement_user_id: int | None = None,
) -> PdfDocumentSummary:
    detail = _serialize_pdf_detail(
        session,
        document,
        current_user=current_user,
        access=access,
        placement_user_id=placement_user_id,
    )
    return PdfDocumentSummary(**detail.model_dump())


def _get_page_note(
    session: Session,
    document: PdfDocument,
    current_user: User,
    page_number: int,
) -> PdfPageNote | None:
    note = session.exec(
        select(PdfPageNote)
        .where(PdfPageNote.pdf_document_id.in_(_pdf_document_ref_candidates(document)))
        .where(PdfPageNote.user_id == current_user.id)
        .where(PdfPageNote.page_number == page_number)
    ).first()
    public_ref = _pdf_resource_id(document)
    if note is not None and note.pdf_document_id != public_ref:
        note.pdf_document_id = public_ref
        session.add(note)
        session.commit()
        session.refresh(note)
    return note


def _page_note_has_meaningful_content(content_html: str) -> bool:
    raw = str(content_html or "").strip()
    if not raw:
        return False
    if re.search(r"<(img|video|audio|iframe)\b", raw, flags=re.IGNORECASE):
        return True
    text = re.sub(r"<[^>]+>", "", raw)
    text = html_module.unescape(text).replace("\u200b", "").replace("\xa0", " ")
    return bool(text.strip())


def _serialize_page_note(
    document: PdfDocument,
    *,
    page_number: int,
    note: PdfPageNote | None,
    can_edit: bool,
) -> PdfPageNotePayload:
    return PdfPageNotePayload(
        id=note.id if note is not None else None,
        pdf_id=_require_pdf_numeric_id(document),
        page_number=page_number,
        content_html=note.content_html if note is not None else "",
        exists=note is not None,
        can_edit=can_edit,
        created_at=note.created_at if note is not None else None,
        updated_at=note.updated_at if note is not None else None,
    )




















def _pdf_page_preview_cache_path(
    document: PdfDocument,
    page_number: int,
    max_width: int = PDF_PAGE_PREVIEW_MAX_WIDTH,
) -> Path:
    fingerprint = _pdf_metadata_source_fingerprint(document)
    cache_key = hashlib.sha256(
        f"v{PDF_PAGE_PREVIEW_RENDER_VERSION}:{fingerprint}:{page_number}:{max_width}".encode("utf-8")
    ).hexdigest()
    return codeyun_temp_root("pdf_page_previews") / cache_key[:2] / f"{cache_key}.webp"


def _render_pdf_page_preview(
    pdf_path: Path,
    page_number: int,
    target_path: Path,
    max_width: int = PDF_PAGE_PREVIEW_MAX_WIDTH,
) -> None:
    try:
        _render_pdf_page_preview_with_mupdf(pdf_path, page_number, target_path, max_width)
    except Exception:
        # PDFium remains a lightweight fallback, but MuPDF is the primary renderer because
        # it handles malformed or non-standard embedded CJK font maps more reliably.
        _render_pdf_page_preview_with_pdfium(pdf_path, page_number, target_path, max_width)


def _save_pdf_page_preview_image(image: Image.Image, target_path: Path) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = target_path.with_suffix(f".{uuid.uuid4().hex}.tmp")
    try:
        image.save(temporary_path, format="WEBP", quality=84, method=4)
        temporary_path.replace(target_path)
    finally:
        temporary_path.unlink(missing_ok=True)


def _render_pdf_page_preview_with_mupdf(
    pdf_path: Path,
    page_number: int,
    target_path: Path,
    max_width: int,
) -> None:
    pdf = pymupdf.open(os.fspath(pdf_path))
    try:
        page = pdf.load_page(page_number - 1)
        scale = max(0.5, min(4.0, max_width / max(float(page.rect.width), 1.0)))
        pixmap = page.get_pixmap(
            matrix=pymupdf.Matrix(scale, scale),
            colorspace=pymupdf.csRGB,
            alpha=False,
        )
        image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
        _save_pdf_page_preview_image(image, target_path)
    finally:
        pdf.close()


def _render_pdf_page_preview_with_pdfium(
    pdf_path: Path,
    page_number: int,
    target_path: Path,
    max_width: int,
) -> None:
    pdf = pdfium.PdfDocument(os.fspath(pdf_path))
    try:
        page = pdf[page_number - 1]
        try:
            page_width, _page_height = page.get_size()
            scale = max(0.5, min(4.0, max_width / max(float(page_width), 1.0)))
            bitmap = page.render(scale=scale, rev_byteorder=True)
            try:
                image = bitmap.to_pil()
                _save_pdf_page_preview_image(image, target_path)
            finally:
                bitmap.close()
        finally:
            page.close()
    finally:
        pdf.close()




def _load_device_file(session: Session, device_id: str, absolute_path: str) -> DeviceFile | None:
    return session.exec(
        select(DeviceFile)
        .where(DeviceFile.device_id == device_id)
        .where(DeviceFile.absolute_path == absolute_path)
    ).first()


def _upsert_device_file_from_local_path(
    session: Session,
    *,
    device_id: str,
    absolute_path: str,
    mime_type: str,
) -> DeviceFile:
    target_path, _resolved = resolve_request_path(None, "", absolute_path=absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="文件不存在")
    if not target_path.is_file():
        raise HTTPException(status_code=400, detail="路径不是文件")

    stat_result = target_path.stat()
    resolved_path = os.fspath(target_path.resolve(strict=False))
    record = _load_device_file(session, device_id, resolved_path)
    now = time.time()
    if record is None:
        record = DeviceFile(device_id=device_id, absolute_path=resolved_path, created_at=now)
    record.last_known_path = resolved_path
    record.file_size = stat_result.st_size
    record.modified_at_ms = int(stat_result.st_mtime * 1000)
    record.media_kind = "pdf"
    record.mime_type = mime_type
    record.match_status = "matched"
    record.updated_at = now
    record.last_seen_at = now
    session.add(record)
    session.flush()
    ensure_device_file_resource_identity(session, record)
    return record


def _upsert_device_file_from_remote_path(
    session: Session,
    *,
    device_id: str,
    absolute_path: str,
    mime_type: str,
) -> DeviceFile:
    record = _load_device_file(session, device_id, absolute_path)
    now = time.time()
    if record is None:
        record = DeviceFile(
            device_id=device_id,
            absolute_path=absolute_path,
            last_known_path=absolute_path,
            media_kind="pdf",
            mime_type=mime_type,
            match_status="matched",
            created_at=now,
            updated_at=now,
            last_seen_at=now,
        )
    else:
        record.last_known_path = absolute_path
        record.media_kind = "pdf"
        record.mime_type = mime_type or record.mime_type
        record.match_status = "matched"
        record.updated_at = now
        record.last_seen_at = now
    session.add(record)
    session.flush()
    ensure_device_file_resource_identity(session, record)
    return record


def _resolve_pdf_source(
    session: Session,
    payload: PdfFileSelector,
    current_user: User,
) -> tuple[UserDevice, DeviceFile, str, str, int | None, str | None, str]:
    entry = session.get(UserDevice, payload.entry_id)
    if entry is None or entry.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="设备入口不存在")
    if not entry.is_active:
        raise HTTPException(status_code=400, detail="设备入口已停用")

    raw_path = (payload.absolute_path or payload.path or "").strip()
    if not raw_path:
        raise HTTPException(status_code=400, detail="PDF 路径不能为空")

    guessed_mime = mimetypes.guess_type(_basename(raw_path))[0]
    if not _looks_like_pdf(raw_path, guessed_mime):
        raise HTTPException(status_code=400, detail="只能打开 PDF 文件")

    if entry.mode == "local":
        target_path, _resolved = resolve_request_path(payload.root, payload.path, absolute_path=payload.absolute_path)
        resolved_path = os.fspath(target_path.resolve(strict=False))
        mime_type = mimetypes.guess_type(resolved_path)[0] or guessed_mime
        if not _looks_like_pdf(resolved_path, mime_type):
            raise HTTPException(status_code=400, detail="只能打开 PDF 文件")
        record = _upsert_device_file_from_local_path(
            session,
            device_id=entry.device_id,
            absolute_path=resolved_path,
            mime_type=mime_type or "application/pdf",
        )
        return entry, record, resolved_path, record.mime_type or "application/pdf", record.file_size, record.content_hash, record.hash_algorithm

    record = _upsert_device_file_from_remote_path(
        session,
        device_id=entry.device_id,
        absolute_path=raw_path,
        mime_type=guessed_mime or "application/pdf",
    )
    return entry, record, raw_path, record.mime_type or "application/pdf", record.file_size, record.content_hash, record.hash_algorithm


def _create_or_update_hosted_pdf_document(
    session: Session,
    *,
    current_user: User,
    title: str,
    hosted_path: str,
    size_bytes: int,
    content_hash: str,
    source_device_file_id: int | None = None,
) -> PdfDocument:
    now = time.time()
    document = session.exec(
        select(PdfDocument)
        .where(PdfDocument.owner_user_id == current_user.id)
        .where(PdfDocument.content_hash == content_hash)
    ).first()
    if document is None:
        document = session.exec(
            select(PdfDocument)
            .where(PdfDocument.owner_user_id == current_user.id)
            .where(PdfDocument.source_device_id == PDF_HOSTED_DEVICE_ID)
            .where(PdfDocument.source_absolute_path == hosted_path)
        ).first()

    if document is None:
        legacy_id = generate_sheet_document_id()
        numeric_id = _get_next_pdf_numeric_id(session, legacy_id)
        document = PdfDocument(
            id=numeric_id,
            numeric_id=numeric_id,
            legacy_id=legacy_id,
            owner_user_id=current_user.id,
            created_by_user_id=current_user.id,
            created_at=now,
        )

    document.title = title or document.title or "未命名 PDF"
    document.source_device_file_id = source_device_file_id
    document.source_entry_id = PDF_HOSTED_ENTRY_ID
    document.source_device_id = PDF_HOSTED_DEVICE_ID
    document.source_absolute_path = hosted_path
    document.mime_type = "application/pdf"
    document.size_bytes = size_bytes
    document.content_hash = content_hash
    document.hash_algorithm = "sha256"
    document.updated_by_user_id = current_user.id
    document.updated_at = now
    session.add(document)
    return document










def _save_resource_access_grants(
    session: Session,
    *,
    resource_id: str,
    payload: PdfAccessUpdateRequest,
    current_user: User,
    resource_type: str = PDF_RESOURCE_TYPE,
    viewer_only: bool = False,
) -> None:
    now = time.time()
    existing = {
        grant.subject_key: grant
        for grant in _fetch_resource_grants(session, resource_id, resource_type=resource_type)
    }
    normalized_items: dict[str, tuple[str, int | None, str]] = {}

    for item in payload.grants:
        if item.subject_type == RESOURCE_ACCESS_SUBJECT_ANONYMOUS:
            subject_type = RESOURCE_ACCESS_SUBJECT_ANONYMOUS
            subject_key = RESOURCE_ACCESS_SUBJECT_ANONYMOUS
            subject_user_id = None
        else:
            user: User | None = None
            if item.subject_user_id is not None:
                user = session.get(User, item.subject_user_id)
            if user is None and item.username:
                user = session.exec(select(User).where(User.username == item.username.strip())).first()
            if user is None:
                raise HTTPException(status_code=400, detail="用户不存在")
            if viewer_only and user.id == current_user.id:
                raise HTTPException(status_code=400, detail="不能把书柜分享给自己")
            subject_type = RESOURCE_ACCESS_SUBJECT_USER
            subject_user_id = user.id
            subject_key = _build_resource_subject_key(subject_type, subject_user_id)

        if item.role == "none":
            continue
        role = _normalize_resource_role(item.role)
        if role is None:
            raise HTTPException(status_code=400, detail="非法权限角色")
        if viewer_only and role != "viewer":
            raise HTTPException(status_code=400, detail="书柜当前只支持只读分享")
        if viewer_only and subject_type != RESOURCE_ACCESS_SUBJECT_USER:
            raise HTTPException(status_code=400, detail="书柜当前只支持分享给指定账号")
        if subject_type == RESOURCE_ACCESS_SUBJECT_ANONYMOUS and role in {"editor", "manager"}:
            raise HTTPException(status_code=400, detail="游客不能拥有编辑权限")
        normalized_items[subject_key] = (subject_type, subject_user_id, role)

    for subject_key, grant in list(existing.items()):
        if subject_key not in normalized_items:
            session.delete(grant)

    for subject_key, (subject_type, subject_user_id, role) in normalized_items.items():
        grant = existing.get(subject_key)
        if grant is None:
            grant = ResourceAccessGrant(
                resource_type=resource_type,
                resource_id=resource_id,
                subject_key=subject_key,
                subject_type=subject_type,
                subject_user_id=subject_user_id,
                role=role,
                created_at=now,
                updated_at=now,
                updated_by_user_id=current_user.id,
            )
        else:
            grant.subject_type = subject_type
            grant.subject_user_id = subject_user_id
            grant.role = role
            grant.updated_at = now
            grant.updated_by_user_id = current_user.id
        session.add(grant)


def _serialize_access_grants(
    session: Session,
    resource_id: str,
    *,
    resource_type: str = PDF_RESOURCE_TYPE,
) -> list[PdfAccessGrantItem]:
    grants = _fetch_resource_grants(session, resource_id, resource_type=resource_type)
    user_ids = sorted({
        int(grant.subject_user_id)
        for grant in grants
        if grant.subject_user_id is not None
    })
    users = session.exec(select(User).where(User.id.in_(user_ids))).all() if user_ids else []
    user_map = {user.id: user for user in users}
    result: list[PdfAccessGrantItem] = []
    for grant in sorted(grants, key=lambda item: (item.subject_type, item.subject_key)):
        role = _normalize_resource_role(grant.role)
        if role is None:
            continue
        user = user_map.get(grant.subject_user_id) if grant.subject_user_id is not None else None
        result.append(PdfAccessGrantItem(
            subject_type=grant.subject_type,  # type: ignore[arg-type]
            subject_key=grant.subject_key,
            subject_user_id=grant.subject_user_id,
            username=user.username if user is not None else "",
            nickname=user.nickname if user is not None else "",
            role=role,
        ))
    return result


def _build_access_response(session: Session, document: PdfDocument, access: PdfResourceAccess) -> PdfAccessResponse:
    return PdfAccessResponse(
        resource_id=_require_pdf_numeric_id(document),
        access=access,
        grants=_serialize_access_grants(session, _pdf_resource_id(document)),
    )


def _create_pdf_content_token(document: PdfDocument, current_user: User | None) -> str:
    from backend.core.library.pdf_outline_sync import renew_outline_reader
    renew_outline_reader(document.id)
    return create_access_token(
        {
            "sub": PDF_CONTENT_TOKEN_SCOPE,
            "scope": PDF_CONTENT_TOKEN_SCOPE,
            "pdf_document_id": document.id,
            "content_hash": document.content_hash,
            "viewer_user_id": current_user.id if current_user is not None else None,
            "jti": uuid.uuid4().hex,
        },
        expires_delta=timedelta(minutes=PDF_CONTENT_TOKEN_EXPIRE_MINUTES),
    )


def _decode_pdf_content_token(session: Session, pdf_id: int, token: str) -> PdfDocument:
    credentials_exception = HTTPException(status_code=401, detail="PDF 内容链接无效")
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError as exc:
        raise credentials_exception from exc
    if payload.get("scope") != PDF_CONTENT_TOKEN_SCOPE or payload.get("sub") != PDF_CONTENT_TOKEN_SCOPE:
        raise credentials_exception
    document = _get_pdf_by_numeric_id_or_404(session, pdf_id)
    if payload.get("pdf_document_id") != document.id:
        raise credentials_exception
    if "content_hash" in payload and payload["content_hash"] != document.content_hash:
        raise HTTPException(status_code=409, detail="PDF 已更新，请重新打开")
    viewer_user_id = payload.get("viewer_user_id")
    viewer = session.get(User, viewer_user_id) if isinstance(viewer_user_id, int) else None
    if viewer_user_id is not None and viewer is None:
        raise credentials_exception
    access = _resolve_pdf_resource_access(session, document, viewer)
    _require_resource_access(access, "viewer")
    return document


def _content_disposition_filename(filename: str) -> str:
    safe = _basename(filename).replace('"', "")
    return f'inline; filename="{safe}"'


def _download_disposition_filename(filename: str) -> str:
    safe = _basename(filename).replace('"', "")
    return f'attachment; filename="{safe}"'


def _stream_remote_pdf_content(entry: UserDevice, document: PdfDocument, request: Request) -> StreamingResponse:
    if entry.mode != "remote":
        raise HTTPException(status_code=400, detail="设备入口不是远程入口")
    if not entry.server_url:
        raise HTTPException(status_code=400, detail="远程设备入口没有地址")

    headers = {
        "Authorization": f"Bearer {entry.token}",
        "X-Device-Token": entry.token,
    }
    if request.headers.get("range"):
        headers["Range"] = request.headers["range"]
    if request.headers.get("if-range"):
        headers["If-Range"] = request.headers["if-range"]

    try:
        response = requests.get(
            f"{entry.server_url.rstrip('/')}/api/fs/content",
            params={"absolute_path": document.source_absolute_path},
            headers=headers,
            timeout=30,
            stream=True,
        )
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"远程设备不可达：{exc}") from exc

    if response.status_code >= 400:
        detail = response.text.strip() or f"远程设备返回 HTTP {response.status_code}"
        response.close()
        raise HTTPException(status_code=response.status_code, detail=detail)

    forwarded_headers = {
        key: value
        for key, value in response.headers.items()
        if key.lower() in {"accept-ranges", "cache-control", "content-length", "content-range", "etag", "last-modified"}
    }
    forwarded_headers["content-disposition"] = _content_disposition_filename(document.title or "document.pdf")
    return StreamingResponse(
        response.iter_content(chunk_size=64 * 1024),
        status_code=response.status_code,
        media_type=document.mime_type or "application/pdf",
        headers=forwarded_headers,
        background=BackgroundTask(response.close),
    )


@router.post("/from-device-file", response_model=PdfDocumentDetail)
def create_pdf_document_from_device_file(
    payload: PdfFileSelector,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    entry, device_file, absolute_path, mime_type, size_bytes, content_hash, hash_algorithm = _resolve_pdf_source(
        session,
        payload,
        current_user,
    )
    if entry.mode == "local":
        hosted_path, hosted_size_bytes, hosted_content_hash = _copy_pdf_to_hosted_storage(Path(absolute_path), current_user)
        document = _create_or_update_hosted_pdf_document(
            session,
            current_user=current_user,
            title=_basename(absolute_path),
            hosted_path=hosted_path,
            size_bytes=hosted_size_bytes,
            content_hash=hosted_content_hash,
            source_device_file_id=device_file.id,
        )
        session.commit()
        session.refresh(document)
        _ensure_pdf_metadata(session, [document])
        access = _resolve_pdf_resource_access(session, document, current_user)
        return _serialize_pdf_detail(session, document, current_user=current_user, access=access)

    now = time.time()
    document = session.exec(
        select(PdfDocument)
        .where(PdfDocument.owner_user_id == current_user.id)
        .where(PdfDocument.source_device_id == entry.device_id)
        .where(PdfDocument.source_absolute_path == absolute_path)
    ).first()

    title = _basename(absolute_path)
    if document is None:
        legacy_id = generate_sheet_document_id()
        numeric_id = _get_next_pdf_numeric_id(session, legacy_id)
        document = PdfDocument(
            id=numeric_id,
            numeric_id=numeric_id,
            legacy_id=legacy_id,
            title=title,
            source_device_file_id=device_file.id,
            source_entry_id=entry.entry_id,
            source_device_id=entry.device_id,
            source_absolute_path=absolute_path,
            mime_type=mime_type or "application/pdf",
            size_bytes=size_bytes,
            content_hash=content_hash,
            hash_algorithm=hash_algorithm or "sha256",
            owner_user_id=current_user.id,
            created_by_user_id=current_user.id,
            updated_by_user_id=current_user.id,
            created_at=now,
            updated_at=now,
        )
    else:
        document.source_device_file_id = device_file.id
        document.source_entry_id = entry.entry_id
        document.title = document.title or title
        document.mime_type = mime_type or document.mime_type or "application/pdf"
        document.size_bytes = size_bytes if size_bytes is not None else document.size_bytes
        document.content_hash = content_hash or document.content_hash
        document.hash_algorithm = hash_algorithm or document.hash_algorithm or "sha256"
        document.updated_by_user_id = current_user.id
        document.updated_at = now

    session.add(document)
    session.commit()
    session.refresh(document)
    _ensure_pdf_metadata(session, [document])
    access = _resolve_pdf_resource_access(session, document, current_user)
    return _serialize_pdf_detail(session, document, current_user=current_user, access=access)


@router.post("/import-local-path", response_model=PdfDocumentDetail)
def import_pdf_document_from_local_path(
    payload: PdfLocalImportRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    raw_path = str(payload.absolute_path or "").strip()
    if not raw_path:
        raise HTTPException(status_code=400, detail="PDF 路径不能为空")
    source_path = Path(raw_path).expanduser()
    if not source_path.is_absolute():
        raise HTTPException(status_code=400, detail="必须使用本机绝对路径")
    hosted_path, size_bytes, content_hash = _copy_pdf_to_hosted_storage(source_path, current_user)
    document = _create_or_update_hosted_pdf_document(
        session,
        current_user=current_user,
        title=_basename(os.fspath(source_path)),
        hosted_path=hosted_path,
        size_bytes=size_bytes,
        content_hash=content_hash,
    )
    session.commit()
    session.refresh(document)
    _ensure_pdf_metadata(session, [document])
    access = _resolve_pdf_resource_access(session, document, current_user)
    return _serialize_pdf_detail(session, document, current_user=current_user, access=access)


@router.post("/upload", response_model=PdfDocumentDetail)
async def upload_pdf_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    filename = _basename(file.filename or "未命名.pdf")
    if not _looks_like_pdf(filename, file.content_type):
        raise HTTPException(status_code=400, detail="只能上传 PDF 文件")

    temp_path = codeyun_temp_root("pdf_uploads") / f"{uuid.uuid4().hex}.pdf"
    total_bytes = 0
    header = b""
    try:
        with temp_path.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                total_bytes += len(chunk)
                if total_bytes > PDF_UPLOAD_MAX_BYTES:
                    raise HTTPException(status_code=413, detail="PDF 文件不能超过 1GB")
                if len(header) < 1024:
                    header = (header + chunk)[:1024]
                output.write(chunk)
        if total_bytes == 0:
            raise HTTPException(status_code=400, detail="上传文件不能为空")
        if b"%PDF-" not in header:
            raise HTTPException(status_code=400, detail="文件内容不是有效的 PDF")

        hosted_path, size_bytes, content_hash = _copy_pdf_to_hosted_storage(temp_path, current_user)
        document = _create_or_update_hosted_pdf_document(
            session,
            current_user=current_user,
            title=filename,
            hosted_path=hosted_path,
            size_bytes=size_bytes,
            content_hash=content_hash,
        )
        session.commit()
        session.refresh(document)
        _ensure_pdf_metadata(session, [document])
        _schedule_pdf_display_title_generation(background_tasks, session, [document])
        access = _resolve_pdf_resource_access(session, document, current_user)
        return _serialize_pdf_detail(session, document, current_user=current_user, access=access)
    finally:
        await file.close()
        temp_path.unlink(missing_ok=True)


@router.post("/upload-sessions", response_model=PdfUploadSessionPayload)
def create_pdf_upload_session(
    payload: PdfUploadSessionCreateRequest,
    current_user: User = Depends(get_current_active_user),
):
    return pdf_uploads.create(payload, current_user)


@router.put("/upload-sessions/{upload_id}/chunk", response_model=PdfUploadSessionPayload)
async def append_pdf_upload_chunk(
    upload_id: str,
    request: Request,
    offset: int = Query(ge=0),
    current_user: User = Depends(get_current_active_user),
):
    await run_in_threadpool(pdf_uploads.check_access, upload_id, current_user)
    chunk = await request.body()
    return await run_in_threadpool(pdf_uploads.append, upload_id, chunk, offset, current_user)


@router.post("/upload-sessions/{upload_id}/complete", response_model=PdfDocumentDetail)
def complete_pdf_upload_session(
    upload_id: str,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    with pdf_uploads.completing(upload_id, current_user) as (metadata, metadata_path, content_path):
        expected_bytes = int(metadata["size_bytes"])
        received_bytes = content_path.stat().st_size
        if received_bytes != expected_bytes:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "文件尚未上传完整",
                    "received_bytes": received_bytes,
                    "expected_bytes": expected_bytes,
                },
            )
        with content_path.open("rb") as source:
            if b"%PDF-" not in source.read(1024):
                raise HTTPException(status_code=400, detail="文件内容不是有效的 PDF")

        hosted_path, size_bytes, content_hash = _copy_pdf_to_hosted_storage(content_path, current_user)
        document = _create_or_update_hosted_pdf_document(
            session,
            current_user=current_user,
            title=str(metadata["filename"]),
            hosted_path=hosted_path,
            size_bytes=size_bytes,
            content_hash=content_hash,
        )
        session.commit()
        session.refresh(document)
        _ensure_pdf_metadata(session, [document])
        _schedule_pdf_display_title_generation(background_tasks, session, [document])
        access = _resolve_pdf_resource_access(session, document, current_user)
        result = _serialize_pdf_detail(session, document, current_user=current_user, access=access)
        return result


@router.delete("/upload-sessions/{upload_id}", status_code=204)
def cancel_pdf_upload_session(
    upload_id: str,
    current_user: User = Depends(get_current_active_user),
):
    pdf_uploads.cancel(upload_id, current_user)


@router.get("/bookshelves", response_model=list[PdfLibraryBookshelfPayload])
def list_pdf_library_bookshelves(
    scope: Literal["mine", "shared"] = Query(default="mine"),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    if scope == "shared":
        subject_keys = _current_user_subject_keys(current_user)
        grants = session.exec(
            select(ResourceAccessGrant)
            .where(ResourceAccessGrant.resource_type == LIBRARY_BOOKSHELF_RESOURCE_TYPE)
            .where(ResourceAccessGrant.subject_key.in_(subject_keys))
        ).all()
        bookshelf_ids = sorted({
            grant.resource_id
            for grant in grants
            if _resource_role_allows(grant.role, "viewer")
        })
        shared_bookshelves = list(session.exec(
            select(PdfLibraryBookshelf)
            .where(PdfLibraryBookshelf.id.in_(bookshelf_ids))
            .where(PdfLibraryBookshelf.user_id != current_user.id)
            .order_by(PdfLibraryBookshelf.updated_at.desc())
        ).all()) if bookshelf_ids else []
        return [
            _serialize_shared_bookshelf(session, bookshelf, current_user, access)
            for bookshelf in shared_bookshelves
            if (access := _resolve_bookshelf_resource_access(session, bookshelf, current_user)).capabilities.can_read
        ]

    bookshelves = _ensure_pdf_library_bookshelves(session, current_user)
    document_items = _list_accessible_pdf_documents(session, current_user)
    placements = _ensure_pdf_library_memberships(
        session,
        current_user,
        [document for document, _access in document_items],
        bookshelves,
    )
    return _serialize_library_bookshelves(session, bookshelves, placements, current_user=current_user)


@router.get("/bookshelves/{bookshelf_id}/access", response_model=PdfBookshelfAccessResponse)
def get_pdf_library_bookshelf_access(
    bookshelf_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    bookshelf, access = _get_accessible_pdf_library_bookshelf_or_404(
        session,
        current_user,
        bookshelf_id,
        required_role="manager",
    )
    return PdfBookshelfAccessResponse(
        resource_id=bookshelf.id,
        access=access,
        grants=_serialize_access_grants(
            session,
            bookshelf.id,
            resource_type=LIBRARY_BOOKSHELF_RESOURCE_TYPE,
        ),
    )


@router.put("/bookshelves/{bookshelf_id}/access", response_model=PdfBookshelfAccessResponse)
def update_pdf_library_bookshelf_access(
    bookshelf_id: str,
    payload: PdfAccessUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    bookshelf, _access = _get_accessible_pdf_library_bookshelf_or_404(
        session,
        current_user,
        bookshelf_id,
        required_role="manager",
    )
    _save_resource_access_grants(
        session,
        resource_id=bookshelf.id,
        resource_type=LIBRARY_BOOKSHELF_RESOURCE_TYPE,
        payload=payload,
        current_user=current_user,
        viewer_only=True,
    )
    bookshelf.updated_at = time.time()
    session.add(bookshelf)
    session.commit()
    access = _resolve_bookshelf_resource_access(session, bookshelf, current_user)
    return PdfBookshelfAccessResponse(
        resource_id=bookshelf.id,
        access=access,
        grants=_serialize_access_grants(
            session,
            bookshelf.id,
            resource_type=LIBRARY_BOOKSHELF_RESOURCE_TYPE,
        ),
    )


@router.delete("/bookshelves/{bookshelf_id}/my-access", status_code=204)
def leave_shared_pdf_library_bookshelf(
    bookshelf_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
) -> None:
    bookshelf = session.get(PdfLibraryBookshelf, bookshelf_id)
    if bookshelf is None or bookshelf.user_id == current_user.id:
        raise HTTPException(status_code=404, detail="共享书柜不存在")
    subject_key = _build_resource_subject_key(RESOURCE_ACCESS_SUBJECT_USER, current_user.id)
    grant = session.exec(
        select(ResourceAccessGrant)
        .where(ResourceAccessGrant.resource_type == LIBRARY_BOOKSHELF_RESOURCE_TYPE)
        .where(ResourceAccessGrant.resource_id == bookshelf.id)
        .where(ResourceAccessGrant.subject_key == subject_key)
    ).first()
    if grant is None:
        raise HTTPException(status_code=404, detail="没有可退出的书柜分享")
    session.delete(grant)
    session.commit()


@router.post("/bookshelves", response_model=PdfLibraryBookshelfPayload)
def create_pdf_library_bookshelf(
    payload: PdfLibraryBookshelfCreateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    name = _normalize_bookshelf_name(payload.name)
    bookshelves = _ensure_pdf_library_bookshelves(session, current_user)
    if any(bookshelf.name == name for bookshelf in bookshelves):
        raise HTTPException(status_code=409, detail="书柜名称已存在")
    now = time.time()
    bookshelf = PdfLibraryBookshelf(
        user_id=current_user.id,
        name=name,
        sort_index=max((bookshelf.sort_index for bookshelf in bookshelves), default=-1) + 1,
        logical_page_target_characters=payload.logical_page_target_characters,
        article_reading_mode=payload.article_reading_mode,
        created_at=now,
        updated_at=now,
    )
    session.add(bookshelf)
    session.commit()
    session.refresh(bookshelf)
    return PdfLibraryBookshelfPayload(
        id=bookshelf.id,
        name=bookshelf.name,
        sort_index=bookshelf.sort_index,
        logical_page_target_characters=bookshelf.logical_page_target_characters,
        article_reading_mode=bookshelf.article_reading_mode,
        book_count=0,
        owner_user_id=current_user.id,
        owner_username=current_user.username,
        is_owned=True,
        access=_build_resource_access("manager", current_user),
    )


@router.put("/bookshelves/{bookshelf_id}", response_model=PdfLibraryBookshelfPayload)
def update_pdf_library_bookshelf(
    bookshelf_id: str,
    payload: PdfLibraryBookshelfUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    bookshelf = _get_pdf_library_bookshelf_or_404(
        session, current_user, bookshelf_id
    )
    name = _normalize_bookshelf_name(payload.name)
    duplicate = session.exec(
        select(PdfLibraryBookshelf)
        .where(PdfLibraryBookshelf.user_id == current_user.id)
        .where(PdfLibraryBookshelf.name == name)
        .where(PdfLibraryBookshelf.id != bookshelf.id)
    ).first()
    if duplicate is not None:
        raise HTTPException(status_code=409, detail="书柜名称已存在")
    bookshelf.name = name
    if payload.logical_page_target_characters is not None:
        bookshelf.logical_page_target_characters = payload.logical_page_target_characters
    if payload.article_reading_mode is not None:
        bookshelf.article_reading_mode = payload.article_reading_mode
    bookshelf.updated_at = time.time()
    session.add(bookshelf)
    session.commit()
    session.refresh(bookshelf)
    document_items = _list_accessible_pdf_documents(session, current_user)
    bookshelves = _ensure_pdf_library_bookshelves(session, current_user)
    placements = _ensure_pdf_library_memberships(
        session,
        current_user,
        [document for document, _access in document_items],
        bookshelves,
    )
    return next(
        item
        for item in _serialize_library_bookshelves(session, bookshelves, placements, current_user=current_user)
        if item.id == bookshelf.id
    )


@router.get("/bookshelves/{bookshelf_id}/folders", response_model=list[LibraryFolderPayload])
def list_library_folders(
    bookshelf_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    bookshelf, _access = _get_accessible_pdf_library_bookshelf_or_404(
        session, current_user, bookshelf_id, required_role="viewer"
    )
    folders = session.exec(
        select(LibraryFolder)
        .where(LibraryFolder.bookshelf_id == bookshelf.id)
        .where(LibraryFolder.owner_user_id == bookshelf.user_id)
        .order_by(LibraryFolder.shelf_index, LibraryFolder.position_index)
    ).all()
    return [_serialize_library_folder(session, folder) for folder in folders]


@router.post("/bookshelves/{bookshelf_id}/folders", response_model=LibraryFolderPayload)
def create_library_folder(
    bookshelf_id: str,
    payload: LibraryFolderCreateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    bookshelf = _get_pdf_library_bookshelf_or_404(session, current_user, bookshelf_id)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="资料夹名称不能为空")
    duplicate = session.exec(
        select(LibraryFolder)
        .where(LibraryFolder.bookshelf_id == bookshelf.id)
        .where(LibraryFolder.owner_user_id == current_user.id)
        .where(LibraryFolder.name == name)
    ).first()
    if duplicate is not None:
        raise HTTPException(status_code=409, detail="资料夹名称已存在")
    position_index = len(session.exec(
        select(LibraryFolder)
        .where(LibraryFolder.bookshelf_id == bookshelf.id)
        .where(LibraryFolder.shelf_index == payload.shelf_index)
    ).all())
    folder = LibraryFolder(
        owner_user_id=current_user.id,
        bookshelf_id=bookshelf.id,
        name=name,
        shelf_index=payload.shelf_index,
        position_index=position_index,
    )
    session.add(folder)
    session.commit()
    session.refresh(folder)
    return _serialize_library_folder(session, folder)


def _get_owned_library_folder_or_404(
    session: Session,
    current_user: User,
    folder_id: str,
) -> LibraryFolder:
    folder = session.get(LibraryFolder, folder_id)
    if folder is None or folder.owner_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="资料夹不存在")
    return folder


@router.put("/folders/{folder_id}", response_model=LibraryFolderPayload)
def update_library_folder(
    folder_id: str,
    payload: LibraryFolderUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    folder = _get_owned_library_folder_or_404(session, current_user, folder_id)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="资料夹名称不能为空")
    duplicate = session.exec(
        select(LibraryFolder)
        .where(LibraryFolder.bookshelf_id == folder.bookshelf_id)
        .where(LibraryFolder.owner_user_id == current_user.id)
        .where(LibraryFolder.name == name)
        .where(LibraryFolder.id != folder.id)
    ).first()
    if duplicate is not None:
        raise HTTPException(status_code=409, detail="资料夹名称已存在")
    folder.name = name
    folder.color_override = str(payload.color_override or "").strip() or None
    folder.min_thickness_mm = payload.min_thickness_mm
    folder.fixed_thickness_mm = payload.fixed_thickness_mm
    folder.updated_at = time.time()
    session.add(folder)
    session.commit()
    session.refresh(folder)
    return _serialize_library_folder(session, folder)


@router.delete("/folders/{folder_id}", status_code=204)
def delete_library_folder(
    folder_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
) -> None:
    folder = _get_owned_library_folder_or_404(session, current_user, folder_id)
    if session.exec(
        select(PdfBookshelfPlacement).where(PdfBookshelfPlacement.folder_id == folder.id)
    ).first() is not None:
        raise HTTPException(status_code=409, detail="只能删除空资料夹")
    if session.exec(
        select(LibraryBookPlacement).where(LibraryBookPlacement.folder_id == folder.id)
    ).first() is not None:
        raise HTTPException(status_code=409, detail="只能删除空资料夹")
    session.delete(folder)
    session.commit()


@router.put("/{pdf_id}/folder", response_model=PdfBookshelfPlacementPayload)
def move_pdf_to_library_folder(
    pdf_id: int,
    payload: LibraryFolderMoveItemRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, _access = _get_pdf_document_or_404(
        session, current_user, pdf_id, required_role="viewer"
    )
    bookshelves = _ensure_pdf_library_bookshelves(session, current_user)
    placements = _ensure_pdf_library_memberships(session, current_user, [document], bookshelves)
    placement = placements[_pdf_resource_id(document)]
    if payload.folder_id:
        folder = _get_owned_library_folder_or_404(session, current_user, payload.folder_id)
        placement.bookshelf_id = folder.bookshelf_id
        placement.folder_id = folder.id
        placement.shelf_index = folder.shelf_index
    else:
        placement.folder_id = None
        placement.shelf_index = payload.shelf_index
    placement.updated_at = time.time()
    session.add(placement)
    session.commit()
    session.refresh(placement)
    return PdfBookshelfPlacementPayload(
        pdf_id=pdf_id,
        shelf_index=placement.shelf_index,
        position_index=placement.position_index,
        orientation=placement.orientation or "spine_vertical",
        folder_id=placement.folder_id,
    )


@router.delete("/bookshelves/{bookshelf_id}", status_code=204)
def delete_pdf_library_bookshelf(
    bookshelf_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
) -> None:
    bookshelf = _get_pdf_library_bookshelf_or_404(
        session, current_user, bookshelf_id
    )
    placement = session.exec(
        select(PdfBookshelfPlacement)
        .where(PdfBookshelfPlacement.user_id == current_user.id)
        .where(PdfBookshelfPlacement.bookshelf_id == bookshelf.id)
    ).first()
    if placement is not None:
        raise HTTPException(status_code=409, detail="只能删除空书柜")
    dynamic_placement = session.exec(
        select(LibraryBookPlacement)
        .where(LibraryBookPlacement.user_id == current_user.id)
        .where(LibraryBookPlacement.bookshelf_id == bookshelf.id)
    ).first()
    if dynamic_placement is not None:
        raise HTTPException(status_code=409, detail="只能删除空书柜")
    if session.exec(
        select(LibraryFolder).where(LibraryFolder.bookshelf_id == bookshelf.id)
    ).first() is not None:
        raise HTTPException(status_code=409, detail="只能删除空书柜")
    for grant in _fetch_resource_grants(
        session,
        bookshelf.id,
        resource_type=LIBRARY_BOOKSHELF_RESOURCE_TYPE,
    ):
        session.delete(grant)
    for setting in session.exec(
        select(PdfBookshelfViewSetting).where(
            PdfBookshelfViewSetting.bookshelf_id == bookshelf.id
        )
    ).all():
        session.delete(setting)
    session.delete(bookshelf)
    session.commit()


@router.get("", response_model=list[PdfDocumentSummary])
def list_pdf_documents(
    background_tasks: BackgroundTasks,
    bookshelf_id: str | None = Query(default=None),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    bookshelves = _ensure_pdf_library_bookshelves(session, current_user)
    selected_bookshelf, bookshelf_access = (
        _get_accessible_pdf_library_bookshelf_or_404(session, current_user, bookshelf_id)
        if bookshelf_id
        else (bookshelves[0], _build_resource_access("manager", current_user))
    )
    if not bookshelf_access.capabilities.can_manage_access:
        shared_rows = [
            (placement, document, _resolve_pdf_resource_access(session, document, current_user))
            for placement, document in _list_bookshelf_document_rows(session, selected_bookshelf)
            if _bookshelf_owner_can_reshare_pdf(session, selected_bookshelf, document)
        ]
        shared_rows = [
            (placement, document, access)
            for placement, document, access in shared_rows
            if access.capabilities.can_read
        ]
        shared_rows.sort(key=lambda row: (row[0].shelf_index, row[0].position_index))
        _ensure_pdf_metadata(session, [document for _placement, document, _access in shared_rows])
        _schedule_pdf_display_title_generation(
            background_tasks,
            session,
            [document for _placement, document, _access in shared_rows],
        )
        return [
            _serialize_pdf_summary(
                session,
                document,
                current_user=current_user,
                access=access,
                placement_user_id=selected_bookshelf.user_id,
            )
            for _placement, document, access in shared_rows
        ]

    document_access_items = _list_accessible_pdf_documents(session, current_user)
    placements = _ensure_pdf_library_memberships(
        session,
        current_user,
        [document for document, _access in document_access_items],
        bookshelves,
    )
    document_access_items = [
        (document, access)
        for document, access in document_access_items
        if placements[_pdf_resource_id(document)].bookshelf_id == selected_bookshelf.id
    ]
    document_access_items.sort(
        key=lambda item: (float(item[0].updated_at or 0.0), float(item[0].created_at or 0.0)),
        reverse=True,
    )
    _ensure_pdf_metadata(session, [document for document, _access in document_access_items])
    _schedule_pdf_display_title_generation(
        background_tasks,
        session,
        [document for document, _access in document_access_items],
    )
    return [
        _serialize_pdf_summary(session, document, current_user=current_user, access=access)
        for document, access in document_access_items
    ]


@router.put("/{pdf_id}/bookshelf", response_model=PdfBookshelfPlacementPayload)
def move_pdf_to_library_bookshelf(
    pdf_id: int,
    payload: PdfMoveToBookshelfRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, _access = _get_pdf_document_or_404(
        session, current_user, pdf_id, required_role="viewer"
    )
    target_bookshelf = _get_pdf_library_bookshelf_or_404(
        session, current_user, payload.bookshelf_id
    )
    bookshelves = _ensure_pdf_library_bookshelves(session, current_user)
    placements = _ensure_pdf_library_memberships(
        session, current_user, [document], bookshelves
    )
    placement = placements[_pdf_resource_id(document)]
    target_placements = session.exec(
        select(PdfBookshelfPlacement)
        .where(PdfBookshelfPlacement.user_id == current_user.id)
        .where(PdfBookshelfPlacement.bookshelf_id == target_bookshelf.id)
        .where(PdfBookshelfPlacement.shelf_index == 0)
    ).all()
    placement.bookshelf_id = target_bookshelf.id
    placement.folder_id = None
    placement.shelf_index = 0
    placement.position_index = max(
        (int(item.position_index or 0) for item in target_placements),
        default=-1,
    ) + 1
    placement.updated_at = time.time()
    session.add(placement)
    session.commit()
    return PdfBookshelfPlacementPayload(
        pdf_id=pdf_id,
        shelf_index=placement.shelf_index,
        position_index=placement.position_index,
        orientation=placement.orientation or "spine_vertical",
        folder_id=None,
    )


@router.put("/{pdf_id}/metadata", response_model=PdfDocumentDetail)
def update_pdf_document_metadata(
    pdf_id: int,
    payload: PdfMetadataUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, access = _get_pdf_document_or_404(
        session,
        current_user,
        pdf_id,
        required_role="editor",
    )
    display_title = _normalize_manual_pdf_display_title(payload.display_title)
    if not display_title:
        raise HTTPException(status_code=400, detail="书名不能为空")

    now = time.time()
    metadata = dict(document.metadata_json or {})
    imported_filename = str(metadata.get("imported_filename") or document.title or "未命名 PDF")
    metadata["imported_filename"] = imported_filename
    source_display_name = str(payload.source_display_name or "").strip()
    document.title = source_display_name or imported_filename
    metadata["title_naming"] = {
        "schema_version": PDF_TITLE_NAMING_SCHEMA_VERSION,
        "source_fingerprint": _pdf_title_source_fingerprint(document),
        "display_title": display_title,
        "display_author": _sanitize_pdf_display_author(payload.display_author),
        "display_subtitle": payload.display_subtitle.strip(),
        "display_translator": payload.display_translator.strip(),
        "display_edition": payload.display_edition.strip(),
        "display_volume": payload.display_volume.strip(),
        "status": "ready",
        "source": "manual",
        "model": None,
        "edited_at": now,
        "edited_by_user_id": current_user.id,
    }
    metadata["library_description"] = payload.description.strip()
    metadata["start_date"] = payload.start_date
    metadata["library_tags"] = list(dict.fromkeys(
        tag.strip() for tag in payload.tags if tag.strip()
    ))[:30]
    appearance = {
        "cover_color_override": (
            str(payload.cover_color_override or "").strip() or None
        ),
    }
    metadata["library_appearance"] = appearance
    document.metadata_json = metadata
    document.updated_at = now
    document.updated_by_user_id = current_user.id
    session.add(document)
    session.commit()
    session.refresh(document)
    return _serialize_pdf_detail(session, document, current_user=current_user, access=access)


@router.delete("/{pdf_id}/my-placement", status_code=204)
def remove_pdf_document_from_my_library(
    pdf_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document = _get_pdf_by_numeric_id_or_404(session, pdf_id)
    placement = session.exec(
        select(PdfBookshelfPlacement)
        .where(PdfBookshelfPlacement.pdf_document_id.in_(_pdf_document_ref_candidates(document)))
        .where(PdfBookshelfPlacement.user_id == current_user.id)
    ).first()
    if placement is None:
        raise HTTPException(status_code=404, detail="图书不在当前账号的书柜中")
    session.delete(placement)
    session.commit()


@router.delete("/{pdf_id}", status_code=204)
def delete_pdf_document(
    pdf_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document = _get_pdf_by_numeric_id_or_404(session, pdf_id)
    if document.owner_user_id != current_user.id and not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="只能删除自己的图书")

    reference_ids = _pdf_document_ref_candidates(document)
    hosted_path: Path | None = None
    delete_hosted_file = False
    if document.source_entry_id == PDF_HOSTED_ENTRY_ID:
        hosted_path = _resolve_hosted_pdf_path(document)
        other_reference = session.exec(
            select(PdfDocument)
            .where(PdfDocument.source_absolute_path == document.source_absolute_path)
            .where(PdfDocument.id != document.id)
        ).first()
        delete_hosted_file = other_reference is None

    related_rows = [
        *session.exec(
            select(PdfBookshelfPlacement).where(
                PdfBookshelfPlacement.pdf_document_id.in_(reference_ids)
            )
        ).all(),
        *session.exec(
            select(PdfUserState).where(PdfUserState.pdf_document_id.in_(reference_ids))
        ).all(),
        *session.exec(
            select(PdfPageNote).where(PdfPageNote.pdf_document_id.in_(reference_ids))
        ).all(),
        *session.exec(
            select(ResourceAccessGrant)
            .where(ResourceAccessGrant.resource_type == PDF_RESOURCE_TYPE)
            .where(ResourceAccessGrant.resource_id.in_(reference_ids))
        ).all(),
    ]
    for row in related_rows:
        session.delete(row)
    session.delete(document)
    session.commit()

    if delete_hosted_file and hosted_path is not None:
        try:
            hosted_path.unlink(missing_ok=True)
        except OSError:
            # The library record is already deleted. A stale content-addressed
            # blob is safer than rolling the deleted record back into view.
            pass


@router.post("/{pdf_id}/copy-to-library", response_model=PdfDocumentDetail)
def copy_pdf_to_own_library(
    pdf_id: int,
    payload: PdfBookCopyRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    """Create an independent library copy of a readable shared PDF.

    The binary is copied into the recipient's content-addressed hosted store, so
    revoking the original bookshelf share cannot invalidate the new copy.
    Notes are copied as a snapshot and remain private to the recipient.
    """
    source, source_access = _get_pdf_document_or_404(
        session, current_user, pdf_id, required_role="viewer"
    )
    if not source_access.capabilities.can_copy_to_library:
        raise HTTPException(status_code=403, detail="无权复制这本书")
    if source.owner_user_id == current_user.id:
        raise HTTPException(status_code=400, detail="自己的书无需复制")
    target_bookshelf = _get_pdf_library_bookshelf_or_404(
        session, current_user, payload.target_bookshelf_id
    )

    with _materialize_pdf_for_metadata(session, source) as source_path:
        hosted_path, size_bytes, content_hash = _copy_pdf_to_hosted_storage(
            source_path, current_user
        )
    copied = session.exec(
        select(PdfDocument)
        .where(PdfDocument.owner_user_id == current_user.id)
        .where(PdfDocument.content_hash == content_hash)
    ).first()
    if copied is None:
        copied = _create_or_update_hosted_pdf_document(
            session,
            current_user=current_user,
            title=source.title,
            hosted_path=hosted_path,
            size_bytes=size_bytes,
            content_hash=content_hash,
        )
        metadata = json.loads(json.dumps(dict(source.metadata_json or {}), ensure_ascii=False))
        metadata["copy_provenance"] = {
            "source_pdf_id": _require_pdf_numeric_id(source),
            "source_owner_user_id": source.owner_user_id,
            "copied_at": time.time(),
        }
        copied.metadata_json = metadata
    copied.updated_by_user_id = current_user.id
    copied.updated_at = time.time()
    session.add(copied)
    session.flush()

    bookshelves = _ensure_pdf_library_bookshelves(session, current_user)
    placements = _ensure_pdf_library_memberships(session, current_user, [copied], bookshelves)
    placement = placements[_pdf_resource_id(copied)]
    existing_target = session.exec(
        select(PdfBookshelfPlacement)
        .where(PdfBookshelfPlacement.user_id == current_user.id)
        .where(PdfBookshelfPlacement.bookshelf_id == target_bookshelf.id)
        .where(PdfBookshelfPlacement.shelf_index == payload.shelf_index)
        .where(PdfBookshelfPlacement.folder_id.is_(None))
    ).all()
    placement.bookshelf_id = target_bookshelf.id
    placement.folder_id = None
    placement.shelf_index = payload.shelf_index
    placement.position_index = max(
        (int(item.position_index or 0) for item in existing_target), default=-1
    ) + 1
    placement.updated_at = time.time()
    session.add(placement)

    if payload.include_notes:
        source_notes = session.exec(
            select(PdfPageNote)
            .where(PdfPageNote.pdf_document_id.in_(_pdf_document_ref_candidates(source)))
            .where(PdfPageNote.user_id == source.owner_user_id)
        ).all()
        existing_pages = {
            note.page_number
            for note in session.exec(
                select(PdfPageNote)
                .where(PdfPageNote.pdf_document_id.in_(_pdf_document_ref_candidates(copied)))
                .where(PdfPageNote.user_id == current_user.id)
            ).all()
        }
        now = time.time()
        for source_note in source_notes:
            if source_note.page_number in existing_pages:
                continue
            session.add(
                PdfPageNote(
                    pdf_document_id=_pdf_resource_id(copied),
                    user_id=current_user.id,
                    page_number=source_note.page_number,
                    content_html=source_note.content_html,
                    created_at=now,
                    updated_at=now,
                )
            )

    if payload.include_reading_progress:
        source_state = session.exec(
            select(PdfUserState)
            .where(PdfUserState.pdf_document_id.in_(_pdf_document_ref_candidates(source)))
            .where(PdfUserState.user_id == source.owner_user_id)
        ).first()
        if source_state is not None:
            copied_state = session.exec(
                select(PdfUserState)
                .where(PdfUserState.pdf_document_id.in_(_pdf_document_ref_candidates(copied)))
                .where(PdfUserState.user_id == current_user.id)
            ).first()
            if copied_state is None:
                copied_state = PdfUserState(
                    pdf_document_id=_pdf_resource_id(copied),
                    user_id=current_user.id,
                )
            copied_state.current_page = source_state.current_page
            copied_state.zoom = source_state.zoom
            copied_state.sidebar_open = source_state.sidebar_open
            copied_state.state_json = dict(source_state.state_json or {})
            copied_state.updated_at = time.time()
            session.add(copied_state)

    session.commit()
    session.refresh(copied)
    copied_access = _resolve_pdf_resource_access(session, copied, current_user)
    return _serialize_pdf_detail(
        session, copied, current_user=current_user, access=copied_access
    )


@router.put("/bookshelf-layout", response_model=list[PdfBookshelfPlacementPayload])
def update_pdf_bookshelf_layout(
    payload: PdfBookshelfLayoutUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    pdf_ids = [item.pdf_id for item in payload.placements]
    if len(pdf_ids) != len(set(pdf_ids)):
        raise HTTPException(status_code=400, detail="书柜布局包含重复 PDF")
    slots = [(item.shelf_index, item.position_index) for item in payload.placements]
    if len(slots) != len(set(slots)):
        raise HTTPException(status_code=400, detail="书柜布局包含重复位置")

    now = time.time()
    for item in payload.placements:
        document, _access = _get_pdf_document_or_404(
            session,
            current_user,
            item.pdf_id,
            required_role="viewer",
        )
        public_ref = _pdf_resource_id(document)
        placement = session.exec(
            select(PdfBookshelfPlacement)
            .where(PdfBookshelfPlacement.pdf_document_id.in_(_pdf_document_ref_candidates(document)))
            .where(PdfBookshelfPlacement.user_id == current_user.id)
        ).first()
        if placement is None:
            placement = PdfBookshelfPlacement(
                pdf_document_id=public_ref,
                user_id=current_user.id,
                created_at=now,
            )
        placement.pdf_document_id = public_ref
        if item.folder_id:
            folder = _get_owned_library_folder_or_404(
                session, current_user, item.folder_id
            )
            placement.bookshelf_id = folder.bookshelf_id
            placement.shelf_index = folder.shelf_index
        else:
            placement.shelf_index = item.shelf_index
        placement.position_index = item.position_index
        placement.orientation = item.orientation
        placement.folder_id = item.folder_id
        placement.updated_at = now
        session.add(placement)
    session.commit()
    return payload.placements


@router.put("/library-layout", response_model=list[LibraryBookshelfLayoutItemPayload])
def update_library_bookshelf_layout(
    payload: LibraryBookshelfLayoutUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    bookshelf = session.get(PdfLibraryBookshelf, payload.bookshelf_id)
    if bookshelf is None or bookshelf.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Bookshelf not found")
    resource_keys = [(item.resource_type, item.resource_id) for item in payload.items]
    if len(resource_keys) != len(set(resource_keys)):
        raise HTTPException(status_code=400, detail="书柜布局包含重复资源")
    slots = [(item.shelf_index, item.position_index) for item in payload.items]
    if len(slots) != len(set(slots)):
        raise HTTPException(status_code=400, detail="书柜布局包含重复位置")

    now = time.time()
    for item in payload.items:
        if item.resource_type == "pdf":
            try:
                pdf_id = int(item.resource_id)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail="Invalid PDF resource id") from exc
            document, _access = _get_pdf_document_or_404(
                session, current_user, pdf_id, required_role="viewer"
            )
            public_ref = _pdf_resource_id(document)
            placement = session.exec(
                select(PdfBookshelfPlacement)
                .where(PdfBookshelfPlacement.pdf_document_id.in_(_pdf_document_ref_candidates(document)))
                .where(PdfBookshelfPlacement.user_id == current_user.id)
            ).first()
            if placement is None:
                placement = PdfBookshelfPlacement(
                    pdf_document_id=public_ref,
                    user_id=current_user.id,
                    created_at=now,
                )
            placement.pdf_document_id = public_ref
            placement.bookshelf_id = bookshelf.id
            placement.folder_id = None
            placement.shelf_index = item.shelf_index
            placement.position_index = item.position_index
            placement.updated_at = now
            session.add(placement)
            continue
        if item.resource_type == "book_asset":
            asset = session.get(LibraryBookAsset, item.resource_id)
            if asset is None or asset.owner_user_id != current_user.id:
                raise HTTPException(status_code=404, detail="Book asset not found")
            placement = session.exec(
                select(LibraryBookPlacement)
                .where(LibraryBookPlacement.book_asset_id == asset.id)
                .where(LibraryBookPlacement.user_id == current_user.id)
            ).first()
            if placement is None:
                placement = LibraryBookPlacement(
                    book_asset_id=asset.id,
                    user_id=current_user.id,
                    created_at=now,
                )
            placement.bookshelf_id = bookshelf.id
            placement.folder_id = None
            placement.shelf_index = item.shelf_index
            placement.position_index = item.position_index
            placement.updated_at = now
            session.add(placement)
            continue
        folder = _get_owned_library_folder_or_404(session, current_user, item.resource_id)
        if folder.bookshelf_id != bookshelf.id:
            raise HTTPException(status_code=404, detail="Library folder not found")
        folder.shelf_index = item.shelf_index
        folder.position_index = item.position_index
        folder.updated_at = now
        session.add(folder)
    session.commit()
    return payload.items


@router.get("/{pdf_id}", response_model=PdfDocumentDetail)
def get_pdf_document(
    pdf_id: int,
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    """读取已授权 PDF 的详情；共享读取提供方负责元数据补全与兼容迁移。"""
    return read_pdf_document(pdf_id, session, current_user)


@router.get("/{pdf_id}/reading-manifest", response_model=PdfReadingManifestPayload)
def get_pdf_reading_manifest(
    pdf_id: int, session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    return pdf_reading.get_pdf_reading_manifest(pdf_id, session, current_user)


@router.get("/{pdf_id}/reading-segments", response_model=list[PdfReadingSegmentPayload])
def get_pdf_reading_segments(
    pdf_id: int, page: int = Query(ge=1), session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    parts = pdf_reading.get_pdf_reading_segments(pdf_id, page, session, current_user)
    return [{k: v for k, v in part.items() if k not in {"path", "filename"}} | {
        "url": f"/api/pdf-documents/{pdf_id}/reading-segments/{part['start']}-{part['end']}/content?revision={part['revision']}"
    } for part in parts]


@router.get("/{pdf_id}/reading-segments/{start}-{end}/content")
def get_pdf_reading_segment_content(
    pdf_id: int, start: int, end: int, revision: str, session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    path = pdf_reading.get_pdf_reading_segment_content(pdf_id, start, end, revision, session, current_user)
    return FileResponse(path=os.fspath(path), media_type="application/pdf",
                        headers={"Cache-Control": "private, max-age=2592000", "ETag": f'"{path.stem}"'})


@router.post("/{pdf_id}/content-url", response_model=PdfContentUrlResponse)
def get_pdf_content_url(
    pdf_id: int,
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    document, _access = _get_pdf_document_or_404(session, current_user, pdf_id, required_role="viewer")
    from backend.core.library.pdf_outline_sync import renew_outline_reader
    renew_outline_reader(document.id)
    session.refresh(document)  # A background write may have completed while acquiring the lease.
    token = _create_pdf_content_token(document, current_user)
    return PdfContentUrlResponse(
        url=f"/api/pdf-documents/{_require_pdf_numeric_id(document)}/content?token={token}",
        expires_in=PDF_CONTENT_TOKEN_EXPIRE_MINUTES * 60,
    )


@router.get("/{pdf_id}/download")
def download_pdf_document(
    pdf_id: int,
    request: Request,
    session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    """Stable direct download; anonymous requests must hold a viewer grant."""
    document, _access = _get_pdf_document_or_404(session, current_user, pdf_id, required_role="viewer")
    if document.source_entry_id == PDF_HOSTED_ENTRY_ID:
        target_path = _resolve_hosted_pdf_path(document)
        if not target_path.exists():
            raise HTTPException(status_code=404, detail="PDF 托管文件不存在")
        if not target_path.is_file():
            raise HTTPException(status_code=400, detail="PDF 托管路径不是文件")
        return FileResponse(
            path=os.fspath(target_path),
            media_type=document.mime_type or "application/pdf",
            filename=pdf_export_filename(document),
            content_disposition_type="attachment",
        )

    entry = session.get(UserDevice, document.source_entry_id)
    if entry is None or entry.user_id != document.owner_user_id or not entry.is_active:
        raise HTTPException(status_code=404, detail="PDF 来源设备入口不可用")
    if entry.mode == "remote":
        response = _stream_remote_pdf_content(entry, document, request)
        response.headers["content-disposition"] = _download_disposition_filename(pdf_export_filename(document))
        return response

    target_path, _resolved = resolve_request_path(None, "", absolute_path=document.source_absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="PDF 文件不存在")
    if not target_path.is_file():
        raise HTTPException(status_code=400, detail="PDF 来源不是文件")
    return FileResponse(
        path=os.fspath(target_path),
        media_type=document.mime_type or "application/pdf",
        filename=pdf_export_filename(document),
        content_disposition_type="attachment",
    )


PDF_FILE_MEDIA_TYPE = "application/vnd.codeyun.pdf-file+json"


def _hosted_pdf_content_response(request: Request, document: PdfDocument, path: Path) -> FileResponse | JSONResponse:
    file = FileResponse(
        path,
        media_type=document.mime_type or "application/pdf",
        filename=pdf_export_filename(document),
        content_disposition_type="inline",
    )
    if not (
        request.headers.get("accept") == PDF_FILE_MEDIA_TYPE
        and request.client is not None
        and request.client.host == "127.0.0.1"
        and request.url.hostname == "127.0.0.1"
        and request.headers.get("x-forwarded-for") is None
        and request.headers.get("x-forwarded-proto") is None
    ):
        return file

    # The handoff covers the canonical hosted file. Legacy and device paths
    # are served by the Python reader without exporting path metadata.
    root = get_settings().data_dir.resolve() / "pdf-documents"
    content_hash = str(document.content_hash or "")
    if not re.fullmatch(r"[0-9a-f]{64}", content_hash) or document.hash_algorithm not in (None, "", "sha256"):
        return file
    relative = Path(f"user_{document.owner_user_id}") / f"{content_hash}.pdf"
    if path != root / relative:
        return file
    try:
        file_stat = path.stat()
    except OSError:
        return file
    if not stat.S_ISREG(file_stat.st_mode):
        return file
    file.set_stat_headers(file_stat)
    return JSONResponse(
        {"path": relative.as_posix(), "size": file_stat.st_size, "mtime_ns": str(file_stat.st_mtime_ns),
         "content_type": file.headers["content-type"], "disposition": file.headers["content-disposition"],
         "modified": file.headers["last-modified"], "etag": file.headers["etag"]},
        media_type=PDF_FILE_MEDIA_TYPE,
        headers={"Cache-Control": "private, no-store", "Vary": "Accept"},
    )


@router.get("/{pdf_id}/content")
def get_pdf_content(
    pdf_id: int,
    request: Request,
    token: str = Query(...),
    session: Session = Depends(get_session),
):
    document = _decode_pdf_content_token(session, pdf_id, token)
    if document.source_entry_id == PDF_HOSTED_ENTRY_ID:
        target_path = _resolve_hosted_pdf_path(document)
        if not target_path.exists():
            raise HTTPException(status_code=404, detail="PDF 托管文件不存在")
        if not target_path.is_file():
            raise HTTPException(status_code=400, detail="PDF 托管路径不是文件")
        return _hosted_pdf_content_response(request, document, target_path)

    entry = session.get(UserDevice, document.source_entry_id)
    if entry is None or entry.user_id != document.owner_user_id or not entry.is_active:
        raise HTTPException(status_code=404, detail="PDF 来源设备入口不可用")

    if entry.mode == "remote":
        return _stream_remote_pdf_content(entry, document, request)

    target_path, _resolved = resolve_request_path(None, "", absolute_path=document.source_absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="PDF 文件不存在")
    if not target_path.is_file():
        raise HTTPException(status_code=400, detail="PDF 来源不是文件")
    return FileResponse(
        path=os.fspath(target_path),
        media_type=document.mime_type or "application/pdf",
        filename=pdf_export_filename(document),
        content_disposition_type="inline",
    )


@router.get("/{pdf_id}/pages/{page_number}/preview")
def get_pdf_page_preview(
    pdf_id: int,
    page_number: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, _access = _get_pdf_document_or_404(session, current_user, pdf_id, required_role="viewer")
    _ensure_pdf_metadata(session, [document])
    metadata = _serialize_pdf_metadata(document)
    if metadata.status != "ready" or not metadata.page_count:
        raise HTTPException(status_code=422, detail="PDF 页面信息不可用")
    if page_number < 1 or page_number > metadata.page_count:
        raise HTTPException(status_code=404, detail="PDF 页面不存在")

    preview_path = _pdf_page_preview_cache_path(document, page_number)
    if not preview_path.exists():
        try:
            with _materialize_pdf_for_metadata(session, document) as pdf_path:
                _render_pdf_page_preview(pdf_path, page_number, preview_path)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"PDF 页面预览生成失败：{str(exc)[:160]}") from exc

    return FileResponse(
        path=os.fspath(preview_path),
        media_type="image/webp",
        headers={"Cache-Control": "private, max-age=86400"},
    )


@router.put("/{pdf_id}/my-state", response_model=PdfUserStatePayload)
def update_pdf_user_state(
    pdf_id: int,
    payload: PdfUserStateUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, _access = _get_pdf_document_or_404(session, current_user, pdf_id, required_role="viewer")
    state = _get_user_state(session, document, current_user)
    now = time.time()
    if state is None:
        state = PdfUserState(
            pdf_document_id=_pdf_resource_id(document),
            user_id=current_user.id,
            created_at=now,
        )
    state.current_page = max(int(payload.current_page or 1), 1)
    state.zoom = (payload.zoom or "auto").strip() or "auto"
    state.sidebar_open = bool(payload.sidebar_open)
    state.state_json = dict(payload.state_json or {})
    state.updated_at = now
    session.add(state)
    session.commit()
    session.refresh(state)
    return _serialize_user_state(state)


@router.post("/{pdf_id}/pages/{page_number}/ocr")
def recognize_pdf_document_page(
    pdf_id: int, page_number: int, session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    from backend.core.library.pdf_ocr import recognize_pdf_page, pdf_visual_revision
    document, _ = _get_pdf_document_or_404(session, current_user, pdf_id)
    with _materialize_pdf_for_metadata(session, document) as path:
        return recognize_pdf_page(path, content_hash=pdf_visual_revision(document), page_number=page_number)


class PdfBookOcrControl(BaseModel):
    action: Literal["start", "pause", "resume", "cancel"] = "start"


PDF_SEARCH_MEDIA_TYPE = "application/vnd.codeyun.pdf-search-snapshot+json"
PDF_SEARCH_MAX_BYTES = 8 * 1024 * 1024


def _pdf_search_snapshot(scope: PdfSearchScope) -> Response | None:
    from backend.core.library.pdf_search import iter_pdf_search_blocks

    payload = {"term": scope.term, "offset": scope.offset, "scope_pages": scope.scope_pages,
               "cached_pages": len(scope.pages)}
    if not uses_safe_json_numbers(payload) or not uses_safe_json_numbers(scope.offset + 50):
        return None
    prefix = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()[:-1] + b',"pages":['
    suffix = b"]}"
    if len(prefix) + len(suffix) > PDF_SEARCH_MAX_BYTES:
        return None
    body = bytearray(prefix)
    if scope.term:
        for page, blocks in iter_pdf_search_blocks(scope):
            if not uses_safe_json_numbers(page) or not isinstance(blocks, list) or any(
                not isinstance(text, str) for text in blocks
            ):
                return None
            try:
                encoded = json.dumps((page, blocks), ensure_ascii=False, separators=(",", ":")).encode()
            except UnicodeEncodeError:
                return None
            separator = b"," if len(body) > len(prefix) else b""
            if len(body) + len(separator) + len(encoded) + len(suffix) > PDF_SEARCH_MAX_BYTES:
                return None
            body.extend(separator)
            body.extend(encoded)
    body.extend(suffix)
    return Response(bytes(body), media_type=PDF_SEARCH_MEDIA_TYPE)


@router.get("/{pdf_id}/search")
def search_pdf_document(pdf_id: int, q: str = Query(default="", max_length=120),
                        start: int = Query(default=1, ge=1), end: int | None = Query(default=None, ge=1),
                        offset: int = Query(default=0, ge=0), session: Session = Depends(get_session),
                        current_user: User | None = Depends(get_optional_current_user_from_token), *,
                        request: Request = None):
    # A new HTTP generation can run against the previous shared PDF core.
    read_scope = getattr(pdf_reading, "get_pdf_search_scope", None)
    if read_scope is None or request is None or not accepts_local_gateway_snapshot(request, PDF_SEARCH_MEDIA_TYPE):
        return pdf_reading.search_pdf_document(pdf_id, q, start, end, offset, session, current_user)
    from backend.core.library.pdf_search import render_pdf_search

    scope = read_scope(pdf_id, q, start, end, offset, session, current_user)
    return _pdf_search_snapshot(scope) or render_pdf_search(scope)


@router.get("/{pdf_id}/ocr-job")
def get_pdf_book_ocr_job(pdf_id: int, session: Session = Depends(get_session),
                         current_user: User | None = Depends(get_optional_current_user_from_token)):
    from backend.core.library.pdf_ocr_jobs import get_book_ocr_job
    document, _ = _get_pdf_document_or_404(session, current_user, pdf_id)
    return get_book_ocr_job(session, document)


@router.post("/{pdf_id}/ocr-job", status_code=202)
def control_pdf_book_ocr_job(pdf_id: int, payload: PdfBookOcrControl,
                             session: Session = Depends(get_session),
                             current_user: User = Depends(get_current_active_user)):
    from backend.core.library.pdf_ocr_jobs import control_book_ocr_job
    document, _ = _get_pdf_document_or_404(session, current_user, pdf_id, required_role="manager")
    return control_book_ocr_job(session, document, payload.action)


@router.post("/{pdf_id}/outline/reader-lease", status_code=204)
def renew_pdf_reader_lease(
    pdf_id: int, session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    from backend.core.library.pdf_outline_sync import renew_outline_reader
    document, _ = _get_pdf_document_or_404(session, current_user, pdf_id)
    renew_outline_reader(document.id)


@router.get("/{pdf_id}/outline")
def get_pdf_outline(
    pdf_id: int, session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    return pdf_reading.get_pdf_outline(pdf_id, session, current_user)


@router.get("/{pdf_id}/offline-metadata", response_model=PdfOfflineMetadataPayload)
def get_pdf_offline_metadata(
    pdf_id: int, session: Session = Depends(get_session),
    current_user: User | None = Depends(get_optional_current_user_from_token),
):
    """Whole-book offline metadata, with only this reader's notes.

    Export existing OCR text without starting recognition. The binary remains
    behind the normal content URL API; the browser verifies every PDF page and
    commits a complete package only after all assets have downloaded.
    """
    from backend.core.library.pdf_outline import read_outline
    from backend.core.library.pdf_ocr import read_cached_pdf_reading_pages, pdf_visual_revision

    document, access = _get_pdf_document_or_404(session, current_user, pdf_id, required_role="viewer")
    _ensure_pdf_metadata(session, [document])
    outline = read_outline(session, document)
    notes = []
    if current_user is not None:
        notes = session.exec(
            select(PdfPageNote)
            .where(PdfPageNote.pdf_document_id.in_(_pdf_document_ref_candidates(document)))
            .where(PdfPageNote.user_id == current_user.id)
            .order_by(PdfPageNote.page_number)
        ).all()
    pages = []
    count = int(document.metadata_json.get("page_count") or 0)
    with _materialize_pdf_for_metadata(session, document) as path:
        for start in range(1, count + 1, 24):
            pages.extend(page for page in read_cached_pdf_reading_pages(
                path, pdf_visual_revision(document), start, min(count, start + 23),
            ) if page["available"])
    return {
        "document": _serialize_pdf_detail(session, document, current_user=current_user, access=access),
        "outline": outline,
        "notes": [_serialize_page_note(document, page_number=note.page_number, note=note, can_edit=False) for note in notes],
        "reading_pages": pages,
    }


@router.put("/{pdf_id}/outline")
def update_pdf_outline(
    pdf_id: int, payload: OutlineUpdate, session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    from backend.core.library.pdf_outline import save_outline
    document, _ = _get_pdf_document_or_404(session, current_user, pdf_id, required_role="editor")
    return save_outline(session, document, payload)


class PdfOutlineEmbedRequest(BaseModel):
    revision: str


@router.post("/{pdf_id}/outline/embed")
def embed_pdf_outline(
    pdf_id: int, payload: PdfOutlineEmbedRequest, session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    from backend.core.library.pdf_outline import embed_outline
    document, _ = _get_pdf_document_or_404(session, current_user, pdf_id, required_role="manager")
    # Hosted storage belongs to the document owner, even for an authorized editor.
    owner = session.get(User, document.owner_user_id)
    return embed_outline(session, document, payload.revision, owner)


@router.get("/{pdf_id}/page-notes/{page_number}", response_model=PdfPageNotePayload)
def get_pdf_page_note(
    pdf_id: int,
    page_number: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, access = _get_pdf_document_or_404(session, current_user, pdf_id, required_role="viewer")
    normalized_page = max(int(page_number or 1), 1)
    note = _get_page_note(session, document, current_user, normalized_page)
    return _serialize_page_note(
        document,
        page_number=normalized_page,
        note=note,
        can_edit=access.capabilities.can_update_page_notes,
    )


@router.put("/{pdf_id}/page-notes/{page_number}", response_model=PdfPageNotePayload)
def update_pdf_page_note(
    pdf_id: int,
    page_number: int,
    payload: PdfPageNoteUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, access = _get_pdf_document_or_404(session, current_user, pdf_id, required_role="viewer")
    normalized_page = max(int(page_number or 1), 1)
    content_html = str(payload.content_html or "")
    note = _get_page_note(session, document, current_user, normalized_page)

    if not _page_note_has_meaningful_content(content_html):
        if note is not None:
            session.delete(note)
            session.commit()
        return _serialize_page_note(
            document,
            page_number=normalized_page,
            note=None,
            can_edit=access.capabilities.can_update_page_notes,
        )

    now = time.time()
    if note is None:
        note = PdfPageNote(
            pdf_document_id=_pdf_resource_id(document),
            user_id=current_user.id,
            page_number=normalized_page,
            created_at=now,
        )
    note.content_html = content_html
    note.updated_at = now
    session.add(note)
    session.commit()
    session.refresh(note)
    return _serialize_page_note(
        document,
        page_number=normalized_page,
        note=note,
        can_edit=access.capabilities.can_update_page_notes,
    )


@router.delete("/{pdf_id}/my-page-notes", response_model=PdfPageNotesClearResult)
def clear_my_pdf_page_notes(
    pdf_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, access = _get_pdf_document_or_404(
        session, current_user, pdf_id, required_role="viewer"
    )
    if not access.capabilities.can_update_page_notes:
        raise HTTPException(status_code=403, detail="无权清空笔记")
    notes = session.exec(
        select(PdfPageNote)
        .where(PdfPageNote.pdf_document_id.in_(_pdf_document_ref_candidates(document)))
        .where(PdfPageNote.user_id == current_user.id)
    ).all()
    for note in notes:
        session.delete(note)
    session.commit()
    return PdfPageNotesClearResult(deleted_count=len(notes))


@router.get("/{pdf_id}/access", response_model=PdfAccessResponse)
def get_pdf_access(
    pdf_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, access = _get_pdf_document_or_404(session, current_user, pdf_id, required_role="manager")
    return _build_access_response(session, document, access)


@router.put("/{pdf_id}/access", response_model=PdfAccessResponse)
def update_pdf_access(
    pdf_id: int,
    payload: PdfAccessUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    document, _access = _get_pdf_document_or_404(session, current_user, pdf_id, required_role="manager")
    _save_resource_access_grants(
        session,
        resource_id=_pdf_resource_id(document),
        payload=payload,
        current_user=current_user,
    )
    session.commit()
    access = _resolve_pdf_resource_access(session, document, current_user)
    return _build_access_response(session, document, access)


@router.get("/{pdf_id}/reading-pages")
def get_pdf_reading_pages(pdf_id: int, start: int = Query(ge=1), end: int = Query(ge=1),
                          session: Session = Depends(get_session),
                          current_user: User | None = Depends(get_optional_current_user_from_token)):
    return pdf_reading.get_pdf_reading_pages(pdf_id, start, end, session, current_user)


@router.get("/{pdf_id}/ocr-text-stats")
def get_pdf_document_text_stats(pdf_id: int, session: Session = Depends(get_session),
                                current_user: User | None = Depends(get_optional_current_user_from_token)):
    return pdf_reading.get_pdf_document_text_stats(pdf_id, session, current_user)
