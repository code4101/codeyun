"""微信归档同步任务的应用编排与兼容状态唯一所有者。

HTTP 和 Scheduler 通过本模块提交，Local Job 直接执行。任务去重、资源互斥与
持久执行状态归 Local Job；进程内最近结果仅作原状态接口的回退，不替代持久状态。
归档路径、连接与状态统计归 wechat_archive_storage；实际同步沿用外部归档引擎，
账单增量仍调用 Freebill 公共接口。本模块不启动监听器或调度器。
保留旧队列任务的 legacy 模式执行兼容；新提交仍仅允许原数据库同步入口。
HTTPException 暂保留原类型与状态码，兼容旧调用方和 Scheduler 的 409 跳过逻辑。
"""
from __future__ import annotations

import os
import time
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from backend.core.jobs.local_runtime import (
    find_active_local_job_run,
    list_local_job_runs,
    serialize_local_job_run,
    submit_local_job_once,
)
from backend.core.messaging.wechat_archive_storage import (
    _archive_status_payload,
    _open_wechat_db_storage,
    _settings_archive_db_path,
)

WECHAT_ARCHIVE_SYNC_TASK_NAME = "wechat_archive_incremental_sync"
_WECHAT_ARCHIVE_LAST_SYNC_RESULT: dict[str, Any] | None = None


class WeChatArchiveSyncStartRequest(BaseModel):
    mode: Literal["incremental", "latest", "history", "history_clearance", "full"] = "incremental"
    chat_name: str | None = Field(default=None, max_length=120)
    chat_names: list[str] | None = None
    max_runtime: int = Field(default=90, ge=5, le=3600)
    max_chats: int = Field(default=6, ge=1, le=50)
    max_scrolls_total: int = Field(default=8, ge=0, le=10000)
    max_scrolls_per_chat: int = Field(default=1, ge=0, le=1000)
    exact: bool = True
    save_media: bool = False


def _chat_names_from_payload(payload: WeChatArchiveSyncStartRequest) -> list[str] | None:
    names: list[str] = []
    if payload.chat_name and payload.chat_name.strip():
        names.append(payload.chat_name.strip())
    if payload.chat_names:
        names.extend(name.strip() for name in payload.chat_names if name and name.strip())
    deduped = list(dict.fromkeys(names))
    return deduped or None


def _is_wechat_sync_task(snapshot: dict[str, Any] | None) -> bool:
    return bool(snapshot and snapshot.get("name") == WECHAT_ARCHIVE_SYNC_TASK_NAME)


def _queue_has_wechat_sync_task() -> bool:
    return find_active_local_job_run("archive.wechat-sync") is not None


def _wechat_local_run_as_queue_item(run) -> dict[str, Any]:
    payload = serialize_local_job_run(run)
    status_map = {
        "queued": "pending",
        "running": "running",
        "succeeded": "completed",
        "cancelled": "cancelled",
        "interrupted": "failed",
    }
    return {
        **payload,
        "task_id": run.id,
        "name": WECHAT_ARCHIVE_SYNC_TASK_NAME,
        "status": status_map.get(run.status, run.status),
        "metadata": {
            "mode": (run.input_json or {}).get("mode"),
            "save_media": (run.input_json or {}).get("save_media"),
        },
    }


def _wechat_sync_queue_projection() -> dict[str, Any]:
    runs = [run for run in list_local_job_runs(limit=50) if run.job_type == "archive.wechat-sync"]
    active = next((run for run in runs if run.status in {"queued", "running"}), None)
    recent = [
        _wechat_local_run_as_queue_item(run)
        for run in runs
        if run.status not in {"queued", "running"}
    ][:10]
    return {
        "running": _wechat_local_run_as_queue_item(active) if active and active.status == "running" else None,
        "pending": [_wechat_local_run_as_queue_item(active)] if active and active.status == "queued" else [],
        "recent": recent,
    }


def _latest_wechat_sync_queue_run(queue: dict[str, Any]) -> dict[str, Any] | None:
    for item in queue.get("recent") or []:
        if _is_wechat_sync_task(item):
            return item
    if _is_wechat_sync_task(queue.get("running")):
        return queue.get("running")
    return None


def _run_wechat_archive_sync_job(payload: dict[str, Any]) -> dict[str, Any]:
    global _WECHAT_ARCHIVE_LAST_SYNC_RESULT

    from pyxllib.autogui.wechat_archive import WeChatArchive

    started_at = time.time()
    db_path = _settings_archive_db_path()
    archive = WeChatArchive(db_path)
    mode = payload.get("mode") or "incremental"
    chat_names = payload.get("chat_names")

    if mode == "full":
        if not chat_names:
            raise ValueError("full sync requires chat_name")
        result = archive.full_chat(
            chat_names[0],
            exact=bool(payload.get("exact", True)),
            save_media=bool(payload.get("save_media", False)),
        )
    elif mode == "history_clearance":
        result = archive.sync_history_clearance(
            chat_name=chat_names[0] if chat_names else None,
            max_runtime=payload.get("max_runtime", 1800),
            max_scrolls=payload.get("max_scrolls_total", 200),
            exact=bool(payload.get("exact", True)),
            save_media=bool(payload.get("save_media", False)),
        )
    elif mode == "history":
        result = archive.sync_incremental(
            chat_names=chat_names,
            max_runtime=payload.get("max_runtime", 90),
            max_chats=payload.get("max_chats", 6),
            max_scrolls_total=payload.get("max_scrolls_total", 8),
            max_scrolls_per_chat=payload.get("max_scrolls_per_chat", 1),
            sync_latest=False,
            backfill_history=True,
            exact=bool(payload.get("exact", True)),
            save_media=bool(payload.get("save_media", False)),
        )
    elif mode == "latest":
        result = archive.sync_incremental(
            chat_names=chat_names,
            max_runtime=payload.get("max_runtime", 90),
            max_chats=payload.get("max_chats", 6),
            max_scrolls_total=0,
            max_scrolls_per_chat=0,
            sync_latest=True,
            backfill_history=False,
            exact=bool(payload.get("exact", True)),
            save_media=bool(payload.get("save_media", False)),
        )
    else:
        result = archive.sync_incremental(
            chat_names=chat_names,
            max_runtime=payload.get("max_runtime", 90),
            max_chats=payload.get("max_chats", 6),
            max_scrolls_total=payload.get("max_scrolls_total", 8),
            max_scrolls_per_chat=payload.get("max_scrolls_per_chat", 1),
            exact=bool(payload.get("exact", True)),
            save_media=bool(payload.get("save_media", False)),
        )

    _WECHAT_ARCHIVE_LAST_SYNC_RESULT = {
        "mode": mode,
        "started_at": started_at,
        "finished_at": time.time(),
        "payload": payload,
        "result": result,
    }
    return _WECHAT_ARCHIVE_LAST_SYNC_RESULT


def _run_wechat_db_live_sync_job(payload: dict[str, Any]) -> dict[str, Any]:
    global _WECHAT_ARCHIVE_LAST_SYNC_RESULT

    started_at = time.time()
    storage = _open_wechat_db_storage()
    result = storage.sync_from_live(export_media=bool(payload.get("save_media", True)))
    from backend.core.freebill.wechat_local_db import sync_wechat_local_db_to_freebill

    freebill_result = sync_wechat_local_db_to_freebill(
        db_storage_root=storage.root,
        refresh_source=False,
    )
    _WECHAT_ARCHIVE_LAST_SYNC_RESULT = {
        "mode": payload.get("mode") or "db_storage_live",
        "started_at": started_at,
        "finished_at": time.time(),
        "payload": payload,
        "result": result,
        "freebill": freebill_result,
    }
    return _WECHAT_ARCHIVE_LAST_SYNC_RESULT


def _enqueue_wechat_archive_sync(payload: dict[str, Any]) -> str:
    if _queue_has_wechat_sync_task():
        raise HTTPException(status_code=409, detail="微信归档同步任务已在队列中")
    run, _created = submit_local_job_once(job_type="archive.wechat-sync", payload=payload)
    return run.id


def _enqueue_wechat_db_live_sync(payload: dict[str, Any] | None = None) -> str:
    task_payload = {
        "mode": "db_storage_live",
        "save_media": True,
        **(payload or {}),
    }
    if _queue_has_wechat_sync_task():
        raise HTTPException(status_code=409, detail="微信数据库同步任务已在队列中")
    run, _created = submit_local_job_once(job_type="archive.wechat-sync", payload=task_payload)
    return run.id


def get_wechat_archive_sync_plan(
    max_chats: int = 12,
    chat_name: str | None = None,
    kind: Literal['incremental', 'history'] = 'incremental',
):
    db_path = _settings_archive_db_path()
    if not db_path.exists():
        return {"items": [], "db_path": os.fspath(db_path)}

    try:
        from pyxllib.autogui.wechat_archive import WeChatArchive

        archive = WeChatArchive(db_path)
        if kind == "history":
            items = archive.plan_history_chats(
                manual_chat_names=[chat_name] if chat_name else None,
                limit=max_chats,
            )
        else:
            items = archive.plan_sync_chats(
                manual_chat_names=[chat_name] if chat_name else None,
                limit=max_chats,
            )
        return {"items": items, "db_path": os.fspath(db_path)}
    except Exception as exc:
        raise HTTPException(status_code=502, detail="微信归档同步计划生成失败：{}".format(exc)) from exc


def get_wechat_archive_sync_status():
    queue = _wechat_sync_queue_projection()
    latest_queue_run = _latest_wechat_sync_queue_run(queue)
    return {
        "active": _queue_has_wechat_sync_task(),
        "queue": queue,
        "latest_queue_run": latest_queue_run,
        "latest_result": (latest_queue_run or {}).get("result") or _WECHAT_ARCHIVE_LAST_SYNC_RESULT,
        "status": _archive_status_payload(),
    }


def start_wechat_archive_sync(
    payload: WeChatArchiveSyncStartRequest,
):
    if payload.mode in {"history", "history_clearance", "full"}:
        raise HTTPException(status_code=410, detail="旧版微信 GUI 采集同步已停用，请使用纯数据库同步。")
    chat_names = _chat_names_from_payload(payload)
    if payload.mode == "latest" and payload.chat_name and not chat_names:
        raise HTTPException(status_code=400, detail="会话名不能为空")

    task_payload = payload.model_dump()
    task_payload["chat_names"] = chat_names
    task_id = _enqueue_wechat_db_live_sync({
        "mode": "db_storage_live",
        "requested_mode": payload.mode,
        "chat_names": chat_names,
        "save_media": payload.save_media,
    })
    return {
        "queued": True,
        "queue_task_id": task_id,
        "task_name": WECHAT_ARCHIVE_SYNC_TASK_NAME,
        "sync_status": get_wechat_archive_sync_status(),
    }
