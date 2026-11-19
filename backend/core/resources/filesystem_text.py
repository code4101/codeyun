"""Text-file application operations shared by filesystem and device adapters.

Path identity and scope checks belong to filesystem_paths; callers own access
control. No cache or background state is created. Writes retain the original
in-place overwrite semantics, with no transaction, revision check or rollback;
a later stat failure may report an error after contents have already changed.
HTTPException remains the legacy error contract. Encoding errors not caught by
the original implementation are deliberately left unchanged.
"""
from __future__ import annotations

import os
from typing import Optional
from fastapi import HTTPException
from backend.core.resources.filesystem_paths import resolve_request_path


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
