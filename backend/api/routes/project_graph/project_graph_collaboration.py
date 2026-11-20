"""Authenticated PG collaboration endpoint; no token in URLs or presence data.

Enable is an explicit owner action after saving the ordinary PRG. The HTTP
snapshot and ordered operation log are the recovery authority. WebSocket
messages carry ephemeral leases/presence and durably acknowledged object edits.
"""
from backend.core.project_graph.storage import migration_objects, migrate_graph, write_prg_to_objects, prg_changes, merge_fields
import time
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket
from pydantic import BaseModel, Field
from sqlalchemy import delete, update
from sqlmodel import Session, func, select

from backend.core.access.auth import get_current_active_user
from backend.core.project_graph.codec import attachment_bytes, import_prg, export_prg
from backend.core.project_graph.node_timestamps import complete_node_timestamps
from backend.core.project_graph.document_refs import REFERENCE_MUTATION_PREFIX
from backend.core.project_graph.collaboration import (
    GraphRoom, graph_role, validate_objects,
)
from backend.core.collaboration.objects import ObjectHead, ObjectValue, ObjectCommit, read_objects, retained_floor, rooms, snapshot
from backend.core.collaboration.socket import serve_socket
from backend.db import get_session
from backend.models import GraphResource, ResourceIdentity, User

router = APIRouter()


def reference_history_floor(session: Session, resource_id: int) -> int:
    """Revision of the latest server document-reference commit (0 if none).

    Non-owners never receive operations at or before it, so a body promoted
    into an independent document stays out of reach of graph grantees through
    replayed `before`/`after` values. Owners keep the full log; durable
    commits and mutation receipts are not rewritten.
    """
    return session.exec(select(func.max(ObjectCommit.revision)).where(
        ObjectCommit.resource_id == resource_id,
        ObjectCommit.mutation_id.startswith(REFERENCE_MUTATION_PREFIX))).one() or 0


class EnableCollaboration(BaseModel):
    expectedRevision: int = Field(ge=0)


@router.get('/{resource_id}/collaboration')
async def read_collaboration(resource_id: int, after: int | None = None,
                       session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    role = graph_role(session, resource_id, user)
    room = rooms.setdefault(resource_id, GraphRoom(resource_id))
    async with room.guard:
        session.expire_all()
        room.complete_node_times(session)
        if after is None:
            return {**snapshot(session, resource_id), 'role': role}
        head = session.get(ObjectHead, resource_id)
        if not head or after < 0 or after > head.revision:
            raise HTTPException(409, '协作版本无效，请重新读取完整快照')
        if role != 'manager' and after < reference_history_floor(session, resource_id):
            # Operations before a document-reference change can hold bodies now
            # governed by document ACL; others resync from the current snapshot.
            raise HTTPException(409, '协作历史需要重新读取完整快照')
        rows = session.exec(select(ObjectCommit).where(ObjectCommit.resource_id == resource_id,
            ObjectCommit.revision > after).order_by(ObjectCommit.revision).limit(500)).all()
        return dict(revision=head.revision, nextRevision=rows[-1].revision if rows else after,
            hasMore=bool(rows and rows[-1].revision < head.revision), operations=[dict(revision=row.revision,
            mutationId=row.mutation_id, changes=row.changes) for row in rows])


OPS_PAGE = 500
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024  # Same bound as image uploads / inline_images.


@router.post('/{resource_id}/attachments')
async def upload_attachment(resource_id: int, request: Request, name: str = Query('', max_length=200),
                            session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    """Upload-first attachment for object-stored graphs: bytes go to the shared
    content-addressed attachment store; the response is the reference the next
    commit stores ({'$attachment', sha256, size, mime})."""
    from backend.core.project_graph import attachments
    if graph_role(session, resource_id, user) not in ('editor', 'manager'):
        raise HTTPException(403, '没有编辑此文件的权限')
    data = await request.body()
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise HTTPException(413, '附件超过 10MB')
    try:
        reference = attachments.put(session, data, name)
    except attachments.AttachmentError as exc:
        raise HTTPException(422, str(exc)) from exc
    session.commit()
    return reference


@router.get('/{resource_id}/ops')
def read_ops(resource_id: int, since: int = 0, session: Session = Depends(get_session),
             user: User = Depends(get_current_active_user)):
    """Incremental pull: committed object operations with revision > `since`, ascending.

    Read-only (never completes or bumps anything). `reset: true` means the
    client must reread the full graph: ordinary (non-collaborative) storage,
    an unknown/future `since`, a gap in the durable log, or history hidden from
    non-owners by a document-reference change. `hasMore` asks for another page
    from `nextRevision`.
    """
    role = graph_role(session, resource_id, user)
    head = session.get(ObjectHead, resource_id)
    if head is None:
        return dict(reset=True, collaborative=False, revision=None, operations=[])
    reset = dict(reset=True, collaborative=True, revision=head.revision, operations=[])
    if since < 0 or since > head.revision:
        return reset
    if role != 'manager' and since < reference_history_floor(session, resource_id):
        return reset
    if since < retained_floor(session, resource_id, REFERENCE_MUTATION_PREFIX):  # pruned by retention
        return reset
    rows = session.exec(select(ObjectCommit).where(ObjectCommit.resource_id == resource_id,
        ObjectCommit.revision > since).order_by(ObjectCommit.revision).limit(OPS_PAGE)).all()
    if any(row.revision != since + index + 1 for index, row in enumerate(rows)) or (
            not rows and since != head.revision):
        return reset
    last = rows[-1].revision if rows else since
    return dict(reset=False, collaborative=True, revision=head.revision, nextRevision=last,
                hasMore=last < head.revision, operations=[dict(revision=row.revision, mutationId=row.mutation_id,
                userId=row.user_id, changes=row.changes) for row in rows])


@router.post('/{resource_id}/collaboration')
async def enable_collaboration(resource_id: int, body: EnableCollaboration,
                               session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    if graph_role(session, resource_id, user) != 'manager':
        raise HTTPException(403, '只有所有者可以启用协作')
    room = rooms.setdefault(resource_id, GraphRoom(resource_id))
    async with room.guard:
        if session.get(ObjectHead, resource_id):
            return snapshot(session, resource_id)
        entry = session.get(GraphResource, resource_id)
        identity = session.get(ResourceIdentity, resource_id)
        objects = complete_node_timestamps(import_prg(entry.content), int(identity.created_at * 1000) if identity else None)
        validate_objects(objects)
        # Changing the ordinary revision fences out legacy saves already in flight.
        result = session.execute(update(GraphResource).where(GraphResource.id == resource_id,
            GraphResource.revision == body.expectedRevision).values(revision=body.expectedRevision + 1))
        if result.rowcount != 1:
            session.rollback()
            raise HTTPException(409, '文件已有新版本，请刷新后启用协作')
        session.add(ObjectHead(resource_id=resource_id))
        session.add_all([ObjectValue(resource_id=resource_id, object_id=key, value=value) for key, value in objects.items()])
        session.commit()
        return snapshot(session, resource_id)


class MigrateStorage(BaseModel):
    expectedRevision: int | None = Field(None, ge=0)


@router.post('/{resource_id}/storage/migrate')
async def migrate_storage(resource_id: int, body: MigrateStorage | None = None,
                          session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    """Move one ordinary graph to object storage (idempotent, owner only).

    Same fence as enabling collaboration (CAS on the file revision, so in-flight
    PRG saves get 409 and reopen). Attachments go to the shared content-addressed
    attachment store; the original PRG stays as export template / rollback basis.
    """
    if graph_role(session, resource_id, user) != 'manager':
        raise HTTPException(403, '只有所有者可以迁移存储')
    return await migrate_graph(session, resource_id, None if body is None else body.expectedRevision)


@router.delete('/{resource_id}/collaboration')
async def disable_collaboration(resource_id: int, session: Session = Depends(get_session),
                                user: User = Depends(get_current_active_user)):
    if graph_role(session, resource_id, user) != 'manager':
        raise HTTPException(403, '只有所有者可以结束协作')
    room = rooms.setdefault(resource_id, GraphRoom(resource_id))
    async with room.guard:
        if room.peers:
            raise HTTPException(409, '请所有协作者关闭此文件后再结束协作')
        entry = session.get(GraphResource, resource_id)
        if session.get(ObjectHead, resource_id):
            restore_prg(session, entry, export_prg(entry.content, read_objects(session, resource_id)))
        return dict(enabled=False, revision=entry.revision)


def restore_prg(session: Session, entry: GraphResource, content: bytes) -> None:
    """Leave object storage: the PRG becomes the stored file again (one revision),
    and the object rows, log and head are removed in the same transaction."""
    entry.content = content
    entry.revision += 1
    entry.updated_at = time.time()
    session.add(entry)
    for model in (ObjectValue, ObjectCommit, ObjectHead):
        session.execute(delete(model).where(model.resource_id == entry.id))
    session.commit()


class RollbackStorage(BaseModel):
    # objects: keep every edit made since the migration (attachments are read back
    # from the shared store). original: the PRG kept at migration, unchanged.
    source: Literal['objects', 'original'] = 'objects'
    expectedRevision: int | None = Field(None, ge=0)


@router.post('/{resource_id}/storage/rollback')
async def rollback_storage(resource_id: int, body: RollbackStorage | None = None,
                           session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    """Back to an ordinary PRG file (idempotent, owner only, nobody connected).

    The export is verified to reproduce the current objects before any row is
    removed; a missing or altered attachment refuses the rollback with 422.
    """
    body = body or RollbackStorage()
    if graph_role(session, resource_id, user) != 'manager':
        raise HTTPException(403, '只有所有者可以回滚存储')
    room = rooms.setdefault(resource_id, GraphRoom(resource_id))
    async with room.guard:
        session.expire_all()
        entry = session.get(GraphResource, resource_id)
        if not session.get(ObjectHead, resource_id):
            return {'rolledBack': False, 'alreadyPrg': True, 'revision': entry.revision}
        if room.peers:
            raise HTTPException(409, '请所有协作者关闭此文件后再回滚')
        if body.expectedRevision is not None and entry.revision != body.expectedRevision:
            raise HTTPException(409, f'文件版本已变为 {entry.revision}，请重新读取')
        if body.source == 'original':
            content = entry.content
        else:
            objects = read_objects(session, resource_id)
            content = export_prg(entry.content, objects)
            exported = import_prg(content)
            if exported.keys() != objects.keys() or any(
                    (attachment_bytes(objects[key]) != attachment_bytes(exported[key])) if key.startswith('@attachment:')
                    else exported[key] != objects[key] for key in objects):
                raise HTTPException(422, '回滚校验失败：导出的 PRG 与当前对象不一致，未做任何修改')
        restore_prg(session, entry, content)
        return {'rolledBack': True, 'source': body.source, 'revision': entry.revision}
