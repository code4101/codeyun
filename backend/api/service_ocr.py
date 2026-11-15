"""Reloadable public OCR HTTP adapter, independent of service administration.

Request decoding, temporary input cleanup and response mapping live here. Token
scope checks, OCR engines, batch execution and process ownership remain stable
shared providers; importing/replacing this adapter must never reset a runtime.
"""
from __future__ import annotations

import base64
import binascii
import os
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from backend.core.access.service_tokens import SERVICE_SCOPE_OCR_PREDICT, SERVICE_SCOPE_OCR_STATUS, require_service_scope
from backend.core.ocr.batch import OcrBatchRequest, predict_encoded_batch
from backend.core.ocr.preview import OcrPreviewError, OcrShapeType, run_paddle_ocr_preview, run_paddle_ocr_batch
from backend.core.runtime.ocr_service import get_ocr_service_status
from backend.core.settings import get_settings
from backend.core.temp_paths import codeyun_temp_root

router = APIRouter()


class OcrPredictRequest(BaseModel):
    image: str = Field(min_length=1)
    shape_type: OcrShapeType = "rectangle"
    options: dict[str, Any] = Field(default_factory=dict)


def _decode_request_image(value: str) -> bytes:
    payload = (value or "").strip()
    if "," in payload and payload.split(",", 1)[0].lower().startswith("data:"):
        payload = payload.split(",", 1)[1]
    try:
        image_bytes = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="image 必须是 base64 图片字符串") from exc

    max_bytes = get_settings().service_request_max_image_bytes
    if len(image_bytes) > max_bytes:
        raise HTTPException(status_code=413, detail=f"图片超过服务限制：{max_bytes} bytes")
    if not image_bytes:
        raise HTTPException(status_code=400, detail="image 不能为空")
    return image_bytes


def _predict_ocr_from_base64(req: OcrPredictRequest) -> dict[str, Any]:
    image_bytes = _decode_request_image(req.image)
    temp_path = ""
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".png", dir=codeyun_temp_root("ocr-request")) as temp_file:
            temp_file.write(image_bytes)
            temp_path = temp_file.name
        preview = run_paddle_ocr_preview(Path(temp_path), shape_type=req.shape_type, options=req.options)
    except OcrPreviewError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    finally:
        if temp_path:
            try:
                os.unlink(temp_path)
            except OSError:
                pass

    return {
        "ok": True,
        "engine": preview["engine"],
        "shape_type": preview["shape_type"],
        "shape_count": preview["shape_count"],
        "document": preview["document"],
    }


@router.post(
    "/predict",
    dependencies=[Depends(require_service_scope(SERVICE_SCOPE_OCR_PREDICT))],
)
def predict_ocr(req: OcrPredictRequest):
    return _predict_ocr_from_base64(req)


@router.get(
    "/status",
    dependencies=[Depends(require_service_scope(SERVICE_SCOPE_OCR_STATUS))],
)
def get_ocr_status():
    return {"ok": True, "service": get_ocr_service_status()}


@router.post("/predict-batch", dependencies=[Depends(require_service_scope(SERVICE_SCOPE_OCR_PREDICT))])
def predict_ocr_batch(req: OcrBatchRequest):
    return predict_encoded_batch(req, run_paddle_ocr_batch)
