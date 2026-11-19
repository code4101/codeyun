"""Media enumeration, metadata, ordering and bounded listing snapshots.

HTTP and Local Job workers share this implementation and request contracts.
This provider owns per-process snapshots, locks and visual-hash prewarm state;
it does not register routes or submit jobs merely by being imported.
Large Local Job results remain in the existing result store, not the queue.
"""
from __future__ import annotations
import hashlib
import json
import math
import mimetypes
import os
import shutil
import subprocess
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cmp_to_key
from pathlib import Path
from threading import RLock
from typing import Any, Callable, Iterable, Iterator, Optional
from uuid import uuid4
from fastapi import HTTPException
from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener
from sqlalchemy import and_, func, not_, or_
from sqlmodel import Session, select
from backend.core.devices.device import get_device_id
from backend.core.devices.files import get_device_file_public_id
from backend.core.services.launcher import run_quiet
from backend.core.jobs.local_runtime import get_local_job_run, serialize_local_job_run, submit_local_job
from backend.core.jobs.result_store import read_local_job_result_snapshot, write_local_job_result_snapshot
from backend.db import engine
from backend.models import DeviceFile
from backend.core.resources.filesystem_contracts import (
    DEFAULT_MEDIA_SCAN_LIMIT,
    GallerySortDirection,
    GallerySortField,
    GallerySortNulls,
    GallerySortProgram,
    GallerySortRule,
    MediaListRequest,
    MediaSortMode,
)
from backend.core.resources.filesystem_paths import (
    DEVICE_ROOT_SENTINEL,
    _normalize_input_path,
    _path_matches_scope_prefix,
    resolve_request_path,
    resolve_root_path,
)


# Worker imports need the same HEIC/HEIF decoding support as HTTP.
register_heif_opener()


IMAGE_EXTENSIONS = {
    ".avif",
    ".bmp",
    ".gif",
    ".heic",
    ".heif",
    ".jpeg",
    ".jpg",
    ".png",
    ".svg",
    ".tif",
    ".tiff",
    ".webp",
}


VIDEO_EXTENSIONS = {
    ".avi",
    ".m4v",
    ".mkv",
    ".mov",
    ".mp4",
    ".mpeg",
    ".mpg",
    ".ogv",
    ".webm",
}


PDF_EXTENSIONS = {
    ".pdf",
}


MEDIA_LISTING_SNAPSHOT_LIMIT = 32


MEDIA_LISTING_SNAPSHOT_TTL_SECONDS = 30 * 60


MAX_MEDIA_SCAN_LIMIT = 50000


DUPLICATE_CLUSTER_VISUAL_HASH_SIZE = 8


DUPLICATE_CLUSTER_VISUAL_THRESHOLD = 3


VISUAL_HASH_LOOKUP_CHUNK_SIZE = 500


VISUAL_HASH_PREWARM_BATCH_SIZE = 256


@dataclass(slots=True)
class MediaListingSnapshot:
    snapshot_id: str
    query_signature: str
    root: str | None
    path: str
    absolute_path: str
    sort_mode: str
    sort_program: dict
    entries: list[dict]
    total_bytes: int
    total_duration_ms: int
    visual_hash_status: dict | None
    created_at: float
    last_accessed_at: float


@dataclass(frozen=True, slots=True)
class VisualHashPrewarmCandidate:
    absolute_path: str
    last_known_path: str
    file_size: int | None
    modified_at_ms: int | None
    content_hash: str | None
    hash_algorithm: str
    media_kind: str | None
    mime_type: str | None


_media_listing_snapshots: OrderedDict[str, MediaListingSnapshot] = OrderedDict()


_media_listing_snapshot_lock = RLock()


_visual_hash_prewarm_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="device-visual-hash")


_visual_hash_prewarm_lock = RLock()


_visual_hash_prewarm_active_keys: set[str] = set()


GALLERY_SORT_FALLBACK_RULES = (
    GallerySortRule(field="relative_path", direction="asc", nulls="last"),
    GallerySortRule(field="name", direction="asc", nulls="last"),
)


def _compute_image_dhash(path: Path, *, hash_size: int = DUPLICATE_CLUSTER_VISUAL_HASH_SIZE) -> str | None:
    if not path.exists() or not path.is_file():
        return None
    try:
        with Image.open(path) as image_obj:
            image = ImageOps.exif_transpose(image_obj).convert("L")
            resampling = Image.Resampling.LANCZOS if hasattr(Image, "Resampling") else Image.LANCZOS
            image = image.resize((hash_size + 1, hash_size), resampling)
            pixels = list(image.get_flattened_data())
    except Exception:
        return None

    bits: list[int] = []
    row_width = hash_size + 1
    for row in range(hash_size):
        offset = row * row_width
        for col in range(hash_size):
            bits.append(1 if pixels[offset + col] > pixels[offset + col + 1] else 0)

    value = 0
    for bit in bits:
        value = (value << 1) | bit
    width = max(1, (hash_size * hash_size) // 4)
    return f"{value:0{width}x}"


def _parse_visual_hash_int(value: str | None) -> int | None:
    normalized = str(value or "").strip().lower()
    if not normalized:
        return None
    try:
        return int(normalized, 16)
    except Exception:
        return None


def _normalize_hash_algorithm(value: str | None, default: str) -> str:
    return (str(value or default).strip().lower() or default)


def _normalize_optional_hash(value: str | None) -> str | None:
    normalized = str(value or "").strip().lower()
    return normalized or None


def _make_content_hash_key(
    content_hash: str | None,
    hash_algorithm: str | None = "sha256",
) -> tuple[str, str] | None:
    normalized_content_hash = _normalize_optional_hash(content_hash)
    if not normalized_content_hash:
        return None
    return (_normalize_hash_algorithm(hash_algorithm, "sha256"), normalized_content_hash)


def _iter_list_chunks(values: list[str], size: int = VISUAL_HASH_LOOKUP_CHUNK_SIZE) -> Iterator[list[str]]:
    normalized_size = max(1, int(size or VISUAL_HASH_LOOKUP_CHUNK_SIZE))
    for start in range(0, len(values), normalized_size):
        yield values[start:start + normalized_size]


def _load_cached_device_records_by_path(
    session: Session | None,
    device_id: str,
    absolute_paths: list[str],
) -> dict[str, DeviceFile]:
    if session is None or not device_id or not absolute_paths:
        return {}

    deduplicated_paths = list(dict.fromkeys(path for path in absolute_paths if path))
    records: dict[str, DeviceFile] = {}
    for path_chunk in _iter_list_chunks(deduplicated_paths):
        for record in session.exec(
            select(DeviceFile).where(
                DeviceFile.device_id == device_id,
                DeviceFile.absolute_path.in_(path_chunk),
            )
        ).all():
            if record.absolute_path:
                records[record.absolute_path] = record
    return records


def _load_visual_hashes_by_content_hash(
    session: Session | None,
    device_id: str,
    hash_keys: set[tuple[str, str]],
) -> dict[tuple[str, str], tuple[str, str]]:
    if session is None or not device_id or not hash_keys:
        return {}

    requested_hashes = sorted({content_hash for _, content_hash in hash_keys if content_hash})
    visual_hashes: dict[tuple[str, str], tuple[str, str]] = {}
    for hash_chunk in _iter_list_chunks(requested_hashes):
        for record in session.exec(
            select(DeviceFile).where(
                DeviceFile.device_id == device_id,
                DeviceFile.content_hash.in_(hash_chunk),
                DeviceFile.visual_hash.is_not(None),
            )
        ).all():
            hash_key = _make_content_hash_key(record.content_hash, record.hash_algorithm)
            visual_hash = _normalize_optional_hash(record.visual_hash)
            if hash_key is None or hash_key not in hash_keys or not visual_hash or hash_key in visual_hashes:
                continue
            visual_hashes[hash_key] = (
                visual_hash,
                _normalize_hash_algorithm(record.visual_hash_algorithm, "dhash-8"),
            )
    return visual_hashes


def _resolve_pending_visual_hash_items(
    pending_items: list[dict],
    session: Session | None,
    device_id: str,
) -> tuple[int, int]:
    if not pending_items:
        return 0, 0

    requested_hash_keys = {
        hash_key
        for hash_key in (
            _make_content_hash_key(
                item.get("entry", {}).get("content_hash"),
                item.get("entry", {}).get("hash_algorithm"),
            )
            for item in pending_items
        )
        if hash_key is not None
    }
    available_visual_hashes = _load_visual_hashes_by_content_hash(session, device_id, requested_hash_keys)
    reused_content_hash_count = 0
    computed_count = 0

    for item in pending_items:
        entry = item.get("entry")
        file_path = item.get("file_path")
        if not isinstance(entry, dict):
            continue

        entry["hash_algorithm"] = _normalize_hash_algorithm(entry.get("hash_algorithm"), "sha256")
        entry["visual_hash_algorithm"] = _normalize_hash_algorithm(entry.get("visual_hash_algorithm"), "dhash-8")

        existing_visual_hash = _normalize_optional_hash(entry.get("visual_hash"))
        if existing_visual_hash:
            entry["visual_hash"] = existing_visual_hash
            hash_key = _make_content_hash_key(entry.get("content_hash"), entry.get("hash_algorithm"))
            if hash_key is not None:
                available_visual_hashes.setdefault(
                    hash_key,
                    (existing_visual_hash, entry["visual_hash_algorithm"]),
                )
            continue

        hash_key = _make_content_hash_key(entry.get("content_hash"), entry.get("hash_algorithm"))
        if hash_key is not None and hash_key in available_visual_hashes:
            cached_visual_hash, cached_visual_hash_algorithm = available_visual_hashes[hash_key]
            entry["visual_hash"] = cached_visual_hash
            entry["visual_hash_algorithm"] = cached_visual_hash_algorithm
            reused_content_hash_count += 1
            continue

        if not isinstance(file_path, Path):
            continue

        computed_visual_hash = _compute_image_dhash(file_path)
        if not computed_visual_hash:
            continue

        entry["visual_hash"] = computed_visual_hash
        entry["visual_hash_algorithm"] = "dhash-8"
        computed_count += 1
        if hash_key is not None:
            available_visual_hashes[hash_key] = (computed_visual_hash, "dhash-8")
    return reused_content_hash_count, computed_count


def _run_visual_hash_prewarm(
    prewarm_key: str,
    device_id: str,
    candidates: list[VisualHashPrewarmCandidate],
) -> None:
    try:
        from backend.core.devices.file_cover import (
            DeviceFileMetadataSnapshot,
            upsert_device_file_metadata_batch,
        )

        if not device_id or not candidates:
            return

        with Session(engine) as session:
            current_records = _load_cached_device_records_by_path(
                session,
                device_id,
                [candidate.absolute_path for candidate in candidates],
            )
            pending_items: list[dict] = []
            snapshot_specs: list[tuple[VisualHashPrewarmCandidate, dict, int | None, int | None, int | None, str | None, str | None]] = []

            for candidate in candidates:
                current_record = current_records.get(candidate.absolute_path)
                if current_record is not None:
                    if (
                        current_record.file_size != candidate.file_size
                        or current_record.modified_at_ms != candidate.modified_at_ms
                    ):
                        continue
                    if _normalize_optional_hash(current_record.visual_hash):
                        continue

                file_path = Path(candidate.absolute_path)
                if not file_path.exists() or not file_path.is_file():
                    continue

                entry = {
                    "content_hash": (
                        _normalize_optional_hash(current_record.content_hash)
                        if current_record is not None
                        else _normalize_optional_hash(candidate.content_hash)
                    ),
                    "hash_algorithm": (
                        _normalize_hash_algorithm(current_record.hash_algorithm, "sha256")
                        if current_record is not None
                        else _normalize_hash_algorithm(candidate.hash_algorithm, "sha256")
                    ),
                    "visual_hash": None,
                    "visual_hash_algorithm": "dhash-8",
                }
                pending_items.append({
                    "entry": entry,
                    "file_path": file_path,
                })
                snapshot_specs.append((
                    candidate,
                    entry,
                    current_record.duration_ms if current_record is not None else None,
                    current_record.width_px if current_record is not None else None,
                    current_record.height_px if current_record is not None else None,
                    candidate.media_kind or (current_record.media_kind if current_record is not None else None),
                    candidate.mime_type or (current_record.mime_type if current_record is not None else None),
                ))

            _resolve_pending_visual_hash_items(pending_items, session, device_id)

            snapshots = []
            for candidate, entry, duration_ms, width_px, height_px, media_kind, mime_type in snapshot_specs:
                visual_hash = _normalize_optional_hash(entry.get("visual_hash"))
                if not visual_hash:
                    continue
                snapshots.append(
                    DeviceFileMetadataSnapshot(
                        absolute_path=candidate.absolute_path,
                        last_known_path=candidate.last_known_path,
                        file_size=candidate.file_size,
                        modified_at_ms=candidate.modified_at_ms,
                        content_hash=_normalize_optional_hash(entry.get("content_hash")),
                        hash_algorithm=_normalize_hash_algorithm(entry.get("hash_algorithm"), "sha256"),
                        visual_hash=visual_hash,
                        visual_hash_algorithm=_normalize_hash_algorithm(entry.get("visual_hash_algorithm"), "dhash-8"),
                        duration_ms=duration_ms,
                        width_px=width_px,
                        height_px=height_px,
                        media_kind=media_kind,
                        mime_type=mime_type,
                    )
                )

            if snapshots:
                upsert_device_file_metadata_batch(session, device_id, snapshots)
    except Exception:
        return
    finally:
        with _visual_hash_prewarm_lock:
            _visual_hash_prewarm_active_keys.discard(prewarm_key)


def _schedule_visual_hash_prewarm(
    prewarm_key: str | None,
    device_id: str,
    candidates: list[VisualHashPrewarmCandidate],
) -> None:
    normalized_key = str(prewarm_key or "").strip()
    if not normalized_key or not device_id or not candidates:
        return

    batch = candidates[:VISUAL_HASH_PREWARM_BATCH_SIZE]
    if not batch:
        return

    with _visual_hash_prewarm_lock:
        if normalized_key in _visual_hash_prewarm_active_keys:
            return
        _visual_hash_prewarm_active_keys.add(normalized_key)

    try:
        _visual_hash_prewarm_executor.submit(_run_visual_hash_prewarm, normalized_key, device_id, batch)
    except Exception:
        with _visual_hash_prewarm_lock:
            _visual_hash_prewarm_active_keys.discard(normalized_key)


def _build_visual_hash_status(
    *,
    include_visual_hash: bool,
    total_image_count: int,
    indexed_count: int,
    computed_count: int = 0,
    reused_content_hash_count: int = 0,
    prewarm_scheduled_count: int = 0,
) -> dict:
    normalized_total = max(0, int(total_image_count or 0))
    normalized_indexed = min(normalized_total, max(0, int(indexed_count or 0)))
    normalized_computed = max(0, int(computed_count or 0))
    normalized_reused = max(0, int(reused_content_hash_count or 0))
    normalized_prewarm = max(0, int(prewarm_scheduled_count or 0))
    missing_count = max(0, normalized_total - normalized_indexed)
    return {
        "requested": bool(include_visual_hash),
        "total_image_count": normalized_total,
        "indexed_count": normalized_indexed,
        "missing_count": missing_count,
        "computed_count": normalized_computed,
        "reused_content_hash_count": normalized_reused,
        "prewarm_scheduled_count": normalized_prewarm,
        "complete": missing_count == 0,
    }


def _resolve_media_kind(path: Path) -> tuple[str, str | None] | None:
    suffix = path.suffix.lower()
    guessed_type, _ = mimetypes.guess_type(os.fspath(path))

    if suffix in IMAGE_EXTENSIONS or (guessed_type and guessed_type.startswith("image/")):
        return "image", guessed_type

    if suffix in VIDEO_EXTENSIONS or (guessed_type and guessed_type.startswith("video/")):
        return "video", guessed_type

    if suffix in PDF_EXTENSIONS or guessed_type == "application/pdf":
        return "pdf", guessed_type or "application/pdf"

    return None


def _normalize_positive_dimension(value: object) -> int | None:
    try:
        numeric = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return numeric if numeric > 0 else None


def _resolve_created_at_ms(stat_result: os.stat_result) -> int | None:
    raw_value = getattr(stat_result, "st_birthtime", None)
    if raw_value in {None, 0}:
        raw_value = getattr(stat_result, "st_ctime", None)

    try:
        created_at_seconds = float(raw_value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None

    if not math.isfinite(created_at_seconds) or created_at_seconds <= 0:
        return None
    return int(created_at_seconds * 1000)


def _probe_image_dimensions(path: Path) -> tuple[int | None, int | None]:
    try:
        with Image.open(path) as source_image:
            normalized_image = ImageOps.exif_transpose(source_image)
            width = _normalize_positive_dimension(normalized_image.width)
            height = _normalize_positive_dimension(normalized_image.height)
            return width, height
    except (OSError, UnidentifiedImageError):
        return None, None


def _probe_video_metadata(path: Path, ffprobe_bin: str) -> tuple[int | None, int | None, int | None]:
    try:
        result = run_quiet(
            [
                ffprobe_bin,
                "-v",
                "error",
                "-show_entries",
                "stream=width,height:format=duration",
                "-of",
                "json",
                os.fspath(path),
            ],
            capture_output=True,
            check=True,
            timeout=8,
            text=True,
        )
    except (OSError, subprocess.TimeoutExpired, subprocess.CalledProcessError):
        return None, None, None

    try:
        payload = json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        return None, None, None

    raw_duration = ((payload.get("format") or {}).get("duration"))
    duration_ms = None
    if raw_duration not in {None, ""}:
        try:
            duration_seconds = float(raw_duration)
        except (TypeError, ValueError):
            duration_seconds = math.nan
        if math.isfinite(duration_seconds) and duration_seconds >= 0:
            duration_ms = int(round(duration_seconds * 1000))

    width_px = None
    height_px = None
    for stream in payload.get("streams") or []:
        if not isinstance(stream, dict):
            continue
        width_px = _normalize_positive_dimension(stream.get("width"))
        height_px = _normalize_positive_dimension(stream.get("height"))
        if width_px and height_px:
            break

    return duration_ms, width_px, height_px


def _apply_media_metadata_fields(
    entry: dict,
    *,
    duration_ms: int | None = None,
    width_px: int | None = None,
    height_px: int | None = None,
    weight: int = 0,
    content_hash: str | None = None,
    hash_algorithm: str = "sha256",
    visual_hash: str | None = None,
    visual_hash_algorithm: str | None = None,
    include_visual_hash: bool = False,
    preserve_existing_optional: bool = False,
) -> None:
    fields = {
        "duration_ms": duration_ms,
        "width": width_px,
        "height": height_px,
        "aspect_ratio": (width_px / height_px) if width_px and height_px else None,
        "content_hash": content_hash,
        "hash_algorithm": hash_algorithm,
        "visual_hash": visual_hash if include_visual_hash else None,
        "visual_hash_algorithm": visual_hash_algorithm if include_visual_hash else None,
    }
    for key, value in fields.items():
        if preserve_existing_optional:
            entry.setdefault(key, value)
        else:
            entry[key] = value
    entry["weight"] = weight


def _attach_cached_media_metadata(
    entries: list[dict],
    session: Session | None = None,
    *,
    include_visual_hash: bool = False,
    prewarm_visual_hash_key: str | None = None,
) -> dict:
    if not entries:
        return _build_visual_hash_status(include_visual_hash=include_visual_hash, total_image_count=0, indexed_count=0)

    prewarm_requested = bool(not include_visual_hash and str(prewarm_visual_hash_key or "").strip())

    try:
        from backend.core.devices.device import get_device_id
        from backend.core.devices.file_cover import (
            DeviceFileMetadataSnapshot,
            upsert_device_file_metadata_batch,
        )
        from backend.models import DeviceFile
    except Exception:
        for entry in entries:
            entry.pop("_absolute_identity_path", None)
            entry.pop("_file_path", None)
        return _build_visual_hash_status(include_visual_hash=include_visual_hash, total_image_count=0, indexed_count=0)

    try:
        device_id = get_device_id()
    except Exception:
        device_id = ""

    absolute_paths = [
        str(entry["_absolute_identity_path"])
        for entry in entries
        if entry.get("_absolute_identity_path")
    ]
    cached_records = _load_cached_device_records_by_path(session, device_id, absolute_paths)

    ffprobe_bin = shutil.which("ffprobe")
    pending_visual_hash_items: list[dict] = []
    prewarm_candidates: list[VisualHashPrewarmCandidate] = []
    snapshot_refs: list[tuple[dict, str]] = []
    total_image_count = 0
    browse_indexed_count = 0
    for entry in entries:
        absolute_identity_path = str(entry.get("_absolute_identity_path", "") or "")
        file_path = entry.pop("_file_path", None)
        if file_path is None and absolute_identity_path:
            file_path = Path(absolute_identity_path)
        cached_record = cached_records.get(absolute_identity_path) if absolute_identity_path else None
        cached_public_id = get_device_file_public_id(cached_record) if cached_record is not None else None
        if cached_public_id is not None:
            entry["id"] = cached_public_id

        duration_ms = None
        width_px = None
        height_px = None
        content_hash = None
        hash_algorithm = "sha256"
        visual_hash = None
        visual_hash_algorithm = "dhash-8"
        matches_cached_file = (
            cached_record is not None
            and cached_record.file_size == entry.get("size")
            and cached_record.modified_at_ms == entry.get("modified_at")
        )
        cached_visual_hash = (
            _normalize_optional_hash(cached_record.visual_hash)
            if matches_cached_file and cached_record is not None
            else None
        )

        if entry.get("kind") == "image":
            total_image_count += 1
            if matches_cached_file and cached_record:
                width_px = cached_record.width_px
                height_px = cached_record.height_px
                content_hash = cached_record.content_hash
                hash_algorithm = cached_record.hash_algorithm or hash_algorithm
                if include_visual_hash:
                    visual_hash = cached_visual_hash
                    visual_hash_algorithm = cached_record.visual_hash_algorithm or visual_hash_algorithm
                elif cached_visual_hash:
                    browse_indexed_count += 1
            if (width_px is None or height_px is None) and isinstance(file_path, Path):
                probed_width, probed_height = _probe_image_dimensions(file_path)
                width_px = probed_width if probed_width is not None else width_px
                height_px = probed_height if probed_height is not None else height_px

        if entry.get("kind") == "video":
            if matches_cached_file and cached_record:
                duration_ms = cached_record.duration_ms
                width_px = cached_record.width_px
                height_px = cached_record.height_px
                content_hash = cached_record.content_hash
                hash_algorithm = cached_record.hash_algorithm or hash_algorithm

            if ffprobe_bin and isinstance(file_path, Path) and (
                duration_ms is None or width_px is None or height_px is None
            ):
                probed_duration_ms, probed_width, probed_height = _probe_video_metadata(file_path, ffprobe_bin)
                duration_ms = probed_duration_ms if probed_duration_ms is not None else duration_ms
                width_px = probed_width if probed_width is not None else width_px
                height_px = probed_height if probed_height is not None else height_px

        _apply_media_metadata_fields(
            entry,
            duration_ms=duration_ms,
            width_px=width_px,
            height_px=height_px,
            weight=cached_record.weight if cached_record else 0,
            content_hash=content_hash,
            hash_algorithm=hash_algorithm,
            visual_hash=visual_hash,
            visual_hash_algorithm=visual_hash_algorithm,
            include_visual_hash=include_visual_hash,
        )
        if (
            entry.get("kind") == "image"
            and include_visual_hash
            and entry["visual_hash"] is None
            and isinstance(file_path, Path)
        ):
            pending_visual_hash_items.append({
                "entry": entry,
                "file_path": file_path,
            })
        if (
            entry.get("kind") == "image"
            and not include_visual_hash
            and isinstance(file_path, Path)
            and absolute_identity_path
        ):
            if not cached_visual_hash:
                prewarm_candidates.append(
                    VisualHashPrewarmCandidate(
                        absolute_path=absolute_identity_path,
                        last_known_path=absolute_identity_path,
                        file_size=entry.get("size"),
                        modified_at_ms=entry.get("modified_at"),
                        content_hash=_normalize_optional_hash(content_hash),
                        hash_algorithm=_normalize_hash_algorithm(hash_algorithm, "sha256"),
                        media_kind=entry.get("kind"),
                        mime_type=entry.get("mime_type"),
                    )
                )
        if device_id and absolute_identity_path:
            snapshot_refs.append((entry, absolute_identity_path))

    reused_content_hash_count = 0
    computed_count = 0
    if include_visual_hash and pending_visual_hash_items:
        reused_content_hash_count, computed_count = _resolve_pending_visual_hash_items(
            pending_visual_hash_items,
            session,
            device_id,
        )

    indexed_count = (
        sum(
            1
            for entry in entries
            if entry.get("kind") == "image"
            and _normalize_optional_hash(entry.get("visual_hash"))
        )
        if include_visual_hash
        else browse_indexed_count
    )

    if session is not None and device_id and snapshot_refs:
        try:
            snapshots = [
                DeviceFileMetadataSnapshot(
                    absolute_path=absolute_identity_path,
                    last_known_path=absolute_identity_path,
                    file_size=entry.get("size"),
                    modified_at_ms=entry.get("modified_at"),
                    content_hash=_normalize_optional_hash(entry.get("content_hash")),
                    hash_algorithm=_normalize_hash_algorithm(entry.get("hash_algorithm"), "sha256"),
                    visual_hash=_normalize_optional_hash(entry.get("visual_hash")) if include_visual_hash else None,
                    visual_hash_algorithm=_normalize_hash_algorithm(entry.get("visual_hash_algorithm"), "dhash-8"),
                    duration_ms=entry.get("duration_ms"),
                    width_px=entry.get("width"),
                    height_px=entry.get("height"),
                    media_kind=entry.get("kind"),
                    mime_type=entry.get("mime_type"),
                )
                for entry, absolute_identity_path in snapshot_refs
            ]
            updated_records = upsert_device_file_metadata_batch(session, device_id, snapshots)
        except Exception:
            pass
        else:
            updated_by_path = {
                record.absolute_path: record
                for record in updated_records
                if record.absolute_path
            }
            for entry, absolute_identity_path in snapshot_refs:
                record = updated_by_path.get(absolute_identity_path)
                public_id = get_device_file_public_id(record) if record is not None else None
                if public_id is not None:
                    entry["id"] = public_id
            if prewarm_requested and prewarm_candidates:
                _schedule_visual_hash_prewarm(prewarm_visual_hash_key, device_id, prewarm_candidates)
    return _build_visual_hash_status(
        include_visual_hash=include_visual_hash,
        total_image_count=total_image_count,
        indexed_count=indexed_count,
        computed_count=computed_count,
        reused_content_hash_count=reused_content_hash_count,
        prewarm_scheduled_count=(
            min(len(prewarm_candidates), VISUAL_HASH_PREWARM_BATCH_SIZE)
            if (prewarm_requested and prewarm_candidates)
            else 0
        ),
    )


def _media_sort_rules_need_full_metadata(rules: list[GallerySortRule]) -> bool:
    full_metadata_fields = {
        "duplicate_cluster",
        "duration",
        "width",
        "height",
        "resolution_area",
    }
    return any(rule.field in full_metadata_fields for rule in rules)


def _attach_lightweight_cached_media_metadata(
    entries: list[dict],
    session: Session | None = None,
) -> dict:
    if not entries:
        return _build_visual_hash_status(include_visual_hash=False, total_image_count=0, indexed_count=0)

    try:
        from backend.core.devices.device import get_device_id
    except Exception:
        return _build_visual_hash_status(
            include_visual_hash=False,
            total_image_count=sum(1 for entry in entries if entry.get("kind") == "image"),
            indexed_count=0,
        )

    try:
        device_id = get_device_id()
    except Exception:
        device_id = ""

    absolute_paths = [
        str(entry["_absolute_identity_path"])
        for entry in entries
        if entry.get("_absolute_identity_path")
    ]
    cached_records = _load_cached_device_records_by_path(session, device_id, absolute_paths)
    total_image_count = 0
    indexed_count = 0
    for entry in entries:
        absolute_identity_path = str(entry.get("_absolute_identity_path", "") or "")
        cached_record = cached_records.get(absolute_identity_path) if absolute_identity_path else None
        matches_cached_file = (
            cached_record is not None
            and cached_record.file_size == entry.get("size")
            and cached_record.modified_at_ms == entry.get("modified_at")
        )
        cached_public_id = get_device_file_public_id(cached_record) if cached_record is not None else None
        if cached_public_id is not None:
            entry["id"] = cached_public_id

        if entry.get("kind") == "image":
            total_image_count += 1
            if matches_cached_file and _normalize_optional_hash(cached_record.visual_hash):
                indexed_count += 1

        if matches_cached_file and cached_record is not None:
            _apply_media_metadata_fields(
                entry,
                duration_ms=cached_record.duration_ms,
                width_px=cached_record.width_px,
                height_px=cached_record.height_px,
                weight=cached_record.weight,
                content_hash=_normalize_optional_hash(cached_record.content_hash),
                hash_algorithm=cached_record.hash_algorithm or "sha256",
            )
        else:
            _apply_media_metadata_fields(
                entry,
                weight=cached_record.weight if cached_record else 0,
                preserve_existing_optional=True,
            )

    return _build_visual_hash_status(
        include_visual_hash=False,
        total_image_count=total_image_count,
        indexed_count=indexed_count,
    )


def _create_media_sort_program_from_mode(sort_mode: MediaSortMode) -> GallerySortProgram:
    if sort_mode == "modified-desc":
        return GallerySortProgram(rules=[GallerySortRule(field="modified_at", direction="desc", nulls="last")])
    if sort_mode == "size-desc":
        return GallerySortProgram(rules=[GallerySortRule(field="size", direction="desc", nulls="last")])
    if sort_mode == "weight-desc":
        return GallerySortProgram(rules=[GallerySortRule(field="weight", direction="desc", nulls="last")])
    return GallerySortProgram(rules=[GallerySortRule(field="relative_path", direction="asc", nulls="last")])


def _normalize_media_sort_program(
    sort_mode: MediaSortMode,
    sort_program: GallerySortProgram | None,
) -> list[GallerySortRule]:
    base_program = sort_program if sort_program and sort_program.rules else _create_media_sort_program_from_mode(sort_mode)
    return [*base_program.rules, *GALLERY_SORT_FALLBACK_RULES]


def _compute_media_random_order(seed: str, item: dict) -> int:
    basis = str(
        item.get("_absolute_identity_path")
        or item.get("absolute_path")
        or item.get("path")
        or item.get("id")
        or ""
    )
    digest = hashlib.blake2b(f"{seed}:{basis}".encode("utf-8", "ignore"), digest_size=8).digest()
    return int.from_bytes(digest, "big", signed=False)


def _populate_media_random_sort_values(entries: list[dict], rules: list[GallerySortRule]) -> None:
    if not any(rule.field == "random" for rule in rules):
        return

    seed = uuid4().hex
    for entry in entries:
        entry["_random_order"] = _compute_media_random_order(seed, entry)


def _media_sort_rules_use_duplicate_cluster(rules: list[GallerySortRule]) -> bool:
    return any(rule.field == "duplicate_cluster" for rule in rules)


def _get_media_duplicate_cluster_baseline_rules(rules: list[GallerySortRule]) -> list[GallerySortRule]:
    comparison_rules = [rule for rule in rules if rule.field != "duplicate_cluster"]
    if comparison_rules:
        return comparison_rules
    return list(GALLERY_SORT_FALLBACK_RULES)


def _populate_media_duplicate_cluster_values(entries: list[dict], rules: list[GallerySortRule]) -> None:
    duplicate_rule_active = _media_sort_rules_use_duplicate_cluster(rules)
    for entry in entries:
        entry.pop("duplicate_cluster_order", None)
        entry.pop("duplicate_cluster_distance", None)
        entry.pop("duplicate_cluster_member_order", None)
        entry.pop("duplicate_cluster_size", None)

    if not duplicate_rule_active or not entries:
        return

    comparison_rules = _get_media_duplicate_cluster_baseline_rules(rules)
    baseline_entries = sorted(
        entries,
        key=cmp_to_key(lambda left, right: _compare_media_entries(left, right, comparison_rules)),
    )

    cluster_visual_anchors: dict[int, int] = {}
    cluster_by_content_hash: dict[str, int] = {}
    cluster_members: list[list[tuple[dict, int, int]]] = []

    for baseline_rank, entry in enumerate(baseline_entries):
        normalized_content_hash = str(entry.get("content_hash") or "").strip().lower() or None
        visual_hash_int = _parse_visual_hash_int(str(entry.get("visual_hash") or "").strip().lower() or None)

        cluster_index = cluster_by_content_hash.get(normalized_content_hash) if normalized_content_hash else None
        cluster_distance = 0
        if cluster_index is None and visual_hash_int is not None:
            best_cluster_index = None
            best_distance = None
            for candidate_cluster_index, anchor_hash_int in cluster_visual_anchors.items():
                distance = (visual_hash_int ^ anchor_hash_int).bit_count()
                if distance > DUPLICATE_CLUSTER_VISUAL_THRESHOLD:
                    continue
                if (
                    best_distance is None
                    or distance < best_distance
                    or (distance == best_distance and candidate_cluster_index < (best_cluster_index or 0))
                ):
                    best_cluster_index = candidate_cluster_index
                    best_distance = distance
            if best_cluster_index is not None:
                cluster_index = best_cluster_index
                cluster_distance = int(best_distance or 0)

        if cluster_index is None:
            cluster_index = len(cluster_members)
            cluster_members.append([])

        cluster_members[cluster_index].append((entry, cluster_distance, baseline_rank))

        if normalized_content_hash:
            cluster_by_content_hash.setdefault(normalized_content_hash, cluster_index)
        if visual_hash_int is not None and cluster_index not in cluster_visual_anchors:
            cluster_visual_anchors[cluster_index] = visual_hash_int

    for cluster_index, members in enumerate(cluster_members):
        ordered_members = sorted(
            members,
            key=lambda item: (
                int(item[1]),
                int(item[2]),
                str(item[0].get("id") or ""),
            ),
        )
        cluster_size = len(ordered_members)
        for member_order, (entry, distance, _) in enumerate(ordered_members):
            entry["duplicate_cluster_order"] = cluster_index
            entry["duplicate_cluster_distance"] = int(distance)
            entry["duplicate_cluster_member_order"] = member_order
            entry["duplicate_cluster_size"] = cluster_size


def _get_media_sort_value(item: dict, field: GallerySortField) -> str | int | None:
    if field == "random":
        random_order = item.get("_random_order")
        if isinstance(random_order, int):
            return random_order
        return _compute_media_random_order("stable-random", item)
    if field == "duplicate_cluster":
        cluster_order = item.get("duplicate_cluster_order")
        return int(cluster_order) if isinstance(cluster_order, (int, float)) else None
    if field == "weight":
        return int(item.get("weight") or 0)
    if field == "modified_at":
        return int(item.get("modified_at") or 0)
    if field == "size":
        return int(item.get("size") or 0)
    if field == "duration":
        duration_ms = item.get("duration_ms")
        return int(duration_ms) if isinstance(duration_ms, (int, float)) else None
    if field == "relative_path":
        return str(item.get("relative_path") or "").lower()
    if field == "name":
        return str(item.get("name") or "").lower()
    if field == "folder_path":
        return str(item.get("folder_path") or "").lower()
    if field == "kind":
        return str(item.get("kind") or "image").lower()
    if field == "width":
        width = item.get("width")
        return int(width) if isinstance(width, (int, float)) else None
    if field == "height":
        height = item.get("height")
        return int(height) if isinstance(height, (int, float)) else None
    if field == "resolution_area":
        width = item.get("width")
        height = item.get("height")
        if isinstance(width, (int, float)) and isinstance(height, (int, float)):
            return int(width) * int(height)
        return None
    return None


def _compare_media_sort_values(
    left_value: str | int | None,
    right_value: str | int | None,
    *,
    direction: GallerySortDirection,
    nulls: GallerySortNulls,
) -> int:
    left_missing = left_value is None
    right_missing = right_value is None
    if left_missing or right_missing:
        if left_missing and right_missing:
            return 0
        if nulls == "first":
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
    return -result if direction == "desc" else result


def _compare_duplicate_cluster_rule(left: dict, right: dict, rule: GallerySortRule) -> int:
    result = _compare_media_sort_values(
        _get_media_sort_value(left, "duplicate_cluster"),
        _get_media_sort_value(right, "duplicate_cluster"),
        direction=rule.direction,
        nulls=rule.nulls,
    )
    if result != 0:
        return result
    result = _compare_media_sort_values(
        int(left.get("duplicate_cluster_distance")) if isinstance(left.get("duplicate_cluster_distance"), (int, float)) else None,
        int(right.get("duplicate_cluster_distance")) if isinstance(right.get("duplicate_cluster_distance"), (int, float)) else None,
        direction="asc",
        nulls="last",
    )
    if result != 0:
        return result
    return _compare_media_sort_values(
        int(left.get("duplicate_cluster_member_order")) if isinstance(left.get("duplicate_cluster_member_order"), (int, float)) else None,
        int(right.get("duplicate_cluster_member_order")) if isinstance(right.get("duplicate_cluster_member_order"), (int, float)) else None,
        direction="asc",
        nulls="last",
    )


def _compare_media_sort_rule(left: dict, right: dict, rule: GallerySortRule) -> int:
    if rule.field == "duplicate_cluster":
        return _compare_duplicate_cluster_rule(left, right, rule)
    left_value = _get_media_sort_value(left, rule.field)
    right_value = _get_media_sort_value(right, rule.field)
    return _compare_media_sort_values(left_value, right_value, direction=rule.direction, nulls=rule.nulls)


def _compare_media_entries(left: dict, right: dict, rules: list[GallerySortRule]) -> int:
    for rule in rules:
        result = _compare_media_sort_rule(left, right, rule)
        if result != 0:
            return result

    left_id = str(left.get("id") or "")
    right_id = str(right.get("id") or "")
    if left_id < right_id:
        return -1
    if left_id > right_id:
        return 1
    return 0


def _sort_media_entries_by_rules(entries: list[dict], rules: list[GallerySortRule]) -> None:
    entries.sort(key=cmp_to_key(lambda left, right: _compare_media_entries(left, right, rules)))


def _apply_duplicate_cluster_sort_to_entries(entries: list[dict], rules: list[GallerySortRule]) -> None:
    if not entries or not _media_sort_rules_use_duplicate_cluster(rules):
        return
    _populate_media_duplicate_cluster_values(entries, rules)
    _sort_media_entries_by_rules(entries, rules)


def _prepare_media_listing_snapshot_entries(
    entries: list[dict],
    sort_mode: MediaSortMode,
    sort_program: GallerySortProgram | None,
) -> list[GallerySortRule]:
    normalized_rules = _normalize_media_sort_program(sort_mode, sort_program)
    _populate_media_random_sort_values(entries, normalized_rules)
    snapshot_rules = (
        _get_media_duplicate_cluster_baseline_rules(normalized_rules)
        if _media_sort_rules_use_duplicate_cluster(normalized_rules)
        else normalized_rules
    )
    _sort_media_entries_by_rules(entries, snapshot_rules)
    return normalized_rules


def _serialize_media_entries(entries: list[dict]) -> list[dict]:
    return [
        {
            key: value
            for key, value in entry.items()
            if not (isinstance(key, str) and key.startswith("_"))
        }
        for entry in entries
    ]


def _estimate_masonry_item_height(item: dict, column_width: int) -> float:
    width_px = _normalize_positive_dimension(item.get("width"))
    height_px = _normalize_positive_dimension(item.get("height"))
    if width_px and height_px:
        return max(1.0, (column_width * height_px) / width_px)
    return float(max(1, column_width))


def _build_media_layout(
    entries: list[dict],
    *,
    layout_mode: str,
    layout_columns: int,
    layout_column_width: int,
    layout_gap: int,
    layout_column_heights: list[float],
) -> dict | None:
    if layout_mode != "masonry":
        return None

    column_count = max(1, min(int(layout_columns or 0), 12))
    column_width = max(48, int(layout_column_width or 0))
    gap = max(0, int(layout_gap or 0))
    initial_heights = [
        max(0.0, float(value))
        for value in layout_column_heights[:column_count]
        if isinstance(value, (int, float))
    ]
    while len(initial_heights) < column_count:
        initial_heights.append(0.0)

    columns = [[] for _ in range(column_count)]
    next_heights = initial_heights[:]
    for item in entries:
        target_column = min(range(column_count), key=lambda index: (next_heights[index], index))
        columns[target_column].append(str(item.get("id") or ""))
        if next_heights[target_column] > 0 and gap:
            next_heights[target_column] += gap
        next_heights[target_column] += _estimate_masonry_item_height(item, column_width)

    return {
        "mode": "masonry",
        "column_count": column_count,
        "column_width": column_width,
        "gap": gap,
        "columns": columns,
        "column_heights": next_heights,
    }


def _prune_media_listing_snapshots(now: float | None = None) -> None:
    current_time = now if now is not None else time.time()
    expired_ids = [
        snapshot_id
        for snapshot_id, snapshot in _media_listing_snapshots.items()
        if current_time - snapshot.last_accessed_at > MEDIA_LISTING_SNAPSHOT_TTL_SECONDS
    ]
    for snapshot_id in expired_ids:
        _media_listing_snapshots.pop(snapshot_id, None)

    while len(_media_listing_snapshots) > MEDIA_LISTING_SNAPSHOT_LIMIT:
        _media_listing_snapshots.popitem(last=False)


def _build_media_listing_query_signature(
    *,
    device_id: str,
    root: str | None,
    path: str,
    absolute_path: str,
    recursive: bool,
    scan_limit: int,
    allowed_kinds: set[str],
    normalized_rules: list[GallerySortRule],
    excluded_directory_names: set[str],
) -> str:
    payload = {
        "device_id": device_id,
        "root": root,
        "path": path,
        "absolute_path": absolute_path,
        "recursive": recursive,
        "scan_limit": scan_limit,
        "allowed_kinds": sorted(allowed_kinds),
        "sort_program": {"rules": [rule.model_dump() for rule in normalized_rules]},
        "excluded_directory_names": sorted(excluded_directory_names),
    }
    return json.dumps(payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True)


def _normalize_media_scan_limit(scan_limit: int) -> int:
    normalized_limit = int(scan_limit or DEFAULT_MEDIA_SCAN_LIMIT)
    if normalized_limit <= 0:
        return DEFAULT_MEDIA_SCAN_LIMIT
    return min(normalized_limit, MAX_MEDIA_SCAN_LIMIT)


def _iter_scanned_media_files(
    target_path: Path,
    *,
    recursive: bool,
    scan_limit: int,
    excluded_directory_names: set[str] | None = None,
) -> Iterator[Path]:
    normalized_scan_limit = _normalize_media_scan_limit(scan_limit)
    scanned_files = 0
    pending_dirs = [target_path]
    excluded_names = excluded_directory_names or set()

    while pending_dirs and scanned_files < normalized_scan_limit:
        current_dir = pending_dirs.pop()
        child_dirs: list[Path] = []
        try:
            with os.scandir(current_dir) as current_entries:
                for entry in current_entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if recursive and entry.name.lower() not in excluded_names:
                                child_dirs.append(Path(entry.path))
                            continue
                    except OSError:
                        continue

                    try:
                        if entry.is_file():
                            if scanned_files >= normalized_scan_limit:
                                break
                            scanned_files += 1
                            yield Path(entry.path)
                    except OSError:
                        continue
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="Permission denied") from exc

        if recursive and child_dirs and scanned_files < normalized_scan_limit:
            pending_dirs.extend(reversed(child_dirs))


def _get_media_listing_snapshot(snapshot_id: str, query_signature: str) -> MediaListingSnapshot | None:
    normalized_snapshot_id = (snapshot_id or "").strip()
    if not normalized_snapshot_id:
        return None

    with _media_listing_snapshot_lock:
        now = time.time()
        _prune_media_listing_snapshots(now)
        snapshot = _media_listing_snapshots.get(normalized_snapshot_id)
        if snapshot is None or snapshot.query_signature != query_signature:
            return None
        snapshot.last_accessed_at = now
        _media_listing_snapshots.move_to_end(normalized_snapshot_id)
        return snapshot


def _store_media_listing_snapshot(
    *,
    query_signature: str,
    root: str | None,
    path: str,
    absolute_path: str,
    sort_mode: str,
    sort_program: dict,
    entries: list[dict],
    total_bytes: int,
    total_duration_ms: int,
    visual_hash_status: dict | None,
) -> MediaListingSnapshot:
    now = time.time()
    snapshot = MediaListingSnapshot(
        snapshot_id=uuid4().hex,
        query_signature=query_signature,
        root=root,
        path=path,
        absolute_path=absolute_path,
        sort_mode=sort_mode,
        sort_program=sort_program,
        entries=entries,
        total_bytes=total_bytes,
        total_duration_ms=total_duration_ms,
        visual_hash_status=visual_hash_status,
        created_at=now,
        last_accessed_at=now,
    )
    with _media_listing_snapshot_lock:
        _prune_media_listing_snapshots(now)
        _media_listing_snapshots[snapshot.snapshot_id] = snapshot
        _media_listing_snapshots.move_to_end(snapshot.snapshot_id)
        _prune_media_listing_snapshots(now)
    return snapshot


def _slice_media_listing_entries(
    entries: list[dict],
    *,
    offset: int,
    limit: int,
) -> tuple[list[dict], int, int | None]:
    total_count = len(entries)
    normalized_offset = max(0, int(offset or 0))
    normalized_limit = max(0, int(limit or 0))
    if normalized_limit > 0:
        sliced_entries = entries[normalized_offset: normalized_offset + normalized_limit]
        next_offset = normalized_offset + normalized_limit if normalized_offset + normalized_limit < total_count else None
    else:
        sliced_entries = entries[normalized_offset:]
        next_offset = None
    return sliced_entries, total_count, next_offset


def _build_media_listing_response(
    *,
    root: str | None,
    path: str,
    absolute_path: str,
    sort_mode: str,
    sort_program: dict,
    snapshot_id: str,
    entries: list[dict],
    total_bytes: int,
    total_duration_ms: int,
    visual_hash_status: dict | None,
    normalized_rules: list[GallerySortRule],
    session: Session | None,
    offset: int,
    limit: int,
    response_key: str,
    layout_mode: str,
    layout_columns: int,
    layout_column_width: int,
    layout_gap: int,
    layout_column_heights: list[float],
    attach_response_metadata: bool = True,
) -> dict:
    sliced_entries, total_count, next_offset = _slice_media_listing_entries(entries, offset=offset, limit=limit)
    response_entries = list(sliced_entries)
    response_visual_hash_status = visual_hash_status
    if not attach_response_metadata:
        pass
    elif _media_sort_rules_use_duplicate_cluster(normalized_rules) and response_entries:
        response_visual_hash_status = _attach_cached_media_metadata(
            response_entries,
            session,
            include_visual_hash=True,
        )
        _apply_duplicate_cluster_sort_to_entries(response_entries, normalized_rules)
    elif response_entries:
        _attach_cached_media_metadata(
            response_entries,
            session,
            include_visual_hash=False,
        )
    normalized_offset = max(0, int(offset or 0))
    normalized_limit = max(0, int(limit or 0))
    has_more = next_offset is not None
    layout = _build_media_layout(
        response_entries,
        layout_mode=layout_mode,
        layout_columns=layout_columns,
        layout_column_width=layout_column_width,
        layout_gap=layout_gap,
        layout_column_heights=layout_column_heights,
    )
    return {
        "root": root,
        "path": path,
        "absolute_path": absolute_path,
        "sort_mode": sort_mode,
        "sort_program": sort_program,
        "snapshot_id": snapshot_id,
        "total_count": total_count,
        "total_bytes": total_bytes,
        "total_duration_ms": total_duration_ms,
        "visual_hash_status": response_visual_hash_status,
        "offset": normalized_offset,
        "limit": normalized_limit,
        "has_more": has_more,
        "next_offset": next_offset,
        "layout": layout,
        response_key: _serialize_media_entries(response_entries),
    }


def _build_supported_media_entry(
    file_path: Path,
    *,
    target_path: Path,
    root_path: Path | None,
    is_absolute_request: bool,
    allowed_kinds: set[str],
) -> dict | None:
    media_info = _resolve_media_kind(file_path)
    if not media_info:
        return None

    kind, mime_type = media_info
    if kind not in allowed_kinds:
        return None

    try:
        stat_result = file_path.stat()
    except OSError:
        return None

    try:
        display_relative = os.fspath(file_path.relative_to(target_path)).replace("\\", "/")
    except ValueError:
        return None
    folder_path = os.path.dirname(display_relative).replace("\\", "/")
    request_path = (
        os.fspath(file_path)
        if is_absolute_request or root_path is None
        else os.fspath(file_path.relative_to(root_path)).replace("\\", "/")
    )
    return {
        "id": f"{request_path}:{stat_result.st_size}:{stat_result.st_mtime_ns}",
        "name": file_path.name,
        "path": request_path,
        "absolute_path": os.fspath(file_path) if is_absolute_request else "",
        "relative_path": display_relative,
        "folder_path": "" if folder_path == "." else folder_path,
        "size": stat_result.st_size,
        "created_at": _resolve_created_at_ms(stat_result),
        "modified_at": int(stat_result.st_mtime * 1000),
        "kind": kind,
        "mime_type": mime_type,
        "_absolute_identity_path": os.fspath(file_path.resolve(strict=False)),
        "_file_path": file_path,
    }


def _build_database_media_order_clauses(normalized_rules: list[GallerySortRule]) -> list[Any] | None:
    field_columns = {
        "weight": DeviceFile.weight,
        "modified_at": DeviceFile.modified_at_ms,
        "size": DeviceFile.file_size,
        "relative_path": DeviceFile.absolute_path,
        "kind": DeviceFile.media_kind,
    }
    order_clauses: list[Any] = []
    for rule in normalized_rules:
        if rule.field == "name" and order_clauses:
            continue
        column = field_columns.get(rule.field)
        if column is None:
            return None
        order_clauses.append(column.desc() if rule.direction == "desc" else column.asc())
    order_clauses.append(DeviceFile.absolute_path.asc())
    return order_clauses


def _can_use_database_media_page(
    *,
    recursive: bool,
    explicit_sort_program: bool,
    normalized_rules: list[GallerySortRule],
) -> bool:
    if not recursive or not explicit_sort_program or _media_sort_rules_need_full_metadata(normalized_rules):
        return False
    if _media_sort_rules_use_duplicate_cluster(normalized_rules):
        return False
    if any(rule.field == "random" for rule in normalized_rules):
        return False
    return _build_database_media_order_clauses(normalized_rules) is not None


def _build_database_media_page(
    *,
    session: Session | None,
    device_id: str,
    target_path: Path,
    resolved: dict,
    root_path: Path | None,
    allowed_kinds: set[str],
    normalized_rules: list[GallerySortRule],
    sort_mode: str,
    offset: int,
    limit: int,
    response_key: str,
    layout_mode: str,
    layout_columns: int,
    layout_column_width: int,
    layout_gap: int,
    layout_column_heights: list[float],
    excluded_directory_names: set[str],
) -> dict | None:
    if session is None or not device_id:
        return None

    normalized_offset = max(0, int(offset or 0))
    normalized_limit = max(1, int(limit or 0) or 50)
    scope_prefix = os.fspath(target_path.resolve(strict=False)).strip().rstrip("/\\")
    if not scope_prefix:
        return None
    order_clauses = _build_database_media_order_clauses(normalized_rules)
    if order_clauses is None:
        return None

    base_filters = [
        DeviceFile.device_id == device_id,
        DeviceFile.absolute_path.is_not(None),
        DeviceFile.match_status == "matched",
        or_(
            DeviceFile.absolute_path == scope_prefix,
            DeviceFile.absolute_path.startswith(f"{scope_prefix}\\"),
            DeviceFile.absolute_path.startswith(f"{scope_prefix}/"),
        ),
        or_(
            DeviceFile.media_kind.in_(sorted(allowed_kinds)),
            and_(
                DeviceFile.media_kind.is_(None),
                or_(
                    *(
                        DeviceFile.mime_type.startswith(f"{kind}/")
                        for kind in sorted(allowed_kinds)
                    )
                ),
            ),
        ),
    ]
    for directory_name in excluded_directory_names:
        base_filters.append(
            not_(
                or_(
                    DeviceFile.absolute_path.contains(f"\\{directory_name}\\"),
                    DeviceFile.absolute_path.contains(f"/{directory_name}/"),
                )
            )
        )
    aggregate_row = session.exec(
        select(
            func.count(),
            func.coalesce(func.sum(DeviceFile.file_size), 0),
            func.coalesce(func.sum(DeviceFile.duration_ms), 0),
        ).where(*base_filters)
    ).one()
    total_count = int(aggregate_row[0] or 0)
    if total_count <= 0:
        return None
    total_bytes = int(aggregate_row[1] or 0)
    total_duration_ms = int(aggregate_row[2] or 0)
    # A database count is safe only when every matching row still resolves to a
    # real supported file. Validate the complete bounded result set; checking
    # only the rows near the requested page can miss stale rows later in the
    # ordering and recreate ghost pages.
    if total_count > MAX_MEDIA_SCAN_LIMIT:
        return None
    rows = session.exec(
        select(DeviceFile)
        .where(*base_filters)
        .order_by(*order_clauses)
        .limit(total_count)
    ).all()

    validated_entries: list[dict] = []
    for record in rows:
        absolute_path = str(record.absolute_path or "")
        if not absolute_path or not _path_matches_scope_prefix(absolute_path, scope_prefix):
            return None
        file_path = Path(absolute_path)
        entry = _build_supported_media_entry(
            file_path,
            target_path=target_path,
            root_path=root_path,
            is_absolute_request=bool(resolved["is_absolute"]),
            allowed_kinds=allowed_kinds,
        )
        if entry is None:
            return None
        validated_entries.append(entry)

    if len(validated_entries) != total_count:
        return None
    entries = validated_entries[normalized_offset : normalized_offset + normalized_limit]

    visual_hash_status = _attach_lightweight_cached_media_metadata(entries, session)
    sort_program_payload = {"rules": [rule.model_dump() for rule in normalized_rules]}
    return _build_media_listing_response(
        root=resolved["root"],
        path=resolved["path"],
        absolute_path=resolved["absolute_path"],
        sort_mode=sort_mode,
        sort_program=sort_program_payload,
        snapshot_id="",
        entries=entries,
        total_bytes=total_bytes,
        total_duration_ms=total_duration_ms,
        visual_hash_status=visual_hash_status,
        normalized_rules=normalized_rules,
        session=session,
        offset=0,
        limit=normalized_limit,
        response_key=response_key,
        layout_mode=layout_mode,
        layout_columns=layout_columns,
        layout_column_width=layout_column_width,
        layout_gap=layout_gap,
        layout_column_heights=layout_column_heights,
        attach_response_metadata=False,
    ) | {
        "total_count": total_count,
        "offset": normalized_offset,
        "has_more": normalized_offset + len(entries) < total_count,
        "next_offset": normalized_offset + len(entries) if normalized_offset + len(entries) < total_count else None,
    }


def _emit_media_listing_progress(
    progress_callback: Callable[[dict[str, Any]], None] | None,
    *,
    stage: str,
    message: str,
    current: int,
    total: int,
) -> None:
    if progress_callback is None:
        return
    progress_callback(
        {
            "stage": stage,
            "message": message,
            "progress_current": current,
            "progress_total": total,
        }
    )


def _list_supported_entries(
    root_key: Optional[str] = None,
    rel_path: str = "",
    absolute_path: str = "",
    *,
    recursive: bool = False,
    scan_limit: int = DEFAULT_MEDIA_SCAN_LIMIT,
    allowed_kinds: set[str],
    response_key: str,
    session: Session | None = None,
    sort_mode: MediaSortMode = "path",
    sort_program: GallerySortProgram | None = None,
    snapshot_id: str = "",
    offset: int = 0,
    limit: int = 0,
    layout_mode: str = "none",
    layout_columns: int = 0,
    layout_column_width: int = 0,
    layout_gap: int = 0,
    layout_column_heights: list[float] | None = None,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    excluded_directory_names: Iterable[str] | None = None,
) -> dict:
    normalized_rules = _normalize_media_sort_program(sort_mode, sort_program)
    include_visual_hash = _media_sort_rules_use_duplicate_cluster(normalized_rules)
    normalized_scan_limit = _normalize_media_scan_limit(scan_limit)
    excluded_names = {
        str(name or "").strip().lower()
        for name in (excluded_directory_names or [])
        if str(name or "").strip() and "/" not in str(name) and "\\" not in str(name)
    }
    if _normalize_input_path(absolute_path) == DEVICE_ROOT_SENTINEL:
        return {
            "root": None,
            "path": DEVICE_ROOT_SENTINEL,
            "absolute_path": DEVICE_ROOT_SENTINEL,
            "sort_mode": sort_mode,
            "sort_program": {"rules": [rule.model_dump() for rule in normalized_rules]},
            "total_count": 0,
            "total_bytes": 0,
            "total_duration_ms": 0,
            "visual_hash_status": _build_visual_hash_status(
                include_visual_hash=include_visual_hash,
                total_image_count=0,
                indexed_count=0,
            ),
            "offset": 0,
            "limit": max(0, int(limit or 0)),
            "has_more": False,
            "next_offset": None,
            "layout": None,
            response_key: [],
        }

    target_path, resolved = resolve_request_path(root_key, rel_path, absolute_path=absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if not target_path.is_dir():
        raise HTTPException(status_code=400, detail="Path is not a directory")

    try:
        device_id = get_device_id()
    except Exception:
        device_id = ""

    query_signature = _build_media_listing_query_signature(
        device_id=device_id,
        root=resolved["root"],
        path=resolved["path"],
        absolute_path=resolved["absolute_path"],
        recursive=recursive,
        scan_limit=normalized_scan_limit,
        allowed_kinds=allowed_kinds,
        normalized_rules=normalized_rules,
        excluded_directory_names=excluded_names,
    )
    cached_snapshot = _get_media_listing_snapshot(snapshot_id, query_signature)
    if cached_snapshot is not None:
        return _build_media_listing_response(
            root=cached_snapshot.root,
            path=cached_snapshot.path,
            absolute_path=cached_snapshot.absolute_path,
            sort_mode=cached_snapshot.sort_mode,
            sort_program=cached_snapshot.sort_program,
            snapshot_id=cached_snapshot.snapshot_id,
            entries=cached_snapshot.entries,
            total_bytes=cached_snapshot.total_bytes,
            total_duration_ms=cached_snapshot.total_duration_ms,
            visual_hash_status=cached_snapshot.visual_hash_status,
            normalized_rules=normalized_rules,
            session=session,
            offset=offset,
            limit=limit,
            response_key=response_key,
            layout_mode=layout_mode,
            layout_columns=layout_columns,
            layout_column_width=layout_column_width,
            layout_gap=layout_gap,
            layout_column_heights=layout_column_heights or [],
        )

    root_path = None if resolved["is_absolute"] else resolve_root_path(resolved["root"])
    if _can_use_database_media_page(
        recursive=recursive,
        explicit_sort_program=bool(sort_program and sort_program.rules),
        normalized_rules=normalized_rules,
    ):
        database_page = _build_database_media_page(
            session=session,
            device_id=device_id,
            target_path=target_path,
            resolved=resolved,
            root_path=root_path,
            allowed_kinds=allowed_kinds,
            normalized_rules=normalized_rules,
            sort_mode=sort_mode,
            offset=offset,
            limit=limit,
            response_key=response_key,
            layout_mode=layout_mode,
            layout_columns=layout_columns,
            layout_column_width=layout_column_width,
            layout_gap=layout_gap,
            layout_column_heights=layout_column_heights or [],
            excluded_directory_names=excluded_names,
        )
        if database_page is not None:
            return database_page

    entries = []
    _emit_media_listing_progress(
        progress_callback,
        stage="scanning",
        message="正在扫描媒体文件",
        current=0,
        total=normalized_scan_limit,
    )

    def _append_supported_file(file_path: Path) -> None:
        entry = _build_supported_media_entry(
            file_path,
            target_path=target_path,
            root_path=root_path,
            is_absolute_request=bool(resolved["is_absolute"]),
            allowed_kinds=allowed_kinds,
        )
        if entry is not None:
            entries.append(entry)

    scanned_count = 0
    for file_path in _iter_scanned_media_files(
        target_path,
        recursive=recursive,
        scan_limit=normalized_scan_limit,
        excluded_directory_names=excluded_names,
    ):
        scanned_count += 1
        _append_supported_file(file_path)
        if progress_callback is not None and (scanned_count == 1 or scanned_count % 100 == 0):
            _emit_media_listing_progress(
                progress_callback,
                stage="scanning",
                message=f"正在扫描媒体文件，已检查 {scanned_count} 个文件",
                current=scanned_count,
                total=normalized_scan_limit,
            )

    _emit_media_listing_progress(
        progress_callback,
        stage="indexing",
        message=f"正在整理 {len(entries)} 个媒体文件",
        current=scanned_count,
        total=normalized_scan_limit,
    )
    if _media_sort_rules_need_full_metadata(normalized_rules):
        visual_hash_status = _attach_cached_media_metadata(
            entries,
            session,
            include_visual_hash=False,
            prewarm_visual_hash_key=query_signature if include_visual_hash else None,
        )
    else:
        visual_hash_status = _attach_lightweight_cached_media_metadata(entries, session)
    normalized_rules = _prepare_media_listing_snapshot_entries(entries, sort_mode, sort_program)
    sort_program_payload = {"rules": [rule.model_dump() for rule in normalized_rules]}
    total_bytes = sum(int(entry.get("size") or 0) for entry in entries)
    total_duration_ms = sum(
        int(entry.get("duration_ms") or 0)
        for entry in entries
        if isinstance(entry.get("duration_ms"), (int, float))
    )
    snapshot = _store_media_listing_snapshot(
        query_signature=query_signature,
        root=resolved["root"],
        path=resolved["path"],
        absolute_path=resolved["absolute_path"],
        sort_mode=sort_mode,
        sort_program=sort_program_payload,
        entries=entries,
        total_bytes=total_bytes,
        total_duration_ms=total_duration_ms,
        visual_hash_status=visual_hash_status,
    )
    _emit_media_listing_progress(
        progress_callback,
        stage="responding",
        message=f"正在生成媒体列表，共 {len(entries)} 项",
        current=len(entries),
        total=len(entries),
    )
    return _build_media_listing_response(
        root=resolved["root"],
        path=resolved["path"],
        absolute_path=resolved["absolute_path"],
        sort_mode=sort_mode,
        sort_program=sort_program_payload,
        snapshot_id=snapshot.snapshot_id,
        entries=snapshot.entries,
        total_bytes=snapshot.total_bytes,
        total_duration_ms=snapshot.total_duration_ms,
        visual_hash_status=snapshot.visual_hash_status,
        normalized_rules=normalized_rules,
        session=session,
        offset=offset,
        limit=limit,
        response_key=response_key,
        layout_mode=layout_mode,
        layout_columns=layout_columns,
        layout_column_width=layout_column_width,
        layout_gap=layout_gap,
        layout_column_heights=layout_column_heights or [],
    )


def list_image_entries(
    root_key: Optional[str] = None,
    rel_path: str = "",
    absolute_path: str = "",
    *,
    session: Session | None = None,
) -> dict:
    return _list_supported_entries(
        root_key,
        rel_path,
        absolute_path,
        recursive=False,
        allowed_kinds={"image"},
        response_key="images",
        session=session,
    )


def list_media_entries(
    root_key: Optional[str] = None,
    rel_path: str = "",
    absolute_path: str = "",
    *,
    recursive: bool = False,
    scan_limit: int = DEFAULT_MEDIA_SCAN_LIMIT,
    session: Session | None = None,
    sort_mode: MediaSortMode = "path",
    sort_program: GallerySortProgram | None = None,
    snapshot_id: str = "",
    offset: int = 0,
    limit: int = 0,
    layout_mode: str = "none",
    layout_columns: int = 0,
    layout_column_width: int = 0,
    layout_gap: int = 0,
    layout_column_heights: list[float] | None = None,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    excluded_directory_names: Iterable[str] | None = None,
) -> dict:
    """List image/video/PDF entries using the shared scan and ordering policy.

    ``session`` belongs to the caller. Snapshot IDs reuse a bounded, per-process
    view for subsequent pages; they are not durable cross-process job results.
    Metadata indexing and optional visual-hash prewarming retain the supplied
    session's device-file semantics. This entry does not submit a Local Job.
    """
    return _list_supported_entries(
        root_key,
        rel_path,
        absolute_path,
        recursive=recursive,
        scan_limit=scan_limit,
        allowed_kinds={"image", "video", "pdf"},
        response_key="media",
        session=session,
        sort_mode=sort_mode,
        sort_program=sort_program,
        snapshot_id=snapshot_id,
        offset=offset,
        limit=limit,
        layout_mode=layout_mode,
        layout_columns=layout_columns,
        layout_column_width=layout_column_width,
        layout_gap=layout_gap,
        layout_column_heights=layout_column_heights,
        progress_callback=progress_callback,
        excluded_directory_names=excluded_directory_names,
    )


def _run_media_list_task(req: MediaListRequest, context) -> dict:
    def heartbeat(progress: dict[str, Any]) -> None:
        context.heartbeat(
            stage=str(progress.get("stage") or "running"),
            message=str(progress.get("message") or "运行中"),
            progress_current=progress.get("progress_current"),
            progress_total=progress.get("progress_total"),
        )

    with Session(engine) as task_session:
        return list_media_entries(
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
            progress_callback=heartbeat,
            excluded_directory_names=req.excluded_directory_names,
        )


def run_filesystem_media_list_local_job(context, payload: dict[str, Any]) -> dict[str, Any]:
    """Execute a scheduler-owned scan and persist its result outside the queue.

    The worker opens its own database session and reports progress through the
    provided context. Scheduling, retries and worker lifetime belong to Local Jobs;
    the returned result-snapshot ID addresses the existing durable result store.
    """
    request_payload = payload.get("request")
    if not isinstance(request_payload, dict):
        raise ValueError("媒体列表任务缺少请求参数。")
    result = _run_media_list_task(MediaListRequest.model_validate(request_payload), context)
    write_local_job_result_snapshot(context.run_id, result)
    return {
        "result_snapshot_id": context.run_id,
        "media_count": len(result.get("media") or []),
        "snapshot_id": result.get("snapshot_id"),
    }




def serialize_media_list_task(run) -> dict[str, Any]:
    """Project a Local Job using the legacy media-task status and result contract.

    Successful runs read the existing durable result store; other states keep the
    queue result. Queue state, timestamps and cancellation remain owned by Local Job."""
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


def submit_media_list_task(req: MediaListRequest):
    """Submit a serializable media listing request through the existing Local Job queue.

    The queue owns deduplication, resource arbitration and worker lifetime. This
    application preserves request metadata and never starts a second executor."""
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
    return serialize_media_list_task(local_run)


def get_media_list_task(task_id: str):
    """Read a filesystem media task, rejecting missing runs and other job types.

    This retains the legacy 404 contract and performs no scan or job submission."""
    run = get_local_job_run(task_id)
    if run is None or run.job_type != "filesystem.media-list":
        raise HTTPException(status_code=404, detail="Media list task not found")
    return serialize_media_list_task(run)

