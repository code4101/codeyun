"""存储治理的稳定应用边界。

配置兼容读取与 HTTP DTO 在此维护；清理策略/锁/事务由 backup_cleanup 提供。
定时触发仅由宿主的 BackgroundTaskRunner 持有；保存配置只刷新其计划，不能启动
第二个调度器。Local Job 与同步 HTTP 清理共用清理提供方，保留各自调用语义。
本模块不创建线程、队列或调度器，不属于 API 局部替换范围。
"""
import json
import os
import time
from fastapi import HTTPException
from pydantic import BaseModel
from sqlmodel import Session
from apscheduler.triggers.cron import CronTrigger
from backend.db import engine
from backend.models import AppSetting
from backend.core.settings import get_settings
from backend.core.jobs.scheduler import (
    refresh_background_task_schedule_states, set_background_task_schedule_policy,
    set_background_task_enabled,
)
from backend.core.resources.backup_cleanup import (
    DEFAULT_RESOURCE_BACKUP_MAX_STORAGE_BYTES, load_resource_backup_storage_policy,
    run_resource_backup_storage_cleanup, save_resource_backup_storage_policy,
)

LEGACY_STORAGE_CONFIG_FILE = os.fspath(get_settings().data_dir / 'storage_config.json')
STORAGE_SCHEDULE_SETTING_KEY = 'storage.schedule'
DEFAULT_STORAGE_SCHEDULE = {'schedule_enabled': False, 'cron_expression': '0 1 * * *'}


class ScheduleConfig(BaseModel):
    enabled: bool
    cron_expression: str
    cleanup_enabled: bool = True
    max_storage_bytes: int = DEFAULT_RESOURCE_BACKUP_MAX_STORAGE_BYTES
    trash_grace_days: float = 1
    vacuum_sqlite: bool = True


class StorageCleanupRunRequest(BaseModel):
    dry_run: bool = False
    force: bool = False


def load_config():
    with Session(engine) as session:
        row = session.get(AppSetting, STORAGE_SCHEDULE_SETTING_KEY)
        if row and isinstance(row.value, dict):
            enabled = row.value.get("schedule_enabled")
            if enabled is None:
                enabled = row.value.get("enabled")
            return {
                "schedule_enabled": bool(
                    DEFAULT_STORAGE_SCHEDULE["schedule_enabled"]
                    if enabled is None
                    else enabled
                ),
                "cron_expression": row.value.get(
                    "cron_expression",
                    DEFAULT_STORAGE_SCHEDULE["cron_expression"],
                ),
            }

    if os.path.exists(LEGACY_STORAGE_CONFIG_FILE):
        try:
            with open(LEGACY_STORAGE_CONFIG_FILE, 'r', encoding='utf-8') as f:
                legacy = json.load(f)
            enabled = legacy.get("schedule_enabled")
            if enabled is None:
                enabled = legacy.get("enabled")
            config = {
                "schedule_enabled": bool(
                    DEFAULT_STORAGE_SCHEDULE["schedule_enabled"]
                    if enabled is None
                    else enabled
                ),
                "cron_expression": legacy.get(
                    "cron_expression",
                    DEFAULT_STORAGE_SCHEDULE["cron_expression"],
                ),
            }
            save_config(config)
            return config
        except Exception:
            pass
    return dict(DEFAULT_STORAGE_SCHEDULE)


def save_config(config):
    schedule_enabled = config.get("schedule_enabled")
    if schedule_enabled is None:
        schedule_enabled = config.get("enabled")

    payload = {
        "schedule_enabled": bool(
            DEFAULT_STORAGE_SCHEDULE["schedule_enabled"]
            if schedule_enabled is None
            else schedule_enabled
        ),
        "cron_expression": config.get(
            "cron_expression",
            DEFAULT_STORAGE_SCHEDULE["cron_expression"],
        ),
    }
    with Session(engine) as session:
        row = session.get(AppSetting, STORAGE_SCHEDULE_SETTING_KEY)
        if row is None:
            row = AppSetting(key=STORAGE_SCHEDULE_SETTING_KEY)
        row.value = payload
        row.updated_at = time.time()
        session.add(row)
        session.commit()


def scheduled_analysis_job():
    """
    Background job to run storage governance.
    """
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Running scheduled storage cleanup...")
    result = run_resource_backup_storage_cleanup()
    print(
        "Storage cleanup finished: "
        f"purged={result.get('purged_count', 0)}, "
        f"over_limit={result.get('bytes_over_limit_before', 0)}, "
        f"reason={result.get('skipped_reason') or 'done'}"
    )
    return result


def get_schedule_config(session: Session):
    config = load_config()
    policy = load_resource_backup_storage_policy(session)
    return ScheduleConfig(
        enabled=config.get("schedule_enabled", False),
        cron_expression=config.get("cron_expression", DEFAULT_STORAGE_SCHEDULE["cron_expression"]),
        cleanup_enabled=policy.cleanup_enabled,
        max_storage_bytes=policy.max_storage_bytes,
        trash_grace_days=policy.trash_grace_days,
        vacuum_sqlite=policy.vacuum_sqlite,
    )


def set_schedule_config(config: ScheduleConfig, session: Session):
    if config.enabled:
        try:
            CronTrigger.from_crontab(config.cron_expression)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Invalid cron expression: {e}")

    save_config(config.model_dump())
    policy = save_resource_backup_storage_policy(
        session,
        {
            "cleanup_enabled": config.cleanup_enabled,
            "max_storage_bytes": config.max_storage_bytes,
            "trash_grace_days": config.trash_grace_days,
            "vacuum_sqlite": config.vacuum_sqlite,
        },
    )

    if config.enabled:
        set_background_task_schedule_policy(
            "storage_analysis",
            {
                "enabled": True,
                "trigger": {"type": "cron", "expression": config.cron_expression},
                "action": {"type": "enqueue"},
                "concurrency": {"scope": "group", "policy": "queue"},
            },
        )
        set_background_task_enabled("storage_analysis", True)
    else:
        set_background_task_schedule_policy("storage_analysis", None)
        set_background_task_enabled("storage_analysis", False)
    refresh_background_task_schedule_states("storage_analysis")
    
    return ScheduleConfig(
        enabled=config.enabled,
        cron_expression=config.cron_expression,
        cleanup_enabled=policy.cleanup_enabled,
        max_storage_bytes=policy.max_storage_bytes,
        trash_grace_days=policy.trash_grace_days,
        vacuum_sqlite=policy.vacuum_sqlite,
    )


def run_storage_cleanup(request: StorageCleanupRunRequest):
    return run_resource_backup_storage_cleanup(dry_run=request.dry_run, force=request.force)

