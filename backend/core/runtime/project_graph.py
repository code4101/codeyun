"""Host-owned graph connections and legacy recovery loop; HTTP reload never starts them."""
import asyncio
import logging
import time
from fastapi import APIRouter, Depends, HTTPException, WebSocket
from sqlmodel import Session, select
from backend.db import get_session
from backend.models import User, GraphResource, ResourceAccessGrant
from backend.core.project_graph.collaboration import GraphRoom, graph_role
from backend.core.project_graph import agent_tasks as tasks
from backend.core.collaboration.objects import rooms
from backend.core.collaboration.socket import serve_socket
logger = logging.getLogger(__name__)
router = APIRouter()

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


async def scheduler_loop():
    """Legacy GAI recovery only (no scanning); one failing document cannot stop others."""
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
                    # Existing workers perform their own retries immediately.
                    # Reconcile orphaned workers once a minute (and at startup),
                    # instead of rereading every historical task every second.
                    if not recover:
                        continue
                    records = list(reversed(await asyncio.to_thread(tasks.list_tasks, doc_id)))
                    active = [t for t in records if t['state'] in tasks.ACTIVE]
                    recoverable = any(tasks.blocked_task_recovery(t)['due'] for t in records)
                    if not active and not recoverable:
                        continue
                    with Session(engine) as session:
                        user = session.get(User, config['ownerId'])
                        if not user or not user.is_active:
                            raise HTTPException(403, '任务所有者已停用或删除')
                        if active or recoverable:
                            require_execution_authority(session, doc_id, user)
                            # Recovery of already-created legacy tasks only; no
                            # background path discovers new work from text.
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
                    logger.exception('PG AI recovery failed for %s', path.parent.name)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception('PG AI scheduler iteration failed')
        await asyncio.sleep(1)


@router.websocket('/{resource_id}/collaboration/socket')
async def collaborate(socket: WebSocket, resource_id: int, session: Session = Depends(get_session)):
    await serve_socket(socket, resource_id, session, rooms.setdefault(resource_id, GraphRoom(resource_id)))
