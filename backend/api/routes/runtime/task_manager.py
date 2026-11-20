"""HTTP/WebSocket adapters for command services; state belongs to core.services.

Legacy runtime/model exports remain aliases for existing importers. This router
includes persistent WebSockets and is deliberately outside LOCAL_APIS.
"""
import time
import uuid
from typing import Dict, List
from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect, Depends
from sqlmodel import Session, select
from backend.core.access.auth import verify_api_token
from backend.core.devices.device import BaseDevice
from backend.core.runtime.websocket_connections import manager as ws_manager
from backend.core.services.task_contracts import CreateTaskRequest, UpdateTaskRequest
from backend.core.services.task_runtime import (
    TaskManager, task_manager, start_task_manager_services, stop_task_manager_services,
    status_broadcaster, SCHEDULED_TASK_MISFIRE_GRACE_SECONDS, SCHEDULED_TASK_JOB_KWARGS,
    _service_runtime_kind, _is_service_task, _task_status_projection,
)
from backend.db import engine
from backend.models import Task as TaskModel

router = APIRouter()

# --- Routes ---

# --- Task Routes ---

@router.get("/")
def list_tasks(
    token_device: BaseDevice = Depends(verify_api_token)
):
    """
    List tasks for the authenticated node.
    """
    requesting_device_id = token_device.id
    local_id = task_manager._get_local_device_id()
    if requesting_device_id == local_id:
        task_manager.scan_running_tasks()
    
    with Session(engine) as session:
        stmt = select(TaskModel).where(TaskModel.device_id == requesting_device_id).order_by(TaskModel.order, TaskModel.created_at)
        tasks = [task for task in session.exec(stmt).all() if _is_service_task(task)]
    
    results = []
    for t in tasks:
        status = task_manager.get_task_status(t.id)
        results.append(_task_status_projection(t, status))
        
    return results

@router.get("/list")
def list_tasks_deprecated(
    token_device: BaseDevice = Depends(verify_api_token)
):
    return list_tasks(token_device)

@router.post("/create")
def create_task(
    req: CreateTaskRequest,
    token_device: BaseDevice = Depends(verify_api_token)
):
    target_device_id = token_device.device_id

    with Session(engine) as session:
        last_task = session.exec(
            select(TaskModel)
            .where(TaskModel.device_id == target_device_id)
            .order_by(TaskModel.order.desc(), TaskModel.created_at.desc())
        ).first()
        next_order = 0 if not last_task or last_task.order is None else last_task.order + 1

        new_task = TaskModel(
            id=str(uuid.uuid4()),
            name=req.name,
            command=req.command,
            cwd=req.cwd,
            description=req.description,
            device_id=target_device_id,
            runtime_kind=_service_runtime_kind(req.runtime_kind),
            schedule=req.schedule,
            schedule_policy=req.schedule_policy,
            next_run_at=task_manager._format_next_run_at(req.next_run_at),
            timeout=req.timeout,
            created_at=time.time(),
            order=next_order,
        )
        session.add(new_task)
        session.commit()
        session.refresh(new_task)
        
    if req.next_run_at:
        task_manager.set_next_run_at(new_task.id, req.next_run_at)
    elif req.schedule_policy or req.schedule:
        task_manager.update_schedule(new_task.id, req.schedule, req.schedule_policy, reset_state=True)
    
    task_manager.scan_running_tasks()
    return new_task

@router.delete("/{task_id}")
def delete_task(task_id: str, token_device: BaseDevice = Depends(verify_api_token)):
    with Session(engine) as session:
        task = session.get(TaskModel, task_id)
        if task:
            task_manager.clear_schedule(task_id)
            task_manager.stop_task(task_id)
            session.delete(task)
            session.commit()
            return {"status": "deleted"}
    raise HTTPException(status_code=404, detail="Task not found")

@router.post("/{task_id}/start")
def start_task_route(task_id: str, token_device: BaseDevice = Depends(verify_api_token)):
    with Session(engine) as session:
        task = session.get(TaskModel, task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")

    return task_manager.start_task(task_id)

@router.post("/{task_id}/stop")
def stop_task_route(task_id: str, token_device: BaseDevice = Depends(verify_api_token)):
    with Session(engine) as session:
        task = session.get(TaskModel, task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")

    return task_manager.stop_task(task_id)

@router.post("/{task_id}/update")
def update_task_route(task_id: str, req: UpdateTaskRequest, token_device: BaseDevice = Depends(verify_api_token)):
    with Session(engine) as session:
        task = session.get(TaskModel, task_id)
        if task:
            if req.name is not None: task.name = req.name
            if req.command is not None: task.command = req.command
            if req.cwd is not None: task.cwd = req.cwd
            if req.description is not None: task.description = req.description
            if req.runtime_kind is not None: task.runtime_kind = _service_runtime_kind(req.runtime_kind)
            if req.schedule is not None:
                task.schedule = req.schedule
            if "schedule_policy" in req.model_fields_set:
                task.schedule_policy = req.schedule_policy
                task.schedule_state = {}
            if "next_run_at" in req.model_fields_set:
                task.next_run_at = task_manager._format_next_run_at(req.next_run_at)
            if req.timeout is not None:
                task.timeout = req.timeout
            
            session.add(task)
            session.commit()
            session.refresh(task)
            if "next_run_at" in req.model_fields_set:
                task_manager.set_next_run_at(task_id, req.next_run_at)
            elif req.schedule is not None or "schedule_policy" in req.model_fields_set:
                task_manager.update_schedule(
                    task_id,
                    task.schedule,
                    task.schedule_policy,
                    reset_state="schedule_policy" in req.model_fields_set,
                )
            return task
    raise HTTPException(status_code=404, detail="Task not found")

@router.post("/reorder")
def reorder_tasks_route(task_ids: List[str], token_device: BaseDevice = Depends(verify_api_token)):
    task_manager.reorder_tasks(task_ids)
    return {"status": "reordered"}

@router.get("/{task_id}")
def get_task_details(task_id: str, token_device: BaseDevice = Depends(verify_api_token)):
    with Session(engine) as session:
        task = session.get(TaskModel, task_id)
        if task:
            status = task_manager.get_task_status(task_id)
            return _task_status_projection(task, status)
    raise HTTPException(status_code=404, detail="Task not found")

@router.get("/{task_id}/logs")
def get_task_logs(task_id: str, n: int = 500, token_device: BaseDevice = Depends(verify_api_token)):
    with Session(engine) as session:
        task = session.get(TaskModel, task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")

    logs = task_manager.get_logs(task_id, n)
    return {"logs": logs}

@router.get("/{task_id}/related_processes")
def get_related_processes(task_id: str, token_device: BaseDevice = Depends(verify_api_token)):
    with Session(engine) as session:
        task = session.get(TaskModel, task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")

    return task_manager.find_related_processes(task_id)

@router.post("/process/kill")
def kill_process_route(req: Dict[str, int], token_device: BaseDevice = Depends(verify_api_token)):
    pid = req.get("pid")
    if not pid:
        raise HTTPException(status_code=400, detail="PID required")
    success = task_manager.kill_process(pid)
    if success:
        return {"status": "killed"}
    raise HTTPException(status_code=500, detail="Failed to kill process")

@router.post("/{task_id}/associate")
def associate_process_route(task_id: str, req: Dict[str, int], token_device: BaseDevice = Depends(verify_api_token)):
    with Session(engine) as session:
        task = session.get(TaskModel, task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        if task.device_id != token_device.device_id:
            raise HTTPException(status_code=403, detail="Cannot access task of another device")

    pid = req.get("pid")
    if not pid:
        raise HTTPException(status_code=400, detail="PID required")
    return task_manager.associate_process(task_id, pid)

# --- WebSocket Endpoint ---

@router.websocket("/ws/logs/{task_id}")
async def websocket_logs(websocket: WebSocket, task_id: str, token_device: BaseDevice = Depends(verify_api_token)):
    room = f"task_logs:{task_id}"
    await ws_manager.connect(websocket, room)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket, room)
    except Exception as e:
        print(f"WS error: {e}")
        ws_manager.disconnect(websocket, room)

@router.websocket("/ws/tasks")
async def websocket_tasks(websocket: WebSocket, token_device: BaseDevice = Depends(verify_api_token)):
    room = "task_list"
    await ws_manager.connect(websocket, room)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket, room)
