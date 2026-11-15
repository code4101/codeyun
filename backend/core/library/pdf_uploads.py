"""Persistent upload sessions with one host-owned lock across HTTP generations.

The lock serializes offset checks, completion and cancellation. Database/file
publication remains in the caller; a failed completion retains the resumable upload.
No background cleanup or worker is started: stale sessions are reaped on creation.
"""
from __future__ import annotations
import json, re, time, uuid, mimetypes, threading
from pathlib import Path
from typing import Any
from contextlib import contextmanager
from fastapi import HTTPException
from pydantic import BaseModel, Field
from backend.models import User
from backend.core.temp_paths import codeyun_temp_root
_lock = threading.RLock()

PDF_UPLOAD_MAX_BYTES = 1024 * 1024 * 1024


PDF_UPLOAD_CHUNK_BYTES = 512 * 1024


PDF_UPLOAD_SESSION_MAX_AGE_SECONDS = 24 * 60 * 60


class PdfUploadSessionCreateRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=512)
    size_bytes: int = Field(ge=1, le=PDF_UPLOAD_MAX_BYTES)


class PdfUploadSessionPayload(BaseModel):
    upload_id: str
    chunk_size: int = PDF_UPLOAD_CHUNK_BYTES
    received_bytes: int = 0


def _basename(path: str) -> str:
    value = str(path or "").strip()
    return re.split(r"[\\/]", value)[-1] or "未命名 PDF"


def _looks_like_pdf(path: str, mime_type: str | None = None) -> bool:
    normalized_mime = (mime_type or "").strip().lower()
    return normalized_mime == "application/pdf" or _basename(path).lower().endswith(".pdf")


def _pdf_upload_session_paths(upload_id: str) -> tuple[Path, Path]:
    if not re.fullmatch(r"[0-9a-f]{32}", upload_id):
        raise HTTPException(status_code=404, detail="上传任务不存在")
    session_root = codeyun_temp_root("pdf_upload_sessions")
    return session_root / f"{upload_id}.json", session_root / f"{upload_id}.part"


def _cleanup_stale_pdf_upload_sessions() -> None:
    session_root = codeyun_temp_root("pdf_upload_sessions")
    cutoff = time.time() - PDF_UPLOAD_SESSION_MAX_AGE_SECONDS
    for metadata_path in session_root.glob("*.json"):
        try:
            if metadata_path.stat().st_mtime >= cutoff:
                continue
            upload_id = metadata_path.stem
            metadata_path.unlink(missing_ok=True)
            (session_root / f"{upload_id}.part").unlink(missing_ok=True)
        except OSError:
            continue


def _load_pdf_upload_session(upload_id: str, current_user: User) -> tuple[dict[str, Any], Path, Path]:
    metadata_path, content_path = _pdf_upload_session_paths(upload_id)
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        raise HTTPException(status_code=404, detail="上传任务不存在") from None
    if metadata.get("user_id") != current_user.id:
        raise HTTPException(status_code=404, detail="上传任务不存在")
    return metadata, metadata_path, content_path


def _delete_pdf_upload_session(upload_id: str, current_user: User) -> None:
    _metadata, metadata_path, content_path = _load_pdf_upload_session(upload_id, current_user)
    metadata_path.unlink(missing_ok=True)
    content_path.unlink(missing_ok=True)


def create(payload: PdfUploadSessionCreateRequest, current_user: User):
    with _lock:
        filename = _basename(payload.filename)
        if not _looks_like_pdf(filename, "application/pdf"):
            raise HTTPException(status_code=400, detail="只能上传 PDF 文件")
        _cleanup_stale_pdf_upload_sessions()
        upload_id = uuid.uuid4().hex
        metadata_path, content_path = _pdf_upload_session_paths(upload_id)
        metadata_path.write_text(
            json.dumps(
                {
                    "user_id": current_user.id,
                    "filename": filename,
                    "size_bytes": payload.size_bytes,
                    "created_at": time.time(),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        content_path.touch(exist_ok=False)
        return PdfUploadSessionPayload(upload_id=upload_id)


def append(upload_id: str, chunk: bytes, offset: int, current_user: User):
    with _lock:
        metadata, _metadata_path, content_path = _load_pdf_upload_session(upload_id, current_user)
        if not chunk:
            raise HTTPException(status_code=400, detail="上传分片不能为空")
        if len(chunk) > PDF_UPLOAD_CHUNK_BYTES:
            raise HTTPException(status_code=413, detail="上传分片过大")
        received_bytes = content_path.stat().st_size
        if offset != received_bytes:
            raise HTTPException(
                status_code=409,
                detail={"message": "上传偏移不一致", "received_bytes": received_bytes},
            )
        expected_bytes = int(metadata["size_bytes"])
        if received_bytes + len(chunk) > expected_bytes:
            raise HTTPException(status_code=400, detail="上传内容超过声明大小")
        with content_path.open("ab") as output:
            output.write(chunk)
        return PdfUploadSessionPayload(
            upload_id=upload_id,
            received_bytes=received_bytes + len(chunk),
        )


def cancel(upload_id: str, current_user: User):
    with _lock:
        _delete_pdf_upload_session(upload_id, current_user)


@contextmanager
def completing(upload_id: str, current_user: User):
    """Hold session ownership until caller commits or fails; failure keeps input."""
    with _lock:
        state = _load_pdf_upload_session(upload_id, current_user)
        yield state
        state[1].unlink(missing_ok=True)
        state[2].unlink(missing_ok=True)


def check_access(upload_id: str, current_user: User) -> None:
    """Reject unavailable uploads before accepting the HTTP body."""
    with _lock:
        _load_pdf_upload_session(upload_id, current_user)
