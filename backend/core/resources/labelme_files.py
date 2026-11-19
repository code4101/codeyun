"""Paired image/Labelme annotation file operations shared by device and HTTP adapters.

Path policy, request DTO and supported image types retain their existing providers.
No cache, database, executor or background task is owned here. The existing operation
moves the image before writing/removing annotation JSON; it is not an atomic pair
transaction and does not roll back a moved image after a later JSON write failure.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import HTTPException

from backend.core.resources.filesystem_contracts import LabelmeRenameRequest
from backend.core.resources.filesystem_paths import (
    resolve_request_path, _normalize_strict_relative_file_path, _ensure_within_root,
)
from backend.core.resources.filesystem_media import IMAGE_EXTENSIONS


def _paths_equal(left: Path, right: Path) -> bool:
    return os.path.normcase(os.fspath(left.resolve(strict=False))) == os.path.normcase(os.fspath(right.resolve(strict=False)))


def rename_labelme_annotation_pair(req: LabelmeRenameRequest) -> dict:
    """Rename an image and its annotation, retaining conflict and partial-failure semantics.

    Callers own authorization. Relative targets are bounded by the resolved base;
    overwrite is explicit. Existing annotation fields survive except imagePath,
    which follows the target filename. HTTPException remains the compatibility
    error contract for direct and HTTP callers.
    """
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
