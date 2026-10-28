"""每日/手动采集：项目原生后台任务（调度器）→ Local Job（独立 worker 进程）→ ``collector``。

- 调度任务键 ``TASK_KEY``：调度器按 profile.daily_time 每天入队一次（主机本地时间，
  首版画像只允许 Asia/Shanghai）；默认不启用，由所有者通过 ``set_schedule_enabled`` 开启。
- Local Job 类型 ``JOB_TYPE``，资源键 ``RESOURCE_KEY``；``enqueue_collection`` 去重提交，
  底层 ``collector`` 另有跨进程文件锁。
本模块导入无副作用；不创建线程，不在导入时写宿主数据库。
"""
from __future__ import annotations

import json
from typing import Any

from . import paths

TASK_KEY = "job_intel_daily_collection"
JOB_TYPE = "job-intel.collection"
RESOURCE_KEY = "job-intel:collection"
DEFAULT_DAILY_TIME = "09:00"
TRIGGERS = ("manual", "schedule")


def configured_daily_time() -> str:
    """``profile.daily_time`` without creating the profile file; ``09:00`` when absent/invalid."""
    from .profile import JobProfile

    path = paths.profile_path()
    try:
        return JobProfile.model_validate(json.loads(path.read_text(encoding="utf-8"))).daily_time
    except (OSError, ValueError):
        return DEFAULT_DAILY_TIME


def schedule_policy(daily_time: str | None = None) -> dict[str, Any]:
    """Scheduler policy: daily enqueue at ``daily_time``; failures retry after 30 minutes."""
    return {
        "enabled": True,
        "trigger": {"type": "daily", "time": daily_time or configured_daily_time()},
        "action": {"type": "enqueue"},
        "concurrency": {"scope": "group", "policy": "queue"},
        "outcome": {
            "on_failure": {"type": "retry_after", "minutes": 30},
            "on_timeout": {"type": "retry_after", "minutes": 30},
        },
    }


def enqueue_collection(trigger: str = "manual", *, user_id: int | None = None) -> dict[str, Any]:
    """Submit (or reuse) the collection Local Job; returns ``{job_id, created, status}``.

    ``created=False`` means an active run already existed and its id is returned.
    """
    from backend.core.jobs.local_runtime import submit_local_job_once

    if trigger not in TRIGGERS:
        raise ValueError(f"trigger must be one of {TRIGGERS}")
    run, created = submit_local_job_once(
        job_type=JOB_TYPE, payload={"trigger": trigger}, user_id=user_id, resource_key=RESOURCE_KEY,
    )
    return {"job_id": run.id, "created": created, "status": run.status}


def enqueue_scheduled_collection() -> str:
    """Scheduler action (``BackgroundTaskSpec.action``): returns the Local Job id."""
    return enqueue_collection("schedule")["job_id"]


def run_collection_job(context: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """Local Job handler executed in the detached worker.

    Raises for ``failed``/``blocked`` so the Local Job is recorded as failed (never a fake success);
    ``busy`` / ``partial`` / ``success`` return the collector result.
    """
    from backend.core.jobs.local_runtime import LocalJobCancelledError

    from .collector import RunCancelled, run_collection

    def check_cancel() -> None:
        try:
            context.raise_if_cancelled()
        except LocalJobCancelledError as exc:
            raise RunCancelled(str(exc)) from exc

    context.heartbeat(stage="collecting", message="正在采集公开岗位")
    result = run_collection(str(payload.get("trigger") or "manual"), check_cancel=check_cancel)
    if result["status"] == "cancelled":
        raise LocalJobCancelledError(result.get("error") or "用户取消")
    if result["status"] in {"failed", "blocked"}:
        raise RuntimeError(f"岗位采集{result['status']}: {result.get('error') or ''}"[:500])
    context.heartbeat(stage="done", message=f"采集{result['status']}：新增 {result['counts'].get('new', 0)}")
    return result


def sync_schedule_policy(daily_time: str | None = None) -> dict[str, Any]:
    """Persist the policy for the current ``daily_time`` and refresh the runner (keeps enabled state)."""
    from backend.core.jobs.scheduler import refresh_background_task_schedule_states, set_background_task_schedule_policy

    policy = schedule_policy(daily_time)
    set_background_task_schedule_policy(TASK_KEY, policy)
    refresh_background_task_schedule_states(TASK_KEY)
    return policy


def set_schedule_enabled(enabled: bool) -> dict[str, Any]:
    """Enable/disable the daily task (policy synced to ``profile.daily_time``); returns ``schedule_status()``."""
    from backend.core.jobs.scheduler import refresh_background_task_schedule_states, set_background_task_enabled

    if enabled:
        sync_schedule_policy()
    set_background_task_enabled(TASK_KEY, bool(enabled))
    refresh_background_task_schedule_states(TASK_KEY)
    return schedule_status()


def schedule_status() -> dict[str, Any]:
    """``{task_key, job_type, resource_key, daily_time, timezone, enabled, task, runner_running,
    active_job}``; ``task`` is the scheduler snapshot entry (next run, last run, failures)."""
    from backend.core.jobs.local_runtime import find_active_local_job_run, serialize_local_job_run
    from backend.core.jobs.scheduler import get_background_task_runner_snapshot

    snapshot = get_background_task_runner_snapshot()
    task = (snapshot.get("tasks") or {}).get(TASK_KEY)
    active = find_active_local_job_run(JOB_TYPE)
    return {
        "task_key": TASK_KEY, "job_type": JOB_TYPE, "resource_key": RESOURCE_KEY,
        "daily_time": configured_daily_time(), "timezone": "Asia/Shanghai",
        "enabled": bool(task and task.get("enabled")), "task": task,
        "runner_running": bool(snapshot.get("runner_running")),
        "active_job": serialize_local_job_run(active) if active else None,
    }
