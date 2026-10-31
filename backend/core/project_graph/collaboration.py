"""PG provider for CodeYun collaboration: UUID/reference/order invariants only.

Object leases, durable commits, authentication and socket delivery are shared
with future document providers. PRG archive conversion stays in codec.py.
"""
import time
import uuid
from typing import Any
from fastapi import HTTPException
from sqlalchemy import update
from sqlalchemy.orm import load_only
from sqlmodel import Session
from backend.models import GraphResource, ResourceIdentity, User
from backend.core.resources.catalog import resource_role, ROLE_RANK
from backend.core.project_graph.gallery import validate_gallery
from backend.core.project_graph.document_refs import reinlined_nodes, validate_refs
from backend.core.project_graph.node_timestamps import validate_node_times, validate_node_timestamps, complete_node_timestamps
from backend.core.collaboration.objects import (
    ObjectRoom, ObjectHead, Peer, read_objects, rooms, object_size, MAX_OBJECTS, MAX_BYTES, MAX_BATCH,
)

def graph_role(session: Session, resource_id: int, user: User) -> str:
    entry = session.get(GraphResource, resource_id, options=[load_only(
        GraphResource.id, GraphResource.owner_id, GraphResource.deleted, GraphResource.kind)])
    if not entry or entry.deleted or entry.kind != 'document' or not user.is_active:
        raise HTTPException(404, '文件不存在')
    role = resource_role(session, 'project_graph', resource_id, entry.owner_id, user)
    if not ROLE_RANK.get(role, 0):
        raise HTTPException(404, '文件不存在')
    return role


def references(value: Any) -> set[str]:
    if isinstance(value, list):
        return set().union(*(references(item) for item in value))
    if isinstance(value, dict):
        if '$graphRef' in value:
            return {str(value['$graphRef'])}
        return set().union(*(references(item) for item in value.values()))
    return set()


def validate_value(key: str, value: dict, objects: dict) -> None:
    if not key or len(key) > 200 or not isinstance(value, dict):
        raise HTTPException(422, '无效图对象')
    if not key.startswith('@') and value.get('uuid') != key:
        raise HTTPException(422, '图对象身份不一致')
    if not key.startswith('@'):
        validate_node_times(value)
    if not key.startswith('@gallery:') and references(value) - objects.keys():
        raise HTTPException(409, '操作会留下悬空连线或分组引用，请连同关联对象一起修改')
    try:
        validate_refs({key: value})
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def validate_order(objects: dict) -> None:
    order = objects.get('@order', {}).get('value')
    if not isinstance(order, list) or any(not isinstance(key, str) for key in order) or len(order) != len(set(order)) or set(order) != {key for key in objects if not key.startswith('@')}:
        raise HTTPException(422, '对象顺序与对象集合不一致')


def validate_objects(objects: dict[str, dict]) -> None:
    if len(objects) > MAX_OBJECTS or sum(object_size(key, value) for key, value in objects.items()) + 2 > MAX_BYTES:
        raise HTTPException(413, '图文件超过协作容量限制')
    for key, value in objects.items():
        validate_value(key, value, objects)
    validate_order(objects)
    validate_gallery(objects)
    validate_node_timestamps(objects)


class GraphProvider:
    role = staticmethod(graph_role)

    def validate(self, objects: dict, changes: list[dict]) -> None:
        for change in changes:
            if change['after'] is not None:
                validate_value(change['id'], change['after'], objects)
                # `before` already matched the durable value, so this is the
                # authoritative linked → inline check (stale edit / undo past promotion).
                if isinstance(change['before'], dict) and reinlined_nodes(
                        {change['id']: change['before']}, {change['id']: change['after']}):
                    raise HTTPException(409, '节点正文已转为独立文档，不能用旧的内联正文覆盖；本地修改已保留')
        # Deletion may invalidate references in otherwise unchanged objects.
        if any(change['after'] is None for change in changes):
            for key, value in objects.items():
                validate_value(key, value, objects)
        validate_order(objects)
        validate_gallery(objects)
        validate_node_timestamps(objects)

    def history_floor(self, session: Session, resource_id: int, role: str) -> int:
        """Non-owners never replay operations at or before a document-reference
        change (bodies now governed by document ACL); same rule as GET /ops."""
        from sqlmodel import func, select
        from backend.core.collaboration.objects import ObjectCommit, retained_floor
        from backend.core.project_graph.document_refs import REFERENCE_MUTATION_PREFIX
        pruned = retained_floor(session, resource_id, REFERENCE_MUTATION_PREFIX)  # retention line, every role
        if role == 'manager':
            return pruned
        return max(pruned, session.exec(select(func.max(ObjectCommit.revision)).where(ObjectCommit.resource_id == resource_id,
            ObjectCommit.mutation_id.startswith(REFERENCE_MUTATION_PREFIX))).one() or 0)

    def touch(self, session: Session, resource_id: int) -> None:
        session.execute(update(GraphResource).where(GraphResource.id == resource_id).values(
            revision=GraphResource.revision + 1, updated_at=time.time()))

provider = GraphProvider()

class GraphRoom(ObjectRoom):
    def __init__(self, resource_id: int):
        super().__init__(resource_id, provider)

    def complete_node_times(self, session: Session) -> None:
        """Under guard, complete legacy dates through the ordinary durable log.

        Use the same locks/CAS/broadcast as edits, so connected clients receive
        exactly the persisted values. No creation date is recomputed per client.
        """
        if session.get(ObjectHead, self.resource_id) is None:
            return
        entry = session.get(GraphResource, self.resource_id)
        identity = session.get(ResourceIdentity, self.resource_id)
        before = read_objects(session, self.resource_id)
        after = complete_node_timestamps(before, int(identity.created_at * 1000) if identity else None)
        changes = [dict(id=key, before=value, after=after[key]) for key, value in before.items() if value != after[key]]
        peer = Peer(socket=None, user_id=entry.owner_id, name='节点时间补齐', role='manager')
        for start in range(0, len(changes), MAX_BATCH):
            batch = changes[start:start + MAX_BATCH]
            tokens = self.acquire(peer, [change['id'] for change in batch])
            try:
                message = self.commit(session, peer, dict(mutationId='node-times-' + uuid.uuid4().hex, changes=batch, tokens=tokens))
                self.broadcast(message)
            finally:
                self.release(peer)
