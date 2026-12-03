"""Stable PDF reading application: permission, metadata and reader projection.

Preserves the existing lazy metadata scan and legacy reference migration.
HTTP and reader identity resolution use this same interface. No API imports,
worker startup or mutable per-request state is owned by the adapter.
"""
from __future__ import annotations
from backend.core.library.pdf_storage import (
    _is_relative_to,
    resolve_hosted_pdf_path as _resolve_hosted_pdf_path,
)

import os
import re
import time
import hashlib
import uuid
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Literal
import requests
import pypdfium2 as pdfium
from fastapi import HTTPException
from PIL import Image
from pydantic import BaseModel, Field
from pypdf import PdfReader
from sqlmodel import Session, select
from backend.core.settings import get_settings
from backend.core.temp_paths import codeyun_temp_root
from backend.models import PdfBookshelfPlacement, PdfDocument, PdfUserState, User, UserDevice
from backend.core.library.storage import PDF_HOSTED_ENTRY_ID
from backend.core.library.resource_access import PdfResourceAccess, RESOURCE_ACCESS_ROLE_RANK, _normalize_resource_role, _pdf_document_ref_candidates, _pdf_resource_id, _require_pdf_numeric_id, resolve_pdf_resource_access as _resolve_pdf_resource_access

PDF_METADATA_SCHEMA_VERSION = 3


PDF_TITLE_NAMING_SCHEMA_VERSION = 2


class PdfUserStatePayload(BaseModel):
    current_page: int = 1
    zoom: str = "auto"
    sidebar_open: bool = True
    state_json: dict[str, Any] = Field(default_factory=dict)
    updated_at: float | None = None


class PdfDocumentMetadata(BaseModel):
    status: Literal["pending", "ready", "error"] = "pending"
    page_count: int | None = None
    page_width_points: float | None = None
    page_height_points: float | None = None
    cover_average_color: str | None = None
    unit: Literal["pt"] = "pt"
    scanned_at: float | None = None


class PdfBookshelfPlacementPayload(BaseModel):
    pdf_id: int = Field(ge=1)
    shelf_index: int = Field(ge=0, le=9999)
    position_index: int = Field(ge=0, le=999999)
    orientation: Literal["spine_vertical", "spine_horizontal", "cover_front"] = "spine_vertical"
    folder_id: str | None = None


class PdfBookAppearancePayload(BaseModel):
    cover_color_override: str | None = None


class PdfDocumentDetail(BaseModel):
    id: int
    title: str
    display_title: str
    display_author: str = ""
    start_date: str = ""
    display_subtitle: str = ""
    display_translator: str = ""
    display_edition: str = ""
    display_volume: str = ""
    imported_filename: str = ""
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    appearance: PdfBookAppearancePayload = Field(default_factory=PdfBookAppearancePayload)
    display_title_status: Literal["pending", "ready"] = "ready"
    owner_user_id: int | None = None
    source_device_id: str = ""
    source_absolute_path: str = ""
    mime_type: str
    size_bytes: int | None = None
    content_hash: str | None = None
    metadata: PdfDocumentMetadata = Field(default_factory=PdfDocumentMetadata)
    bookshelf_placement: PdfBookshelfPlacementPayload | None = None
    created_at: float
    updated_at: float
    access: PdfResourceAccess
    my_state: PdfUserStatePayload | None = None


def _resource_role_allows(role: str | None, required_role: Literal["viewer", "editor", "manager"]) -> bool:
    normalized_role = _normalize_resource_role(role)
    if normalized_role is None:
        return False
    return RESOURCE_ACCESS_ROLE_RANK[normalized_role] >= RESOURCE_ACCESS_ROLE_RANK[required_role]


def _require_resource_access(
    access: PdfResourceAccess,
    required_role: Literal["viewer", "editor", "manager"],
) -> None:
    if not _resource_role_allows(access.role, required_role):
        raise HTTPException(status_code=403, detail="没有该资源权限")


def _get_pdf_by_numeric_id_or_404(session: Session, pdf_id: int) -> PdfDocument:
    document = session.exec(
        select(PdfDocument).where(PdfDocument.numeric_id == pdf_id)
    ).first()
    if document is None:
        raise HTTPException(status_code=404, detail="PDF 不存在")
    return document


def _get_pdf_document_or_404(
    session: Session,
    current_user: User | None,
    pdf_id: int,
    *,
    required_role: Literal["viewer", "editor", "manager"] = "viewer",
) -> tuple[PdfDocument, PdfResourceAccess]:
    document = _get_pdf_by_numeric_id_or_404(session, pdf_id)
    access = _resolve_pdf_resource_access(session, document, current_user)
    _require_resource_access(access, required_role)
    return document, access


def _serialize_user_state(state: PdfUserState | None) -> PdfUserStatePayload | None:
    if state is None:
        return None
    return PdfUserStatePayload(
        current_page=max(int(state.current_page or 1), 1),
        zoom=state.zoom or "auto",
        sidebar_open=bool(state.sidebar_open),
        state_json=dict(state.state_json or {}),
        updated_at=state.updated_at,
    )


def _get_user_state(session: Session, document: PdfDocument, current_user: User | None) -> PdfUserState | None:
    if current_user is None:
        return None
    state = session.exec(
        select(PdfUserState)
        .where(PdfUserState.pdf_document_id.in_(_pdf_document_ref_candidates(document)))
        .where(PdfUserState.user_id == current_user.id)
    ).first()
    public_ref = _pdf_resource_id(document)
    if state is not None and state.pdf_document_id != public_ref:
        state.pdf_document_id = public_ref
        session.add(state)
        session.commit()
        session.refresh(state)
    return state


def _get_bookshelf_placement(
    session: Session,
    document: PdfDocument,
    current_user: User | None,
    *,
    placement_user_id: int | None = None,
) -> PdfBookshelfPlacement | None:
    resolved_user_id = placement_user_id if placement_user_id is not None else (current_user.id if current_user else None)
    if resolved_user_id is None:
        return None
    placement = session.exec(
        select(PdfBookshelfPlacement)
        .where(PdfBookshelfPlacement.pdf_document_id.in_(_pdf_document_ref_candidates(document)))
        .where(PdfBookshelfPlacement.user_id == resolved_user_id)
    ).first()
    public_ref = _pdf_resource_id(document)
    if placement is not None and placement.pdf_document_id != public_ref:
        placement.pdf_document_id = public_ref
        session.add(placement)
        session.commit()
        session.refresh(placement)
    return placement


def _serialize_pdf_detail(
    session: Session,
    document: PdfDocument,
    *,
    current_user: User | None,
    access: PdfResourceAccess,
    placement_user_id: int | None = None,
) -> PdfDocumentDetail:
    bookshelf_placement = _get_bookshelf_placement(
        session,
        document,
        current_user,
        placement_user_id=placement_user_id,
    )
    can_see_source = access.capabilities.can_manage_access
    metadata_json = dict(document.metadata_json or {})
    naming = dict(metadata_json.get("title_naming") or {})
    appearance = dict(metadata_json.get("library_appearance") or {})
    imported_filename = str(metadata_json.get("imported_filename") or document.title or "未命名 PDF")
    return PdfDocumentDetail(
        id=_require_pdf_numeric_id(document),
        title=document.title or "未命名 PDF",
        display_title=_pdf_display_title(document),
        display_author=_pdf_display_author(document),
        start_date=str(metadata_json.get("start_date") or ""),
        display_subtitle=str(naming.get("display_subtitle") or ""),
        display_translator=str(naming.get("display_translator") or ""),
        display_edition=str(naming.get("display_edition") or ""),
        display_volume=str(naming.get("display_volume") or ""),
        imported_filename=imported_filename,
        description=str(metadata_json.get("library_description") or ""),
        tags=[str(tag) for tag in (metadata_json.get("library_tags") or []) if str(tag).strip()],
        appearance=PdfBookAppearancePayload(
            cover_color_override=(str(appearance.get("cover_color_override") or "").strip() or None),
        ),
        display_title_status=_pdf_display_title_status(document),
        owner_user_id=document.owner_user_id,
        source_device_id=(document.source_device_id or "") if can_see_source else "",
        source_absolute_path=(document.source_absolute_path or "") if can_see_source else "",
        mime_type=document.mime_type or "application/pdf",
        size_bytes=document.size_bytes,
        content_hash=document.content_hash,
        metadata=_serialize_pdf_metadata(document),
        bookshelf_placement=PdfBookshelfPlacementPayload(
            pdf_id=_require_pdf_numeric_id(document),
            shelf_index=max(int(bookshelf_placement.shelf_index or 0), 0),
            position_index=max(int(bookshelf_placement.position_index or 0), 0),
            orientation=bookshelf_placement.orientation or "spine_vertical",
            folder_id=bookshelf_placement.folder_id,
        ) if bookshelf_placement is not None else None,
        created_at=document.created_at,
        updated_at=document.updated_at,
        access=access,
        my_state=_serialize_user_state(_get_user_state(session, document, current_user)),
    )




def _pdf_metadata_source_fingerprint(document: PdfDocument) -> str:
    content_hash = str(document.content_hash or "").strip()
    if content_hash:
        return f"{document.hash_algorithm or 'sha256'}:{content_hash}"
    return "|".join((
        str(document.source_device_id or ""),
        str(document.source_absolute_path or ""),
        str(document.size_bytes or ""),
    ))


def _pdf_title_source_fingerprint(document: PdfDocument) -> str:
    return hashlib.sha256(str(document.title or "").strip().encode("utf-8")).hexdigest()


def _strip_pdf_title_display_noise(value: Any) -> str:
    title = str(value or "")
    return re.sub(
        r"([（(])\s*原书\s*(?=(?:第\s*)?[0-9一二三四五六七八九十百千万]+\s*版)",
        r"\1",
        title,
    )


def _fallback_pdf_display_title(source_title: str) -> str:
    title = re.sub(r"\.pdf$", "", _strip_pdf_title_display_noise(source_title).strip(), flags=re.I)
    title = re.sub(r"^[\d_-]{6,}(?:\s+|(?=[\u4e00-\u9fff]))", "", title)
    noisy_group = re.compile(
        r"\s*[\(（\[【][^\)）\]】]*(?:z-?lib|1lib|下载|公众号|微信|电子书|扫描版|影印版|校对版|精校版)[^\)）\]】]*[\)）\]】]",
        re.I,
    )
    title = noisy_group.sub("", title)
    title = re.sub(r"\s*[-_—]+\s*(?:来自|下载自|整理自).*$", "", title, flags=re.I)
    title = re.sub(r"\s+", " ", title).strip(" ._-—")
    return title or "未命名"


def _pdf_display_title(document: PdfDocument) -> str:
    naming = dict((document.metadata_json or {}).get("title_naming") or {})
    if (
        int(naming.get("schema_version") or 0) == PDF_TITLE_NAMING_SCHEMA_VERSION
        and naming.get("source_fingerprint") == _pdf_title_source_fingerprint(document)
        and str(naming.get("display_title") or "").strip()
    ):
        if naming.get("source") == "manual":
            return _normalize_manual_pdf_display_title(naming["display_title"])
        # Older cached AI results may still contain a filename batch number.
        # Normalize on read so existing books benefit without another AI call.
        return _sanitize_pdf_display_title(naming["display_title"], document.title or "")
    return _fallback_pdf_display_title(document.title or "")


def _normalize_manual_pdf_display_title(value: Any) -> str:
    title = re.sub(r"\s+", " ", _strip_pdf_title_display_noise(value).strip())
    return title[:80].rstrip()


def _sanitize_pdf_display_author(value: Any) -> str:
    author = re.sub(r"\s+", " ", str(value or "").strip())
    author = re.sub(r"^(?:作者|著者|编者|主编)\s*[：:]\s*", "", author)
    if len(author) > 60:
        author = author[:60].rstrip(" ._-—")
    return author


def _pdf_display_author(document: PdfDocument) -> str:
    metadata = dict(document.metadata_json or {})
    naming = dict(metadata.get("title_naming") or {})
    if (
        int(naming.get("schema_version") or 0) == PDF_TITLE_NAMING_SCHEMA_VERSION
        and naming.get("source_fingerprint") == _pdf_title_source_fingerprint(document)
    ):
        named_author = _sanitize_pdf_display_author(naming.get("display_author"))
        if named_author or naming.get("source") == "manual":
            return named_author
    return _sanitize_pdf_display_author(metadata.get("pdf_author"))


_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _pdf_filename_identity(value: Any) -> str:
    """Compare title fragments while ignoring spacing and display brackets."""
    return re.sub(r"[\s()（）\[\]【】]", "", str(value or "")).casefold()


def pdf_export_filename(document: PdfDocument) -> str:
    """Return a human-readable PDF filename from the book's display metadata.

    Content-addressed storage names are transport details, not user-facing
    names. Keep title, volume, edition and author when they add information,
    and sanitize characters Windows/WeChat cannot carry in a filename.
    """
    metadata = dict(document.metadata_json or {})
    naming = dict(metadata.get("title_naming") or {})
    title = re.sub(r"\.pdf$", "", _pdf_display_title(document).strip(), flags=re.I)
    parts = [title] if title else []
    for key in ("display_volume", "display_edition"):
        value = re.sub(r"\s+", " ", str(naming.get(key) or "")).strip()
        value = re.sub(r"第\s*([0-9一二三四五六七八九十百千万]+)\s*版", r"第\1版", value)
        if value and _pdf_filename_identity(value) not in _pdf_filename_identity(" ".join(parts)):
            parts.append(value)
    stem = " ".join(parts)
    author = _pdf_display_author(document)
    if author and _pdf_filename_identity(author) not in _pdf_filename_identity(stem):
        stem = f"{stem} - {author}" if stem else author
    stem = _INVALID_FILENAME_CHARS.sub("_", stem)
    stem = re.sub(r"\s+", " ", stem).strip(" ._-—")[:180].rstrip(" ._-—")
    return f"{stem or '未命名'}.pdf"


def _pdf_display_title_status(document: PdfDocument) -> Literal["pending", "ready"]:
    naming = dict((document.metadata_json or {}).get("title_naming") or {})
    if (
        naming.get("source_fingerprint") == _pdf_title_source_fingerprint(document)
        and naming.get("status") == "pending"
    ):
        return "pending"
    return "ready"


def _sanitize_pdf_display_title(value: Any, source_title: str) -> str:
    raw_title = str(value or "").strip()
    title = _fallback_pdf_display_title(raw_title) if raw_title else _fallback_pdf_display_title(source_title)
    if len(title) > 80:
        title = title[:80].rstrip(" ._-—")
    return title or _fallback_pdf_display_title(source_title)


def _serialize_pdf_metadata(document: PdfDocument) -> PdfDocumentMetadata:
    metadata = dict(document.metadata_json or {})
    status = str(metadata.get("status") or "pending")
    if status not in {"pending", "ready", "error"}:
        status = "pending"
    return PdfDocumentMetadata(
        status=status,  # type: ignore[arg-type]
        page_count=int(metadata["page_count"]) if metadata.get("page_count") is not None else None,
        page_width_points=float(metadata["page_width_points"])
        if metadata.get("page_width_points") is not None else None,
        page_height_points=float(metadata["page_height_points"])
        if metadata.get("page_height_points") is not None else None,
        cover_average_color=str(metadata["cover_average_color"])
        if metadata.get("cover_average_color") else None,
        scanned_at=float(metadata["scanned_at"]) if metadata.get("scanned_at") is not None else None,
    )


def _pdf_metadata_needs_scan(document: PdfDocument) -> bool:
    metadata = dict(document.metadata_json or {})
    return not (
        int(metadata.get("schema_version") or 0) == PDF_METADATA_SCHEMA_VERSION
        and metadata.get("source_fingerprint") == _pdf_metadata_source_fingerprint(document)
        and metadata.get("status") in {"ready", "error"}
    )


@contextmanager
def _materialize_pdf_for_metadata(session: Session, document: PdfDocument) -> Iterator[Path]:
    if document.source_entry_id == PDF_HOSTED_ENTRY_ID:
        yield _resolve_hosted_pdf_path(document)
        return

    entry = session.get(UserDevice, document.source_entry_id)
    if entry is None:
        raise RuntimeError("PDF 来源设备入口不存在")
    if entry.mode == "local":
        yield Path(document.source_absolute_path).expanduser().resolve(strict=True)
        return
    if not entry.server_url:
        raise RuntimeError("PDF 来源设备入口没有地址")

    temp_path = codeyun_temp_root("pdf_metadata") / f"{_require_pdf_numeric_id(document)}-{uuid.uuid4().hex}.pdf"
    response = requests.get(
        f"{entry.server_url.rstrip('/')}/api/fs/content",
        params={"absolute_path": document.source_absolute_path},
        headers={"Authorization": f"Bearer {entry.token}", "X-Device-Token": entry.token},
        timeout=60,
        stream=True,
    )
    try:
        response.raise_for_status()
        with temp_path.open("wb") as output:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    output.write(chunk)
        yield temp_path
    finally:
        response.close()
        temp_path.unlink(missing_ok=True)


def _read_pdf_metadata(path: Path) -> dict[str, Any]:
    reader = PdfReader(os.fspath(path), strict=False)
    if reader.is_encrypted:
        decrypt_result = reader.decrypt("")
        if not decrypt_result:
            raise ValueError("PDF 已加密，无法读取页面尺寸")
    page_count = len(reader.pages)
    if page_count <= 0:
        raise ValueError("PDF 没有页面")

    page_sizes: Counter[tuple[float, float]] = Counter()
    for page in reader.pages:
        width = abs(float(page.mediabox.width))
        height = abs(float(page.mediabox.height))
        rotation = int(page.get("/Rotate", 0) or 0) % 360
        if rotation in {90, 270}:
            width, height = height, width
        if width > 0 and height > 0:
            page_sizes[(round(width, 2), round(height, 2))] += 1
    if not page_sizes:
        raise ValueError("PDF 页面尺寸无效")

    (page_width, page_height), _count = page_sizes.most_common(1)[0]
    pdf_author = _sanitize_pdf_display_author(getattr(reader.metadata, "author", ""))
    return {
        "page_count": page_count,
        "page_width_points": page_width,
        "page_height_points": page_height,
        "pdf_author": pdf_author,
    }


def _read_pdf_cover_average_color(path: Path) -> str:
    pdf = pdfium.PdfDocument(os.fspath(path))
    try:
        if len(pdf) <= 0:
            raise ValueError("PDF 没有封面页")
        page = pdf[0]
        try:
            page_width, page_height = page.get_size()
            scale = max(0.08, min(1.0, 96 / max(float(page_width), float(page_height), 1.0)))
            bitmap = page.render(scale=scale, rev_byteorder=True)
            try:
                image = bitmap.to_pil().convert("RGB")
                average = image.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
            finally:
                bitmap.close()
        finally:
            page.close()
    finally:
        pdf.close()
    red, green, blue = (int(channel) for channel in average)
    return f"#{red:02x}{green:02x}{blue:02x}"


def _ensure_pdf_metadata(session: Session, documents: list[PdfDocument]) -> None:
    changed_documents: list[PdfDocument] = []
    for document in documents:
        path_changed = False
        if document.source_entry_id == PDF_HOSTED_ENTRY_ID:
            try:
                hosted_path = _resolve_hosted_pdf_path(document)
            except HTTPException:
                pass  # Preserve metadata/listing even when the source is unavailable.
            else:
                if hosted_path.is_file() and document.source_absolute_path != os.fspath(hosted_path):
                    document.source_absolute_path = os.fspath(hosted_path)
                    path_changed = True
        if not _pdf_metadata_needs_scan(document):
            if path_changed:
                session.add(document)
                changed_documents.append(document)
            continue
        scanned_at = time.time()
        metadata: dict[str, Any] = {
            **dict(document.metadata_json or {}),
            "schema_version": PDF_METADATA_SCHEMA_VERSION,
            "source_fingerprint": _pdf_metadata_source_fingerprint(document),
            "scanned_at": scanned_at,
        }
        try:
            with _materialize_pdf_for_metadata(session, document) as pdf_path:
                metadata.update(_read_pdf_metadata(pdf_path))
                try:
                    metadata["cover_average_color"] = _read_pdf_cover_average_color(pdf_path)
                    metadata.pop("cover_color_error", None)
                except Exception as exc:
                    metadata["cover_average_color"] = None
                    metadata["cover_color_error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
            metadata["status"] = "ready"
        except Exception as exc:
            metadata["status"] = "error"
            metadata["error"] = f"{type(exc).__name__}: {str(exc)[:240]}"
        document.metadata_json = metadata
        session.add(document)
        changed_documents.append(document)

    if not changed_documents:
        return
    session.commit()
    for document in changed_documents:
        session.refresh(document)




def read_pdf_document(pdf_id: int, session: Session, current_user: User | None):
    """Read an authorized PDF, preserving metadata repair and projection semantics."""
    document, access = _get_pdf_document_or_404(session, current_user, pdf_id, required_role="viewer")
    _ensure_pdf_metadata(session, [document])
    return _serialize_pdf_detail(session, document, current_user=current_user, access=access)


def search_pdf_document(pdf_id: int, q: str, start: int, end: int | None, offset: int, session: Session, current_user: User | None):
    from backend.core.library.pdf_search import render_pdf_search
    return render_pdf_search(get_pdf_search_scope(pdf_id, q, start, end, offset, session, current_user))


def get_pdf_search_scope(pdf_id: int, q: str, start: int, end: int | None, offset: int, session: Session, current_user: User | None):
    from backend.core.library.pdf_search import read_pdf_search_scope
    from backend.core.library.pdf_ocr import pdf_visual_revision
    document, _ = _get_pdf_document_or_404(session, current_user, pdf_id)
    if document.source_entry_id != PDF_HOSTED_ENTRY_ID:
        raise HTTPException(422, "全书搜索暂支持已上传 PDF 的已识别文字")
    count = int(document.metadata_json.get("page_count") or 0)
    finish = min(end or count, count)
    if start > finish:
        raise HTTPException(422, "搜索页码范围无效")
    return read_pdf_search_scope(_resolve_hosted_pdf_path(document), pdf_visual_revision(document), q, start, finish, offset)


def get_pdf_outline(pdf_id: int, session: Session, current_user: User | None):
    from backend.core.library.pdf_outline import read_outline
    document, _ = _get_pdf_document_or_404(session, current_user, pdf_id)
    return read_outline(session, document)


def get_pdf_reading_pages(pdf_id: int, start: int, end: int, session: Session, current_user: User | None):
    from backend.core.library.pdf_ocr import read_cached_pdf_reading_pages, pdf_visual_revision
    if end < start or end - start >= 24:
        raise HTTPException(status_code=422, detail="每次最多读取24页")
    document, _ = _get_pdf_document_or_404(session, current_user, pdf_id)
    with _materialize_pdf_for_metadata(session, document) as path:
        return read_cached_pdf_reading_pages(path, pdf_visual_revision(document), start, end)


def get_pdf_document_text_stats(pdf_id: int, session: Session, current_user: User | None):
    from backend.core.library.pdf_ocr import get_pdf_ocr_text_stats, pdf_visual_revision
    document, _ = _get_pdf_document_or_404(session, current_user, pdf_id)
    with _materialize_pdf_for_metadata(session, document) as path:
        return get_pdf_ocr_text_stats(path, pdf_visual_revision(document))


def get_pdf_reading_manifest(pdf_id: int, session: Session, current_user: User | None) -> dict:
    """Resolve a reading source without opening/downloading the archive in the client."""
    from backend.core.library.pdf_segments import PdfSegmentPolicy
    from backend.core.library.pdf_ocr import pdf_visual_revision
    document, _ = _get_pdf_document_or_404(session, current_user, pdf_id)
    _ensure_pdf_metadata(session, [document])
    count = int(document.metadata_json.get("page_count") or 0)
    policy = PdfSegmentPolicy()
    size = int(document.size_bytes or 0)
    segmented = document.source_entry_id == PDF_HOSTED_ENTRY_ID and size >= policy.threshold_bytes and count > 1
    return {"mode": "segments" if segmented else "original", "page_count": count,
            "revision": pdf_visual_revision(document), "block_pages": policy.page_span(size, count),
            "target_bytes": policy.target_bytes, "max_bytes": policy.max_bytes}


def get_pdf_reading_segments(pdf_id: int, page: int, session: Session, current_user: User | None) -> list[dict]:
    """Authorize and lazily materialize the capacity-based block around a global page."""
    from backend.core.library.pdf_segments import PdfSegmentStore
    from backend.core.library.pdf_ocr import pdf_visual_revision
    document, _ = _get_pdf_document_or_404(session, current_user, pdf_id)
    if document.source_entry_id != PDF_HOSTED_ENTRY_ID:
        raise HTTPException(422, "阅读分片暂仅支持已上传的 PDF")
    _ensure_pdf_metadata(session, [document])
    count = int(document.metadata_json.get("page_count") or 0)
    if not 1 <= page <= count:
        raise HTTPException(404, "PDF 页面不存在")
    revision = pdf_visual_revision(document)
    store = PdfSegmentStore(get_settings().data_dir / "library-reading" / "pdf-segments-v1")
    parts = store.prepare(_resolve_hosted_pdf_path(document), revision, count, page)
    return [{**part, "revision": revision} for part in parts]


def get_pdf_reading_segment_content(pdf_id: int, start: int, end: int, revision: str,
                                    session: Session, current_user: User | None) -> Path:
    """Return only a segment from the provider's validated plan, never arbitrary slices."""
    parts = get_pdf_reading_segments(pdf_id, start, session, current_user)
    if parts[0]["revision"] != revision:
        raise HTTPException(409, "PDF 内容已变化，请重新打开图书")
    part = next((p for p in parts if p["start"] == start and p["end"] == end), None)
    if part is None:
        raise HTTPException(404, "PDF 阅读分片不存在")
    return part["path"]


