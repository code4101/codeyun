"""后台作业的稳定应用接口，共用于管理员和设备运行管理入口。

只编排现有提供方，不创建队列、启动 scheduler 或接管 Local Job 生命周期。
HTTP 鉴权由各入口负责；错误码和请求/响应模型保持原契约。
日记业务暂依赖 notes 中的既有业务函数，尚不能将 notes 当作可替换适配层。
"""
from typing import Any, Dict, List, Optional
from fastapi import HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select
from backend.models import AppSetting, LocalJobRun
from backend.core.jobs.scheduler import (
    BACKGROUND_TASK_SPECS, get_background_task_runner_snapshot, get_background_task_spec,
    is_background_task_deleted, is_background_task_visible, refresh_background_task_schedule_states,
    reset_background_task_schedule, set_background_task_next_run_at,
    set_background_task_schedule_policy, set_background_task_deleted, set_background_task_enabled,
)
from backend.core.jobs.executor import background_task_queue
from backend.core.jobs.local_runtime import find_active_local_job_run, list_local_job_runs, serialize_local_job_run, submit_local_job
from backend.core.runtime.desktop_layout import DESKTOP_LAYOUT_TASK_KEY, DESKTOP_LAYOUT_JOB_TYPE
from backend.core.ai.auto_git_commit import create_auto_git_commit_run, get_auto_git_commit_status
from backend.core.ai.providers.origincoder_balance import ORIGINCODER_BALANCE_JOB_TYPE, ORIGINCODER_BALANCE_TASK_KEY
from backend.core.notes.metadata_feedback import create_note_metadata_feedback_optimization_run, get_note_metadata_feedback_status
from backend.core.fanxiu.client.slimming import FANXIU_SLIMMING_TASK_KEY, get_fanxiu_slimming_status
from backend.core.fanxiu.wechat_reminder import FANXIU_WECHAT_BOSS_REMINDER_TASK_KEY, FANXIU_WECHAT_SHENGZU_REMINDER_TASK_KEY, get_fanxiu_wechat_reminder_status


class BackgroundTaskRead(BaseModel):
    key: str
    title: str
    category: str
    description: str = ""
    cron_expression: str = ""
    schedule_policy: Optional[Dict[str, Any]] = None
    schedule_label: str = ""
    enabled: bool = True
    scheduler_running: bool = False
    runner_running: bool = False
    next_run_at: Optional[str] = None
    retry_policy: str = ""
    can_trigger: bool = True
    trigger_warning: str = ""
    active: bool = False
    latest_run: Optional[Dict[str, Any]] = None
    ai_escalation: Optional[Dict[str, Any]] = None


class BackgroundTaskCatalogItem(BaseModel):
    key: str
    title: str
    category: str
    description: str = ""
    schedule_label: str = ""
    retry_policy: str = ""
    added: bool = False


class BackgroundTaskCatalogResponse(BaseModel):
    items: List[BackgroundTaskCatalogItem]


class BackgroundTaskStatusResponse(BaseModel):
    queue: Dict[str, Any]
    tasks: List[BackgroundTaskRead]
    runner_running: bool = False
    next_wake_at: Optional[str] = None
    runner_error: Optional[str] = None


class BackgroundTaskTriggerResponse(BaseModel):
    task_key: str
    queued: bool = True
    queue_task_id: Optional[str] = None
    run: Optional[Dict[str, Any]] = None


class BackgroundTaskToggleRequest(BaseModel):
    enabled: bool


class BackgroundTaskScheduleRequest(BaseModel):
    schedule_policy: Optional[Dict[str, Any]] = None
    next_run_at: Optional[str] = None


def enqueue_storage_analysis_job() -> str:
    active = find_active_local_job_run("maintenance.storage-analysis")
    if active is not None:
        return active.id
    return submit_local_job(
        job_type="maintenance.storage-analysis",
        payload={},
    ).id


def _find_queue_snapshot(queue: Dict[str, Any], task_name: str) -> Optional[Dict[str, Any]]:
    running = queue.get("running")
    if isinstance(running, dict) and running.get("name") == task_name:
        return running
    for item in queue.get("pending") or []:
        if isinstance(item, dict) and item.get("name") == task_name:
            return item
    for item in queue.get("recent") or []:
        if isinstance(item, dict) and item.get("name") == task_name:
            return item
    return None


def _queue_task_is_active(queue: Dict[str, Any], task_name: str) -> bool:
    running = queue.get("running")
    if isinstance(running, dict) and running.get("name") == task_name:
        return True
    return any(
        isinstance(item, dict) and item.get("name") == task_name
        for item in queue.get("pending") or []
    )


def _queue_run_payload(queue: Dict[str, Any], task_name: str) -> Optional[Dict[str, Any]]:
    snapshot = _find_queue_snapshot(queue, task_name)
    if not snapshot:
        return None
    return {
        "id": snapshot.get("id"),
        "status": snapshot.get("status"),
        "stage_label": snapshot.get("error_message") or "",
        "created_at": snapshot.get("queued_at"),
        "started_at": snapshot.get("started_at"),
        "finished_at": snapshot.get("finished_at"),
        "error_message": snapshot.get("error_message"),
        "metadata": snapshot.get("metadata") or {},
    }


def _run_is_active(run_payload: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(run_payload, dict):
        return False
    return str(run_payload.get("status") or "") in {"pending", "running"}


def _without_queue(payload: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in payload.items() if key != "queue"}


def get_background_task_status(session: Session):
    from backend.core.notes.diary_management import (
        CODEX_DIARY_AUTO_IMPORT_TASK_NAME,
        get_codex_diary_auto_import_status,
    )

    queue = background_task_queue.snapshot()
    runner = get_background_task_runner_snapshot()
    runner_tasks = runner.get("tasks") if isinstance(runner.get("tasks"), dict) else {}
    metadata_status = get_note_metadata_feedback_status(session)
    auto_git_status = get_auto_git_commit_status(session)
    codex_diary_status = get_codex_diary_auto_import_status(session)
    fanxiu_slimming_status = get_fanxiu_slimming_status(session)
    fanxiu_boss_reminder_status = get_fanxiu_wechat_reminder_status(FANXIU_WECHAT_BOSS_REMINDER_TASK_KEY, session)
    fanxiu_shengzu_reminder_status = get_fanxiu_wechat_reminder_status(FANXIU_WECHAT_SHENGZU_REMINDER_TASK_KEY, session)
    metadata_latest = metadata_status.get("latest_run") if isinstance(metadata_status, dict) else None
    auto_git_latest = auto_git_status.get("latest_run") if isinstance(auto_git_status, dict) else None
    codex_diary_latest = codex_diary_status.get("latest_run") if isinstance(codex_diary_status, dict) else None
    fanxiu_slimming_latest = fanxiu_slimming_status.get("latest_run") if isinstance(fanxiu_slimming_status, dict) else None
    fanxiu_boss_reminder_latest = fanxiu_boss_reminder_status.get("latest_run") if isinstance(fanxiu_boss_reminder_status, dict) else None
    fanxiu_shengzu_reminder_latest = (
        fanxiu_shengzu_reminder_status.get("latest_run") if isinstance(fanxiu_shengzu_reminder_status, dict) else None
    )
    attendance_summary_local_run = session.exec(
        select(LocalJobRun)
        .where(LocalJobRun.job_type == "attendance.summary-templates")
        .order_by(LocalJobRun.queued_at.desc())
    ).first()
    attendance_summary_local_payload = (
        serialize_local_job_run(attendance_summary_local_run)
        if attendance_summary_local_run is not None
        else None
    )

    def _is_task_enabled(task_key: str) -> bool:
        row = session.get(AppSetting, f"background_task.{task_key}.enabled")
        if row and isinstance(row.value, dict):
            return bool(row.value.get("enabled", False))
        return False

    latest_by_key = {
        spec.key: _queue_run_payload(queue, spec.key)
        for spec in BACKGROUND_TASK_SPECS
    }
    latest_by_key.update({
        "auto_git_commit": auto_git_latest if isinstance(auto_git_latest, dict) else None,
        "note_metadata_feedback_optimization": metadata_latest if isinstance(metadata_latest, dict) else None,
        CODEX_DIARY_AUTO_IMPORT_TASK_NAME: codex_diary_latest if isinstance(codex_diary_latest, dict) else None,
        "attendance_summary_monthly_templates": (
            attendance_summary_local_payload
            or _queue_run_payload(queue, "attendance_summary_monthly_templates")
        ),
        "storage_analysis": _queue_run_payload(queue, "storage_analysis"),
        FANXIU_SLIMMING_TASK_KEY: fanxiu_slimming_latest if isinstance(fanxiu_slimming_latest, dict) else _queue_run_payload(queue, FANXIU_SLIMMING_TASK_KEY),
        FANXIU_WECHAT_BOSS_REMINDER_TASK_KEY: (
            fanxiu_boss_reminder_latest
            if isinstance(fanxiu_boss_reminder_latest, dict)
            else _queue_run_payload(queue, FANXIU_WECHAT_BOSS_REMINDER_TASK_KEY)
        ),
        FANXIU_WECHAT_SHENGZU_REMINDER_TASK_KEY: (
            fanxiu_shengzu_reminder_latest
            if isinstance(fanxiu_shengzu_reminder_latest, dict)
            else _queue_run_payload(queue, FANXIU_WECHAT_SHENGZU_REMINDER_TASK_KEY)
        ),
    })
    active_by_key = {
        spec.key: _queue_task_is_active(queue, spec.key)
        for spec in BACKGROUND_TASK_SPECS
    }
    active_by_key.update({
        "auto_git_commit": _run_is_active(auto_git_status.get("active_run") if isinstance(auto_git_status, dict) else None)
        or _queue_task_is_active(queue, "auto_git_commit"),
        "note_metadata_feedback_optimization": _run_is_active(metadata_latest if isinstance(metadata_latest, dict) else None)
        or _queue_task_is_active(queue, "note_metadata_feedback_optimization"),
        CODEX_DIARY_AUTO_IMPORT_TASK_NAME: _run_is_active(codex_diary_status.get("active_run") if isinstance(codex_diary_status, dict) else None)
        or _queue_task_is_active(queue, CODEX_DIARY_AUTO_IMPORT_TASK_NAME),
        "attendance_summary_monthly_templates": bool(
            attendance_summary_local_payload
            and attendance_summary_local_payload.get("running")
        ) or _queue_task_is_active(queue, "attendance_summary_monthly_templates"),
        "storage_analysis": _queue_task_is_active(queue, "storage_analysis"),
        FANXIU_SLIMMING_TASK_KEY: _run_is_active(fanxiu_slimming_latest if isinstance(fanxiu_slimming_latest, dict) else None)
        or _queue_task_is_active(queue, FANXIU_SLIMMING_TASK_KEY),
        FANXIU_WECHAT_BOSS_REMINDER_TASK_KEY: _run_is_active(
            fanxiu_boss_reminder_latest if isinstance(fanxiu_boss_reminder_latest, dict) else None
        )
        or _queue_task_is_active(queue, FANXIU_WECHAT_BOSS_REMINDER_TASK_KEY),
        FANXIU_WECHAT_SHENGZU_REMINDER_TASK_KEY: _run_is_active(
            fanxiu_shengzu_reminder_latest if isinstance(fanxiu_shengzu_reminder_latest, dict) else None
        )
        or _queue_task_is_active(queue, FANXIU_WECHAT_SHENGZU_REMINDER_TASK_KEY),
    })

    # 汇率作业和调度条目共享同一执行记录，手动验证也在运行管理中可追溯。
    from backend.core.reference_data.exchange_rates import TASK_KEY as fx_key, JOB_TYPE as fx_job_type
    fx_runs = list_local_job_runs(job_type=fx_job_type, limit=1)
    if fx_runs:
        fx_run = serialize_local_job_run(fx_runs[0])
        latest_by_key[fx_key] = fx_run
        active_by_key[fx_key] = fx_run['running']

    desktop_runs = list_local_job_runs(job_type=DESKTOP_LAYOUT_JOB_TYPE, limit=1)
    if desktop_runs:
        desktop_run = serialize_local_job_run(desktop_runs[0])
        latest_by_key[DESKTOP_LAYOUT_TASK_KEY] = desktop_run
        active_by_key[DESKTOP_LAYOUT_TASK_KEY] = desktop_run['running']

    origin_runs = list_local_job_runs(job_type=ORIGINCODER_BALANCE_JOB_TYPE, limit=1)
    if origin_runs:
        origin_run = serialize_local_job_run(origin_runs[0])
        latest_by_key[ORIGINCODER_BALANCE_TASK_KEY] = origin_run
        active_by_key[ORIGINCODER_BALANCE_TASK_KEY] = origin_run['running']

    tasks = []
    for spec in BACKGROUND_TASK_SPECS:
        if is_background_task_deleted(spec.key):
            continue
        task_state = runner_tasks.get(spec.key) if isinstance(runner_tasks.get(spec.key), dict) else {}
        tasks.append(
            BackgroundTaskRead(
                key=spec.key,
                title=spec.title,
                category=spec.category,
                description=spec.description,
                schedule_label=str(task_state.get("schedule_label") or spec.schedule_label),
                schedule_policy=task_state.get("schedule_policy") if isinstance(task_state.get("schedule_policy"), dict) else None,
                enabled=bool(task_state.get("enabled")),
                runner_running=bool(runner.get("runner_running")),
                next_run_at=task_state.get("next_run_at"),
                retry_policy=str(task_state.get("retry_label") or spec.retry_label),
                trigger_warning=spec.manual_warning,
                active=bool(active_by_key.get(spec.key)) or bool(task_state.get("active")) or str(
                    (task_state.get("ai_escalation") or {}).get("agent_status") or ""
                ) in {"starting", "running"},
                latest_run=task_state.get("latest_run") or latest_by_key.get(spec.key),
                ai_escalation=(
                    task_state.get("ai_escalation")
                    if isinstance(task_state.get("ai_escalation"), dict)
                    else None
                ),
            )
        )
    return BackgroundTaskStatusResponse(
        queue=queue,
        tasks=tasks,
        runner_running=bool(runner.get("runner_running")),
        next_wake_at=runner.get("next_wake_at"),
        runner_error=runner.get("last_error"),
    )


def get_background_task_catalog(session: Session):
    return BackgroundTaskCatalogResponse(
        items=[
            BackgroundTaskCatalogItem(
                key=spec.key,
                title=spec.title,
                category=spec.category,
                description=spec.description,
                schedule_label=spec.schedule_label,
                retry_policy=spec.retry_label,
                added=is_background_task_visible(spec.key, session),
            )
            for spec in BACKGROUND_TASK_SPECS
        ]
    )


def add_background_task(task_key: str):
    normalized_key = task_key.strip()
    if not any(spec.key == normalized_key for spec in BACKGROUND_TASK_SPECS):
        raise HTTPException(status_code=404, detail="后台任务不存在")
    set_background_task_deleted(normalized_key, False)
    refresh_background_task_schedule_states(normalized_key)
    return {"success": True, "added": True, "task_key": normalized_key}


def trigger_background_task(
    task_key: str,
    session: Session,
):
    normalized_key = task_key.strip()
    if normalized_key == "storage_analysis":
        queue_task_id = enqueue_storage_analysis_job()
        return BackgroundTaskTriggerResponse(task_key=normalized_key, queue_task_id=queue_task_id)

    if normalized_key == "attendance_summary_monthly_templates":
        from backend.core.jobs.scheduler import _enqueue_attendance_summary

        queue_task_id = _enqueue_attendance_summary()
        return BackgroundTaskTriggerResponse(task_key=normalized_key, queue_task_id=queue_task_id)

    if normalized_key == "note_metadata_feedback_optimization":
        run = create_note_metadata_feedback_optimization_run(
            session,
            trigger_reason="manual_admin",
            enqueue=True,
            require_auto_conditions=False,
        )
        if run is None:
            raise HTTPException(status_code=409, detail="暂时不满足优化任务触发条件")
        return BackgroundTaskTriggerResponse(
            task_key=normalized_key,
            queue_task_id=run.queue_task_id,
            run=_without_queue(get_note_metadata_feedback_status(session).get("latest_run") or {}),
        )

    if normalized_key == "codex_diary_yesterday_import":
        from backend.core.notes.diary_management import get_codex_diary_auto_import_status, maybe_enqueue_codex_diary_yesterday_import

        queue_task_id = maybe_enqueue_codex_diary_yesterday_import(trigger_reason="manual_admin")
        if queue_task_id is None:
            raise HTTPException(status_code=409, detail="Codex 星图日记任务已在队列中")
        return BackgroundTaskTriggerResponse(
            task_key=normalized_key,
            queue_task_id=queue_task_id,
            run=get_codex_diary_auto_import_status(session).get("latest_run"),
        )

    if normalized_key == "auto_git_commit":
        run = create_auto_git_commit_run(
            session,
            trigger_reason="manual_admin",
            enqueue=True,
        )
        return BackgroundTaskTriggerResponse(
            task_key=normalized_key,
            queue_task_id=run.queue_task_id,
            run=get_auto_git_commit_status(session).get("latest_run"),
        )

    spec = get_background_task_spec(normalized_key)
    if spec is not None:
        queue_task_id = spec.action()
        return BackgroundTaskTriggerResponse(
            task_key=normalized_key,
            queued=queue_task_id is not None,
            queue_task_id=queue_task_id,
        )

    raise HTTPException(status_code=404, detail="后台任务不存在")


def toggle_background_task(
    task_key: str,
    payload: BackgroundTaskToggleRequest,
    session: Session,
):
    normalized_key = task_key.strip()
    enabled = payload.enabled

    if not any(spec.key == normalized_key for spec in BACKGROUND_TASK_SPECS):
        raise HTTPException(status_code=404, detail="后台任务不存在")
    set_background_task_enabled(normalized_key, enabled)
    refresh_background_task_schedule_states(normalized_key)
    return {"success": True, "enabled": enabled}


def configure_background_task_schedule(
    task_key: str,
    payload: BackgroundTaskScheduleRequest,
    session: Session,
):
    normalized_key = task_key.strip()
    if not any(spec.key == normalized_key for spec in BACKGROUND_TASK_SPECS):
        raise HTTPException(status_code=404, detail="后台任务不存在")
    policy = payload.schedule_policy if isinstance(payload.schedule_policy, dict) else None
    has_next_run_override = "next_run_at" in payload.model_fields_set and bool(payload.next_run_at)
    enabled = bool(policy and policy.get("enabled", True)) or has_next_run_override
    stored_policy = policy
    if stored_policy is None and has_next_run_override:
        stored_policy = {
            "enabled": True,
            "trigger": {"type": "manual"},
            "action": {"type": "enqueue"},
        }
    set_background_task_schedule_policy(normalized_key, stored_policy if enabled else None)
    set_background_task_enabled(normalized_key, enabled)
    next_run_at = None
    if "next_run_at" in payload.model_fields_set:
        next_run_at = set_background_task_next_run_at(normalized_key, payload.next_run_at)
    else:
        reset_background_task_schedule(normalized_key)
    refresh_background_task_schedule_states(normalized_key)
    return {
        "success": True,
        "enabled": enabled,
        "schedule_policy": stored_policy if enabled else None,
        "next_run_at": next_run_at,
    }


def delete_background_queue_task(task_id: str):
    status = background_task_queue.delete(task_id)
    if status == "missing":
        raise HTTPException(status_code=404, detail="队列任务不存在")
    if status == "running":
        raise HTTPException(status_code=409, detail="正在运行的任务不能删除")
    return {"success": True, "deleted": True, "task_id": task_id}


def delete_background_task(task_key: str):
    normalized_key = task_key.strip()
    if not any(spec.key == normalized_key for spec in BACKGROUND_TASK_SPECS):
        raise HTTPException(status_code=404, detail="后台任务不存在")
    set_background_task_deleted(normalized_key, True)
    deleted_pending_count = background_task_queue.delete_pending_by_name(normalized_key)
    refresh_background_task_schedule_states(normalized_key)
    return {
        "success": True,
        "deleted": True,
        "task_key": normalized_key,
        "deleted_pending_count": deleted_pending_count,
    }


def reset_managed_job_schedule(task_key: str):
    normalized_key = task_key.strip()
    if not any(spec.key == normalized_key for spec in BACKGROUND_TASK_SPECS):
        raise HTTPException(status_code=404, detail="后台任务不存在")
    changed = reset_background_task_schedule(normalized_key)
    return {"success": True, "changed": changed}

