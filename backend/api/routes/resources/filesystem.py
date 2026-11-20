"""Filesystem HTTP adapters and legacy application exports.

Shared path policy, directory listing and media scan/Local Job execution live in
core.resources.filesystem_*; imports below keep existing callers compatible.
Duplicate-analysis and deletion state belong to their core providers.
This mixed router remains outside LOCAL_APIS; shared changes use staged publication.
"""
from __future__ import annotations

from backend.api.protocols.filesystem import build_file_response

from backend.core.ocr.file_preview import preview_file_ocr as build_ocr_preview_response
from backend.core.resources.filesystem_thumbnails import generate_thumbnail
from backend.core.resources.filesystem_media import (
    serialize_media_list_task as _serialize_filesystem_media_list_local_run,
    submit_media_list_task,
    get_media_list_task as read_media_list_task,
)

from backend.core.resources.filesystem_desktop import (
    _has_desktop_session,
    _launch_path_in_file_manager,
    _launch_file_in_local_browser,
    reveal_scoped_entry,
    open_scoped_file_in_local_browser,
)

from backend.core.resources.filesystem_text import read_text_file, write_text_file

from backend.core.resources.labelme_files import _paths_equal, rename_labelme_annotation_pair

# Compatibility exports share the deletion provider and its original state.
from backend.core.resources.filesystem_delete import (
    FILESYSTEM_DELETE_TASK_NAME,
    FILESYSTEM_DELETE_TASKS_STATE_FILE,
    _filesystem_delete_task_lock,
    _filesystem_delete_processes,
    _is_filesystem_root_path,
    _find_protected_repository_metadata,
    delete_scoped_entry,
    _resolve_deletable_entry,
    _find_permanent_media_library_root,
    _make_path_writable,
    _delete_path_with_permission_retry,
    _format_delete_permission_error,
    _compact_task_error,
    _DELETE_SCOPED_ENTRY_PROCESS_CODE,
    _delete_tasks_state_path,
    _read_delete_task_records_unlocked,
    _write_delete_task_records_unlocked,
    _read_delete_task_records,
    _update_delete_task_record,
    _start_inline_delete_record,
    _finish_inline_delete_record,
    _process_create_time,
    _delete_process_is_alive,
    _poll_known_delete_process,
    _target_path_exists,
    _refresh_delete_task_record,
    _iter_delete_task_snapshots,
    _serialize_delete_task_snapshot,
    list_delete_task_snapshots,
    get_delete_task_snapshot,
    enqueue_delete_scoped_entry,
)

from backend.core.devices.file_catalog import (
    _iter_scan_files,
    _guess_scan_file_metadata,
    _should_hash_scanned_file,
    sync_device_file_records,
    update_device_file_weight_for_request,
    _collect_device_file_scan_items,
    _load_device_file_scan_context,
    scan_device_file_records,
)

# Legacy exports share the duplicate-analysis provider and its state.
from backend.core.resources.filesystem_duplicates import (
    MAX_DUPLICATE_SCAN_LIMIT,
    DUPLICATE_LISTING_SNAPSHOT_LIMIT,
    DUPLICATE_LISTING_SNAPSHOT_TTL_SECONDS,
    DUPLICATE_ANALYSIS_TASK_LIMIT,
    DUPLICATE_ANALYSIS_TASK_TTL_SECONDS,
    DUPLICATE_CANDIDATE_CACHE_LIMIT,
    DUPLICATE_CANDIDATE_CACHE_TTL_SECONDS,
    DUPLICATE_PARTIAL_GROUP_INTERVAL_SECONDS,
    DUPLICATE_PARTIAL_GROUP_CANDIDATE_STEP,
    DuplicateListingSnapshot,
    DuplicateFileCandidate,
    DuplicateCandidateCache,
    DuplicateAnalysisContext,
    DuplicateAnalysisTask,
    _duplicate_listing_snapshots,
    _duplicate_listing_snapshot_lock,
    _duplicate_candidate_caches,
    _duplicate_candidate_cache_lock,
    _duplicate_analysis_tasks,
    _duplicate_analysis_task_lock,
    _duplicate_analysis_executor,
    _compute_file_sha256,
    _normalize_duplicate_rules,
    _normalize_duplicate_filter_rules,
    _normalize_duplicate_filter_path,
    _duplicate_path_filter_rule_matches,
    _duplicate_path_allowed,
    _normalize_duplicate_scan_limit,
    _normalize_duplicate_page,
    _normalize_duplicate_page_size,
    _normalize_duplicate_min_size,
    _build_duplicate_query_signature,
    _get_duplicate_listing_snapshot,
    _find_duplicate_listing_snapshot_by_signature,
    _store_duplicate_listing_snapshot,
    _normalize_duplicate_scope_path,
    _is_duplicate_path_within_scope,
    _filter_duplicate_candidates_for_scope,
    _find_duplicate_candidate_cache,
    _store_duplicate_candidate_cache,
    _iter_duplicate_candidate_paths,
    _build_duplicate_candidate_from_path,
    _find_everything_es_path,
    _everything_dupe_query_for_rules,
    _parse_everything_filetime_ms,
    _load_duplicate_candidates_from_everything,
    _load_duplicate_candidates_from_filesystem,
    _load_duplicate_candidates,
    _duplicate_key_for_candidate,
    _rule_label_for_group_key,
    _sort_duplicate_groups,
    _build_duplicate_groups,
    _build_duplicate_listing_response,
    _duplicate_task_snapshot,
    _build_duplicate_task_response,
    _store_duplicate_analysis_task,
    _update_duplicate_analysis_task,
    get_duplicate_analysis_task_snapshot,
    list_duplicate_file_groups,
    _complete_duplicate_analysis_task_from_snapshot,
    _finish_duplicate_analysis_task,
    _try_complete_duplicate_analysis_task_from_candidate_cache,
    _try_complete_duplicate_analysis_task_from_everything,
    _complete_duplicate_analysis_task_from_filesystem,
    _fail_duplicate_analysis_task,
    _run_duplicate_analysis_task,
    start_duplicate_file_analysis,
)

import io
import json
import math
import mimetypes
import os
import platform
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import webbrowser
from functools import cmp_to_key
from pathlib import Path
from threading import RLock
from typing import Any, Callable, Iterable, Iterator, List, Literal, Optional
from uuid import uuid4

import psutil
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field as PydanticField
from sqlalchemy import and_, func, not_, or_
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, select

from backend.core.devices.device import get_device_id
from backend.core.devices.files import (
    DeviceFileSyncSnapshot,
    get_device_file_public_id,
    reconcile_device_file_batch,
    update_device_file_weight,
)
from backend.core.ocr.preview import (
    OcrPreviewError,
    OcrShapeType,
    run_paddle_ocr_preview,
)
from backend.core.settings import ROOT_DIR, get_settings
from backend.core.services.launcher import popen_service, python_service_command, run_quiet
from backend.core.jobs.local_runtime import get_local_job_run, serialize_local_job_run, submit_local_job
from backend.core.jobs.result_store import read_local_job_result_snapshot, write_local_job_result_snapshot
from backend.db import engine, get_session
from backend.models import DeviceFile

# Compatibility exports for existing callers. New code imports core.resources;
# caches and executors belong to the providers and are never reconstructed here.
from backend.core.resources.filesystem_contracts import (
    DEFAULT_DUPLICATE_SCAN_LIMIT,
    DEFAULT_MEDIA_SCAN_LIMIT,
    DUPLICATE_LISTING_PAGE_SIZE,
    DeleteEntryRequest,
    DeviceFileScanRequest,
    DeviceFileSyncItemRequest,
    DeviceFileSyncRequest,
    DeviceFileWeightUpdateRequest,
    DirectoryListRequest,
    DirectoryRecursiveStatsSource,
    DirectorySortField,
    DirectorySortProgram,
    DirectorySortRule,
    DuplicateListRequest,
    DuplicatePathFilterAction,
    DuplicatePathFilterMatch,
    DuplicatePathFilterRule,
    DuplicateRuleField,
    DuplicateSortMode,
    DuplicateSourceMode,
    GallerySortDirection,
    GallerySortField,
    GallerySortNulls,
    GallerySortProgram,
    GallerySortRule,
    LabelmeRenameRequest,
    LegacyPathRequest,
    MediaListRequest,
    MediaSortMode,
    OcrPreviewRequest,
    RevealEntryResponse,
    RootScopedRequest,
    TextFileWriteRequest,
)
from backend.core.resources.filesystem_paths import (
    DEVICE_ROOT_SENTINEL,
    _ensure_within_root,
    _is_absolute_input,
    _iter_candidate_roots,
    _normalize_input_path,
    _normalize_rel_path,
    _normalize_strict_relative_file_path,
    _path_matches_scope_prefix,
    _resolve_absolute_path,
    list_available_roots,
    resolve_request_path,
    resolve_root_path,
    resolve_scoped_path,
)
from backend.core.resources.filesystem_directory import (
    DIRECTORY_SORT_FALLBACK_RULES,
    _EVERYTHING3_UINT64_MAX,
    _FILESYSTEM_RECURSIVE_STATS_CACHE_LIMIT,
    _FILESYSTEM_RECURSIVE_STATS_CACHE_TTL_SECONDS,
    _build_direct_directory_stats_by_name,
    _build_direct_file_stats,
    _build_directory_stats_by_name,
    _build_empty_directory_stats,
    _build_everything_directory_stats_by_name,
    _build_filesystem_recursive_directory_stats_by_name,
    _clone_directory_stats_by_name,
    _compare_directory_entries,
    _compare_directory_sort_rule,
    _connect_everything3_client,
    _create_directory_sort_program,
    _entry_payload,
    _filesystem_recursive_stats_cache,
    _filesystem_recursive_stats_cache_key,
    _filesystem_recursive_stats_cache_lock,
    _find_everything3_dll_path,
    _get_cached_filesystem_recursive_directory_stats,
    _get_directory_sort_value,
    _get_required_directory_stats_fields,
    _iter_everything3_dll_candidates,
    _iter_everything_instance_names,
    _list_system_root_entries,
    _load_everything3_dll,
    _merge_directory_stats,
    _normalize_directory_sort_program,
    _scan_recursive_directory_stats,
    _sort_directory_entries,
    _store_cached_filesystem_recursive_directory_stats,
    list_directory_items,
)
from backend.core.resources.filesystem_media import (
    DUPLICATE_CLUSTER_VISUAL_HASH_SIZE,
    DUPLICATE_CLUSTER_VISUAL_THRESHOLD,
    GALLERY_SORT_FALLBACK_RULES,
    IMAGE_EXTENSIONS,
    MAX_MEDIA_SCAN_LIMIT,
    MEDIA_LISTING_SNAPSHOT_LIMIT,
    MEDIA_LISTING_SNAPSHOT_TTL_SECONDS,
    MediaListingSnapshot,
    PDF_EXTENSIONS,
    VIDEO_EXTENSIONS,
    VISUAL_HASH_LOOKUP_CHUNK_SIZE,
    VISUAL_HASH_PREWARM_BATCH_SIZE,
    VisualHashPrewarmCandidate,
    _apply_duplicate_cluster_sort_to_entries,
    _apply_media_metadata_fields,
    _attach_cached_media_metadata,
    _attach_lightweight_cached_media_metadata,
    _build_database_media_order_clauses,
    _build_database_media_page,
    _build_media_layout,
    _build_media_listing_query_signature,
    _build_media_listing_response,
    _build_supported_media_entry,
    _build_visual_hash_status,
    _can_use_database_media_page,
    _compare_duplicate_cluster_rule,
    _compare_media_entries,
    _compare_media_sort_rule,
    _compare_media_sort_values,
    _compute_image_dhash,
    _compute_media_random_order,
    _create_media_sort_program_from_mode,
    _emit_media_listing_progress,
    _estimate_masonry_item_height,
    _get_media_duplicate_cluster_baseline_rules,
    _get_media_listing_snapshot,
    _get_media_sort_value,
    _iter_list_chunks,
    _iter_scanned_media_files,
    _list_supported_entries,
    _load_cached_device_records_by_path,
    _load_visual_hashes_by_content_hash,
    _make_content_hash_key,
    _media_listing_snapshot_lock,
    _media_listing_snapshots,
    _media_sort_rules_need_full_metadata,
    _media_sort_rules_use_duplicate_cluster,
    _normalize_hash_algorithm,
    _normalize_media_scan_limit,
    _normalize_media_sort_program,
    _normalize_optional_hash,
    _normalize_positive_dimension,
    _parse_visual_hash_int,
    _populate_media_duplicate_cluster_values,
    _populate_media_random_sort_values,
    _prepare_media_listing_snapshot_entries,
    _probe_image_dimensions,
    _probe_video_metadata,
    _prune_media_listing_snapshots,
    _resolve_created_at_ms,
    _resolve_media_kind,
    _resolve_pending_visual_hash_items,
    _run_media_list_task,
    _run_visual_hash_prewarm,
    _schedule_visual_hash_prewarm,
    _serialize_media_entries,
    _slice_media_listing_entries,
    _sort_media_entries_by_rules,
    _store_media_listing_snapshot,
    _visual_hash_prewarm_active_keys,
    _visual_hash_prewarm_executor,
    _visual_hash_prewarm_lock,
    list_image_entries,
    list_media_entries,
    run_filesystem_media_list_local_job,
)

def __getattr__(name: str):
    # The provider rebinds these lazy handles after import. A copied alias would
    # expose stale None values to legacy diagnostic callers.
    if name in {"_everything3_dll", "_everything3_dll_path"}:
        from backend.core.resources import filesystem_directory

        return getattr(filesystem_directory, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


router = APIRouter()


def _visual_hash_distance(left: str | None, right: str | None) -> int | None:
    if not left or not right:
        return None
    try:
        return (int(left, 16) ^ int(right, 16)).bit_count()
    except Exception:
        return None


def _is_supported_image(path: Path) -> bool:
    suffix = path.suffix.lower()
    if suffix in IMAGE_EXTENSIONS:
        return True
    guessed_type, _ = mimetypes.guess_type(os.fspath(path))
    return bool(guessed_type and guessed_type.startswith("image/"))


def _sort_supported_media_entries(
    entries: list[dict],
    sort_mode: MediaSortMode,
    sort_program: GallerySortProgram | None,
) -> list[GallerySortRule]:
    normalized_rules = _normalize_media_sort_program(sort_mode, sort_program)
    _populate_media_random_sort_values(entries, normalized_rules)
    _apply_duplicate_cluster_sort_to_entries(entries, normalized_rules)
    return normalized_rules






def build_thumbnail_response(
    root_key: Optional[str] = None,
    rel_path: str = "",
    *,
    absolute_path: str = "",
    max_edge: int = 360,
    quality: int = 82,
) -> Response:
    """Legacy HTTP adapter; thumbnail generation belongs to the core provider."""
    thumbnail = generate_thumbnail(
        root_key, rel_path, absolute_path=absolute_path, max_edge=max_edge, quality=quality,
    )
    return Response(
        content=thumbnail.content,
        media_type=thumbnail.media_type,
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.get("/roots")
def get_roots():
    return {"roots": list_available_roots()}


@router.post("/list_dir")
def list_directory(req: LegacyPathRequest):
    """Legacy path-based directory listing."""
    path = req.path
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Path not found")

    items = []
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                is_dir = entry.is_dir()
                try:
                    entry_stat = entry.stat()
                    size = None if is_dir else int(entry_stat.st_size)
                    modified_at = float(entry_stat.st_mtime)
                except OSError:
                    size = None
                    modified_at = None
                items.append(
                    {
                        "name": entry.name,
                        "is_dir": is_dir,
                        "path": entry.path,
                        "size": size,
                        "modified_at": modified_at,
                    }
                )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Permission denied") from exc

    return {"items": items, "current_path": path}


@router.post("/scoped/list_dir")
def list_scoped_directory(req: DirectoryListRequest, session: Session = Depends(get_session)):
    return list_directory_items(
        req.root,
        req.path,
        absolute_path=req.absolute_path,
        sort_program=req.sort_program,
        recursive_stats_source=req.recursive_stats_source,
        session=session,
    )


@router.post("/images/list")
def list_images(req: RootScopedRequest, session: Session = Depends(get_session)):
    return list_image_entries(req.root, req.path, absolute_path=req.absolute_path, session=session)


@router.post("/media/list")
def list_media(req: MediaListRequest, session: Session = Depends(get_session)):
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
        excluded_directory_names=req.excluded_directory_names,
    )




@router.post("/media/list/tasks")
def start_media_list_task(req: MediaListRequest):
    return submit_media_list_task(req)


@router.get("/media/list/tasks/{task_id}")
def get_media_list_task(task_id: str):
    return read_media_list_task(task_id)


@router.post("/duplicates")
def list_duplicates(req: DuplicateListRequest):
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


@router.post("/duplicates/tasks")
def start_duplicates_task(req: DuplicateListRequest):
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


@router.get("/duplicates/tasks/{task_id}")
def get_duplicates_task(task_id: str, page: int = Query(1, ge=1), page_size: int = Query(DUPLICATE_LISTING_PAGE_SIZE, ge=1, le=50)):
    return get_duplicate_analysis_task_snapshot(task_id, page=page, page_size=page_size)


@router.post("/delete")
def delete_entry(req: DeleteEntryRequest):
    return delete_scoped_entry(
        req.root,
        req.path,
        absolute_path=req.absolute_path,
        recursive=req.recursive,
    )


@router.post("/delete/async")
def start_delete_entry(req: DeleteEntryRequest):
    return enqueue_delete_scoped_entry(
        req.root,
        req.path,
        absolute_path=req.absolute_path,
        recursive=req.recursive,
    )


@router.get("/delete-tasks")
def list_delete_tasks():
    return list_delete_task_snapshots()


@router.get("/delete-tasks/{task_id}")
def get_delete_task(task_id: str):
    return get_delete_task_snapshot(task_id)


@router.post("/reveal")
def reveal_entry(req: RootScopedRequest):
    return reveal_scoped_entry(
        req.root,
        req.path,
        absolute_path=req.absolute_path,
    )


@router.post("/device-files/sync")
def sync_device_files(req: DeviceFileSyncRequest, session: Session = Depends(get_session)):
    return sync_device_file_records(req, session, device_id=get_device_id())


@router.post("/device-files/scan")
def scan_device_files(req: DeviceFileScanRequest, session: Session = Depends(get_session)):
    return scan_device_file_records(req, session, device_id=get_device_id())


@router.post("/weight")
def update_file_weight(req: DeviceFileWeightUpdateRequest, session: Session = Depends(get_session)):
    return update_device_file_weight_for_request(req, session, device_id=get_device_id())


@router.get("/content")
def get_content(
    root: Optional[str] = Query(None),
    path: str = Query(""),
    absolute_path: str = Query(""),
):
    return build_file_response(root, path, absolute_path=absolute_path)


@router.get("/text")
def get_text(
    root: Optional[str] = Query(None),
    path: str = Query(""),
    absolute_path: str = Query(""),
    encoding: str = Query("utf-8"),
):
    return read_text_file(root, path, absolute_path=absolute_path, encoding=encoding)


@router.post("/text")
def save_text(req: TextFileWriteRequest):
    return write_text_file(
        req.root,
        req.path,
        absolute_path=req.absolute_path,
        text=req.text,
        encoding=req.encoding,
    )


@router.post("/labelme/rename")
def rename_labelme_annotation(req: LabelmeRenameRequest):
    return rename_labelme_annotation_pair(req)


@router.post("/ocr")
def preview_ocr(req: OcrPreviewRequest):
    return build_ocr_preview_response(
        req.root,
        req.path,
        absolute_path=req.absolute_path,
        shape_type=req.shape_type,
        options=req.options,
    )


@router.get("/thumbnail")
def get_thumbnail(
    root: Optional[str] = Query(None),
    path: str = Query(""),
    absolute_path: str = Query(""),
    max_edge: int = Query(360, ge=64, le=2048),
    quality: int = Query(82, ge=40, le=95),
):
    return build_thumbnail_response(
        root,
        path,
        absolute_path=absolute_path,
        max_edge=max_edge,
        quality=quality,
    )


@router.get("/info")
def get_system_info():
    return {
        "platform": sys.platform,
        "python_version": sys.version,
        "cwd": os.getcwd(),
    }
