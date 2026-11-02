"""Authenticated PG library: global IDs, owner-scoped paths, atomic revision writes.

Import is idempotent by parent/name; it never overwrites an existing file. This API
also serves the local import CLI, so ownership and numbering have one authority.
Node bodies may be references to independent documents (project_graph_documents.py);
ordinary reads/saves/copies carry references only, never document bodies.
"""
from __future__ import annotations

import base64
import io
import time
import unicodedata
import uuid
import zipfile
from contextlib import AsyncExitStack
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response, Query
from pydantic import BaseModel, Field
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import load_only
from sqlmodel import Session, select

from backend.core.access.auth import get_current_active_user
from backend.core.resources.identity import allocate_resource_id, RESOURCE_TYPE_GRAPH
from backend.core.access.resource_access import AUTHENTICATED, grant_capabilities, ordered, role_of as capability_role
from backend.core.resources.catalog import resource_role, ROLE_RANK
from backend.db import get_session
from backend.models import AppSetting, GraphResource, ResourceIdentity, ResourceAccessGrant, User
from backend.core.collaboration.objects import ObjectHead, read_objects, rooms
from backend.core.project_graph.collaboration import GraphRoom
from backend.core.project_graph.codec import export_prg, import_prg
from backend.core.project_graph.merge import MergeConflict, merge_prg
from backend.core.project_graph.node_timestamps import complete_node_timestamps

router = APIRouter()


class CreateEntry(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    kind: Literal['document', 'folder'] = 'document'
    parentId: int = Field(default=0, ge=0)
    content: str = ''
    original: str | None = None
    skipExisting: bool = False
    # Trusted same-instance copy ("save as"): the server reads the source graph's
    # current state (collaborative objects included) and keeps its document
    # references unchanged. Mutually exclusive with content/original.
    sourceId: int | None = Field(default=None, ge=1)


class ChangeEntry(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    parentId: int | None = Field(default=None, ge=0)


class ResourceOperation(BaseModel):
    action: Literal['move', 'copy', 'delete']
    ids: list[int] = Field(min_length=1, max_length=200)
    parentId: int = Field(default=0, ge=0)


class WriteContent(BaseModel):
    content: str
    expectedRevision: int = Field(ge=0)
    # Content the client last loaded/saved at expectedRevision; enables a stale save
    # to three-way merge into the latest revision instead of failing outright.
    baseContent: str | None = None


MERGE_ATTEMPTS = 4


class AccessUpdate(BaseModel):
    """One subject's functions: 查看 (viewer) / 编辑 (editor, 含查看); none removes the grant.
    Old clients send ``role``; new ones may send ``capabilities``. Both columns are written."""
    subject: Literal['user', 'authenticated'] = 'user'
    userId: int | None = Field(default=None, ge=1)
    role: Literal['viewer', 'editor', 'deny', 'none'] = 'none'
    capabilities: list[Literal['view', 'download', 'edit']] | None = None


def normalized_name(title: str, kind: str) -> tuple[str, str]:
    title = unicodedata.normalize('NFC', title.strip())
    if kind == 'document':
        while title.lower().endswith('.prg'):
            title = title[:-4].rstrip()
    if not title or title in {'.', '..'} or any(c in title for c in '/\\\0'):
        raise HTTPException(422, '无效文件名')
    return title, (title + ('.prg' if kind == 'document' else '')).casefold()


def decode_content(encoded: str) -> bytes:
    try:
        if len(encoded) > 90_000_000:
            raise ValueError('文件过大')
        data = base64.b64decode(encoded, validate=True)
        if data:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if 'stage.msgpack' not in archive.namelist():
                    raise ValueError('缺少 stage.msgpack')
                if sum(item.file_size for item in archive.infolist()) > 256_000_000:
                    raise ValueError('解压内容过大')
                if archive.testzip():
                    raise ValueError('ZIP 校验失败')
                if any(name.startswith('gallery/') for name in archive.namelist()):
                    import_prg(data)  # Reject malformed/future galleries before overwriting durable content.
        return data
    except (ValueError, zipfile.BadZipFile, RuntimeError) as exc:
        raise HTTPException(422, f'无效 PRG 文件：{exc}') from exc


def owned(session: Session, user: User, resource_id: int, required: str = 'manager') -> GraphResource:
    entry = session.get(GraphResource, resource_id)
    if not entry or entry.deleted:
        raise HTTPException(404, '文件不存在')
    if ROLE_RANK[resource_role(session, RESOURCE_TYPE_GRAPH, resource_id, entry.owner_id, user)] < ROLE_RANK[required]:
        raise HTTPException(404, '文件不存在')
    return entry


def parent_folder(session: Session, user: User, parent_id: int):
    if parent_id and owned(session, user, parent_id).kind != 'folder':
        raise HTTPException(422, '目标不是文件夹')


def role_of(session: Session, entry: GraphResource, user: User) -> str:
    return resource_role(session, RESOURCE_TYPE_GRAPH, entry.id, entry.owner_id, user)


def metadata(entry: GraphResource, role: str) -> dict:
    # A shared file surfaces at the root so a grantee never learns the owner's folders.
    return dict(id=entry.id, title=entry.title, kind=entry.kind, parentId=entry.parent_id if role == 'manager' else 0,
                revision=entry.revision, updatedAt=int(entry.updated_at * 1000),
                ownerId=entry.owner_id, role=role)


@router.get('')
def list_entries(session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    # Listing must not load PRG content/original blobs, even for very large files.
    columns = load_only(GraphResource.id, GraphResource.title, GraphResource.kind,
        GraphResource.parent_id, GraphResource.revision, GraphResource.updated_at, GraphResource.owner_id)
    rows = session.exec(select(GraphResource).options(columns)
        .where(GraphResource.owner_id == user.id, GraphResource.deleted == False)).all()
    entries = [metadata(row, 'manager') | {'shared': False} for row in rows]
    # Explicit grants only; a deny keeps the file out of the grantee's list entirely.
    shared_ids = {int(value) for value in session.exec(select(ResourceAccessGrant.resource_id).where(
        ResourceAccessGrant.resource_type == RESOURCE_TYPE_GRAPH,
        ResourceAccessGrant.subject_key == f'user:{user.id}',
        ResourceAccessGrant.role.in_(['viewer', 'editor']))).all() if str(value).isdigit()}
    if shared_ids:
        shared_rows = session.exec(select(GraphResource).options(columns).where(
            GraphResource.id.in_(shared_ids), GraphResource.deleted == False,
            GraphResource.kind == 'document',
            GraphResource.owner_id != user.id)).all()
        entries += [metadata(entry, role_of(session, entry, user)) | {'shared': True} for entry in shared_rows]
    entries.sort(key=lambda item: item['title'].casefold())
    collaborative_ids = set(session.exec(select(ObjectHead.resource_id).where(
        ObjectHead.resource_id.in_([item['id'] for item in entries]))).all()) if entries else set()
    for item in entries:
        item['collaborative'] = item['id'] in collaborative_ids
    claim = session.get(AppSetting, 'project-graph.legacy-browser-owner')
    return {'ownerId': user.id, 'legacyBrowserImport': bool(claim and claim.value.get('owner_id') == user.id), 'entries': entries}


@router.post('')
def create_entry(body: CreateEntry, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    """Create a folder or graph file from uploaded bytes, or copy a graph (`sourceId`).

    Uploaded bytes are untrusted: document references without a portable
    snapshot become unresolved (see restore_portable_documents). Only the
    server copy keeps references, because it reads this instance's own graph.
    """
    title, name_key = normalized_name(body.title, body.kind)
    if body.sourceId is not None:
        if body.kind != 'document' or body.content or body.original is not None or body.skipExisting:
            raise HTTPException(422, '复制图文件时不能同时上传内容')
        data, original = copy_source(session, user, body.sourceId)
    else:
        data = decode_content(body.content)
        original = decode_content(body.original) if body.original is not None else data
        # Snapshots become owned documents; never keep them readable via /original.
        original = strip_portable_member(original)
    if body.kind == 'folder' and data:
        raise HTTPException(422, '文件夹不能包含文件内容')
    # Retry the whole allocation transaction on collision, including allocations
    # made by other resource types/processes. The registry PK is the final arbiter.
    for attempt in range(6):
        try:
            parent_folder(session, user, body.parentId)
            existing = session.exec(select(GraphResource).where(GraphResource.owner_id == user.id,
                GraphResource.parent_id == body.parentId, GraphResource.name_key == name_key)).first()
            if existing:
                if body.skipExisting and existing.kind == body.kind:
                    return {**metadata(existing, 'manager'), 'skipped': True}
                raise HTTPException(409, '同名文件或文件夹已存在')
            # A portable PRG restores its document snapshots as new documents
            # owned by the importer, in this same transaction.
            content = data if body.sourceId is not None else restore_portable_documents(session, user, data)
            rid = allocate_resource_id(session, RESOURCE_TYPE_GRAPH, uuid.uuid4().hex)
            entry = GraphResource(id=rid, owner_id=user.id, kind=body.kind, title=title,
                name_key=name_key, parent_id=body.parentId, content=content, original=original,
                revision=1 if content else 0)
            session.add(entry)
            storage = store_new_graph_as_objects(session, entry) if body.kind == 'document' and content else 'prg'
            session.commit()
            return {**metadata(entry, 'manager'), 'skipped': False, 'storage': storage}
        except (IntegrityError, OperationalError):
            session.rollback()
            if attempt == 5:
                raise HTTPException(409, '资源正在更新，请重试')
            time.sleep(.03 * (attempt + 1))


def new_graphs_in_object_storage() -> bool:
    """Until the editor treats a single-user object-stored graph like an ordinary
    one (migration stage 9), new graphs stay PRG unless this switch is on."""
    import os
    return os.environ.get('CODEYUN_PG_NEW_GRAPHS_OBJECT_STORAGE', '').strip().lower() in {'1', 'true', 'yes'}


def store_new_graph_as_objects(session: Session, entry: GraphResource) -> str:
    """In the creating transaction, write the new graph to object storage (head +
    objects, attachments externalized, round trip verified). The uploaded PRG stays
    as export template. A PRG that does not survive the round trip stays an
    ordinary file instead of failing the import."""
    if not new_graphs_in_object_storage():
        return 'prg'
    from backend.api.project_graph_collaboration import migration_objects
    from backend.core.collaboration.objects import ObjectValue
    session.flush()
    try:
        with session.begin_nested():
            objects = migration_objects(session, entry.content, int(time.time() * 1000))
            session.add(ObjectHead(resource_id=entry.id))
            session.add_all([ObjectValue(resource_id=entry.id, object_id=key, value=value) for key, value in objects.items()])
    except HTTPException:
        return 'prg'
    return 'objects'


def copy_source(session: Session, user: User, source_id: int) -> tuple[bytes, bytes]:
    """Current canonical bytes of a readable graph and the backup the copier may keep.

    Requires viewer on the source; reads no documents and grants nothing.
    Same original-backup policy as explorer copy: only the source owner keeps it.
    """
    source = owned(session, user, source_id, 'viewer')
    if source.kind != 'document':
        raise HTTPException(422, '只能复制图文件')
    content = source.content
    if content and session.get(ObjectHead, source.id) is not None:
        content = export_prg(content, read_objects(session, source.id))
    return content, source.original if source.owner_id == user.id else content


@router.post('/operations')
async def operate_resources(body: ResourceOperation, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    """Apply one explorer command atomically, including selected folder subtrees.

    Nested selections are collapsed to their selected ancestor. Copy allocates new
    identities and snapshots collaboration content; grants are
    not copied. Move rejects collisions; copy chooses a free sibling name.
    """
    required = 'viewer' if body.action == 'copy' else 'manager'
    selected = {rid: owned(session, user, rid, required) for rid in dict.fromkeys(body.ids)}
    parent_folder(session, user, body.parentId)
    rows = session.exec(select(GraphResource).options(load_only(
        GraphResource.id, GraphResource.owner_id, GraphResource.kind, GraphResource.title,
        GraphResource.parent_id, GraphResource.name_key, GraphResource.revision))
        .where(GraphResource.owner_id == user.id, GraphResource.deleted == False)).all()
    entries = {row.id: row for row in rows} | selected
    def ancestors(entry):
        cursor, seen = entry.parent_id, set()
        while cursor and cursor not in seen:
            seen.add(cursor)
            yield cursor
            cursor = entries[cursor].parent_id if cursor in entries else 0
    roots = [entry for entry in selected.values() if not any(rid in selected for rid in ancestors(entry))]
    if body.action != 'delete' and any(body.parentId == entry.id or entry.id in set(ancestors(entries[body.parentId])) for entry in roots if body.parentId):
        raise HTTPException(422, '不能移动或复制到自身或子文件夹')
    children = {}
    for row in rows:
        children.setdefault(row.parent_id, []).append(row)
    def subtree(entry):
        yield entry
        for child in children.get(entry.id, []):
            yield from subtree(child)
    affected = [row for entry in roots for row in subtree(entry)]
    result = []
    async with AsyncExitStack() as locks:
        for rid in sorted(row.id for row in affected):
            await locks.enter_async_context(rooms.setdefault(rid, GraphRoom(rid)).guard)
        try:
            if body.action == 'move':
                for entry in roots:
                    entry.parent_id = body.parentId
                    session.add(entry)
                    result.append(entry)
            elif body.action == 'delete':
                for entry in affected:
                    entry.deleted, entry.name_key = True, None
                    session.add(entry)
            else:
                names = {(row.parent_id, row.name_key) for row in rows}
                def copy_entry(source, parent_id):
                    title, key = normalized_name(source.title, source.kind)
                    index = 0
                    while (parent_id, key) in names:
                        index += 1
                        title, key = normalized_name(f'{source.title} 副本' + (f' {index}' if index > 1 else ''), source.kind)
                    names.add((parent_id, key))
                    content = source.content
                    if source.kind == 'document' and session.get(ObjectHead, source.id) is not None:
                        content = export_prg(content, read_objects(session, source.id))
                    copied = GraphResource(id=allocate_resource_id(session, RESOURCE_TYPE_GRAPH, uuid.uuid4().hex),
                        owner_id=user.id, kind=source.kind, title=title, name_key=key,
                        parent_id=parent_id, content=content, revision=1 if content else 0,
                        # The source's pre-edit original (e.g. bodies since promoted into
                        # access-controlled documents) is the owner's backup only.
                        original=source.original if source.owner_id == user.id else content)
                    session.add(copied)
                    if copied.kind == 'document' and content:
                        store_new_graph_as_objects(session, copied)  # A copy is a new graph.
                    for child in children.get(source.id, []):
                        copy_entry(child, copied.id)
                    return copied
                result = [copy_entry(entry, body.parentId) for entry in roots]
            session.commit()
        except IntegrityError as exc:
            session.rollback()
            raise HTTPException(409, '目标目录存在同名文件或文件夹，未执行本次操作') from exc
    return {'entries': [metadata(entry, 'manager') for entry in result], 'ids': [row.id for row in affected]}


def with_node_times(content: bytes | None, previous: bytes | None, file_created_at: int | None) -> bytes | None:
    """``content`` with missing node dates filled: kept from ``previous`` (the stored
    revision) when it has them, else the file creation time / now. Unchanged bytes when complete."""
    if not content:
        return content
    objects = import_prg(content)
    if previous:
        earlier = import_prg(previous)
        objects = {key: ({**value, **{k: earlier[key][k] for k in ('createdAt', 'updatedAt')
                                       if not value.get(k) and isinstance(earlier.get(key), dict) and earlier[key].get(k)}}
                         if not key.startswith('@') and isinstance(value, dict) else value)
                   for key, value in objects.items()}
    completed = complete_node_timestamps(objects, file_created_at)
    return content if completed == import_prg(content) else export_prg(content, completed)


def _file_created_at(session: Session, resource_id: int) -> int | None:
    identity = session.get(ResourceIdentity, resource_id)
    return int(identity.created_at * 1000) if identity else None


@router.get('/{resource_id}')
async def read_entry(resource_id: int, content: bool = Query(True), *, session: Session = Depends(get_session),
                     user: User = Depends(get_current_active_user)):
    """Graph metadata and its PRG. `content=false` skips building the PRG for an
    object-stored graph (its editor initializes from the collaboration snapshot);
    ordinary PRG files always return their content."""
    room = rooms.setdefault(resource_id, GraphRoom(resource_id))
    async with room.guard:
        entry = owned(session, user, resource_id, 'viewer')
        identity = session.get(ResourceIdentity, resource_id)
        file_created_at = int(identity.created_at * 1000) if identity else None
        enabled = session.get(ObjectHead, resource_id) is not None
        if enabled and not content:
            room.complete_node_times(session)
            return {**metadata(entry, role_of(session, entry, user)), 'createdAt': file_created_at, 'collaborative': True,
                    'content': '', 'contentOmitted': True}
        if enabled:
            room.complete_node_times(session)
            content = export_prg(entry.content, read_objects(session, resource_id))
        else:
            # Reading never writes: missing node dates are filled for this response only
            # (stable: they fall back to the file's creation time) and persisted by the
            # next save, so opens and internal reads never bump the revision.
            content = with_node_times(entry.content, None, file_created_at)
        return {**metadata(entry, role_of(session, entry, user)), 'createdAt': file_created_at, 'collaborative': enabled,
                'content': base64.b64encode(content).decode('ascii')}


@router.get('/{resource_id}/head')
def head_entry(resource_id: int, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    """Cheap change probe for open editors: revision and access, never the PRG blob."""
    entry = session.exec(select(GraphResource).where(GraphResource.id == resource_id).options(load_only(
        GraphResource.id, GraphResource.owner_id, GraphResource.kind, GraphResource.deleted,
        GraphResource.revision, GraphResource.updated_at))).first()
    if not entry or entry.deleted or entry.kind != 'document':
        raise HTTPException(404, '文件不存在')
    role = role_of(session, entry, user)
    if ROLE_RANK[role] < ROLE_RANK['viewer']:
        raise HTTPException(404, '文件不存在')
    return {'id': entry.id, 'revision': entry.revision, 'updatedAt': int(entry.updated_at * 1000), 'role': role,
            'collaborative': (stored := session.get(ObjectHead, resource_id) is not None),
            'storage': 'objects' if stored else 'prg'}


@router.get('/{resource_id}/original')
def original_entry(resource_id: int, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    """Owner-only backup of the originally uploaded bytes.

    It can predate promotions of inline bodies into independent documents, so
    graph grantees (who may lack access to those documents) cannot read it.
    """
    return Response(owned(session, user, resource_id, 'manager').original, media_type='application/vnd.project-graph')


def access_payload(session: Session, entry: GraphResource) -> dict:
    owner = session.get(User, entry.owner_id)
    grants = session.exec(select(ResourceAccessGrant).where(
        ResourceAccessGrant.resource_type == RESOURCE_TYPE_GRAPH,
        ResourceAccessGrant.resource_id == str(entry.id)).order_by(ResourceAccessGrant.created_at)).all()
    items = []
    for grant in grants:
        if grant.subject_key == AUTHENTICATED:
            items.append({'subject': AUTHENTICATED, 'userId': None, 'username': '', 'nickname': '', 'role': grant.role,
                          'capabilities': ordered(grant_capabilities(grant.role, grant.capabilities) or ())})
            continue
        if grant.subject_type != 'user':
            continue
        user_id = grant.subject_user_id
        if user_id is None and grant.subject_key.startswith('user:'):
            try:
                user_id = int(grant.subject_key.split(':', 1)[1])
            except ValueError:
                continue
        if user_id is None:
            continue
        target = session.get(User, user_id)
        items.append({'subject': 'user', 'userId': user_id, 'username': target.username if target else '',
                      'nickname': target.nickname if target else '', 'role': grant.role,
                      'capabilities': ordered(grant_capabilities(grant.role, grant.capabilities) or ())})
    return {'owner': {'id': entry.owner_id, 'username': owner.username if owner else '',
                      'nickname': owner.nickname if owner else ''}, 'grants': items}


def shareable(session: Session, user: User, resource_id: int) -> GraphResource:
    entry = owned(session, user, resource_id)
    if entry.owner_id != user.id:
        raise HTTPException(404, '文件不存在')
    if entry.kind != 'document':
        raise HTTPException(422, '文件夹不支持分享')
    return entry


@router.get('/{resource_id}/access')
def get_access(resource_id: int, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    return access_payload(session, shareable(session, user, resource_id))


@router.put('/{resource_id}/access')
def update_access(resource_id: int, body: AccessUpdate, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    entry = shareable(session, user, resource_id)
    # Double write: explicit capabilities derive the role, a bare role its capabilities.
    if body.capabilities is not None:
        caps = grant_capabilities(None, body.capabilities)
        role = capability_role(caps) if caps else 'none'
    else:
        role, caps = body.role, grant_capabilities(body.role)
    capabilities = ordered(caps) if caps is not None else None
    if body.subject == AUTHENTICATED:
        if role == 'deny':
            raise HTTPException(422, '注册用户不能设为禁止访问')
        subject_key, subject_type, subject_user_id = AUTHENTICATED, AUTHENTICATED, None
    else:
        if body.userId is None:
            raise HTTPException(422, '缺少用户')
        if body.userId == entry.owner_id:
            raise HTTPException(422, '不能修改自己的权限')
        target = session.get(User, body.userId)
        if not target:
            raise HTTPException(404, '用户不存在')
        if role in {'viewer', 'editor'} and not target.is_active:
            raise HTTPException(422, '目标用户不可用')
        subject_key, subject_type, subject_user_id = f'user:{body.userId}', 'user', body.userId
    for attempt in range(4):
        grant = session.exec(select(ResourceAccessGrant).where(
            ResourceAccessGrant.resource_type == RESOURCE_TYPE_GRAPH,
            ResourceAccessGrant.resource_id == str(resource_id),
            ResourceAccessGrant.subject_key == subject_key)).first()
        if role == 'none':
            if not grant:
                break
            session.delete(grant)
        elif grant:
            grant.role, grant.capabilities = role, capabilities
            grant.subject_type, grant.subject_user_id = subject_type, subject_user_id
            grant.updated_at, grant.updated_by_user_id = time.time(), user.id
            session.add(grant)
        else:
            session.add(ResourceAccessGrant(resource_type=RESOURCE_TYPE_GRAPH, resource_id=str(resource_id),
                subject_key=subject_key, subject_type=subject_type, subject_user_id=subject_user_id,
                role=role, capabilities=capabilities, updated_by_user_id=user.id))
        try:
            session.commit()
            break
        except IntegrityError:
            session.rollback()
            if attempt == 3:
                raise HTTPException(409, '权限正在更新，请重试')
            time.sleep(.03 * (attempt + 1))
    return access_payload(session, entry)


@router.put('/{resource_id}/content')
def write_content(resource_id: int, body: WriteContent, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    """CAS write. A stale save carrying baseContent merges into the latest revision.

    Only a merged response contains `content` (with `merged: true`): the canonical
    bytes now stored, which the client should adopt as its new base.
    """
    entry = owned(session, user, resource_id, 'editor')
    if entry.kind != 'document':
        raise HTTPException(422, '目标不是文件')
    role = role_of(session, entry, user)
    data = decode_content(body.content)
    if not data:
        raise HTTPException(422, '不能用空内容覆盖文件')
    reject_portable_save(data)
    # The stored bytes are the save's base only when its revision is the expected one;
    # otherwise the CAS below fails and the merge path enforces the same invariants.
    guard_graph_save(entry.content if entry.revision == body.expectedRevision else None, data)
    base = decode_content(body.baseContent) if body.baseContent is not None else None
    # Node dates are persisted on write (reads never write); missing ones keep the stored values.
    created_at = _file_created_at(session, resource_id)
    data = with_node_times(data, entry.content, created_at)
    not_collaborative = ~select(ObjectHead).where(ObjectHead.resource_id == resource_id).exists()
    collaborative_conflict = HTTPException(409, '此文件已启用协作，请通过协作编辑保存，普通保存已拒绝')
    if session.get(ObjectHead, resource_id) is not None:
        # Object storage: the upload becomes one replacement commit (desktop PRG round trip).
        from anyio import from_thread
        from backend.api.project_graph_collaboration import write_prg_to_objects
        result = from_thread.run(write_prg_to_objects, session, user, resource_id, data, base, body.expectedRevision)
        return {**metadata(owned(session, user, resource_id, 'editor'), role), 'objectStorage': True,
                'replaced': result.get('replaced', 0)}
    result = session.execute(update(GraphResource).where(GraphResource.id == resource_id,
        GraphResource.deleted == False, not_collaborative,
        GraphResource.revision == body.expectedRevision).values(content=data,
        revision=body.expectedRevision + 1, updated_at=time.time()))
    if result.rowcount == 1:
        session.commit()
        return metadata(owned(session, user, resource_id, 'editor'), role)
    session.rollback()
    stale = HTTPException(409, '另一页面已更新此文件，请重新加载后编辑')
    if base is None:
        raise stale
    for _ in range(MERGE_ATTEMPTS):
        session.expire_all()
        latest = owned(session, user, resource_id, 'editor')
        if session.get(ObjectHead, resource_id) is not None:
            raise collaborative_conflict
        if latest.revision <= body.expectedRevision:
            raise stale  # The claimed base is not an ancestor of the stored revision.
        try:
            merged = merge_prg(base, data, latest.content)
        except MergeConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        if merged is not None:
            merged = with_node_times(merged, latest.content, created_at)
        if merged is None:  # Submitted edits are already contained in the latest revision.
            return {**metadata(latest, role), 'merged': True,
                    'content': base64.b64encode(latest.content).decode('ascii')}
        result = session.execute(update(GraphResource).where(GraphResource.id == resource_id,
            GraphResource.deleted == False, not_collaborative,
            GraphResource.revision == latest.revision).values(content=merged,
            revision=latest.revision + 1, updated_at=time.time()))
        if result.rowcount == 1:
            session.commit()
            return {**metadata(owned(session, user, resource_id, 'editor'), role), 'merged': True,
                    'content': base64.b64encode(merged).decode('ascii')}
        session.rollback()
    raise HTTPException(409, '文件更新频繁，自动合并未完成，请稍后重试')


@router.patch('/{resource_id}')
def change_entry(resource_id: int, body: ChangeEntry, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    entry = owned(session, user, resource_id)
    if body.parentId is not None:
        parent_folder(session, user, body.parentId)
        cursor = body.parentId
        while cursor:
            if cursor == resource_id:
                raise HTTPException(422, '不能移动到自身或子文件夹')
            cursor = owned(session, user, cursor).parent_id
        entry.parent_id = body.parentId
    if body.title is not None:
        entry.title, entry.name_key = normalized_name(body.title, entry.kind)
    session.add(entry)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, '目标目录存在同名文件')
    return metadata(entry, role_of(session, entry, user))


@router.delete('/{resource_id}')
def delete_entry(resource_id: int, session: Session = Depends(get_session), user: User = Depends(get_current_active_user),
                 expectedRevision: int | None = Query(default=None, ge=0)):
    entry = owned(session, user, resource_id)
    if session.exec(select(GraphResource.id).where(GraphResource.parent_id == resource_id, GraphResource.deleted == False)).first():
        raise HTTPException(409, '请先移走文件和子文件夹')
    if expectedRevision is not None and entry.revision != expectedRevision:
        raise HTTPException(409, '文件已更新，请刷新后重试')
    result = session.execute(update(GraphResource).where(GraphResource.id == resource_id,
        GraphResource.revision == entry.revision, GraphResource.deleted == False
    ).values(deleted=True, name_key=None))
    if result.rowcount != 1:
        session.rollback()
        raise HTTPException(409, '文件已更新，请刷新后重试')
    session.commit()
    return {'id': resource_id}


from backend.api.project_graph_collaboration import router as collaboration_router
router.include_router(collaboration_router)
from backend.api.project_graph_agents import router as agents_router
router.include_router(agents_router)
from backend.api.project_graph_documents import (router as documents_router,
    restore_portable_documents, reject_portable_save, strip_portable_member, guard_graph_save)
router.include_router(documents_router)
from backend.api.project_graph_agent_view import router as agent_view_router
router.include_router(agent_view_router)
