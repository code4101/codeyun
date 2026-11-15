"""管理员作业 HTTP 适配层；不拥有队列、调度器或作业状态。

应用操作统一由 core.jobs.management 提供；路由级超级管理员鉴权必须保留。
由 LOCAL_APIS 独占 /api/admin/background-tasks，不再由 admin/standard 静态装配。
"""
from fastapi import APIRouter, Depends
from sqlmodel import Session

from backend.core.access.auth import get_current_active_superuser
from backend.core.jobs import management as job_management
from backend.core.jobs.management import (
    BackgroundTaskCatalogResponse,
    BackgroundTaskStatusResponse,
    BackgroundTaskTriggerResponse,
    BackgroundTaskToggleRequest,
    BackgroundTaskScheduleRequest,
)
from backend.db import get_session

router = APIRouter(
    tags=["admin"],
    dependencies=[Depends(get_current_active_superuser)],
    responses={404: {"description": "Not found"}},
)


@router.get("/status", response_model=BackgroundTaskStatusResponse)
def get_background_task_status(session: Session = Depends(get_session)):
    return job_management.get_background_task_status(session=session)


@router.get("/catalog", response_model=BackgroundTaskCatalogResponse)
def get_background_task_catalog(session: Session = Depends(get_session)):
    return job_management.get_background_task_catalog(session=session)


@router.post("/{task_key}/add", response_model=dict)
def add_background_task(task_key: str):
    return job_management.add_background_task(task_key=task_key)


@router.post("/{task_key}/trigger", response_model=BackgroundTaskTriggerResponse)
def trigger_background_task(
    task_key: str,
    session: Session = Depends(get_session),
):
    return job_management.trigger_background_task(task_key=task_key, session=session)


@router.post("/{task_key}/toggle", response_model=dict)
def toggle_background_task(
    task_key: str,
    payload: BackgroundTaskToggleRequest,
    session: Session = Depends(get_session),
):
    return job_management.toggle_background_task(task_key=task_key, payload=payload, session=session)


@router.post("/{task_key}/schedule", response_model=dict)
def configure_background_task_schedule(
    task_key: str,
    payload: BackgroundTaskScheduleRequest,
    session: Session = Depends(get_session),
):
    return job_management.configure_background_task_schedule(task_key=task_key, payload=payload, session=session)


@router.delete("/queue/{task_id}", response_model=dict)
def delete_background_queue_task(task_id: str):
    return job_management.delete_background_queue_task(task_id=task_id)


@router.delete("/{task_key}", response_model=dict)
def delete_background_task(task_key: str):
    return job_management.delete_background_task(task_key=task_key)


@router.post("/{task_key}/reset-schedule", response_model=dict)
def reset_background_task_schedule_api(task_key: str):
    return job_management.reset_managed_job_schedule(task_key=task_key)

