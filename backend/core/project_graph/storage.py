"""Verified graph object-storage migration and PRG replacement writes.

Called explicitly by the library, HTTP and migration CLI. Existing GraphRoom
guards, revision fences, attachment checks and rollback semantics remain the
owners of consistency. No migration or background job runs at import."""
from __future__ import annotations
import time
import uuid
from fastapi import HTTPException
from sqlalchemy import update
from sqlmodel import Session
from backend.core.project_graph.codec import attachment_bytes, import_prg, export_prg
from backend.core.project_graph.node_timestamps import complete_node_timestamps
from backend.core.project_graph.collaboration import GraphRoom, validate_objects
from backend.core.collaboration.objects import ObjectHead, ObjectValue, rooms
from backend.models import GraphResource, ResourceIdentity, User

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
    from backend.core.project_graph.edits import commit_objects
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

