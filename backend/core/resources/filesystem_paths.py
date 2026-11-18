"""Shared filesystem roots and path-resolution policy.

Listing, media scan and file operations resolve identity through this provider.
It preserves existing absolute/scoped-path behavior; callers own authorization.
"""
from __future__ import annotations
import os
from pathlib import Path
from typing import Iterable, List, Optional
from fastapi import HTTPException
from backend.core.settings import ROOT_DIR, get_settings


DEVICE_ROOT_SENTINEL = "__device_root__"


def _normalize_rel_path(raw_path: str) -> str:
    normalized = (raw_path or "").strip().replace("\\", "/")
    normalized = normalized.lstrip("/")
    if normalized in {"", "."}:
        return ""
    return "/".join(part for part in normalized.split("/") if part not in {"", "."})


def _normalize_strict_relative_file_path(raw_path: str) -> str:
    normalized_input = (raw_path or "").strip()
    if not normalized_input:
        raise HTTPException(status_code=400, detail="Target relative path is required")
    if _is_absolute_input(normalized_input):
        raise HTTPException(status_code=400, detail="Target path must be relative")
    if normalized_input.endswith(("/", "\\")):
        raise HTTPException(status_code=400, detail="Target path must include a file name")

    normalized = _normalize_rel_path(normalized_input)
    if not normalized:
        raise HTTPException(status_code=400, detail="Target relative path is required")
    if any(part == ".." for part in normalized.split("/")):
        raise HTTPException(status_code=400, detail="Target path escapes the base directory")
    return normalized


def _normalize_input_path(raw_path: str) -> str:
    return (raw_path or "").strip()


def _is_absolute_input(raw_path: str) -> bool:
    normalized = _normalize_input_path(raw_path)
    if not normalized:
        return False
    if normalized.startswith(("~", "/", "\\")):
        return True
    drive, _ = os.path.splitdrive(normalized)
    return bool(drive)


def _resolve_absolute_path(raw_path: str) -> Path:
    candidate = Path(_normalize_input_path(raw_path)).expanduser()
    if not candidate.is_absolute():
        raise HTTPException(status_code=400, detail="absolute_path must be absolute")
    return candidate.resolve(strict=False)


def _ensure_within_root(root_path: Path, candidate: Path) -> Path:
    resolved_root = root_path.resolve()
    resolved_candidate = candidate.resolve(strict=False)
    if resolved_candidate != resolved_root and resolved_root not in resolved_candidate.parents:
        raise HTTPException(status_code=400, detail="Path escapes the allowed root")
    return resolved_candidate


def _iter_candidate_roots() -> Iterable[dict]:
    settings = get_settings()
    home_dir = Path.home()
    pictures_dir = home_dir / "Pictures"
    candidates = [
        {
            "key": "attachments",
            "label": "附件目录",
            "path": settings.attachments_dir,
            "preferred": True,
        },
        {
            "key": "data",
            "label": "数据目录",
            "path": settings.data_dir,
            "preferred": False,
        },
        {
            "key": "project",
            "label": "项目根目录",
            "path": ROOT_DIR,
            "preferred": False,
        },
        {
            "key": "home",
            "label": "用户目录",
            "path": home_dir,
            "preferred": False,
        },
        {
            "key": "pictures",
            "label": "图片目录",
            "path": pictures_dir,
            "preferred": False,
        },
    ]

    seen_paths = set()
    for item in candidates:
        path = item["path"]
        try:
            resolved = path.resolve(strict=False)
        except Exception:
            continue
        if resolved in seen_paths:
            continue
        if not resolved.exists():
            continue
        seen_paths.add(resolved)
        yield {
            "key": item["key"],
            "label": item["label"],
            "path": os.fspath(resolved),
            "preferred": item["preferred"],
            "writable": os.access(resolved, os.W_OK),
        }


def list_available_roots() -> List[dict]:
    return list(_iter_candidate_roots())


def resolve_root_path(root_key: str) -> Path:
    for root in list_available_roots():
        if root["key"] == root_key:
            return Path(root["path"])
    raise HTTPException(status_code=404, detail="Unknown filesystem root")


def resolve_scoped_path(root_key: str, rel_path: str) -> tuple[Path, str]:
    root_path = resolve_root_path(root_key)
    normalized_rel = _normalize_rel_path(rel_path)
    candidate = root_path / normalized_rel if normalized_rel else root_path
    return _ensure_within_root(root_path, candidate), normalized_rel


def resolve_request_path(
    root_key: Optional[str],
    rel_path: str = "",
    absolute_path: str = "",
) -> tuple[Path, dict]:
    normalized_absolute = _normalize_input_path(absolute_path)
    if not normalized_absolute and not root_key and _is_absolute_input(rel_path):
        normalized_absolute = _normalize_input_path(rel_path)

    if normalized_absolute:
        target_path = _resolve_absolute_path(normalized_absolute)
        absolute_string = os.fspath(target_path)
        return target_path, {
            "root": None,
            "path": absolute_string,
            "absolute_path": absolute_string,
            "is_absolute": True,
        }

    if not root_key:
        raise HTTPException(status_code=400, detail="Either root or absolute_path is required")

    target_path, normalized_rel = resolve_scoped_path(root_key, rel_path)
    return target_path, {
        "root": root_key,
        "path": normalized_rel,
        "absolute_path": "",
        "is_absolute": False,
    }


def _path_matches_scope_prefix(path: str, prefix: str) -> bool:
    normalized_path = (path or "").strip()
    normalized_prefix = (prefix or "").strip().rstrip("/\\")
    if not normalized_path or not normalized_prefix:
        return False
    if normalized_path == normalized_prefix:
        return True
    return normalized_path.startswith(normalized_prefix + "/") or normalized_path.startswith(normalized_prefix + "\\")


