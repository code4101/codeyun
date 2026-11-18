"""Directory listing, index projections and short-lived recursive-stat cache.

Used by filesystem HTTP, storage accounting and the study library. This stable
provider owns its cache and Everything connection handle; no HTTP import or
background worker is needed to list a directory.
"""
from __future__ import annotations
import os
import platform
import shutil
import time
from collections import OrderedDict
from functools import cmp_to_key
from pathlib import Path
from threading import RLock
from typing import Iterator, Optional
from fastapi import HTTPException
from sqlmodel import Session, select
from backend.core.devices.device import get_device_id
from backend.models import DeviceFile
from backend.core.resources.filesystem_contracts import (
    DirectoryRecursiveStatsSource,
    DirectorySortField,
    DirectorySortProgram,
    DirectorySortRule,
)
from backend.core.resources.filesystem_paths import (
    DEVICE_ROOT_SENTINEL,
    _normalize_input_path,
    _path_matches_scope_prefix,
    resolve_request_path,
    resolve_root_path,
)


_filesystem_recursive_stats_cache_lock = RLock()


_filesystem_recursive_stats_cache: OrderedDict[str, tuple[float, dict[str, dict[str, int | None]]]] = OrderedDict()


_FILESYSTEM_RECURSIVE_STATS_CACHE_TTL_SECONDS = 15.0


_FILESYSTEM_RECURSIVE_STATS_CACHE_LIMIT = 64


_EVERYTHING3_UINT64_MAX = (1 << 64) - 1


_everything3_dll = None


_everything3_dll_path: str | None = None


def _entry_payload(entry: os.DirEntry[str], base_path: Path, *, use_absolute_path: bool) -> dict:
    try:
        stat_result = entry.stat()
    except OSError:
        stat_result = None

    full_path = Path(entry.path)
    entry_path = os.fspath(full_path) if use_absolute_path else os.fspath(full_path.relative_to(base_path)).replace("\\", "/")
    is_dir = entry.is_dir()
    return {
        "name": entry.name,
        "path": entry_path,
        "is_dir": is_dir,
        "size": None if is_dir or stat_result is None else stat_result.st_size,
        "modified_at": None if stat_result is None else int(stat_result.st_mtime * 1000),
    }


def _build_empty_directory_stats() -> dict[str, int | None]:
    return {
        "direct_file_bytes": None,
        "direct_file_count": None,
        "recursive_total_bytes": None,
        "recursive_file_count": None,
        "latest_descendant_modified_at": None,
        "max_weight": None,
        "weighted_file_count": None,
    }


def _build_directory_stats_by_name(
    session: Session | None,
    *,
    target_path: Path,
    directory_items: list[dict],
    required_fields: set[DirectorySortField] | None = None,
) -> dict[str, dict[str, int | None]]:
    if session is None or not directory_items:
        return {}

    normalized_required_fields = set(required_fields or set())
    if "recursive_total_bytes" in normalized_required_fields:
        normalized_required_fields.update(
            {
                "recursive_file_count",
                "latest_descendant_modified_at",
                "max_weight",
                "weighted_file_count",
            }
        )
    derived_fields = {
        "recursive_total_bytes",
        "recursive_file_count",
        "latest_descendant_modified_at",
        "max_weight",
        "weighted_file_count",
    }
    if not (normalized_required_fields & derived_fields):
        return {}

    try:
        device_id = get_device_id()
    except Exception:
        return {}

    scope_prefix = os.fspath(target_path.resolve(strict=False))
    normalized_prefix = (scope_prefix or "").strip().rstrip("/\\")
    if not normalized_prefix:
        return {}

    directory_names = {
        str(item.get("name") or "").lower(): str(item.get("name") or "")
        for item in directory_items
        if item.get("is_dir") and item.get("name")
    }
    if not directory_names:
        return {}

    rows = session.exec(
        select(
            DeviceFile.absolute_path,
            DeviceFile.file_size,
            DeviceFile.modified_at_ms,
            DeviceFile.weight,
        ).where(
            DeviceFile.device_id == device_id,
            DeviceFile.absolute_path.is_not(None),
            DeviceFile.match_status == "matched",
            DeviceFile.absolute_path.startswith(normalized_prefix),
        )
    ).all()

    stats_by_name: dict[str, dict[str, int | None]] = {}
    for absolute_path, file_size, modified_at_ms, weight in rows:
        if not absolute_path or not _path_matches_scope_prefix(absolute_path, normalized_prefix):
            continue

        relative_path = absolute_path[len(normalized_prefix):].lstrip("/\\")
        if not relative_path:
            continue

        normalized_relative = relative_path.replace("/", "\\")
        relative_segments = normalized_relative.split("\\", 1)
        first_segment = relative_segments[0].strip()
        child_relative_path = relative_segments[1] if len(relative_segments) > 1 else ""
        if not first_segment:
            continue

        directory_name = directory_names.get(first_segment.lower())
        if not directory_name:
            continue

        stats = stats_by_name.setdefault(directory_name, _build_empty_directory_stats())
        size_value = int(file_size) if isinstance(file_size, (int, float)) else 0
        modified_value = int(modified_at_ms) if isinstance(modified_at_ms, (int, float)) else None
        weight_value = int(weight) if isinstance(weight, (int, float)) else 0

        if "recursive_total_bytes" in normalized_required_fields:
            stats["recursive_total_bytes"] = int(stats["recursive_total_bytes"] or 0) + size_value
        if "recursive_file_count" in normalized_required_fields:
            stats["recursive_file_count"] = int(stats["recursive_file_count"] or 0) + 1
        if "latest_descendant_modified_at" in normalized_required_fields and modified_value is not None:
            stats["latest_descendant_modified_at"] = max(
                int(stats["latest_descendant_modified_at"] or 0),
                modified_value,
            )
        if "max_weight" in normalized_required_fields:
            stats["max_weight"] = max(int(stats["max_weight"] or 0), weight_value)
        if "weighted_file_count" in normalized_required_fields and weight_value != 0:
            stats["weighted_file_count"] = int(stats["weighted_file_count"] or 0) + 1

    return stats_by_name


def _build_direct_file_stats(path: Path) -> dict[str, int | None]:
    direct_file_bytes = 0
    direct_file_count = 0
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                try:
                    if not entry.is_file():
                        continue
                    stat_result = entry.stat()
                except OSError:
                    continue
                direct_file_bytes += int(stat_result.st_size)
                direct_file_count += 1
    except (FileNotFoundError, NotADirectoryError, PermissionError, OSError):
        return {}

    return {
        "direct_file_bytes": direct_file_bytes,
        "direct_file_count": direct_file_count,
    }


def _build_direct_directory_stats_by_name(
    *,
    target_path: Path,
    directory_items: list[dict],
    existing_stats_by_name: dict[str, dict[str, int | None]] | None = None,
) -> dict[str, dict[str, int | None]]:
    if not directory_items:
        return {}

    stats_by_name: dict[str, dict[str, int | None]] = {}
    for item in directory_items:
        name = str(item.get("name") or "")
        if not name:
            continue
        existing_stats = (existing_stats_by_name or {}).get(name)
        if existing_stats and existing_stats.get("direct_file_bytes") is not None:
            continue

        direct_stats = _build_direct_file_stats(Path(target_path) / name)
        if direct_stats:
            stats_by_name[name] = direct_stats

    return stats_by_name


def _scan_recursive_directory_stats(path: Path) -> dict[str, int | None]:
    recursive_total_bytes = 0
    recursive_file_count = 0
    latest_descendant_modified_at: int | None = None

    def touch_modified(stat_result: os.stat_result) -> None:
        nonlocal latest_descendant_modified_at
        modified_at = int(stat_result.st_mtime * 1000)
        latest_descendant_modified_at = max(latest_descendant_modified_at or 0, modified_at)

    def scan_dir(directory: Path) -> None:
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    try:
                        stat_result = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue

                    if entry.is_file(follow_symlinks=False):
                        nonlocal recursive_total_bytes, recursive_file_count
                        recursive_total_bytes += int(stat_result.st_size)
                        recursive_file_count += 1
                        touch_modified(stat_result)
                    elif entry.is_dir(follow_symlinks=False):
                        touch_modified(stat_result)
                        scan_dir(Path(entry.path))
        except (FileNotFoundError, NotADirectoryError, PermissionError, OSError):
            return

    scan_dir(path)
    return {
        "recursive_total_bytes": recursive_total_bytes,
        "recursive_file_count": recursive_file_count,
        "latest_descendant_modified_at": latest_descendant_modified_at,
    }


def _clone_directory_stats_by_name(
    stats_by_name: dict[str, dict[str, int | None]],
) -> dict[str, dict[str, int | None]]:
    return {
        name: dict(stats)
        for name, stats in stats_by_name.items()
    }


def _filesystem_recursive_stats_cache_key(target_path: Path) -> str:
    return os.fspath(target_path.resolve(strict=False))


def _get_cached_filesystem_recursive_directory_stats(
    *,
    target_path: Path,
) -> dict[str, dict[str, int | None]] | None:
    cache_key = _filesystem_recursive_stats_cache_key(target_path)
    now = time.time()
    with _filesystem_recursive_stats_cache_lock:
        while _filesystem_recursive_stats_cache:
            oldest_key, (cached_at, _) = next(iter(_filesystem_recursive_stats_cache.items()))
            if now - cached_at <= _FILESYSTEM_RECURSIVE_STATS_CACHE_TTL_SECONDS:
                break
            _filesystem_recursive_stats_cache.pop(oldest_key, None)
        cached = _filesystem_recursive_stats_cache.get(cache_key)
        if cached is None:
            return None
        cached_at, cached_stats = cached
        if now - cached_at > _FILESYSTEM_RECURSIVE_STATS_CACHE_TTL_SECONDS:
            _filesystem_recursive_stats_cache.pop(cache_key, None)
            return None
        _filesystem_recursive_stats_cache.move_to_end(cache_key)
        return _clone_directory_stats_by_name(cached_stats)


def _store_cached_filesystem_recursive_directory_stats(
    *,
    target_path: Path,
    stats_by_name: dict[str, dict[str, int | None]],
) -> None:
    cache_key = _filesystem_recursive_stats_cache_key(target_path)
    with _filesystem_recursive_stats_cache_lock:
        _filesystem_recursive_stats_cache[cache_key] = (
            time.time(),
            _clone_directory_stats_by_name(stats_by_name),
        )
        _filesystem_recursive_stats_cache.move_to_end(cache_key)
        while len(_filesystem_recursive_stats_cache) > _FILESYSTEM_RECURSIVE_STATS_CACHE_LIMIT:
            _filesystem_recursive_stats_cache.popitem(last=False)


def _build_filesystem_recursive_directory_stats_by_name(
    *,
    target_path: Path,
    directory_items: list[dict],
) -> dict[str, dict[str, int | None]]:
    if not directory_items:
        return {}

    cached_stats = _get_cached_filesystem_recursive_directory_stats(target_path=target_path)
    if cached_stats is not None:
        return cached_stats

    stats_by_name: dict[str, dict[str, int | None]] = {}
    for item in directory_items:
        name = str(item.get("name") or "")
        if not name:
            continue
        stats = _build_empty_directory_stats()
        stats.update(_scan_recursive_directory_stats(Path(target_path) / name))
        stats_by_name[name] = stats

    _store_cached_filesystem_recursive_directory_stats(
        target_path=target_path,
        stats_by_name=stats_by_name,
    )
    return stats_by_name


def _iter_everything3_dll_candidates() -> Iterator[Path]:
    env_paths = [
        os.environ.get("CODEYUN_EVERYTHING3_DLL", ""),
        os.environ.get("EVERYTHING3_DLL", ""),
    ]
    for raw_path in env_paths:
        if raw_path:
            yield Path(raw_path)

    if os.name != "nt":
        return

    local_app_data = os.environ.get("LOCALAPPDATA", "")
    program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    program_files_x86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    machine = platform.machine().lower()
    dll_name = "Everything3_x64.dll" if "64" in machine else "Everything3_x86.dll"
    for base_path in [
        Path(local_app_data) / "CodeYun" / "EverythingSDK3" / "dll" / dll_name if local_app_data else None,
        Path(program_files) / "Everything 1.5a" / dll_name,
        Path(program_files) / "Everything" / dll_name,
        Path(program_files_x86) / "Everything 1.5a" / dll_name,
        Path(program_files_x86) / "Everything" / dll_name,
    ]:
        if base_path is not None:
            yield base_path


def _find_everything3_dll_path() -> Path | None:
    for candidate in _iter_everything3_dll_candidates():
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


def _load_everything3_dll():
    global _everything3_dll, _everything3_dll_path

    if os.name != "nt":
        return None

    dll_path = _find_everything3_dll_path()
    if dll_path is None:
        return None

    resolved_path = os.fspath(dll_path)
    if _everything3_dll is not None and _everything3_dll_path == resolved_path:
        return _everything3_dll

    try:
        import ctypes

        dll = ctypes.WinDLL(resolved_path)
        dll.Everything3_ConnectW.argtypes = [ctypes.c_wchar_p]
        dll.Everything3_ConnectW.restype = ctypes.c_void_p
        dll.Everything3_DestroyClient.argtypes = [ctypes.c_void_p]
        dll.Everything3_DestroyClient.restype = ctypes.c_bool
        dll.Everything3_GetFolderSizeFromFilenameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        dll.Everything3_GetFolderSizeFromFilenameW.restype = ctypes.c_ulonglong
    except Exception:
        return None

    _everything3_dll = dll
    _everything3_dll_path = resolved_path
    return dll


def _iter_everything_instance_names() -> Iterator[str]:
    configured = [
        os.environ.get("CODEYUN_EVERYTHING_INSTANCE", ""),
        os.environ.get("EVERYTHING_INSTANCE", ""),
    ]
    yielded: set[str] = set()
    for name in configured:
        if name and name not in yielded:
            yielded.add(name)
            yield name

    for name in ("1.5a", ""):
        if name not in yielded:
            yielded.add(name)
            yield name


def _connect_everything3_client(dll):
    for instance_name in _iter_everything_instance_names():
        try:
            client = dll.Everything3_ConnectW(instance_name)
        except Exception:
            continue
        if client:
            return client
    return None


def _build_everything_directory_stats_by_name(
    *,
    target_path: Path,
    directory_items: list[dict],
    existing_stats_by_name: dict[str, dict[str, int | None]] | None = None,
) -> dict[str, dict[str, int | None]]:
    if os.name != "nt" or not directory_items:
        return {}
    enabled_value = os.environ.get("CODEYUN_ENABLE_EVERYTHING3_DIRECTORY_STATS")
    if enabled_value is not None and enabled_value.strip().lower() not in {
        "1",
        "true",
        "yes",
        "on",
    }:
        return {}

    dll = _load_everything3_dll()
    if dll is None:
        return {}

    pending_items = []
    for item in directory_items:
        name = str(item.get("name") or "")
        if not name:
            continue
        pending_items.append((name, Path(target_path) / name))

    if not pending_items:
        return {}

    client = _connect_everything3_client(dll)
    if not client:
        return {}

    stats_by_name: dict[str, dict[str, int | None]] = {}
    try:
        for name, directory_path in pending_items:
            try:
                size_value = int(dll.Everything3_GetFolderSizeFromFilenameW(client, os.fspath(directory_path)))
            except Exception:
                continue
            if size_value < 0 or size_value == _EVERYTHING3_UINT64_MAX:
                continue
            stats = _build_empty_directory_stats()
            stats["recursive_total_bytes"] = size_value
            stats_by_name[name] = stats
    finally:
        try:
            dll.Everything3_DestroyClient(client)
        except Exception:
            pass

    return stats_by_name


def _merge_directory_stats(
    primary_stats: dict[str, dict[str, int | None]],
    fallback_stats: dict[str, dict[str, int | None]],
    *,
    override_keys: set[str] | None = None,
) -> dict[str, dict[str, int | None]]:
    if not fallback_stats:
        return primary_stats

    normalized_override_keys = override_keys or set()
    merged_stats = {name: dict(stats) for name, stats in primary_stats.items()}
    for name, stats in fallback_stats.items():
        target_stats = merged_stats.setdefault(name, _build_empty_directory_stats())
        for key, value in stats.items():
            if value is None:
                continue
            if key in normalized_override_keys or target_stats.get(key) is None:
                target_stats[key] = value
    return merged_stats


DIRECTORY_SORT_FALLBACK_RULES = [DirectorySortRule(field="name", direction="asc", nulls="last")]


def _create_directory_sort_program() -> DirectorySortProgram:
    return DirectorySortProgram(rules=[DirectorySortRule(field="recursive_total_bytes", direction="desc", nulls="last")])


def _normalize_directory_sort_program(sort_program: DirectorySortProgram | None) -> list[DirectorySortRule]:
    base_program = sort_program if sort_program and sort_program.rules else _create_directory_sort_program()
    return [*base_program.rules, *DIRECTORY_SORT_FALLBACK_RULES]


def _get_directory_sort_value(item: dict, field: DirectorySortField) -> str | int | None:
    if field == "name":
        return str(item.get("name") or "").lower()
    if field == "modified_at":
        value = item.get("modified_at")
        return int(value) if isinstance(value, (int, float)) else None
    if field == "recursive_total_bytes":
        value = item.get("recursive_total_bytes")
        return int(value) if isinstance(value, (int, float)) else None
    if field == "recursive_file_count":
        value = item.get("recursive_file_count")
        return int(value) if isinstance(value, (int, float)) else None
    if field == "latest_descendant_modified_at":
        value = item.get("latest_descendant_modified_at")
        return int(value) if isinstance(value, (int, float)) else None
    if field == "max_weight":
        value = item.get("max_weight")
        return int(value) if isinstance(value, (int, float)) else None
    if field == "weighted_file_count":
        value = item.get("weighted_file_count")
        return int(value) if isinstance(value, (int, float)) else None
    return None


def _compare_directory_sort_rule(left: dict, right: dict, rule: DirectorySortRule) -> int:
    left_value = _get_directory_sort_value(left, rule.field)
    right_value = _get_directory_sort_value(right, rule.field)
    left_missing = left_value is None
    right_missing = right_value is None

    if left_missing or right_missing:
        if left_missing and right_missing:
            return 0
        if rule.nulls == "first":
            return -1 if left_missing else 1
        return 1 if left_missing else -1

    if isinstance(left_value, str) and isinstance(right_value, str):
        if left_value < right_value:
            result = -1
        elif left_value > right_value:
            result = 1
        else:
            result = 0
    else:
        left_number = int(left_value)
        right_number = int(right_value)
        result = (left_number > right_number) - (left_number < right_number)

    if result == 0:
        return 0
    return -result if rule.direction == "desc" else result


def _compare_directory_entries(left: dict, right: dict, rules: list[DirectorySortRule]) -> int:
    for rule in rules:
        result = _compare_directory_sort_rule(left, right, rule)
        if result != 0:
            return result
    left_name = str(left.get("name") or "").lower()
    right_name = str(right.get("name") or "").lower()
    if left_name < right_name:
        return -1
    if left_name > right_name:
        return 1
    return 0


def _sort_directory_entries(entries: list[dict], sort_program: DirectorySortProgram | None) -> None:
    normalized_rules = _normalize_directory_sort_program(sort_program)
    entries.sort(key=cmp_to_key(lambda left, right: _compare_directory_entries(left, right, normalized_rules)))


def _get_required_directory_stats_fields(sort_program: DirectorySortProgram | None) -> set[DirectorySortField]:
    return {
        rule.field
        for rule in _normalize_directory_sort_program(sort_program)
        if rule.field not in {"name", "modified_at"}
    }


def _list_system_root_entries() -> list[dict]:
    def build_entry(candidate: str, name: str) -> dict:
        disk_total_bytes: int | None = None
        disk_free_bytes: int | None = None
        disk_used_bytes: int | None = None
        try:
            usage = shutil.disk_usage(candidate)
            disk_total_bytes = int(usage.total)
            disk_free_bytes = int(usage.free)
            disk_used_bytes = int(usage.used)
        except (OSError, ValueError):
            pass

        direct_file_stats = _build_direct_file_stats(Path(candidate))
        return {
            "name": name,
            "path": candidate,
            "is_dir": True,
            "size": None,
            "modified_at": None,
            "direct_file_bytes": direct_file_stats.get("direct_file_bytes"),
            "direct_file_count": direct_file_stats.get("direct_file_count"),
            "recursive_total_bytes": disk_used_bytes,
            "recursive_file_count": None,
            "latest_descendant_modified_at": None,
            "disk_total_bytes": disk_total_bytes,
            "disk_free_bytes": disk_free_bytes,
            "disk_used_bytes": disk_used_bytes,
        }

    if os.name == "nt":
        candidates: list[str] = []
        try:
            import ctypes

            drive_mask = ctypes.windll.kernel32.GetLogicalDrives()
        except Exception:
            drive_mask = 0

        if drive_mask:
            for index in range(26):
                if drive_mask & (1 << index):
                    drive_letter = chr(ord("A") + index)
                    candidates.append(f"{drive_letter}:\\")
        else:
            for drive_letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
                candidate = f"{drive_letter}:\\"
                if Path(candidate).exists():
                    candidates.append(candidate)

        return [
            build_entry(candidate, candidate.rstrip("\\/"))
            for candidate in candidates
        ]

    return [
        build_entry("/", "/")
    ]


def list_directory_items(
    root_key: Optional[str] = None,
    rel_path: str = "",
    absolute_path: str = "",
    *,
    sort_program: DirectorySortProgram | None = None,
    recursive_stats_source: DirectoryRecursiveStatsSource = "indexed",
    session: Session | None = None,
) -> dict:
    """List one directory, with directories first and optional indexed statistics.

    ``session`` is borrowed for device-file metadata; this function never opens
    or commits it. Recursive traversal is opt-in through ``recursive_stats_source``
    when the sort program requests recursive totals. The provider owns the bounded
    statistics cache; HTTP, storage accounting and study-library callers share it.
    """
    if _normalize_input_path(absolute_path) == DEVICE_ROOT_SENTINEL:
        return {
            "root": None,
            "current_path": DEVICE_ROOT_SENTINEL,
            "absolute_path": DEVICE_ROOT_SENTINEL,
            "items": _list_system_root_entries(),
        }

    target_path, resolved = resolve_request_path(root_key, rel_path, absolute_path=absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if not target_path.is_dir():
        raise HTTPException(status_code=400, detail="Path is not a directory")

    base_path = target_path if resolved["is_absolute"] else resolve_root_path(resolved["root"])
    items = []
    try:
        with os.scandir(target_path) as entries:
            for entry in entries:
                items.append(_entry_payload(entry, base_path, use_absolute_path=resolved["is_absolute"]))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Permission denied") from exc

    directory_items = [item for item in items if item["is_dir"]]
    file_items = [item for item in items if not item["is_dir"]]
    required_stats_fields = _get_required_directory_stats_fields(sort_program)
    stats_by_name = _build_directory_stats_by_name(
        session,
        target_path=target_path,
        directory_items=directory_items,
        required_fields=required_stats_fields,
    )
    if "recursive_total_bytes" in required_stats_fields:
        everything_stats_by_name = _build_everything_directory_stats_by_name(
            target_path=target_path,
            directory_items=directory_items,
            existing_stats_by_name=stats_by_name,
        )
        stats_by_name = _merge_directory_stats(
            stats_by_name,
            everything_stats_by_name,
            override_keys={"recursive_total_bytes"},
        )
        should_scan_filesystem = (
            recursive_stats_source == "filesystem"
            or (recursive_stats_source == "auto" and not everything_stats_by_name)
        )
        if should_scan_filesystem:
            filesystem_stats_by_name = _build_filesystem_recursive_directory_stats_by_name(
                target_path=target_path,
                directory_items=directory_items,
            )
            stats_by_name = _merge_directory_stats(
                stats_by_name,
                filesystem_stats_by_name,
                override_keys={
                    "recursive_total_bytes",
                    "recursive_file_count",
                    "latest_descendant_modified_at",
                },
            )
    direct_stats_by_name = _build_direct_directory_stats_by_name(
        target_path=target_path,
        directory_items=directory_items,
        existing_stats_by_name=stats_by_name,
    )
    stats_by_name = _merge_directory_stats(stats_by_name, direct_stats_by_name)
    for item in directory_items:
        item.update(stats_by_name.get(str(item.get("name") or ""), _build_empty_directory_stats()))
    _sort_directory_entries(directory_items, sort_program)
    file_items.sort(key=lambda item: str(item.get("name") or "").lower())
    return {
        "root": resolved["root"],
        "current_path": resolved["path"],
        "absolute_path": resolved["absolute_path"],
        "items": [*directory_items, *file_items],
    }


