"""Structured graph views and node-level writes for AI agents: /files/{id}/agent/...

Auth: user JWT, or the device master token acting as the graph owner
(agent_user). Reads need viewer access; node/edge writes need editor and are committed by
the server (PRG CAS or collaboration room), so agents never touch PRG bytes. Ordinary and collaborative storage read through the
same object map (graph_objects); linked node bodies go through the note-docs
provider ACL, so an unreadable document contributes an empty body.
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
from sqlmodel import Session, select

from backend.api import note_docs
from backend.core.access.auth import (extract_api_token, get_current_active_user, get_current_user_from_token,
    oauth2_scheme_optional, validate_api_token_value)
from backend.core.collaboration.objects import ObjectHead, Peer, rooms
from backend.core.project_graph.codec import export_prg
from backend.core.project_graph import agent_view as view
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
                      q: str | None = Query(None, max_length=200),
                      session: Session = Depends(get_session), user: User = Depends(agent_user)):
    _, objects, _, created = await load(session, user, resource_id)
    return view.node_list(objects, body_reader(session, user), sort, limit, offset, q, created)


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
    expectedRevision: int | None = Field(None, ge=0)


class AddEdge(BaseModel):
    source: str
    target: str
    label: str = Field('', max_length=2000)
    expectedRevision: int | None = Field(None, ge=0)


async def commit_objects(session: Session, user: User, resource_id: int, build, expected: int | None) -> dict:
    """Apply `build(objects) -> (changes, result)` as one graph edit (editor).

    Ordinary storage: CAS on the PRG revision; collaborative storage: one room
    commit broadcast to live editors. With `expected` a stale revision is 409;
    without it lost races re-read and rebuild.
    """
    from backend.api.project_graph_documents import ATTEMPTS, _owned, graph_objects
    room = rooms.setdefault(resource_id, GraphRoom(resource_id))
    for attempt in range(ATTEMPTS):
        session.expire_all()
        async with room.guard:
            entry = _owned(session, user, resource_id, 'editor')
            if entry.kind != 'document':
                raise HTTPException(422, '目标不是文件')
            if expected is not None and entry.revision != expected:
                raise HTTPException(409, f'文件版本已变为 {entry.revision}，请重新读取')
            objects, collaborative = graph_objects(session, entry)
            try:
                changes, result = build(objects)
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
            except PermissionError as exc:
                raise HTTPException(409, str(exc)) from exc
            if not changes:
                return {**result, 'revision': entry.revision}
            try:
                if collaborative:
                    peer = Peer(socket=None, user_id=user.id, name='Agent', role='editor')
                    tokens = room.acquire(peer, list(changes))
                    try:
                        message = room.commit(session, peer, {'mutationId': 'agent:' + uuid.uuid4().hex, 'tokens': tokens,
                            'changes': [{'id': k, 'before': objects.get(k), 'after': v} for k, v in changes.items()]})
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
                        'collaborative': collaborative}
            except HTTPException as exc:
                session.rollback()
                if exc.status_code not in (409, 423) or expected is not None or attempt == ATTEMPTS - 1:
                    raise
            except ValueError as exc:
                session.rollback()
                raise HTTPException(422, str(exc)) from exc
    raise HTTPException(409, '文件更新频繁，请稍后重试')


def now_ms() -> int:
    return int(time.time() * 1000)


@router.post('/{resource_id}/agent/nodes')
async def agent_add_node(resource_id: int, body: AddNode, session: Session = Depends(get_session),
                         user: User = Depends(agent_user)):
    node_id, edge_id = str(uuid.uuid4()), str(uuid.uuid4())
    return await commit_objects(session, user, resource_id, lambda objects: view.add_node(
        objects, node_id, edge_id, body.title, body.body, body.parentId, now_ms()), body.expectedRevision)


@router.patch('/{resource_id}/agent/nodes/{node_id}')
async def agent_edit_node(resource_id: int, node_id: str, body: EditNode, session: Session = Depends(get_session),
                          user: User = Depends(agent_user)):
    return await commit_objects(session, user, resource_id, lambda objects: view.edit_node(
        objects, node_id, body.title, body.body, now_ms()), body.expectedRevision)


@router.delete('/{resource_id}/agent/nodes/{node_id}')
async def agent_remove_node(resource_id: int, node_id: str, expectedRevision: int | None = Query(None, ge=0),
                            session: Session = Depends(get_session), user: User = Depends(agent_user)):
    return await commit_objects(session, user, resource_id, lambda objects: view.remove_node(objects, node_id),
                                expectedRevision)


@router.post('/{resource_id}/agent/edges')
async def agent_add_edge(resource_id: int, body: AddEdge, session: Session = Depends(get_session),
                         user: User = Depends(agent_user)):
    edge_id = str(uuid.uuid4())
    return await commit_objects(session, user, resource_id, lambda objects: view.add_edge(
        objects, edge_id, body.source, body.target, body.label, now_ms()), body.expectedRevision)


@router.delete('/{resource_id}/agent/edges/{edge_id}')
async def agent_remove_edge(resource_id: int, edge_id: str, expectedRevision: int | None = Query(None, ge=0),
                            session: Session = Depends(get_session), user: User = Depends(agent_user)):
    return await commit_objects(session, user, resource_id, lambda objects: view.remove_edge(objects, edge_id),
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
