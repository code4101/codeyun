import shlex
import subprocess
import sys
import threading
import time
import uuid
from datetime import timedelta
from typing import Any, Dict, List, Optional

import requests
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from jose import JWTError, jwt
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask
from sqlmodel import Session, select

from backend.api.codex_sessions import (
    _translate_codex_error,
    CodexDailySummaryGenerateRequest,
    CodexDailySummaryRunRead,
    CodexDailySummaryRunRequest,
)
from backend.api.filesystem import (
    DEFAULT_MEDIA_SCAN_LIMIT,
    DeleteEntryRequest,
    DirectoryListRequest,
    DuplicateListRequest,
    DeviceFileScanRequest,
    DeviceFileSyncItemRequest,
    DeviceFileSyncRequest,
    DeviceFileWeightUpdateRequest,
    LabelmeRenameRequest,
    MediaListRequest,
    OcrPreviewRequest,
    RootScopedRequest,
    TextFileWriteRequest,
    build_ocr_preview_response,
    build_file_response,
    build_thumbnail_response,
    delete_scoped_entry,
    enqueue_delete_scoped_entry,
    get_delete_task_snapshot,
    get_duplicate_analysis_task_snapshot,
    list_available_roots,
    list_delete_task_snapshots,
    list_directory_items,
    list_duplicate_file_groups,
    list_image_entries,
    list_media_entries,
    open_scoped_file_in_local_browser,
    read_text_file,
    rename_labelme_annotation_pair,
    reveal_scoped_entry,
    resolve_request_path,
    scan_device_file_records,
    start_duplicate_file_analysis,
    sync_device_file_records,
    update_device_file_weight_for_request,
    write_text_file,
)
from backend.core.ai.git_contracts import (
    GitToolCommitResponse,
    GitToolCommitRequest,
    GitToolContextRequest,
    GitToolContextResponse,
    GitToolHistoryStatsRequest,
    GitToolHistoryStatsResponse,
    GitToolFileDiffRequest,
    GitToolFileDiffResponse,
    GitToolGenerateAndCommitRequest,
    GitToolGenerateAndCommitResponse,
    GitToolGenerateMessageRequest,
    GitToolGenerateMessageResponse,
    GitToolInspectRequest,
    GitToolInspectResponse,
    GitToolReduceRequest,
    GitToolReduceAndCommitRequest,
    GitToolReduceAndCommitResponse,
    GitToolReduceResponse,
    GitToolReductionInputRequest,
    GitToolReductionInputResponse,
)
# Legacy exports reference the shared providers; no second cache or worker owner.
from backend.core.ai import git_reduction_service as _git_reduction_service
from backend.core.ai.git_contracts import GitToolStartReductionRunRequest, GitReductionRunRead
from backend.core.ai.git_reduction_service import (
    _serialize_git_reduction_run,
    _store_git_reduction_run_state,
    _load_git_reduction_run_state,
    _get_git_reduction_run_or_404,
    _load_git_reduction_input,
    _run_git_reduction_worker,
    _git_reduction_entry_snapshot,
    run_git_reduction_local_job_payload,
    _GIT_REDUCTION_RUN_STATE,
    _GIT_REDUCTION_RUN_STATE_LOCK,
)
from backend.core.devices.http_proxy import (
    remote_base_url as _remote_base_url,
    proxy_headers as _proxy_headers,
    release_entry_session as _release_entry_session,
    fetch_remote_json as _fetch_remote_json,
    extract_remote_json_detail as _extract_remote_json_detail,
    raise_remote_json_error as _raise_remote_json_error,
)
from backend.core.services.task_contracts import CreateTaskRequest, UpdateTaskRequest
from backend.core.services.task_runtime import task_manager
from backend.core.runtime.contracts import RuntimeJobScheduleRequest, RuntimeJobToggleRequest
from backend.core.ai.git_commit import (
    AiGitCommitError,
    generate_ai_git_commit_draft,
    resolve_ai_git_commit_runtime_config,
)
from backend.core.ai.chat import OllamaClientError
from backend.core.ai.git_reduction import generate_ai_git_commit_draft_hierarchical
from backend.core.access.auth import ALGORITHM, SECRET_KEY, create_access_token, get_current_user_from_token
from backend.core.codex.sessions import (
    build_codex_daily_summary,
    build_codex_overview,
    build_codex_thread_detail,
    build_codex_thread_message_images,
    build_codex_workload,
    cache_remote_codex_overview,
    cache_remote_codex_thread_detail,
    cache_remote_codex_workload,
    get_codex_daily_summary_latest_run,
    get_codex_daily_summary_latest_run_by_root_key,
    get_codex_daily_summary_run,
    paginate_codex_overview_payload,
    serialize_codex_daily_summary_run,
    start_codex_daily_summary_run,
)
from backend.core.devices.codex_summary import (
    CODEX_REMOTE_READ_TIMEOUT_SECONDS,
    CODEX_REMOTE_WORKLOAD_TIMEOUT_SECONDS,
    build_multi_codex_summary_identity,
    codex_summary_entry_label,
    collect_multi_codex_daily_summary_source,
    collect_remote_codex_entry_daily_summary_source,
    ensure_local_codex_entry,
    snapshot_codex_summary_entries,
)
from backend.core.devices.device import BaseDevice, device_manager, get_device_id
from backend.core.devices.http_proxy import REMOTE_DEVICE_DIRECT_PROXIES
from backend.core.access.feature_access_guard import ensure_any_feature_access, ensure_feature_access
from backend.core.runtime.management import (
    add_builtin_runtime_job,
    build_execution_status,
    configure_builtin_runtime_job_schedule,
    delete_builtin_runtime_job,
    delete_builtin_runtime_queue_task,
    get_runtime_item_logs,
    list_builtin_runtime_job_catalog,
    reset_builtin_runtime_job_schedule,
    run_builtin_runtime_item_action,
    stop_builtin_runtime_item,
    stop_command_runtime_item,
    toggle_builtin_runtime_job,
    trigger_builtin_runtime_item,
    trigger_builtin_runtime_job,
    trigger_command_runtime_item,
)
from backend.core.runtime.system_metrics import get_system_metric_history
from backend.core.devices.file_cover import (
    DeviceFileMetadataSnapshot,
    resolve_device_cover_path,
    save_device_cover,
    upsert_device_file_metadata_batch,
)
from backend.core.devices.files import update_device_file_weight
from backend.core.ai.git_tools import (
    GitToolError,
    collect_git_history_stats,
    collect_git_commit_context,
    collect_git_file_diff,
    collect_git_reduction_source_units,
    create_git_commit,
    inspect_git_repository,
)
from backend.core.jobs.local_runtime import get_local_job_run, serialize_local_job_run, submit_local_job
from backend.core.jobs.resource_keys import device_media_list_resource_key
from backend.core.jobs.result_store import read_local_job_result_snapshot, write_local_job_result_snapshot
from backend.core.ai.rime_context_prediction import (
    DEFAULT_HISTORY_ARTICLE_PAGE_SIZE,
    RimeContextPredictionError,
    adjust_rime_context_weight_compare_candidate,
    collect_rime_runtime_config,
    collect_rime_performance_stats,
    collect_rime_context_weight_compare,
    collect_rime_context_prediction_article_content,
    collect_rime_context_prediction_articles,
    collect_rime_context_prediction_history_article,
    collect_rime_context_prediction_lint,
    collect_rime_context_prediction_tree,
    delete_rime_context_prediction_article,
    delete_rime_context_prediction_candidate,
    import_rime_context_prediction_article,
    make_rime_context_prediction_article_content_unavailable,
    make_rime_context_prediction_articles_unavailable,
    make_rime_context_prediction_history_unavailable,
    make_rime_context_prediction_lint_unavailable,
    make_rime_context_prediction_unavailable,
    make_rime_context_weight_compare_unavailable,
    make_rime_runtime_config_unavailable,
    make_rime_performance_unavailable,
    rebuild_rime_context_prediction_snapshot,
    refresh_rime_context_prediction_tree,
    reset_rime_performance_stats,
    save_rime_context_prediction_article_content,
    save_rime_context_prediction_history_article,
    update_rime_runtime_config,
    update_rime_context_prediction_candidate,
    update_rime_context_prediction_article,
)
from backend.db import get_session
from backend.db import engine
from backend.models import CodexDailySummaryRun, DeviceFile
from backend.models import GitReductionRun
from backend.models import Task as TaskModel
from backend.models import User, UserDevice

router = APIRouter()
MEDIA_STREAM_TOKEN_SCOPE = "device-media-stream"
MEDIA_STREAM_TOKEN_EXPIRE_HOURS = 12
REMOTE_MEDIA_LIST_TIMEOUT_SECONDS = 15 * 60


class CodexDailySummaryMultiRunRequest(BaseModel):
    entry_ids: List[str] = Field(default_factory=list)
    date: str
    model: Optional[str] = None
    force: bool = False


class RimeArticleImportRequest(BaseModel):
    title: Optional[str] = None
    content: str = Field(min_length=1)
    enabled: bool = True
    source_type: Optional[str] = None
    weight_multiplier: Optional[float] = Field(default=None, ge=1, le=100)


class RimeDeviceHistoryImportRequest(BaseModel):
    source_entry_id: str = Field(min_length=1)
    enabled: bool = True
    limit: int = Field(default=200000, ge=1, le=200000)


class RimeArticleUpdateRequest(BaseModel):
    title: Optional[str] = None
    enabled: Optional[bool] = None


class RimeArticleContentSaveRequest(BaseModel):
    content: str
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=DEFAULT_HISTORY_ARTICLE_PAGE_SIZE, ge=1, le=20000)


class RimeHistoryArticleSaveRequest(BaseModel):
    content: str = Field(min_length=1)


class RimeCandidateDeleteRequest(BaseModel):
    context: str = Field(min_length=1)
    prefix: str = Field(min_length=1)
    candidate: str = Field(min_length=1)


class RimeCandidateUpdateRequest(BaseModel):
    original_context: Optional[str] = None
    original_prefix: Optional[str] = None
    original_candidate: Optional[str] = None
    context: str = Field(min_length=1)
    prefix: str = Field(min_length=1)
    candidate: str = Field(min_length=1)
    weight: float = Field(gt=0)


class RimeRuntimeConfigUpdateRequest(BaseModel):
    config: Dict[str, Any] = Field(default_factory=dict)


class RimeWeightCompareRequest(BaseModel):
    candidates: List[str] = Field(default_factory=list)
    source: str = "snapshot"
    limit: int = Field(default=20, ge=1, le=100)


class RimeWeightCompareAdjustRequest(BaseModel):
    prefix: str = Field(min_length=1)
    candidate: str = Field(min_length=1)
    weight: float = Field(gt=0)
    candidates: List[str] = Field(default_factory=list)
    source: str = "snapshot"
    limit: int = Field(default=20, ge=1, le=100)


def _get_entry_or_404(session: Session, current_user: User, entry_id: str) -> UserDevice:
    entry = session.get(UserDevice, entry_id)
    if not entry or entry.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Device entry not found")
    if not entry.is_active:
        raise HTTPException(status_code=400, detail="Device entry is inactive")
    return entry


def _get_entry_with_feature_or_404(
    session: Session,
    current_user: User,
    entry_id: str,
    feature_key: str,
) -> UserDevice:
    ensure_feature_access(
        session,
        feature_key=feature_key,
        current_user=current_user,
    )
    return _get_entry_or_404(session, current_user, entry_id)


def _get_entry_with_any_feature_or_404(
    session: Session,
    current_user: User,
    entry_id: str,
    *feature_keys: str,
) -> UserDevice:
    ensure_any_feature_access(
        session,
        feature_keys=tuple(feature_keys),
        current_user=current_user,
    )
    return _get_entry_or_404(session, current_user, entry_id)


def _ensure_local_entry(entry: UserDevice) -> None:
    ensure_local_codex_entry(entry)


def _is_local_runtime_entry(entry: UserDevice) -> bool:
    return entry.mode == "local" or entry.device_id == get_device_id()


def _copy_proxy_response_headers(resp: requests.Response) -> Dict[str, str]:
    allowed_headers = {
        "accept-ranges",
        "cache-control",
        "content-disposition",
        "content-length",
        "content-range",
        "etag",
        "last-modified",
    }
    return {
        key: value
        for key, value in resp.headers.items()
        if key.lower() in allowed_headers
    }


def _proxy_response(resp: requests.Response, *, stream_response: bool = False) -> Response:
    content_type = resp.headers.get("content-type", "")
    if "application/json" in content_type.lower() and not stream_response:
        return JSONResponse(status_code=resp.status_code, content=resp.json())
    if stream_response:
        return StreamingResponse(
            resp.iter_content(chunk_size=64 * 1024),
            status_code=resp.status_code,
            media_type=content_type or None,
            headers=_copy_proxy_response_headers(resp),
            background=BackgroundTask(resp.close),
        )
    return Response(
        content=resp.content,
        status_code=resp.status_code,
        media_type=content_type or None,
        headers=_copy_proxy_response_headers(resp),
    )


def _filesystem_payload(
    req: DirectoryListRequest | RootScopedRequest | MediaListRequest | DuplicateListRequest | DeleteEntryRequest | DeviceFileSyncRequest | DeviceFileScanRequest | TextFileWriteRequest | LabelmeRenameRequest | OcrPreviewRequest
) -> Dict[str, Any]:
    payload = req.model_dump(exclude_none=True)
    if not payload.get("absolute_path"):
        payload.pop("absolute_path", None)
    if payload.get("recursive") is False:
        payload.pop("recursive", None)
    if not payload.get("sort_program", {}).get("rules"):
        payload.pop("sort_program", None)
    if not payload.get("excluded_directory_names"):
        payload.pop("excluded_directory_names", None)
    if payload.get("recursive_stats_source") == "indexed":
        payload.pop("recursive_stats_source", None)
    if payload.get("sort_mode") == "path":
        payload.pop("sort_mode", None)
    if not payload.get("snapshot_id"):
        payload.pop("snapshot_id", None)
    if int(payload.get("scan_limit") or DEFAULT_MEDIA_SCAN_LIMIT) == DEFAULT_MEDIA_SCAN_LIMIT:
        payload.pop("scan_limit", None)
    if int(payload.get("offset") or 0) <= 0:
        payload.pop("offset", None)
    if int(payload.get("limit") or 0) <= 0:
        payload.pop("limit", None)
    if payload.get("layout_mode") in {None, "", "none"}:
        payload.pop("layout_mode", None)
    if int(payload.get("layout_columns") or 0) <= 0:
        payload.pop("layout_columns", None)
    if int(payload.get("layout_column_width") or 0) <= 0:
        payload.pop("layout_column_width", None)
    if int(payload.get("layout_gap") or 0) <= 0:
        payload.pop("layout_gap", None)
    if not payload.get("layout_column_heights"):
        payload.pop("layout_column_heights", None)
    return payload


def _create_media_stream_token(current_user: User, entry_id: str, payload: Dict[str, Any]) -> str:
    return create_access_token(
        {
            "sub": MEDIA_STREAM_TOKEN_SCOPE,
            "scope": MEDIA_STREAM_TOKEN_SCOPE,
            "user_id": current_user.id,
            "entry_id": entry_id,
            "root": payload.get("root"),
            "path": payload.get("path", ""),
            "absolute_path": payload.get("absolute_path", ""),
        },
        expires_delta=timedelta(hours=MEDIA_STREAM_TOKEN_EXPIRE_HOURS),
    )


def _decode_media_stream_token(session: Session, entry_id: str, token: str) -> tuple[UserDevice, Dict[str, Any]]:
    credentials_exception = HTTPException(
        status_code=401,
        detail="Invalid media stream token",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError as exc:
        raise credentials_exception from exc

    if payload.get("scope") != MEDIA_STREAM_TOKEN_SCOPE or payload.get("sub") != MEDIA_STREAM_TOKEN_SCOPE:
        raise credentials_exception

    user_id = payload.get("user_id")
    if payload.get("entry_id") != entry_id or type(user_id) is not int or user_id <= 0:
        raise credentials_exception

    user = session.get(User, user_id)
    if not user:
        raise credentials_exception

    entry = _get_entry_or_404(session, user, entry_id)
    return entry, {
        "root": payload.get("root"),
        "path": payload.get("path", ""),
        "absolute_path": payload.get("absolute_path", ""),
    }


def _normalize_scoped_path(path: str) -> str:
    return (path or "").strip().replace("\\", "/").lstrip("/")


def _resolve_device_file_identity(
    entry: UserDevice,
    root: Optional[str],
    path: str,
    absolute_path: str,
) -> str:
    normalized_absolute = (absolute_path or "").strip()
    if normalized_absolute:
        return normalized_absolute

    if entry.mode == "local":
        target_path, _ = resolve_request_path(root, path, absolute_path="")
        return str(target_path)

    normalized_path = _normalize_scoped_path(path)
    if root:
        return f"root://{root}/{normalized_path}" if normalized_path else f"root://{root}"
    if normalized_path:
        return normalized_path
    raise HTTPException(status_code=400, detail="Either absolute_path or root/path is required")


def _get_cached_cover_response(
    session: Session,
    device_id: str,
    absolute_path: str,
) -> Response | None:
    record = session.exec(
        select(DeviceFile).where(
            DeviceFile.device_id == device_id,
            DeviceFile.absolute_path == absolute_path,
        )
    ).first()
    if not record or not record.cover_path:
        return None

    cover_path = resolve_device_cover_path(record.cover_path)
    if not cover_path or not cover_path.exists():
        record.cover_path = None
        record.cover_mime_type = None
        record.cover_source = None
        record.cover_updated_at = None
        record.updated_at = time.time()
        session.add(record)
        session.commit()
        return None

    return FileResponse(
        path=str(cover_path),
        media_type=record.cover_mime_type or None,
        filename=cover_path.name,
        headers={"Cache-Control": "private, no-store"},
    )


def _fetch_remote_thumbnail(entry: UserDevice, params: Dict[str, Any]) -> requests.Response:
    target_url = f"{_remote_base_url(entry)}/api/fs/thumbnail"
    headers = _proxy_headers(entry)
    _release_entry_session(entry)
    try:
        return requests.request(
            method="GET",
            url=target_url,
            headers=headers,
            params=params,
            proxies=REMOTE_DEVICE_DIRECT_PROXIES.copy(),
            timeout=20,
        )
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Failed to reach remote device: {exc}") from exc


def _proxy_request(
    entry: UserDevice,
    method: str,
    path: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    json_body: Optional[Any] = None,
    forwarded_headers: Optional[Dict[str, str]] = None,
    stream_response: bool = False,
    timeout: int = 10,
) -> Response:
    target_url = f"{_remote_base_url(entry)}/api{path}"
    headers = _proxy_headers(entry)
    if forwarded_headers:
        headers.update({key: value for key, value in forwarded_headers.items() if value})
    _release_entry_session(entry)
    try:
        resp = requests.request(
            method=method,
            url=target_url,
            headers=headers,
            params=params,
            json=json_body,
            proxies=REMOTE_DEVICE_DIRECT_PROXIES.copy(),
            timeout=timeout,
            stream=stream_response,
        )
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Failed to reach remote device: {exc}") from exc
    return _proxy_response(resp, stream_response=stream_response)


def _raise_codex_http_error(exc: Exception) -> None:
    # Local and device-entry routes expose the same Codex error contract.
    # Remote routes forward the original response without retry or translation.
    raise _translate_codex_error(exc) from exc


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


def _request_remote_json_direct(
    base_url: str,
    headers: dict[str, str],
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: Any = None,
    timeout: int | float | None = 30,
) -> tuple[dict[str, Any], requests.Response | None]:
    try:
        resp = requests.request(
            method=method,
            url=f"{base_url}/api{path}",
            headers=headers,
            params=params,
            json=json_body,
            proxies=REMOTE_DEVICE_DIRECT_PROXIES.copy(),
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"Failed to reach remote device: {exc}") from exc

    if resp.status_code >= 400:
        return {}, resp

    content_type = resp.headers.get("content-type", "")
    if "application/json" not in content_type.lower():
        raise HTTPException(status_code=502, detail="Remote device returned a non-JSON task response")
    payload = resp.json()
    return payload if isinstance(payload, dict) else {}, None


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


def _mirror_scanned_device_files_to_cache(
    session: Session,
    entry: UserDevice,
    req: DeviceFileScanRequest,
    payload: Dict[str, Any],
) -> None:
    raw_items = payload.get("items")
    if not isinstance(raw_items, list):
        return

    sync_items = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue

        item_path = str(item.get("path") or "")
        item_absolute_path = str(item.get("absolute_path") or "")
        try:
            file_identity = _resolve_device_file_identity(entry, req.root, item_path, item_absolute_path)
        except HTTPException:
            continue

        sync_items.append(
            DeviceFileSyncItemRequest(
                absolute_path=file_identity,
                last_known_path=file_identity,
                content_hash=item.get("content_hash"),
                hash_algorithm=item.get("hash_algorithm") or "sha256",
                visual_hash=item.get("visual_hash"),
                visual_hash_algorithm=item.get("visual_hash_algorithm") or "dhash-8",
                file_size=item.get("size"),
                modified_at_ms=item.get("modified_at"),
                width_px=item.get("width_px"),
                height_px=item.get("height_px"),
                media_kind=item.get("media_kind"),
                mime_type=item.get("mime_type"),
                weight=item.get("weight"),
            )
        )

    scope_prefixes: list[str] = []
    if req.mark_missing_as_dangling:
        try:
            scope_prefixes.append(
                _resolve_device_file_identity(entry, req.root, req.path, req.absolute_path)
            )
        except HTTPException:
            return

    if not sync_items and not scope_prefixes:
        return

    sync_device_file_records(
        DeviceFileSyncRequest(
            items=sync_items,
            mark_missing_as_dangling=req.mark_missing_as_dangling,
            scope_prefixes=scope_prefixes,
        ),
        session,
        device_id=entry.device_id,
    )


def _get_scoped_task(session: Session, task_id: str, device_id: str) -> TaskModel:
    task = session.get(TaskModel, task_id)
    if not task or task.device_id != device_id:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


def _get_local_device(entry: UserDevice) -> BaseDevice:
    _ensure_local_entry(entry)
    device = device_manager.get_device(entry.device_id)
    if not device:
        raise HTTPException(status_code=500, detail="Local device unavailable")
    return device


def _list_local_tasks(session: Session, entry: UserDevice) -> List[Dict[str, Any]]:
    device = _get_local_device(entry)
    stmt = (
        select(TaskModel)
        .where(TaskModel.device_id == entry.device_id)
        .order_by(TaskModel.order, TaskModel.created_at)
    )
    tasks = session.exec(stmt).all()
    device.scan_running_tasks(tasks)

    results = []
    for task in tasks:
        status = device.get_task_status(task.id)
        task_dict = task.model_dump()
        task_dict["status"] = status.model_dump()
        results.append(task_dict)
    return results


def _create_local_task(session: Session, entry: UserDevice, req: CreateTaskRequest) -> Dict[str, Any]:
    _get_local_device(entry)
    last_task = session.exec(
        select(TaskModel)
        .where(TaskModel.device_id == entry.device_id)
        .order_by(TaskModel.order.desc(), TaskModel.created_at.desc())
    ).first()
    next_order = 0 if not last_task or last_task.order is None else last_task.order + 1

    new_task = TaskModel(
        id=str(uuid.uuid4()),
        name=req.name,
        command=req.command,
        cwd=req.cwd,
        description=req.description,
        device_id=entry.device_id,
        runtime_kind=req.runtime_kind,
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

    return new_task.model_dump()


def _delete_local_task(session: Session, entry: UserDevice, task_id: str) -> Dict[str, str]:
    device = _get_local_device(entry)
    task = _get_scoped_task(session, task_id, entry.device_id)
    task_manager.clear_schedule(task_id)
    device.stop_task(task_id)
    session.delete(task)
    session.commit()
    return {"status": "deleted"}


def _start_local_task(session: Session, entry: UserDevice, task_id: str) -> Dict[str, Any]:
    device = _get_local_device(entry)
    task = _get_scoped_task(session, task_id, entry.device_id)
    try:
        return device.start_task(task.id, task.command, task.cwd, env={}, timeout=task.timeout)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def _stop_local_task(session: Session, entry: UserDevice, task_id: str) -> Dict[str, Any]:
    device = _get_local_device(entry)
    _get_scoped_task(session, task_id, entry.device_id)
    try:
        return device.stop_task(task_id)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def _update_local_task(session: Session, entry: UserDevice, task_id: str, req: UpdateTaskRequest) -> Dict[str, Any]:
    _get_local_device(entry)
    task = _get_scoped_task(session, task_id, entry.device_id)
    if req.name is not None:
        task.name = req.name
    if req.command is not None:
        task.command = req.command
    if req.cwd is not None:
        task.cwd = req.cwd
    if req.description is not None:
        task.description = req.description
    if req.runtime_kind is not None:
        task.runtime_kind = req.runtime_kind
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
    return task.model_dump()


def _reorder_local_tasks(session: Session, entry: UserDevice, task_ids: List[str]) -> Dict[str, str]:
    _get_local_device(entry)
    tasks = session.exec(
        select(TaskModel).where(TaskModel.device_id == entry.device_id)
    ).all()
    task_by_id = {task.id: task for task in tasks}

    for index, task_id in enumerate(task_ids):
        task = task_by_id.get(task_id)
        if task:
            task.order = index
            session.add(task)
    session.commit()
    return {"status": "reordered"}


def _get_local_task_details(session: Session, entry: UserDevice, task_id: str) -> Dict[str, Any]:
    device = _get_local_device(entry)
    task = _get_scoped_task(session, task_id, entry.device_id)
    status = device.get_task_status(task_id)
    return {
        **task.model_dump(),
        "status": status.model_dump(),
    }


def _get_local_task_logs(session: Session, entry: UserDevice, task_id: str, lines: int) -> Dict[str, List[str]]:
    device = _get_local_device(entry)
    _get_scoped_task(session, task_id, entry.device_id)
    return {"logs": device.get_logs(task_id, lines)}


def _get_local_related_processes(session: Session, entry: UserDevice, task_id: str) -> List[Dict[str, Any]]:
    device = _get_local_device(entry)
    task = _get_scoped_task(session, task_id, entry.device_id)
    return device.find_related_processes(task.command)


def _kill_local_process(entry: UserDevice, pid: int) -> Dict[str, str]:
    device = _get_local_device(entry)
    if device.kill_process_by_pid(pid):
        return {"status": "killed"}
    raise HTTPException(status_code=500, detail="Failed to kill process")


def _associate_local_process(session: Session, entry: UserDevice, task_id: str, pid: int) -> Dict[str, Any]:
    device = _get_local_device(entry)
    task = _get_scoped_task(session, task_id, entry.device_id)
    result = device.associate_process(task_id, pid)
    if result.get("status") == "error":
        raise HTTPException(status_code=400, detail=result.get("message"))

    cmd_list = result.get("cmdline")
    if cmd_list:
        if sys.platform == "win32":
            task.command = subprocess.list2cmdline(cmd_list)
        else:
            task.command = shlex.join(cmd_list)

    if "cwd" in result:
        task.cwd = result["cwd"] or "Unknown"

    session.add(task)
    session.commit()
    session.refresh(task)
    return result


@router.get("/{entry_id}/task/")
def list_tasks_for_entry(
    entry_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return _list_local_tasks(session, entry)
    return _proxy_request(entry, "GET", "/task/")


@router.post("/{entry_id}/task/create")
def create_task_for_entry(
    entry_id: str,
    req: CreateTaskRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return _create_local_task(session, entry, req)
    return _proxy_request(entry, "POST", "/task/create", json_body=req.model_dump(exclude_unset=True))


@router.delete("/{entry_id}/task/{task_id}")
def delete_task_for_entry(
    entry_id: str,
    task_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return _delete_local_task(session, entry, task_id)
    return _proxy_request(entry, "DELETE", f"/task/{task_id}")


@router.post("/{entry_id}/task/{task_id}/start")
def start_task_for_entry(
    entry_id: str,
    task_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return _start_local_task(session, entry, task_id)
    return _proxy_request(entry, "POST", f"/task/{task_id}/start")


@router.post("/{entry_id}/task/{task_id}/stop")
def stop_task_for_entry(
    entry_id: str,
    task_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return _stop_local_task(session, entry, task_id)
    return _proxy_request(entry, "POST", f"/task/{task_id}/stop")


@router.post("/{entry_id}/task/{task_id}/update")
def update_task_for_entry(
    entry_id: str,
    task_id: str,
    req: UpdateTaskRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return _update_local_task(session, entry, task_id, req)
    return _proxy_request(entry, "POST", f"/task/{task_id}/update", json_body=req.model_dump(exclude_unset=True))


@router.post("/{entry_id}/task/reorder")
def reorder_tasks_for_entry(
    entry_id: str,
    task_ids: List[str],
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return _reorder_local_tasks(session, entry, task_ids)
    return _proxy_request(entry, "POST", "/task/reorder", json_body=task_ids)


@router.get("/{entry_id}/task/{task_id}")
def get_task_for_entry(
    entry_id: str,
    task_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return _get_local_task_details(session, entry, task_id)
    return _proxy_request(entry, "GET", f"/task/{task_id}")


@router.get("/{entry_id}/task/{task_id}/logs")
def get_task_logs_for_entry(
    entry_id: str,
    task_id: str,
    n: int = 500,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return _get_local_task_logs(session, entry, task_id, n)
    return _proxy_request(entry, "GET", f"/task/{task_id}/logs", params={"n": n})


@router.get("/{entry_id}/task/{task_id}/related_processes")
def get_related_processes_for_entry(
    entry_id: str,
    task_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return _get_local_related_processes(session, entry, task_id)
    return _proxy_request(entry, "GET", f"/task/{task_id}/related_processes")


@router.post("/{entry_id}/task/process/kill")
def kill_process_for_entry(
    entry_id: str,
    req: Dict[str, int],
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    pid = req.get("pid")
    if not pid:
        raise HTTPException(status_code=400, detail="PID required")

    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return _kill_local_process(entry, pid)
    return _proxy_request(entry, "POST", "/task/process/kill", json_body=req)


@router.post("/{entry_id}/task/{task_id}/associate")
def associate_process_for_entry(
    entry_id: str,
    task_id: str,
    req: Dict[str, int],
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    pid = req.get("pid")
    if not pid:
        raise HTTPException(status_code=400, detail="PID required")

    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return _associate_local_process(session, entry, task_id, pid)
    return _proxy_request(entry, "POST", f"/task/{task_id}/associate", json_body=req)


@router.get("/{entry_id}/runtime/status")
def get_execution_status_for_entry(
    entry_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if _is_local_runtime_entry(entry):
        return build_execution_status(session, entry.device_id)
    return _proxy_request(entry, "GET", "/runtime/status")


@router.get("/{entry_id}/runtime/jobs/catalog")
def list_runtime_job_catalog_for_entry(
    entry_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if _is_local_runtime_entry(entry):
        return list_builtin_runtime_job_catalog(session)
    return _proxy_request(entry, "GET", "/runtime/jobs/catalog")


@router.get("/{entry_id}/runtime/system-metrics")
def get_runtime_system_metrics_for_entry(
    entry_id: str,
    hours: int = Query(24, ge=1, le=72),
    limit: int = Query(2000, ge=1, le=5000),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if _is_local_runtime_entry(entry):
        return get_system_metric_history(session, device_id=entry.device_id, hours=hours, limit=limit)
    return _proxy_request(entry, "GET", "/runtime/system-metrics", params={"hours": hours, "limit": limit})


@router.post("/{entry_id}/runtime/jobs/{job_key}/trigger")
def trigger_runtime_job_for_entry(
    entry_id: str,
    job_key: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if _is_local_runtime_entry(entry):
        return trigger_builtin_runtime_job(job_key, session)
    return _proxy_request(entry, "POST", f"/runtime/jobs/{job_key}/trigger")


@router.post("/{entry_id}/runtime/jobs/{job_key}/add")
def add_runtime_job_for_entry(
    entry_id: str,
    job_key: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if _is_local_runtime_entry(entry):
        return add_builtin_runtime_job(job_key)
    return _proxy_request(entry, "POST", f"/runtime/jobs/{job_key}/add")


@router.post("/{entry_id}/runtime/items/{source}/{item_key}/trigger")
def trigger_runtime_item_for_entry(
    entry_id: str,
    source: str,
    item_key: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if _is_local_runtime_entry(entry):
        if source == "builtin":
            return trigger_builtin_runtime_item(item_key, session)
        if source == "command":
            return trigger_command_runtime_item(item_key, session)
        raise HTTPException(status_code=400, detail="不支持的运行单元来源")
    return _proxy_request(entry, "POST", f"/runtime/items/{source}/{item_key}/trigger")


@router.post("/{entry_id}/runtime/items/{source}/{item_key}/stop")
def stop_runtime_item_for_entry(
    entry_id: str,
    source: str,
    item_key: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if _is_local_runtime_entry(entry):
        if source == "builtin":
            return stop_builtin_runtime_item(item_key)
        if source == "command":
            return stop_command_runtime_item(item_key, session)
        raise HTTPException(status_code=400, detail="不支持的运行单元来源")
    return _proxy_request(entry, "POST", f"/runtime/items/{source}/{item_key}/stop")


@router.post("/{entry_id}/runtime/items/{source}/{item_key}/actions/{action_key}")
def run_runtime_item_action_for_entry(
    entry_id: str,
    source: str,
    item_key: str,
    action_key: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if _is_local_runtime_entry(entry):
        if source == "builtin":
            return run_builtin_runtime_item_action(item_key, action_key)
        raise HTTPException(status_code=400, detail="该运行单元不支持扩展动作")
    return _proxy_request(entry, "POST", f"/runtime/items/{source}/{item_key}/actions/{action_key}")


@router.get("/{entry_id}/runtime/items/{source}/{item_key}/logs")
def get_runtime_item_logs_for_entry(
    entry_id: str,
    source: str,
    item_key: str,
    n: int = 500,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if _is_local_runtime_entry(entry):
        return get_runtime_item_logs(source, item_key, session, n, device_id=entry.device_id)
    return _proxy_request(entry, "GET", f"/runtime/items/{source}/{item_key}/logs", params={"n": n})


@router.post("/{entry_id}/runtime/jobs/{job_key}/toggle")
def toggle_runtime_job_for_entry(
    entry_id: str,
    job_key: str,
    payload: RuntimeJobToggleRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if _is_local_runtime_entry(entry):
        return toggle_builtin_runtime_job(job_key, payload.enabled, session)
    return _proxy_request(entry, "POST", f"/runtime/jobs/{job_key}/toggle", json_body=payload.model_dump())


@router.post("/{entry_id}/runtime/jobs/{job_key}/schedule")
def configure_runtime_job_schedule_for_entry(
    entry_id: str,
    job_key: str,
    payload: RuntimeJobScheduleRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if _is_local_runtime_entry(entry):
        return configure_builtin_runtime_job_schedule(
            job_key,
            payload.schedule_policy,
            session,
            next_run_at=payload.next_run_at,
            next_run_at_provided="next_run_at" in payload.model_fields_set,
        )
    return _proxy_request(
        entry,
        "POST",
        f"/runtime/jobs/{job_key}/schedule",
        json_body=payload.model_dump(exclude_unset=True),
    )


@router.delete("/{entry_id}/runtime/jobs/queue/{task_id}")
def delete_runtime_queue_task_for_entry(
    entry_id: str,
    task_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if _is_local_runtime_entry(entry):
        return delete_builtin_runtime_queue_task(task_id)
    return _proxy_request(entry, "DELETE", f"/runtime/jobs/queue/{task_id}")


@router.delete("/{entry_id}/runtime/jobs/{job_key}")
def delete_runtime_job_for_entry(
    entry_id: str,
    job_key: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if _is_local_runtime_entry(entry):
        return delete_builtin_runtime_job(job_key)
    return _proxy_request(entry, "DELETE", f"/runtime/jobs/{job_key}")


@router.post("/{entry_id}/runtime/jobs/{job_key}/reset-schedule")
def reset_runtime_job_schedule_for_entry(
    entry_id: str,
    job_key: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if _is_local_runtime_entry(entry):
        return reset_builtin_runtime_job_schedule(job_key)
    return _proxy_request(entry, "POST", f"/runtime/jobs/{job_key}/reset-schedule")





@router.post("/{entry_id}/git/inspect", response_model=GitToolInspectResponse)
def inspect_git_for_entry(
    entry_id: str,
    req: GitToolInspectRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    try:
        if entry.mode == "local":
            return inspect_git_repository(req.cwd)
    except GitToolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload, error_response = _fetch_remote_json(
        entry,
        "POST",
        "/git-tools/inspect",
        json_body=req.model_dump(),
        timeout=20,
    )
    if error_response is not None:
        _raise_remote_json_error(error_response)
    return GitToolInspectResponse.model_validate(payload)


@router.post("/{entry_id}/git/history-stats", response_model=GitToolHistoryStatsResponse)
def collect_git_history_stats_for_entry(
    entry_id: str,
    req: GitToolHistoryStatsRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    try:
        if entry.mode == "local":
            return collect_git_history_stats(req.cwd, days=req.days)
    except GitToolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload, error_response = _fetch_remote_json(
        entry,
        "POST",
        "/git-tools/history-stats",
        json_body=req.model_dump(),
        timeout=60,
    )
    if error_response is not None:
        _raise_remote_json_error(error_response)
    return GitToolHistoryStatsResponse.model_validate(payload)


@router.post("/{entry_id}/git/file-diff", response_model=GitToolFileDiffResponse)
def collect_git_file_diff_for_entry(
    entry_id: str,
    req: GitToolFileDiffRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    try:
        if entry.mode == "local":
            return collect_git_file_diff(req.cwd, req.path)
    except GitToolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload, error_response = _fetch_remote_json(
        entry,
        "POST",
        "/git-tools/file-diff",
        json_body=req.model_dump(),
        timeout=30,
    )
    if error_response is not None:
        _raise_remote_json_error(error_response)
    return GitToolFileDiffResponse.model_validate(payload)


@router.post("/{entry_id}/git/reduce-runs", response_model=GitReductionRunRead)
def start_git_reduction_run_for_entry(
    entry_id: str,
    req: GitToolStartReductionRunRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    return _git_reduction_service.start_git_reduction_run_for_entry(
        entry, req, session=session, current_user=current_user,
    )


@router.get("/{entry_id}/git/reduce-runs/{run_id}", response_model=GitReductionRunRead)
def get_git_reduction_run_for_entry(
    entry_id: str,
    run_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    return _git_reduction_service.get_git_reduction_run_for_entry(
        entry, run_id, session=session, current_user=current_user,
    )


@router.post("/{entry_id}/git/generate-message", response_model=GitToolGenerateMessageResponse)
def generate_git_message_for_entry(
    entry_id: str,
    req: GitToolGenerateMessageRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)

    try:
        if entry.mode == "local":
            context_payload = collect_git_commit_context(req.cwd, max_files=req.max_files)
        else:
            payload, error_response = _fetch_remote_json(
                entry,
                "POST",
                "/git-tools/context",
                json_body=GitToolContextRequest(
                    cwd=req.cwd,
                    max_files=req.max_files,
                ).model_dump(),
                timeout=30,
            )
            if error_response is not None:
                _raise_remote_json_error(error_response)
            context_payload = GitToolContextResponse.model_validate(payload).model_dump()

        provider_id, base_url, api_key, resolved_model, extra_providers = resolve_ai_git_commit_runtime_config(
            session=session,
            current_user=current_user,
            provider=req.provider,
            base_url=req.base_url,
            api_key=req.api_key,
            model=req.model,
        )
        draft = generate_ai_git_commit_draft(
            context_text=str(context_payload["prompt_context"]),
            provider_id=provider_id,
            base_url=base_url,
            api_key=api_key,
            model=resolved_model,
            style=req.style,
            include_body=req.include_body,
            force_split_reason=str(context_payload.get("split_reason") or "").strip() or None,
            extra_providers=extra_providers,
        )
    except GitToolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AiGitCommitError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    inspect_payload = GitToolInspectResponse.model_validate(
        {
            key: value
            for key, value in context_payload.items()
            if key in GitToolInspectResponse.model_fields
        }
    )
    return GitToolGenerateMessageResponse(
        inspect=inspect_payload,
        **draft,
    )


@router.post("/{entry_id}/git/reduce", response_model=GitToolReduceResponse)
def reduce_git_message_for_entry(
    entry_id: str,
    req: GitToolReduceRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)

    try:
        if entry.mode == "local":
            reduction_input = None
        else:
            payload, error_response = _fetch_remote_json(
                entry,
                "POST",
                "/git-tools/reduction-input",
                json_body=GitToolReductionInputRequest(cwd=req.cwd).model_dump(),
                timeout=60,
            )
            if error_response is not None:
                _raise_remote_json_error(error_response)
            reduction_input = GitToolReductionInputResponse.model_validate(payload).model_dump()

        provider_id, base_url, api_key, resolved_model, extra_providers = resolve_ai_git_commit_runtime_config(
            session=session,
            current_user=current_user,
            provider=req.provider,
            base_url=req.base_url,
            api_key=req.api_key,
            model=req.model,
        )
        reduction_payload = generate_ai_git_commit_draft_hierarchical(
            cwd=req.cwd if entry.mode == "local" else None,
            provider_id=provider_id,
            base_url=base_url,
            api_key=api_key,
            model=resolved_model,
            style=req.style,
            include_body=req.include_body,
            extra_providers=extra_providers,
            branch_factor=req.branch_factor,
            reduction_input=reduction_input,
        )
    except GitToolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AiGitCommitError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return GitToolReduceResponse.model_validate(reduction_payload)


@router.post("/{entry_id}/git/reduce-and-commit", response_model=GitToolReduceAndCommitResponse)
def reduce_and_commit_git_for_entry(
    entry_id: str,
    req: GitToolReduceAndCommitRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)

    try:
        if entry.mode == "local":
            reduction_input = None
        else:
            payload, error_response = _fetch_remote_json(
                entry,
                "POST",
                "/git-tools/reduction-input",
                json_body=GitToolReductionInputRequest(cwd=req.cwd).model_dump(),
                timeout=60,
            )
            if error_response is not None:
                _raise_remote_json_error(error_response)
            reduction_input = GitToolReductionInputResponse.model_validate(payload).model_dump()

        provider_id, base_url, api_key, resolved_model, extra_providers = resolve_ai_git_commit_runtime_config(
            session=session,
            current_user=current_user,
            provider=req.provider,
            base_url=req.base_url,
            api_key=req.api_key,
            model=req.model,
        )
        reduction_payload = generate_ai_git_commit_draft_hierarchical(
            cwd=req.cwd if entry.mode == "local" else None,
            provider_id=provider_id,
            base_url=base_url,
            api_key=api_key,
            model=resolved_model,
            style=req.style,
            include_body=req.include_body,
            extra_providers=extra_providers,
            branch_factor=req.branch_factor,
            reduction_input=reduction_input,
        )

        if entry.mode == "local":
            commit_payload = create_git_commit(
                req.cwd,
                subject=str(reduction_payload["subject"]),
                body=[str(item) for item in reduction_payload["body"]],
                add_all=req.add_all,
            )
        else:
            payload, error_response = _fetch_remote_json(
                entry,
                "POST",
                "/git-tools/commit",
                json_body=GitToolCommitRequest(
                    cwd=req.cwd,
                    subject=str(reduction_payload["subject"]),
                    body=[str(item) for item in reduction_payload["body"]],
                    add_all=req.add_all,
                ).model_dump(),
                timeout=30,
            )
            if error_response is not None:
                _raise_remote_json_error(error_response)
            commit_payload = GitToolCommitResponse.model_validate(payload).model_dump()
    except GitToolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AiGitCommitError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return GitToolReduceAndCommitResponse(
        commit=GitToolCommitResponse.model_validate(commit_payload),
        **GitToolReduceResponse.model_validate(reduction_payload).model_dump(),
    )


@router.post("/{entry_id}/git/commit", response_model=GitToolCommitResponse)
def commit_git_for_entry(
    entry_id: str,
    req: GitToolCommitRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)

    try:
        if entry.mode == "local":
            return create_git_commit(
                req.cwd,
                subject=req.subject,
                body=req.body,
                add_all=req.add_all,
            )
    except GitToolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload, error_response = _fetch_remote_json(
        entry,
        "POST",
        "/git-tools/commit",
        json_body=req.model_dump(),
        timeout=30,
    )
    if error_response is not None:
        _raise_remote_json_error(error_response)
    return GitToolCommitResponse.model_validate(payload)


@router.post("/{entry_id}/git/generate-and-commit", response_model=GitToolGenerateAndCommitResponse)
def generate_and_commit_git_for_entry(
    entry_id: str,
    req: GitToolGenerateAndCommitRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)

    try:
        if entry.mode == "local":
            context_payload = collect_git_commit_context(req.cwd, max_files=req.max_files)
        else:
            payload, error_response = _fetch_remote_json(
                entry,
                "POST",
                "/git-tools/context",
                json_body=GitToolContextRequest(
                    cwd=req.cwd,
                    max_files=req.max_files,
                ).model_dump(),
                timeout=30,
            )
            if error_response is not None:
                _raise_remote_json_error(error_response)
            context_payload = GitToolContextResponse.model_validate(payload).model_dump()

        provider_id, base_url, api_key, resolved_model, extra_providers = resolve_ai_git_commit_runtime_config(
            session=session,
            current_user=current_user,
            provider=req.provider,
            base_url=req.base_url,
            api_key=req.api_key,
            model=req.model,
        )
        draft = generate_ai_git_commit_draft(
            context_text=str(context_payload["prompt_context"]),
            provider_id=provider_id,
            base_url=base_url,
            api_key=api_key,
            model=resolved_model,
            style=req.style,
            include_body=req.include_body,
            force_split_reason=str(context_payload.get("split_reason") or "").strip() or None,
            extra_providers=extra_providers,
        )

        if entry.mode == "local":
            commit_payload = create_git_commit(
                req.cwd,
                subject=str(draft["subject"]),
                body=[str(item) for item in draft["body"]],
                add_all=req.add_all,
            )
        else:
            payload, error_response = _fetch_remote_json(
                entry,
                "POST",
                "/git-tools/commit",
                json_body=GitToolCommitRequest(
                    cwd=req.cwd,
                    subject=str(draft["subject"]),
                    body=[str(item) for item in draft["body"]],
                    add_all=req.add_all,
                ).model_dump(),
                timeout=30,
            )
            if error_response is not None:
                _raise_remote_json_error(error_response)
            commit_payload = GitToolCommitResponse.model_validate(payload).model_dump()
    except GitToolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AiGitCommitError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    inspect_payload = GitToolInspectResponse.model_validate(
        {
            key: value
            for key, value in context_payload.items()
            if key in GitToolInspectResponse.model_fields
        }
    )
    return GitToolGenerateAndCommitResponse(
        inspect=inspect_payload,
        commit=GitToolCommitResponse.model_validate(commit_payload),
        **draft,
    )


@router.get("/{entry_id}/codex/overview")
def get_codex_overview_for_entry(
    entry_id: str,
    root_dir: str | None = Query(default=None),
    thread_offset: int = Query(default=0, ge=0),
    thread_limit: int | None = Query(default=None, ge=1, le=2000),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            return build_codex_overview(
                root_dir,
                session=session,
                thread_offset=thread_offset,
                thread_limit=thread_limit,
            )
        except Exception as exc:  # pragma: no cover - translated for HTTP callers
            _raise_codex_http_error(exc)

    params = {
        **({"root_dir": root_dir} if root_dir else {}),
        **({"thread_offset": thread_offset} if thread_offset else {}),
        **({"thread_limit": thread_limit} if thread_limit is not None else {}),
    } or None
    payload, error_response = _fetch_remote_json(
        entry,
        "GET",
        "/codex/overview",
        params=params,
        timeout=CODEX_REMOTE_READ_TIMEOUT_SECONDS,
    )
    if error_response is not None:
        return _proxy_response(error_response)
    try:
        cache_remote_codex_overview(entry.entry_id, payload, session=session)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"写入远端 Codex 缓存失败：{exc}") from exc
    if "thread_offset" in payload:
        return payload
    return paginate_codex_overview_payload(payload, thread_offset=thread_offset, thread_limit=thread_limit)


@router.get("/{entry_id}/codex/threads/{thread_id}")
def get_codex_thread_detail_for_entry(
    entry_id: str,
    thread_id: str,
    root_dir: str | None = Query(default=None),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            return build_codex_thread_detail(root_dir, thread_id, session=session)
        except Exception as exc:  # pragma: no cover - translated for HTTP callers
            _raise_codex_http_error(exc)

    params = {"root_dir": root_dir} if root_dir else None
    payload, error_response = _fetch_remote_json(
        entry,
        "GET",
        f"/codex/threads/{thread_id}",
        params=params,
        timeout=CODEX_REMOTE_READ_TIMEOUT_SECONDS,
    )
    if error_response is not None:
        return _proxy_response(error_response)
    try:
        cache_remote_codex_thread_detail(entry.entry_id, payload, session=session)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"写入远端 Codex 缓存失败：{exc}") from exc
    return payload


@router.get("/{entry_id}/codex/threads/{thread_id}/messages/{message_seq}/images")
def get_codex_thread_message_images_for_entry(
    entry_id: str,
    thread_id: str,
    message_seq: int,
    root_dir: str | None = Query(default=None),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            return build_codex_thread_message_images(root_dir, thread_id, message_seq, session=session)
        except Exception as exc:  # pragma: no cover - translated for HTTP callers
            _raise_codex_http_error(exc)

    params = {"root_dir": root_dir} if root_dir else None
    return _proxy_request(
        entry,
        "GET",
        f"/codex/threads/{thread_id}/messages/{message_seq}/images",
        params=params,
        timeout=CODEX_REMOTE_READ_TIMEOUT_SECONDS,
    )


@router.get("/{entry_id}/codex/workload")
def get_codex_workload_for_entry(
    entry_id: str,
    root_dir: str | None = Query(default=None),
    start_at: float | None = Query(default=None),
    end_at: float | None = Query(default=None),
    compact: bool = Query(default=False),
    include_segments: bool = Query(default=True),
    historical_day_summary_before: float | None = Query(default=None),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            return build_codex_workload(
                root_dir,
                session=session,
                start_at=start_at,
                end_at=end_at,
                compact=compact,
                include_segments=include_segments,
                historical_day_summary_before=historical_day_summary_before,
            )
        except Exception as exc:  # pragma: no cover - translated for HTTP callers
            _raise_codex_http_error(exc)

    params: Dict[str, Any] = {}
    if root_dir:
        params["root_dir"] = root_dir
    if start_at is not None:
        params["start_at"] = start_at
    if end_at is not None:
        params["end_at"] = end_at
    if compact:
        params["compact"] = True
    if not include_segments:
        params["include_segments"] = False
    if historical_day_summary_before is not None:
        params["historical_day_summary_before"] = historical_day_summary_before
    payload, error_response = _fetch_remote_json(
        entry,
        "GET",
        "/codex/workload",
        params=params or None,
        timeout=CODEX_REMOTE_WORKLOAD_TIMEOUT_SECONDS,
    )
    if error_response is not None:
        return _proxy_response(error_response)
    if start_at is None and end_at is None:
        try:
            cache_remote_codex_workload(entry.entry_id, payload, session=session)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"写入远端 Codex 缓存失败：{exc}") from exc
    return payload


@router.get("/local-codex/workload")
def get_local_codex_workload_for_user(
    root_dir: str | None = Query(default=None),
    start_at: float | None = Query(default=None),
    end_at: float | None = Query(default=None),
    compact: bool = Query(default=False),
    include_segments: bool = Query(default=True),
    historical_day_summary_before: float | None = Query(default=None),
    session: Session = Depends(get_session),
    _current_user: User = Depends(get_current_user_from_token),
):
    try:
        return build_codex_workload(
            root_dir,
            session=session,
            start_at=start_at,
            end_at=end_at,
            compact=compact,
            include_segments=include_segments,
            historical_day_summary_before=historical_day_summary_before,
        )
    except Exception as exc:  # pragma: no cover - translated for HTTP callers
        _raise_codex_http_error(exc)


def _parse_daily_summary_entry_ids(entry_ids: str | None) -> list[str]:
    ids: list[str] = []
    seen: set[str] = set()
    for part in str(entry_ids or "").split(","):
        entry_id = part.strip()
        if not entry_id or entry_id in seen:
            continue
        ids.append(entry_id)
        seen.add(entry_id)
    return ids


def _get_daily_summary_entries(
    session: Session,
    current_user: User,
    entry_ids: list[str],
) -> list[UserDevice]:
    if not entry_ids:
        raise HTTPException(status_code=400, detail="请选择至少一个设备")

    rows = session.exec(
        select(UserDevice).where(
            UserDevice.user_id == current_user.id,
            UserDevice.entry_id.in_(entry_ids),
            UserDevice.is_active == True,  # noqa: E712
        )
    ).all()
    row_map = {row.entry_id: row for row in rows}
    missing_ids = [entry_id for entry_id in entry_ids if entry_id not in row_map]
    if missing_ids:
        raise HTTPException(status_code=404, detail=f"设备不存在或不可用：{', '.join(missing_ids)}")
    return [row_map[entry_id] for entry_id in entry_ids]


def _daily_summary_entry_label(entry: UserDevice | dict[str, Any]) -> str:
    return codex_summary_entry_label(entry)


def _snapshot_daily_summary_entries(entries: list[UserDevice]) -> list[dict[str, Any]]:
    return snapshot_codex_summary_entries(entries)


def _build_multi_daily_summary_identity(entry_specs: list[dict[str, Any]]) -> tuple[str, dict[str, str]]:
    return build_multi_codex_summary_identity(entry_specs)


def _collect_remote_entry_daily_summary_source(
    entry_spec: dict[str, Any],
    target_date_text: str,
    *,
    user_id: int | None,
    session: Session,
) -> dict[str, Any]:
    return collect_remote_codex_entry_daily_summary_source(
        entry_spec,
        target_date_text,
        user_id=user_id,
        session=session,
    )


def _collect_multi_daily_summary_source(
    entry_specs: list[dict[str, Any]],
    root_identity: dict[str, str],
    target_date_text: str,
    *,
    user_id: int | None,
    session: Session,
) -> dict[str, Any]:
    return collect_multi_codex_daily_summary_source(
        entry_specs,
        root_identity,
        target_date_text=target_date_text,
        user_id=user_id,
        session=session,
    )


@router.get("/codex/daily-summary/latest", response_model=CodexDailySummaryRunRead)
def get_latest_codex_daily_summary_for_entries(
    entry_ids: str = Query(default=""),
    date: str = Query(default=""),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entries = _get_daily_summary_entries(
        session,
        current_user,
        _parse_daily_summary_entry_ids(entry_ids),
    )
    entry_specs = _snapshot_daily_summary_entries(entries)
    scope_key, root_identity = _build_multi_daily_summary_identity(entry_specs)
    try:
        return get_codex_daily_summary_latest_run_by_root_key(
            scope_key,
            root_identity["root_key"],
            date,
            session=session,
        )
    except Exception as exc:  # pragma: no cover - translated for HTTP callers
        _raise_codex_http_error(exc)


@router.post("/codex/daily-summary/runs", response_model=CodexDailySummaryRunRead)
def create_codex_daily_summary_run_for_entries(
    req: CodexDailySummaryMultiRunRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entries = _get_daily_summary_entries(session, current_user, list(req.entry_ids or []))
    entry_specs = _snapshot_daily_summary_entries(entries)
    scope_key, root_identity = _build_multi_daily_summary_identity(entry_specs)
    user_id = current_user.id

    def source_loader(active_session: Session) -> dict[str, Any]:
        return _collect_multi_daily_summary_source(
            entry_specs,
            root_identity,
            req.date,
            user_id=user_id,
            session=active_session,
        )

    try:
        return start_codex_daily_summary_run(
            scope_key,
            None,
            req.date,
            model=req.model,
            user_id=user_id,
            force=req.force,
            session=session,
            root_identity=root_identity,
            source_loader=source_loader,
        )
    except Exception as exc:  # pragma: no cover - translated for HTTP callers
        _raise_codex_http_error(exc)


@router.get("/codex/daily-summary/runs/{run_id}", response_model=CodexDailySummaryRunRead)
def get_codex_daily_summary_run_for_entries(
    run_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    run = session.get(CodexDailySummaryRun, run_id)
    if (
        run is None
        or str(run.scope_key or "").split(":", 1)[0] != "entries"
        or (run.user_id is not None and run.user_id != current_user.id)
    ):
        raise HTTPException(status_code=404, detail="Codex daily summary run not found")
    return serialize_codex_daily_summary_run(run)


@router.post("/{entry_id}/codex/daily-summary/generate")
def generate_codex_daily_summary_for_entry(
    entry_id: str,
    req: CodexDailySummaryGenerateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            return build_codex_daily_summary(
                req.root_dir,
                req.date,
                model=req.model,
                user_id=current_user.id,
                session=session,
            )
        except Exception as exc:  # pragma: no cover - translated for HTTP callers
            _raise_codex_http_error(exc)

    return _proxy_request(
        entry,
        "POST",
        "/codex/daily-summary/generate",
        json_body=req.model_dump(),
        timeout=15 * 60,
    )


@router.get("/{entry_id}/codex/daily-summary/latest", response_model=CodexDailySummaryRunRead)
def get_latest_codex_daily_summary_for_entry(
    entry_id: str,
    date: str,
    root_dir: str | None = Query(default=None),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            return get_codex_daily_summary_latest_run(
                f"entry:{entry.entry_id}",
                root_dir,
                date,
                session=session,
            )
        except Exception as exc:  # pragma: no cover - translated for HTTP callers
            _raise_codex_http_error(exc)

    params = {"date": date}
    if root_dir:
        params["root_dir"] = root_dir
    return _proxy_request(entry, "GET", "/codex/daily-summary/latest", params=params, timeout=20)


@router.post("/{entry_id}/codex/daily-summary/runs", response_model=CodexDailySummaryRunRead)
def create_codex_daily_summary_run_for_entry(
    entry_id: str,
    req: CodexDailySummaryRunRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            return start_codex_daily_summary_run(
                f"entry:{entry.entry_id}",
                req.root_dir,
                req.date,
                model=req.model,
                user_id=current_user.id,
                force=req.force,
                session=session,
            )
        except Exception as exc:  # pragma: no cover - translated for HTTP callers
            _raise_codex_http_error(exc)

    return _proxy_request(
        entry,
        "POST",
        "/codex/daily-summary/runs",
        json_body=req.model_dump(),
        timeout=20,
    )


@router.get("/{entry_id}/codex/daily-summary/runs/{run_id}", response_model=CodexDailySummaryRunRead)
def get_codex_daily_summary_run_for_entry(
    entry_id: str,
    run_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            return get_codex_daily_summary_run(
                f"entry:{entry.entry_id}",
                run_id,
                session=session,
            )
        except Exception as exc:  # pragma: no cover - translated for HTTP callers
            _raise_codex_http_error(exc)

    return _proxy_request(
        entry,
        "GET",
        f"/codex/daily-summary/runs/{run_id}",
        timeout=20,
    )


def _rime_entry_label(entry: UserDevice) -> str:
    return entry.name or entry.device_id or entry.entry_id


def _collect_rime_history_article_for_entry(
    entry: UserDevice,
    *,
    limit: int,
    page: int | None = None,
    page_size: int | None = None,
) -> dict[str, Any]:
    if entry.mode == "local":
        return collect_rime_context_prediction_history_article(limit=limit, page=page, page_size=page_size)

    params: dict[str, Any] = {"limit": limit}
    if page is not None:
        params["page"] = page
    if page_size is not None:
        params["page_size"] = page_size

    try:
        payload, error_response = _fetch_remote_json(
            entry,
            "GET",
            "/rime/context-prediction/history-article",
            params=params,
            timeout=30,
        )
    except HTTPException as exc:
        return make_rime_context_prediction_history_unavailable(
            status="remote_unreachable",
            message=f"远程设备接口不可用：{exc.detail}",
        )

    if error_response is not None:
        status = "remote_unsupported" if error_response.status_code == 404 else "remote_error"
        message = (
            "该设备尚未部署小狼毫输入历史接口。"
            if error_response.status_code == 404
            else f"远程设备返回 HTTP {error_response.status_code}：{_extract_remote_json_detail(error_response)}"
        )
        return make_rime_context_prediction_history_unavailable(status=status, message=message)

    if not isinstance(payload, dict):
        return make_rime_context_prediction_history_unavailable(
            status="remote_error",
            message="远程设备返回了无效的小狼毫输入历史数据。",
        )

    return payload


@router.get("/{entry_id}/rime/context-prediction/tree")
def get_rime_context_prediction_tree_for_entry(
    entry_id: str,
    source: str = Query("snapshot"),
    limit: int = Query(50000, ge=1, le=50000),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return collect_rime_context_prediction_tree(limit=limit, source=source)

    try:
        payload, error_response = _fetch_remote_json(
            entry,
            "GET",
            "/rime/context-prediction/tree",
            params={"source": source, "limit": limit},
            timeout=20,
        )
    except HTTPException as exc:
        return make_rime_context_prediction_unavailable(
            status="remote_unreachable",
            message=f"远程设备接口不可用：{exc.detail}",
        )

    if error_response is not None:
        status = "remote_unsupported" if error_response.status_code == 404 else "remote_error"
        message = (
            "该设备尚未部署小狼毫预测查看接口。"
            if error_response.status_code == 404
            else f"远程设备返回 HTTP {error_response.status_code}：{_extract_remote_json_detail(error_response)}"
        )
        return make_rime_context_prediction_unavailable(status=status, message=message)

    if not isinstance(payload, dict):
        return make_rime_context_prediction_unavailable(
            status="remote_error",
            message="远程设备返回了无效的小狼毫预测索引数据。",
        )

    return payload


@router.post("/{entry_id}/rime/context-prediction/tree/refresh")
def post_rime_context_prediction_tree_refresh_for_entry(
    entry_id: str,
    source: str = Query("snapshot"),
    limit: int = Query(50000, ge=1, le=50000),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            return refresh_rime_context_prediction_tree(limit=limit, source=source)
        except RimeContextPredictionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        payload, error_response = _fetch_remote_json(
            entry,
            "POST",
            "/rime/context-prediction/tree/refresh",
            params={"source": source, "limit": limit},
            timeout=60,
        )
    except HTTPException as exc:
        return make_rime_context_prediction_unavailable(
            status="remote_unreachable",
            message=f"远程设备接口不可用：{exc.detail}",
        )

    if error_response is not None:
        status = "remote_unsupported" if error_response.status_code == 404 else "remote_error"
        message = (
            "该设备尚未部署小狼毫预测更新接口。"
            if error_response.status_code == 404
            else f"远程设备返回 HTTP {error_response.status_code}：{_extract_remote_json_detail(error_response)}"
        )
        return make_rime_context_prediction_unavailable(status=status, message=message)

    if not isinstance(payload, dict):
        return make_rime_context_prediction_unavailable(
            status="remote_error",
            message="远程设备返回了无效的小狼毫预测更新结果。",
        )

    return payload


@router.post("/{entry_id}/rime/context-prediction/weight-compare")
def post_rime_context_weight_compare_for_entry(
    entry_id: str,
    req: RimeWeightCompareRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return collect_rime_context_weight_compare(
            req.candidates,
            source=req.source,
            limit=req.limit,
        )

    try:
        payload, error_response = _fetch_remote_json(
            entry,
            "POST",
            "/rime/context-prediction/weight-compare",
            json_body=req.model_dump(),
            timeout=30,
        )
    except HTTPException as exc:
        return make_rime_context_weight_compare_unavailable(
            status="remote_unreachable",
            message=f"远程设备接口不可用：{exc.detail}",
        )

    if error_response is not None:
        status = "remote_unsupported" if error_response.status_code == 404 else "remote_error"
        message = (
            "该设备尚未部署小狼毫权重对比接口。"
            if error_response.status_code == 404
            else f"远程设备返回 HTTP {error_response.status_code}：{_extract_remote_json_detail(error_response)}"
        )
        return make_rime_context_weight_compare_unavailable(status=status, message=message)

    if not isinstance(payload, dict):
        return make_rime_context_weight_compare_unavailable(
            status="remote_error",
            message="远程设备返回了无效的小狼毫权重对比数据。",
        )

    return payload


@router.post("/{entry_id}/rime/context-prediction/weight-compare/adjust")
def post_rime_context_weight_compare_adjust_for_entry(
    entry_id: str,
    req: RimeWeightCompareAdjustRequest,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            payload = adjust_rime_context_weight_compare_candidate(
                prefix=req.prefix,
                candidate=req.candidate,
                weight=req.weight,
                candidates=req.candidates,
                source=req.source,
                limit=req.limit,
            )
            background_tasks.add_task(rebuild_rime_context_prediction_snapshot, None, allow_snapshot_fallback=True)
            return payload
        except RimeContextPredictionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        payload, error_response = _fetch_remote_json(
            entry,
            "POST",
            "/rime/context-prediction/weight-compare/adjust",
            json_body=req.model_dump(),
            timeout=30,
        )
    except HTTPException as exc:
        return make_rime_context_weight_compare_unavailable(
            status="remote_unreachable",
            message=f"远程设备接口不可用：{exc.detail}",
        )

    if error_response is not None:
        status = "remote_unsupported" if error_response.status_code == 404 else "remote_error"
        message = (
            "该设备尚未部署小狼毫权重调整接口。"
            if error_response.status_code == 404
            else f"远程设备返回 HTTP {error_response.status_code}：{_extract_remote_json_detail(error_response)}"
        )
        return make_rime_context_weight_compare_unavailable(status=status, message=message)

    if not isinstance(payload, dict):
        return make_rime_context_weight_compare_unavailable(
            status="remote_error",
            message="远程设备返回了无效的小狼毫权重调整结果。",
        )

    return payload


@router.get("/{entry_id}/rime/context-prediction/runtime-config")
def get_rime_runtime_config_for_entry(
    entry_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return collect_rime_runtime_config()

    try:
        payload, error_response = _fetch_remote_json(
            entry,
            "GET",
            "/rime/context-prediction/runtime-config",
            timeout=20,
        )
    except HTTPException as exc:
        return make_rime_performance_unavailable(
            status="remote_unreachable",
            message=f"远程设备接口不可用：{exc.detail}",
        )

    if error_response is not None:
        status = "remote_unsupported" if error_response.status_code == 404 else "remote_error"
        message = (
            "该设备尚未部署小狼毫运行配置接口。"
            if error_response.status_code == 404
            else f"远程设备返回 HTTP {error_response.status_code}：{_extract_remote_json_detail(error_response)}"
        )
        return make_rime_runtime_config_unavailable(status=status, message=message)

    if not isinstance(payload, dict):
        return make_rime_runtime_config_unavailable(
            status="remote_error",
            message="远程设备返回了无效的小狼毫运行配置数据。",
        )

    return payload


@router.patch("/{entry_id}/rime/context-prediction/runtime-config")
def patch_rime_runtime_config_for_entry(
    entry_id: str,
    req: RimeRuntimeConfigUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            return update_rime_runtime_config(req.config)
        except RimeContextPredictionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload, error_response = _fetch_remote_json(
        entry,
        "PATCH",
        "/rime/context-prediction/runtime-config",
        json_body=req.model_dump(),
        timeout=30,
    )
    if error_response is not None:
        if error_response.status_code == 404:
            return make_rime_runtime_config_unavailable(
                status="remote_unsupported",
                message="该设备尚未部署小狼毫运行配置保存接口。",
            )
        _raise_remote_json_error(error_response)
    return payload


@router.get("/{entry_id}/rime/context-prediction/performance")
def get_rime_performance_stats_for_entry(
    entry_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return collect_rime_performance_stats()

    try:
        payload, error_response = _fetch_remote_json(
            entry,
            "GET",
            "/rime/context-prediction/performance",
            timeout=20,
        )
    except HTTPException as exc:
        return make_rime_runtime_config_unavailable(
            status="remote_unreachable",
            message=f"远程设备接口不可用：{exc.detail}",
        )

    if error_response is not None:
        status = "remote_unsupported" if error_response.status_code == 404 else "remote_error"
        message = (
            "该设备尚未部署小狼毫性能调试接口。"
            if error_response.status_code == 404
            else f"远程设备返回 HTTP {error_response.status_code}：{_extract_remote_json_detail(error_response)}"
        )
        return make_rime_performance_unavailable(status=status, message=message)

    if not isinstance(payload, dict):
        return make_rime_performance_unavailable(
            status="remote_error",
            message="远程设备返回了无效的小狼毫性能统计数据。",
        )

    return payload


@router.post("/{entry_id}/rime/context-prediction/performance/reset")
def post_rime_performance_stats_reset_for_entry(
    entry_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            return reset_rime_performance_stats()
        except RimeContextPredictionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload, error_response = _fetch_remote_json(
        entry,
        "POST",
        "/rime/context-prediction/performance/reset",
        timeout=20,
    )
    if error_response is not None:
        if error_response.status_code == 404:
            return make_rime_performance_unavailable(
                status="remote_unsupported",
                message="该设备尚未部署小狼毫性能统计清零接口。",
            )
        _raise_remote_json_error(error_response)
    return payload


@router.get("/{entry_id}/rime/context-prediction/history-article")
def get_rime_context_prediction_history_article_for_entry(
    entry_id: str,
    limit: int = Query(20000, ge=1, le=200000),
    page: int | None = Query(None, ge=1),
    page_size: int | None = Query(None, ge=1, le=5000),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    return _collect_rime_history_article_for_entry(entry, limit=limit, page=page, page_size=page_size)


@router.put("/{entry_id}/rime/context-prediction/history-article")
def put_rime_context_prediction_history_article_for_entry(
    entry_id: str,
    req: RimeHistoryArticleSaveRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            return save_rime_context_prediction_history_article(req.content)
        except RimeContextPredictionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload, error_response = _fetch_remote_json(
        entry,
        "PUT",
        "/rime/context-prediction/history-article",
        json_body=req.model_dump(),
        timeout=60,
    )
    if error_response is not None:
        if error_response.status_code == 404:
            return make_rime_context_prediction_history_unavailable(
                status="remote_unsupported",
                message="该设备尚未部署小狼毫输入历史保存接口。",
            )
        _raise_remote_json_error(error_response)
    return payload


@router.get("/{entry_id}/rime/context-prediction/articles")
def get_rime_context_prediction_articles_for_entry(
    entry_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return collect_rime_context_prediction_articles(local_history_label=_rime_entry_label(entry))

    try:
        payload, error_response = _fetch_remote_json(
            entry,
            "GET",
            "/rime/context-prediction/articles",
            timeout=20,
        )
    except HTTPException as exc:
        return make_rime_context_prediction_articles_unavailable(
            status="remote_unreachable",
            message=f"远程设备接口不可用：{exc.detail}",
        )

    if error_response is not None:
        status = "remote_unsupported" if error_response.status_code == 404 else "remote_error"
        message = (
            "该设备尚未部署小狼毫导入文章接口。"
            if error_response.status_code == 404
            else f"远程设备返回 HTTP {error_response.status_code}：{_extract_remote_json_detail(error_response)}"
        )
        return make_rime_context_prediction_articles_unavailable(status=status, message=message)

    if not isinstance(payload, dict):
        return make_rime_context_prediction_articles_unavailable(
            status="remote_error",
            message="远程设备返回了无效的小狼毫导入文章数据。",
        )

    return payload


@router.get("/{entry_id}/rime/context-prediction/articles/{article_id}/content")
def get_rime_context_prediction_article_content_for_entry(
    entry_id: str,
    article_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(DEFAULT_HISTORY_ARTICLE_PAGE_SIZE, ge=1, le=20000),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return collect_rime_context_prediction_article_content(
            article_id,
            page=page,
            page_size=page_size,
            local_history_label=_rime_entry_label(entry),
        )

    try:
        payload, error_response = _fetch_remote_json(
            entry,
            "GET",
            f"/rime/context-prediction/articles/{article_id}/content",
            params={"page": page, "page_size": page_size},
            timeout=30,
        )
    except HTTPException as exc:
        return make_rime_context_prediction_article_content_unavailable(
            status="remote_unreachable",
            message=f"远程设备接口不可用：{exc.detail}",
        )

    if error_response is not None:
        status = "remote_unsupported" if error_response.status_code == 404 else "remote_error"
        message = (
            "该设备尚未部署小狼毫语料内容接口。"
            if error_response.status_code == 404
            else f"远程设备返回 HTTP {error_response.status_code}：{_extract_remote_json_detail(error_response)}"
        )
        return make_rime_context_prediction_article_content_unavailable(status=status, message=message)

    if not isinstance(payload, dict):
        return make_rime_context_prediction_article_content_unavailable(
            status="remote_error",
            message="远程设备返回了无效的小狼毫语料内容数据。",
        )

    return payload


@router.get("/{entry_id}/rime/context-prediction/lint")
def get_rime_context_prediction_lint_for_entry(
    entry_id: str,
    source: str = Query("all"),
    mode: str = Query("rules"),
    limit: int = Query(200, ge=1, le=1000),
    history_limit: int = Query(20000, ge=1, le=200000),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return collect_rime_context_prediction_lint(
            source=source,
            mode=mode,
            limit=limit,
            history_limit=history_limit,
        )

    try:
        payload, error_response = _fetch_remote_json(
            entry,
            "GET",
            "/rime/context-prediction/lint",
            params={
                "source": source,
                "mode": mode,
                "limit": limit,
                "history_limit": history_limit,
            },
            timeout=180 if mode == "ai" else 30,
        )
    except HTTPException as exc:
        return make_rime_context_prediction_lint_unavailable(
            status="remote_unreachable",
            message=f"远程设备接口不可用：{exc.detail}",
        )

    if error_response is not None:
        status = "remote_unsupported" if error_response.status_code == 404 else "remote_error"
        message = (
            "该设备尚未部署小狼毫语料检查接口。"
            if error_response.status_code == 404
            else f"远程设备返回 HTTP {error_response.status_code}：{_extract_remote_json_detail(error_response)}"
        )
        return make_rime_context_prediction_lint_unavailable(status=status, message=message)

    if not isinstance(payload, dict):
        return make_rime_context_prediction_lint_unavailable(
            status="remote_error",
            message="远程设备返回了无效的小狼毫语料检查数据。",
        )

    return payload


@router.post("/{entry_id}/rime/context-prediction/articles/from-device-history")
def post_rime_context_prediction_article_from_device_history_for_entry(
    entry_id: str,
    req: RimeDeviceHistoryImportRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    target_entry = _get_entry_or_404(session, current_user, entry_id)
    source_entry = _get_entry_or_404(session, current_user, req.source_entry_id)
    if target_entry.mode != "local":
        raise HTTPException(status_code=400, detail="当前版本只支持把输入历史汇总到本机主设备。")
    if target_entry.entry_id == source_entry.entry_id:
        raise HTTPException(status_code=400, detail="来源设备不能和主设备相同。")

    history_payload = _collect_rime_history_article_for_entry(source_entry, limit=req.limit)
    if not history_payload.get("available"):
        raise HTTPException(
            status_code=400,
            detail=history_payload.get("message") or "来源设备暂时没有可同步的输入历史。",
        )

    content = str(history_payload.get("content") or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="来源设备输入历史为空。")

    source_label = _rime_entry_label(source_entry)
    source_key = f"device_history:{source_entry.device_id or source_entry.entry_id}"
    try:
        payload = import_rime_context_prediction_article(
            title=f"输入历史 · {source_label}",
            content=content,
            enabled=req.enabled,
            source_type="device_history",
            source_key=source_key,
            source_label=f"输入历史 · {source_label}",
        )
    except RimeContextPredictionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    summary = history_payload.get("summary") if isinstance(history_payload.get("summary"), dict) else {}
    payload["message"] = (
        f"已同步 {source_label} 的输入历史："
        f"{int(summary.get('entry_count') or 0)} 条事件，"
        f"{int(summary.get('char_count') or len(content))} 个字符。"
    )
    return payload


@router.delete("/{entry_id}/rime/context-prediction/candidates")
def delete_rime_context_prediction_candidate_for_entry(
    entry_id: str,
    req: RimeCandidateDeleteRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            return delete_rime_context_prediction_candidate(
                context=req.context,
                prefix=req.prefix,
                candidate=req.candidate,
            )
        except RimeContextPredictionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload, error_response = _fetch_remote_json(
        entry,
        "DELETE",
        "/rime/context-prediction/candidates",
        json_body=req.model_dump(),
        timeout=60,
    )
    if error_response is not None:
        if error_response.status_code == 404:
            return make_rime_context_prediction_unavailable(
                status="remote_unsupported",
                message="该设备尚未部署小狼毫候选删除接口。",
            )
        _raise_remote_json_error(error_response)
    return payload


@router.patch("/{entry_id}/rime/context-prediction/candidates")
def patch_rime_context_prediction_candidate_for_entry(
    entry_id: str,
    req: RimeCandidateUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            return update_rime_context_prediction_candidate(
                original_context=req.original_context,
                original_prefix=req.original_prefix,
                original_candidate=req.original_candidate,
                context=req.context,
                prefix=req.prefix,
                candidate=req.candidate,
                weight=req.weight,
            )
        except RimeContextPredictionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload, error_response = _fetch_remote_json(
        entry,
        "PATCH",
        "/rime/context-prediction/candidates",
        json_body=req.model_dump(exclude_none=True),
        timeout=60,
    )
    if error_response is not None:
        if error_response.status_code == 404:
            return make_rime_context_prediction_unavailable(
                status="remote_unsupported",
                message="该设备尚未部署小狼毫候选修改接口。",
            )
        _raise_remote_json_error(error_response)
    return payload


@router.post("/{entry_id}/rime/context-prediction/articles")
def post_rime_context_prediction_article_for_entry(
    entry_id: str,
    req: RimeArticleImportRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            return import_rime_context_prediction_article(
                title=req.title,
                content=req.content,
                enabled=req.enabled,
                source_type=req.source_type or "imported_article",
                weight_multiplier=req.weight_multiplier,
            )
        except RimeContextPredictionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload, error_response = _fetch_remote_json(
        entry,
        "POST",
        "/rime/context-prediction/articles",
        json_body=req.model_dump(),
        timeout=60,
    )
    if error_response is not None:
        if error_response.status_code == 404:
            return make_rime_context_prediction_articles_unavailable(
                status="remote_unsupported",
                message="该设备尚未部署小狼毫导入文章接口。",
            )
        _raise_remote_json_error(error_response)
    return payload


@router.patch("/{entry_id}/rime/context-prediction/articles/{article_id}")
def patch_rime_context_prediction_article_for_entry(
    entry_id: str,
    article_id: str,
    req: RimeArticleUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            return update_rime_context_prediction_article(
                article_id,
                title=req.title,
                enabled=req.enabled,
            )
        except RimeContextPredictionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload, error_response = _fetch_remote_json(
        entry,
        "PATCH",
        f"/rime/context-prediction/articles/{article_id}",
        json_body=req.model_dump(exclude_none=True),
        timeout=60,
    )
    if error_response is not None:
        if error_response.status_code == 404:
            return make_rime_context_prediction_articles_unavailable(
                status="remote_unsupported",
                message="该设备尚未部署小狼毫导入文章接口，或没有这篇文章。",
            )
        _raise_remote_json_error(error_response)
    return payload


@router.put("/{entry_id}/rime/context-prediction/articles/{article_id}/content")
def put_rime_context_prediction_article_content_for_entry(
    entry_id: str,
    article_id: str,
    req: RimeArticleContentSaveRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            return save_rime_context_prediction_article_content(
                article_id,
                req.content,
                page=req.page,
                page_size=req.page_size,
                local_history_label=_rime_entry_label(entry),
            )
        except RimeContextPredictionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload, error_response = _fetch_remote_json(
        entry,
        "PUT",
        f"/rime/context-prediction/articles/{article_id}/content",
        json_body=req.model_dump(),
        timeout=60,
    )
    if error_response is not None:
        if error_response.status_code == 404:
            return make_rime_context_prediction_article_content_unavailable(
                status="remote_unsupported",
                message="该设备尚未部署小狼毫语料编辑接口，或没有这篇语料。",
            )
        _raise_remote_json_error(error_response)
    return payload


@router.delete("/{entry_id}/rime/context-prediction/articles/{article_id}")
def delete_rime_context_prediction_article_for_entry(
    entry_id: str,
    article_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        try:
            return delete_rime_context_prediction_article(article_id)
        except RimeContextPredictionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload, error_response = _fetch_remote_json(
        entry,
        "DELETE",
        f"/rime/context-prediction/articles/{article_id}",
        timeout=60,
    )
    if error_response is not None:
        if error_response.status_code == 404:
            return make_rime_context_prediction_articles_unavailable(
                status="remote_unsupported",
                message="该设备尚未部署小狼毫导入文章接口，或没有这篇文章。",
            )
        _raise_remote_json_error(error_response)
    return payload


@router.get("/{entry_id}/files/roots")
def get_filesystem_roots_for_entry(
    entry_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return {"roots": list_available_roots()}
    return _proxy_request(entry, "GET", "/fs/roots")


@router.post("/{entry_id}/files/list_dir")
def list_directory_for_entry(
    entry_id: str,
    req: DirectoryListRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return list_directory_items(
            req.root,
            req.path,
            absolute_path=req.absolute_path,
            sort_program=req.sort_program,
            recursive_stats_source=req.recursive_stats_source,
            session=session,
        )
    return _proxy_request(entry, "POST", "/fs/scoped/list_dir", json_body=_filesystem_payload(req))


@router.post("/{entry_id}/files/images/list")
def list_images_for_entry(
    entry_id: str,
    req: RootScopedRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return list_image_entries(req.root, req.path, absolute_path=req.absolute_path, session=session)

    payload, error_response = _fetch_remote_json(
        entry,
        "POST",
        "/fs/images/list",
        json_body=_filesystem_payload(req),
    )
    if error_response is not None:
        return _proxy_response(error_response)
    assert isinstance(payload, dict)
    _index_device_media_payload(session, entry, req.root, payload, response_key="images")
    return payload


@router.post("/{entry_id}/files/media/list")
def list_media_for_entry(
    entry_id: str,
    req: MediaListRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return list_media_entries(
            req.root,
            req.path,
            absolute_path=req.absolute_path,
            recursive=req.recursive,
            scan_limit=req.scan_limit,
            session=session,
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
        )

    payload, error_response = _fetch_remote_json(
        entry,
        "POST",
        "/fs/media/list",
        json_body=_filesystem_payload(req),
        timeout=REMOTE_MEDIA_LIST_TIMEOUT_SECONDS,
    )
    if error_response is not None:
        return _proxy_response(error_response)
    assert isinstance(payload, dict)
    _index_device_media_payload(session, entry, req.root, payload, response_key="media")
    return payload


@router.post("/{entry_id}/files/media/list/tasks")
def start_media_list_for_entry_task(
    entry_id: str,
    req: MediaListRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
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


@router.get("/{entry_id}/files/media/list/tasks/{task_id}")
def get_media_list_for_entry_task(
    entry_id: str,
    task_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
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


@router.post("/{entry_id}/files/duplicates")
def list_duplicate_files_for_entry(
    entry_id: str,
    req: DuplicateListRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return list_duplicate_file_groups(
            req.root,
            req.path,
            absolute_path=req.absolute_path,
            recursive=req.recursive,
            rules=req.rules,
            filter_rules=req.filter_rules,
            sort_mode=req.sort_mode,
            source=req.source,
            min_size=req.min_size,
            scan_limit=req.scan_limit,
            snapshot_id=req.snapshot_id,
            page=req.page,
            page_size=req.page_size,
        )

    return _proxy_request(
        entry,
        "POST",
        "/fs/duplicates",
        json_body=_filesystem_payload(req),
        timeout=120,
    )


@router.post("/{entry_id}/files/duplicates/tasks")
def start_duplicate_file_task_for_entry(
    entry_id: str,
    req: DuplicateListRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return start_duplicate_file_analysis(
            req.root,
            req.path,
            absolute_path=req.absolute_path,
            recursive=req.recursive,
            rules=req.rules,
            filter_rules=req.filter_rules,
            sort_mode=req.sort_mode,
            source=req.source,
            min_size=req.min_size,
            scan_limit=req.scan_limit,
            page=req.page,
            page_size=req.page_size,
        )

    return _proxy_request(
        entry,
        "POST",
        "/fs/duplicates/tasks",
        json_body=_filesystem_payload(req),
        timeout=120,
    )


@router.get("/{entry_id}/files/duplicates/tasks/{task_id}")
def get_duplicate_file_task_for_entry(
    entry_id: str,
    task_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return get_duplicate_analysis_task_snapshot(task_id, page=page, page_size=page_size)

    return _proxy_request(
        entry,
        "GET",
        f"/fs/duplicates/tasks/{task_id}",
        params={"page": page, "page_size": page_size},
        timeout=30,
    )


@router.post("/{entry_id}/files/weight")
def update_file_weight_for_entry(
    entry_id: str,
    req: DeviceFileWeightUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return update_device_file_weight_for_request(req, session, device_id=entry.device_id)

    payload, error_response = _fetch_remote_json(
        entry,
        "POST",
        "/fs/weight",
        json_body=_filesystem_payload(req),
    )
    if error_response is not None:
        return _proxy_response(error_response)

    assert isinstance(payload, dict)
    try:
        file_identity = _resolve_device_file_identity(entry, req.root, req.path, req.absolute_path)
        update_device_file_weight(
            session,
            entry.device_id,
            file_identity,
            weight=int(payload.get("weight", req.weight)),
        )
    except (HTTPException, ValueError):
        pass
    return payload


@router.post("/{entry_id}/files/delete")
def delete_file_for_entry(
    entry_id: str,
    req: DeleteEntryRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return delete_scoped_entry(
            req.root,
            req.path,
            absolute_path=req.absolute_path,
            recursive=req.recursive,
            metadata={
                "entry_id": entry.entry_id,
                "device_id": entry.device_id,
            },
        )
    return _proxy_request(entry, "POST", "/fs/delete", json_body=_filesystem_payload(req), timeout=15 * 60)


@router.post("/{entry_id}/files/delete/async")
def start_delete_file_for_entry(
    entry_id: str,
    req: DeleteEntryRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return enqueue_delete_scoped_entry(
            req.root,
            req.path,
            absolute_path=req.absolute_path,
            recursive=req.recursive,
            metadata={
                "entry_id": entry.entry_id,
                "device_id": entry.device_id,
            },
        )
    return _proxy_request(entry, "POST", "/fs/delete/async", json_body=_filesystem_payload(req), timeout=20)


@router.get("/{entry_id}/files/delete-tasks")
def list_delete_tasks_for_entry(
    entry_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return list_delete_task_snapshots(entry_id=entry.entry_id)
    return _proxy_request(entry, "GET", "/fs/delete-tasks", timeout=20)


@router.get("/{entry_id}/files/delete-tasks/{task_id}")
def get_delete_task_for_entry(
    entry_id: str,
    task_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return get_delete_task_snapshot(task_id, entry_id=entry.entry_id)
    return _proxy_request(entry, "GET", f"/fs/delete-tasks/{task_id}", timeout=20)


@router.post("/{entry_id}/files/labelme/rename")
def rename_labelme_file_for_entry(
    entry_id: str,
    req: LabelmeRenameRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return rename_labelme_annotation_pair(req)
    return _proxy_request(entry, "POST", "/fs/labelme/rename", json_body=_filesystem_payload(req))


@router.post("/{entry_id}/files/reveal")
def reveal_file_for_entry(
    entry_id: str,
    req: RootScopedRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return reveal_scoped_entry(
            req.root,
            req.path,
            absolute_path=req.absolute_path,
        )
    return _proxy_request(entry, "POST", "/fs/reveal", json_body=_filesystem_payload(req))


@router.post("/{entry_id}/files/open-local-browser")
def open_file_in_local_browser_for_entry(
    entry_id: str,
    req: RootScopedRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode != "local":
        return {
            "ok": False,
            "supported": False,
            "launched": False,
            "method": "",
            "detail": "只有本机设备文件支持直接用本地浏览器打开",
            "root": req.root,
            "path": req.path,
            "absolute_path": req.absolute_path,
            "target_path": req.absolute_path or req.path,
            "directory_path": "",
        }
    return open_scoped_file_in_local_browser(
        req.root,
        req.path,
        absolute_path=req.absolute_path,
    )


@router.post("/{entry_id}/files/sync")
def sync_device_files_for_entry(
    entry_id: str,
    req: DeviceFileSyncRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return sync_device_file_records(req, session, device_id=entry.device_id)

    payload, error_response = _fetch_remote_json(
        entry,
        "POST",
        "/fs/device-files/sync",
        json_body=_filesystem_payload(req),
    )
    if error_response is not None:
        return _proxy_response(error_response)

    sync_device_file_records(req, session, device_id=entry.device_id)
    return payload


@router.post("/{entry_id}/files/scan")
def scan_device_files_for_entry(
    entry_id: str,
    req: DeviceFileScanRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return scan_device_file_records(req, session, device_id=entry.device_id)

    payload, error_response = _fetch_remote_json(
        entry,
        "POST",
        "/fs/device-files/scan",
        json_body=_filesystem_payload(req),
        timeout=30,
    )
    if error_response is not None:
        return _proxy_response(error_response)

    assert isinstance(payload, dict)
    _mirror_scanned_device_files_to_cache(session, entry, req, payload)
    return payload


@router.get("/{entry_id}/files/content")
def get_file_content_for_entry(
    entry_id: str,
    request: Request,
    root: Optional[str] = Query(None),
    path: str = Query(""),
    absolute_path: str = Query(""),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return build_file_response(root, path, absolute_path=absolute_path)

    params = {"path": path}
    if root:
        params["root"] = root
    if absolute_path:
        params["absolute_path"] = absolute_path
    return _proxy_request(
        entry,
        "GET",
        "/fs/content",
        params=params,
        forwarded_headers={
            "Range": request.headers.get("range"),
            "If-Range": request.headers.get("if-range"),
        },
        stream_response=True,
    )


@router.get("/{entry_id}/files/text")
def get_file_text_for_entry(
    entry_id: str,
    root: Optional[str] = Query(None),
    path: str = Query(""),
    absolute_path: str = Query(""),
    encoding: str = Query("utf-8"),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return read_text_file(root, path, absolute_path=absolute_path, encoding=encoding)

    params = {"path": path, "encoding": encoding}
    if root:
        params["root"] = root
    if absolute_path:
        params["absolute_path"] = absolute_path

    payload, error_response = _fetch_remote_json(
        entry,
        "GET",
        "/fs/text",
        params=params,
    )
    if error_response is not None:
        return _proxy_response(error_response)
    return payload


@router.post("/{entry_id}/files/text")
def save_file_text_for_entry(
    entry_id: str,
    req: TextFileWriteRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return write_text_file(
            req.root,
            req.path,
            absolute_path=req.absolute_path,
            text=req.text,
            encoding=req.encoding,
        )

    payload, error_response = _fetch_remote_json(
        entry,
        "POST",
        "/fs/text",
        json_body=_filesystem_payload(req),
    )
    if error_response is not None:
        return _proxy_response(error_response)
    return payload


@router.post("/{entry_id}/files/ocr")
def preview_file_ocr_for_entry(
    entry_id: str,
    req: OcrPreviewRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if entry.mode == "local":
        return build_ocr_preview_response(
            req.root,
            req.path,
            absolute_path=req.absolute_path,
            shape_type=req.shape_type,
            options=req.options,
        )

    payload, error_response = _fetch_remote_json(
        entry,
        "POST",
        "/fs/ocr",
        json_body=_filesystem_payload(req),
    )
    if error_response is not None:
        return _proxy_response(error_response)
    return payload


@router.post("/{entry_id}/files/stream-url")
def get_file_stream_url_for_entry(
    entry_id: str,
    req: RootScopedRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    _get_entry_or_404(session, current_user, entry_id)
    payload = _filesystem_payload(req)
    token = _create_media_stream_token(current_user, entry_id, payload)
    return {
        "url": f"/api/device-entries/{entry_id}/files/stream?token={token}",
        "expires_in": MEDIA_STREAM_TOKEN_EXPIRE_HOURS * 60 * 60,
    }


@router.get("/{entry_id}/files/stream")
def stream_file_for_entry(
    entry_id: str,
    request: Request,
    token: str = Query(...),
    session: Session = Depends(get_session),
):
    entry, payload = _decode_media_stream_token(session, entry_id, token)

    root = payload.get("root")
    path = payload.get("path", "")
    absolute_path = payload.get("absolute_path", "")

    if entry.mode == "local":
        return build_file_response(root, path, absolute_path=absolute_path)

    params = {"path": path}
    if root:
        params["root"] = root
    if absolute_path:
        params["absolute_path"] = absolute_path
    return _proxy_request(
        entry,
        "GET",
        "/fs/content",
        params=params,
        forwarded_headers={
            "Range": request.headers.get("range"),
            "If-Range": request.headers.get("if-range"),
        },
        stream_response=True,
    )


@router.get("/{entry_id}/files/thumbnail")
def get_file_thumbnail_for_entry(
    entry_id: str,
    root: Optional[str] = Query(None),
    path: str = Query(""),
    absolute_path: str = Query(""),
    max_edge: int = Query(360, ge=64, le=2048),
    quality: int = Query(82, ge=40, le=95),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    file_identity = _resolve_device_file_identity(entry, root, path, absolute_path)
    # The persistent cover is the small gallery thumbnail. Larger requests are
    # used for browser-incompatible originals such as HEIC and must be rendered
    # from the source instead of returning the cached 360 px cover.
    cached_response = (
        _get_cached_cover_response(session, entry.device_id, file_identity)
        if max_edge <= 360
        else None
    )
    if cached_response:
        return cached_response

    if entry.mode == "local":
        generated_response = build_thumbnail_response(
            root,
            path,
            absolute_path=absolute_path,
            max_edge=max_edge,
            quality=quality,
        )
        cover_bytes = generated_response.body
        media_type = generated_response.media_type or "image/jpeg"
    else:
        params = {"path": path, "max_edge": max_edge, "quality": quality}
        if root:
            params["root"] = root
        if absolute_path:
            params["absolute_path"] = absolute_path
        remote_response = _fetch_remote_thumbnail(entry, params)
        if remote_response.status_code >= 400:
            return _proxy_response(remote_response)
        cover_bytes = remote_response.content
        media_type = remote_response.headers.get("content-type", "image/jpeg")

    record = None
    if max_edge <= 360:
        try:
            record = save_device_cover(
                session,
                entry.device_id,
                file_identity,
                cover_bytes,
                source="auto",
            )
        except (OSError, ValueError):
            record = None

    if record:
        cover_path = resolve_device_cover_path(record.cover_path)
        if cover_path and cover_path.exists():
            return FileResponse(
                path=str(cover_path),
                media_type=record.cover_mime_type or media_type,
                filename=cover_path.name,
                headers={"Cache-Control": "private, no-store"},
            )

    return Response(
        content=cover_bytes,
        media_type=media_type,
        headers={"Cache-Control": "private, no-store"},
    )


@router.post("/{entry_id}/files/cover")
async def set_file_cover_for_entry(
    entry_id: str,
    root: Optional[str] = Form(None),
    path: str = Form(""),
    absolute_path: str = Form(""),
    cover: UploadFile = File(...),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user_from_token),
):
    entry = _get_entry_or_404(session, current_user, entry_id)
    if cover.content_type and not cover.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Cover must be an image")

    image_bytes = await cover.read()
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Cover image is empty")

    file_identity = _resolve_device_file_identity(entry, root, path, absolute_path)
    try:
        record = save_device_cover(
            session,
            entry.device_id,
            file_identity,
            image_bytes,
            source="manual",
        )
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Cover must be a valid image") from exc
    return {
        "ok": True,
        "cover_source": record.cover_source,
        "cover_updated_at": record.cover_updated_at,
        "absolute_path": file_identity,
    }
