"""Shared note creation and mutation rules, independent of HTTP and diary jobs.

The caller owns authorization, optimistic field checks, retries and transaction
commit/rollback. claim_note_version must precede ORM changes or side records;
inline image externalization remains with the document application. This
provider creates no scheduler, queue, worker or per-API mutable state. Both note
editing surfaces and diary helpers use these same rules across HTTP generations.
"""
from typing import Any
from fastapi import HTTPException
from sqlmodel import Session, func, or_
from sqlalchemy import update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm.attributes import flag_modified
from backend.models import NoteNode, User
from backend.schemas import NoteCreate
from backend.core.notes.access import note_to_response_dict
from backend.core.notes.semantics import (
    NOTE_CATEGORY_DEFAULT,
    NOTE_CATEGORY_UNCATEGORIZED,
    NOTE_FORM_DEFAULT,
    NOTE_KIND_DEFAULT,
    NOTE_LIFECYCLE_STAGE_DEFAULT,
    NOTE_SCENE_DEFAULT,
    NOTE_TYPE_DEFAULT,
    build_legacy_color_type_key,
    derive_legacy_semantics_from_taxonomy,
    derive_note_taxonomy_from_legacy,
    derive_primary_node_type,
    normalize_lifecycle_stage,
    normalize_note_color,
    normalize_note_form,
    normalize_note_scene,
    normalize_note_types,
)
from backend.core.notes.progress import (
    get_completion_progress_expr,
    is_default_full_completion_progress_expr,
    normalize_completion_progress_expr,
    set_completion_progress_expr,
)
from backend.core.notes.metadata_feedback import record_note_metadata_feedback_for_update
from backend.core.notes.identity import allocate_new_note_identity
from backend.core.notes.document_formats import validate_note_body
import time

def _build_note_taxonomy_fields(
    note_types: Any,
    node_type: Any,
    note_kind: Any,
    node_status: Any,
) -> dict[str, Any]:
    taxonomy = derive_note_taxonomy_from_legacy(
        note_types,
        node_type=str(node_type or NOTE_TYPE_DEFAULT).strip() or NOTE_TYPE_DEFAULT,
        note_kind=str(note_kind or NOTE_KIND_DEFAULT).strip() or NOTE_KIND_DEFAULT,
        node_status=str(node_status or "").strip() or None,
    )
    return {
        "note_categories": taxonomy["note_categories"],
        "primary_category": taxonomy["primary_category"],
        "note_form": taxonomy["note_form"],
        "note_scene": taxonomy["note_scene"],
        "lifecycle_stage": taxonomy["lifecycle_stage"],
    }


def _build_legacy_fields_from_taxonomy(
    note_categories: Any,
    primary_category: Any,
    note_form: Any,
    note_scene: Any,
    lifecycle_stage: Any,
) -> dict[str, Any]:
    normalized_primary_category = str(primary_category or "").strip()
    if not normalized_primary_category:
        normalized_primary_category = NOTE_CATEGORY_UNCATEGORIZED
    normalized_note_form = normalize_note_form(note_form, default=NOTE_FORM_DEFAULT)
    normalized_note_scene = normalize_note_scene(note_scene, default=NOTE_SCENE_DEFAULT)
    normalized_lifecycle_stage = normalize_lifecycle_stage(lifecycle_stage, default=NOTE_LIFECYCLE_STAGE_DEFAULT)
    legacy = derive_legacy_semantics_from_taxonomy(
        note_categories,
        primary_category=normalized_primary_category,
        note_form=normalized_note_form,
        note_scene=normalized_note_scene,
        lifecycle_stage=normalized_lifecycle_stage,
    )
    return {
        "note_categories": legacy["note_categories"],
        "primary_category": legacy["primary_category"],
        "note_form": legacy["note_form"],
        "note_scene": legacy["note_scene"],
        "lifecycle_stage": legacy["lifecycle_stage"],
        "note_types": legacy["note_types"],
        "node_type": legacy["node_type"],
        "note_kind": legacy["note_kind"],
        "node_status": legacy["node_status"],
    }


def _merge_existing_progress_into_custom_fields(
    custom_fields: Any,
    existing_custom_fields: Any,
) -> Any:
    existing_expr = get_completion_progress_expr(existing_custom_fields)
    if existing_expr is None:
        return custom_fields
    if get_completion_progress_expr(custom_fields) is not None:
        return custom_fields
    return set_completion_progress_expr(custom_fields, existing_expr)


def _apply_completion_progress_expr_to_note_data(
    note_data: dict[str, Any],
    existing_custom_fields: Any,
) -> dict[str, Any]:
    next_data = dict(note_data)

    if "custom_fields" in next_data:
        next_data["custom_fields"] = _merge_existing_progress_into_custom_fields(
            next_data.get("custom_fields"),
            existing_custom_fields,
        )

    if "completion_progress_expr" in next_data:
        expr = normalize_completion_progress_expr(next_data.pop("completion_progress_expr"))
        target_custom_fields = next_data.get("custom_fields", existing_custom_fields)
        next_data["custom_fields"] = set_completion_progress_expr(target_custom_fields, expr)

    return next_data


def serialize_note_read(
    note: NoteNode,
    current_user: User,
    **extra_fields: Any,
) -> dict[str, Any]:
    return note_to_response_dict(note, current_user, **extra_fields)


NOTE_HISTORY_FIELD_MAP = {
    "node_type": "n",
    "note_types": "nt",
    "note_kind": "nk",
    "node_status": "s",
    "title": "t",
    "weight": "w",
    "content": "c",
    "private_level": "p",
    "color": "cl",
    "weight_mode": "wm",
}


NOTE_HISTORY_NON_MERGEABLE_FIELDS = {"node_type", "note_types", "note_kind", "node_status", "weight_mode"}


def prepare_note_update(db_note: NoteNode, raw_note_data: dict[str, Any]) -> dict[str, Any]:
    # Format is chosen at creation; a format change requires explicit conversion.
    if "format_type" in raw_note_data and raw_note_data["format_type"] != db_note.format_type:
        raise HTTPException(status_code=422, detail="正文格式不能直接切换，请创建对应格式的新文档")
    if "content" in raw_note_data:
        try:
            validate_note_body(db_note.format_type, raw_note_data["content"])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    note_data = _apply_completion_progress_expr_to_note_data(raw_note_data, db_note.custom_fields)
    uses_new_taxonomy_input = bool({
        "note_categories",
        "primary_category",
        "note_form",
        "note_scene",
        "lifecycle_stage",
    } & set(note_data.keys()))
    uses_legacy_taxonomy_input = bool({
        "note_types",
        "node_type",
        "note_kind",
        "node_status",
        "color",
    } & set(note_data.keys()))

    if uses_new_taxonomy_input:
        effective_categories = note_data.get("note_categories", db_note.note_categories)
        if "primary_category" in note_data:
            effective_primary_category = note_data.get("primary_category")
        elif isinstance(effective_categories, list) and len(effective_categories) == 0 and db_note.primary_category is None:
            effective_primary_category = NOTE_CATEGORY_UNCATEGORIZED
        else:
            effective_primary_category = db_note.primary_category or NOTE_CATEGORY_DEFAULT
        effective_note_form = note_data.get("note_form", db_note.note_form or NOTE_FORM_DEFAULT)
        effective_note_scene = note_data.get("note_scene", db_note.note_scene or db_note.note_kind or NOTE_SCENE_DEFAULT)
        effective_lifecycle_stage = note_data.get("lifecycle_stage", db_note.lifecycle_stage or db_note.node_status or NOTE_LIFECYCLE_STAGE_DEFAULT)
        note_data.update(_build_legacy_fields_from_taxonomy(
            effective_categories,
            effective_primary_category,
            effective_note_form,
            effective_note_scene,
            effective_lifecycle_stage,
        ))
    elif "note_types" in note_data:
        fallback_type = note_data.get("node_type") or db_note.node_type or NOTE_TYPE_DEFAULT
        normalized_note_types = normalize_note_types(note_data.get("note_types"), fallback_type=fallback_type)
        next_color = note_data.get("color", db_note.color)
        normalized_note_color = normalize_note_color(next_color)
        if normalized_note_color and (
            not note_data.get("note_types")
            or (
                len(normalized_note_types) == 1
                and normalized_note_types[0].get("key") == fallback_type
                and int(normalized_note_types[0].get("weight", 0)) == 100
            )
        ):
            legacy_color_type_key = build_legacy_color_type_key(normalized_note_color)
            if legacy_color_type_key:
                normalized_note_types = [{"key": legacy_color_type_key, "weight": 100}]
        note_data["note_types"] = normalized_note_types
        note_data["node_type"] = derive_primary_node_type(normalized_note_types, fallback_type=fallback_type)
    elif "node_type" in note_data:
        replacement_type = note_data.get("node_type") or NOTE_TYPE_DEFAULT
        normalized_note_types = normalize_note_types([], fallback_type=replacement_type)
        note_data["note_types"] = normalized_note_types
        note_data["node_type"] = derive_primary_node_type(normalized_note_types, fallback_type=replacement_type)

    if "color" in note_data:
        note_data["color"] = normalize_note_color(note_data.get("color"))
    elif db_note.color:
        normalized_note_color = normalize_note_color(db_note.color)
        fallback_type = db_note.node_type or NOTE_TYPE_DEFAULT
        existing_note_types = normalize_note_types(db_note.note_types, fallback_type=fallback_type)
        if normalized_note_color and len(existing_note_types) == 1:
            only_type = existing_note_types[0]
            if only_type.get("key") == fallback_type and int(only_type.get("weight", 0)) == 100:
                legacy_color_type_key = build_legacy_color_type_key(normalized_note_color)
                if legacy_color_type_key:
                    note_data["note_types"] = [{"key": legacy_color_type_key, "weight": 100}]
                    note_data["node_type"] = legacy_color_type_key

    if not uses_new_taxonomy_input and uses_legacy_taxonomy_input:
        effective_note_types = note_data.get("note_types", db_note.note_types)
        effective_node_type = note_data.get("node_type", db_note.node_type)
        effective_note_kind = note_data.get("note_kind", db_note.note_kind)
        effective_node_status = note_data.get("node_status", db_note.node_status)
        note_data.update(_build_note_taxonomy_fields(
            effective_note_types,
            effective_node_type,
            effective_note_kind,
            effective_node_status,
        ))

    requested_stage = raw_note_data.get("lifecycle_stage", raw_note_data.get("node_status"))
    if normalize_lifecycle_stage(requested_stage, default="") == "done":
        target_custom_fields = note_data.get("custom_fields", db_note.custom_fields)
        if is_default_full_completion_progress_expr(get_completion_progress_expr(target_custom_fields)):
            # Done already means 1.00.  Drop legacy/default values that only
            # repeat that fact, while preserving informative formulas such as
            # 24/392 or any partial progress expression.
            note_data["custom_fields"] = set_completion_progress_expr(target_custom_fields, None)
    return note_data


def append_note_history(db_note: NoteNode, note_data: dict[str, Any], now_ts: int) -> bool:
    if db_note.history is None:
        db_note.history = []

    touched_history = False
    one_hour = 3600

    for field, new_val in note_data.items():
        if field not in NOTE_HISTORY_FIELD_MAP:
            continue

        old_val = getattr(db_note, field)
        if old_val == new_val:
            continue

        f_code = NOTE_HISTORY_FIELD_MAP[field]
        last_entry = None
        for entry in reversed(db_note.history):
            if entry.get("f") == f_code:
                last_entry = entry
                break

        is_mergeable = False
        if last_entry and (now_ts - last_entry["ts"]) < one_hour and field not in NOTE_HISTORY_NON_MERGEABLE_FIELDS:
            is_mergeable = True

        if is_mergeable:
            if field == "content":
                old_len = len(old_val) if old_val else 0
                new_len = len(new_val) if new_val else 0
                diff = new_len - old_len
                try:
                    current_delta = int(last_entry["v"].replace("+", ""))
                except Exception:
                    current_delta = 0
                last_entry["v"] = f"{current_delta + diff:+d}"
            else:
                last_entry["v"] = new_val
            last_entry["ts"] = now_ts
        else:
            value_to_log = new_val
            if field == "content":
                old_len = len(old_val) if old_val else 0
                new_len = len(new_val) if new_val else 0
                value_to_log = f"{new_len - old_len:+d}"
            db_note.history.append({"ts": now_ts, "f": f_code, "v": value_to_log})

        touched_history = True

    if touched_history:
        flag_modified(db_note, "history")

    return touched_history


def record_note_feedback(
    session: Session,
    *,
    note: NoteNode,
    updates: dict[str, Any],
    source_kind: str,
    source_ref_id: str | None = None,
) -> None:
    try:
        record_note_metadata_feedback_for_update(
            session,
            note=note,
            updates=updates,
            source_kind=source_kind,
            source_ref_id=source_ref_id,
        )
    except Exception as exc:
        print(f"Failed to record note metadata feedback: {exc}")


def _active_note_condition():
    return or_(NoteNode.deleted_at.is_(None), NoteNode.deleted_at <= 0)


def build_note_node(note: NoteCreate, owner_id: int, session: Session) -> NoteNode:
    """Validate and build a new note with a freshly allocated identity, uncommitted.

    Public for providers (e.g. note documents) that must create a note inside a
    larger transaction; the caller adds, commits or rolls back the session.
    """
    try:
        validate_note_body(note.format_type, note.content)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    normalized_note_color = normalize_note_color(note.color)
    normalized_custom_fields = _apply_completion_progress_expr_to_note_data(
        {
            "custom_fields": note.custom_fields,
            "completion_progress_expr": note.completion_progress_expr,
        },
        [],
    ).get("custom_fields", note.custom_fields)
    uses_new_taxonomy_input = bool({
        "note_categories",
        "primary_category",
        "note_form",
        "note_scene",
        "lifecycle_stage",
    } & set(note.model_fields_set))

    if uses_new_taxonomy_input:
        taxonomy_fields = _build_legacy_fields_from_taxonomy(
            note.note_categories,
            note.primary_category,
            note.note_form or NOTE_FORM_DEFAULT,
            note.note_scene or note.note_kind or NOTE_SCENE_DEFAULT,
            note.lifecycle_stage or note.node_status or NOTE_LIFECYCLE_STAGE_DEFAULT,
        )
        normalized_note_types = normalize_note_types(taxonomy_fields["note_types"], fallback_type=taxonomy_fields["node_type"])
        primary_node_type = str(taxonomy_fields["node_type"] or NOTE_TYPE_DEFAULT).strip() or NOTE_TYPE_DEFAULT
        effective_note_kind = str(taxonomy_fields["note_kind"] or NOTE_KIND_DEFAULT).strip() or NOTE_KIND_DEFAULT
        effective_node_status = str(taxonomy_fields["node_status"] or NOTE_LIFECYCLE_STAGE_DEFAULT).strip() or NOTE_LIFECYCLE_STAGE_DEFAULT
    else:
        uses_legacy_taxonomy_input = bool({
            "note_types",
            "node_type",
            "color",
        } & set(note.model_fields_set))
        normalized_note_types = normalize_note_types(note.note_types, fallback_type=note.node_type or NOTE_TYPE_DEFAULT)
        fallback_type = note.node_type or NOTE_TYPE_DEFAULT
        if uses_legacy_taxonomy_input and normalized_note_color and (
            not note.note_types
            or (
                len(normalized_note_types) == 1
                and normalized_note_types[0].get("key") == fallback_type
                and int(normalized_note_types[0].get("weight", 0)) == 100
            )
        ):
            legacy_color_type_key = build_legacy_color_type_key(normalized_note_color)
            if legacy_color_type_key:
                normalized_note_types = [{"key": legacy_color_type_key, "weight": 100}]
        primary_node_type = derive_primary_node_type(normalized_note_types, fallback_type=note.node_type or NOTE_TYPE_DEFAULT)
        effective_note_kind = note.note_kind or NOTE_KIND_DEFAULT
        effective_node_status = note.node_status or NOTE_LIFECYCLE_STAGE_DEFAULT
        taxonomy_fields = _build_note_taxonomy_fields(
            normalized_note_types,
            primary_node_type,
            effective_note_kind,
            effective_node_status,
        ) if uses_legacy_taxonomy_input else _build_legacy_fields_from_taxonomy(
            [],
            NOTE_CATEGORY_UNCATEGORIZED,
            NOTE_FORM_DEFAULT,
            effective_note_kind,
            effective_node_status,
        )
        if not uses_legacy_taxonomy_input:
            normalized_note_types = normalize_note_types(
                taxonomy_fields["note_types"],
                fallback_type=taxonomy_fields["node_type"],
            )
            primary_node_type = str(taxonomy_fields["node_type"] or NOTE_TYPE_DEFAULT).strip() or NOTE_TYPE_DEFAULT
    current_time = time.time()
    note_identity = allocate_new_note_identity(session)
    db_note = NoteNode(
        id=note_identity.primary_id,
        numeric_id=note_identity.numeric_id,
        legacy_id=note_identity.legacy_id,
        user_id=owner_id,
        title=note.title,
        content=note.content,
        format_type=note.format_type,
        weight=note.weight,
        node_type=primary_node_type,
        note_types=normalized_note_types,
        note_categories=taxonomy_fields["note_categories"],
        primary_category=taxonomy_fields["primary_category"],
        note_form=taxonomy_fields["note_form"],
        note_kind=effective_note_kind,
        note_scene=taxonomy_fields["note_scene"],
        node_status=effective_node_status,
        lifecycle_stage=taxonomy_fields["lifecycle_stage"],
        color=normalized_note_color,
        weight_mode=note.weight_mode,
        private_level=note.private_level,
        custom_fields=normalized_custom_fields,
        # parent_id=note.parent_id, # Deprecated
        created_at=current_time,
        updated_at=current_time,
        start_at=note.start_at if note.start_at is not None else current_time,
        history=[]
    )
    return db_note


def claim_note_version(session: Session, note: NoteNode, read_version: int) -> bool:
    """Atomically advance an active note from `read_version`; False if it moved.

    Public mutation primitive shared by every note-body save surface. Call it
    after field checks and before any ORM change or side record; on False the
    caller rolls back, re-reads and rechecks. A lock timeout counts as a miss.
    """
    try:
        return session.execute(
            update(NoteNode)
            .where(
                NoteNode.id == note.id,
                _active_note_condition(),
                func.coalesce(NoteNode.version, 1) == read_version,
            )
            .values(version=max(read_version, 1) + 1)
            .execution_options(synchronize_session=False)
        ).rowcount == 1
    except OperationalError:
        return False



def stage_note_update(session: Session, note: NoteNode, request: Any, *, source_kind: str) -> dict[str, Any] | None:
    """Stage one authorized save attempt without committing or broadcasting.

    Return None on a lost version claim; caller must rollback, reload and
    reauthorize before retrying. An empty dict is a successful no-op request.
    Field conflicts rollback and raise the existing 409 contract. History and
    feedback are written only after claiming, in the caller's transaction.
    Attachments, diary aggregation and other side records remain in that same
    transaction; this operation never executes them or repeats external work.
    """
    from backend.core.resources.optimistic_mutation import changed_fields_from_request, stale_field_conflicts

    updates = changed_fields_from_request(request.model_dump(exclude_unset=True))
    version = int(note.version or 1)
    if request.expected_fields is not None or (request.base_version is not None and version != int(request.base_version)):
        guarded_updates = dict(updates)
        expected_fields = request.expected_fields
        if "completion_progress_expr" in guarded_updates:
            # Progress is a public semantic field stored inside custom_fields,
            # not an ORM attribute. Guard its actual storage before preparing it.
            has_custom_fields = "custom_fields" in guarded_updates
            expr = guarded_updates.pop("completion_progress_expr")
            guarded_updates["custom_fields"] = set_completion_progress_expr(
                guarded_updates.get("custom_fields", note.custom_fields), expr)
            if expected_fields is not None:
                expected_fields = dict(expected_fields)
                if "completion_progress_expr" in expected_fields and not has_custom_fields:
                    expected_fields.setdefault("custom_fields", set_completion_progress_expr(
                        note.custom_fields, expected_fields["completion_progress_expr"]))
                expected_fields.pop("completion_progress_expr", None)
        conflicts = stale_field_conflicts(note, guarded_updates, expected_fields)
        if conflicts:
            session.rollback()
            raise HTTPException(status_code=409, detail={
                "message": "文档中本次编辑的字段已发生变化，请合并后重试",
                "conflicting_fields": conflicts,
                "current_version": version,
            })
    data = prepare_note_update(note, updates)
    if data and not claim_note_version(session, note, version):
        return None
    append_note_history(note, data, int(time.time()))
    record_note_feedback(session, note=note, updates=data, source_kind=source_kind)
    for key, value in data.items():
        setattr(note, key, value)
    if data:
        note.version = max(version, 1) + 1
    note.updated_at = time.time()
    session.add(note)
    return data
