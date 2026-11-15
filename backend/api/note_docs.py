"""Replaceable document HTTP adapter; shared application and sockets stay hosted."""
from __future__ import annotations
from backend.core.notes.documents import (
    AccessCapability,
    DOCUMENT_FORMATS,
    EXTERNALIZE_IMAGE_SOURCES,
    NOTE_DOC_RESOURCE_TYPE,
    NOTE_DOC_SAVE_ATTEMPTS,
    NoteDocAccessCapabilities,
    NoteDocCreateRequest,
    NoteDocDetail,
    NoteDocInheritedGrantItem,
    NoteDocInheritedGraph,
    NoteDocResourceAccess,
    NoteDocResourceAccessGrantItem,
    NoteDocResourceAccessGrantUpdate,
    NoteDocResourceAccessResponse,
    NoteDocResourceAccessUpdateRequest,
    NoteDocUpdateRequest,
    PLATE_SCHEMA,
    RESOURCE_ACCESS_ROLES,
    RESOURCE_ACCESS_ROLE_RANK,
    RESOURCE_ACCESS_SUBJECT_ANONYMOUS,
    RESOURCE_ACCESS_SUBJECT_AUTHENTICATED,
    RESOURCE_ACCESS_SUBJECT_USER,
    _broadcast_note_resource_update,
    _build_inherited_fields,
    _build_resource_access,
    _build_resource_access_response,
    _build_resource_subject_key,
    _collect_custom_fields_from_note,
    _current_user_subject_keys,
    _fetch_resource_grants,
    _get_note_by_ref_or_404,
    _is_numeric_note_ref,
    _is_superuser_or_owner,
    _normalize_resource_role,
    _public_note_ref,
    _require_note_legacy_id,
    _require_note_public_id,
    _require_note_resource_id,
    _require_resource_access,
    _resolve_doc_resource_access,
    _resolve_subject_grant_role,
    _resource_role_allows,
    _save_resource_access_grants,
    _serialize_access_grants,
    _serialize_doc_note_detail,
    _serialize_inherited_grants,
    apply_note_doc_update,
    build_note_doc,
    build_plate_note_doc,
    get_note_doc,
    note_doc_access,
    note_doc_grants,
    plate_envelope,
    plate_value,
    public_note_doc_id,
    require_note_doc,
    serialize_note_doc,
)


from fastapi import APIRouter, Depends
from sqlmodel import Session

from backend.core.access.auth import get_current_active_user, get_optional_current_user_from_token
from backend.db import get_session
from backend.models import User


router = APIRouter()

@router.post("/", response_model=NoteDocDetail)
def create_note_doc(
    body: NoteDocCreateRequest,
    current_user: User = Depends(get_current_active_user),
    session: Session = Depends(get_session),
):
    """Create an independent document (Plate by default), owned by and private to the caller."""
    note = build_note_doc(session, current_user, title=body.title, format_type=body.format_type, content=body.content)
    session.commit()
    session.refresh(note)
    return serialize_note_doc(session, note, current_user)


@router.get("/{note_ref}", response_model=NoteDocDetail)
async def read_note_doc(
    note_ref: str,
    current_user: User | None = Depends(get_optional_current_user_from_token),
    session: Session = Depends(get_session),
):
    """读取授权文档；HTTP 更新保留宿主持有的通知连接。"""
    note = _get_note_by_ref_or_404(session, note_ref)
    access = _resolve_doc_resource_access(session, note, current_user)
    _require_resource_access(access, "viewer")
    return _serialize_doc_note_detail(session, note, current_user=current_user, access=access)


@router.put("/{note_ref}", response_model=NoteDocDetail)
def update_note_doc(
    note_ref: str,
    note_in: NoteDocUpdateRequest,
    current_user: User = Depends(get_current_active_user),
    session: Session = Depends(get_session),
):
    note = _get_note_by_ref_or_404(session, note_ref)
    access = _resolve_doc_resource_access(session, note, current_user)
    _require_resource_access(access, "editor")
    note = apply_note_doc_update(session, note, note_in, current_user)

    next_access = _resolve_doc_resource_access(session, note, current_user)
    return _serialize_doc_note_detail(session, note, current_user=current_user, access=next_access)


@router.get("/{note_ref}/access", response_model=NoteDocResourceAccessResponse)
def read_note_doc_access(
    note_ref: str,
    current_user: User = Depends(get_current_active_user),
    session: Session = Depends(get_session),
):
    note = _get_note_by_ref_or_404(session, note_ref)
    access = _resolve_doc_resource_access(session, note, current_user)
    _require_resource_access(access, "manager")
    return _build_resource_access_response(session, note, access)


@router.put("/{note_ref}/access", response_model=NoteDocResourceAccessResponse)
def update_note_doc_access(
    note_ref: str,
    payload: NoteDocResourceAccessUpdateRequest,
    current_user: User = Depends(get_current_active_user),
    session: Session = Depends(get_session),
):
    note = _get_note_by_ref_or_404(session, note_ref)
    access = _resolve_doc_resource_access(session, note, current_user)
    _require_resource_access(access, "manager")
    _save_resource_access_grants(session, note=note, payload=payload, current_user=current_user)
    session.commit()
    next_access = _resolve_doc_resource_access(session, note, current_user)
    return _build_resource_access_response(session, note, next_access)
