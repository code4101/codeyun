"""Owner-authorized engineering scans, selective context and atomic reply merge.

A node body may be a reference to an independent document. Scans, context and
replies then use that document through the note-docs provider (real ACL and
field-level version checks); the graph's reference is never rewritten.
"""
import asyncio
import logging
import time

from fastapi import APIRouter, Depends, HTTPException
from filelock import Timeout
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from backend.core.access.auth import get_current_active_user
from backend.core.collaboration.objects import ObjectHead, Peer, rooms
from backend.core.project_graph.collaboration import GraphRoom, graph_role
from backend.core.project_graph.codec import import_prg, export_prg
from backend.core.project_graph.agent_content import find_mentions, claim_key, connected_context, apply_reply
from backend.core.project_graph import agent_tasks as tasks
from backend.core.project_graph.document_refs import document_ref
from backend.db import get_session
from backend.models import User, GraphResource, ResourceAccessGrant

router = APIRouter()
logger = logging.getLogger(__name__)


class AgentSettings(BaseModel):
    enabled: bool = False
    intervalMinutes: int = Field(default=1, ge=1, le=1440)
    # Optional test/rollout scope. Empty means the entire document.
    nodeIds: list[str] = Field(default_factory=list, max_length=1000)


class ScanOptions(BaseModel):
    nodeIds: list[str] = Field(default_factory=list, max_length=1000)


class FinishReply(BaseModel):
    blocks: list[dict] = Field(min_length=1, max_length=1000)


def require_owner(session, doc_id, user):
    graph_role(session, doc_id, user)
    if session.get(GraphResource, doc_id).owner_id != user.id:
        raise HTTPException(403, '只有图所有者可以管理 Agent 值守')


def require_execution_authority(session, doc_id, user):
    """Local CLI execution belongs to the machine administrator, not remote editors.

    Enabling explicitly approves the owner's current graph. While automatic
    execution is active, new tasks cannot originate from writable shared input.
    """
    require_owner(session, doc_id, user)
    if not user.is_superuser:
        raise HTTPException(403, '仅本机管理员可开启 Agent 值守')
    grants = session.exec(select(ResourceAccessGrant).where(
        ResourceAccessGrant.resource_type == 'project_graph', ResourceAccessGrant.resource_id == str(doc_id),
        ResourceAccessGrant.role.in_(['editor', 'manager']), ResourceAccessGrant.subject_key != f'user:{user.id}')).first()
    if grants:
        raise HTTPException(403, '图包含其他可编辑成员，请先收回编辑权限再开启自动执行')


async def read_objects_public(doc_id, session, user):
    from backend.api.project_graph_files import read_entry
    import base64
    entry = await read_entry(doc_id, session, user)
    objects = await asyncio.to_thread(lambda: import_prg(base64.b64decode(entry['content'])))
    return entry, objects


def body_of(session, user, node: dict) -> dict:
    """The node with its effective body: linked document content or inline details."""
    from backend.api.project_graph_documents import effective_body
    return effective_body(session, user, node) if node else node


def task_or_404(doc_id, task_id):
    try:
        return tasks.get_task(doc_id, task_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get('/{doc_id}/ai-agent')
def read_settings(doc_id: int, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    require_owner(session, doc_id, user)
    return {**tasks.get_config(doc_id), 'tasks': [tasks.public_task(t) for t in tasks.list_tasks(doc_id)[:100]]}


@router.put('/{doc_id}/ai-agent')
def save_settings(doc_id: int, body: AgentSettings, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    require_owner(session, doc_id, user)
    if body.enabled:
        require_execution_authority(session, doc_id, user)
    try:
        return tasks.configure(doc_id, enabled=body.enabled, interval_minutes=body.intervalMinutes,
                               owner_id=user.id, username=user.username, node_ids=body.nodeIds)
    except Timeout as exc:
        raise HTTPException(409, '正在巡检，请稍后重试') from exc


async def scan_document(doc_id: int, session: Session, user: User, *, node_ids=(), base_url=None, due=False):
    """Claim under one document lock before launching any application process."""
    require_owner(session, doc_id, user)
    try:
        with tasks.document_lock(doc_id):
            config = tasks.get_config(doc_id)
            now = time.time()
            if not config['enabled']:
                return {'created': [], 'disabled': True}
            require_execution_authority(session, doc_id, user)
            if base_url is None:
                from backend.core.settings import get_settings
                base_url = f'http://127.0.0.1:{get_settings().backend_port}'
            if due and (not config.get('nextScanAt') or config['nextScanAt'] > now):
                return {'created': []}
            entry, objects = await read_objects_public(doc_id, session, user)
            existing = await asyncio.to_thread(tasks.list_tasks, doc_id)
            claims = {t['claimKey'] for t in existing if t['state'] != 'completed'}
            scope = set(node_ids or config.get('nodeIds') or [])
            created = []
            for node_id, node in objects.items():
                if node_id.startswith('@') or (scope and node_id not in scope):
                    continue
                body = body_of(session, user, node)
                for mention in find_mentions(body):
                    key = claim_key(node_id, mention)
                    if key in claims:
                        continue
                    task = tasks.create_task(doc_id, body, mention, connected_context(objects, node_id), user, base_url)
                    claims.add(key)
                    created.append(task['id'])
            config.update(lastScanAt=now, nextScanAt=tasks.next_boundary(now, config['intervalMinutes']), lastError='')
            tasks.write_json(tasks.document_root(doc_id) / 'config.json', config)
            # Existing queued workers may have exited during a backend reload.
            launch = created + [t['id'] for t in existing if t['state'] in tasks.ACTIVE]
            for task_id in launch:
                await asyncio.to_thread(tasks.launch_task, doc_id, task_id)
            return {'created': created, 'nextScanAt': config['nextScanAt']}
    except Timeout as exc:
        raise HTTPException(409, '图任务正在更新，请稍后重试') from exc


@router.post('/{doc_id}/ai-agent/scan')
async def scan_now(doc_id: int, body: ScanOptions, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    return await scan_document(doc_id, session, user, node_ids=body.nodeIds)


@router.get('/{doc_id}/ai-agent/tasks/{task_id}/context')
async def read_context(doc_id: int, task_id: str, nodeId: str | None = None,
                       session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    require_execution_authority(session, doc_id, user)
    task = task_or_404(doc_id, task_id)
    _, objects = await read_objects_public(doc_id, session, user)
    context = connected_context(objects, task['nodeId'])
    if task['state'] in {'queued', 'running', 'retry_wait'}:
        current = [m for m in find_mentions(body_of(session, user, objects.get(task['nodeId'], {})))
                   if claim_key(task['nodeId'], m) == task['claimKey']]
        if len(current) != 1 or current[0]['sourceHash'] != task['sourceHash']:
            raise HTTPException(409, '原提问已改变，请重新确认任务')
    if nodeId is None:
        return {'task': tasks.public_task(task), 'question': task['question'], 'index': context}
    if nodeId not in {n['id'] for n in context['nodes']}:
        raise HTTPException(404, '节点不在任务的连通上下文中')
    node = body_of(session, user, objects[nodeId])
    result = {'id': nodeId, 'title': node.get('text', ''), 'details': node.get('details', [])}
    if 'documentId' in node:
        result.update(documentId=node['documentId'], documentAvailable=node['documentAvailable'])
    return result


@router.post('/{doc_id}/ai-agent/tasks/{task_id}/retry')
async def retry_task(doc_id: int, task_id: str, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    require_owner(session, doc_id, user)
    task = task_or_404(doc_id, task_id)
    if task['state'] in tasks.ACTIVE or task['state'] == 'completed':
        raise HTTPException(409, '任务仍在运行或已完成')
    if not tasks.get_config(doc_id)['enabled']:
        raise HTTPException(409, '请先开启 Agent 值守')
    require_execution_authority(session, doc_id, user)
    changes = {}
    if task['state'] == 'conflict':
        _, objects = await read_objects_public(doc_id, session, user)
        node = body_of(session, user, objects.get(task['nodeId'], {}))
        matching = [m for m in find_mentions(node) if claim_key(task['nodeId'], m) == task['claimKey']]
        if len(matching) != 1:
            raise HTTPException(409, '原标记已移除或替换；请为新问题添加新的 @ 标记')
        changes = {**matching[0], 'context': connected_context(objects, task['nodeId']),
                   'replyBlocks': None, 'previousReports': task.get('previousReports', []) + [
                       {'summary': task.get('summary', ''), 'sessionId': task.get('sessionId', ''), 'at': time.time()}]}
    tasks.update_task(doc_id, task_id, state='queued', retryCount=0, error='', **changes)
    return tasks.public_task(tasks.launch_task(doc_id, task_id))


@router.post('/{doc_id}/ai-agent/tasks/{task_id}/finish')
async def finish_task(doc_id: int, task_id: str, body: FinishReply,
                       session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    require_execution_authority(session, doc_id, user)
    task = task_or_404(doc_id, task_id)
    if task['state'] == 'completed':
        return {'completed': True}
    # Only the durable worker's verified report can be applied. The HTTP body
    # cannot manufacture completion or replace a task's saved report.
    if task['state'] != 'applying' or task.get('replyBlocks') != body.blocks:
        raise HTTPException(409, '尚无已确认完成的 Agent 报告')
    from backend.api.project_graph_files import write_content, WriteContent
    import base64
    try:
        with tasks.document_lock(doc_id):
            # CAS retries only merge/write; never replay agent tools.
            for attempt in range(4):
                entry, objects = await read_objects_public(doc_id, session, user)
                if task['nodeId'] not in objects:
                    raise HTTPException(409, '原节点已删除')
                before = objects[task['nodeId']]
                linked = document_ref(before)
                if linked:
                    # The reply belongs in the referenced document; the graph
                    # keeps only its reference and is not written.
                    from backend.api.project_graph_documents import update_document_body
                    def merge(value):
                        return apply_reply({**before, 'details': value}, task, body.blocks)['details']
                    try:
                        await asyncio.to_thread(update_document_body, session, user, linked, merge, 'ai-' + task_id)
                    except ValueError as exc:
                        raise HTTPException(409, str(exc)) from exc
                    break
                try:
                    after = apply_reply(before, task, body.blocks)
                except ValueError as exc:
                    raise HTTPException(409, str(exc)) from exc
                if after == before:
                    break
                after['updatedAt'] = max(int(time.time() * 1000), before.get('updatedAt', 0))
                try:
                    if session.get(ObjectHead, doc_id):
                        room = rooms.setdefault(doc_id, GraphRoom(doc_id))
                        async with room.guard:
                            peer = Peer(socket=None, user_id=user.id, name='AI Agent', role='manager')
                            tokens = room.acquire(peer, [task['nodeId']])
                            try:
                                message = room.commit(session, peer, {'mutationId': 'ai-' + task_id,
                                    'changes': [{'id': task['nodeId'], 'before': before, 'after': after}], 'tokens': tokens})
                                room.broadcast(message)
                            finally:
                                room.release(peer)
                    else:
                        objects[task['nodeId']] = after
                        data = export_prg(base64.b64decode(entry['content']), objects)
                        write_content(doc_id, WriteContent(content=base64.b64encode(data).decode(),
                                      expectedRevision=entry['revision']), session, user)
                    break
                except HTTPException as exc:
                    session.rollback()
                    session.expire_all()
                    if exc.status_code != 409 or attempt == 3:
                        raise
            tasks.update_task(doc_id, task_id, state='completed', completedAt=time.time(), error='')
            return {'completed': True}
    except Timeout as exc:
        raise HTTPException(423, '正在巡检，稍后合并') from exc


async def scheduler_loop():
    """Engineering-only scans; one failing/deleted document cannot stop others."""
    from backend.db import engine
    last_recovery_minute = -1
    while True:
        try:
            minute = int(time.time() // 60)
            recover = minute != last_recovery_minute
            last_recovery_minute = minute
            for path in tasks.agent_root().glob('*/config.json'):
                try:
                    config = await asyncio.to_thread(tasks.read_json, path)
                    doc_id = int(path.parent.name)
                    due = config.get('enabled') and (config.get('nextScanAt') or 0) <= time.time()
                    # Existing workers perform their own retries immediately.
                    # Reconcile orphaned workers once a minute (and at startup),
                    # instead of rereading every historical task every second.
                    if not recover and not due:
                        continue
                    active = [t for t in reversed(await asyncio.to_thread(tasks.list_tasks, doc_id)) if t['state'] in tasks.ACTIVE]
                    if not active and not due:
                        continue
                    with Session(engine) as session:
                        user = session.get(User, config['ownerId'])
                        if not user or not user.is_active:
                            raise HTTPException(403, '任务所有者已停用或删除')
                        if active or (config.get('enabled') and (config.get('nextScanAt') or 0) <= time.time()):
                            require_execution_authority(session, doc_id, user)
                            for task in active:
                                await asyncio.to_thread(tasks.launch_task, doc_id, task['id'])
                            if config.get('enabled'):
                                await scan_document(doc_id, session, user, due=True)
                except HTTPException as exc:
                    if exc.status_code in {403, 404}:
                        config.update(enabled=False, nextScanAt=None, lastError=str(exc.detail))
                        tasks.write_json(path, config)
                        for task in active:
                            if not tasks.process_alive(task.get('worker', {})) and not tasks.process_alive(task.get('child', {})):
                                await asyncio.to_thread(tasks.update_task, doc_id, task['id'], state='blocked', error=str(exc.detail))
                except Exception:
                    logger.exception('PG AI scan failed for %s', path.parent.name)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception('PG AI scheduler iteration failed')
        await asyncio.sleep(1)
