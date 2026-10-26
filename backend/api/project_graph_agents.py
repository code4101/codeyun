"""Owner-authorized engineering scans, selective context and atomic reply merge."""
import asyncio
import copy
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
from backend.db import get_session
from backend.models import User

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
    if graph_role(session, doc_id, user) != 'manager':
        raise HTTPException(403, '只有图所有者可以管理 AI Agent')


async def read_objects_public(doc_id, session, user):
    from backend.api.project_graph_files import read_entry
    import base64
    entry = await read_entry(doc_id, session, user)
    return entry, import_prg(base64.b64decode(entry['content']))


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
    try:
        return tasks.configure(doc_id, enabled=body.enabled, interval_minutes=body.intervalMinutes,
                               owner_id=user.id, username=user.username, node_ids=body.nodeIds)
    except Timeout as exc:
        raise HTTPException(409, '正在巡检，请稍后重试') from exc


async def scan_document(doc_id: int, session: Session, user: User, *, node_ids=(), base_url='http://127.0.0.1:8000', due=False):
    """Claim under one document lock before launching any application process."""
    require_owner(session, doc_id, user)
    try:
        with tasks.document_lock(doc_id):
            config = tasks.get_config(doc_id)
            now = time.time()
            if not config['enabled']:
                return {'created': [], 'disabled': True}
            if due and (not config.get('nextScanAt') or config['nextScanAt'] > now):
                return {'created': []}
            entry, objects = await read_objects_public(doc_id, session, user)
            existing = tasks.list_tasks(doc_id)
            claims = {t['claimKey'] for t in existing if t['state'] != 'completed'}
            scope = set(node_ids or config.get('nodeIds') or [])
            created = []
            for node_id, node in objects.items():
                if node_id.startswith('@') or (scope and node_id not in scope):
                    continue
                for mention in find_mentions(node):
                    key = claim_key(node_id, mention)
                    if key in claims:
                        continue
                    task = tasks.create_task(doc_id, node, mention, connected_context(objects, node_id), user, base_url)
                    claims.add(key)
                    created.append(task['id'])
            config.update(lastScanAt=now, nextScanAt=tasks.next_boundary(now, config['intervalMinutes']), lastError='')
            tasks.write_json(tasks.document_root(doc_id) / 'config.json', config)
            # Existing queued workers may have exited during a backend reload.
            launch = created + [t['id'] for t in existing if t['state'] in tasks.ACTIVE]
            for task_id in launch:
                tasks.launch_task(doc_id, task_id)
            return {'created': created, 'nextScanAt': config['nextScanAt']}
    except Timeout as exc:
        raise HTTPException(409, '图任务正在更新，请稍后重试') from exc


@router.post('/{doc_id}/ai-agent/scan')
async def scan_now(doc_id: int, body: ScanOptions, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    return await scan_document(doc_id, session, user, node_ids=body.nodeIds)


@router.get('/{doc_id}/ai-agent/tasks/{task_id}/context')
async def read_context(doc_id: int, task_id: str, nodeId: str | None = None,
                       session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    require_owner(session, doc_id, user)
    task = task_or_404(doc_id, task_id)
    _, objects = await read_objects_public(doc_id, session, user)
    context = connected_context(objects, task['nodeId'])
    if nodeId is None:
        return {'task': tasks.public_task(task), 'question': task['question'], 'index': context}
    if nodeId not in {n['id'] for n in context['nodes']}:
        raise HTTPException(404, '节点不在任务的连通上下文中')
    node = objects[nodeId]
    return {'id': nodeId, 'title': node.get('text', ''), 'details': node.get('details', [])}


@router.post('/{doc_id}/ai-agent/tasks/{task_id}/retry')
def retry_task(doc_id: int, task_id: str, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    require_owner(session, doc_id, user)
    task = task_or_404(doc_id, task_id)
    if task['state'] in tasks.ACTIVE or task['state'] == 'completed':
        raise HTTPException(409, '任务仍在运行或已完成')
    if not tasks.get_config(doc_id)['enabled']:
        raise HTTPException(409, '请先开启 AI Agent')
    tasks.update_task(doc_id, task_id, state='queued', retryCount=0, error='')
    return tasks.public_task(tasks.launch_task(doc_id, task_id))


@router.post('/{doc_id}/ai-agent/tasks/{task_id}/finish')
async def finish_task(doc_id: int, task_id: str, body: FinishReply,
                       session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    require_owner(session, doc_id, user)
    task = task_or_404(doc_id, task_id)
    if task['state'] == 'completed':
        return {'completed': True}
    # Only the durable worker's verified report can be applied. The HTTP body
    # cannot manufacture completion or replace a task's saved report.
    if task['state'] != 'applying' or task.get('replyBlocks') != body.blocks:
        raise HTTPException(409, '尚无已确认完成的 Agent 报告')
    from backend.api.project_graph_files import read_entry, write_content, WriteContent
    import base64
    try:
        with tasks.document_lock(doc_id):
            # CAS retries only merge/write; never replay agent tools.
            for attempt in range(4):
                entry, objects = await read_objects_public(doc_id, session, user)
                if task['nodeId'] not in objects:
                    raise HTTPException(409, '原节点已删除')
                before = objects[task['nodeId']]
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
    while True:
        try:
            for path in tasks.agent_root().glob('*/config.json'):
                try:
                    config = tasks.read_json(path)
                    if not config.get('enabled'):
                        continue
                    doc_id = int(path.parent.name)
                    # Recover existing workers promptly, even before the next
                    # cron boundary; new markers still wait for that boundary.
                    for task in tasks.list_tasks(doc_id):
                        if task['state'] in tasks.ACTIVE:
                            tasks.launch_task(doc_id, task['id'])
                    if (config.get('nextScanAt') or 0) > time.time():
                        continue
                    with Session(engine) as session:
                        user = session.get(User, config['ownerId'])
                        if not user or not user.is_active:
                            continue
                        await scan_document(doc_id, session, user, due=True)
                except HTTPException as exc:
                    if exc.status_code == 404:
                        config.update(enabled=False, nextScanAt=None, lastError='图已删除或所有者权限已改变')
                        tasks.write_json(path, config)
                except Exception:
                    logger.exception('PG AI scan failed for %s', path.parent.name)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception('PG AI scheduler iteration failed')
        await asyncio.sleep(1)
