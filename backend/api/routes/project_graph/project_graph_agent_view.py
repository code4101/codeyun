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
from backend.core.project_graph import edits as application
from backend.core.project_graph.edits import AddEdge, AddNode, ApplyOps, EditNode, body_document
from backend.core.project_graph.edits import API_PREFIX, body_reader, image_address, load, now_ms, ops_build
from backend.core.project_graph.edits import (
    LEASE_POLL_SECONDS,
    LEASE_WAIT_SECONDS,
    _Leased,
    _commit_objects,
    commit_objects,
)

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












@router.post('/{resource_id}/agent/nodes')
async def agent_add_node(resource_id: int, body: AddNode, session: Session = Depends(get_session),
                         user: User = Depends(agent_user)):
    """A non-empty body is stored as the node's independent document, never inline."""
    return await application.agent_add_node(resource_id=resource_id, body=body, session=session, user=user)


@router.patch('/{resource_id}/agent/nodes/{node_id}')
async def agent_edit_node(resource_id: int, node_id: str, body: EditNode, session: Session = Depends(get_session),
                          user: User = Depends(agent_user)):
    """Body of a linked node is written into its document (document ACL, editor);
    the first body of a blank node becomes its new document; legacy inline
    bodies keep the in-place replacement (never migrated)."""
    return await application.agent_edit_node(resource_id=resource_id, node_id=node_id, body=body, session=session, user=user)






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
    return await application.apply_ops(resource_id=resource_id, body=body, session=session, user=user)


@router.delete('/{resource_id}/agent/nodes/{node_id}')
async def agent_remove_node(resource_id: int, node_id: str, expectedRevision: int | None = Query(None, ge=0),
                            session: Session = Depends(get_session), user: User = Depends(agent_user)):
    return await application.agent_remove_node(resource_id=resource_id, node_id=node_id, expectedRevision=expectedRevision, session=session, user=user)


@router.post('/{resource_id}/agent/edges')
async def agent_add_edge(resource_id: int, body: AddEdge, session: Session = Depends(get_session),
                         user: User = Depends(agent_user)):
    return await application.agent_add_edge(resource_id=resource_id, body=body, session=session, user=user)


@router.delete('/{resource_id}/agent/edges/{edge_id}')
async def agent_remove_edge(resource_id: int, edge_id: str, expectedRevision: int | None = Query(None, ge=0),
                            session: Session = Depends(get_session), user: User = Depends(agent_user)):
    return await application.agent_remove_edge(resource_id=resource_id, edge_id=edge_id, expectedRevision=expectedRevision, session=session, user=user)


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
