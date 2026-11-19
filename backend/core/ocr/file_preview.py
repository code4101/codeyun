"""File OCR application shared by filesystem and device HTTP adapters.

Authorization and remote-device transport belong to adapters. OCR prediction,
model state and execution lifecycle remain in preview and runtime.ocr_service;
this module only resolves a file, delegates prediction and projects its result.
HTTPException is retained as the legacy error contract, not a new error model.
"""
from __future__ import annotations

import os
from typing import Any, Optional

from fastapi import HTTPException

from backend.core.ocr.preview import OcrPreviewError, OcrShapeType, run_paddle_ocr_preview
from backend.core.resources.filesystem_paths import resolve_request_path


def preview_file_ocr(
    root_key: Optional[str] = None,
    rel_path: str = "",
    *,
    absolute_path: str = "",
    shape_type: OcrShapeType = "polygon",
    options: dict[str, Any] | None = None,
) -> dict:
    """Preview OCR for a scoped file without writing annotations or owning a runtime.

    Path identity and bounds come from filesystem_paths. The existing OCR
    provider owns model instances, execution leases and service routing. Empty
    options retain the legacy no-options call; nonempty options pass through.
    The returned document is the provider's document, with resolved file identity
    added. Missing paths/directories keep 404/400 and OcrPreviewError keeps its
    legacy 503 detail; other provider errors propagate unchanged.
    """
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

