"""Stable hosted-PDF file boundary shared by HTTP, OCR, merges and outline writes.

Validates content, resolves canonical/legacy locations and publishes content-addressed
files. Callers retain permission checks, database transactions, merge locks and
source deletion decisions. Importing this module starts no workers.
"""
from __future__ import annotations
import os
import re
import hashlib
import shutil
import uuid
from pathlib import Path
from fastapi import HTTPException
from sqlmodel import Session, select
from backend.models import User, PdfDocument
from backend.core.settings import get_settings
from backend.core.library.storage import library_owner_roots

def _hosted_pdf_root(user_id: int) -> Path:
    root = library_owner_roots(user_id)[0]
    root.mkdir(parents=True, exist_ok=True)
    return root


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def copy_pdf_to_hosted_storage(source_path: Path, current_user: User) -> tuple[str, int, str]:
    if not source_path.exists():
        raise HTTPException(status_code=404, detail="PDF 文件不存在")
    if not source_path.is_file():
        raise HTTPException(status_code=400, detail="PDF 来源不是文件")
    # Chunked uploads are intentionally stored as `.part` until completion.
    # Validate the actual file signature instead of requiring the temporary
    # server-side path to retain the user's `.pdf` suffix.
    try:
        with source_path.open("rb") as source:
            has_pdf_header = b"%PDF-" in source.read(1024)
    except OSError as exc:
        raise HTTPException(status_code=400, detail="无法读取 PDF 文件") from exc
    if not has_pdf_header:
        raise HTTPException(status_code=400, detail="只能导入 PDF 文件")

    resolved_source = source_path.resolve(strict=True)
    content_hash = _sha256_file(resolved_source)
    target_path = _hosted_pdf_root(current_user.id) / f"{content_hash}.pdf"
    if not target_path.exists():
        # Separate staging files allow concurrent identical imports to converge
        # without stealing each other's temporary path. Failed copies leave no residue.
        temp_path = target_path.with_name(f"{target_path.name}.{uuid.uuid4().hex}.tmp")
        try:
            shutil.copy2(os.fspath(resolved_source), os.fspath(temp_path))
            try:
                temp_path.replace(target_path)
            except OSError:
                # Windows can reject a simultaneous replacement. Accept only a
                # completely published identical file; other I/O failures propagate.
                if not target_path.is_file() or _sha256_file(target_path) != content_hash:
                    raise
        finally:
            temp_path.unlink(missing_ok=True)
    return os.fspath(target_path.resolve(strict=False)), target_path.stat().st_size, content_hash


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def resolve_hosted_pdf_path(document: PdfDocument) -> Path:
    """Resolve content-addressed storage against the current deployment root.

    Stored absolute paths are legacy location hints: moving the data directory
    must not break uploaded books. Never transplant arbitrary old path suffixes.
    """
    data_dir = get_settings().data_dir.resolve(strict=False)
    content_hash = str(document.content_hash or "")
    if re.fullmatch(r"[0-9a-f]{64}", content_hash) and document.hash_algorithm in (None, "", "sha256"):
        canonical_path = (
            data_dir / "pdf-documents" / f"user_{document.owner_user_id}" / f"{content_hash}.pdf"
        ).resolve(strict=False)
        if _is_relative_to(canonical_path, data_dir) and canonical_path.is_file():
            return canonical_path
    target_path = Path(document.source_absolute_path).expanduser().resolve(strict=False)
    if not _is_relative_to(target_path, data_dir):
        raise HTTPException(status_code=400, detail="PDF 托管路径不在数据目录内")
    return target_path


def find_hosted_pdf_document(session: Session, path: str | Path) -> PdfDocument | None:
    """Find the book behind a local PDF path without exposing content-addressed names.

    Hosted files use ``user_<owner>/<sha256>.pdf``. Older rows may still retain
    the absolute path, so that direct key is preferred before parsing the
    canonical layout. The caller remains responsible for permission checks.
    """
    resolved = Path(path).expanduser().resolve(strict=False)
    direct = session.exec(
        select(PdfDocument).where(PdfDocument.source_absolute_path == os.fspath(resolved))
    ).first()
    if direct is not None:
        return direct

    root = (get_settings().data_dir.resolve(strict=False) / "pdf-documents").resolve(strict=False)
    try:
        relative = resolved.relative_to(root)
    except ValueError:
        return None
    if len(relative.parts) != 2:
        return None
    owner_dir, filename = relative.parts
    owner_match = re.fullmatch(r"user_(\d+)", owner_dir)
    content_hash = filename[:-4] if filename.lower().endswith(".pdf") else ""
    if owner_match is None or not re.fullmatch(r"[0-9a-f]{64}", content_hash):
        return None
    return session.exec(
        select(PdfDocument)
        .where(PdfDocument.owner_user_id == int(owner_match.group(1)))
        .where(PdfDocument.content_hash == content_hash)
    ).first()

