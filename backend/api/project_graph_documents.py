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

from backend.api import note_docs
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
    return {'nodeId': node_id, 'state': refs.node_state(node),
            'document': document_info(session, user, ref) if ref else None}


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
                        message = room.commit(session, peer, {'mutationId': 'doc-ref-' + uuid.uuid4().hex,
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
        if readable_document(session, user, target).format_type != 'plate':
            raise HTTPException(422, '节点只能关联 Plate 文档')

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
        if note.format_type != 'plate':
            return None
        return {'title': note.title, 'format_type': 'plate', 'content': note.content,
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
    """Import step for a portable PRG, inside the caller's transaction.

    Each snapshot becomes a NEW document owned by `owner`; references to it are
    rewritten. References without a snapshot stay as plain IDs (no access is
    implied). The snapshot member is removed from the stored graph.
    """
    if not content or not refs.has_portable_member(content):
        return content
    try:
        manifest = refs.read_portable_manifest(content)
        objects = import_prg(content)
    except ValueError as exc:
        raise HTTPException(422, f'无效便携 PRG：{exc}') from exc
    present = set(refs.graph_refs(objects).values())
    mapping = {}
    for old_id, snapshot in manifest['documents'].items():
        old_id = refs.normalize_document_id(old_id)
        if old_id not in present:
            continue
        try:
            validate_note_body('plate', snapshot['content'])
        except ValueError as exc:
            raise HTTPException(422, f'文档快照 {old_id} 无效：{exc}') from exc
        note = note_docs.build_plate_note_doc(session, owner, title=snapshot.get('title') or '未命名文档',
                                              content=snapshot['content'])
        session.flush()
        mapping[old_id] = note_docs.public_note_doc_id(note)
    stripped = refs.replace_members(content, {refs.PORTABLE_MEMBER: None})
    return export_prg(stripped, refs.rewrite_refs(objects, mapping)) if mapping else stripped


def strip_portable_member(content: bytes) -> bytes:
    return refs.replace_members(content, {refs.PORTABLE_MEMBER: None}) if refs.has_portable_member(content) else content


def reject_portable_save(content: bytes) -> None:
    if refs.has_portable_member(content):
        raise HTTPException(422, '便携导出文件包含文档快照，请通过“导入”创建新文件以恢复文档')

