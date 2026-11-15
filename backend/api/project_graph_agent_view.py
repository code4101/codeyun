"""Structured graph views and node-level writes for AI agents: /files/{id}/agent/...

Auth: user JWT, or the device master token acting as the graph owner
(agent_user). Reads need viewer access; node/edge writes need editor and are committed by
the server (PRG CAS or collaboration room), so agents never touch PRG bytes. Ordinary and collaborative storage read through the
same object map (graph_objects); linked node bodies go through the note-docs
provider ACL, so an unreadable document contributes an empty body.
A body given to a new node becomes its independent document (same as
"promote"), created in the graph edit's transaction; PATCH body on a linked
node rewrites that document, while legacy inline bodies stay inline.
Shapes and semantics: backend/core/project_graph/agent_view.py.
"""
from __future__ import annotations

import asyncio
import base64
import time
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlmodel import Session, select

from backend.core.notes import documents as note_docs
from backend.core.access.auth import (extract_api_token, get_current_active_user, get_current_user_from_token,
    oauth2_scheme_optional, validate_api_token_value)
from backend.core.collaboration.objects import ObjectCommit, ObjectHead, Peer, as_field_patch, rooms
from backend.core.notes.document_formats import validate_note_body
from backend.core.project_graph.codec import export_prg
from backend.core.project_graph import agent_view as view
from backend.core.project_graph.ops import compile_ops
from backend.core.project_graph import document_refs as refs
from backend.core.project_graph.collaboration import GraphRoom
from backend.db import get_session
from backend.models import GraphResource, ResourceIdentity, User

router = APIRouter()
API_PREFIX = '/api/project-graph/files'


def optional_jwt_user(token: str | None = Depends(oauth2_scheme_optional),
                      session: Session = Depends(get_session)) -> User | None:
    """The JWT session user, or None when the bearer is absent or not a user JWT."""
    if not token:
        return None
    try:
        return get_current_user_from_token(token, session)
    except HTTPException:
        return None


async def agent_user(resource_id: int, jwt_user: User | None = Depends(optional_jwt_user),
                     authorization: str | None = Header(None), x_device_token: str | None = Header(None),
                     session: Session = Depends(get_session)) -> User:
    """JWT user unchanged; otherwise the CodeYun device master token (as for
    /api/device-agent, X-Device-Token or Bearer) acts as the graph's owner.

    Not a privilege extension: that token can already delegate arbitrary local
    execution through device-agent. Only this /agent/* router accepts it.
    """
    if jwt_user is not None:
        return await get_current_active_user(jwt_user)
    token = extract_api_token(authorization=authorization, x_device_token=x_device_token)
    unauthorized = HTTPException(401, 'Could not validate credentials', headers={'WWW-Authenticate': 'Bearer'})
    if not token:
        raise unauthorized
    try:
        validate_api_token_value(token)
    except HTTPException as exc:
        raise unauthorized from exc
    entry = session.get(GraphResource, resource_id)
    owner = session.get(User, entry.owner_id) if entry and not entry.deleted else None
    if owner is None:
        raise HTTPException(404, '文件不存在')
    return owner


def body_reader(session: Session, user: User):
    """`body(node_id, node) -> Plate value` the user may read; cached per request."""
    documents: dict[str, list] = {}

    def body(node_id: str, node: dict) -> list:
        if refs.unresolved_origin(node) is not None:
            return []
        ref = refs.document_ref(node)
        if ref is None:
            details = node.get('details')
            return details if isinstance(details, list) else []
        if ref not in documents:
            try:
                note, _ = note_docs.require_note_doc(session, ref, user, 'viewer')
            except HTTPException:
                documents[ref] = []
            else:
                value = note_docs.plate_value(note)
                documents[ref] = value if value is not None else [
                    {'type': 'p', 'children': [{'text': note.content or ''}]}]
        return documents[ref]
    return body


async def load(session: Session, user: User, resource_id: int) -> tuple[GraphResource, dict, bool, int | None]:
    from backend.api.project_graph_documents import _owned, graph_objects
    room = rooms.setdefault(resource_id, GraphRoom(resource_id))
    async with room.guard:
        entry = _owned(session, user, resource_id, 'viewer')
        objects, collaborative = graph_objects(session, entry)
    identity = session.get(ResourceIdentity, resource_id)
    return entry, objects, collaborative, int(identity.created_at * 1000) if identity else None


def image_address(resource_id: int):
    return lambda node_id, index: f'{API_PREFIX}/{resource_id}/agent/nodes/{node_id}/images/{index}'


@router.get('/{resource_id}/agent/overview')
async def agent_overview(resource_id: int, session: Session = Depends(get_session),
                         user: User = Depends(agent_user)):
    entry, objects, collaborative, created = await load(session, user, resource_id)
    meta = {'id': entry.id, 'title': entry.title, 'revision': entry.revision,
            'updatedAt': int(entry.updated_at * 1000), 'createdAt': created, 'collaborative': collaborative}
    return view.overview(objects, meta, body_reader(session, user), f'{API_PREFIX}/{resource_id}/agent', created)


@router.get('/{resource_id}/agent/nodes')
async def agent_nodes(resource_id: int, sort: Literal['created_desc', 'created_asc', 'updated_desc'] = 'created_desc',
                      limit: int = Query(50, ge=1, le=1000), offset: int = Query(0, ge=0),
                      q: str | None = Query(None, max_length=200), todo: bool = False,
                      session: Session = Depends(get_session), user: User = Depends(agent_user)):
    _, objects, _, created = await load(session, user, resource_id)
    return view.node_list(objects, body_reader(session, user), sort, limit, offset, q, created, todo)


@router.get('/{resource_id}/agent/todos/due')
async def agent_todos_due(resource_id: int, now: str | None = Query(None, max_length=64),
                          session: Session = Depends(get_session), user: User = Depends(agent_user)):
    """Due todos with prerequisite state; the scheduler decides dispatch or postpone."""
    from datetime import datetime, timezone
    from backend.core.project_graph import todos
    try:
        moment = todos.parse_time(now) if now else datetime.now(timezone.utc).astimezone()
    except ValueError as exc:
        raise HTTPException(422, f'now 无效：{exc}') from exc
    _, objects, _, created = await load(session, user, resource_id)
    nodes, edges = view.split(objects, created)
    return {'now': moment.isoformat(), 'items': todos.due(nodes, edges, moment)}


@router.get('/{resource_id}/agent/graph')
async def agent_graph(resource_id: int, format: Literal['json', 'md'] = 'json',
                      session: Session = Depends(get_session), user: User = Depends(agent_user)):
    entry, objects, _, created = await load(session, user, resource_id)
    if format == 'md':
        return PlainTextResponse(view.graph_markdown(objects, entry.title, created), media_type='text/markdown')
    return view.graph(objects, created)


@router.get('/{resource_id}/agent/nodes/{node_id}')
async def agent_node(resource_id: int, node_id: str, depth: int = Query(0, ge=0, le=2),
                     session: Session = Depends(get_session), user: User = Depends(agent_user)):
    _, objects, _, created = await load(session, user, resource_id)
    result = view.node_detail(objects, node_id, body_reader(session, user), image_address(resource_id), depth, created)
    if result is None:
        raise HTTPException(404, '节点不存在')
    return result


class AddNode(BaseModel):
    title: str = Field(max_length=2000)
    body: str | None = Field(None, max_length=200_000)
    parentId: str | None = None
    expectedRevision: int | None = Field(None, ge=0)


class EditNode(BaseModel):
    title: str | None = Field(None, max_length=2000)
    body: str | None = Field(None, max_length=200_000)
    # Partial todo update; explicit null removes the node's todo (see core/project_graph/todos.py).
    todo: dict | None = None
    expectedRevision: int | None = Field(None, ge=0)


class AddEdge(BaseModel):
    source: str
    target: str
    label: str = Field('', max_length=2000)
    expectedRevision: int | None = Field(None, ge=0)


LEASE_WAIT_SECONDS = 20.0
LEASE_POLL_SECONDS = 0.5


class _Leased(Exception):
    """A live editor holds one of the objects this agent edit touches."""
    def __init__(self, key: str, name: str, remaining: float, title: str):
        super().__init__(key)
        self.key, self.name, self.remaining, self.title = key, name, remaining, title


async def commit_objects(session: Session, user: User, resource_id: int, build, expected: int | None,
                         mutation_id: str | None = None) -> dict:
    """See `_commit_objects`. A person's edit lease is waited out (re-reading and rebuilding after it
    ends, about LEASE_WAIT_SECONDS at most); then 423 "X 正在编辑节点 Y"."""
    deadline = time.monotonic() + LEASE_WAIT_SECONDS
    while True:
        try:
            return await _commit_objects(session, user, resource_id, build, expected, mutation_id)
        except _Leased as busy:
            left = deadline - time.monotonic()
            if left <= 0:
                raise HTTPException(423, {'message': f'{busy.name} 正在编辑节点 {busy.title}', 'objectId': busy.key})
            await asyncio.sleep(min(max(busy.remaining, 0.2), LEASE_POLL_SECONDS, left))  # re-check: a released lease ends the wait


async def _commit_objects(session: Session, user: User, resource_id: int, build, expected: int | None,
                          mutation_id: str | None = None) -> dict:
    """Apply `build(objects) -> (changes, result)` as one graph edit (editor).

    Ordinary storage: CAS on the PRG revision; collaborative storage: one room
    commit broadcast to live editors. With `expected` a stale revision is 409;
    without it lost races re-read and rebuild. The response carries the applied
    `changes` ({objectId: after | None}). A collaborative `mutation_id` already
    committed by the same user replays its durable result instead of reapplying.
    """
    from backend.api.project_graph_documents import ATTEMPTS, _owned, graph_objects
    room = rooms.setdefault(resource_id, GraphRoom(resource_id))
    for attempt in range(ATTEMPTS):
        session.expire_all()
        async with room.guard:
            entry = _owned(session, user, resource_id, 'editor')
            if entry.kind != 'document':
                raise HTTPException(422, '目标不是文件')
            if mutation_id is not None:
                done = session.get(ObjectCommit, (resource_id, mutation_id))
                if done is not None:
                    if done.user_id != user.id:
                        raise HTTPException(409, '操作标识重复')
                    return {'revision': entry.revision, 'collaborative': True, 'replayed': True,
                            'changes': {c['id']: c['after'] for c in done.changes}}
            if expected is not None and entry.revision != expected:
                raise HTTPException(409, f'文件版本已变为 {entry.revision}，请重新读取')
            objects, collaborative = graph_objects(session, entry)
            try:
                changes, result = build(objects)
            except (IntegrityError, OperationalError):
                session.rollback()  # Document identity allocation raced another writer.
                if attempt == ATTEMPTS - 1:
                    raise HTTPException(409, '文件正在更新，请重试')
                continue
            except LookupError as exc:
                session.rollback()
                raise HTTPException(404, str(exc)) from exc
            except PermissionError as exc:
                session.rollback()
                raise HTTPException(409, str(exc)) from exc
            except ValueError as exc:
                session.rollback()
                raise HTTPException(422, str(exc)) from exc
            except Exception:
                session.rollback()
                raise
            if not changes:
                session.rollback()
                return {**result, 'revision': entry.revision, 'changes': {}}
            try:
                if collaborative:
                    peer = Peer(socket=None, user_id=user.id, name='Agent', role='editor')
                    for key in changes:
                        held = room.holder(key, peer)
                        if held:
                            session.rollback()
                            item = objects.get(key) or {}
                            raise _Leased(key, held[0], held[1], str(item.get('text') or item.get('title') or key)[:80])
                    tokens = room.acquire(peer, list(changes))
                    try:
                        message = room.commit(session, peer, {'mutationId': mutation_id or 'agent:' + uuid.uuid4().hex, 'tokens': tokens,
                            'changes': [as_field_patch({'id': k, 'before': objects.get(k), 'after': v}) for k, v in changes.items()]})
                        room.broadcast(message)
                    finally:
                        room.release(peer)
                else:
                    merged = {k: v for k, v in {**objects, **changes}.items() if v is not None}
                    content = await asyncio.to_thread(export_prg, entry.content, merged)
                    written = session.execute(update(GraphResource).where(
                        GraphResource.id == resource_id, GraphResource.deleted == False,
                        GraphResource.revision == entry.revision,
                        ~select(ObjectHead).where(ObjectHead.resource_id == resource_id).exists()
                    ).values(content=content, revision=entry.revision + 1, updated_at=time.time()))
                    if written.rowcount != 1:
                        session.rollback()
                        if expected is not None:
                            raise HTTPException(409, '文件已有新版本，请重新读取')
                        continue
                    session.commit()
                session.expire_all()
                return {**result, 'revision': session.get(GraphResource, resource_id).revision,
                        'collaborative': collaborative, 'changes': changes}
            except HTTPException as exc:
                session.rollback()
                if exc.status_code not in (409, 423) or expected is not None or attempt == ATTEMPTS - 1:
                    raise
            except (IntegrityError, OperationalError):
                session.rollback()
                if attempt == ATTEMPTS - 1:
                    raise HTTPException(409, '文件正在更新，请重试')
            except ValueError as exc:
                session.rollback()
                raise HTTPException(422, str(exc)) from exc
    raise HTTPException(409, '文件更新频繁，请稍后重试')


def now_ms() -> int:
    return int(time.time() * 1000)


def body_document(session: Session, user: User, title: str, value: list) -> str:
    """New Plate document holding `value`, staged in `session` (commits with the graph edit)."""
    content = note_docs.plate_envelope(value)
    try:
        validate_note_body('plate', content)
    except ValueError as exc:
        raise HTTPException(422, f'正文无法保存为文档：{exc}') from exc
    note = note_docs.build_plate_note_doc(session, user, title=title.strip() or '未命名文档', content=content)
    session.flush()
    return note_docs.public_note_doc_id(note)


@router.post('/{resource_id}/agent/nodes')
async def agent_add_node(resource_id: int, body: AddNode, session: Session = Depends(get_session),
                         user: User = Depends(agent_user)):
    """A non-empty body is stored as the node's independent document, never inline."""
    node_id, edge_id = str(uuid.uuid4()), str(uuid.uuid4())

    def build(objects: dict):
        changes, result = view.add_node(objects, node_id, edge_id, body.title, body.body, body.parentId, now_ms())
        details = changes[node_id]['details']
        if details:
            document_id = body_document(session, user, body.title, details)
            changes[node_id] = {**changes[node_id], 'details': refs.ref_details(document_id)}
            result = {**result, 'documentId': document_id}
        return changes, result
    return await commit_objects(session, user, resource_id, build, body.expectedRevision)


@router.patch('/{resource_id}/agent/nodes/{node_id}')
async def agent_edit_node(resource_id: int, node_id: str, body: EditNode, session: Session = Depends(get_session),
                          user: User = Depends(agent_user)):
    """Body of a linked node is written into its document (document ACL, editor);
    the first body of a blank node becomes its new document; legacy inline
    bodies keep the in-place replacement (never migrated)."""
    from backend.api.project_graph_documents import update_document_body
    document_id = None
    if body.body is not None:
        entry, objects, _, _ = await load(session, user, resource_id)
        if body.expectedRevision is not None and entry.revision != body.expectedRevision:
            raise HTTPException(409, f'文件版本已变为 {entry.revision}，请重新读取')
        document_id = refs.document_ref(view.stage_node(objects, node_id))
    body_changed = False
    if document_id is not None:
        value = view.markdown_to_plate(body.body)
        body_changed = update_document_body(session, user, document_id, lambda _: value,
                                            'agent:' + uuid.uuid4().hex)
    inline_body = None if document_id is not None else body.body

    def build(objects: dict):
        before = view.stage_node(objects, node_id)
        changes, result = view.edit_node(objects, node_id, body.title, inline_body, now_ms())
        details = changes.get(node_id, {}).get('details')
        if details and refs.node_state(before) == 'none':  # First body of a blank node.
            created = body_document(session, user, str(changes[node_id].get('text') or ''), details)
            changes[node_id] = {**changes[node_id], 'details': refs.ref_details(created)}
            result = {**result, 'documentId': created}
        return changes, result
    result = await commit_objects(session, user, resource_id, build, body.expectedRevision)
    if 'todo' in body.model_fields_set:  # Partial todo update, null removes it.
        todo = await commit_objects(session, user, resource_id,
                                    ops_build([{'op': 'update_todo', 'id': node_id, 'todo': body.todo}]), None)
        result = {**result, 'todo': todo.get('todo'), 'revision': todo['revision'],
                  'changed': bool(result.get('changed')) or bool(todo.get('changed'))}
    if document_id is not None:
        result = {**result, 'changed': result.get('changed', True) or body_changed, 'documentId': document_id}
    return result


def ops_build(ops: list[dict]):
    """Builder for commit_objects: compile atomic operations; the first result is the endpoint result."""
    def build(objects: dict):
        changes, results = compile_ops(objects, ops, now_ms())
        return changes, {**(results[0] if len(results) == 1 else {'results': results}), 'ops': ops}
    return build


class ApplyOps(BaseModel):
    ops: list[dict] = Field(min_length=1, max_length=200)
    opId: str = Field(min_length=1, max_length=100)
    baseRevision: int | None = Field(None, ge=0)


@router.post('/{resource_id}/ops')
async def apply_ops(resource_id: int, body: ApplyOps, session: Session = Depends(get_session),
                    user: User = Depends(agent_user)):
    """Atomic graph operations (see backend/core/project_graph/ops.py) as one edit.

    Returns {revision, ops, changes, results?}; `changes` maps object id → value
    after (None = deleted). Collaborative graphs commit through the room with
    mutationId = opId, so a retried opId replays (`replayed: true`) instead of
    reapplying; ordinary graphs use the PRG CAS write (pass baseRevision to make
    a retry safe). A stale baseRevision is 409.
    """
    from backend.api.project_graph_documents import readable_document
    for op in body.ops:
        if isinstance(op, dict) and op.get('op') == 'attach_doc' and op.get('docId') is not None:
            try:
                target = refs.normalize_document_id(op['docId'])
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            if readable_document(session, user, target).format_type not in note_docs.DOCUMENT_FORMATS:
                raise HTTPException(422, '不支持的文档格式')
    result = await commit_objects(session, user, resource_id, ops_build(body.ops), body.baseRevision, body.opId)
    return {**result, 'ops': body.ops, 'opId': body.opId}


@router.delete('/{resource_id}/agent/nodes/{node_id}')
async def agent_remove_node(resource_id: int, node_id: str, expectedRevision: int | None = Query(None, ge=0),
                            session: Session = Depends(get_session), user: User = Depends(agent_user)):
    return await commit_objects(session, user, resource_id, ops_build([{'op': 'delete_node', 'id': node_id}]),
                                expectedRevision)


@router.post('/{resource_id}/agent/edges')
async def agent_add_edge(resource_id: int, body: AddEdge, session: Session = Depends(get_session),
                         user: User = Depends(agent_user)):
    return await commit_objects(session, user, resource_id, ops_build([{'op': 'create_edge', 'id': str(uuid.uuid4()),
        'source': body.source, 'target': body.target, 'label': body.label}]), body.expectedRevision)


@router.delete('/{resource_id}/agent/edges/{edge_id}')
async def agent_remove_edge(resource_id: int, edge_id: str, expectedRevision: int | None = Query(None, ge=0),
                            session: Session = Depends(get_session), user: User = Depends(agent_user)):
    return await commit_objects(session, user, resource_id, ops_build([{'op': 'delete_edge', 'id': edge_id}]),
                                expectedRevision)


@router.get('/{resource_id}/agent/nodes/{node_id}/images/{index}')
async def agent_node_image(resource_id: int, node_id: str, index: int,
                           session: Session = Depends(get_session), user: User = Depends(agent_user)):
    _, objects, _, created = await load(session, user, resource_id)
    nodes, _ = view.split(objects, created)
    if node_id not in nodes:
        raise HTTPException(404, '节点不存在')
    images = view.images_of(body_reader(session, user)(node_id, nodes[node_id]))
    if not 0 <= index < len(images):
        raise HTTPException(404, '图片不存在')
    data = view.image_data(images[index]['url'])
    if data is None:
        raise HTTPException(404, '图片不是内嵌数据，请直接访问其 URL')
    try:
        content = base64.b64decode(data[1], validate=True)
    except ValueError as exc:
        raise HTTPException(422, '图片数据无效') from exc
    return Response(content, media_type=data[0])
