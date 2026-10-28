"""Read-only structured graph views for AI agents: /files/{id}/agent/...

Viewer access suffices. Ordinary and collaborative storage read through the
same object map (graph_objects); linked node bodies go through the note-docs
provider ACL, so an unreadable document contributes an empty body.
Shapes and semantics: backend/core/project_graph/agent_view.py.
"""
from __future__ import annotations

import base64
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import PlainTextResponse
from sqlmodel import Session

from backend.api import note_docs
from backend.core.access.auth import get_current_active_user
from backend.core.collaboration.objects import rooms
from backend.core.project_graph import agent_view as view
from backend.core.project_graph import document_refs as refs
from backend.core.project_graph.collaboration import GraphRoom
from backend.db import get_session
from backend.models import GraphResource, ResourceIdentity, User

router = APIRouter()
API_PREFIX = '/api/project-graph/files'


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
                         user: User = Depends(get_current_active_user)):
    entry, objects, collaborative, created = await load(session, user, resource_id)
    meta = {'id': entry.id, 'title': entry.title, 'revision': entry.revision,
            'updatedAt': int(entry.updated_at * 1000), 'createdAt': created, 'collaborative': collaborative}
    return view.overview(objects, meta, body_reader(session, user), f'{API_PREFIX}/{resource_id}/agent', created)


@router.get('/{resource_id}/agent/nodes')
async def agent_nodes(resource_id: int, sort: Literal['created_desc', 'created_asc', 'updated_desc'] = 'created_desc',
                      limit: int = Query(50, ge=1, le=1000), offset: int = Query(0, ge=0),
                      q: str | None = Query(None, max_length=200),
                      session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    _, objects, _, created = await load(session, user, resource_id)
    return view.node_list(objects, body_reader(session, user), sort, limit, offset, q, created)


@router.get('/{resource_id}/agent/graph')
async def agent_graph(resource_id: int, format: Literal['json', 'md'] = 'json',
                      session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    entry, objects, _, created = await load(session, user, resource_id)
    if format == 'md':
        return PlainTextResponse(view.graph_markdown(objects, entry.title, created), media_type='text/markdown')
    return view.graph(objects, created)


@router.get('/{resource_id}/agent/nodes/{node_id}')
async def agent_node(resource_id: int, node_id: str, depth: int = Query(0, ge=0, le=2),
                     session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    _, objects, _, created = await load(session, user, resource_id)
    result = view.node_detail(objects, node_id, body_reader(session, user), image_address(resource_id), depth, created)
    if result is None:
        raise HTTPException(404, '节点不存在')
    return result


@router.get('/{resource_id}/agent/nodes/{node_id}/images/{index}')
async def agent_node_image(resource_id: int, node_id: str, index: int,
                           session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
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
