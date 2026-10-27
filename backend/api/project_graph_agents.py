"""Owner-authorized engineering scans, selective context and atomic reply merge.

A node body may be a reference to an independent document. Scans, context and
replies then use that document through the note-docs provider (real ACL and
field-level version checks); the graph's reference is never rewritten. Source
authority and document-scoped claims: backend/core/project_graph/agent_sources.py.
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
from backend.core.project_graph.agent_content import find_mentions, claim_key, connected_context, apply_reply, parse_reply, reply_blocks
from backend.core.project_graph.conversation_content import prepare_conversations, same_source, history_for
from backend.core.project_graph import agent_tasks as tasks
from backend.core.project_graph import agent_readiness as readiness
from backend.core.project_graph.agent_sources import (
    resolve_source, require_task_source, task_subject, write_document_reply, transform_source,
)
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
        raise HTTPException(403, '只有图所有者可以管理 GAI')


def require_execution_authority(session, doc_id, user):
    """Local CLI execution belongs to the machine administrator, not remote editors.

    Enabling explicitly approves the owner's current graph. While automatic
    execution is active, new tasks cannot originate from writable shared input.
    """
    require_owner(session, doc_id, user)
    if not user.is_superuser:
        raise HTTPException(403, '仅本机管理员可开启 GAI')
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


def body_of(session, user, node_id: str, node: dict | None) -> dict:
    """The node with its effective body: linked document content or inline details."""
    if not node:
        return {}
    source = resolve_source(session, user, node_id, node)
    return {**node, 'details': source['details'], 'documentId': source['documentId']}


def task_or_404(doc_id, task_id):
    try:
        return tasks.get_task(doc_id, task_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


def reconcile_source_tasks(doc_id, existing, current, *, now):
    """Retire consumed marks; refresh edited questions only after their quiet period.

    Live writers own their snapshots. Their reports are preserved on conflict;
    an obsolete report is never applied to the changed question.
    """
    for task in existing:
        if task['state'] in {'completed', 'superseded'}:
            continue
        if tasks.process_alive(task.get('worker', {})) or tasks.process_alive(task.get('child', {})):
            continue
        source = current.get(task['nodeId'])
        if not source or not source['executable']:
            continue
        if source['documentId'] != task.get('documentId'):
            tasks.update_task(doc_id, task['id'], state='superseded', error='',
                              resolution='原正文来源已更换，旧任务已归档', resolvedAt=now)
            continue
        mentions = source['mentions']
        mention = next((m for m in mentions if claim_key(source['subject'], m) == task['claimKey']), None)
        if mention is None:
            tasks.update_task(doc_id, task['id'], state='superseded', error='',
                              resolution='原标记已移除或已由后续任务完成', resolvedAt=now)
        elif source['ready'] and not same_source(mention, task):
            saved = tasks.get_task(doc_id, task['id'])
            tasks.update_task(doc_id, task['id'], **mention, state='queued', retryCount=0, generation=0,
                              error='', summary='', replyBlocks=None, retryAt=0,
                              previousReports=saved.get('previousReports', []) + [{
                                  'summary': task.get('summary', ''), 'sessionId': task.get('sessionId', ''),
                                  'sourceHash': task['sourceHash'], 'blocks': saved.get('replyBlocks'),
                                  'report': saved.get('lastReport'), 'progress': task.get('progress', ''), 'at': now}])
        elif source['ready'] and task['state'] == 'blocked' and task.get('error') == 'invalid_reply':
            # Legacy parser failures may already have a complete verified
            # native result in progress. Repair the receipt before paying for
            # another application turn. A denied/failed transport is excluded.
            try:
                report = parse_reply(task.get('progress', ''))
                if report['outcome'] == 'completed':
                    blocks = reply_blocks(task['id'], report)
                    tasks.update_task(doc_id, task['id'], state='applying', error='', replyBlocks=blocks,
                                      summary=report['summary'])
            except (ValueError, KeyError, OSError, TypeError):
                pass  # No usable receipt: the recovery policy owns continuation.
        if source['ready'] and mention is not None:
            tasks.requeue_blocked_task(doc_id, task['id'], now=now, question_current=True)


@router.get('/{doc_id}/ai-agent')
def read_settings(doc_id: int, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    require_owner(session, doc_id, user)
    config = tasks.get_config(doc_id)
    now = time.time()
    rows = []
    for task in tasks.list_tasks(doc_id)[:100]:
        plan = tasks.blocked_task_recovery(task, now=now)
        rows.append({**tasks.public_task(task), 'recoveryScheduled': plan['recoverable'],
                     'recoverAt': plan['at']})
    return {**config, 'settleSeconds': readiness.SETTLE_SECONDS,
            'tasks': rows}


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
            claims = {t['claimKey'] for t in existing if t['state'] not in {'completed', 'superseded'}}
            scope = set(node_ids or config.get('nodeIds') or [])
            created = []
            observations, previous = {}, config.get('sourceObservations', {})
            current = {}
            waiting = set()
            room = rooms.get(doc_id)
            locks = room.presence()['locks'] if room else {}
            for node_id, node in objects.items():
                if node_id.startswith('@') or (scope and node_id not in scope):
                    continue
                source = resolve_source(session, user, node_id, node)
                mentions = find_mentions({**node, 'details': source['details']})
                subject = source['subject']
                if not mentions:
                    current[node_id] = {**source, 'mentions': [], 'ready': False}
                    continue
                observation = observations.setdefault(subject, readiness.observe(
                    previous.get(subject, {}), source, now,
                    editing=source['kind'] == 'inline' and node_id in locks))
                ready = readiness.is_ready(observation, now)
                if ready and source['executable']:
                    live = {t['claimKey'] for t in existing if t['nodeId'] == node_id
                            and (tasks.process_alive(t.get('worker', {})) or tasks.process_alive(t.get('child', {})))}
                    promote = {claim_key(subject, m) for m in mentions
                               if m.get('scopeKind') != 'question' and claim_key(subject, m) not in live}
                    if promote:
                        mutation = 'gai-prepare-' + readiness.digest([subject, sorted(promote), observation['fingerprint']])[:32]
                        await transform_source(doc_id, node_id, session, user,
                            lambda value: prepare_conversations(value, subject, only_claims=promote),
                            mutation, source['documentId'])
                        # A linked body changed independently; reload through its
                        # provider rather than retaining a stale ORM snapshot.
                        session.expire_all()
                        _, refreshed = await read_objects_public(doc_id, session, user)
                        node = refreshed[node_id]
                        source = resolve_source(session, user, node_id, node)
                        mentions = find_mentions({**node, 'details': source['details']})
                        for old in existing:
                            if old['nodeId'] != node_id or old['claimKey'] in live or old['state'] in {'completed', 'superseded'}:
                                continue
                            current_mention = next((m for m in mentions if claim_key(subject, m) == old['claimKey']), None)
                            if current_mention and same_source(current_mention, old):
                                tasks.update_task(doc_id, old['id'], **current_mention)
                                old.update(current_mention)
                current[node_id] = {**source, 'mentions': mentions, 'ready': ready}
                if mentions and not ready:
                    waiting.add(subject)
                for mention in mentions:
                    key = claim_key(source['subject'], mention)
                    if key in claims:
                        continue
                    if source['executable'] and not ready:
                        continue
                    claims.add(key)
                    # Mentions in a document without execution authority are
                    # recorded as blocked (context only), never launched.
                    task = tasks.create_task(doc_id, node, mention, connected_context(objects, node_id), user, base_url,
                                             source=source, state='queued' if source['executable'] else 'blocked',
                                             error=source['reason'])
                    if task is not None and task['state'] == 'queued':
                        created.append(task['id'])
            for task in existing:
                if task['nodeId'] not in objects:
                    current[task['nodeId']] = {'subject': task_subject(task), 'documentId': task.get('documentId'),
                                                'executable': True, 'mentions': [], 'ready': False}
            reconcile_source_tasks(doc_id, existing, current, now=now)
            config.update(lastScanAt=now, nextScanAt=tasks.next_boundary(now, config['intervalMinutes']), lastError='',
                          sourceObservations=observations, waitingSources=len(waiting))
            tasks.write_json(tasks.document_root(doc_id) / 'config.json', config)
            # Existing queued workers may have exited during a backend reload.
            launch = created + [t['id'] for t in tasks.list_tasks(doc_id) if t['id'] not in created and t['state'] in tasks.ACTIVE]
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
        source = require_task_source(session, user, task, objects.get(task['nodeId']))
        current = [m for m in find_mentions({'details': source['details']})
                   if claim_key(task_subject(task), m) == task['claimKey']]
        if len(current) != 1 or not same_source(current[0], task):
            raise HTTPException(409, '原提问已改变，请重新确认任务')
        if task.get('conversationId') and (current[0].get('conversationId'), current[0].get('roundId')) != (task['conversationId'], task.get('roundId')):
            raise HTTPException(409, '原对话轮次已改变')
        # Workers may wait in a global queue while the author continues typing.
        # The source must still be quiet at the actual paid-turn boundary.
        room = rooms.get(doc_id)
        editing = source['kind'] == 'inline' and room and task['nodeId'] in room.presence()['locks']
        try:
            with tasks.document_lock(doc_id):
                config = tasks.get_config(doc_id)
                observations = config.get('sourceObservations', {})
                previous = observations.get(source['subject'], {})
                observation = readiness.observe(previous, source, time.time(), editing=editing)
                if observation != previous:
                    observations[source['subject']] = observation
                    config['sourceObservations'] = observations
                    tasks.write_json(tasks.document_root(doc_id) / 'config.json', config)
        except Timeout as exc:
            raise HTTPException(423, '巡检正在更新，稍后自动执行') from exc
        if not readiness.is_ready(observation, time.time()):
            raise HTTPException(423, '正文仍在编辑或等待稳定，稍后自动执行')
    if nodeId is None:
        return {'task': tasks.public_task(task), 'question': task['question'], 'index': context,
                'history': history_for(body_of(session, user, task['nodeId'], objects.get(task['nodeId'])), task)}
    if nodeId not in {n['id'] for n in context['nodes']}:
        raise HTTPException(404, '节点不在任务的连通上下文中')
    node = body_of(session, user, nodeId, objects[nodeId])
    result = {'id': nodeId, 'title': node.get('text', ''), 'details': node.get('details', [])}
    if node.get('documentId'):
        result['documentId'] = node['documentId']
    return result


@router.post('/{doc_id}/ai-agent/tasks/{task_id}/retry')
async def retry_task(doc_id: int, task_id: str, session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    require_owner(session, doc_id, user)
    task = task_or_404(doc_id, task_id)
    if task['state'] in tasks.ACTIVE or task['state'] in {'completed', 'superseded'}:
        raise HTTPException(409, '任务仍在运行、已完成或已归档')
    if not tasks.get_config(doc_id)['enabled']:
        raise HTTPException(409, '请先开启 GAI')
    require_execution_authority(session, doc_id, user)
    changes = {}
    if task['state'] == 'conflict':
        _, objects = await read_objects_public(doc_id, session, user)
        node = body_of(session, user, task['nodeId'], objects.get(task['nodeId']))
        matching = [m for m in find_mentions(node) if claim_key(task_subject(task), m) == task['claimKey']]
        if len(matching) != 1:
            raise HTTPException(409, '原标记已移除或替换；请为新问题添加新的 @ 标记')
        changes = {**matching[0], 'context': connected_context(objects, task['nodeId']),
                   'replyBlocks': None, 'previousReports': task.get('previousReports', []) + [
                       {'summary': task.get('summary', ''), 'sessionId': task.get('sessionId', ''), 'at': time.time()}]}
    if task.get('documentId'):
        # A document task runs only with current authority over the same source
        # and its global execution claim; a context-only observation acquires
        # the claim here, unless the mention already runs elsewhere.
        _, objects = await read_objects_public(doc_id, session, user)
        require_task_source(session, user, task, objects.get(task['nodeId']))
        if not await asyncio.to_thread(tasks.claim_document_task, doc_id, task_id):
            raise HTTPException(409, '此文档中的同一提问已由另一个任务处理')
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
                try:
                    # The node must still have the task's source (the same
                    # document, or still inline); a reply never lands elsewhere.
                    source = require_task_source(session, user, task, before)
                except HTTPException as exc:
                    tasks.update_task(doc_id, task_id, state='blocked', error='回写已阻止：' + str(exc.detail))
                    raise
                if source['documentId']:
                    # The reply belongs in the referenced document; the graph
                    # keeps only its reference and is not written.
                    def merge(value):
                        return apply_reply({**before, 'details': value}, task, body.blocks)['details']
                    try:
                        await asyncio.to_thread(write_document_reply, session, user, source['documentId'],
                                                merge, 'ai-' + task_id)
                    except ValueError as exc:
                        raise HTTPException(409, str(exc)) from exc
                    except HTTPException as exc:
                        if exc.status_code in {403, 404}:
                            tasks.update_task(doc_id, task_id, state='blocked', error='回写已阻止：' + str(exc.detail))
                        raise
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
                    records = list(reversed(await asyncio.to_thread(tasks.list_tasks, doc_id)))
                    active = [t for t in records if t['state'] in tasks.ACTIVE]
                    recoverable = any(tasks.blocked_task_recovery(t)['due'] for t in records)
                    if not active and not due and not recoverable:
                        continue
                    with Session(engine) as session:
                        user = session.get(User, config['ownerId'])
                        if not user or not user.is_active:
                            raise HTTPException(403, '任务所有者已停用或删除')
                        if active or due or recoverable:
                            require_execution_authority(session, doc_id, user)
                            # Scan/repair existing receipts before scheduling a
                            # paid continuation. Recovery cadence is independent
                            # of the configured new-task discovery interval.
                            if due:
                                await scan_document(doc_id, session, user, due=True)
                            records = list(reversed(await asyncio.to_thread(tasks.list_tasks, doc_id)))
                            for task in records:
                                if tasks.blocked_task_recovery(task)['due'] and not (
                                    tasks.process_alive(task.get('worker', {})) or tasks.process_alive(task.get('child', {}))):
                                    await asyncio.to_thread(tasks.requeue_blocked_task, doc_id, task['id'])
                            active = [t for t in await asyncio.to_thread(tasks.list_tasks, doc_id) if t['state'] in tasks.ACTIVE]
                            for task in active:
                                await asyncio.to_thread(tasks.launch_task, doc_id, task['id'])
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
