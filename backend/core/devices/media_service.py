"""Device media task application shared by HTTP and Local Job.

Owns local/remote orchestration, remote heartbeat/fallback and task projection.
Filesystem scanning/snapshots remain in core.resources.filesystem_media; metadata
belongs to devices.file_cover; Local Job owns queue/resource exclusion and result
storage. This module creates no background service or second media cache on import.
Remote errors, 404 sync fallback and polling semantics preserve the existing API.
"""
import time
from typing import Any, Dict, Optional
from fastapi import HTTPException
from sqlmodel import Session
from backend.db import engine
from backend.models import User, UserDevice
from backend.core.devices.access import get_entry_or_404 as _get_entry_or_404
from backend.core.devices.files import resolve_device_file_identity as _resolve_device_file_identity
from backend.core.devices.file_cover import DeviceFileMetadataSnapshot, upsert_device_file_metadata_batch
from backend.core.devices.http_proxy import (
    remote_base_url as _remote_base_url, proxy_headers as _proxy_headers,
    request_remote_json_direct as _request_remote_json_direct,
    raise_remote_json_error as _raise_remote_json_error,
)
from backend.core.resources.filesystem_contracts import MediaListRequest, filesystem_payload as _filesystem_payload
from backend.core.resources.filesystem_media import list_media_entries
from backend.core.jobs.local_runtime import get_local_job_run, serialize_local_job_run, submit_local_job
from backend.core.jobs.resource_keys import device_media_list_resource_key
from backend.core.jobs.result_store import read_local_job_result_snapshot, write_local_job_result_snapshot

REMOTE_MEDIA_LIST_TIMEOUT_SECONDS = 15 * 60


def _index_device_media_payload(
    session: Session,
    entry: UserDevice,
    root: Optional[str],
    payload: Dict[str, Any],
    *,
    response_key: str,
) -> None:
    raw_items = payload.get(response_key)
    if not isinstance(raw_items, list):
        return

    snapshots: list[DeviceFileMetadataSnapshot] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue

        item_path = str(item.get("path") or "")
        item_absolute_path = str(item.get("absolute_path") or "")
        try:
            file_identity = _resolve_device_file_identity(entry, root, item_path, item_absolute_path)
        except HTTPException:
            continue

        snapshots.append(
            DeviceFileMetadataSnapshot(
                absolute_path=file_identity,
                last_known_path=file_identity,
                file_size=item.get("size"),
                modified_at_ms=item.get("modified_at"),
                content_hash=item.get("content_hash"),
                hash_algorithm=item.get("hash_algorithm") or "sha256",
                visual_hash=item.get("visual_hash"),
                visual_hash_algorithm=item.get("visual_hash_algorithm") or "dhash-8",
                duration_ms=item.get("duration_ms"),
                width_px=item.get("width"),
                height_px=item.get("height"),
                media_kind=item.get("kind"),
                mime_type=item.get("mime_type"),
            )
        )

    if snapshots:
        upsert_device_file_metadata_batch(session, entry.device_id, snapshots)


def _media_task_progress_callback(context):
    def heartbeat(progress: dict[str, Any]) -> None:
        context.heartbeat(
            stage=str(progress.get("stage") or "running"),
            message=str(progress.get("message") or "运行中"),
            progress_current=progress.get("progress_current"),
            progress_total=progress.get("progress_total"),
        )

    return heartbeat


def _run_local_media_list_task(entry_id: str, req: MediaListRequest, context) -> dict:
    with Session(engine) as task_session:
        entry = task_session.get(UserDevice, entry_id)
        if entry is None:
            raise HTTPException(status_code=404, detail="Device entry not found")
        payload = list_media_entries(
            req.root,
            req.path,
            absolute_path=req.absolute_path,
            recursive=req.recursive,
            scan_limit=req.scan_limit,
            session=task_session,
            sort_mode=req.sort_mode,
            sort_program=req.sort_program,
            snapshot_id=req.snapshot_id,
            offset=req.offset,
            limit=req.limit,
            layout_mode=req.layout_mode,
            layout_columns=req.layout_columns,
            layout_column_width=req.layout_column_width,
            layout_gap=req.layout_gap,
            layout_column_heights=req.layout_column_heights,
            progress_callback=_media_task_progress_callback(context),
        )
        _index_device_media_payload(task_session, entry, req.root, payload, response_key="media")
        return payload


def _run_remote_media_list_task(
    entry_id: str,
    root: str | None,
    remote_base_url: str,
    headers: dict[str, str],
    req_payload: dict[str, Any],
    context,
) -> dict:
    start_payload, start_error = _request_remote_json_direct(
        remote_base_url,
        headers,
        "POST",
        "/fs/media/list/tasks",
        json_body=req_payload,
        timeout=30,
    )
    if start_error is not None:
        if start_error.status_code == 404:
            return _run_remote_media_list_sync_task(
                entry_id,
                root,
                remote_base_url,
                headers,
                req_payload,
                context,
            )
        _raise_remote_json_error(start_error)

    remote_task_id = str(start_payload.get("task_id") or "")
    if not remote_task_id:
        raise HTTPException(status_code=502, detail="Remote device did not return a media task id")

    last_remote_updated_at = None
    while True:
        task_payload, task_error = _request_remote_json_direct(
            remote_base_url,
            headers,
            "GET",
            f"/fs/media/list/tasks/{remote_task_id}",
            timeout=30,
        )
        if task_error is not None:
            _raise_remote_json_error(task_error)
        remote_updated_at = task_payload.get("updated_at")
        task_running = bool(task_payload.get("running"))
        if remote_updated_at != last_remote_updated_at or not task_running:
            context.heartbeat(
                stage=str(task_payload.get("stage") or task_payload.get("status") or "running"),
                message=str(task_payload.get("message") or "远程媒体列表运行中"),
                progress_current=task_payload.get("progress_current"),
                progress_total=task_payload.get("progress_total"),
                metadata={
                    "remote_task_id": remote_task_id,
                    "remote_updated_at": remote_updated_at,
                },
            )
            last_remote_updated_at = remote_updated_at
        if not task_running:
            status = str(task_payload.get("status") or "")
            if status == "completed":
                result = task_payload.get("result")
                if not isinstance(result, dict):
                    raise HTTPException(status_code=502, detail="Remote media task completed without a result")
                with Session(engine) as task_session:
                    entry = task_session.get(UserDevice, entry_id)
                    if entry is not None:
                        _index_device_media_payload(task_session, entry, root, result, response_key="media")
                return result
            raise HTTPException(
                status_code=int(task_payload.get("error_status_code") or 502),
                detail=str(task_payload.get("error") or task_payload.get("message") or "Remote media task failed"),
            )
        time.sleep(1.0)


def _run_remote_media_list_sync_task(
    entry_id: str,
    root: str | None,
    remote_base_url: str,
    headers: dict[str, str],
    req_payload: dict[str, Any],
    context,
) -> dict:
    context.heartbeat(stage="remote-sync", message="远程设备暂不支持任务心跳，正在等待媒体列表返回")
    payload, error_response = _request_remote_json_direct(
        remote_base_url,
        headers,
        "POST",
        "/fs/media/list",
        json_body=req_payload,
        timeout=REMOTE_MEDIA_LIST_TIMEOUT_SECONDS,
    )
    if error_response is not None:
        _raise_remote_json_error(error_response)
    with Session(engine) as task_session:
        entry = task_session.get(UserDevice, entry_id)
        if entry is not None:
            _index_device_media_payload(task_session, entry, root, payload, response_key="media")
    return payload


def run_device_media_list_local_job(context, payload: dict[str, Any]) -> dict[str, Any]:
    entry_id = str(payload.get("entry_id") or "").strip()
    user_id = int(payload.get("user_id") or 0)
    request_payload = payload.get("request")
    if not entry_id or user_id <= 0 or not isinstance(request_payload, dict):
        raise ValueError("设备媒体扫描参数不完整。")
    req = MediaListRequest.model_validate(request_payload)
    with Session(engine) as session:
        user = session.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="User not found")
        entry = _get_entry_or_404(session, user, entry_id)
        entry_mode = entry.mode
        if entry_mode != "local":
            remote_base_url = _remote_base_url(entry)
            headers = _proxy_headers(entry)
    if entry_mode == "local":
        result = _run_local_media_list_task(entry_id, req, context)
    else:
        result = _run_remote_media_list_task(
            entry_id,
            req.root,
            remote_base_url,
            headers,
            _filesystem_payload(req),
            context,
        )
    write_local_job_result_snapshot(context.run_id, result)
    return {
        "result_snapshot_id": context.run_id,
        "media_count": len(result.get("media") or []),
        "snapshot_id": result.get("snapshot_id"),
    }


def _serialize_device_media_list_local_run(run) -> dict[str, Any]:
    payload = serialize_local_job_run(run)
    status_map = {"succeeded": "completed", "interrupted": "failed"}
    result = {
        **payload,
        "task_id": run.id,
        "kind": "device-media-list",
        "status": status_map.get(run.status, run.status),
        "running": run.status in {"queued", "running"},
        "created_at": run.queued_at,
        "metadata": dict((run.input_json or {}).get("metadata") or {}),
        "elapsed_ms": int(round(((run.finished_at or time.time()) - run.queued_at) * 1000)),
    }
    if run.status == "succeeded":
        large_result = read_local_job_result_snapshot(run.id)
        if large_result is not None:
            result["result"] = large_result
    return result


def start_media_list_for_entry_task(
    entry_id: str,
    req: MediaListRequest,
    *,
    session: Session,
    current_user: User,
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    metadata = {
        "entry_id": entry.entry_id,
        "device_id": entry.device_id,
        "user_id": current_user.id,
        "root": req.root,
        "path": req.path,
        "absolute_path": req.absolute_path,
        "recursive": req.recursive,
        "scan_limit": req.scan_limit,
    }

    job_payload = {
        "entry_id": entry.entry_id,
        "user_id": current_user.id,
        "request": req.model_dump(mode="json"),
        "metadata": metadata,
    }
    local_run = submit_local_job(
        job_type="device.media-list",
        user_id=current_user.id,
        resource_key=device_media_list_resource_key(job_payload),
        payload=job_payload,
    )
    return _serialize_device_media_list_local_run(local_run)


def get_media_list_for_entry_task(
    entry_id: str,
    task_id: str,
    *,
    session: Session,
    current_user: User,
):
    _get_entry_or_404(session, current_user, entry_id)
    run = get_local_job_run(task_id)
    inputs = run.input_json if run is not None else {}
    if (
        run is None
        or run.job_type != "device.media-list"
        or run.user_id != current_user.id
        or inputs.get("entry_id") != entry_id
    ):
        raise HTTPException(status_code=404, detail="Media list task not found")
    return _serialize_device_media_list_local_run(run)
