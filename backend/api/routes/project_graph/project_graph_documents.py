"""Node ↔ independent document references and portable PRG export/import.

Reference format and portability rules: backend/core/project_graph/document_refs.py.
Documents are created, read, authorized and updated only through the public
note-docs provider (backend/api/routes/notes/note_docs.py); this module never edits a body.

Every reference change is one graph object edit through the same durable path
as other edits: a server lease + object commit in collaborative mode, or a
revision CAS write in ordinary mode. A document created for a node (create /
promote) is inserted in the same database transaction as that edit, so a lost
race or failed write rolls back both and can never leave an orphan document.
Repeating a promotion on an already linked node returns the existing document.
"""
from __future__ import annotations
from backend.core.project_graph.documents import (
    ATTEMPTS,
    _owned,
    commit_node,
    document_info,
    effective_body,
    graph_objects,
    guard_graph_save,
    node_info,
    readable_document,
    reject_portable_save,
    restore_portable_documents,
    snapshot_reader,
    strip_portable_member,
    update_document_body,
)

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


class NodeDocumentAction(BaseModel):
    action: Literal['create', 'promote', 'link']
    documentId: str | None = Field(default=None, max_length=32)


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
