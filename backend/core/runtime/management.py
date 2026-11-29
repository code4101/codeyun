from __future__ import annotations

import copy
import datetime as dt
import json
import os
import re
import socket
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from sqlmodel import Session, select
from pyxllib.prog.schedule_policy import schedule_policy_label

from backend.core.services.task_runtime import task_manager
from backend.db import engine
from backend.core.jobs.executor import background_task_queue
from backend.core.devices.device import TaskStatus, device_manager, get_device_id
from backend.core.runtime.codeyun_watchdog import (
    CODEYUN_WATCHDOG_SERVICE_KEY,
    CodeYunWatchdogError,
    build_codeyun_watchdog_log_lines,
    disable_codeyun_watchdog_startup,
    enable_codeyun_watchdog_startup,
    get_codeyun_watchdog_status,
    start_codeyun_watchdog,
    stop_codeyun_watchdog,
)
from backend.core.runtime.proxy_traffic_audit_runtime import (
    PROXY_TRAFFIC_AUDIT_SERVICE_KEY,
    ProxyTrafficAuditError,
    build_proxy_traffic_audit_log_lines,
    get_proxy_traffic_audit_status,
    start_proxy_traffic_audit,
    stop_proxy_traffic_audit,
)
from backend.core.runtime.opencode_proxy_runtime import (
    OPENCODE_PROXY_SERVICE_KEY,
    OpenCodeProxyError,
    build_opencode_proxy_log_lines,
    get_opencode_proxy_status,
    start_opencode_proxy,
    stop_opencode_proxy,
)
from backend.core.runtime.game_window_service import (
    GAME_WINDOW_SERVICE_KEY,
    GameWindowServiceError,
    get_game_window_service_status,
    start_game_window_service,
    stop_game_window_service,
)
from backend.core.ocr.preview import OcrPreviewError
from backend.core.runtime.ocr_service import (
    get_ocr_service_status,
    start_ocr_service,
    stop_ocr_service,
)
from backend.core.runtime.public_frontend_deploy import (
    PUBLIC_FRONTEND_DEPLOY_TASK_KEY,
    build_public_frontend_deploy_log_lines,
)
from backend.core.attendance.behavior_tree_service import (
    ATTENDANCE_BEHAVIOR_TREE_SERVICE_KEY,
    build_attendance_behavior_tree_log_lines,
    ensure_attendance_behavior_tree_service,
    get_attendance_behavior_tree_status,
    is_attendance_behavior_tree_service_enabled,
    reset_attendance_behavior_tree_state,
    show_attendance_behavior_tree_schedule,
    start_attendance_behavior_tree_service,
    stop_attendance_behavior_tree_service,
)
from backend.core.fanxiu.behavior_tree.kernel_scheduler import (
    ensure_fanxiu_kernel_scheduler_service,
    fanxiu_kernel_scheduler_status,
    fanxiu_kernel_execution_state_path,
    fanxiu_data_annotation_world_facts_path,
    resolve_fanxiu_entry,
    stop_fanxiu_behavior_tree_current_task,
)
from backend.core.fanxiu.behavior_tree.jupyter_kernel import fanxiu_kernel_manager_status
from backend.core.fanxiu.behavior_tree.kernel import FanxiuKernel
from backend.core.fanxiu.data_annotation.kernel_scheduler_control import ensure_doctor_watch_background, read_doctor_watch_latest
from backend.core.jobs.models import job_policy_payload
from backend.core.services.policy import (
    command_service_group,
    is_legacy_codeyun_service,
    resolve_service_policy,
    service_policy_payload,
)
from backend.core.settings import get_settings
from backend.core.video.subtitle_services import (
    DAEMON_MODULE as SUBTITLE_DAEMON_MODULE,
    SUBTITLE_SERVICES,
    SubtitleService,
    ensure_subtitle_services,
    start_subtitle_service,
    stop_subtitle_service,
    subtitle_service_log_lines,
    subtitle_service_status,
)
from backend.models import Task as TaskModel, UserDevice

BUILTIN_OCR_SERVICE_KEY = "ocr"
FANXIU_KERNEL_SCHEDULER_SERVICE_KEY = "fanxiu-kernel-scheduler"
_BUILTIN_SERVICES_STATUS_CACHE_TTL_SECONDS = 30.0
_builtin_services_status_cache: tuple[float, tuple[bool, bool, bool], dict[str, Any]] | None = None
_builtin_services_status_refresh_lock = threading.Lock()
_builtin_services_status_refreshing = False
_BUILTIN_JOBS_STATUS_CACHE_TTL_SECONDS = 30.0
_builtin_jobs_status_cache: tuple[float, dict[str, Any]] | None = None
_builtin_jobs_status_refresh_lock = threading.Lock()
_builtin_jobs_status_refreshing = False
_ATTENDANCE_BEHAVIOR_TREE_HOST_HINT = "考勤行为树只在 codepc_mf 执行主机上管理"
_FANXIU_KERNEL_SCHEDULER_HOST_HINT = "凡修 Kernel 调度器未在当前机器启用；当前正式运行目标默认是 codepc_mf"
_DEFAULT_FANXIU_KERNEL_SCHEDULER_HOSTS = {"codepc_mf", "mf"}


def _invalidate_builtin_services_status_cache() -> None:
    global _builtin_services_status_cache
    _builtin_services_status_cache = None


def _invalidate_builtin_jobs_status_cache() -> None:
    global _builtin_jobs_status_cache
    _builtin_jobs_status_cache = None


def _env_enabled(value: str | None) -> bool | None:
    if value is None:
        return None
    return value.strip().lower() not in {"0", "false", "no", "off", "disabled"}


def _service_enabled_from_environment(
    service_key: str,
    aliases: set[str],
    env_name: str,
    *,
    default: bool = False,
) -> bool:
    configured = _env_enabled(os.getenv(env_name))
    if configured is not None:
        return configured

    services_text = os.getenv("FX_RUNTIME_SERVICES")
    if services_text is None:
        return default
    services = {item.strip().lower() for item in services_text.split(",") if item.strip()}
    return bool(services & {"*", "all", "fanxiu", service_key, *aliases})


def _fanxiu_game_window_service_enabled() -> bool:
    return _service_enabled_from_environment(
        GAME_WINDOW_SERVICE_KEY,
        {"fanxiu_game_window", "game_window", "screen", "stream", "凡修画面流", "凡修游戏画面流"},
        "FX_GAME_WINDOW_SERVICE_ENABLED",
    )


def is_fanxiu_kernel_scheduler_service_enabled() -> bool:
    return _service_enabled_from_environment(
        FANXIU_KERNEL_SCHEDULER_SERVICE_KEY,
        {"fanxiu_behavior_tree", "behavior_tree", "kernel_scheduler", "scheduler", "凡修 Kernel 调度器"},
        "FX_BEHAVIOR_TREE_SERVICE_ENABLED",
        default=socket.gethostname().replace("-", "_").split(".", 1)[0].strip().lower()
        in _DEFAULT_FANXIU_KERNEL_SCHEDULER_HOSTS,
    )


def _fanxiu_kernel_scheduler_service_enabled() -> bool:
    return is_fanxiu_kernel_scheduler_service_enabled()


def _model_dump(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, dict):
        return dict(value)
    return {}


def _runtime_group(kind: str, group_id: str, title: str) -> dict[str, Any]:
    return {
        "id": group_id,
        "kind": kind,
        "title": title,
        "queue_key": group_id if kind == "job" else None,
        "is_default": group_id in {"service:default", "job:default"},
    }


def _command_next_run_at(task: TaskModel) -> str | None:
    if task.next_run_at:
        return str(task.next_run_at)
    state = task.schedule_state or {}
    next_trigger_at = state.get("next_trigger_at") if isinstance(state, dict) else None
    if next_trigger_at:
        return str(next_trigger_at)
    task_id = task.id
    job = task_manager.scheduler.get_job(task_id)
    if not job or not job.next_run_time:
        return None
    return job.next_run_time.isoformat()


def _command_runtime_title(task: TaskModel) -> str:
    return task.name or task.id


def _find_queue_snapshot(queue: dict[str, Any] | None, task_name: str) -> dict[str, Any] | None:
    if not queue:
        return None
    running = queue.get("running")
    if isinstance(running, dict) and running.get("name") == task_name:
        return running
    for item in queue.get("pending") or []:
        if isinstance(item, dict) and item.get("name") == task_name:
            return item
    return None


def _runtime_queue_name_for_item(item: dict[str, Any]) -> str:
    source = str(item.get("source") or "")
    kind = str(item.get("kind") or "")
    key = str(item.get("key") or "")
    if source == "builtin" and key:
        return key
    return ""


def _enrich_runtime_queue(queue: dict[str, Any] | None, items: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not isinstance(queue, dict):
        return queue

    title_by_queue_name = {
        queue_name: str(item.get("title") or item.get("key") or queue_name)
        for item in items
        if (queue_name := _runtime_queue_name_for_item(item))
    }

    def enrich_item(item: Any) -> Any:
        if not isinstance(item, dict):
            return item
        result = dict(item)
        title = title_by_queue_name.get(str(result.get("name") or ""))
        if title:
            metadata = dict(result.get("metadata") or {})
            metadata["title"] = title
            result["metadata"] = metadata
            result["display_name"] = title
        return result

    def active_job_record(item: Any) -> bool:
        return not isinstance(item, dict) or not str(item.get("name") or "").startswith("command:")

    result = dict(queue)
    running = queue.get("running")
    result["running"] = enrich_item(running) if active_job_record(running) else None
    result["pending"] = [enrich_item(item) for item in queue.get("pending") or [] if active_job_record(item)]
    result["recent"] = [enrich_item(item) for item in queue.get("recent") or [] if active_job_record(item)]
    return result


def _queue_records_for_name(queue: dict[str, Any] | None, task_name: str, limit: int = 500) -> list[dict[str, Any]]:
    if not queue or not task_name:
        return []

    records: list[dict[str, Any]] = []

    def append_record(item: Any, section: str) -> None:
        if not isinstance(item, dict) or item.get("name") != task_name:
            return
        result = dict(item)
        result["queue_section"] = section
        records.append(result)

    append_record(queue.get("running"), "running")
    for item in queue.get("pending") or []:
        append_record(item, "pending")
    for item in queue.get("recent") or []:
        append_record(item, "recent")

    return records[: max(1, int(limit or 500))]


def _format_epoch(value: Any) -> str:
    if value is None or value == "":
        return ""
    try:
        timestamp = float(value)
    except (TypeError, ValueError):
        return str(value)
    return dt.datetime.fromtimestamp(timestamp).replace(microsecond=0).isoformat(sep=" ")


def _format_record_time(record: dict[str, Any]) -> str:
    return (
        _format_epoch(record.get("finished_at"))
        or _format_epoch(record.get("started_at"))
        or _format_epoch(record.get("queued_at"))
        or "-"
    )


def _format_record_duration(record: dict[str, Any]) -> str:
    try:
        started_at = float(record.get("started_at") or 0)
        finished_at = float(record.get("finished_at") or 0)
    except (TypeError, ValueError):
        return ""
    if started_at <= 0 or finished_at <= 0 or finished_at < started_at:
        return ""
    seconds = max(0, int(round(finished_at - started_at)))
    if seconds < 60:
        return f"{seconds}秒"
    minutes, remain = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}分{remain}秒" if remain else f"{minutes}分"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}小时{minutes}分" if minutes else f"{hours}小时"


def _execution_status_label(status: Any) -> str:
    value = str(status or "").lower()
    return {
        "pending": "等待",
        "running": "运行中",
        "completed": "完成",
        "failed": "失败",
        "cancelled": "取消",
    }.get(value, str(status or "未知"))


def _format_runtime_record_line(record: dict[str, Any]) -> str:
    status_label = _execution_status_label(record.get("status"))
    duration = _format_record_duration(record)
    suffix = f" · {duration}" if duration else ""
    return f"{_format_record_time(record)} · {status_label}{suffix}"


def _build_builtin_runtime_log_lines(item: dict[str, Any], records: list[dict[str, Any]]) -> list[str]:
    lines = [
        f"名称：{item.get('title') or item.get('key')}",
        f"状态：{'运行中' if item.get('active') else '停止'}",
    ]
    schedule_label = item.get("schedule_label") or item.get("schedule")
    if schedule_label:
        lines.append(f"调度：{schedule_label}")
    next_run_at = item.get("next_run_at") or (item.get("status") or {}).get("next_run_at")
    if next_run_at:
        lines.append(f"下次触发：{next_run_at}")

    latest_run = (item.get("status") or {}).get("latest_run")
    if isinstance(latest_run, dict):
        lines.append("")
        lines.append("最近运行：")
        stage = latest_run.get("stage_label") or latest_run.get("stage")
        if stage:
            lines.append(f"- 阶段：{stage}")
        status = latest_run.get("status")
        if status:
            lines.append(f"- 状态：{_execution_status_label(status)}")
        for label, key in (
            ("创建", "created_at"),
            ("开始", "started_at"),
            ("更新", "updated_at"),
            ("结束", "finished_at"),
        ):
            formatted = _format_epoch(latest_run.get(key))
            if formatted:
                lines.append(f"- {label}：{formatted}")
        for label, key in (
            ("来源会话", "source_thread_count"),
            ("来源消息", "source_turn_count"),
            ("生成笔记", "created_note_count"),
            ("数据旧文件", "old_data_file_count"),
            ("源码旧文件", "old_source_file_count"),
        ):
            value = latest_run.get(key)
            if value not in (None, ""):
                lines.append(f"- {label}：{value}")
        report_path = latest_run.get("report_path")
        if report_path:
            lines.append(f"- 报告：{report_path}")
        error_message = latest_run.get("error_message")
        if error_message:
            lines.append(f"- 错误：{error_message}")
        result_text = str(latest_run.get("result_text") or "").strip()
        if result_text:
            lines.append("")
            lines.append("结果摘要：")
            summary_lines = [line.rstrip() for line in result_text.splitlines() if line.strip()]
            for line in summary_lines[:80]:
                lines.append(line)
            if len(summary_lines) > 80:
                lines.append(f"... 还有 {len(summary_lines) - 80} 行，查看报告文件获取完整内容")

    lines.append("")
    lines.append("队列记录：")
    if records:
        for record in records:
            lines.append(f"- {_format_runtime_record_line(record)}")
            error_message = record.get("error_message")
            if error_message:
                lines.append(f"  {error_message}")
    else:
        lines.append("- 暂无队列记录")
    return lines


def _seconds_label(seconds: Any) -> str:
    try:
        value = int(float(seconds))
    except (TypeError, ValueError):
        return ""
    if value < 60:
        return f"{value}秒"
    minutes, remain = divmod(value, 60)
    if minutes < 60:
        return f"{minutes}分{remain}秒" if remain else f"{minutes}分"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}小时{minutes}分" if minutes else f"{hours}小时"


def _ocr_state_label(state: str) -> str:
    return {
        "running": "运行中",
        "idle": "已加载",
        "cold": "冷启动",
        "starting": "启动中",
        "stopped": "已停止",
        "unreachable": "不可达",
    }.get(state, state or "未知")


def _serialize_ocr_service_item(status: dict[str, Any]) -> dict[str, Any]:
    state = str(status.get("state") or "cold")
    running = bool(status.get("running"))
    loaded = bool(status.get("loaded"))
    idle_timeout = _seconds_label(status.get("idle_timeout_seconds"))
    description_parts = [
        str(status.get("url") or ""),
        "独立进程",
        f"空闲{idle_timeout}释放" if idle_timeout else "",
    ]
    description = " · ".join(part for part in description_parts if part)
    return {
        "id": f"builtin:{BUILTIN_OCR_SERVICE_KEY}",
        "key": BUILTIN_OCR_SERVICE_KEY,
        "kind": "service",
        "source": "builtin",
        "group_id": "service:default",
        "group_title": "默认服务",
        "title": status.get("title") or "OCR",
        "description": description,
        "command": "",
        "cwd": "",
        "schedule": "",
        "schedule_policy": None,
        "schedule_label": "",
        "next_run_at": None,
        "timeout": None,
        "order": 0,
        "enabled": True,
        "active": running,
        "status": {
            "running": running,
            "state": state,
            "state_label": status.get("state_label") or _ocr_state_label(state),
            "loaded": loaded,
            "instance_count": status.get("instance_count"),
            "idle_instance_count": status.get("idle_instance_count"),
            "active_instance_count": status.get("active_instance_count"),
            "idle_timeout_seconds": status.get("idle_timeout_seconds"),
            "idle_remaining_seconds": status.get("idle_remaining_seconds"),
            "acquire_timeout_seconds": status.get("acquire_timeout_seconds"),
            "call_count": status.get("call_count"),
            "error_count": status.get("error_count"),
            "last_loaded_at": status.get("last_loaded_at"),
            "last_used_at": status.get("last_used_at"),
            "last_error": status.get("last_error"),
            "url": status.get("url"),
            "host": status.get("host"),
            "port": status.get("port"),
            "log_path": status.get("log_path"),
            "process_count": status.get("process_count") or 0,
            "pids": status.get("pids") or [],
        },
        "actions": ["trigger", "stop", "logs", "configure"],
        "raw": status,
        "schedule_kind": "manual",
        "timeout_policy": "none",
        "timeout_seconds": None,
        "concurrency_scope": "unit",
        "concurrency_key": BUILTIN_OCR_SERVICE_KEY,
        "overlap_policy": "queue",
        "queue_key": None,
    }


def _serialize_codeyun_watchdog_service_item(status: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = dict(status or get_codeyun_watchdog_status(include_process_details=False))
    running = bool(payload.get("running"))
    state = str(payload.get("state") or ("running" if running else "stopped"))
    interval = payload.get("interval_seconds") or 60
    description = " · ".join(
        part
        for part in (
            f"每 {interval} 秒巡检",
            "独立进程",
            "无命令行主控时兜底恢复",
            "开机自启" if (payload.get("startup") or {}).get("enabled") else "",
        )
        if part
    )
    return {
        "id": f"builtin:{CODEYUN_WATCHDOG_SERVICE_KEY}",
        "key": CODEYUN_WATCHDOG_SERVICE_KEY,
        "kind": "service",
        "source": "builtin",
        "group_id": "service:default",
        "group_title": "默认服务",
        "title": payload.get("title") or "CodeYun 本机守护",
        "description": description,
        "command": payload.get("script_path") or "",
        "cwd": payload.get("cwd") or "",
        "schedule": "",
        "schedule_policy": None,
        "schedule_label": "",
        "next_run_at": None,
        "timeout": None,
        "order": 1,
        "enabled": True,
        "active": running,
        "status": {
            "running": running,
            "state": state,
            "state_label": payload.get("state_label") or state,
            "interval_seconds": interval,
            "backend_url": payload.get("backend_url"),
            "frontend_url": payload.get("frontend_url"),
            "script_path": payload.get("script_path"),
            "cwd": payload.get("cwd"),
            "log_path": payload.get("log_path"),
            "process_count": payload.get("process_count") or 0,
            "pids": payload.get("pids") or [],
            "last_error": payload.get("last_error") or "",
            "startup": payload.get("startup") or {},
            "controllable": True,
        },
        "actions": ["trigger", "stop", "logs", "configure"],
        "raw": payload,
        "schedule_kind": "manual",
        "timeout_policy": "none",
        "timeout_seconds": None,
        "concurrency_scope": "unit",
        "concurrency_key": CODEYUN_WATCHDOG_SERVICE_KEY,
        "overlap_policy": "replace",
        "queue_key": None,
    }


def _serialize_proxy_traffic_audit_service_item(status: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = dict(status or get_proxy_traffic_audit_status(include_summary=False))
    running = bool(payload.get("running"))
    state = str(payload.get("state") or ("running" if running else "stopped"))
    interval = payload.get("interval_seconds") or 2
    description = " · ".join(
        part
        for part in (
            f"每 {interval} 秒采样",
            "只统计非 DIRECT",
            "SQLite 落库",
        )
        if part
    )
    return {
        "id": f"builtin:{PROXY_TRAFFIC_AUDIT_SERVICE_KEY}",
        "key": PROXY_TRAFFIC_AUDIT_SERVICE_KEY,
        "kind": "service",
        "source": "builtin",
        "group_id": "service:default",
        "group_title": "默认服务",
        "title": payload.get("title") or "代理流量审计",
        "description": description,
        "command": payload.get("module") or "",
        "cwd": payload.get("cwd") or "",
        "schedule": "",
        "schedule_policy": None,
        "schedule_label": "",
        "next_run_at": None,
        "timeout": None,
        "order": 2,
        "enabled": True,
        "active": running,
        "status": {
            "running": running,
            "state": state,
            "state_label": payload.get("state_label") or state,
            "interval_seconds": interval,
            "db_path": payload.get("db_path"),
            "log_path": payload.get("log_path"),
            "last_sample_at": payload.get("last_sample_at") or "",
            "last_sample_summary": payload.get("last_sample_summary") or "",
            "top_hosts": payload.get("top_hosts") or [],
            "process_count": payload.get("process_count") or 0,
            "pids": payload.get("pids") or [],
            "controllable": True,
        },
        "actions": ["trigger", "stop", "logs", "configure"],
        "raw": payload,
        "schedule_kind": "manual",
        "timeout_policy": "none",
        "timeout_seconds": None,
        "concurrency_scope": "unit",
        "concurrency_key": PROXY_TRAFFIC_AUDIT_SERVICE_KEY,
        "overlap_policy": "replace",
        "queue_key": None,
    }


def _serialize_opencode_proxy_service_item(status: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = dict(status or get_opencode_proxy_status())
    running = bool(payload.get("running"))
    state = str(payload.get("state") or ("running" if running else "stopped"))
    description = " · ".join(
        part
        for part in (
            f"{payload.get('base_url') or ''}",
            "Responses API 代理",
            "DeepSeek / OpenCode Go",
        )
        if part
    )
    return {
        "id": f"builtin:{OPENCODE_PROXY_SERVICE_KEY}",
        "key": OPENCODE_PROXY_SERVICE_KEY,
        "kind": "service",
        "source": "builtin",
        "group_id": "service:default",
        "group_title": "默认服务",
        "title": payload.get("title") or "opencode Go 代理",
        "description": description,
        "command": payload.get("module") or "",
        "cwd": payload.get("cwd") or "",
        "schedule": "",
        "schedule_policy": None,
        "schedule_label": "",
        "next_run_at": None,
        "timeout": None,
        "order": 3,
        "enabled": True,
        "active": running,
        "status": {
            "running": running,
            "state": state,
            "state_label": payload.get("state_label") or state,
            "healthy": bool(payload.get("healthy")),
            "base_url": payload.get("base_url"),
            "host": payload.get("host"),
            "port": payload.get("port"),
            "log_path": payload.get("log_path"),
            "process_count": payload.get("process_count") or 0,
            "pids": payload.get("pids") or [],
            "controllable": True,
        },
        "actions": ["trigger", "stop", "logs"],
        "raw": payload,
        "schedule_kind": "manual",
        "timeout_policy": "none",
        "timeout_seconds": None,
        "concurrency_scope": "unit",
        "concurrency_key": OPENCODE_PROXY_SERVICE_KEY,
        "overlap_policy": "replace",
        "queue_key": None,
    }


def _behavior_tree_service_description(status: dict[str, Any]) -> str:
    parts = [str(status.get("state_label") or "")]
    if status.get("pid"):
        parts.append(f"PID {status.get('pid')}")
    process_count = int(status.get("process_count") or 0)
    if process_count:
        parts.append(f"root {process_count}")
    child_process_count = int(status.get("child_process_count") or 0)
    if child_process_count:
        parts.append(f"descendant {child_process_count}")
    next_run_at = status.get("next_run_at")
    if next_run_at:
        parts.append(f"下次 {next_run_at}")
    heartbeat_age = status.get("heartbeat_age_seconds")
    if isinstance(heartbeat_age, int):
        parts.append(f"心跳 {heartbeat_age}s 前")
    return " · ".join(part for part in parts if part)


def _attendance_behavior_tree_action_metadata() -> dict[str, dict[str, str]]:
    return {
        "labels": {
            "trigger": "启动调度器",
            "stop": "停止调度器",
            "inspect": "查看调度",
            "restart": "重启调度器",
            "reset": "重置状态",
        },
        "descriptions": {
            "trigger": "确保唯一考勤调度器运行；必要时替换旧实例。",
            "stop": "停止当前考勤调度器进程。",
            "inspect": "读取状态文件、日志摘要和下一次调度锚点。",
            "restart": "停止旧调度器后重新拉起唯一实例。",
            "reset": "清空调度状态文件；不会补跑错过的任务。",
        },
        "success_messages": {
            "trigger": "考勤调度器已启动",
            "stop": "考勤调度器已停止",
            "inspect": "已刷新调度摘要",
            "restart": "已重启考勤调度器",
            "reset": "已重置行为树状态",
        },
        "error_messages": {
            "trigger": "启动考勤调度器失败",
            "stop": "停止考勤调度器失败",
            "inspect": "刷新调度摘要失败",
            "restart": "重启考勤调度器失败",
            "reset": "重置行为树状态失败",
        },
    }


def _serialize_attendance_behavior_tree_service_item(status: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = dict(status or get_attendance_behavior_tree_status())
    running = bool(payload.get("running"))
    state = str(payload.get("state") or ("running" if running else "stopped"))
    next_run_at = payload.get("next_run_at")
    action_metadata = _attendance_behavior_tree_action_metadata()
    return {
        "id": f"builtin:{ATTENDANCE_BEHAVIOR_TREE_SERVICE_KEY}",
        "key": ATTENDANCE_BEHAVIOR_TREE_SERVICE_KEY,
        "kind": "service",
        "source": "builtin",
        "group_id": "service:attendance",
        "group_title": "考勤服务",
        "title": payload.get("title") or "考勤行为树",
        "description": _behavior_tree_service_description(payload),
        "command": payload.get("script_path") or "",
        "cwd": payload.get("cwd") or payload.get("root") or "",
        "schedule": "",
        "schedule_policy": None,
        "schedule_label": "",
        "next_run_at": next_run_at,
        "timeout": None,
        "order": 0,
        "enabled": True,
        "active": running,
        "status": {
            "running": running,
            "state": state,
            "state_label": payload.get("state_label") or state,
            "pid": payload.get("pid"),
            "process_count": payload.get("process_count") or 0,
            "child_process_count": payload.get("child_process_count") or 0,
            "total_process_count": payload.get("total_process_count") or payload.get("process_count") or 0,
            "started_at": payload.get("started_at"),
            "next_run_at": next_run_at,
            "last_error": payload.get("last_error") or "",
            "controllable": True,
        },
        "actions": ["trigger", "stop", "logs", "configure", "inspect", "restart", "reset"],
        "action_labels": action_metadata["labels"],
        "action_descriptions": action_metadata["descriptions"],
        "action_success_messages": action_metadata["success_messages"],
        "action_error_messages": action_metadata["error_messages"],
        "raw": payload,
        "schedule_kind": "manual",
        "timeout_policy": "none",
        "timeout_seconds": None,
        "concurrency_scope": "unit",
        "concurrency_key": ATTENDANCE_BEHAVIOR_TREE_SERVICE_KEY,
        "overlap_policy": "replace",
        "queue_key": None,
    }


def _read_json_file(path: Path, default: Any) -> Any:
    try:
        if not path.exists():
            return default
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _get_fanxiu_kernel_scheduler_status() -> dict[str, Any]:
    live_status: dict[str, Any] = {}
    try:
        live_status = fanxiu_kernel_scheduler_status()
    except Exception as exc:
        live_status = {"last_error": str(exc)}
    execution_state = live_status or _read_json_file(fanxiu_kernel_execution_state_path(), {})
    world_facts = _read_json_file(fanxiu_data_annotation_world_facts_path(), {})
    if not isinstance(execution_state, dict):
        execution_state = {}
    if not isinstance(world_facts, dict):
        world_facts = {}
    facts_context = world_facts.get("context") if isinstance(world_facts.get("context"), dict) else {}
    facts_guard = world_facts.get("guard") if isinstance(world_facts.get("guard"), dict) else {}

    current_scene = execution_state.get("current_scene", facts_context.get("current_scene"))
    current_task = execution_state.get("current_task") or facts_context.get("current_task") or ""
    phase = execution_state.get("phase") or facts_context.get("phase") or ""
    message = execution_state.get("message") or facts_context.get("message") or ""
    entry_id = execution_state.get("entry_id") or facts_context.get("entry_id") or ""
    guard_entry_id = execution_state.get("guard_entry_id") or facts_guard.get("entry_id") or ""
    guard_enabled = bool(facts_guard.get("enabled"))
    guard_running = bool(facts_guard.get("running"))
    service_running = bool(execution_state.get("service_running") or facts_context.get("service_running"))
    task_running = bool(execution_state.get("running") or facts_context.get("running"))
    running = service_running
    raw_status = str(execution_state.get("status") or facts_context.get("status") or "")
    if raw_status == "error":
        state = "error"
        state_label = "错误"
    elif task_running:
        state = "running"
        state_label = "运行中"
    elif service_running:
        state = "idle"
        state_label = "常驻"
    elif guard_enabled or guard_running:
        state = "pending"
        state_label = "待恢复"
    else:
        state = "idle"
        state_label = "空闲"
    return {
        "key": FANXIU_KERNEL_SCHEDULER_SERVICE_KEY,
        "title": "凡修 Kernel 调度器",
        "running": running,
        "state": state,
        "state_label": state_label,
        "current_scene": current_scene,
        "entry_id": entry_id,
        "guard_entry_id": guard_entry_id,
        "current_task": current_task,
        "phase": phase,
        "message": message,
        "guard_enabled": guard_enabled,
        "guard_running": guard_running,
        "service_running": service_running,
        "task_running": task_running,
        "updated_at": execution_state.get("updated_at") or facts_context.get("updated_at") or world_facts.get("updated_at"),
        "execution_state_path": os.fspath(fanxiu_kernel_execution_state_path()),
        "world_facts_path": os.fspath(fanxiu_data_annotation_world_facts_path()),
        "route_path": "/fanxiu/kernel-scheduler",
        "logs": execution_state.get("logs") if isinstance(execution_state.get("logs"), list) else [],
    }


def _resolve_kernel_scheduler_entry(session: Session) -> UserDevice:
    status = _get_fanxiu_kernel_scheduler_status()
    entry_candidates = [
        status.get("entry_id"),
        status.get("guard_entry_id"),
    ]
    execution_state = _read_json_file(fanxiu_kernel_execution_state_path(), {})
    if isinstance(execution_state, dict):
        entry_candidates.extend([
            execution_state.get("entry_id"),
            execution_state.get("guard_entry_id"),
        ])
    world_facts = _read_json_file(fanxiu_data_annotation_world_facts_path(), {})
    if isinstance(world_facts, dict):
        context = world_facts.get("context") if isinstance(world_facts.get("context"), dict) else {}
        guard = world_facts.get("guard") if isinstance(world_facts.get("guard"), dict) else {}
        entry_candidates.extend([context.get("entry_id"), guard.get("entry_id")])

    for entry_id in entry_candidates:
        if not entry_id:
            continue
        entry = session.get(UserDevice, str(entry_id))
        if entry is not None and entry.is_active:
            return entry

    stmt = (
        select(UserDevice)
        .where(UserDevice.is_active == True)  # noqa: E712
        .where(UserDevice.mode == "local")
        .order_by(UserDevice.order_index, UserDevice.created_at)
    )
    entry = session.exec(stmt).first()
    if entry is not None:
        return entry
    raise HTTPException(status_code=404, detail="未找到可用于凡修 Kernel 调度器的本地设备入口")


def ensure_fanxiu_kernel_scheduler_managed_service(session: Session) -> dict[str, Any]:
    entry = _resolve_kernel_scheduler_entry(session)
    ensure_fanxiu_kernel_scheduler_service(entry=entry, entry_id=entry.entry_id)
    result: dict[str, Any] = {"status": "started", "service": _get_fanxiu_kernel_scheduler_status()}
    if _fanxiu_doctor_watch_autostart_enabled():
        try:
            result["doctor_watch"] = ensure_doctor_watch_background()
        except Exception as exc:
            result["doctor_watch"] = {"ok": False, "started": False, "error": str(exc)}
    return result


def ensure_fanxiu_kernel_scheduler_service_on_startup() -> dict[str, Any] | None:
    if not _fanxiu_kernel_scheduler_service_enabled():
        return None
    with Session(engine) as session:
        return ensure_fanxiu_kernel_scheduler_managed_service(session)


def _fanxiu_doctor_watch_autostart_enabled() -> bool:
    configured = _env_enabled(os.getenv("FANXIU_DOCTOR_WATCH_AUTOSTART"))
    return True if configured is None else configured


def _local_builtin_service_autostart_enabled(env_name: str, *, default: bool = True) -> bool:
    configured = _env_enabled(os.getenv(env_name))
    return default if configured is None else configured


def ensure_local_builtin_services_on_startup() -> dict[str, Any]:
    results: dict[str, Any] = ensure_subtitle_services()
    # codepc_mf is the sole attendance runtime host.  Its operating-system
    # watchdog keeps CodeYun alive; once CodeYun is available it must ensure
    # the single attendance scheduler is alive as well.  ``ensure`` reuses an
    # existing process, so a backend reload does not become a restart event.
    if is_attendance_behavior_tree_service_enabled():
        try:
            results[ATTENDANCE_BEHAVIOR_TREE_SERVICE_KEY] = ensure_attendance_behavior_tree_service()
        except Exception as exc:
            results[ATTENDANCE_BEHAVIOR_TREE_SERVICE_KEY] = {"status": "error", "error": str(exc)}

    if _local_builtin_service_autostart_enabled("CODEYUN_WATCHDOG_AUTOSTART"):
        try:
            results[CODEYUN_WATCHDOG_SERVICE_KEY] = start_codeyun_watchdog()
        except CodeYunWatchdogError as exc:
            results[CODEYUN_WATCHDOG_SERVICE_KEY] = {"status": "error", "error": str(exc)}

    if _local_builtin_service_autostart_enabled(
        "CODEYUN_PROXY_TRAFFIC_AUDIT_AUTOSTART",
        default=False,
    ):
        try:
            results[PROXY_TRAFFIC_AUDIT_SERVICE_KEY] = start_proxy_traffic_audit()
        except ProxyTrafficAuditError as exc:
            results[PROXY_TRAFFIC_AUDIT_SERVICE_KEY] = {"status": "error", "error": str(exc)}

    if _local_builtin_service_autostart_enabled(
        "CODEYUN_OPENCODE_PROXY_AUTOSTART",
        default=True,
    ):
        try:
            results[OPENCODE_PROXY_SERVICE_KEY] = start_opencode_proxy()
        except OpenCodeProxyError as exc:
            results[OPENCODE_PROXY_SERVICE_KEY] = {"status": "error", "error": str(exc)}

    if _local_builtin_service_autostart_enabled("CODEYUN_CRITICAL_COMMAND_SERVICES_AUTOSTART"):
        from backend.core.services.monitor import ensure_local_critical_command_services

        results["critical-command-services"] = ensure_local_critical_command_services()

    return results


def warm_execution_status_caches_on_startup() -> dict[str, Any]:
    results: dict[str, Any] = {}
    try:
        task_manager.scan_running_tasks()
        results["scan_running_tasks"] = {"status": "ok"}
    except Exception as exc:
        results["scan_running_tasks"] = {"status": "error", "error": str(exc)}

    try:
        with Session(engine) as session:
            _collect_builtin_jobs(session)
        results["builtin_jobs"] = {"status": "ok"}
    except Exception as exc:
        results["builtin_jobs"] = {"status": "error", "error": str(exc)}

    try:
        _collect_builtin_services()
        results["builtin_services"] = {"status": "ok"}
    except Exception as exc:
        results["builtin_services"] = {"status": "error", "error": str(exc)}

    return results


def start_fanxiu_kernel_scheduler_managed_service(*, replace_existing: bool = True) -> dict[str, Any]:
    del replace_existing
    with Session(engine) as session:
        return ensure_fanxiu_kernel_scheduler_managed_service(session)


def stop_fanxiu_kernel_scheduler_current_task(session: Session) -> dict[str, Any]:
    entry = _resolve_kernel_scheduler_entry(session)
    stop_fanxiu_behavior_tree_current_task(entry.entry_id)
    return {"status": "stopped", "service": _get_fanxiu_kernel_scheduler_status()}


def _serialize_fanxiu_task_cell_item(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(job.get("id") or ""),
        "status": str(job.get("status") or ""),
        "task_type": str(job.get("task_type") or ""),
        "label": str(job.get("label") or ""),
        "created_at": job.get("created_at"),
        "started_at": job.get("started_at"),
    }


def _summarize_doctor_watch_latest(payload: dict[str, Any]) -> dict[str, Any]:
    snapshot = payload.get("snapshot") if isinstance(payload.get("snapshot"), dict) else {}
    heartbeat = payload.get("heartbeat") if isinstance(payload.get("heartbeat"), dict) else {}
    maintenance = snapshot.get("maintenance") if isinstance(snapshot.get("maintenance"), dict) else {}
    return {
        "ok": bool(payload.get("ok")),
        "exists": bool(payload.get("exists")),
        "path": str(payload.get("path") or ""),
        "message": str(payload.get("message") or ""),
        "heartbeat": {
            "active": bool(heartbeat.get("active")),
            "updated_at": heartbeat.get("updated_at"),
            "pid": heartbeat.get("pid"),
            "latest_path": heartbeat.get("latest_path"),
        },
        "snapshot": {
            "checked_at": snapshot.get("checked_at"),
            "summary": snapshot.get("summary"),
            "execution": snapshot.get("execution") if isinstance(snapshot.get("execution"), dict) else {},
            "maintenance": {
                "severity": maintenance.get("severity"),
                "summary": maintenance.get("summary"),
                "blocking_count": maintenance.get("blocking_count"),
                "due_task_count": maintenance.get("due_task_count"),
            },
        },
    }


def inspect_fanxiu_kernel_scheduler_service() -> dict[str, Any]:
    status = _get_fanxiu_kernel_scheduler_status()
    return {
        "status": "ok",
        "service": status,
        "kernel": fanxiu_kernel_manager_status(),
        "doctor_watch": _summarize_doctor_watch_latest(read_doctor_watch_latest()),
    }


def restart_attendance_behavior_tree_service() -> dict[str, Any]:
    return start_attendance_behavior_tree_service(replace_existing=True)


def wake_fanxiu_kernel_scheduler_service() -> dict[str, Any]:
    status = _get_fanxiu_kernel_scheduler_status()
    entry_id = str(status.get("entry_id") or status.get("guard_entry_id") or "")
    request = ensure_fanxiu_kernel_scheduler_service(resolve_fanxiu_entry(entry_id), entry_id or None)
    refreshed = _get_fanxiu_kernel_scheduler_status()
    return {
        "status": "ok",
        "action": "wake",
        "request": request,
        "service": refreshed,
    }


def restart_fanxiu_kernel_scheduler_service(*, timeout_seconds: float = 15.0, poll_seconds: float = 0.5) -> dict[str, Any]:
    del poll_seconds
    before = _get_fanxiu_kernel_scheduler_status()
    entry_id = str(before.get("entry_id") or before.get("guard_entry_id") or "")
    restarted = FanxiuKernel(entry_id=entry_id).restart(timeout_seconds=max(1.0, float(timeout_seconds or 15.0)))
    refreshed = _get_fanxiu_kernel_scheduler_status()
    return {
        "status": "ok",
        "action": "restart",
        "kernel_restart": restarted,
        "service": refreshed,
    }


def _fanxiu_kernel_scheduler_description(status: dict[str, Any]) -> str:
    parts = [str(status.get("state_label") or "")]
    current_scene = status.get("current_scene")
    if current_scene is not None:
        parts.append(f"场景 #{current_scene}")
    if status.get("guard_enabled"):
        parts.append("守护开启")
    if status.get("current_task"):
        parts.append(str(status.get("current_task")))
    if status.get("phase"):
        parts.append(str(status.get("phase")))
    if status.get("message"):
        parts.append(str(status.get("message")))
    return " · ".join(part for part in parts if part)


def _fanxiu_kernel_scheduler_action_metadata() -> dict[str, dict[str, str]]:
    return {
        "labels": {
            "trigger": "确保 Kernel",
            "stop": "中断当前 Cell",
            "inspect": "运行诊断",
            "restart": "重启 Kernel",
            "wake": "确保 Kernel",
        },
        "descriptions": {
            "trigger": "确保原生 Jupyter Kernel 存活并已加载凡修框架。",
            "stop": "原生 interrupt 当前 Cell，保留 Kernel namespace。",
            "inspect": "分别读取 Kernel、行为树执行、Scheduler 和 doctor 摘要。",
            "restart": "原生 restart Kernel，清空 namespace 并重新加载凡修框架。",
            "wake": "确保 Kernel 存活；Scheduler 仍在 Kernel 外部。",
        },
        "success_messages": {
            "trigger": "已确保凡修 Kernel 调度器常驻服务",
            "stop": "已请求停止凡修当前任务",
            "inspect": "已刷新运行诊断",
            "restart": "已重启凡修 Kernel 调度器",
            "wake": "已发送行为树唤醒请求",
        },
        "error_messages": {
            "trigger": "确保凡修 Kernel 调度器失败",
            "stop": "停止凡修当前任务失败",
            "inspect": "刷新运行诊断失败",
            "restart": "重启凡修 Kernel 调度器失败",
            "wake": "唤醒凡修 Kernel 调度器失败",
        },
    }


def _serialize_fanxiu_kernel_scheduler_service_item(
    status: dict[str, Any] | None = None,
    *,
    include_logs: bool = False,
) -> dict[str, Any]:
    payload = dict(status or _get_fanxiu_kernel_scheduler_status())
    raw_payload = dict(payload)
    if not include_logs:
        raw_payload.pop("logs", None)
    running = bool(payload.get("running"))
    state = str(payload.get("state") or ("running" if running else "idle"))
    action_metadata = _fanxiu_kernel_scheduler_action_metadata()
    return {
        "id": f"builtin:{FANXIU_KERNEL_SCHEDULER_SERVICE_KEY}",
        "key": FANXIU_KERNEL_SCHEDULER_SERVICE_KEY,
        "kind": "service",
        "source": "builtin",
        "group_id": "service:game",
        "group_title": "游戏服务",
        "title": "凡修 Kernel 调度器",
        "description": _fanxiu_kernel_scheduler_description(payload),
        "command": "CodeYun backend /fanxiu/kernel-scheduler",
        "cwd": "",
        "schedule": "",
        "schedule_policy": None,
        "schedule_label": "",
        "next_run_at": None,
        "timeout": None,
        "order": 0,
        "enabled": True,
        "active": running,
        "status": {
            "running": running,
            "state": state,
            "state_label": payload.get("state_label") or state,
            "current_scene": payload.get("current_scene"),
            "current_task": payload.get("current_task") or "",
            "phase": payload.get("phase") or "",
            "guard_enabled": bool(payload.get("guard_enabled")),
            "guard_running": bool(payload.get("guard_running")),
            "service_running": bool(payload.get("service_running")),
            "task_running": bool(payload.get("task_running")),
            "updated_at": payload.get("updated_at"),
            "execution_state_path": payload.get("execution_state_path") or "",
            "world_facts_path": payload.get("world_facts_path") or "",
            "route_path": payload.get("route_path") or "",
            "last_error": payload.get("last_error") or "",
            "controllable": True,
        },
        "actions": ["trigger", "stop", "logs", "configure", "inspect", "restart", "wake"],
        "action_labels": action_metadata["labels"],
        "action_descriptions": action_metadata["descriptions"],
        "action_success_messages": action_metadata["success_messages"],
        "action_error_messages": action_metadata["error_messages"],
        "raw": raw_payload,
        "schedule_kind": "manual",
        "timeout_policy": "none",
        "timeout_seconds": None,
        "concurrency_scope": "unit",
        "concurrency_key": FANXIU_KERNEL_SCHEDULER_SERVICE_KEY,
        "overlap_policy": "replace",
        "queue_key": None,
    }


def _game_window_service_description(status: dict[str, Any]) -> str:
    parts = [str(status.get("url") or "")]
    target_title = str(status.get("target_title") or "")
    if target_title:
        parts.append(f"窗口 {target_title}")
    if status.get("running"):
        pids = ", ".join(str(pid) for pid in status.get("pids") or [])
        parts.append(f"PID {pids}" if pids else "端口已连接")
    elif status.get("process_count"):
        parts.append("进程不可达")
    else:
        parts.append("独立进程未启动")
    return " · ".join(part for part in parts if part)


def _serialize_game_window_service_item(status: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = dict(status or get_game_window_service_status())
    running = bool(payload.get("running"))
    state = str(payload.get("state") or ("running" if running else "stopped"))
    state_label = str(payload.get("state_label") or ("运行中" if running else "已停止"))
    return {
        "id": f"builtin:{GAME_WINDOW_SERVICE_KEY}",
        "key": GAME_WINDOW_SERVICE_KEY,
        "kind": "service",
        "source": "builtin",
        "group_id": "service:game",
        "group_title": "游戏服务",
        "title": "凡修画面流",
        "description": _game_window_service_description(payload),
        "command": "python -m backend.services.game_window_daemon",
        "cwd": "",
        "schedule": "",
        "schedule_policy": None,
        "schedule_label": "",
        "next_run_at": None,
        "timeout": None,
        "order": 0,
        "enabled": True,
        "active": running,
        "status": {
            "running": running,
            "state": state,
            "state_label": state_label,
            "target_title": payload.get("target_title") or "",
            "url": payload.get("url") or "",
            "host": payload.get("host") or "",
            "port": payload.get("port"),
            "process_count": payload.get("process_count") or 0,
            "pids": payload.get("pids") or [],
            "log_path": payload.get("log_path") or "",
            "last_error": payload.get("last_error") or "",
            "controllable": True,
        },
        "actions": ["trigger", "stop", "logs", "configure"],
        "raw": payload,
        "schedule_kind": "manual",
        "timeout_policy": "none",
        "timeout_seconds": None,
        "concurrency_scope": "unit",
        "concurrency_key": GAME_WINDOW_SERVICE_KEY,
        "overlap_policy": "replace",
        "queue_key": None,
    }


def _serialize_subtitle_service_item(service: SubtitleService) -> dict[str, Any]:
    status = subtitle_service_status(service)
    return {
        "id": f"builtin:{service.key}",
        "key": service.key,
        "kind": "service",
        "source": "builtin",
        "group_id": "service:default",
        "group_title": "默认服务",
        "title": service.title,
        "description": service.description,
        "command": f"python -m {SUBTITLE_DAEMON_MODULE} {service.key}",
        "schedule_label": "",
        "next_run_at": None,
        "enabled": status["enabled"],
        "active": status["running"],
        "status": status,
        "actions": ["trigger", "stop", "logs"],
        "schedule_kind": "manual",
    }


def _build_builtin_service_log_lines(item: dict[str, Any]) -> list[str]:
    if service := SUBTITLE_SERVICES.get(item.get("key")):
        return subtitle_service_log_lines(service)
    if item.get("key") == ATTENDANCE_BEHAVIOR_TREE_SERVICE_KEY:
        return build_attendance_behavior_tree_log_lines()
    if item.get("key") == FANXIU_KERNEL_SCHEDULER_SERVICE_KEY:
        raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
        kernel = fanxiu_kernel_manager_status()
        doctor_watch = _summarize_doctor_watch_latest(read_doctor_watch_latest())
        lines = [
            f"名称：{item.get('title') or item.get('key')}",
            f"状态：{(item.get('status') or {}).get('state_label') or '-'}",
            f"入口：{raw.get('route_path') or '/fanxiu/kernel-scheduler'}",
            f"执行状态文件：{raw.get('execution_state_path') or '-'}",
            f"World Facts：{raw.get('world_facts_path') or '-'}",
            "动作语义：trigger=确保 Kernel 存活；stop=interrupt 当前 Cell；restart=原生重启 Kernel",
            f"Kernel：alive={bool(kernel.get('alive'))} pid={kernel.get('kernel_pid') or '-'} state={kernel.get('execution_state') or '-'}",
            f"Doctor：{doctor_watch.get('snapshot', {}).get('maintenance', {}).get('severity') or '-'} · {doctor_watch.get('message') or '无巡检摘要'}",
        ]
        for job in task_cells[:10]:
            if isinstance(job, dict):
                lines.append(
                    "task cell："
                    f"{job.get('status') or '-'} · "
                    f"{job.get('task_type') or '-'} · "
                    f"{job.get('label') or job.get('id') or '-'}"
                )
        for entry in raw.get("logs") or []:
            if isinstance(entry, dict):
                lines.append(f"{entry.get('time') or ''} {entry.get('kind') or ''} {entry.get('message') or ''}".strip())
        return lines
    if item.get("key") == GAME_WINDOW_SERVICE_KEY:
        return _build_game_window_service_log_lines(item)
    if item.get("key") == CODEYUN_WATCHDOG_SERVICE_KEY:
        return build_codeyun_watchdog_log_lines()
    if item.get("key") == PROXY_TRAFFIC_AUDIT_SERVICE_KEY:
        return build_proxy_traffic_audit_log_lines()
    if item.get("key") == OPENCODE_PROXY_SERVICE_KEY:
        return build_opencode_proxy_log_lines()

    status = item.get("status") or {}
    raw = item.get("raw") or {}
    lines = [
        f"名称：{item.get('title') or item.get('key')}",
        f"状态：{status.get('state_label') or _ocr_state_label(str(status.get('state') or ''))}",
        f"地址：{status.get('url') or raw.get('url') or '-'}",
        f"引擎：{raw.get('engine') or 'paddleocr'}",
        f"运行设备：{raw.get('device') or '-'} · {raw.get('lang') or '-'}",
        f"实例：{status.get('instance_count') or 0}",
        f"识别中：{status.get('active_instance_count') or 0}",
    ]
    pids = status.get("pids") or []
    if pids:
        lines.append(f"PID：{', '.join(str(pid) for pid in pids)}")
    if status.get("log_path"):
        lines.append(f"日志：{status.get('log_path')}")
    idle_timeout = _seconds_label(status.get("idle_timeout_seconds"))
    if idle_timeout:
        lines.append(f"空闲释放：{idle_timeout}")
    acquire_timeout = _seconds_label(status.get("acquire_timeout_seconds"))
    if acquire_timeout:
        lines.append(f"排队等待：{acquire_timeout}")
    lines.extend([
        f"调用：{status.get('call_count') or 0}",
        f"错误：{status.get('error_count') or 0}",
    ])
    if status.get("last_loaded_at"):
        lines.append(f"最近加载：{_format_epoch(status.get('last_loaded_at'))}")
    if status.get("last_used_at"):
        lines.append(f"最近调用：{_format_epoch(status.get('last_used_at'))}")
    if status.get("last_error"):
        lines.extend(["", f"最近错误：{status.get('last_error')}"])
    return lines


def _build_game_window_service_log_lines(item: dict[str, Any]) -> list[str]:
    status = item.get("status") or {}
    raw = item.get("raw") or {}
    lines = [
        f"名称：{item.get('title') or item.get('key')}",
        f"状态：{status.get('state_label') or '-'}",
        f"地址：{status.get('url') or raw.get('url') or '-'}",
        f"窗口标题：{status.get('target_title') or raw.get('target_title') or '-'}",
    ]
    pids = status.get("pids") or []
    if pids:
        lines.append(f"PID：{', '.join(str(pid) for pid in pids)}")
    if status.get("log_path"):
        lines.append(f"日志：{status.get('log_path')}")
    if status.get("last_error"):
        lines.extend(["", f"最近错误：{status.get('last_error')}"])

    processes = raw.get("processes") if isinstance(raw, dict) else None
    if processes:
        lines.append("")
        lines.append("进程：")
        for process in processes[:20]:
            if not isinstance(process, dict):
                continue
            lines.append(
                f"- PID {process.get('pid')} · {process.get('name') or '-'} · "
                f"{process.get('cmdline') or '-'}"
            )

    lines.append("")
    lines.append("这个运行单元只负责守护 codepc_mf 本机的 MuMu/凡修窗口画面流。")
    return lines


def _serialize_command_runtime_item(
    task: TaskModel,
    queue: dict[str, Any] | None = None,
    *,
    status: TaskStatus | None = None,
) -> dict[str, Any]:
    kind = "service"
    group_id, group_title = command_service_group(task)
    policy = resolve_service_policy(task)
    execution_status = status or task_manager.get_task_status(task.id)
    status_payload = _model_dump(execution_status)
    active = bool(status_payload.get("running"))
    next_run_at = _command_next_run_at(task)
    if next_run_at:
        status_payload["next_run_at"] = next_run_at
    status_payload["queued"] = False

    return {
        "id": f"command:{task.id}",
        "key": task.id,
        "kind": kind,
        "source": "command",
        "group_id": group_id,
        "group_title": group_title,
        "title": _command_runtime_title(task),
        "description": task.description,
        "command": task.command,
        "cwd": task.cwd,
        "runtime_kind": kind,
        "schedule": task.schedule,
        "schedule_policy": task.schedule_policy,
        "schedule_state": task.schedule_state,
        "schedule_label": schedule_policy_label(task.schedule_policy) or task.schedule or "",
        "next_run_at": next_run_at,
        "timeout": task.timeout,
        "order": task.order or 0,
        "active": active,
        "status": status_payload,
        "actions": ["start", "stop", "logs", "delete", "reorder"],
        "raw": task.model_dump(),
        **service_policy_payload(policy),
    }


def _serialize_builtin_job_item(item: dict[str, Any]) -> dict[str, Any]:
    category = str(item.get("category") or "默认")
    group_id = f"job:{category}"
    return {
        "id": f"builtin:{item.get('key')}",
        "key": item.get("key"),
        "kind": "job",
        "source": "builtin",
        "group_id": group_id,
        "group_title": category,
        "title": item.get("title") or item.get("key"),
        "description": item.get("description") or "",
        "command": "",
        "cwd": "",
        "schedule": item.get("cron_expression") or "",
        "schedule_policy": item.get("schedule_policy"),
        "schedule_label": item.get("schedule_label") or "",
        "next_run_at": item.get("next_run_at"),
        "timeout": None,
        "order": 0,
        "enabled": bool(item.get("enabled")),
        "active": bool(item.get("active")),
        "status": {
            "running": bool(item.get("active")),
            "enabled": bool(item.get("enabled")),
            "runner_running": bool(item.get("runner_running")),
            "next_run_at": item.get("next_run_at"),
            "latest_run": item.get("latest_run"),
            "retry_policy": item.get("retry_policy"),
            "trigger_warning": item.get("trigger_warning"),
        },
        "actions": ["trigger", "toggle", "delete", "reset_schedule"],
        "raw": item,
        **job_policy_payload(),
    }


def _build_builtin_jobs_status(session: Session) -> dict[str, Any]:
    from backend.core.jobs.management import get_background_task_status

    status = get_background_task_status(session)
    payload = status.model_dump() if hasattr(status, "model_dump") else dict(status)
    items = [
        _serialize_builtin_job_item(item)
        for item in payload.get("tasks", [])
        if isinstance(item, dict)
    ]
    result = {
        "items": items,
        "queue": payload.get("queue"),
        "runner_running": payload.get("runner_running"),
        "next_wake_at": payload.get("next_wake_at"),
        "runner_error": payload.get("runner_error"),
    }
    return result


def _refresh_builtin_jobs_status_cache(expected_cached_at: float) -> None:
    global _builtin_jobs_status_cache, _builtin_jobs_status_refreshing
    try:
        with Session(engine) as session:
            result = _build_builtin_jobs_status(session)
        with _builtin_jobs_status_refresh_lock:
            if (
                _builtin_jobs_status_cache is not None
                and _builtin_jobs_status_cache[0] == expected_cached_at
            ):
                _builtin_jobs_status_cache = (time.monotonic(), copy.deepcopy(result))
    finally:
        with _builtin_jobs_status_refresh_lock:
            _builtin_jobs_status_refreshing = False


def _schedule_builtin_jobs_status_refresh(expected_cached_at: float) -> None:
    global _builtin_jobs_status_refreshing
    with _builtin_jobs_status_refresh_lock:
        if _builtin_jobs_status_refreshing:
            return
        _builtin_jobs_status_refreshing = True
    threading.Thread(
        target=_refresh_builtin_jobs_status_cache,
        args=(expected_cached_at,),
        name="runtime-jobs-status-refresh",
        daemon=True,
    ).start()


def _collect_builtin_jobs(session: Session) -> dict[str, Any]:
    global _builtin_jobs_status_cache
    now = time.monotonic()
    if _builtin_jobs_status_cache is not None:
        cached_at, cached_payload = _builtin_jobs_status_cache
        if now - cached_at > _BUILTIN_JOBS_STATUS_CACHE_TTL_SECONDS:
            _schedule_builtin_jobs_status_refresh(cached_at)
        return copy.deepcopy(cached_payload)

    result = _build_builtin_jobs_status(session)
    _builtin_jobs_status_cache = (now, copy.deepcopy(result))
    return result


def _build_builtin_services_status(
    enabled_signature: tuple[bool, bool, bool],
) -> dict[str, Any]:
    items = [
        _serialize_ocr_service_item(get_ocr_service_status()),
        _serialize_codeyun_watchdog_service_item(),
        _serialize_proxy_traffic_audit_service_item(),
        _serialize_opencode_proxy_service_item(),
        *(_serialize_subtitle_service_item(service) for service in SUBTITLE_SERVICES.values()),
    ]
    if enabled_signature[0]:
        items.append(_serialize_attendance_behavior_tree_service_item())
    if enabled_signature[1]:
        items.append(_serialize_fanxiu_kernel_scheduler_service_item())
    if enabled_signature[2]:
        items.append(_serialize_game_window_service_item())
    return {"items": items}


def _refresh_builtin_services_status_cache(
    expected_cached_at: float,
    enabled_signature: tuple[bool, bool, bool],
) -> None:
    global _builtin_services_status_cache, _builtin_services_status_refreshing
    try:
        payload = _build_builtin_services_status(enabled_signature)
        with _builtin_services_status_refresh_lock:
            if (
                _builtin_services_status_cache is not None
                and _builtin_services_status_cache[0] == expected_cached_at
                and _builtin_services_status_cache[1] == enabled_signature
            ):
                _builtin_services_status_cache = (
                    time.monotonic(),
                    enabled_signature,
                    payload,
                )
    finally:
        with _builtin_services_status_refresh_lock:
            _builtin_services_status_refreshing = False


def _schedule_builtin_services_status_refresh(
    expected_cached_at: float,
    enabled_signature: tuple[bool, bool, bool],
) -> None:
    global _builtin_services_status_refreshing
    with _builtin_services_status_refresh_lock:
        if _builtin_services_status_refreshing:
            return
        _builtin_services_status_refreshing = True
    threading.Thread(
        target=_refresh_builtin_services_status_cache,
        args=(expected_cached_at, enabled_signature),
        name="runtime-services-status-refresh",
        daemon=True,
    ).start()


def _collect_builtin_services() -> dict[str, Any]:
    global _builtin_services_status_cache
    now = time.monotonic()
    enabled_signature = (
        is_attendance_behavior_tree_service_enabled(),
        _fanxiu_kernel_scheduler_service_enabled(),
        _fanxiu_game_window_service_enabled(),
    )
    if _builtin_services_status_cache is not None:
        cached_at, cached_signature, cached_payload = _builtin_services_status_cache
        if (
            cached_signature == enabled_signature
        ):
            if now - cached_at > _BUILTIN_SERVICES_STATUS_CACHE_TTL_SECONDS:
                _schedule_builtin_services_status_refresh(cached_at, enabled_signature)
            return {
                "items": [dict(item) for item in cached_payload.get("items", [])],
            }

    payload = _build_builtin_services_status(enabled_signature)
    _builtin_services_status_cache = (now, enabled_signature, payload)
    return {
        "items": [dict(item) for item in payload["items"]],
    }


def _compact_runtime_item_for_status_list(item: dict[str, Any]) -> dict[str, Any]:
    compacted = dict(item)
    compacted.pop("policy", None)

    if compacted.get("source") != "builtin":
        return compacted

    compacted["raw"] = {}
    status = compacted.get("status")
    if isinstance(status, dict):
        compacted_status = dict(status)
        compacted_status.pop("latest_run", None)
        compacted_status.pop("retry_policy", None)
        compacted_status.pop("trigger_warning", None)
        compacted["status"] = compacted_status
    return compacted


def build_execution_status(session: Session, device_id: str | None = None) -> dict[str, Any]:
    target_device_id = device_id or get_device_id()
    local_device_id = get_device_id()
    runtime_device = device_manager.get_device(target_device_id)

    if target_device_id == local_device_id:
        task_manager.scan_running_tasks()

    stmt = (
        select(TaskModel)
        .where(TaskModel.device_id == target_device_id)
        .order_by(TaskModel.order, TaskModel.created_at)
    )
    builtin = _collect_builtin_jobs(session) if target_device_id == local_device_id else {
        "items": [],
        "queue": None,
        "runner_running": False,
        "next_wake_at": None,
        "runner_error": None,
    }
    builtin_services = _collect_builtin_services() if target_device_id == local_device_id else {"items": []}
    queue = builtin["queue"] if target_device_id == local_device_id else None
    command_items = [
        _serialize_command_runtime_item(
            task,
            queue=queue,
            status=runtime_device.get_task_status(task.id) if runtime_device else None,
        )
        for task in session.exec(stmt).all()
        if str(task.runtime_kind or "service").strip().lower() == "service"
        and not (target_device_id == local_device_id and is_legacy_codeyun_service(task))
    ]

    items = [
        _compact_runtime_item_for_status_list(item)
        for item in command_items + builtin_services["items"] + builtin["items"]
    ]
    runtime_queue = _enrich_runtime_queue(builtin["queue"], items) if target_device_id == local_device_id else None
    group_by_id: dict[str, dict[str, Any]] = {}
    for item in items:
        group_by_id[item["group_id"]] = _runtime_group(item["kind"], item["group_id"], item["group_title"])

    return {
        "device_id": target_device_id,
        "device": runtime_device.to_dict() if runtime_device else {"id": target_device_id, "name": target_device_id},
        "groups": sorted(group_by_id.values(), key=lambda group: (group["kind"], group["title"])),
        "items": items,
        "queue": runtime_queue,
        "runner_running": builtin["runner_running"],
        "next_wake_at": builtin["next_wake_at"],
        "runner_error": builtin["runner_error"],
    }


def get_runtime_item_logs(
    source: str,
    item_key: str,
    session: Session | None,
    limit: int = 500,
    device_id: str | None = None,
) -> dict[str, Any]:
    normalized_source = str(source or "").strip()
    normalized_key = str(item_key or "").strip()
    if not normalized_key:
        raise HTTPException(status_code=404, detail="运行单元不存在")

    if normalized_source == "command":
        if session is None:
            with Session(engine) as owned_session:
                return get_runtime_item_logs(
                    normalized_source,
                    normalized_key,
                    owned_session,
                    limit,
                    device_id=device_id,
                )
        task = session.get(TaskModel, normalized_key)
        if task is None or (device_id and task.device_id != device_id):
            raise HTTPException(status_code=404, detail="运行单元不存在")
        queue = background_task_queue.snapshot()
        runtime_device = device_manager.get_device(task.device_id)
        item = _serialize_command_runtime_item(
            task,
            queue=queue,
            status=runtime_device.get_task_status(task.id) if runtime_device else None,
        )
        queue_name = _runtime_queue_name_for_item(item)
        records = _queue_records_for_name(_enrich_runtime_queue(queue, [item]), queue_name, limit)
        return {
            "source": "command",
            "key": normalized_key,
            "kind": item.get("kind"),
            "title": item.get("title"),
            "description": item.get("description") or "",
            "command": item.get("command") or "",
            "cwd": item.get("cwd") or "",
            "schedule": item.get("schedule") or "",
            "schedule_label": item.get("schedule_label") or "",
            "next_run_at": item.get("next_run_at"),
            "timeout": item.get("timeout"),
            "status": item.get("status") or {},
            "action_labels": item.get("action_labels") or {},
            "action_descriptions": item.get("action_descriptions") or {},
            "action_success_messages": item.get("action_success_messages") or {},
            "action_error_messages": item.get("action_error_messages") or {},
            "records": records,
            "logs": task_manager.get_logs(normalized_key, limit),
        }

    if normalized_source == "builtin":
        if device_id and device_id != get_device_id():
            raise HTTPException(status_code=404, detail="运行单元不存在")
        builtin_services = _collect_builtin_services()
        service_item = next(
            (item for item in builtin_services.get("items", []) if item.get("key") == normalized_key),
            None,
        )
        if service_item is not None and normalized_key == FANXIU_KERNEL_SCHEDULER_SERVICE_KEY:
            service_item = _serialize_fanxiu_kernel_scheduler_service_item(include_logs=True)
        if service_item is not None:
            return {
                "source": "builtin",
                "key": normalized_key,
                "kind": service_item.get("kind"),
                "title": service_item.get("title"),
                "description": service_item.get("description") or "",
                "command": service_item.get("command") or "",
                "cwd": service_item.get("cwd") or "",
                "schedule": service_item.get("schedule") or "",
                "schedule_label": service_item.get("schedule_label") or "",
                "next_run_at": service_item.get("next_run_at"),
                "timeout": service_item.get("timeout"),
                "status": service_item.get("status") or {},
                "action_labels": service_item.get("action_labels") or {},
                "action_descriptions": service_item.get("action_descriptions") or {},
                "action_success_messages": service_item.get("action_success_messages") or {},
                "action_error_messages": service_item.get("action_error_messages") or {},
                "records": [],
                "logs": _build_builtin_service_log_lines(service_item),
            }
        if session is None:
            with Session(engine) as owned_session:
                return get_runtime_item_logs(
                    normalized_source,
                    normalized_key,
                    owned_session,
                    limit,
                    device_id=device_id,
                )
        builtin = _collect_builtin_jobs(session)
        items = (builtin_services.get("items") or []) + (builtin.get("items") or [])
        item = next((item for item in items if item.get("key") == normalized_key), None)
        if item is None:
            raise HTTPException(status_code=404, detail="运行单元不存在")
        queue = _enrich_runtime_queue(builtin.get("queue"), [item])
        records = _queue_records_for_name(queue, normalized_key, limit)
        return {
            "source": "builtin",
            "key": normalized_key,
            "kind": item.get("kind"),
            "title": item.get("title"),
            "description": item.get("description") or "",
            "command": item.get("command") or "",
            "cwd": item.get("cwd") or "",
            "schedule": item.get("schedule") or "",
            "schedule_label": item.get("schedule_label") or "",
            "next_run_at": item.get("next_run_at"),
            "timeout": item.get("timeout"),
            "status": item.get("status") or {},
            "action_labels": item.get("action_labels") or {},
            "action_descriptions": item.get("action_descriptions") or {},
            "action_success_messages": item.get("action_success_messages") or {},
            "action_error_messages": item.get("action_error_messages") or {},
            "records": records,
            "logs": (
                _build_builtin_service_log_lines(item)
                if item.get("kind") == "service"
                else build_public_frontend_deploy_log_lines()
                if normalized_key == PUBLIC_FRONTEND_DEPLOY_TASK_KEY
                else _build_builtin_runtime_log_lines(item, records)
            ),
        }

    raise HTTPException(status_code=400, detail="不支持的运行单元来源")


def trigger_builtin_runtime_job(task_key: str, session: Session) -> dict[str, Any]:
    from backend.core.jobs.management import trigger_background_task

    _invalidate_builtin_jobs_status_cache()
    result = trigger_background_task(task_key, session=session)
    return result.model_dump() if hasattr(result, "model_dump") else dict(result)


def list_builtin_runtime_job_catalog(session: Session) -> dict[str, Any]:
    from backend.core.jobs.management import get_background_task_catalog

    result = get_background_task_catalog(session=session)
    return result.model_dump() if hasattr(result, "model_dump") else dict(result)


def add_builtin_runtime_job(task_key: str) -> dict[str, Any]:
    from backend.core.jobs.management import add_background_task

    _invalidate_builtin_jobs_status_cache()
    return add_background_task(task_key)


def trigger_builtin_runtime_item(task_key: str, session: Session) -> dict[str, Any]:
    normalized_key = str(task_key or "").strip()
    _invalidate_builtin_services_status_cache()
    if service := SUBTITLE_SERVICES.get(normalized_key):
        try:
            return start_subtitle_service(service)
        except OSError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
    if normalized_key == BUILTIN_OCR_SERVICE_KEY:
        try:
            return start_ocr_service(replace_existing=False)
        except OcrPreviewError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
    if normalized_key == CODEYUN_WATCHDOG_SERVICE_KEY:
        try:
            return start_codeyun_watchdog()
        except CodeYunWatchdogError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
    if normalized_key == PROXY_TRAFFIC_AUDIT_SERVICE_KEY:
        try:
            return start_proxy_traffic_audit()
        except ProxyTrafficAuditError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
    if normalized_key == OPENCODE_PROXY_SERVICE_KEY:
        try:
            return start_opencode_proxy()
        except OpenCodeProxyError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
    if normalized_key == GAME_WINDOW_SERVICE_KEY:
        if not _fanxiu_game_window_service_enabled():
            raise HTTPException(status_code=404, detail="凡修画面流未在当前机器启用")
        try:
            return start_game_window_service(replace_existing=False)
        except GameWindowServiceError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
    if normalized_key == ATTENDANCE_BEHAVIOR_TREE_SERVICE_KEY:
        if not is_attendance_behavior_tree_service_enabled():
            raise HTTPException(status_code=404, detail=_ATTENDANCE_BEHAVIOR_TREE_HOST_HINT)
        try:
            return start_attendance_behavior_tree_service(replace_existing=True)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
    if normalized_key == FANXIU_KERNEL_SCHEDULER_SERVICE_KEY:
        if not _fanxiu_kernel_scheduler_service_enabled():
            raise HTTPException(status_code=404, detail=_FANXIU_KERNEL_SCHEDULER_HOST_HINT)
        return ensure_fanxiu_kernel_scheduler_managed_service(session)
    return trigger_builtin_runtime_job(normalized_key, session)


def trigger_command_runtime_item(task_key: str, session: Session) -> dict[str, Any]:
    task = session.get(TaskModel, task_key)
    if task is None:
        raise HTTPException(status_code=404, detail="运行单元不存在")
    if task.device_id == get_device_id() and is_legacy_codeyun_service(task):
        raise HTTPException(status_code=404, detail="旧 CodeYun 命令任务已停用，请使用命令行 uv run dev.py 启动主程序")
    if str(task.runtime_kind or "service").strip().lower() != "service":
        raise HTTPException(status_code=400, detail="命令作业已移除；请注册进程内 JobDefinition")
    policy = resolve_service_policy(task)
    return task_manager.start_task(
        task_key,
        replace_running=policy.overlap_policy == "replace",
        trigger_reason="manual_runtime",
    )


def stop_command_runtime_item(task_key: str, session: Session) -> dict[str, Any]:
    task = session.get(TaskModel, task_key)
    if task is None:
        raise HTTPException(status_code=404, detail="运行单元不存在")
    if task.device_id == get_device_id() and is_legacy_codeyun_service(task):
        raise HTTPException(status_code=404, detail="旧 CodeYun 命令任务已停用，请使用运行页的 CodeYun 本机守护项管理兜底守护")
    if str(task.runtime_kind or "service").strip().lower() != "service":
        raise HTTPException(status_code=400, detail="命令作业已移除；请注册进程内 JobDefinition")
    return task_manager.stop_task(task_key)


def stop_builtin_runtime_item(task_key: str) -> dict[str, Any]:
    normalized_key = str(task_key or "").strip()
    _invalidate_builtin_services_status_cache()
    if service := SUBTITLE_SERVICES.get(normalized_key):
        return stop_subtitle_service(service)
    if normalized_key == BUILTIN_OCR_SERVICE_KEY:
        return stop_ocr_service()
    if normalized_key == CODEYUN_WATCHDOG_SERVICE_KEY:
        return stop_codeyun_watchdog()
    if normalized_key == PROXY_TRAFFIC_AUDIT_SERVICE_KEY:
        return stop_proxy_traffic_audit()
    if normalized_key == OPENCODE_PROXY_SERVICE_KEY:
        return stop_opencode_proxy()
    if normalized_key == GAME_WINDOW_SERVICE_KEY:
        if not _fanxiu_game_window_service_enabled():
            raise HTTPException(status_code=404, detail="凡修画面流未在当前机器启用")
        return stop_game_window_service()
    if normalized_key == ATTENDANCE_BEHAVIOR_TREE_SERVICE_KEY:
        if not is_attendance_behavior_tree_service_enabled():
            raise HTTPException(status_code=404, detail=_ATTENDANCE_BEHAVIOR_TREE_HOST_HINT)
        return stop_attendance_behavior_tree_service()
    if normalized_key == FANXIU_KERNEL_SCHEDULER_SERVICE_KEY:
        if not _fanxiu_kernel_scheduler_service_enabled():
            raise HTTPException(status_code=404, detail="凡修 Kernel 调度器未在当前机器启用")
        with Session(engine) as session:
            return stop_fanxiu_kernel_scheduler_current_task(session)
    raise HTTPException(status_code=400, detail="该内置运行单元不支持停止")


def run_builtin_runtime_item_action(task_key: str, action_key: str) -> dict[str, Any]:
    normalized_key = str(task_key or "").strip()
    action = str(action_key or "").strip().lower()
    _invalidate_builtin_services_status_cache()
    if normalized_key == ATTENDANCE_BEHAVIOR_TREE_SERVICE_KEY:
        if not is_attendance_behavior_tree_service_enabled():
            raise HTTPException(status_code=404, detail=_ATTENDANCE_BEHAVIOR_TREE_HOST_HINT)
        if action == "inspect":
            return show_attendance_behavior_tree_schedule(limit=20)
        if action == "restart":
            return restart_attendance_behavior_tree_service()
        if action == "reset":
            return reset_attendance_behavior_tree_state()
        raise HTTPException(status_code=400, detail="该运行单元不支持此动作")
    if normalized_key == FANXIU_KERNEL_SCHEDULER_SERVICE_KEY:
        if not _fanxiu_kernel_scheduler_service_enabled():
            raise HTTPException(status_code=404, detail=_FANXIU_KERNEL_SCHEDULER_HOST_HINT)
        if action == "inspect":
            return inspect_fanxiu_kernel_scheduler_service()
        if action == "restart":
            return restart_fanxiu_kernel_scheduler_service()
        if action == "wake":
            return wake_fanxiu_kernel_scheduler_service()
        raise HTTPException(status_code=400, detail="该运行单元不支持此动作")
    raise HTTPException(status_code=400, detail="该运行单元不支持扩展动作")


def configure_builtin_runtime_item_autostart(task_key: str, enabled: bool) -> dict[str, Any]:
    normalized_key = str(task_key or "").strip()
    if normalized_key != CODEYUN_WATCHDOG_SERVICE_KEY:
        raise HTTPException(status_code=400, detail="该运行单元不支持开机自启配置")
    _invalidate_builtin_services_status_cache()
    try:
        return enable_codeyun_watchdog_startup() if enabled else disable_codeyun_watchdog_startup()
    except CodeYunWatchdogError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def toggle_builtin_runtime_job(task_key: str, enabled: bool, session: Session) -> dict[str, Any]:
    from backend.core.jobs.management import BackgroundTaskToggleRequest, toggle_background_task

    _invalidate_builtin_jobs_status_cache()
    return toggle_background_task(
        task_key,
        BackgroundTaskToggleRequest(enabled=enabled),
        session=session,
    )


def configure_builtin_runtime_job_schedule(
    task_key: str,
    schedule_policy: dict[str, Any] | None,
    session: Session,
    *,
    next_run_at: str | None = None,
    next_run_at_provided: bool = False,
) -> dict[str, Any]:
    from backend.core.jobs.management import BackgroundTaskScheduleRequest, configure_background_task_schedule

    _invalidate_builtin_jobs_status_cache()
    payload: dict[str, Any] = {"schedule_policy": schedule_policy}
    if next_run_at_provided:
        payload["next_run_at"] = next_run_at
    return configure_background_task_schedule(
        task_key,
        BackgroundTaskScheduleRequest(**payload),
        session=session,
    )


def delete_builtin_runtime_job(task_key: str) -> dict[str, Any]:
    from backend.core.jobs.management import delete_background_task

    _invalidate_builtin_jobs_status_cache()
    return delete_background_task(task_key)


def delete_builtin_runtime_queue_task(task_id: str) -> dict[str, Any]:
    from backend.core.jobs.management import delete_background_queue_task

    _invalidate_builtin_jobs_status_cache()
    return delete_background_queue_task(task_id)


def reset_builtin_runtime_job_schedule(task_key: str) -> dict[str, Any]:
    from backend.core.jobs.management import reset_managed_job_schedule

    _invalidate_builtin_jobs_status_cache()
    return reset_managed_job_schedule(task_key)


def ensure_builtin_source(source: str) -> None:
    if source != "builtin":
        raise HTTPException(status_code=400, detail="该操作仅支持内置作业")

