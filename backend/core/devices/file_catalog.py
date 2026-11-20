"""Device file catalog application operations for HTTP and maintenance callers.

Scanning gathers file metadata and decides when hashing is needed. Synchronizing
snapshots, identity allocation, dangling/rebound matching and rating persistence
remain owned by devices.files and the caller's Session; no second cache, engine
or worker is created here. Path policy, media classification and hashing reuse
existing providers. Callers authorize devices and choose local versus remote IO.

These functions retain the original provider-owned commit boundaries and
HTTPException error contracts. Rating hooks run after the rating is committed;
optional hook failures roll back their session work without undoing that rating.
Scanning reads files and updates catalog records; it does not move/delete media.
"""
from __future__ import annotations

import mimetypes
import os
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, select

from backend.models import DeviceFile
from backend.core.devices.files import (
    DeviceFileSyncSnapshot, get_device_file_public_id,
    reconcile_device_file_batch, update_device_file_weight,
)
from backend.core.resources.filesystem_contracts import (
    DeviceFileScanRequest, DeviceFileSyncRequest, DeviceFileWeightUpdateRequest,
)
from backend.core.resources.filesystem_paths import (
    _path_matches_scope_prefix, resolve_request_path, resolve_root_path,
)
from backend.core.resources.filesystem_media import _resolve_media_kind
from backend.core.resources.filesystem_duplicates import _compute_file_sha256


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

    from backend.core.plugins.extensions import plugin_values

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
