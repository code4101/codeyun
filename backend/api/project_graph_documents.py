"""Node ↔ independent document references and portable PRG export/import.

Reference format and portability rules: backend/core/project_graph/document_refs.py.
Documents are created, read, authorized and updated only through the public
note-docs provider (backend/api/note_docs.py); this module never edits a body.

Every reference change is one graph object edit through the same durable path
as other edits: a server lease + object commit in collaborative mode, or a
revision CAS write in ordinary mode. A document created for a node (create /
promote) is inserted in the same database transaction as that edit, so a lost
race or failed write rolls back both and can never leave an orphan document.
Repeating a promotion on an already linked node returns the existing document.
"""
from __future__ import annotations

import time
import uuid
from typing import Callable, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlmodel import Session, select

from backend.core.notes import documents as note_docs
from backend.core.access.auth import get_current_active_user
from backend.core.collaboration.objects import ObjectHead, Peer, read_objects, rooms
from backend.core.notes.document_formats import validate_note_body
from backend.core.project_graph import document_refs as refs
from backend.core.project_graph.codec import export_prg, import_prg
from backend.core.project_graph.collaboration import GraphRoom
from backend.db import get_session
from backend.models import GraphResource, NoteNode, User

router = APIRouter()
ATTEMPTS = 4


class NodeDocumentAction(BaseModel):
    action: Literal['create', 'promote', 'link']
    documentId: str | None = Field(default=None, max_length=32)


def _owned(session: Session, user: User, resource_id: int, required: str) -> GraphResource:
    from backend.api.project_graph_files import owned
    entry = owned(session, user, resource_id, required)
    if entry.kind != 'document':
        raise HTTPException(422, '目标不是图文件')
    return entry


def document_info(session: Session, user: User, document_id: str) -> dict:
    """Reference metadata for `user`. Unreadable documents disclose only their ID."""
    try:
        note = note_docs.get_note_doc(session, document_id)
    except HTTPException:
        return {'id': document_id, 'available': False, 'role': 'none'}
    access = note_docs.note_doc_access(session, note, user)
    if not access.capabilities.can_read:
        return {'id': document_id, 'available': False, 'role': 'none'}
    return {'id': document_id, 'available': True, 'role': access.role, 'title': note.title,
            'version': int(note.version or 1), 'formatType': note.format_type,
            'updatedAt': int(float(note.updated_at or 0) * 1000), 'capabilities': access.capabilities.model_dump()}


def node_info(session: Session, user: User, node_id: str, node: dict) -> dict:
    ref = refs.document_ref(node)
    result = {'nodeId': node_id, 'state': refs.node_state(node),
              'document': document_info(session, user, ref) if ref else None}
    origin = refs.unresolved_origin(node)
    if origin is not None:
        result['originId'] = origin or None  # Foreign ID; informational, never resolved locally.
    return result


def readable_document(session: Session, user: User, document_id: str) -> NoteNode:
    try:
        note, _ = note_docs.require_note_doc(session, document_id, user, 'viewer')
    except HTTPException as exc:
        # Do not reveal whether an unreadable ID exists.
        raise HTTPException(404, '文档不存在或没有读取权限') from exc
    return note


def graph_objects(session: Session, entry: GraphResource) -> tuple[dict[str, dict], bool]:
    if session.get(ObjectHead, entry.id) is not None:
        return read_objects(session, entry.id), True
    if not entry.content:
        return {'@order': {'value': []}}, False
    return import_prg(entry.content), False


async def commit_node(session: Session, user: User, resource_id: int, node_id: str,
                      transform: Callable[[dict], tuple[dict | None, dict]], label: str) -> dict:
    """Apply `transform(node) -> (after | None, result)` as one durable graph edit.

    `transform` may add rows (e.g. a new document) to `session`; they commit or
    roll back together with the graph edit. Lost CAS races re-read and retry,
    so an idempotent transform observes the winner's result instead of
    duplicating it.
    """
    room = rooms.setdefault(resource_id, GraphRoom(resource_id))
    for attempt in range(ATTEMPTS):
        session.expire_all()
        async with room.guard:
            entry = _owned(session, user, resource_id, 'editor')
            objects, collaborative = graph_objects(session, entry)
            before = objects.get(node_id)
            if node_id.startswith('@') or not isinstance(before, dict):
                raise HTTPException(404, '节点不存在')
            try:
                after, result = transform(before)
            except (IntegrityError, OperationalError):
                session.rollback()  # Identity allocation raced another writer.
                if attempt == ATTEMPTS - 1:
                    raise HTTPException(409, '文件正在更新，请重试')
                continue
            except Exception:
                session.rollback()
                raise
            if after is None:
                session.rollback()
                return result
            try:
                after['updatedAt'] = max(int(time.time() * 1000), before.get('updatedAt') or 0)
                if collaborative:
                    peer = Peer(socket=None, user_id=user.id, name=label, role='editor')
                    tokens = room.acquire(peer, [node_id])
                    try:
                        message = room.commit(session, peer, {'mutationId': refs.REFERENCE_MUTATION_PREFIX + uuid.uuid4().hex,
                            'changes': [{'id': node_id, 'before': before, 'after': after}], 'tokens': tokens})
                        room.broadcast(message)
                    finally:
                        room.release(peer)
                else:
                    content = export_prg(entry.content, {**objects, node_id: after})
                    written = session.execute(update(GraphResource).where(
                        GraphResource.id == resource_id, GraphResource.deleted == False,
                        GraphResource.revision == entry.revision,
                        ~select(ObjectHead).where(ObjectHead.resource_id == resource_id).exists()
                    ).values(content=content, revision=entry.revision + 1, updated_at=time.time()))
                    if written.rowcount != 1:
                        session.rollback()
                        continue
                    session.commit()
                return result
            except (IntegrityError, OperationalError):
                session.rollback()
                if attempt == ATTEMPTS - 1:
                    raise HTTPException(409, '文件正在更新，请重试')
            except HTTPException as exc:
                session.rollback()
                if exc.status_code != 409 or attempt == ATTEMPTS - 1:
                    raise
    raise HTTPException(409, '文件更新频繁，请稍后重试')


@router.get('/{resource_id}/nodes/{node_id}/document')
def read_node_document(resource_id: int, node_id: str, session: Session = Depends(get_session),
                       user: User = Depends(get_current_active_user)):
    entry = _owned(session, user, resource_id, 'viewer')
    objects, _ = graph_objects(session, entry)
    node = objects.get(node_id)
    if node_id.startswith('@') or not isinstance(node, dict):
        raise HTTPException(404, '节点不存在')
    return node_info(session, user, node_id, node)


@router.post('/{resource_id}/nodes/{node_id}/document')
async def change_node_document(resource_id: int, node_id: str, body: NodeDocumentAction,
                               session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    """create: new empty document for a node without body; promote: move the
    node's inline body into a new document (empty allowed); link: reference an
    existing document the caller can read. All are idempotent once linked."""
    if body.action == 'link':
        try:
            target = refs.normalize_document_id(body.documentId)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        # Any independent document format (Plate, HTML, Markdown) can be linked;
        # its body stays in its own format and editor.
        if readable_document(session, user, target).format_type not in note_docs.DOCUMENT_FORMATS:
            raise HTTPException(422, '不支持的文档格式')

    def transform(node: dict):
        current = refs.document_ref(node)
        inline = refs.inline_details(node)
        if body.action == 'link':
            if inline is not None:
                raise HTTPException(409, '节点已有正文；请先转为独立文档，避免覆盖原正文')
            if current == target:
                return None, {'documentId': target, 'created': False}
            return {**node, 'details': refs.ref_details(target)}, {'documentId': target, 'created': False}
        if current is not None:
            return None, {'documentId': current, 'created': False}
        if body.action == 'create' and inline is not None:
            raise HTTPException(409, '节点已有正文，请使用“转为独立文档”')
        content = note_docs.plate_envelope(inline) if inline is not None else None
        if content is not None:
            try:
                validate_note_body('plate', content)
            except ValueError as exc:
                raise HTTPException(422, f'原正文无法转换，已保持原样：{exc}') from exc
        title = str(node.get('text') or '').strip() or '未命名文档'
        note = note_docs.build_plate_note_doc(session, user, title=title, content=content)
        session.flush()
        document_id = note_docs.public_note_doc_id(note)
        return {**node, 'details': refs.ref_details(document_id)}, {'documentId': document_id, 'created': True}

    result = await commit_node(session, user, resource_id, node_id, transform, '文档引用')
    return {'nodeId': node_id, **result, 'document': document_info(session, user, result['documentId'])}


@router.delete('/{resource_id}/nodes/{node_id}/document')
async def detach_node_document(resource_id: int, node_id: str, session: Session = Depends(get_session),
                               user: User = Depends(get_current_active_user)):
    """Remove the reference only. The document and its other references remain."""
    def transform(node: dict):
        current = refs.document_ref(node)
        if current is None:
            return None, {'documentId': None, 'detached': False}
        return {**node, 'details': []}, {'documentId': current, 'detached': True}
    return {'nodeId': node_id, **await commit_node(session, user, resource_id, node_id, transform, '文档引用')}


def effective_body(session: Session, user: User, node: dict) -> dict:
    """Node view whose `details` is the body `user` may read.

    Linked nodes read the referenced document through the provider ACL; an
    unreadable document yields an empty body, never its content. Inline nodes
    are returned unchanged.
    """
    ref = refs.document_ref(node)
    if refs.unresolved_origin(node) is not None:
        return {**node, 'details': [], 'documentId': None, 'documentAvailable': False}
    if ref is None:
        return node
    try:
        note, _ = note_docs.require_note_doc(session, ref, user, 'viewer')
        value = note_docs.plate_value(note)
    except HTTPException:
        value = None
    return {**node, 'details': value or [], 'documentId': ref, 'documentAvailable': value is not None}


def update_document_body(session: Session, user: User, document_id: str,
                         transform: Callable[[list], list], mutation_id: str) -> bool:
    """Read-transform-write a linked Plate body with field-level CAS; retries
    when the body changed meanwhile, so concurrent user edits are re-merged by
    `transform` rather than overwritten. Returns whether anything changed."""
    for attempt in range(ATTEMPTS):
        session.expire_all()
        note, _ = note_docs.require_note_doc(session, document_id, user, 'editor')
        value = note_docs.plate_value(note)
        if value is None:
            raise HTTPException(409, '关联文档不是 Plate 正文')
        after = transform(value)
        if after == value:
            return False
        request = note_docs.NoteDocUpdateRequest(content=note_docs.plate_envelope(after),
            base_version=int(note.version or 1), expected_fields={'content': note.content}, mutation_id=mutation_id)
        try:
            note_docs.apply_note_doc_update(session, note, request, user, source_kind='agent')
            return True
        except HTTPException as exc:
            session.rollback()
            if exc.status_code != 409 or attempt == ATTEMPTS - 1:
                raise
    return False


def snapshot_reader(session: Session, user: User):
    def read(document_id: str) -> dict | None:
        try:
            note, _ = note_docs.require_note_doc(session, document_id, user, 'viewer')
        except HTTPException:
            return None
        if note.format_type not in refs.SNAPSHOT_FORMATS:
            return None
        return {'title': note.title, 'format_type': note.format_type, 'content': note.content,
                'version': int(note.version or 1), 'updated_at': float(note.updated_at or 0)}
    return read


@router.get('/{resource_id}/portable')
async def portable_export(resource_id: int, session: Session = Depends(get_session),
                          user: User = Depends(get_current_active_user)):
    """Explicit portable download: the PRG plus snapshots of referenced documents
    the caller can read. Ordinary reads never include document bodies."""
    room = rooms.setdefault(resource_id, GraphRoom(resource_id))
    async with room.guard:
        entry = _owned(session, user, resource_id, 'viewer')
        objects, collaborative = graph_objects(session, entry)
        content = export_prg(entry.content, objects) if collaborative else entry.content
    if not content:
        raise HTTPException(409, '文件尚无内容')
    snapshots, unavailable = refs.collect_snapshots(objects, snapshot_reader(session, user))
    data = refs.replace_members(content, {refs.PORTABLE_MEMBER: refs.portable_manifest(snapshots, unavailable)})
    return Response(data, media_type='application/vnd.project-graph',
                    headers={'X-CodeYun-Unavailable-Documents': str(len(unavailable))})


def restore_portable_documents(session: Session, owner: User, content: bytes) -> bytes:
    """Import step for a new graph file, inside the caller's transaction.

    Portable PRG (has the snapshot member): each referenced snapshot becomes a
    NEW document owned by `owner` (one per snapshot, shared by all nodes that
    referenced it) and references are rewritten. Every other reference becomes
    an unresolved reference: a foreign ID never binds a local document.

    Plain PRG (uploaded bytes): every reference becomes unresolved. Raw bytes
    carry no verifiable origin, so a matching local ID (even one `owner` can
    read) is never trusted; same-instance copies use the server copy
    (CreateEntry.sourceId). Mixed or malformed markers are rejected (422).
    """
    if not content:
        return content
    portable = refs.has_portable_member(content)
    try:
        manifest = refs.read_portable_manifest(content) if portable else None
        objects = import_prg(content)
        refs.validate_refs(objects)
    except ValueError as exc:
        raise HTTPException(422, f'无效 PRG 文档引用：{exc}') from exc
    present = set(refs.graph_refs(objects).values())
    mapping = {}
    for old_id, snapshot in (manifest or {}).get('documents', {}).items():
        if old_id not in present:
            continue
        try:
            validate_note_body(snapshot['format_type'], snapshot['content'])
        except ValueError as exc:
            raise HTTPException(422, f'文档快照 {old_id} 无效：{exc}') from exc
        # Restored verbatim in its own format as a new document owned by the importer.
        note = note_docs.build_note_doc(session, owner, title=snapshot.get('title') or '未命名文档',
                                        format_type=snapshot['format_type'], content=snapshot['content'])
        session.flush()
        mapping[old_id] = note_docs.public_note_doc_id(note)
    rewritten = refs.rewrite_refs(objects, mapping, keep=lambda ref: False)
    stripped = refs.replace_members(content, {refs.PORTABLE_MEMBER: None}) if portable else content
    return export_prg(stripped, rewritten) if rewritten != objects else stripped


def guard_graph_save(previous: bytes | None, data: bytes) -> None:
    """Reference invariants for an ordinary save of `data` over `previous`.

    422 for mixed/malformed reference markers; 409 when a node that is a
    document reference in `previous` would become an inline body again (stale
    tab or undo past a promotion). The client keeps its draft; the server keeps
    the reference.
    """
    try:
        objects = import_prg(data)
        refs.validate_refs(objects)
    except ValueError as exc:
        raise HTTPException(422, f'无效文档引用：{exc}') from exc
    if previous:
        paths = refs.reinlined_nodes(import_prg(previous), objects)
        if paths:
            raise HTTPException(409, {'message': '节点正文已转为独立文档，不能用旧的内联正文覆盖；本地修改已保留',
                                      'nodes': paths[:20]})


def strip_portable_member(content: bytes) -> bytes:
    return refs.replace_members(content, {refs.PORTABLE_MEMBER: None}) if refs.has_portable_member(content) else content


def reject_portable_save(content: bytes) -> None:
    if refs.has_portable_member(content):
        raise HTTPException(422, '便携导出文件包含文档快照，请通过“导入”创建新文件以恢复文档')



@router.get('/todos/scheduler')
def todo_scheduler_status(user: User = Depends(get_current_active_user)):
    """Last run of the graph todo scheduler: time, result, dry run, action counts."""
    from backend.core.project_graph.todo_loop import STATUS
    return STATUS


@router.get('/documents/{document_ref}/graphs')
def document_graphs(document_ref: str, session: Session = Depends(get_session),
                    user: User = Depends(get_current_active_user)):
    """Graphs the caller can read whose stage or gallery nodes reference this
    document (the reverse of a node reference). Unreadable graphs are omitted."""
    from backend.core.resources.catalog import ROLE_RANK, resource_role
    try:
        target = refs.normalize_document_id(document_ref)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    readable_document(session, user, target)  # The document's own ACL gates the question.
    result = []
    for entry in session.exec(select(GraphResource).where(GraphResource.kind == 'document',
                                                          GraphResource.deleted == False)).all():  # noqa: E712
        if not ROLE_RANK.get(resource_role(session, 'project_graph', entry.id, entry.owner_id, user), 0):
            continue
        try:
            objects, _ = graph_objects(session, entry)
        except HTTPException:
            continue
        nodes = [path for path, ref in refs.graph_refs(objects).items() if ref == target]
        if nodes:
            result.append({'id': str(entry.id), 'title': entry.title, 'nodes': len(nodes)})
    return {'documentId': target, 'graphs': result}
