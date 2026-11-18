"""Filesystem HTTP adapters and legacy application exports.

Shared path policy, directory listing and media scan/Local Job execution live in
core.resources.filesystem_*; imports below keep existing callers compatible.
Duplicate-analysis and file-mutation state still belong to this stable module;
this mixed router is not eligible for LOCAL_APIS hot replacement.
"""
from __future__ import annotations

import csv
import fnmatch
import hashlib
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
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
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



MAX_DUPLICATE_SCAN_LIMIT = 1000000
DUPLICATE_LISTING_SNAPSHOT_LIMIT = 16
DUPLICATE_LISTING_SNAPSHOT_TTL_SECONDS = 30 * 60
DUPLICATE_ANALYSIS_TASK_LIMIT = 16
DUPLICATE_ANALYSIS_TASK_TTL_SECONDS = 30 * 60
DUPLICATE_CANDIDATE_CACHE_LIMIT = 8
DUPLICATE_CANDIDATE_CACHE_TTL_SECONDS = 60 * 60
DUPLICATE_PARTIAL_GROUP_INTERVAL_SECONDS = 0.8
DUPLICATE_PARTIAL_GROUP_CANDIDATE_STEP = 2000
FILESYSTEM_DELETE_TASK_NAME = "filesystem_delete"
FILESYSTEM_DELETE_TASKS_STATE_FILE = "filesystem-delete-tasks.json"

_filesystem_delete_task_lock = RLock()
_filesystem_delete_processes: dict[str, subprocess.Popen] = {}




@dataclass(slots=True)
class DuplicateListingSnapshot:
    snapshot_id: str
    query_signature: str
    root: str | None
    path: str
    absolute_path: str
    groups: list[dict]
    scanned_file_count: int
    candidate_file_count: int
    hash_computed_count: int
    source: str
    source_detail: str
    complete: bool
    created_at: float
    last_accessed_at: float


@dataclass(frozen=True, slots=True)
class DuplicateFileCandidate:
    name: str
    path: str
    absolute_path: str
    size: int
    modified_at: int | None
    file_path: Path | None = None


@dataclass(slots=True)
class DuplicateCandidateCache:
    cache_id: str
    root: str | None
    path: str
    absolute_path: str
    recursive: bool
    source: str
    source_detail: str
    filter_rules: tuple[dict, ...]
    min_size: int
    candidates: list[DuplicateFileCandidate]
    scanned_file_count: int
    complete: bool
    created_at: float
    last_accessed_at: float


@dataclass(frozen=True, slots=True)
class DuplicateAnalysisContext:
    query_signature: str
    resolved: dict
    recursive: bool
    filter_rules: tuple[dict, ...]
    min_size: int
    rules: tuple[str, ...]
    sort_mode: str


@dataclass(slots=True)
class DuplicateAnalysisTask:
    task_id: str
    query_signature: str
    root: str | None
    path: str
    absolute_path: str
    status: str
    stage: str
    message: str
    groups: list[dict]
    scanned_file_count: int
    candidate_file_count: int
    hash_computed_count: int
    source: str
    source_detail: str
    complete: bool
    scan_limit: int
    snapshot_id: str
    error: str | None
    created_at: float
    started_at: float | None
    updated_at: float
    finished_at: float | None




_duplicate_listing_snapshots: OrderedDict[str, DuplicateListingSnapshot] = OrderedDict()
_duplicate_listing_snapshot_lock = RLock()
_duplicate_candidate_caches: OrderedDict[str, DuplicateCandidateCache] = OrderedDict()
_duplicate_candidate_cache_lock = RLock()
_duplicate_analysis_tasks: OrderedDict[str, DuplicateAnalysisTask] = OrderedDict()
_duplicate_analysis_task_lock = RLock()
_duplicate_analysis_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="duplicate-analysis")


def _visual_hash_distance(left: str | None, right: str | None) -> int | None:
    if not left or not right:
        return None
    try:
        return (int(left, 16) ^ int(right, 16)).bit_count()
    except Exception:
        return None


def _paths_equal(left: Path, right: Path) -> bool:
    return os.path.normcase(os.fspath(left.resolve(strict=False))) == os.path.normcase(os.fspath(right.resolve(strict=False)))


def _is_filesystem_root_path(path: Path) -> bool:
    try:
        resolved = path.resolve(strict=False)
    except Exception:
        resolved = path
    return resolved.parent == resolved


def _find_protected_repository_metadata(target_path: Path, *, recursive: bool) -> Path | None:
    """Return Git metadata that would be removed with ``target_path``."""

    try:
        resolved = target_path.resolve(strict=False)
    except Exception:
        resolved = target_path

    if any(part.casefold() == ".git" for part in resolved.parts):
        return resolved

    direct_metadata = resolved / ".git"
    if direct_metadata.exists():
        return direct_metadata

    if not recursive or not resolved.is_dir():
        return None

    try:
        for current_root, directory_names, file_names in os.walk(resolved):
            git_directory = next((name for name in directory_names if name.casefold() == ".git"), None)
            if git_directory is not None:
                return Path(current_root) / git_directory
            git_file = next((name for name in file_names if name.casefold() == ".git"), None)
            if git_file is not None:
                return Path(current_root) / git_file
    except OSError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot verify recursive delete target for Git metadata: {exc}",
        ) from exc
    return None


def _iter_scan_files(target_path: Path, *, recursive: bool) -> list[Path]:
    if target_path.is_file():
        return [target_path]
    if not target_path.is_dir():
        raise HTTPException(status_code=400, detail="Path is neither file nor directory")

    files: list[Path] = []
    if recursive:
        def _raise_walk_error(exc: OSError) -> None:
            raise exc

        try:
            for current_root, _, filenames in os.walk(target_path, onerror=_raise_walk_error):
                current_root_path = Path(current_root)
                for filename in filenames:
                    files.append(current_root_path / filename)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="Permission denied") from exc
    else:
        try:
            with os.scandir(target_path) as entries:
                for entry in entries:
                    if entry.is_file():
                        files.append(Path(entry.path))
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="Permission denied") from exc

    files.sort(key=lambda item: os.fspath(item).lower())
    return files


def _guess_scan_file_metadata(path: Path) -> tuple[str | None, str | None]:
    media_info = _resolve_media_kind(path)
    if media_info:
        return media_info
    mime_type, _ = mimetypes.guess_type(os.fspath(path))
    return None, mime_type


def _compute_file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file_obj:
        while True:
            chunk = file_obj.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _normalize_duplicate_rules(rules: Iterable[str] | None) -> tuple[str, ...]:
    allowed = {"size", "name", "extension", "modified_at", "sha256"}
    normalized: list[str] = ["size"]
    for rule in rules or []:
        value = str(rule or "").strip()
        if value in allowed and value not in normalized:
            normalized.append(value)
    return tuple(normalized)


def _normalize_duplicate_filter_rules(rules: Iterable[DuplicatePathFilterRule | dict | object] | None) -> tuple[dict, ...]:
    normalized: list[dict] = []
    for raw_rule in rules or []:
        if isinstance(raw_rule, DuplicatePathFilterRule):
            raw = raw_rule.model_dump()
        elif isinstance(raw_rule, dict):
            raw = raw_rule
        else:
            continue

        value = str(raw.get("value") or "").strip()
        if not value:
            continue
        action = raw.get("action") if raw.get("action") in {"include", "exclude"} else "exclude"
        match = raw.get("match") if raw.get("match") in {"contains", "prefix", "suffix", "equals", "glob"} else "contains"
        normalized.append(
            {
                "enabled": bool(raw.get("enabled", True)),
                "action": action,
                "match": match,
                "value": value,
            }
        )
        if len(normalized) >= 50:
            break
    return tuple(normalized)


def _normalize_duplicate_filter_path(value: str) -> str:
    return str(value or "").replace("\\", "/").lower()


def _duplicate_path_filter_rule_matches(rule: dict, absolute_path: str) -> bool:
    path_value = _normalize_duplicate_filter_path(absolute_path)
    rule_value = _normalize_duplicate_filter_path(str(rule.get("value") or ""))
    if not rule_value:
        return False

    match = str(rule.get("match") or "contains")
    if match == "prefix":
        return path_value.startswith(rule_value)
    if match == "suffix":
        return path_value.endswith(rule_value)
    if match == "equals":
        return path_value == rule_value
    if match == "glob":
        return fnmatch.fnmatch(path_value, rule_value)
    return rule_value in path_value


def _duplicate_path_allowed(absolute_path: str, filter_rules: tuple[dict, ...]) -> bool:
    allowed = True
    for rule in filter_rules:
        if not rule.get("enabled", True):
            continue
        if _duplicate_path_filter_rule_matches(rule, absolute_path):
            allowed = rule.get("action") != "exclude"
    return allowed


def _normalize_duplicate_scan_limit(value: int) -> int:
    try:
        numeric_value = int(value)
    except (TypeError, ValueError):
        numeric_value = DEFAULT_DUPLICATE_SCAN_LIMIT
    return max(1, min(MAX_DUPLICATE_SCAN_LIMIT, numeric_value))


def _normalize_duplicate_page(value: int) -> int:
    try:
        numeric_value = int(value)
    except (TypeError, ValueError):
        numeric_value = 1
    return max(1, numeric_value)


def _normalize_duplicate_page_size(value: int) -> int:
    try:
        numeric_value = int(value)
    except (TypeError, ValueError):
        numeric_value = DUPLICATE_LISTING_PAGE_SIZE
    return max(1, min(50, numeric_value))


def _normalize_duplicate_min_size(value: int) -> int:
    try:
        numeric_value = int(value)
    except (TypeError, ValueError):
        numeric_value = 0
    return max(0, numeric_value)


def _build_duplicate_query_signature(
    *,
    root: str | None,
    path: str,
    absolute_path: str,
    recursive: bool,
    rules: tuple[str, ...],
    filter_rules: tuple[dict, ...],
    sort_mode: str,
    source: str,
    min_size: int,
    scan_limit: int,
) -> str:
    return json.dumps(
        {
            "root": root,
            "path": path,
            "absolute_path": absolute_path,
            "recursive": bool(recursive),
            "rules": list(rules),
            "filter_rules": list(filter_rules),
            "sort_mode": sort_mode,
            "source": source,
            "min_size": min_size,
            "scan_limit": scan_limit,
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def _get_duplicate_listing_snapshot(snapshot_id: str, query_signature: str) -> DuplicateListingSnapshot | None:
    normalized_snapshot_id = str(snapshot_id or "").strip()
    if not normalized_snapshot_id:
        return None

    now = time.time()
    with _duplicate_listing_snapshot_lock:
        snapshot = _duplicate_listing_snapshots.get(normalized_snapshot_id)
        if snapshot is None or snapshot.query_signature != query_signature:
            return None
        if now - snapshot.created_at > DUPLICATE_LISTING_SNAPSHOT_TTL_SECONDS:
            _duplicate_listing_snapshots.pop(normalized_snapshot_id, None)
            return None
        snapshot.last_accessed_at = now
        _duplicate_listing_snapshots.move_to_end(normalized_snapshot_id)
        return snapshot


def _find_duplicate_listing_snapshot_by_signature(query_signature: str) -> DuplicateListingSnapshot | None:
    now = time.time()
    with _duplicate_listing_snapshot_lock:
        for snapshot_id, snapshot in list(_duplicate_listing_snapshots.items()):
            if now - snapshot.created_at > DUPLICATE_LISTING_SNAPSHOT_TTL_SECONDS:
                _duplicate_listing_snapshots.pop(snapshot_id, None)
                continue
            if snapshot.query_signature == query_signature:
                snapshot.last_accessed_at = now
                _duplicate_listing_snapshots.move_to_end(snapshot_id)
                return snapshot
    return None


def _store_duplicate_listing_snapshot(
    *,
    query_signature: str,
    root: str | None,
    path: str,
    absolute_path: str,
    groups: list[dict],
    scanned_file_count: int,
    candidate_file_count: int,
    hash_computed_count: int,
    source: str,
    source_detail: str,
    complete: bool,
) -> DuplicateListingSnapshot:
    now = time.time()
    snapshot = DuplicateListingSnapshot(
        snapshot_id=uuid4().hex,
        query_signature=query_signature,
        root=root,
        path=path,
        absolute_path=absolute_path,
        groups=groups,
        scanned_file_count=scanned_file_count,
        candidate_file_count=candidate_file_count,
        hash_computed_count=hash_computed_count,
        source=source,
        source_detail=source_detail,
        complete=complete,
        created_at=now,
        last_accessed_at=now,
    )
    with _duplicate_listing_snapshot_lock:
        _duplicate_listing_snapshots[snapshot.snapshot_id] = snapshot
        _duplicate_listing_snapshots.move_to_end(snapshot.snapshot_id)
        while len(_duplicate_listing_snapshots) > DUPLICATE_LISTING_SNAPSHOT_LIMIT:
            _duplicate_listing_snapshots.popitem(last=False)
    return snapshot


def _normalize_duplicate_scope_path(value: str) -> str:
    return str(value or "").replace("\\", "/").rstrip("/").lower()


def _is_duplicate_path_within_scope(parent_path: str, child_path: str) -> bool:
    parent = _normalize_duplicate_scope_path(parent_path)
    child = _normalize_duplicate_scope_path(child_path)
    return bool(parent and (child == parent or child.startswith(f"{parent}/")))


def _filter_duplicate_candidates_for_scope(
    candidates: Iterable[DuplicateFileCandidate],
    target_path: Path,
    *,
    min_size: int,
) -> list[DuplicateFileCandidate]:
    target = os.fspath(target_path.resolve(strict=False))
    if target_path.is_file():
        target_normalized = _normalize_duplicate_scope_path(target)
        return [
            candidate
            for candidate in candidates
            if candidate.size >= min_size and _normalize_duplicate_scope_path(candidate.absolute_path) == target_normalized
        ]
    return [
        candidate
        for candidate in candidates
        if candidate.size >= min_size and _is_duplicate_path_within_scope(target, candidate.absolute_path)
    ]


def _find_duplicate_candidate_cache(
    target_path: Path,
    *,
    source: str,
    recursive: bool,
    filter_rules: tuple[dict, ...],
    min_size: int,
) -> tuple[DuplicateCandidateCache, list[DuplicateFileCandidate]] | None:
    now = time.time()
    target_absolute = os.fspath(target_path.resolve(strict=False))
    with _duplicate_candidate_cache_lock:
        for cache_id, cache in list(_duplicate_candidate_caches.items()):
            if now - cache.created_at > DUPLICATE_CANDIDATE_CACHE_TTL_SECONDS:
                _duplicate_candidate_caches.pop(cache_id, None)
                continue
            if not cache.recursive or not recursive:
                continue
            if cache.filter_rules != filter_rules:
                continue
            if cache.min_size > min_size:
                continue
            if source != "auto" and cache.source != source:
                continue
            if not _is_duplicate_path_within_scope(cache.absolute_path, target_absolute):
                continue
            cache.last_accessed_at = now
            _duplicate_candidate_caches.move_to_end(cache_id)
            return cache, _filter_duplicate_candidates_for_scope(cache.candidates, target_path, min_size=min_size)
    return None


def _store_duplicate_candidate_cache(
    *,
    context: DuplicateAnalysisContext,
    source: str,
    source_detail: str,
    candidates: list[DuplicateFileCandidate],
    scanned_file_count: int,
    complete: bool,
) -> None:
    if not context.recursive or not candidates:
        return
    now = time.time()
    cache = DuplicateCandidateCache(
        cache_id=uuid4().hex,
        root=context.resolved["root"],
        path=context.resolved["path"],
        absolute_path=context.resolved["absolute_path"],
        recursive=context.recursive,
        source=source,
        source_detail=source_detail,
        filter_rules=context.filter_rules,
        min_size=context.min_size,
        candidates=list(candidates),
        scanned_file_count=scanned_file_count,
        complete=complete,
        created_at=now,
        last_accessed_at=now,
    )
    with _duplicate_candidate_cache_lock:
        _duplicate_candidate_caches[cache.cache_id] = cache
        _duplicate_candidate_caches.move_to_end(cache.cache_id)
        while len(_duplicate_candidate_caches) > DUPLICATE_CANDIDATE_CACHE_LIMIT:
            _duplicate_candidate_caches.popitem(last=False)


def _iter_duplicate_candidate_paths(target_path: Path, *, recursive: bool) -> Iterator[Path]:
    if target_path.is_file():
        yield target_path
        return
    if not target_path.is_dir():
        raise HTTPException(status_code=400, detail="Path is neither file nor directory")

    if recursive:
        for current_root, _, filenames in os.walk(target_path):
            current_root_path = Path(current_root)
            for filename in filenames:
                yield current_root_path / filename
        return

    try:
        with os.scandir(target_path) as entries:
            for entry in entries:
                try:
                    if entry.is_file():
                        yield Path(entry.path)
                except OSError:
                    continue
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Permission denied") from exc


def _build_duplicate_candidate_from_path(
    file_path: Path,
    *,
    resolved: dict,
    root_path: Path | None,
) -> DuplicateFileCandidate | None:
    try:
        stat_result = file_path.stat()
    except OSError:
        return None
    if not stat.S_ISREG(stat_result.st_mode):
        return None

    identity_path = os.fspath(file_path.resolve(strict=False))
    if resolved["is_absolute"] or root_path is None:
        request_path = identity_path
    else:
        try:
            request_path = os.fspath(file_path.relative_to(root_path)).replace("\\", "/")
        except ValueError:
            request_path = identity_path

    return DuplicateFileCandidate(
        name=file_path.name,
        path=request_path,
        absolute_path=identity_path,
        size=int(stat_result.st_size),
        modified_at=int(stat_result.st_mtime * 1000),
        file_path=file_path,
    )


def _find_everything_es_path() -> Path | None:
    env_paths = [
        os.environ.get("CODEYUN_EVERYTHING_ES", ""),
        os.environ.get("EVERYTHING_ES", ""),
    ]
    for raw_path in env_paths:
        if raw_path:
            candidate = Path(raw_path)
            try:
                if candidate.is_file():
                    return candidate
            except OSError:
                continue

    for executable_name in ("es.exe", "es"):
        resolved = shutil.which(executable_name)
        if resolved:
            return Path(resolved)

    if os.name != "nt":
        return None

    program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    program_files_x86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    for candidate in [
        Path(program_files) / "Everything 1.5a" / "es.exe",
        Path(program_files) / "Everything" / "es.exe",
        Path(program_files_x86) / "Everything 1.5a" / "es.exe",
        Path(program_files_x86) / "Everything" / "es.exe",
        Path(local_app_data) / "Everything" / "es.exe" if local_app_data else None,
    ]:
        if candidate is None:
            continue
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _everything_dupe_query_for_rules(rules: tuple[str, ...]) -> str:
    if "sha256" in rules:
        return "dupe:size"

    fields = ["size"]
    if "name" in rules:
        fields.insert(0, "name")
    if "modified_at" in rules:
        fields.append("dm")
    return f"dupe:{';'.join(dict.fromkeys(fields))}"


def _parse_everything_filetime_ms(value: str) -> int | None:
    normalized = str(value or "").strip()
    if not normalized:
        return None
    try:
        filetime = int(normalized)
    except ValueError:
        return None
    unix_ms = (filetime - 116444736000000000) // 10000
    return unix_ms if unix_ms > 0 else None


def _load_duplicate_candidates_from_everything(
    target_path: Path,
    *,
    resolved: dict,
    rules: tuple[str, ...],
    filter_rules: tuple[dict, ...],
    min_size: int,
    scan_limit: int,
) -> tuple[list[DuplicateFileCandidate], str] | None:
    if os.name != "nt" or target_path.is_file():
        return None

    es_path = _find_everything_es_path()
    if es_path is None:
        return None

    with tempfile.NamedTemporaryFile(prefix="codeyun-duplicates-", suffix=".csv", delete=False) as temp_file:
        export_path = Path(temp_file.name)

    args = [
        os.fspath(es_path),
        "-n",
        str(scan_limit),
        "-sort",
        "size",
        "-sort-descending",
        "-export-csv",
        os.fspath(export_path),
        "-no-header",
        "-full-path-and-name",
        "-size",
        "-dm",
        "-size-format",
        "1",
        "-date-format",
        "2",
        "-no-digit-grouping",
        "-path",
        os.fspath(target_path),
        "/a-d",
        _everything_dupe_query_for_rules(rules),
    ]
    if min_size > 0:
        args.append(f"size:>={min_size}")

    instance_name = os.environ.get("CODEYUN_EVERYTHING_INSTANCE") or os.environ.get("EVERYTHING_INSTANCE") or ""
    if instance_name:
        args[1:1] = ["-instance", instance_name]

    try:
        result = run_quiet(
            args,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if result.returncode not in {0, 1}:
            return None

        candidates: list[DuplicateFileCandidate] = []
        try:
            with export_path.open("r", encoding="utf-8-sig", newline="") as file_obj:
                reader = csv.reader(file_obj)
                for row in reader:
                    if len(row) < 3:
                        continue
                    file_path = Path(row[0])
                    try:
                        stat_result = file_path.stat()
                    except OSError:
                        continue
                    if not stat.S_ISREG(stat_result.st_mode):
                        continue
                    size = int(stat_result.st_size)
                    if size < min_size:
                        continue
                    identity_path = os.fspath(file_path.resolve(strict=False))
                    if not _duplicate_path_allowed(identity_path, filter_rules):
                        continue
                    candidates.append(
                        DuplicateFileCandidate(
                            name=file_path.name,
                            path=identity_path if resolved["is_absolute"] else os.fspath(file_path),
                            absolute_path=identity_path,
                            size=size,
                            modified_at=_parse_everything_filetime_ms(row[2]) or int(stat_result.st_mtime * 1000),
                            file_path=file_path,
                        )
                    )
        except OSError:
            return None
        return candidates, f"Everything ES: {es_path}"
    except (OSError, subprocess.TimeoutExpired):
        return None
    finally:
        try:
            export_path.unlink(missing_ok=True)
        except OSError:
            pass


def _load_duplicate_candidates_from_filesystem(
    target_path: Path,
    *,
    resolved: dict,
    filter_rules: tuple[dict, ...],
    min_size: int,
    scan_limit: int,
    recursive: bool,
) -> tuple[list[DuplicateFileCandidate], bool]:
    root_path = None if resolved["is_absolute"] else resolve_root_path(resolved["root"])
    candidates: list[DuplicateFileCandidate] = []
    scanned_file_count = 0
    complete = True
    for file_path in _iter_duplicate_candidate_paths(target_path, recursive=recursive):
        candidate = _build_duplicate_candidate_from_path(file_path, resolved=resolved, root_path=root_path)
        if candidate is None:
            continue
        scanned_file_count += 1
        if not _duplicate_path_allowed(candidate.absolute_path, filter_rules):
            continue
        if candidate.size >= min_size:
            candidates.append(candidate)
        if scanned_file_count >= scan_limit:
            complete = False
            break
    return candidates, complete


def _load_duplicate_candidates(
    target_path: Path,
    *,
    resolved: dict,
    source: str,
    rules: tuple[str, ...],
    filter_rules: tuple[dict, ...],
    min_size: int,
    scan_limit: int,
    recursive: bool,
) -> tuple[list[DuplicateFileCandidate], int, str, str, bool]:
    if source in {"auto", "everything"}:
        everything_result = _load_duplicate_candidates_from_everything(
            target_path,
            resolved=resolved,
            rules=rules,
            filter_rules=filter_rules,
            min_size=min_size,
            scan_limit=scan_limit,
        )
        if everything_result is not None:
            candidates, detail = everything_result
            complete = len(candidates) < scan_limit
            return candidates, len(candidates), "everything", detail, complete
        if source == "everything":
            raise HTTPException(status_code=501, detail="Everything ES is not available on this device")

    candidates, complete = _load_duplicate_candidates_from_filesystem(
        target_path,
        resolved=resolved,
        filter_rules=filter_rules,
        min_size=min_size,
        scan_limit=scan_limit,
        recursive=recursive,
    )
    return candidates, len(candidates), "filesystem", "filesystem traversal", complete


def _duplicate_key_for_candidate(
    candidate: DuplicateFileCandidate,
    rules: tuple[str, ...],
    *,
    content_hash: str | None = None,
) -> tuple:
    key_parts: list[object] = [candidate.size]
    if "name" in rules:
        key_parts.append(candidate.name.lower())
    if "extension" in rules:
        key_parts.append(Path(candidate.name).suffix.lower())
    if "modified_at" in rules:
        key_parts.append(candidate.modified_at)
    if "sha256" in rules:
        key_parts.append(content_hash or "")
    return tuple(key_parts)


def _rule_label_for_group_key(rules: tuple[str, ...], key: tuple) -> str:
    labels = []
    key_index = 0
    labels.append(f"大小={key[key_index]}")
    key_index += 1
    if "name" in rules:
        labels.append(f"名称={key[key_index]}")
        key_index += 1
    if "extension" in rules:
        labels.append(f"扩展名={key[key_index] or '(无)'}")
        key_index += 1
    if "modified_at" in rules:
        labels.append(f"修改时间={key[key_index]}")
        key_index += 1
    if "sha256" in rules:
        digest = str(key[key_index] or "")
        labels.append(f"SHA256={digest[:12]}..." if digest else "SHA256=未计算")
    return " / ".join(labels)


def _sort_duplicate_groups(groups: list[dict], sort_mode: str) -> list[dict]:
    if sort_mode == "file_size":
        primary = "file_size"
    elif sort_mode == "group_total":
        primary = "group_total_bytes"
    else:
        primary = "reclaimable_bytes"
    return sorted(
        groups,
        key=lambda group: (
            -int(group.get(primary) or 0),
            -int(group.get("file_size") or 0),
            str(group.get("key_label") or ""),
        ),
    )


def _build_duplicate_groups(
    candidates: list[DuplicateFileCandidate],
    *,
    rules: tuple[str, ...],
    sort_mode: str,
) -> tuple[list[dict], int]:
    grouped: dict[tuple, list[DuplicateFileCandidate]] = {}
    for candidate in candidates:
        grouped.setdefault(_duplicate_key_for_candidate(candidate, tuple(rule for rule in rules if rule != "sha256")), []).append(candidate)

    candidate_groups = [items for items in grouped.values() if len(items) > 1]
    hash_computed_count = 0
    if "sha256" in rules:
        hashed_grouped: dict[tuple, list[DuplicateFileCandidate]] = {}
        for items in candidate_groups:
            for candidate in items:
                if candidate.file_path is None:
                    continue
                try:
                    content_hash = _compute_file_sha256(candidate.file_path)
                except OSError:
                    continue
                hash_computed_count += 1
                key = _duplicate_key_for_candidate(candidate, rules, content_hash=content_hash)
                hashed_grouped.setdefault(key, []).append(candidate)
        grouped_items = [(key, items) for key, items in hashed_grouped.items() if len(items) > 1]
    else:
        grouped_items = [(key, items) for key, items in grouped.items() if len(items) > 1]

    groups: list[dict] = []
    for key, items in grouped_items:
        sorted_items = sorted(items, key=lambda item: item.absolute_path.lower())
        total_bytes = sum(item.size for item in sorted_items)
        max_size = max(item.size for item in sorted_items)
        key_source = json.dumps([str(part) for part in key], ensure_ascii=False, sort_keys=True)
        group_id = hashlib.sha1(key_source.encode("utf-8", "ignore")).hexdigest()
        groups.append(
            {
                "id": group_id,
                "key_label": _rule_label_for_group_key(rules, key),
                "rules": list(rules),
                "file_count": len(sorted_items),
                "file_size": max_size,
                "group_total_bytes": total_bytes,
                "reclaimable_bytes": max(0, total_bytes - max_size),
                "files": [
                    {
                        "name": item.name,
                        "path": item.path,
                        "absolute_path": item.absolute_path,
                        "size": item.size,
                        "modified_at": item.modified_at,
                    }
                    for item in sorted_items
                ],
            }
        )

    return _sort_duplicate_groups(groups, sort_mode), hash_computed_count


def _build_duplicate_listing_response(
    snapshot: DuplicateListingSnapshot,
    *,
    page: int,
    page_size: int,
) -> dict:
    normalized_page = _normalize_duplicate_page(page)
    normalized_page_size = _normalize_duplicate_page_size(page_size)
    start = (normalized_page - 1) * normalized_page_size
    end = start + normalized_page_size
    groups = snapshot.groups[start:end]
    total_groups = len(snapshot.groups)
    total_reclaimable_bytes = sum(int(group.get("reclaimable_bytes") or 0) for group in snapshot.groups)
    duplicate_file_count = sum(int(group.get("file_count") or 0) for group in snapshot.groups)
    return {
        "ok": True,
        "root": snapshot.root,
        "path": snapshot.path,
        "absolute_path": snapshot.absolute_path,
        "snapshot_id": snapshot.snapshot_id,
        "page": normalized_page,
        "page_size": normalized_page_size,
        "has_previous": normalized_page > 1,
        "has_next": end < total_groups,
        "total_groups": total_groups,
        "total_reclaimable_bytes": total_reclaimable_bytes,
        "duplicate_file_count": duplicate_file_count,
        "scanned_file_count": snapshot.scanned_file_count,
        "candidate_file_count": snapshot.candidate_file_count,
        "hash_computed_count": snapshot.hash_computed_count,
        "source": snapshot.source,
        "source_detail": snapshot.source_detail,
        "complete": snapshot.complete,
        "groups": groups,
    }


def _duplicate_task_snapshot(task: DuplicateAnalysisTask) -> DuplicateListingSnapshot:
    return DuplicateListingSnapshot(
        snapshot_id=task.snapshot_id,
        query_signature=task.query_signature,
        root=task.root,
        path=task.path,
        absolute_path=task.absolute_path,
        groups=list(task.groups),
        scanned_file_count=task.scanned_file_count,
        candidate_file_count=task.candidate_file_count,
        hash_computed_count=task.hash_computed_count,
        source=task.source,
        source_detail=task.source_detail,
        complete=task.complete,
        created_at=task.created_at,
        last_accessed_at=task.updated_at,
    )


def _build_duplicate_task_response(
    task: DuplicateAnalysisTask,
    *,
    page: int,
    page_size: int,
) -> dict:
    listing = _build_duplicate_listing_response(
        _duplicate_task_snapshot(task),
        page=page,
        page_size=page_size,
    )
    now = time.time()
    elapsed_start = task.started_at or task.created_at
    listing.update(
        {
            "task_id": task.task_id,
            "status": task.status,
            "stage": task.stage,
            "message": task.message,
            "running": task.status in {"queued", "running"},
            "error": task.error,
            "scan_limit": task.scan_limit,
            "hit_scan_limit": task.scanned_file_count >= task.scan_limit and not task.complete,
            "created_at": task.created_at,
            "started_at": task.started_at,
            "updated_at": task.updated_at,
            "finished_at": task.finished_at,
            "elapsed_ms": int(max(0, (task.finished_at or now) - elapsed_start) * 1000),
        }
    )
    return listing


def _store_duplicate_analysis_task(task: DuplicateAnalysisTask) -> None:
    with _duplicate_analysis_task_lock:
        _duplicate_analysis_tasks[task.task_id] = task
        _duplicate_analysis_tasks.move_to_end(task.task_id)
        now = time.time()
        for task_id, existing in list(_duplicate_analysis_tasks.items()):
            if (
                len(_duplicate_analysis_tasks) <= DUPLICATE_ANALYSIS_TASK_LIMIT
                and now - existing.created_at <= DUPLICATE_ANALYSIS_TASK_TTL_SECONDS
            ):
                continue
            if existing.status in {"queued", "running"}:
                continue
            _duplicate_analysis_tasks.pop(task_id, None)


def _update_duplicate_analysis_task(task_id: str, **changes: object) -> DuplicateAnalysisTask | None:
    with _duplicate_analysis_task_lock:
        task = _duplicate_analysis_tasks.get(task_id)
        if task is None:
            return None
        for key, value in changes.items():
            if hasattr(task, key):
                setattr(task, key, value)
        task.updated_at = time.time()
        _duplicate_analysis_tasks.move_to_end(task_id)
        return task


def get_duplicate_analysis_task_snapshot(
    task_id: str,
    *,
    page: int = 1,
    page_size: int = DUPLICATE_LISTING_PAGE_SIZE,
) -> dict:
    normalized_task_id = str(task_id or "").strip()
    with _duplicate_analysis_task_lock:
        task = _duplicate_analysis_tasks.get(normalized_task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Duplicate analysis task not found")
        task.updated_at = time.time()
        _duplicate_analysis_tasks.move_to_end(normalized_task_id)
        snapshot = _build_duplicate_task_response(
            task,
            page=page,
            page_size=page_size,
        )
    return snapshot


def _should_hash_scanned_file(
    *,
    hash_mode: str,
    active_record,
    file_size: int | None,
    modified_at_ms: int | None,
    has_dangling_same_path: bool,
    has_dangling_same_size: bool,
    has_unseen_active_same_size: bool,
) -> bool:
    if hash_mode == "always":
        return True
    if hash_mode == "never":
        return False

    if active_record is not None:
        same_size = active_record.file_size == file_size
        same_modified_at = active_record.modified_at_ms == modified_at_ms
        if same_size and same_modified_at:
            if (
                not active_record.content_hash
                and (has_dangling_same_path or has_dangling_same_size or has_unseen_active_same_size)
            ):
                return True
            return False
        return True

    if has_dangling_same_path:
        return True

    if file_size is not None and (has_dangling_same_size or has_unseen_active_same_size):
        return True

    return False


def list_duplicate_file_groups(
    root_key: Optional[str] = None,
    rel_path: str = "",
    absolute_path: str = "",
    *,
    recursive: bool = True,
    rules: Iterable[str] | None = None,
    filter_rules: Iterable[DuplicatePathFilterRule | dict | object] | None = None,
    sort_mode: DuplicateSortMode = "reclaimable",
    source: DuplicateSourceMode = "auto",
    min_size: int = 1024 * 1024,
    scan_limit: int = DEFAULT_DUPLICATE_SCAN_LIMIT,
    snapshot_id: str = "",
    page: int = 1,
    page_size: int = DUPLICATE_LISTING_PAGE_SIZE,
) -> dict:
    if _normalize_input_path(absolute_path) == DEVICE_ROOT_SENTINEL:
        raise HTTPException(status_code=400, detail="Please choose a concrete disk or directory")

    target_path, resolved = resolve_request_path(root_key, rel_path, absolute_path=absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if not target_path.is_dir() and not target_path.is_file():
        raise HTTPException(status_code=400, detail="Path is neither file nor directory")

    normalized_rules = _normalize_duplicate_rules(rules)
    normalized_filter_rules = _normalize_duplicate_filter_rules(filter_rules)
    normalized_min_size = _normalize_duplicate_min_size(min_size)
    normalized_scan_limit = _normalize_duplicate_scan_limit(scan_limit)
    normalized_page = _normalize_duplicate_page(page)
    normalized_page_size = _normalize_duplicate_page_size(page_size)
    normalized_source = source if source in {"auto", "everything", "filesystem"} else "auto"
    normalized_sort_mode = sort_mode if sort_mode in {"file_size", "group_total", "reclaimable"} else "reclaimable"

    query_signature = _build_duplicate_query_signature(
        root=resolved["root"],
        path=resolved["path"],
        absolute_path=resolved["absolute_path"],
        recursive=recursive,
        rules=normalized_rules,
        filter_rules=normalized_filter_rules,
        sort_mode=normalized_sort_mode,
        source=normalized_source,
        min_size=normalized_min_size,
        scan_limit=normalized_scan_limit,
    )
    cached_snapshot = _get_duplicate_listing_snapshot(snapshot_id, query_signature)
    if cached_snapshot is not None:
        return _build_duplicate_listing_response(
            cached_snapshot,
            page=normalized_page,
            page_size=normalized_page_size,
        )

    candidates, scanned_file_count, actual_source, source_detail, complete = _load_duplicate_candidates(
        target_path,
        resolved=resolved,
        source=normalized_source,
        rules=normalized_rules,
        filter_rules=normalized_filter_rules,
        min_size=normalized_min_size,
        scan_limit=normalized_scan_limit,
        recursive=recursive,
    )
    groups, hash_computed_count = _build_duplicate_groups(
        candidates,
        rules=normalized_rules,
        sort_mode=normalized_sort_mode,
    )
    snapshot = _store_duplicate_listing_snapshot(
        query_signature=query_signature,
        root=resolved["root"],
        path=resolved["path"],
        absolute_path=resolved["absolute_path"],
        groups=groups,
        scanned_file_count=scanned_file_count,
        candidate_file_count=len(candidates),
        hash_computed_count=hash_computed_count,
        source=actual_source,
        source_detail=source_detail,
        complete=complete,
    )
    return _build_duplicate_listing_response(
        snapshot,
        page=normalized_page,
        page_size=normalized_page_size,
    )


def _complete_duplicate_analysis_task_from_snapshot(
    *,
    query_signature: str,
    snapshot: DuplicateListingSnapshot,
    scan_limit: int,
    message: str,
) -> DuplicateAnalysisTask:
    now = time.time()
    task = DuplicateAnalysisTask(
        task_id=uuid4().hex,
        query_signature=query_signature,
        root=snapshot.root,
        path=snapshot.path,
        absolute_path=snapshot.absolute_path,
        status="completed",
        stage="cached",
        message=message,
        groups=list(snapshot.groups),
        scanned_file_count=snapshot.scanned_file_count,
        candidate_file_count=snapshot.candidate_file_count,
        hash_computed_count=snapshot.hash_computed_count,
        source=snapshot.source,
        source_detail=snapshot.source_detail,
        complete=snapshot.complete,
        scan_limit=scan_limit,
        snapshot_id=snapshot.snapshot_id,
        error=None,
        created_at=now,
        started_at=now,
        updated_at=now,
        finished_at=now,
    )
    _store_duplicate_analysis_task(task)
    return task


def _finish_duplicate_analysis_task(
    task_id: str,
    *,
    context: DuplicateAnalysisContext,
    groups: list[dict],
    scanned_file_count: int,
    candidate_file_count: int,
    hash_computed_count: int,
    source: str,
    source_detail: str,
    complete: bool,
) -> None:
    snapshot = _store_duplicate_listing_snapshot(
        query_signature=context.query_signature,
        root=context.resolved["root"],
        path=context.resolved["path"],
        absolute_path=context.resolved["absolute_path"],
        groups=groups,
        scanned_file_count=scanned_file_count,
        candidate_file_count=candidate_file_count,
        hash_computed_count=hash_computed_count,
        source=source,
        source_detail=source_detail,
        complete=complete,
    )
    now = time.time()
    _update_duplicate_analysis_task(
        task_id,
        status="completed",
        stage="completed",
        message="分析完成",
        groups=groups,
        scanned_file_count=scanned_file_count,
        candidate_file_count=candidate_file_count,
        hash_computed_count=hash_computed_count,
        source=source,
        source_detail=source_detail,
        complete=complete,
        snapshot_id=snapshot.snapshot_id,
        error=None,
        finished_at=now,
    )


def _try_complete_duplicate_analysis_task_from_candidate_cache(
    task_id: str,
    target_path: Path,
    *,
    context: DuplicateAnalysisContext,
    source: str,
) -> bool:
    cached_candidates = _find_duplicate_candidate_cache(
        target_path,
        source=source,
        recursive=context.recursive,
        filter_rules=context.filter_rules,
        min_size=context.min_size,
    )
    if cached_candidates is None:
        return False

    cache, candidates = cached_candidates
    _update_duplicate_analysis_task(
        task_id,
        stage="cached",
        message="复用已扫描缓存",
        source=cache.source,
        source_detail=f"cache: {cache.source_detail}",
        scanned_file_count=len(candidates),
        candidate_file_count=len(candidates),
    )
    groups, hash_computed_count = _build_duplicate_groups(
        candidates,
        rules=context.rules,
        sort_mode=context.sort_mode,
    )
    _finish_duplicate_analysis_task(
        task_id,
        context=context,
        groups=groups,
        scanned_file_count=len(candidates),
        candidate_file_count=len(candidates),
        hash_computed_count=hash_computed_count,
        source=cache.source,
        source_detail=f"cache: {cache.source_detail}",
        complete=cache.complete,
    )
    return True


def _try_complete_duplicate_analysis_task_from_everything(
    task_id: str,
    target_path: Path,
    *,
    context: DuplicateAnalysisContext,
    source: str,
    scan_limit: int,
) -> bool:
    if source not in {"auto", "everything"}:
        return False

    _update_duplicate_analysis_task(
        task_id,
        stage="everything",
        message="正在调用 Everything",
        source="everything",
        source_detail="Everything ES",
    )
    everything_result = _load_duplicate_candidates_from_everything(
        target_path,
        resolved=context.resolved,
        rules=context.rules,
        filter_rules=context.filter_rules,
        min_size=context.min_size,
        scan_limit=scan_limit,
    )
    if everything_result is None:
        if source == "everything":
            raise HTTPException(status_code=501, detail="Everything ES is not available on this device")
        return False

    candidates, source_detail = everything_result
    complete = len(candidates) < scan_limit
    _update_duplicate_analysis_task(
        task_id,
        stage="grouping",
        message="正在整理重复组",
        scanned_file_count=len(candidates),
        candidate_file_count=len(candidates),
        source="everything",
        source_detail=source_detail,
        complete=complete,
    )
    groups, hash_computed_count = _build_duplicate_groups(
        candidates,
        rules=context.rules,
        sort_mode=context.sort_mode,
    )
    _store_duplicate_candidate_cache(
        context=context,
        source="everything",
        source_detail=source_detail,
        candidates=candidates,
        scanned_file_count=len(candidates),
        complete=complete,
    )
    _finish_duplicate_analysis_task(
        task_id,
        context=context,
        groups=groups,
        scanned_file_count=len(candidates),
        candidate_file_count=len(candidates),
        hash_computed_count=hash_computed_count,
        source="everything",
        source_detail=source_detail,
        complete=complete,
    )
    return True


def _complete_duplicate_analysis_task_from_filesystem(
    task_id: str,
    target_path: Path,
    *,
    context: DuplicateAnalysisContext,
    scan_limit: int,
) -> None:
    def publish_partial(
        *,
        candidates: list[DuplicateFileCandidate],
        scanned_file_count: int,
        message: str,
        force_groups: bool = False,
    ) -> None:
        groups: list[dict] = []
        hash_computed_count = 0
        if candidates and "sha256" not in context.rules and force_groups:
            groups, hash_computed_count = _build_duplicate_groups(
                list(candidates),
                rules=context.rules,
                sort_mode=context.sort_mode,
            )
        _update_duplicate_analysis_task(
            task_id,
            groups=groups,
            scanned_file_count=scanned_file_count,
            candidate_file_count=len(candidates),
            hash_computed_count=hash_computed_count,
            source="filesystem",
            source_detail="filesystem traversal",
            message=message,
        )

    candidates: list[DuplicateFileCandidate] = []
    scanned_file_count = 0
    complete = True
    root_path = None if context.resolved["is_absolute"] else resolve_root_path(context.resolved["root"])
    last_publish_time = time.monotonic()
    last_publish_candidate_count = 0
    _update_duplicate_analysis_task(
        task_id,
        stage="scanning",
        message="正在遍历文件",
        source="filesystem",
        source_detail="filesystem traversal",
    )
    for file_path in _iter_duplicate_candidate_paths(target_path, recursive=context.recursive):
        candidate = _build_duplicate_candidate_from_path(file_path, resolved=context.resolved, root_path=root_path)
        if candidate is None:
            continue
        scanned_file_count += 1
        if _duplicate_path_allowed(candidate.absolute_path, context.filter_rules) and candidate.size >= context.min_size:
            candidates.append(candidate)
        if scanned_file_count >= scan_limit:
            complete = False
            break

        now_monotonic = time.monotonic()
        candidate_delta = len(candidates) - last_publish_candidate_count
        if (
            now_monotonic - last_publish_time >= DUPLICATE_PARTIAL_GROUP_INTERVAL_SECONDS
            or candidate_delta >= DUPLICATE_PARTIAL_GROUP_CANDIDATE_STEP
        ):
            last_publish_time = now_monotonic
            last_publish_candidate_count = len(candidates)
            publish_partial(
                candidates=candidates,
                scanned_file_count=scanned_file_count,
                message="正在遍历文件",
                force_groups="sha256" not in context.rules,
            )

    _update_duplicate_analysis_task(
        task_id,
        stage="hashing" if "sha256" in context.rules else "grouping",
        message="正在计算哈希" if "sha256" in context.rules else "正在整理重复组",
        scanned_file_count=scanned_file_count,
        candidate_file_count=len(candidates),
        source="filesystem",
        source_detail="filesystem traversal",
        complete=complete,
    )
    groups, hash_computed_count = _build_duplicate_groups(
        candidates,
        rules=context.rules,
        sort_mode=context.sort_mode,
    )
    _store_duplicate_candidate_cache(
        context=context,
        source="filesystem",
        source_detail="filesystem traversal",
        candidates=candidates,
        scanned_file_count=scanned_file_count,
        complete=complete,
    )
    _finish_duplicate_analysis_task(
        task_id,
        context=context,
        groups=groups,
        scanned_file_count=scanned_file_count,
        candidate_file_count=len(candidates),
        hash_computed_count=hash_computed_count,
        source="filesystem",
        source_detail="filesystem traversal",
        complete=complete,
    )


def _fail_duplicate_analysis_task(task_id: str, exc: Exception) -> None:
    detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
    now = time.time()
    _update_duplicate_analysis_task(
        task_id,
        status="failed",
        stage="failed",
        message=str(detail),
        error=str(detail),
        finished_at=now,
        complete=False,
    )


def _run_duplicate_analysis_task(
    task_id: str,
    target_path: Path,
    resolved: dict,
    *,
    query_signature: str,
    recursive: bool,
    rules: tuple[str, ...],
    filter_rules: tuple[dict, ...],
    sort_mode: str,
    source: str,
    min_size: int,
    scan_limit: int,
) -> None:
    now = time.time()
    _update_duplicate_analysis_task(
        task_id,
        status="running",
        stage="starting",
        message="准备分析",
        started_at=now,
    )
    context = DuplicateAnalysisContext(
        query_signature=query_signature,
        resolved=resolved,
        recursive=recursive,
        filter_rules=filter_rules,
        min_size=min_size,
        rules=rules,
        sort_mode=sort_mode,
    )

    try:
        if _try_complete_duplicate_analysis_task_from_candidate_cache(
            task_id,
            target_path,
            context=context,
            source=source,
        ):
            return

        if _try_complete_duplicate_analysis_task_from_everything(
            task_id,
            target_path,
            context=context,
            source=source,
            scan_limit=scan_limit,
        ):
            return

        _complete_duplicate_analysis_task_from_filesystem(
            task_id,
            target_path,
            context=context,
            scan_limit=scan_limit,
        )
    except Exception as exc:
        _fail_duplicate_analysis_task(task_id, exc)


def start_duplicate_file_analysis(
    root_key: Optional[str] = None,
    rel_path: str = "",
    absolute_path: str = "",
    *,
    recursive: bool = True,
    rules: Iterable[str] | None = None,
    filter_rules: Iterable[DuplicatePathFilterRule | dict | object] | None = None,
    sort_mode: DuplicateSortMode = "reclaimable",
    source: DuplicateSourceMode = "auto",
    min_size: int = 1024 * 1024,
    scan_limit: int = DEFAULT_DUPLICATE_SCAN_LIMIT,
    page: int = 1,
    page_size: int = DUPLICATE_LISTING_PAGE_SIZE,
) -> dict:
    if _normalize_input_path(absolute_path) == DEVICE_ROOT_SENTINEL:
        raise HTTPException(status_code=400, detail="Please choose a concrete disk or directory")

    target_path, resolved = resolve_request_path(root_key, rel_path, absolute_path=absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if not target_path.is_dir() and not target_path.is_file():
        raise HTTPException(status_code=400, detail="Path is neither file nor directory")

    normalized_rules = _normalize_duplicate_rules(rules)
    normalized_filter_rules = _normalize_duplicate_filter_rules(filter_rules)
    normalized_min_size = _normalize_duplicate_min_size(min_size)
    normalized_scan_limit = _normalize_duplicate_scan_limit(scan_limit)
    normalized_page = _normalize_duplicate_page(page)
    normalized_page_size = _normalize_duplicate_page_size(page_size)
    normalized_source = source if source in {"auto", "everything", "filesystem"} else "auto"
    normalized_sort_mode = sort_mode if sort_mode in {"file_size", "group_total", "reclaimable"} else "reclaimable"
    query_signature = _build_duplicate_query_signature(
        root=resolved["root"],
        path=resolved["path"],
        absolute_path=resolved["absolute_path"],
        recursive=recursive,
        rules=normalized_rules,
        filter_rules=normalized_filter_rules,
        sort_mode=normalized_sort_mode,
        source=normalized_source,
        min_size=normalized_min_size,
        scan_limit=normalized_scan_limit,
    )

    with _duplicate_analysis_task_lock:
        for task in _duplicate_analysis_tasks.values():
            if task.query_signature == query_signature and task.status in {"queued", "running"}:
                return _build_duplicate_task_response(
                    task,
                    page=normalized_page,
                    page_size=normalized_page_size,
                )

    cached_snapshot = _find_duplicate_listing_snapshot_by_signature(query_signature)
    if cached_snapshot is not None:
        task = _complete_duplicate_analysis_task_from_snapshot(
            query_signature=query_signature,
            snapshot=cached_snapshot,
            scan_limit=normalized_scan_limit,
            message="复用查询缓存",
        )
        return _build_duplicate_task_response(
            task,
            page=normalized_page,
            page_size=normalized_page_size,
        )

    now = time.time()
    task = DuplicateAnalysisTask(
        task_id=uuid4().hex,
        query_signature=query_signature,
        root=resolved["root"],
        path=resolved["path"],
        absolute_path=resolved["absolute_path"],
        status="queued",
        stage="queued",
        message="已加入分析队列",
        groups=[],
        scanned_file_count=0,
        candidate_file_count=0,
        hash_computed_count=0,
        source=normalized_source,
        source_detail="",
        complete=False,
        scan_limit=normalized_scan_limit,
        snapshot_id="",
        error=None,
        created_at=now,
        started_at=None,
        updated_at=now,
        finished_at=None,
    )
    _store_duplicate_analysis_task(task)
    _duplicate_analysis_executor.submit(
        _run_duplicate_analysis_task,
        task.task_id,
        target_path,
        resolved,
        query_signature=query_signature,
        recursive=recursive,
        rules=normalized_rules,
        filter_rules=normalized_filter_rules,
        sort_mode=normalized_sort_mode,
        source=normalized_source,
        min_size=normalized_min_size,
        scan_limit=normalized_scan_limit,
    )
    return _build_duplicate_task_response(
        task,
        page=normalized_page,
        page_size=normalized_page_size,
    )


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


def delete_scoped_entry(
    root_key: Optional[str] = None,
    rel_path: str = "",
    *,
    absolute_path: str = "",
    recursive: bool = False,
    metadata: dict[str, Any] | None = None,
) -> dict:
    target_path, resolved = _resolve_deletable_entry(
        root_key,
        rel_path,
        absolute_path=absolute_path,
        recursive=recursive,
    )
    delete_record_id = _start_inline_delete_record(
        target_path,
        resolved,
        recursive=recursive,
        metadata=metadata,
    )

    try:
        _delete_path_with_permission_retry(target_path)
    except PermissionError as exc:
        _finish_inline_delete_record(delete_record_id, error=exc)
        raise HTTPException(status_code=403, detail=_format_delete_permission_error(exc)) from exc
    except OSError as exc:
        _finish_inline_delete_record(delete_record_id, error=exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        _finish_inline_delete_record(delete_record_id, error=exc)
        raise

    _finish_inline_delete_record(delete_record_id)

    return {
        "ok": True,
        "root": resolved["root"],
        "path": resolved["path"],
        "absolute_path": resolved["absolute_path"],
        "delete_record_id": delete_record_id,
    }


def _resolve_deletable_entry(
    root_key: Optional[str] = None,
    rel_path: str = "",
    *,
    absolute_path: str = "",
    recursive: bool = False,
) -> tuple[Path, dict]:
    target_path, resolved = resolve_request_path(root_key, rel_path, absolute_path=absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if _is_filesystem_root_path(target_path):
        raise HTTPException(status_code=400, detail="Filesystem root cannot be deleted")
    if not resolved["is_absolute"] and target_path == resolve_root_path(resolved["root"]):
        raise HTTPException(status_code=400, detail="Root path cannot be deleted")
    protected_metadata = _find_protected_repository_metadata(target_path, recursive=recursive)
    if protected_metadata is not None:
        raise HTTPException(
            status_code=400,
            detail=f"Git repository metadata cannot be deleted: {protected_metadata}",
        )
    if target_path.is_dir() and not recursive:
        raise HTTPException(status_code=400, detail="Directory deletion requires recursive=true")
    permanent_library_root = _find_permanent_media_library_root(target_path)
    if permanent_library_root is not None:
        raise HTTPException(
            status_code=409,
            detail=f"第1组是永久收藏区：{permanent_library_root}",
        )

    return target_path, resolved


def _find_permanent_media_library_root(path: Path) -> Path | None:
    """Return the owning ``1、平台`` root for a permanent-library path."""

    from backend.plugins.extensions import plugin_values

    permanent_root_names = {name.casefold() for group in plugin_values("permanent_media_root_names") for name in group}
    resolved = path.expanduser().resolve(strict=False)
    for candidate in (resolved, *resolved.parents):
        if candidate.name.casefold() in permanent_root_names:
            return candidate
    if resolved.is_dir():
        try:
            for directory, child_names, _file_names in os.walk(
                resolved,
                onerror=lambda error: (_ for _ in ()).throw(error),
            ):
                for child_name in child_names:
                    if child_name.casefold() in permanent_root_names:
                        return Path(directory) / child_name
        except OSError as exc:
            raise HTTPException(
                status_code=409,
                detail=f"无法确认目录中的第1组永久收藏区：{resolved}",
            ) from exc
    return None


def _make_path_writable(path: str | Path) -> None:
    try:
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    except OSError:
        pass


def _delete_path_with_permission_retry(target_path: Path) -> None:
    if target_path.is_dir():
        def retry_after_chmod(function, path, excinfo):
            _make_path_writable(path)
            function(path)

        shutil.rmtree(target_path, onexc=retry_after_chmod)
        return

    try:
        target_path.unlink()
    except PermissionError:
        _make_path_writable(target_path)
        target_path.unlink()


def _format_delete_permission_error(exc: BaseException) -> str:
    return f"Permission denied. Close apps using this file or check ACL permissions: {exc}"


def _compact_task_error(error_message: Any) -> str | None:
    if not isinstance(error_message, str):
        return None
    first_line = error_message.strip().splitlines()[0] if error_message.strip() else ""
    return first_line or None


_DELETE_SCOPED_ENTRY_PROCESS_CODE = r"""
import json
import os
import pathlib
import shutil
import stat
import sys
import time
import traceback


def read_records(state_path):
    path = pathlib.Path(state_path)
    if not path.exists():
        return {}
    for attempt in range(5):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            if attempt == 4:
                return {}
            time.sleep(0.02)
    return {}


def write_records(state_path, records):
    path = pathlib.Path(state_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temp_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp_path, path)


def update_record(state_path, task_id, updates):
    records = read_records(state_path)
    record = dict(records.get(task_id) or {"id": task_id, "task_id": task_id, "name": "filesystem_delete"})
    record.setdefault("id", task_id)
    record.setdefault("task_id", task_id)
    record.setdefault("name", "filesystem_delete")
    updates["updated_at"] = time.time()
    record.update(updates)
    records[task_id] = record
    write_records(state_path, records)


def make_path_writable(path):
    try:
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    except OSError:
        pass


def format_delete_error(exc):
    if isinstance(exc, PermissionError):
        return f"Permission denied. Close apps using this file or check ACL permissions: {exc}"
    return str(exc)


def append_skipped(skipped, path, exc):
    skipped.append({"path": str(path), "error": format_delete_error(exc)})


def delete_path_with_permission_retry(target):
    skipped = []
    if target.is_dir():
        def retry_after_chmod(function, path, excinfo):
            make_path_writable(path)
            try:
                function(path)
            except Exception as retry_exc:
                append_skipped(skipped, path, retry_exc)

        try:
            shutil.rmtree(target, onexc=retry_after_chmod)
        except Exception as exc:
            if not skipped:
                raise
            append_skipped(skipped, target, exc)
        return skipped

    try:
        target.unlink()
    except PermissionError:
        make_path_writable(target)
        try:
            target.unlink()
        except Exception as retry_exc:
            append_skipped(skipped, target, retry_exc)
    except Exception as exc:
        append_skipped(skipped, target, exc)
    return skipped


def main():
    task_id, target_path, recursive_raw, state_path = sys.argv[1:5]
    try:
        target = pathlib.Path(target_path)
        from backend.api.filesystem import _find_permanent_media_library_root

        permanent_library_root = _find_permanent_media_library_root(target)
        if permanent_library_root is not None:
            raise RuntimeError(f"第1组是永久收藏区：{permanent_library_root}")
        if target.is_dir():
            if recursive_raw != "1":
                raise RuntimeError("Directory deletion requires recursive=true")
            skipped = delete_path_with_permission_retry(target)
        else:
            skipped = delete_path_with_permission_retry(target)
        if skipped:
            first_skipped = skipped[0]
            update_record(
                state_path,
                task_id,
                {
                    "status": "partial_failed",
                    "finished_at": time.time(),
                    "return_code": 2,
                    "error_message": f"Skipped {len(skipped)} entries; first: {first_skipped['path']}: {first_skipped['error']}",
                    "skipped_count": len(skipped),
                    "skipped_paths": skipped[:50],
                },
            )
            return
        update_record(
            state_path,
            task_id,
            {
                "status": "completed",
                "finished_at": time.time(),
                "return_code": 0,
                "error_message": None,
                "skipped_count": 0,
                "skipped_paths": [],
            },
        )
    except Exception as exc:
        update_record(
            state_path,
            task_id,
            {
                "status": "failed",
                "finished_at": time.time(),
                "return_code": 1,
                "error_message": f"{format_delete_error(exc)}\n{traceback.format_exc()}",
            },
        )
        raise


if __name__ == "__main__":
    main()
"""


def _delete_tasks_state_path() -> Path:
    settings = get_settings()
    return settings.data_dir / FILESYSTEM_DELETE_TASKS_STATE_FILE


def _read_delete_task_records_unlocked() -> dict[str, dict[str, Any]]:
    state_path = _delete_tasks_state_path()
    if not state_path.exists():
        return {}
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): value for key, value in data.items() if isinstance(value, dict)}


def _write_delete_task_records_unlocked(records: dict[str, dict[str, Any]]) -> None:
    state_path = _delete_tasks_state_path()
    state_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = state_path.with_name(f"{state_path.name}.{os.getpid()}.tmp")
    temp_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp_path, state_path)


def _read_delete_task_records() -> dict[str, dict[str, Any]]:
    with _filesystem_delete_task_lock:
        return _read_delete_task_records_unlocked()


def _update_delete_task_record(task_id: str, updates: dict[str, Any]) -> dict[str, Any]:
    with _filesystem_delete_task_lock:
        records = _read_delete_task_records_unlocked()
        record = dict(records.get(task_id) or {})
        updates["updated_at"] = time.time()
        record.update(updates)
        records[task_id] = record
        _write_delete_task_records_unlocked(records)
        return record


def _start_inline_delete_record(
    target_path: Path,
    resolved: dict[str, Any],
    *,
    recursive: bool,
    metadata: dict[str, Any] | None,
) -> str:
    record_id = uuid4().hex
    now = time.time()
    record_metadata = {
        "root": resolved["root"],
        "path": resolved["path"],
        "absolute_path": resolved["absolute_path"],
        "target_path": os.fspath(target_path),
        "entry_name": target_path.name or os.fspath(target_path),
        "recursive": bool(recursive),
        "is_directory": target_path.is_dir(),
        "execution": "inline",
    }
    record_metadata.update(dict(metadata or {}))
    _update_delete_task_record(
        record_id,
        {
            "id": record_id,
            "task_id": record_id,
            "name": FILESYSTEM_DELETE_TASK_NAME,
            "status": "running",
            "queued_at": now,
            "started_at": now,
            "finished_at": None,
            "pid": os.getpid(),
            "pid_started_at": _process_create_time(os.getpid()),
            "return_code": None,
            "skipped_count": 0,
            "skipped_paths": [],
            "error_message": None,
            "metadata": record_metadata,
        },
    )
    return record_id


def _finish_inline_delete_record(record_id: str, *, error: BaseException | None = None) -> None:
    _update_delete_task_record(
        record_id,
        {
            "status": "failed" if error is not None else "completed",
            "finished_at": time.time(),
            "return_code": 1 if error is not None else 0,
            "error_message": str(error) if error is not None else None,
        },
    )


def _process_create_time(pid: int) -> float | None:
    try:
        return float(psutil.Process(pid).create_time())
    except (psutil.NoSuchProcess, psutil.AccessDenied, ValueError):
        return None


def _delete_process_is_alive(pid: Any, pid_started_at: Any = None) -> bool:
    try:
        normalized_pid = int(pid)
    except (TypeError, ValueError):
        return False
    try:
        process = psutil.Process(normalized_pid)
        if not process.is_running() or process.status() == psutil.STATUS_ZOMBIE:
            return False
        if pid_started_at is not None:
            try:
                expected_started_at = float(pid_started_at)
            except (TypeError, ValueError):
                expected_started_at = 0.0
            if expected_started_at and abs(float(process.create_time()) - expected_started_at) > 2:
                return False
        return True
    except psutil.AccessDenied:
        return True
    except psutil.NoSuchProcess:
        return False


def _poll_known_delete_process(task_id: str) -> int | None:
    with _filesystem_delete_task_lock:
        process = _filesystem_delete_processes.get(task_id)
    if process is None:
        return None

    return_code = process.poll()
    if return_code is not None:
        with _filesystem_delete_task_lock:
            _filesystem_delete_processes.pop(task_id, None)
    return return_code


def _target_path_exists(record: dict[str, Any]) -> bool:
    metadata = dict(record.get("metadata") or {})
    target_path = str(record.get("target_path") or metadata.get("target_path") or "")
    if not target_path:
        return False
    try:
        return Path(target_path).exists()
    except OSError:
        return True


def _refresh_delete_task_record(record: dict[str, Any]) -> dict[str, Any]:
    task_id = str(record.get("id") or record.get("task_id") or "")
    if not task_id:
        return record

    latest = dict(_read_delete_task_records().get(task_id) or record)
    status = str(latest.get("status") or "unknown")
    if status not in {"pending", "running"}:
        return latest

    return_code = _poll_known_delete_process(task_id)
    refreshed = dict(_read_delete_task_records().get(task_id) or latest)
    if str(refreshed.get("status") or "unknown") not in {"pending", "running"}:
        return refreshed
    latest = refreshed
    pid = latest.get("pid")
    if _delete_process_is_alive(pid, latest.get("pid_started_at")):
        return _update_delete_task_record(
            task_id,
            {
                "status": "running",
                "started_at": latest.get("started_at") or time.time(),
            },
        )

    finished_at = latest.get("finished_at") or time.time()
    if _target_path_exists(latest):
        if int(latest.get("skipped_count") or 0) > 0 or str(latest.get("error_message") or "").startswith("Skipped "):
            return _update_delete_task_record(
                task_id,
                {
                    "status": "partial_failed",
                    "finished_at": finished_at,
                    "return_code": latest.get("return_code") if latest.get("return_code") is not None else 2,
                },
            )
        try:
            updated_age = time.time() - float(latest.get("updated_at") or 0)
        except (TypeError, ValueError):
            updated_age = 999.0
        if status == "running" and updated_age < 1.0:
            return latest
        return _update_delete_task_record(
            task_id,
            {
                "status": "failed",
                "finished_at": finished_at,
                "return_code": return_code,
                "error_message": latest.get("error_message") or "Delete process exited before reporting completion",
            },
        )

    return _update_delete_task_record(
        task_id,
        {
            "status": "completed",
            "finished_at": finished_at,
            "return_code": 0 if return_code is None else return_code,
            "error_message": None,
        },
    )


def _iter_delete_task_snapshots() -> Iterator[dict[str, Any]]:
    records = _read_delete_task_records()
    snapshots = sorted(
        records.values(),
        key=lambda item: float(item.get("queued_at") or 0),
        reverse=True,
    )
    for snapshot in snapshots:
        yield _refresh_delete_task_record(snapshot)


def _serialize_delete_task_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    metadata = dict(snapshot.get("metadata") or {})
    return {
        "id": snapshot.get("id") or "",
        "task_id": snapshot.get("task_id") or snapshot.get("id") or "",
        "name": snapshot.get("name") or "",
        "status": snapshot.get("status") or "unknown",
        "queued_at": snapshot.get("queued_at"),
        "started_at": snapshot.get("started_at"),
        "updated_at": snapshot.get("updated_at"),
        "finished_at": snapshot.get("finished_at"),
        "pid": snapshot.get("pid"),
        "pid_started_at": snapshot.get("pid_started_at"),
        "return_code": snapshot.get("return_code"),
        "skipped_count": snapshot.get("skipped_count") or 0,
        "skipped_paths": snapshot.get("skipped_paths") or [],
        "error_message": _compact_task_error(snapshot.get("error_message")),
        "metadata": metadata,
        "target_path": metadata.get("target_path") or "",
        "entry_name": metadata.get("entry_name") or "",
    }


def list_delete_task_snapshots(*, entry_id: str | None = None) -> dict:
    normalized_entry_id = str(entry_id or "").strip()
    tasks: list[dict[str, Any]] = []
    for snapshot in _iter_delete_task_snapshots():
        if snapshot.get("name") != FILESYSTEM_DELETE_TASK_NAME:
            continue
        metadata = dict(snapshot.get("metadata") or {})
        if normalized_entry_id and metadata.get("entry_id") not in {normalized_entry_id, None, ""}:
            continue
        tasks.append(_serialize_delete_task_snapshot(snapshot))
    return {"tasks": tasks}


def get_delete_task_snapshot(task_id: str, *, entry_id: str | None = None) -> dict:
    normalized_task_id = str(task_id or "").strip()
    if not normalized_task_id:
        raise HTTPException(status_code=404, detail="Delete task not found")

    for task in list_delete_task_snapshots(entry_id=entry_id)["tasks"]:
        if task["id"] == normalized_task_id:
            return task
    raise HTTPException(status_code=404, detail="Delete task not found")


def enqueue_delete_scoped_entry(
    root_key: Optional[str] = None,
    rel_path: str = "",
    *,
    absolute_path: str = "",
    recursive: bool = False,
    metadata: dict[str, Any] | None = None,
) -> dict:
    target_path, resolved = _resolve_deletable_entry(
        root_key,
        rel_path,
        absolute_path=absolute_path,
        recursive=recursive,
    )
    task_metadata = {
        "root": resolved["root"],
        "path": resolved["path"],
        "absolute_path": resolved["absolute_path"],
        "target_path": os.fspath(target_path),
        "entry_name": target_path.name or os.fspath(target_path),
        "recursive": bool(recursive),
        "is_directory": target_path.is_dir(),
    }
    task_metadata.update(dict(metadata or {}))
    task_id = uuid4().hex
    now = time.time()
    _update_delete_task_record(
        task_id,
        {
            "id": task_id,
            "task_id": task_id,
            "name": FILESYSTEM_DELETE_TASK_NAME,
            "status": "pending",
            "queued_at": now,
            "started_at": None,
            "finished_at": None,
            "pid": None,
            "pid_started_at": None,
            "return_code": None,
            "skipped_count": 0,
            "skipped_paths": [],
            "error_message": None,
            "metadata": task_metadata,
        },
    )
    state_path = _delete_tasks_state_path()
    command = python_service_command(
        "-c",
        _DELETE_SCOPED_ENTRY_PROCESS_CODE,
        task_id,
        os.fspath(target_path),
        "1" if recursive else "0",
        os.fspath(state_path),
        preferred_root=ROOT_DIR,
        executable=sys.executable,
    )
    try:
        process = popen_service(
            command,
            cwd=os.fspath(ROOT_DIR),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        _update_delete_task_record(
            task_id,
            {
                "status": "failed",
                "finished_at": time.time(),
                "error_message": str(exc),
            },
        )
        raise HTTPException(status_code=500, detail=f"Failed to start delete process: {exc}") from exc

    with _filesystem_delete_task_lock:
        _filesystem_delete_processes[task_id] = process
    pid_started_at = _process_create_time(process.pid)
    return_code = process.poll()
    current_record = _read_delete_task_records().get(task_id) or {}
    current_status = str(current_record.get("status") or "pending")
    if current_status in {"pending", "running"} and return_code is None:
        _update_delete_task_record(
            task_id,
            {
                "status": "running",
                "started_at": time.time(),
                "pid": process.pid,
                "pid_started_at": pid_started_at,
            },
        )
    else:
        _update_delete_task_record(
            task_id,
            {
                "pid": process.pid,
                "pid_started_at": pid_started_at,
            },
        )
    return {
        "ok": True,
        "queued": True,
        "task_id": task_id,
        "pid": process.pid,
        "task": get_delete_task_snapshot(task_id, entry_id=metadata.get("entry_id") if metadata else None),
    }


def _has_desktop_session() -> bool:
    if sys.platform in {"win32", "darwin"}:
        return True
    return bool(
        os.environ.get("DISPLAY")
        or os.environ.get("WAYLAND_DISPLAY")
        or os.environ.get("DESKTOP_SESSION")
        or os.environ.get("XDG_CURRENT_DESKTOP")
    )


def _launch_path_in_file_manager(target_path: Path) -> tuple[bool, bool, str, str]:
    normalized_target_path = target_path.resolve(strict=False)

    try:
        if sys.platform == "win32":
            command = (
                ["explorer", os.fspath(normalized_target_path)]
                if normalized_target_path.is_dir()
                else ["explorer", "/select,", os.fspath(normalized_target_path)]
            )
            popen_service(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True, True, "explorer", ""

        if sys.platform == "darwin":
            command = (
                ["open", os.fspath(normalized_target_path)]
                if normalized_target_path.is_dir()
                else ["open", "-R", os.fspath(normalized_target_path)]
            )
            popen_service(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True, True, "open", ""

        if not _has_desktop_session():
            return False, False, "", "当前设备没有可用的桌面文件管理器"

        opener = shutil.which("xdg-open")
        if not opener:
            return False, False, "", "当前设备没有可用的桌面文件管理器"

        open_path = normalized_target_path if normalized_target_path.is_dir() else normalized_target_path.parent
        popen_service([opener, os.fspath(open_path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True, True, "xdg-open", ""
    except OSError as exc:
        return False, False, "", str(exc)


def _launch_file_in_local_browser(target_path: Path) -> tuple[bool, bool, str, str]:
    normalized_target_path = target_path.resolve(strict=False)
    if not normalized_target_path.is_file():
        return False, False, "", "目标不是文件"

    if not _has_desktop_session():
        return False, False, "", "当前设备没有可用的桌面浏览器"

    file_url = normalized_target_path.as_uri()
    try:
        if sys.platform == "win32":
            try:
                os.startfile(file_url)  # type: ignore[attr-defined]
                return True, True, "startfile", ""
            except OSError as exc:
                try:
                    popen_service(
                        ["rundll32.exe", "url.dll,FileProtocolHandler", file_url],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    return True, True, "rundll32", ""
                except OSError:
                    pass
                opened = webbrowser.open_new_tab(file_url)
                return bool(opened), True, "webbrowser", "" if opened else str(exc)

        if sys.platform == "darwin":
            popen_service(["open", file_url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True, True, "open", ""

        opener = shutil.which("xdg-open")
        if opener:
            popen_service([opener, file_url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True, True, "xdg-open", ""

        opened = webbrowser.open_new_tab(file_url)
        return bool(opened), True, "webbrowser", "" if opened else "浏览器未接受打开请求"
    except OSError as exc:
        return False, True, "", str(exc)


def reveal_scoped_entry(
    root_key: Optional[str] = None,
    rel_path: str = "",
    *,
    absolute_path: str = "",
) -> dict:
    target_path, resolved = resolve_request_path(root_key, rel_path, absolute_path=absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Path not found")

    directory_path = target_path if target_path.is_dir() else target_path.parent
    launched, supported, method, detail = _launch_path_in_file_manager(target_path)
    return RevealEntryResponse(
        ok=launched,
        supported=supported,
        launched=launched,
        method=method,
        detail=detail,
        root=resolved["root"],
        path=resolved["path"],
        absolute_path=resolved["absolute_path"],
        target_path=os.fspath(target_path.resolve(strict=False)),
        directory_path=os.fspath(directory_path.resolve(strict=False)),
    ).model_dump()


def open_scoped_file_in_local_browser(
    root_key: Optional[str] = None,
    rel_path: str = "",
    *,
    absolute_path: str = "",
) -> dict:
    target_path, resolved = resolve_request_path(root_key, rel_path, absolute_path=absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if not target_path.is_file():
        raise HTTPException(status_code=400, detail="Path is not a file")

    launched, supported, method, detail = _launch_file_in_local_browser(target_path)
    return RevealEntryResponse(
        ok=launched,
        supported=supported,
        launched=launched,
        method=method,
        detail=detail,
        root=resolved["root"],
        path=resolved["path"],
        absolute_path=resolved["absolute_path"],
        target_path=os.fspath(target_path.resolve(strict=False)),
        directory_path=os.fspath(target_path.parent.resolve(strict=False)),
    ).model_dump()


def build_file_response(root_key: Optional[str] = None, rel_path: str = "", *, absolute_path: str = "") -> FileResponse:
    target_path, _ = resolve_request_path(root_key, rel_path, absolute_path=absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if not target_path.is_file():
        raise HTTPException(status_code=400, detail="Path is not a file")

    media_type, _ = mimetypes.guess_type(os.fspath(target_path))
    return FileResponse(
        path=os.fspath(target_path),
        media_type=media_type or "application/octet-stream",
        filename=target_path.name,
        content_disposition_type="inline",
    )


def read_text_file(
    root_key: Optional[str] = None,
    rel_path: str = "",
    *,
    absolute_path: str = "",
    encoding: str = "utf-8",
) -> dict:
    target_path, resolved = resolve_request_path(root_key, rel_path, absolute_path=absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if not target_path.is_file():
        raise HTTPException(status_code=400, detail="Path is not a file")

    try:
        stat_result = target_path.stat()
        text = target_path.read_text(encoding=encoding)
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"Failed to decode file as {encoding}") from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Failed to read file: {exc}") from exc

    return {
        "ok": True,
        "root": resolved["root"],
        "path": resolved["path"],
        "absolute_path": os.fspath(target_path.resolve(strict=False)),
        "encoding": encoding,
        "size": stat_result.st_size,
        "modified_at": int(stat_result.st_mtime * 1000),
        "text": text,
    }


def write_text_file(
    root_key: Optional[str] = None,
    rel_path: str = "",
    *,
    absolute_path: str = "",
    text: str = "",
    encoding: str = "utf-8",
) -> dict:
    target_path, resolved = resolve_request_path(root_key, rel_path, absolute_path=absolute_path)
    if target_path.exists() and not target_path.is_file():
        raise HTTPException(status_code=400, detail="Path is not a file")

    parent_path = target_path.parent
    if not parent_path.exists():
        raise HTTPException(status_code=404, detail="Parent directory not found")
    if not parent_path.is_dir():
        raise HTTPException(status_code=400, detail="Parent path is not a directory")

    try:
        target_path.write_text(text, encoding=encoding)
        stat_result = target_path.stat()
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Failed to write file: {exc}") from exc

    absolute_identity_path = os.fspath(target_path.resolve(strict=False))
    return {
        "ok": True,
        "root": resolved["root"],
        "path": resolved["path"] or target_path.name,
        "absolute_path": absolute_identity_path,
        "encoding": encoding,
        "size": stat_result.st_size,
        "modified_at": int(stat_result.st_mtime * 1000),
    }


def rename_labelme_annotation_pair(req: LabelmeRenameRequest) -> dict:
    source_image_path, source_resolved = resolve_request_path(req.root, req.path, absolute_path=req.absolute_path)
    if not source_image_path.exists():
        raise HTTPException(status_code=404, detail="Source image not found")
    if not source_image_path.is_file():
        raise HTTPException(status_code=400, detail="Source path is not a file")
    if source_image_path.suffix.lower() not in IMAGE_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Source path is not a supported image file")

    base_root = req.base_root if req.base_root is not None else req.root
    base_path = req.base_path or ""
    base_absolute_path = req.base_absolute_path or ""
    if not base_absolute_path and not base_root:
        base_absolute_path = os.fspath(source_image_path.parent)

    base_dir_path, _ = resolve_request_path(base_root, base_path, absolute_path=base_absolute_path)
    if not base_dir_path.exists():
        raise HTTPException(status_code=404, detail="Base directory not found")
    if not base_dir_path.is_dir():
        raise HTTPException(status_code=400, detail="Base path is not a directory")

    target_relative_path = _normalize_strict_relative_file_path(req.target_relative_path)
    raw_target_path = _ensure_within_root(base_dir_path, base_dir_path / target_relative_path)
    target_image_path = raw_target_path if raw_target_path.suffix else raw_target_path.with_suffix(source_image_path.suffix)
    if target_image_path.suffix.lower() != source_image_path.suffix.lower():
        raise HTTPException(status_code=400, detail="Target image extension must match the source image extension")
    if target_image_path.name in {"", ".", ".."}:
        raise HTTPException(status_code=400, detail="Target path must include a file name")

    target_image_path = _ensure_within_root(base_dir_path, target_image_path)
    target_relative_path = os.fspath(target_image_path.relative_to(base_dir_path)).replace("\\", "/")
    source_json_path = source_image_path.with_suffix(".json")
    target_json_path = target_image_path.with_suffix(".json")
    source_json_exists = source_json_path.exists()
    target_image_same = _paths_equal(source_image_path, target_image_path)
    target_json_same = _paths_equal(source_json_path, target_json_path)
    target_image_exists = target_image_path.exists() and not target_image_same
    target_json_exists = target_json_path.exists() and not target_json_same

    if target_image_path.exists() and target_image_path.is_dir():
        raise HTTPException(status_code=400, detail="Target image path is a directory")
    if target_json_path.exists() and target_json_path.is_dir():
        raise HTTPException(status_code=400, detail="Target JSON path is a directory")
    if (target_image_exists or target_json_exists) and not req.overwrite:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Target image or annotation JSON already exists",
                "target_image_exists": target_image_exists,
                "target_json_exists": target_json_exists,
                "target_relative_path": target_relative_path,
            },
        )

    next_json_text = ""
    if source_json_exists:
        if not source_json_path.is_file():
            raise HTTPException(status_code=400, detail="Source annotation JSON path is not a file")
        try:
            document = json.loads(source_json_path.read_text(encoding=req.encoding))
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=400, detail=f"Failed to decode annotation JSON as {req.encoding}") from exc
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="Failed to parse annotation JSON") from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Failed to read annotation JSON: {exc}") from exc

        if isinstance(document, dict):
            document["imagePath"] = target_image_path.name
        else:
            raise HTTPException(status_code=400, detail="Annotation JSON root must be an object")
        next_json_text = f"{json.dumps(document, ensure_ascii=False, indent=2)}\n"

    target_image_path.parent.mkdir(parents=True, exist_ok=True)
    if source_json_exists:
        target_json_path.parent.mkdir(parents=True, exist_ok=True)

    overwritten = bool(target_image_exists or target_json_exists)
    try:
        if not target_image_same:
            os.replace(source_image_path, target_image_path)

        json_moved = False
        json_updated = False
        if source_json_exists:
            if target_json_same:
                source_json_path.write_text(next_json_text, encoding=req.encoding)
            else:
                target_json_path.write_text(next_json_text, encoding=req.encoding)
                try:
                    source_json_path.unlink()
                except FileNotFoundError:
                    pass
                json_moved = True
            json_updated = True
        elif target_json_exists and req.overwrite:
            target_json_path.unlink()
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Permission denied") from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Failed to rename annotation files: {exc}") from exc

    return {
        "ok": True,
        "root": source_resolved["root"],
        "path": target_relative_path if source_resolved["root"] else os.fspath(target_image_path),
        "absolute_path": os.fspath(target_image_path.resolve(strict=False)),
        "source_image_absolute_path": os.fspath(source_image_path.resolve(strict=False)),
        "target_image_absolute_path": os.fspath(target_image_path.resolve(strict=False)),
        "source_json_absolute_path": os.fspath(source_json_path.resolve(strict=False)) if source_json_exists else "",
        "target_json_absolute_path": os.fspath(target_json_path.resolve(strict=False)) if source_json_exists else "",
        "target_relative_path": target_relative_path,
        "target_name": target_image_path.name,
        "json_moved": json_moved,
        "json_updated": json_updated,
        "overwritten": overwritten,
    }


def build_ocr_preview_response(
    root_key: Optional[str] = None,
    rel_path: str = "",
    *,
    absolute_path: str = "",
    shape_type: OcrShapeType = "polygon",
    options: dict[str, Any] | None = None,
) -> dict:
    target_path, resolved = resolve_request_path(root_key, rel_path, absolute_path=absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if not target_path.is_file():
        raise HTTPException(status_code=400, detail="Path is not a file")

    try:
        if options:
            preview = run_paddle_ocr_preview(target_path, shape_type=shape_type, options=options)
        else:
            preview = run_paddle_ocr_preview(target_path, shape_type=shape_type)
    except OcrPreviewError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "ok": True,
        "root": resolved["root"],
        "path": resolved["path"],
        "absolute_path": os.fspath(target_path.resolve(strict=False)),
        "engine": preview["engine"],
        "shape_type": preview["shape_type"],
        "shape_count": preview["shape_count"],
        "document": preview["document"],
    }


def build_thumbnail_response(
    root_key: Optional[str] = None,
    rel_path: str = "",
    *,
    absolute_path: str = "",
    max_edge: int = 360,
    quality: int = 82,
) -> Response:
    target_path, _ = resolve_request_path(root_key, rel_path, absolute_path=absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if not target_path.is_file():
        raise HTTPException(status_code=400, detail="Path is not a file")
    media_info = _resolve_media_kind(target_path)
    if not media_info:
        raise HTTPException(status_code=400, detail="Path is not a supported media file")

    clamped_edge = max(64, min(max_edge, 2048))
    clamped_quality = max(40, min(quality, 95))
    kind, _ = media_info
    if kind == "video":
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            raise HTTPException(status_code=501, detail="Video thumbnail generation requires ffmpeg")

        try:
            result = run_quiet(
                [
                    ffmpeg_bin,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-ss",
                    "0.2",
                    "-i",
                    os.fspath(target_path),
                    "-frames:v",
                    "1",
                    "-vf",
                    f"scale=w={clamped_edge}:h={clamped_edge}:force_original_aspect_ratio=decrease",
                    "-f",
                    "image2pipe",
                    "-vcodec",
                    "mjpeg",
                    "pipe:1",
                ],
                capture_output=True,
                check=True,
                timeout=8,
            )
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(status_code=504, detail="Timed out generating video thumbnail") from exc
        except subprocess.CalledProcessError as exc:
            detail = exc.stderr.decode("utf-8", errors="ignore").strip() or "Failed to generate video thumbnail"
            raise HTTPException(status_code=500, detail=detail) from exc

        return Response(
            content=result.stdout,
            media_type="image/jpeg",
            headers={"Cache-Control": "private, max-age=300"},
        )

    resampling = getattr(Image, "Resampling", Image).LANCZOS

    try:
        with Image.open(target_path) as source_image:
            preview_image = ImageOps.exif_transpose(source_image)
            preview_image.thumbnail((clamped_edge, clamped_edge), resampling)

            has_alpha = (
                preview_image.mode in {"RGBA", "LA"}
                or (preview_image.mode == "P" and "transparency" in preview_image.info)
            )
            buffer = io.BytesIO()

            if has_alpha:
                if preview_image.mode not in {"RGBA", "LA"}:
                    preview_image = preview_image.convert("RGBA")
                preview_image.save(buffer, format="PNG", optimize=True)
                media_type = "image/png"
            else:
                preview_image = preview_image.convert("RGB")
                preview_image.save(
                    buffer,
                    format="JPEG",
                    quality=clamped_quality,
                    optimize=True,
                    progressive=True,
                )
                media_type = "image/jpeg"
    except UnidentifiedImageError as exc:
        raise HTTPException(status_code=400, detail="Failed to decode image") from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return Response(
        content=buffer.getvalue(),
        media_type=media_type,
        headers={"Cache-Control": "private, max-age=300"},
    )


def sync_device_file_records(
    req: DeviceFileSyncRequest,
    session: Session,
    *,
    device_id: str,
) -> dict:
    try:
        result = reconcile_device_file_batch(
            session,
            device_id,
            [
                DeviceFileSyncSnapshot(
                    absolute_path=item.absolute_path,
                    last_known_path=item.last_known_path,
                    content_hash=item.content_hash,
                    hash_algorithm=item.hash_algorithm,
                    visual_hash=item.visual_hash,
                    visual_hash_algorithm=item.visual_hash_algorithm,
                    file_size=item.file_size,
                    modified_at_ms=item.modified_at_ms,
                    duration_ms=item.duration_ms,
                    width_px=item.width_px,
                    height_px=item.height_px,
                    media_kind=item.media_kind,
                    mime_type=item.mime_type,
                    weight=item.weight,
                )
                for item in req.items
            ],
            mark_missing_as_dangling=req.mark_missing_as_dangling,
            scope_prefixes=req.scope_prefixes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "ok": True,
        "device_id": device_id,
        "processed_count": result.processed_count,
        "created_count": result.created_count,
        "rebound_count": result.rebound_count,
        "updated_count": result.updated_count,
        "dangling_count": result.dangling_count,
        "records": [
            {
                "id": get_device_file_public_id(record),
                "absolute_path": record.absolute_path,
                "last_known_path": record.last_known_path,
                "content_hash": record.content_hash,
                "hash_algorithm": record.hash_algorithm,
                "visual_hash": record.visual_hash,
                "visual_hash_algorithm": record.visual_hash_algorithm,
                "file_size": record.file_size,
                "modified_at_ms": record.modified_at_ms,
                "duration_ms": record.duration_ms,
                "width_px": record.width_px,
                "height_px": record.height_px,
                "media_kind": record.media_kind,
                "mime_type": record.mime_type,
                "match_status": record.match_status,
                "weight": record.weight,
            }
            for record in result.records
        ],
    }


def update_device_file_weight_for_request(
    req: DeviceFileWeightUpdateRequest,
    session: Session,
    *,
    device_id: str,
) -> dict:
    target_path, resolved = resolve_request_path(req.root, req.path, absolute_path=req.absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if not target_path.is_file():
        raise HTTPException(status_code=400, detail="Path is not a file")

    absolute_identity_path = os.fspath(target_path.resolve(strict=False))
    previous_record = session.exec(
        select(DeviceFile).where(
            DeviceFile.device_id == device_id,
            DeviceFile.absolute_path == absolute_identity_path,
        )
    ).first()
    previous_weight = int(previous_record.weight or 0) if previous_record is not None else 0
    try:
        record = update_device_file_weight(
            session,
            device_id,
            absolute_identity_path,
            weight=req.weight,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    from backend.plugins.extensions import plugin_values

    plugin_result = {}
    try:
        for result in plugin_values(
            "file_weight_updated", session,
            absolute_path=absolute_identity_path,
            previous_weight=previous_weight,
            new_weight=int(record.weight or 0),
        ):
            plugin_result.update(result)
    except (ImportError, OSError, SQLAlchemyError):
        # File rating is committed already; optional follow-up can fail separately.
        session.rollback()

    return {
        "ok": True,
        "id": get_device_file_public_id(record),
        "device_id": device_id,
        "root": resolved["root"],
        "path": resolved["path"],
        "absolute_path": absolute_identity_path,
        "weight": record.weight,
        **plugin_result,
    }


def _collect_device_file_scan_items(
    scanned_paths: list[Path],
    *,
    target_path: Path,
    root_path: Path | None,
    is_absolute_request: bool,
    is_directory: bool,
) -> tuple[list[dict], list[str], set[int]]:
    items: list[dict] = []
    identity_paths: list[str] = []
    file_sizes: set[int] = set()
    for file_path in scanned_paths:
        try:
            stat_result = file_path.stat()
        except OSError:
            continue

        identity_path = os.fspath(file_path.resolve(strict=False))
        if is_absolute_request:
            request_path = os.fspath(file_path)
        else:
            if root_path is None:
                raise ValueError("root_path is required for scoped device file scans")
            request_path = os.fspath(file_path.relative_to(root_path)).replace("\\", "/")
        if is_directory:
            relative_path = os.fspath(file_path.relative_to(target_path)).replace("\\", "/")
        else:
            relative_path = file_path.name
        folder_path = os.path.dirname(relative_path).replace("\\", "/")
        media_kind, mime_type = _guess_scan_file_metadata(file_path)

        items.append(
            {
                "name": file_path.name,
                "path": request_path,
                "absolute_path": os.fspath(file_path) if is_absolute_request else "",
                "relative_path": relative_path,
                "folder_path": "" if folder_path == "." else folder_path,
                "size": stat_result.st_size,
                "modified_at": int(stat_result.st_mtime * 1000),
                "media_kind": media_kind,
                "mime_type": mime_type,
                "_identity_path": identity_path,
            }
        )
        identity_paths.append(identity_path)
        file_sizes.add(stat_result.st_size)
    return items, identity_paths, file_sizes


def _load_device_file_scan_context(
    session: Session,
    *,
    device_id: str,
    identity_paths: list[str],
    file_sizes: set[int],
    scope_prefix: str,
) -> tuple[dict[str, DeviceFile], set[str], set[int], set[int]]:
    active_by_path = {}
    if identity_paths:
        active_by_path = {
            record.absolute_path: record
            for record in session.exec(
                select(DeviceFile).where(
                    DeviceFile.device_id == device_id,
                    DeviceFile.absolute_path.in_(identity_paths),
                )
            ).all()
            if record.absolute_path
        }

    dangling_paths = set()
    dangling_sizes = set()
    if identity_paths:
        dangling_paths = {
            record.last_known_path
            for record in session.exec(
                select(DeviceFile).where(
                    DeviceFile.device_id == device_id,
                    DeviceFile.absolute_path.is_(None),
                    DeviceFile.last_known_path.in_(identity_paths),
                )
            ).all()
            if record.last_known_path
        }
    if file_sizes:
        dangling_sizes = {
            record.file_size
            for record in session.exec(
                select(DeviceFile).where(
                    DeviceFile.device_id == device_id,
                    DeviceFile.absolute_path.is_(None),
                    DeviceFile.file_size.in_(list(file_sizes)),
                )
            ).all()
            if record.file_size is not None
        }

    unseen_active_sizes = {
        record.file_size
        for record in session.exec(
            select(DeviceFile).where(
                DeviceFile.device_id == device_id,
                DeviceFile.absolute_path.is_not(None),
            )
        ).all()
        if record.absolute_path
        and record.absolute_path not in identity_paths
        and _path_matches_scope_prefix(record.absolute_path, scope_prefix)
        and record.file_size is not None
    }

    return active_by_path, dangling_paths, dangling_sizes, unseen_active_sizes


def scan_device_file_records(
    req: DeviceFileScanRequest,
    session: Session,
    *,
    device_id: str,
) -> dict:
    target_path, resolved = resolve_request_path(req.root, req.path, absolute_path=req.absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Path not found")

    scanned_paths = _iter_scan_files(target_path, recursive=req.recursive)
    root_path = None if resolved["is_absolute"] else resolve_root_path(resolved["root"])
    is_directory = target_path.is_dir()
    scope_prefix = os.fspath(target_path.resolve(strict=False))

    items, identity_paths, file_sizes = _collect_device_file_scan_items(
        scanned_paths,
        target_path=target_path,
        root_path=root_path,
        is_absolute_request=bool(resolved["is_absolute"]),
        is_directory=is_directory,
    )

    active_by_path, dangling_paths, dangling_sizes, unseen_active_sizes = _load_device_file_scan_context(
        session,
        device_id=device_id,
        identity_paths=identity_paths,
        file_sizes=file_sizes,
        scope_prefix=scope_prefix,
    )

    hashed_count = 0
    snapshots: list[DeviceFileSyncSnapshot] = []
    for item in items:
        identity_path = item["_identity_path"]
        active_record = active_by_path.get(identity_path)
        should_hash = _should_hash_scanned_file(
            hash_mode=req.hash_mode,
            active_record=active_record,
            file_size=item["size"],
            modified_at_ms=item["modified_at"],
            has_dangling_same_path=identity_path in dangling_paths,
            has_dangling_same_size=item["size"] in dangling_sizes,
            has_unseen_active_same_size=item["size"] in unseen_active_sizes,
        )

        content_hash = None
        hash_algorithm = "sha256"
        if should_hash:
            try:
                content_hash = _compute_file_sha256(Path(identity_path))
            except OSError as exc:
                raise HTTPException(status_code=500, detail=f"Failed to hash file: {exc}") from exc
            hashed_count += 1
        elif (
            active_record
            and active_record.file_size == item["size"]
            and active_record.modified_at_ms == item["modified_at"]
            and active_record.content_hash
        ):
            content_hash = active_record.content_hash
            hash_algorithm = active_record.hash_algorithm or "sha256"

        item["content_hash"] = content_hash
        item["hash_algorithm"] = hash_algorithm
        item["_hashed"] = should_hash
        snapshots.append(
            DeviceFileSyncSnapshot(
                absolute_path=identity_path,
                last_known_path=identity_path,
                content_hash=content_hash,
                hash_algorithm=hash_algorithm,
                file_size=item["size"],
                modified_at_ms=item["modified_at"],
                media_kind=item["media_kind"],
                mime_type=item["mime_type"],
            )
        )

    try:
        result = reconcile_device_file_batch(
            session,
            device_id,
            snapshots,
            mark_missing_as_dangling=req.mark_missing_as_dangling,
            scope_prefixes=[scope_prefix],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    records_by_path = {
        record.absolute_path: record
        for record in result.records
        if record.absolute_path
    }
    response_items = []
    for item in items:
        identity_path = item.pop("_identity_path")
        hashed = item.pop("_hashed")
        record = records_by_path.get(identity_path)
        response_items.append(
            {
                **item,
                "id": get_device_file_public_id(record) if record else item.get("id"),
                "hashed": hashed,
                "match_status": record.match_status if record else "matched",
                "weight": record.weight if record else 0,
            }
        )

    return {
        "ok": True,
        "device_id": device_id,
        "root": resolved["root"],
        "path": resolved["path"],
        "absolute_path": resolved["absolute_path"],
        "is_directory": is_directory,
        "recursive": req.recursive,
        "hash_mode": req.hash_mode,
        "processed_count": result.processed_count,
        "hashed_count": hashed_count,
        "created_count": result.created_count,
        "rebound_count": result.rebound_count,
        "updated_count": result.updated_count,
        "dangling_count": result.dangling_count,
        "items": response_items,
    }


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


def _serialize_filesystem_media_list_local_run(run) -> dict[str, Any]:
    payload = serialize_local_job_run(run)
    status_map = {"succeeded": "completed", "interrupted": "failed"}
    result = {
        **payload,
        "task_id": run.id,
        "kind": "fs-media-list",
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


@router.post("/media/list/tasks")
def start_media_list_task(req: MediaListRequest):
    metadata = {
            "root": req.root,
            "path": req.path,
            "absolute_path": req.absolute_path,
            "recursive": req.recursive,
            "scan_limit": req.scan_limit,
        }
    local_run = submit_local_job(
        job_type="filesystem.media-list",
        payload={"request": req.model_dump(mode="json"), "metadata": metadata},
    )
    return _serialize_filesystem_media_list_local_run(local_run)


@router.get("/media/list/tasks/{task_id}")
def get_media_list_task(task_id: str):
    run = get_local_job_run(task_id)
    if run is None or run.job_type != "filesystem.media-list":
        raise HTTPException(status_code=404, detail="Media list task not found")
    return _serialize_filesystem_media_list_local_run(run)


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
