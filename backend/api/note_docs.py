from __future__ import annotations

import json
import time
import anyio
from typing import Any, Callable, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlmodel import Session, func, or_, select

from backend.api.notes import (
    _append_note_history,
    claim_note_version,
    _prepare_note_update_data,
    _record_note_metadata_feedback_safely,
    _serialize_note_read,
)
from backend.core.access import resource_access
from backend.core.access.auth import get_current_active_user, get_optional_current_user_from_token
from backend.core.project_graph import document_access as graph_document_access
from backend.core.notes.refs import load_notes_by_refs, note_public_id, note_ref_aliases
from backend.core.notes.progress import is_note_system_custom_field_key
from backend.core.optimistic_mutation import changed_fields_from_request, stale_field_conflicts
from backend.core.resources.inline_images import externalize_plate_content
from backend.db import get_session
from backend.models import NoteEdge, NoteNode, ResourceAccessGrant, User
from backend.schemas import NoteRead
from backend.core.resources.identity import RESOURCE_TYPE_NOTE
from backend.api.websocket_manager import manager as ws_manager


router = APIRouter()

NOTE_DOC_RESOURCE_TYPE = RESOURCE_TYPE_NOTE
RESOURCE_ACCESS_ROLES = ("deny", "viewer", "editor", "manager")
# Functions a document shows are 查看/编辑; 下载 rides with 查看 (see resource_access).
AccessCapability = Literal["view", "download", "edit", "manage"]
RESOURCE_ACCESS_ROLE_RANK = {"deny": 0, "viewer": 1, "editor": 2, "manager": 3}
RESOURCE_ACCESS_SUBJECT_ANONYMOUS = "anonymous"
RESOURCE_ACCESS_SUBJECT_USER = "user"
# Every signed-in user (注册用户); like anonymous, one shared key per document.
RESOURCE_ACCESS_SUBJECT_AUTHENTICATED = "authenticated"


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
    public_ref = _public_note_ref(note)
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


class NoteDocAccessCapabilities(BaseModel):
    can_read: bool = False
    can_edit_content: bool = False
    can_manage_access: bool = False


class NoteDocResourceAccess(BaseModel):
    role: Literal["none", "deny", "viewer", "editor", "manager"] = "none"
    capabilities: NoteDocAccessCapabilities = Field(default_factory=NoteDocAccessCapabilities)


class NoteDocDetail(NoteRead):
    access: NoteDocResourceAccess


class NoteDocUpdateRequest(BaseModel):
    base_version: Optional[int] = Field(default=None, ge=1)
    expected_fields: Optional[dict[str, Any]] = None
    mutation_id: Optional[str] = Field(default=None, max_length=128)
    client_instance_id: Optional[str] = Field(default=None, max_length=128)
    title: Optional[str] = None
    content: Optional[str] = None
    weight: Optional[int] = None
    start_at: Optional[float] = None
    note_categories: Optional[list[dict[str, Any]]] = None
    primary_category: Optional[str] = None
    note_form: Optional[str] = None
    note_scene: Optional[str] = None
    lifecycle_stage: Optional[str] = None
    color: Optional[str] = None
    private_level: Optional[int] = None
    custom_fields: Optional[list[list[Any]]] = None
    completion_progress_expr: Optional[str] = None


class NoteDocResourceAccessGrantItem(BaseModel):
    subject_type: Literal["anonymous", "authenticated", "user"]
    subject_key: str
    subject_user_id: Optional[int] = None
    username: str = ""
    nickname: str = ""
    role: Literal["deny", "viewer", "editor", "manager"]
    capabilities: list[AccessCapability] = Field(default_factory=list)


class NoteDocResourceAccessGrantUpdate(BaseModel):
    """Old clients send ``role``; new ones may send ``capabilities`` (the role is then derived).
    Both columns are written either way."""
    subject_type: Literal["anonymous", "authenticated", "user"]
    username: Optional[str] = None
    subject_user_id: Optional[int] = None
    role: Literal["none", "deny", "viewer", "editor", "manager"] = "none"
    capabilities: Optional[list[AccessCapability]] = None


class NoteDocResourceAccessUpdateRequest(BaseModel):
    grants: list[NoteDocResourceAccessGrantUpdate] = Field(default_factory=list)


class NoteDocInheritedGraph(BaseModel):
    id: str
    title: str


class NoteDocInheritedGrantItem(BaseModel):
    """A grant lent by graphs referencing the document; own grants override it per subject."""
    subject_type: Literal["anonymous", "authenticated", "user"]
    subject_key: str
    subject_user_id: Optional[int] = None
    username: str = ""
    nickname: str = ""
    role: Literal["viewer", "editor"]
    capabilities: list[AccessCapability] = Field(default_factory=list)
    graphs: list[NoteDocInheritedGraph] = Field(default_factory=list)


class NoteDocResourceAccessResponse(BaseModel):
    resource_type: Literal["note"] = NOTE_DOC_RESOURCE_TYPE
    resource_id: int
    public_id: int
    access: NoteDocResourceAccess
    grants: list[NoteDocResourceAccessGrantItem] = Field(default_factory=list)
    inherited_grants: list[NoteDocInheritedGrantItem] = Field(default_factory=list)


def _is_numeric_note_ref(value: str) -> bool:
    text = str(value or "").strip()
    return bool(text) and text.isdecimal()


def _get_note_by_ref_or_404(session: Session, note_ref: str) -> NoteNode:
    normalized_ref = str(note_ref or "").strip()
    if not _is_numeric_note_ref(normalized_ref):
        raise HTTPException(status_code=404, detail="文档不存在")

    query = (
        select(NoteNode)
        .where(NoteNode.numeric_id == int(normalized_ref))
        .where(or_(NoteNode.deleted_at.is_(None), NoteNode.deleted_at <= 0))
    )
    note = session.exec(query).first()
    if note is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    return note


def _require_note_resource_id(note: NoteNode) -> str:
    return _public_note_ref(note)


def _require_note_public_id(note: NoteNode) -> int:
    numeric_id = int(note.numeric_id or 0)
    if numeric_id <= 0:
        raise HTTPException(status_code=500, detail="文档资源编号缺失")
    return numeric_id


def _require_note_legacy_id(note: NoteNode) -> str:
    note_id = str(getattr(note, "legacy_id", None) or note.id or "").strip()
    if not note_id:
        raise HTTPException(status_code=500, detail="文档内部 ID 缺失")
    return note_id


def _public_note_ref(note: NoteNode) -> str:
    if note.numeric_id is not None and int(note.numeric_id) > 0:
        return str(note.numeric_id)
    note_id = str(getattr(note, "legacy_id", None) or note.id or "").strip()
    if not note_id:
        raise HTTPException(status_code=500, detail="文档资源 ID 缺失")
    return note_id


def _normalize_resource_role(value: Any) -> Literal["deny", "viewer", "editor", "manager"] | None:
    role = str(value or "").strip()
    if role in RESOURCE_ACCESS_ROLES:
        return role  # type: ignore[return-value]
    return None


def _build_resource_access(role: str | None, current_user: User | None) -> NoteDocResourceAccess:
    normalized_role = _normalize_resource_role(role) if role else None
    if normalized_role is None:
        return NoteDocResourceAccess(role="none")

    rank = RESOURCE_ACCESS_ROLE_RANK[normalized_role]
    can_read = rank >= RESOURCE_ACCESS_ROLE_RANK["viewer"]
    can_edit_content = (
        current_user is not None
        and rank >= RESOURCE_ACCESS_ROLE_RANK["editor"]
    )
    return NoteDocResourceAccess(
        role=normalized_role,
        capabilities=NoteDocAccessCapabilities(
            can_read=can_read,
            can_edit_content=can_edit_content,
            can_manage_access=rank >= RESOURCE_ACCESS_ROLE_RANK["manager"],
        ),
    )


def _resource_role_allows(
    role: str | None,
    required_role: Literal["viewer", "editor", "manager"],
) -> bool:
    normalized_role = _normalize_resource_role(role)
    if normalized_role is None:
        return False
    return RESOURCE_ACCESS_ROLE_RANK[normalized_role] >= RESOURCE_ACCESS_ROLE_RANK[required_role]


def _build_resource_subject_key(subject_type: str, subject_user_id: int | None = None) -> str:
    if subject_type in {RESOURCE_ACCESS_SUBJECT_ANONYMOUS, RESOURCE_ACCESS_SUBJECT_AUTHENTICATED}:
        return subject_type
    if subject_type == RESOURCE_ACCESS_SUBJECT_USER and subject_user_id is not None:
        return f"user:{subject_user_id}"
    raise HTTPException(status_code=400, detail="非法权限主体")


def _current_user_subject_keys(current_user: User | None) -> list[str]:
    if current_user is None:
        return [RESOURCE_ACCESS_SUBJECT_ANONYMOUS]
    return [
        _build_resource_subject_key(RESOURCE_ACCESS_SUBJECT_USER, current_user.id),
        RESOURCE_ACCESS_SUBJECT_AUTHENTICATED,
        RESOURCE_ACCESS_SUBJECT_ANONYMOUS,
    ]


def _fetch_resource_grants(session: Session, note: NoteNode) -> list[ResourceAccessGrant]:
    return list(session.exec(
        select(ResourceAccessGrant)
        .where(ResourceAccessGrant.resource_type == NOTE_DOC_RESOURCE_TYPE)
        .where(ResourceAccessGrant.resource_id == _require_note_resource_id(note))
    ).all())


def _resolve_subject_grant_role(
    grants: list[ResourceAccessGrant],
    current_user: User | None,
    inherited: dict[str, frozenset[str]] | None = None,
) -> str | None:
    """Stacked role of the caller's subjects (see backend.core.access.resource_access)."""
    return resource_access.resolve_role(resource_access.row_grants(grants), current_user, inherited=inherited)


def _is_superuser_or_owner(current_user: User | None, owner_user_id: int | None) -> bool:
    return bool(
        current_user is not None
        and (current_user.is_superuser or owner_user_id == current_user.id)
    )


def _resolve_doc_resource_access(
    session: Session,
    note: NoteNode,
    current_user: User | None,
) -> NoteDocResourceAccess:
    if _is_superuser_or_owner(current_user, note.user_id):
        return _build_resource_access("manager", current_user)
    grants = _fetch_resource_grants(session, note)
    # Graphs referencing the document lend their 查看/编辑 grants to it.
    inherited = graph_document_access.inherited_grants(session, note, _current_user_subject_keys(current_user))
    role = _resolve_subject_grant_role(grants, current_user, inherited)
    return _build_resource_access(role, current_user)


def _require_resource_access(
    access: NoteDocResourceAccess,
    required_role: Literal["viewer", "editor", "manager"],
) -> None:
    if not _resource_role_allows(access.role, required_role):
        raise HTTPException(status_code=403, detail="没有该文档权限")


def _collect_custom_fields_from_note(note: NoteNode) -> dict[str, list[Any]]:
    result: dict[str, list[Any]] = {}
    custom_fields = note.custom_fields
    if isinstance(custom_fields, list):
        for field_item in custom_fields:
            if isinstance(field_item, list) and len(field_item) >= 3:
                key = str(field_item[0] or "").strip()
                if not key or is_note_system_custom_field_key(key):
                    continue
                result[key] = [key, str(field_item[1] or "string"), field_item[2]]
    elif isinstance(custom_fields, dict):
        for key, value in custom_fields.items():
            normalized_key = str(key or "").strip()
            if not normalized_key or is_note_system_custom_field_key(normalized_key):
                continue
            result[normalized_key] = [normalized_key, "string", value]
    return result


def _build_inherited_fields(session: Session, note: NoteNode) -> dict[str, list[list[Any]]]:
    note_refs = note_ref_aliases(note)
    direct_parent_edges = session.exec(
        select(NoteEdge).where(
            NoteEdge.user_id == note.user_id,
            NoteEdge.target_id.in_(note_refs),
        )
    ).all()
    parent_ids = [edge.source_id for edge in direct_parent_edges]

    parent_nodes: list[NoteNode] = list({note_public_id(parent): parent for parent in load_notes_by_refs(session, note.user_id, parent_ids).values()}.values())

    direct_parent_fields: dict[str, list[Any]] = {}
    for parent_node in parent_nodes:
        direct_parent_fields.update(_collect_custom_fields_from_note(parent_node))

    ancestor_fields: dict[str, list[Any]] = {}
    visited_ancestors = {note_public_id(parent) for parent in parent_nodes}
    queue = sorted({ref for parent in parent_nodes for ref in note_ref_aliases(parent)})
    max_depth = 3
    current_depth = 0
    while queue and current_depth < max_depth:
        upstream_edges = session.exec(
            select(NoteEdge).where(
                NoteEdge.user_id == note.user_id,
                NoteEdge.target_id.in_(queue),
            )
        ).all()
        source_ref_map = load_notes_by_refs(session, note.user_id, [edge.source_id for edge in upstream_edges])
        new_ancestor_nodes: list[NoteNode] = []
        for edge in upstream_edges:
            source_note = source_ref_map.get(str(edge.source_id))
            if source_note is None:
                continue
            source_id = note_public_id(source_note)
            if source_id not in visited_ancestors and source_id != note_public_id(note):
                visited_ancestors.add(source_id)
                new_ancestor_nodes.append(source_note)

        if not new_ancestor_nodes:
            queue = []
            current_depth += 1
            continue

        for ancestor_node in new_ancestor_nodes:
            ancestor_fields.update(_collect_custom_fields_from_note(ancestor_node))
        queue = sorted({ref for ancestor_node in new_ancestor_nodes for ref in note_ref_aliases(ancestor_node)})
        current_depth += 1

    for key in list(ancestor_fields.keys()):
        if key in direct_parent_fields:
            del ancestor_fields[key]

    return {
        "direct": list(direct_parent_fields.values()),
        "ancestors": list(ancestor_fields.values()),
    }


def _serialize_doc_note_detail(
    session: Session,
    note: NoteNode,
    *,
    current_user: User | None,
    access: NoteDocResourceAccess,
) -> dict[str, Any]:
    note_refs = note_ref_aliases(note)
    edge_count = session.exec(
        select(func.count()).select_from(NoteEdge).where(
            NoteEdge.user_id == note.user_id,
            or_(NoteEdge.source_id.in_(note_refs), NoteEdge.target_id.in_(note_refs)),
        )
    ).one()
    out_degree = session.exec(
        select(func.count()).select_from(NoteEdge).where(
            NoteEdge.user_id == note.user_id,
            NoteEdge.source_id.in_(note_refs),
        )
    ).one()
    return _serialize_note_read(
        note,
        current_user,
        can_edit=access.capabilities.can_edit_content,
        edge_count=edge_count,
        out_degree=out_degree,
        inherited_fields=_build_inherited_fields(session, note),
        access=access.model_dump(),
    )


def _serialize_access_grants(session: Session, note: NoteNode) -> list[NoteDocResourceAccessGrantItem]:
    grants = _fetch_resource_grants(session, note)
    user_ids = sorted({
        int(grant.subject_user_id)
        for grant in grants
        if grant.subject_user_id is not None
    })
    users = session.exec(select(User).where(User.id.in_(user_ids))).all() if user_ids else []
    user_map = {user.id: user for user in users}
    result: list[NoteDocResourceAccessGrantItem] = []

    for grant in sorted(grants, key=lambda item: (item.subject_type, item.subject_key)):
        caps = resource_access.grant_capabilities(grant.role, grant.capabilities)
        role = resource_access.role_of(caps)
        if caps is None or role is None:
            continue
        user = user_map.get(grant.subject_user_id) if grant.subject_user_id is not None else None
        result.append(NoteDocResourceAccessGrantItem(
            subject_type=grant.subject_type,  # type: ignore[arg-type]
            subject_key=grant.subject_key,
            subject_user_id=grant.subject_user_id,
            username=user.username if user is not None else "",
            nickname=user.nickname if user is not None else "",
            role=role,  # type: ignore[arg-type]
            capabilities=resource_access.ordered(caps),
        ))
    return result


def _build_resource_access_response(
    session: Session,
    note: NoteNode,
    access: NoteDocResourceAccess,
) -> NoteDocResourceAccessResponse:
    public_id = _require_note_public_id(note)
    return NoteDocResourceAccessResponse(
        resource_id=public_id,
        public_id=public_id,
        access=access,
        grants=_serialize_access_grants(session, note),
        inherited_grants=_serialize_inherited_grants(session, note),
    )


def _serialize_inherited_grants(session: Session, note: NoteNode) -> list[NoteDocInheritedGrantItem]:
    graphs = graph_document_access.lending_graphs(session, note)
    merged = resource_access.merge_inherited(grants for _, grants in graphs)
    user_ids = sorted({int(key.split(":", 1)[1]) for key in merged if key.startswith("user:") and key[5:].isdecimal()})
    users = {user.id: user for user in session.exec(select(User).where(User.id.in_(user_ids))).all()} if user_ids else {}
    result: list[NoteDocInheritedGrantItem] = []
    for subject_key, caps in sorted(merged.items()):
        subject_type = subject_key if subject_key in resource_access.SHARED_SUBJECTS else RESOURCE_ACCESS_SUBJECT_USER
        user_id = int(subject_key[5:]) if subject_type == RESOURCE_ACCESS_SUBJECT_USER and subject_key[5:].isdecimal() else None
        if subject_type == RESOURCE_ACCESS_SUBJECT_USER and user_id not in users:
            continue
        user = users.get(user_id) if user_id is not None else None
        result.append(NoteDocInheritedGrantItem(
            subject_type=subject_type,  # type: ignore[arg-type]
            subject_key=subject_key,
            subject_user_id=user_id,
            username=user.username if user is not None else "",
            nickname=(user.nickname or "") if user is not None else "",
            role=resource_access.role_of(caps),  # type: ignore[arg-type]
            capabilities=resource_access.ordered(caps),
            graphs=[NoteDocInheritedGraph(id=str(entry.id), title=entry.title or "")
                    for entry, grants in graphs if grants.get(subject_key)],
        ))
    return result


def _save_resource_access_grants(
    session: Session,
    *,
    note: NoteNode,
    payload: NoteDocResourceAccessUpdateRequest,
    current_user: User,
) -> None:
    now = time.time()
    existing = {
        grant.subject_key: grant
        for grant in _fetch_resource_grants(session, note)
    }
    normalized_items: dict[str, tuple[str, int | None, str, list[str]]] = {}

    for item in payload.grants:
        if item.subject_type in {RESOURCE_ACCESS_SUBJECT_ANONYMOUS, RESOURCE_ACCESS_SUBJECT_AUTHENTICATED}:
            subject_type = item.subject_type
            subject_user_id = None
            subject_key = item.subject_type
        else:
            user: User | None = None
            if item.subject_user_id is not None:
                user = session.get(User, item.subject_user_id)
            if user is None and item.username:
                user = session.exec(select(User).where(User.username == item.username.strip())).first()
            if user is None:
                raise HTTPException(status_code=400, detail="用户不存在")
            subject_type = RESOURCE_ACCESS_SUBJECT_USER
            subject_user_id = user.id
            subject_key = _build_resource_subject_key(subject_type, subject_user_id)

        # Double write: explicit capabilities derive the role, a bare role its capabilities.
        if item.capabilities is not None:
            caps = resource_access.grant_capabilities(None, item.capabilities)
            role = resource_access.role_of(caps)
        elif item.role == "none":
            continue
        else:
            role = _normalize_resource_role(item.role)
            caps = resource_access.grant_capabilities(role)
        if role is None or caps is None:
            raise HTTPException(status_code=400, detail="非法权限角色")
        if subject_type == RESOURCE_ACCESS_SUBJECT_ANONYMOUS and caps - resource_access.GUEST_CAPABILITIES:
            raise HTTPException(status_code=400, detail="游客只能查看或下载")
        if subject_type == RESOURCE_ACCESS_SUBJECT_AUTHENTICATED and "manage" in caps:
            raise HTTPException(status_code=400, detail="注册用户不能拥有管理权限")
        normalized_items[subject_key] = (subject_type, subject_user_id, role, resource_access.ordered(caps))

    for subject_key, grant in list(existing.items()):
        if subject_key not in normalized_items:
            session.delete(grant)

    resource_id = _require_note_resource_id(note)
    for subject_key, (subject_type, subject_user_id, role, caps) in normalized_items.items():
        grant = existing.get(subject_key)
        if grant is None:
            grant = ResourceAccessGrant(
                resource_type=NOTE_DOC_RESOURCE_TYPE,
                resource_id=resource_id,
                subject_key=subject_key,
                subject_type=subject_type,
                subject_user_id=subject_user_id,
                role=role,
                capabilities=caps,
                created_at=now,
                updated_at=now,
                updated_by_user_id=current_user.id,
            )
        else:
            grant.subject_type = subject_type
            grant.subject_user_id = subject_user_id
            grant.role = role
            grant.capabilities = caps
            grant.updated_at = now
            grant.updated_by_user_id = current_user.id
        session.add(grant)


# ---------------------------------------------------------------------------
# Public document provider API.
#
# Other features (e.g. pgraph nodes) only hold a document's public numeric ID
# and go through these functions, so identity, ACL, field-level conflicts,
# history and change broadcast have exactly one implementation. A reference
# never grants access: every call resolves the caller's own role on the note.
# ---------------------------------------------------------------------------

PLATE_SCHEMA = "codeyun.plate"
# Server-side writers whose data: images move to attachments. Editor saves
# ("user") already upload images; rewriting them would conflict with the
# client's own copy, and task submissions must stay byte-identical to the draft.
EXTERNALIZE_IMAGE_SOURCES = frozenset({"agent", "task_answer"})
NOTE_DOC_SAVE_ATTEMPTS = 4


class NoteDocCreateRequest(BaseModel):
    title: str = Field(default="未命名文档", max_length=255)
    # Body in `format_type`; empty means a new empty document (one Plate paragraph).
    content: Optional[str] = None
    format_type: Literal["plate", "html", "markdown"] = "plate"


def plate_envelope(value: list[Any]) -> str:
    """Serialize Plate blocks to the versioned body format used by notes."""
    return json.dumps({"schema": PLATE_SCHEMA, "version": 1, "value": value}, ensure_ascii=False)


def plate_value(note: NoteNode) -> list[Any] | None:
    """Plate blocks of a document, or None when its body is not Plate."""
    if note.format_type != "plate":
        return None
    try:
        body = json.loads(note.content or "")
    except ValueError:
        return None
    value = body.get("value") if isinstance(body, dict) and body.get("schema") == PLATE_SCHEMA else None
    return value if isinstance(value, list) else None


def public_note_doc_id(note: NoteNode) -> str:
    return str(_require_note_public_id(note))


def get_note_doc(session: Session, note_ref: str) -> NoteNode:
    """Active document by public numeric ID; 404 otherwise (never by legacy ID)."""
    return _get_note_by_ref_or_404(session, str(note_ref))


def note_doc_access(session: Session, note: NoteNode, user: User | None) -> NoteDocResourceAccess:
    return _resolve_doc_resource_access(session, note, user)


def note_doc_grants(session: Session, note: NoteNode) -> dict[str, str]:
    """Explicit sharing rules of a document: subject key → role."""
    return {grant.subject_key: str(grant.role) for grant in _fetch_resource_grants(session, note)}


def require_note_doc(
    session: Session,
    note_ref: str,
    user: User | None,
    role: Literal["viewer", "editor", "manager"] = "viewer",
) -> tuple[NoteNode, NoteDocResourceAccess]:
    note = get_note_doc(session, note_ref)
    access = note_doc_access(session, note, user)
    _require_resource_access(access, role)
    return note, access


DOCUMENT_FORMATS = ("plate", "html", "markdown")


def build_note_doc(
    session: Session,
    owner: User,
    *,
    title: str,
    format_type: str = "plate",
    content: str | None = None,
) -> NoteNode:
    """New independent document owned by `owner`; added but not committed.

    Format-neutral: `content` is stored verbatim in `format_type` (validated by
    notes.document_formats, never converted). Callers that must create the
    document atomically with another change (e.g. a graph node reference)
    commit both in one transaction.
    """
    from backend.api.notes import build_note_node
    from backend.schemas import NoteCreate

    if format_type not in DOCUMENT_FORMATS:
        raise HTTPException(status_code=422, detail="不支持的文档格式")
    text = str(title or "").strip()[:255] or "未命名文档"
    if content is None:
        content = plate_envelope([{"type": "p", "children": [{"text": ""}]}]) if format_type == "plate" else ""
    elif format_type == "plate":
        # Images are stored once as attachments and referenced by URL, never inline base64.
        content = externalize_plate_content(session, content)
    # Independent documents are classified as documents, not quick notes.
    note = build_note_node(NoteCreate(title=text, content=content, format_type=format_type, note_form="document"),
                           owner.id, session)
    session.add(note)
    return note


def build_plate_note_doc(session: Session, owner: User, *, title: str, content: str | None = None) -> NoteNode:
    """Plate convenience for build_note_doc (new pgraph bodies and promotions)."""
    return build_note_doc(session, owner, title=title, format_type="plate", content=content)


def apply_note_doc_update(
    session: Session,
    note: NoteNode,
    note_in: NoteDocUpdateRequest,
    current_user: User,
    *,
    source_kind: str = "user",
    stage: Callable[[Session], None] | None = None,
) -> NoteNode:
    """Field-level optimistic save with an atomic version compare-and-set; commits.

    ``stage`` lets a caller persist other rows atomically with this body change
    (e.g. a task-pool submission): it runs after the version claim, right
    before the single commit, on every attempt, because a lost version race
    rolls back everything staged so far. An exception from ``stage`` or from
    the commit rolls back the body change as well.

    The single write path for document bodies (HTTP, graph AI replies, ...).
    A stale ``base_version`` alone is not a conflict; only requested fields whose
    value changed since ``expected_fields`` are (409). The write first claims the
    version just read (notes.claim_note_version, shared with /api/notes), so two
    saves can never both apply on one version. On a claim miss the attempt
    (history, metadata feedback) is discarded, the note re-read, editor access
    re-verified and the field checks rerun against the latest row.
    """
    if source_kind in EXTERNALIZE_IMAGE_SOURCES and note_in.content and note.format_type == "plate":
        note_in = note_in.model_copy(update={"content": externalize_plate_content(session, note_in.content)})
    raw_request = note_in.model_dump(exclude_unset=True)
    requested_updates = changed_fields_from_request(raw_request)
    note_ref = public_note_doc_id(note)
    for attempt in range(NOTE_DOC_SAVE_ATTEMPTS):
        # The provider owns the permission invariant: editor access is checked
        # on every attempt (including the first) against the row being written.
        if attempt:
            note = _get_note_by_ref_or_404(session, note_ref)
        _require_resource_access(_resolve_doc_resource_access(session, note, current_user), "editor")
        read_version = int(note.version or 1)
        should_validate_expected_fields = (
            note_in.expected_fields is not None
            or (
                note_in.base_version is not None
                and read_version != int(note_in.base_version)
            )
        )
        if should_validate_expected_fields:
            conflicts = stale_field_conflicts(note, requested_updates, note_in.expected_fields)
            if conflicts:
                session.rollback()
                raise HTTPException(
                    status_code=409,
                    detail={
                        "message": "文档中本次编辑的字段已发生变化，请合并后重试",
                        "conflicting_fields": conflicts,
                        "current_version": read_version,
                    },
                )

        note_data = _prepare_note_update_data(note, requested_updates)
        if note_data and not claim_note_version(session, note, read_version):
            # Lost the version race: discard this attempt and recheck fields.
            session.rollback()
            session.expire_all()
            continue
        _append_note_history(note, note_data, int(time.time()))
        _record_note_metadata_feedback_safely(
            session,
            note=note,
            updates=note_data,
            source_kind="doc_resource_update",
        )
        for key, value in note_data.items():
            setattr(note, key, value)
        if note_data:
            note.version = max(read_version, 1) + 1
        note.updated_at = time.time()
        session.add(note)
        if stage is not None:
            try:
                stage(session)
                session.commit()
            except Exception:
                session.rollback()
                raise
        else:
            session.commit()
        session.refresh(note)
        break
    else:
        raise HTTPException(status_code=409, detail="文档更新频繁，请稍后重试")
    _broadcast_note_resource_update(
        note,
        updated_by_user_id=current_user.id,
        mutation_id=note_in.mutation_id,
        client_instance_id=note_in.client_instance_id,
        source_kind=source_kind,
    )
    return note


def serialize_note_doc(session: Session, note: NoteNode, user: User | None) -> dict[str, Any]:
    return _serialize_doc_note_detail(session, note, current_user=user, access=note_doc_access(session, note, user))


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


@router.websocket("/ws/resources/note/{note_ref}")
async def websocket_note_resource_updates(websocket: WebSocket, note_ref: str):
    room = _note_resource_update_room(str(note_ref or "").strip())
    await ws_manager.connect(websocket, room)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket, room)
    except Exception:
        ws_manager.disconnect(websocket, room)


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
