"""Authenticated PG collaboration endpoint; no token in URLs or presence data.

Enable is an explicit owner action after saving the ordinary PRG. The HTTP
snapshot and ordered operation log are the recovery authority. WebSocket
messages carry ephemeral leases/presence and durably acknowledged object edits.
"""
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


def migration_objects(session: Session, content: bytes, created_at: int | None) -> dict[str, dict]:
    """PRG -> object storage with attachments externalized, verified by a round trip.

    The stored PRG is left untouched as the export template and rollback basis.
    Raises 422 with the reason when the objects would not reproduce the graph.
    """
    now = int(time.time() * 1000)  # One clock for every completion below, or missing dates differ by milliseconds.
    objects = complete_node_timestamps(import_prg(content, externalize=True, session=session), created_at, now)
    validate_objects(objects)
    inline = complete_node_timestamps(import_prg(content), created_at, now)
    if objects.keys() != inline.keys():
        raise HTTPException(422, '往返校验失败：外置前后对象集合不一致')
    for key, value in objects.items():
        if key.startswith('@attachment:'):
            if attachment_bytes(value) != attachment_bytes(inline[key]):
                raise HTTPException(422, f'往返校验失败：附件 {key[12:]} 外置后内容不一致')
        elif value != inline[key]:
            raise HTTPException(422, f'往返校验失败：对象 {key} 不一致')
    again = complete_node_timestamps(import_prg(export_prg(content, objects), externalize=True, session=session), created_at, now)
    if again != objects:
        changed = sorted(key for key in again.keys() | objects.keys() if again.get(key) != objects.get(key))
        raise HTTPException(422, f'往返校验失败：导出再导入后不一致（{", ".join(changed[:5])}）')
    return objects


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


async def migrate_graph(session: Session, resource_id: int, expected_revision: int | None = None) -> dict:
    """Provider-side single-graph migration (endpoint and batch CLI share it)."""
    room = rooms.setdefault(resource_id, GraphRoom(resource_id))
    async with room.guard:
        session.expire_all()
        entry = session.get(GraphResource, resource_id)
        if session.get(ObjectHead, resource_id):
            return {'migrated': False, 'alreadyMigrated': True, 'revision': entry.revision}
        expected = entry.revision if expected_revision is None else expected_revision
        if not entry.content:
            raise HTTPException(409, '空文件无需迁移，请先保存内容')
        identity = session.get(ResourceIdentity, resource_id)
        try:
            objects = migration_objects(session, entry.content, int(identity.created_at * 1000) if identity else None)
        except HTTPException:
            session.rollback()
            raise
        result = session.execute(update(GraphResource).where(GraphResource.id == resource_id,
            GraphResource.revision == expected).values(revision=expected + 1))
        if result.rowcount != 1:
            session.rollback()
            raise HTTPException(409, '文件已有新版本，请刷新后再迁移')
        session.add(ObjectHead(resource_id=resource_id))
        session.add_all([ObjectValue(resource_id=resource_id, object_id=key, value=value) for key, value in objects.items()])
        session.commit()
        return {'migrated': True, 'alreadyMigrated': False, 'revision': expected + 1, 'objects': len(objects),
                'attachments': sum(key.startswith('@attachment:') for key in objects)}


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


def merge_fields(key: str, base: dict | None, mine: dict | None, theirs: dict | None) -> dict | None:
    """Field-level three-way merge of one object; the same field changed differently is a 409."""
    if not (isinstance(base, dict) and isinstance(mine, dict) and isinstance(theirs, dict)):
        raise HTTPException(409, f'对象 {key} 一方删除、另一方修改，上传的 PRG 与之冲突，未保存')
    missing, result, conflicts = object(), {}, []
    for name in dict.fromkeys([*theirs, *mine]):
        b, m, t = base.get(name, missing), mine.get(name, missing), theirs.get(name, missing)
        value = m if m == t or b == t else t if b == m else conflicts.append(name) or t
        if value is not missing:
            result[name] = value
    if conflicts:
        raise HTTPException(409, f'对象 {key} 的字段 {"、".join(conflicts)} 已被其他人改成不同的值，上传的 PRG 与之冲突，未保存')
    return result


def prg_changes(base: dict | None, mine: dict, theirs: dict) -> dict[str, dict | None]:
    """Object changes for an uploaded PRG (`mine`) against stored objects (`theirs`).

    With `base` (the revision the uploader edited) only the uploader's own changes
    apply, three-way and field by field: only a field of one object both sides
    changed to different values (or delete versus edit) is a 409 conflict.
    Without it the upload replaces the graph. Gallery objects missing from the
    upload are never deleted: native PG drops that namespace on save.
    """
    reference = theirs if base is None else base
    changes = {}
    for key in reference.keys() | mine.keys():
        if key.startswith('@gallery:') and key not in mine:
            continue
        if mine.get(key) == reference.get(key):
            continue
        value = mine.get(key)
        if base is not None and theirs.get(key) not in (base.get(key), value):
            value = merge_fields(key, base.get(key), value, theirs.get(key))
        if theirs.get(key) != value:
            changes[key] = value
    return changes


async def write_prg_to_objects(session: Session, user: User, resource_id: int, data: bytes,
                               base: bytes | None, expected: int) -> dict:
    """PUT /content on an object-stored graph: one whole-graph replacement commit
    (CAS on `expected` without a base, three-way merge with one), broadcast to
    live editors like any other operation. Attachments are externalized."""
    from backend.api.project_graph_agent_view import commit_objects
    entry = session.get(GraphResource, resource_id)
    if base is None and entry.revision != expected:  # Before any attachment is stored.
        raise HTTPException(409, '另一页面已更新此文件，请重新加载后编辑')
    identity = session.get(ResourceIdentity, resource_id)
    created_at = int(identity.created_at * 1000) if identity else None
    mine = complete_node_timestamps(import_prg(data, externalize=True, session=session), created_at)
    base_objects = import_prg(base, externalize=True, session=session) if base else None

    def build(objects: dict):
        changes = prg_changes(base_objects, mine, objects)
        return changes, {'replaced': len(changes)}
    return await commit_objects(session, user, resource_id, build, None if base else expected,
                                'prg:' + uuid.uuid4().hex)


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


@router.websocket('/{resource_id}/collaboration/socket')
async def collaborate(socket: WebSocket, resource_id: int, session: Session = Depends(get_session)):
    await serve_socket(socket, resource_id, session, rooms.setdefault(resource_id, GraphRoom(resource_id)))
