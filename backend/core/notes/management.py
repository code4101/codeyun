"""Owner-authorized note saves shared by HTTP and diary maintenance.

Owns retries, diary aggregation, commit and notification; mutations owns the
version claim and staged changes. No scheduler or task is created at import.
"""
from backend.core.notes.mutations import (
    stage_note_update,
    _active_note_condition,
    serialize_note_read as _serialize_note_read,
)
import anyio
from fastapi import HTTPException
from sqlmodel import Session, select
from sqlalchemy import text
from backend.models import NoteNode, User
from backend.schemas import NoteUpdate
from backend.core.notes.semantics import NOTE_CATEGORY_DEFAULT
from backend.core.notes.refs import note_public_id
from backend.core.runtime.websocket_connections import manager as ws_manager
import time

def _is_numeric_note_ref(value: str) -> bool:
    text = str(value or "").strip()
    return bool(text) and text.isdecimal()


def _note_public_id(note: NoteNode) -> str:
    return note_public_id(note)


def _note_resource_update_room(note_ref: str) -> str:
    return f"resource:note:{note_ref}"


def _broadcast_note_resource_update(
    note: NoteNode,
    *,
    updated_by_user_id: int | None = None,
    mutation_id: str | None = None,
    client_instance_id: str | None = None,
    source_kind: str = "system",
) -> None:
    public_ref = _note_public_id(note)
    message = {
        "type": "resource-updated",
        "resource_type": "note",
        "resource_id": public_ref,
        "version": int(note.version or 1),
        "updated_at": float(note.updated_at or time.time()),
        "updated_by_user_id": updated_by_user_id,
        "mutation_id": mutation_id,
        "client_instance_id": client_instance_id,
        "source_kind": source_kind,
    }
    try:
        anyio.from_thread.run(ws_manager.broadcast, _note_resource_update_room(public_ref), message)
    except RuntimeError:
        pass


def _get_accessible_note(
    note_id: str,
    current_user: User,
    session: Session,
    *,
    include_deleted: bool = False,
) -> NoteNode | None:
    normalized_id = str(note_id or "").strip()
    if not _is_numeric_note_ref(normalized_id):
        return None
    query = select(NoteNode).where(NoteNode.numeric_id == int(normalized_id))
    if not current_user.is_superuser:
        query = query.where(NoteNode.user_id == current_user.id)
    if not include_deleted:
        query = query.where(_active_note_condition())
    return session.exec(query).first()


NOTE_SAVE_ATTEMPTS = 4


def save_note(
    note_id: str,
    note_in: NoteUpdate,
    current_user: User,
    session: Session
):
    """
    Update a note.

    Same field-level optimistic rules as /api/note-docs, with the same atomic
    version claim (claim_note_version), so saves from either surface cannot
    overwrite each other. A lost claim discards the attempt and rechecks fields.
    """
    from backend.core.notes.diary_management import (
        _get_custom_field_value, CODEX_DIARY_DATE_FIELD, _reaggregate_codex_diary_category_notes,
    )
    from backend.core.notes.lingnet_diary import SOURCE_FIELD

    for _attempt in range(NOTE_SAVE_ATTEMPTS):
        anchor_dependents = []
        db_note = _get_accessible_note(note_id, current_user, session)
        if not db_note:
            raise HTTPException(status_code=404, detail="Note not found")
        previous_primary_category = str(db_note.primary_category or NOTE_CATEGORY_DEFAULT)
        note_data = stage_note_update(session, db_note, note_in, source_kind="manual_update", anchor_dependents=anchor_dependents)
        if note_data is not None:
            break
        session.rollback()
        session.expire_all()
    else:
        raise HTTPException(status_code=409, detail="文档更新频繁，请稍后重试")
    response_note = db_note
    if (str(db_note.primary_category or NOTE_CATEGORY_DEFAULT) != previous_primary_category
            and note_in.model_fields_set & {"note_categories", "primary_category", "note_types", "node_type"}
            and "weight" not in note_in.model_fields_set
            and not _get_custom_field_value(db_note.custom_fields, SOURCE_FIELD)):
        diary_date = _get_custom_field_value(db_note.custom_fields, CODEX_DIARY_DATE_FIELD)
        if isinstance(diary_date, str) and diary_date.strip():
            session.flush()
            response_note, _absorbed_note_ids = _reaggregate_codex_diary_category_notes(
                session,
                user_id=db_note.user_id,
                diary_date=diary_date.strip(),
                category_key=str(db_note.primary_category or NOTE_CATEGORY_DEFAULT),
            )
            response_note = response_note or db_note
    session.commit()
    session.refresh(response_note)
    if note_data:
        _broadcast_note_resource_update(
            response_note,
            updated_by_user_id=current_user.id,
            mutation_id=note_in.mutation_id,
            client_instance_id=note_in.client_instance_id,
            source_kind="user",
        )
    for child in anchor_dependents:
        _broadcast_note_resource_update(child, source_kind="anchor-category")
    if note_data and "weight" in note_data:
        _trigger_anchor_jobs_after_save(response_note, session)
    return _serialize_note_read(response_note, current_user)


def _trigger_anchor_jobs_after_save(note: NoteNode, session: Session) -> None:
    """Fire-and-forget anchor background jobs based on the note's new weight."""
    try:
        from backend.core.notes.anchor_category import (
            enqueue_anchor_color_generation,
            enqueue_anchor_sweep,
            enqueue_anchor_category_assign,
            register_anchor_as_category,
            ANCHOR_RGB_FIELD,
            ANCHOR_CATEGORY_KEY_FIELD,
            _get_custom_field,
        )
        db_bind = session.get_bind()
        w = int(note.weight or 0)
        if w >= 2:
            # Register self as palette entry synchronously (fast, no AI call).
            register_anchor_as_category(session, note)
            session.commit()
            # Generate AI color if not already present.
            if _get_custom_field(note, ANCHOR_RGB_FIELD) is None:
                enqueue_anchor_color_generation(str(note.id), db_bind)
            # Sweep nearby unmatched weight==1 notes.
            enqueue_anchor_sweep(str(note.id), int(note.user_id), db_bind)
        elif w == 1:
            if _get_custom_field(note, ANCHOR_CATEGORY_KEY_FIELD) is None:
                enqueue_anchor_category_assign(str(note.id), int(note.user_id), db_bind)
    except Exception:
        pass  # anchor jobs are best-effort; never block the HTTP response
