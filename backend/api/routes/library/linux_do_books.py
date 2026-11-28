from __future__ import annotations
from backend.core.library.rich_text_management import (
    STORAGE_VERSION,
    _asset_storage_dir,
    _editable_ebook_source_path,
    _ensure_bookshelf,
    _next_position,
    _rebuild_html_book_toc,
    _sanitize_html_book_article,
    _update_ebook_source_unlocked,
    _write_document,
    _write_imported_ebook,
    upsert_article_collection_entry,
    upsert_derived_rich_text_book,
)

import hashlib
import io
import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Literal

from bs4 import BeautifulSoup, Tag
from filelock import FileLock
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import JSONResponse
from PIL import Image
from pydantic import BaseModel, Field, HttpUrl, field_validator
from sqlmodel import Session, select

from backend.core.access.auth import get_current_active_user
from backend.core.settings import get_settings
from backend.core.library.linux_do_book import (
    LinuxDoBookDocument,
    LinuxDoBookError,
    LinuxDoTocItem,
    import_linux_do_book,
    normalize_discussion_numbering,
)
from backend.core.library.dynamic_book_pagination import (
    dynamic_book_html_page_count,
    dynamic_book_page_count,
)
from backend.core.library.book_metadata import normalize_book_start_date
from backend.core.library.ebook_import import EbookImportError, ImportedEbook, import_ebook, supported_ebook_filename, decode_ebook_source, normalize_ebook_source_newlines
from backend.core.temp_paths import codeyun_temp_root
from backend.db import get_session
from backend.core.library.identity import ensure_library_asset_identity
from backend.core.library.storage import library_books_root
from backend.core.services.gateway_files import gateway_file_response
from backend.core.services.gateway_snapshots import accepts_local_gateway_snapshot, uses_safe_json_numbers
from backend.models import (
    LibraryBookAsset,
    LibraryAnnotation,
    LibraryBookPlacement,
    LibraryReadingState,
    LibraryFolder,
    PdfBookshelfPlacement,
    PdfLibraryBookshelf,
    User,
)


from backend.core.library.rich_text_reading import (
    BOOK_RESOURCE_TYPE,
    LinuxDoBookCapabilities,
    LinuxDoBookContent,
    LinuxDoBookPlacementPayload,
    LinuxDoBookReadingState,
    LinuxDoBookSummary,
    _content_payload,
    _get_owned_asset,
    _placement_for,
    _read_document,
    _reading_state_payload,
    _storage_path,
    _summary,
    book_summary_inputs,
    read_rich_text_book,
    read_rich_text_book_inputs,
    render_book_summary,
    render_rich_text_book,
)

router = APIRouter()
EBOOK_UPLOAD_MAX_BYTES = 1024 * 1024 * 1024
EBOOK_LIST_MEDIA_TYPE = "application/vnd.codeyun.ebook-list-snapshot+json"
EBOOK_DETAIL_MEDIA_TYPE = "application/vnd.codeyun.ebook-detail-snapshot+json"
EBOOK_VIEW_MAX_BYTES = 8 * 1024 * 1024


class LinuxDoBookImportRequest(BaseModel):
    url: HttpUrl
    bookshelf_id: str | None = None




class LinuxDoBookPlacementUpdate(LinuxDoBookPlacementPayload):
    pass


class LinuxDoBookMetadataUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    author: str = Field(default="", max_length=160)
    start_date: str = Field(default="", max_length=10)
    cover_color: str = Field(default="#294f6d", min_length=1, max_length=32)

    @field_validator("start_date")
    @classmethod
    def validate_start_date(cls, value: str) -> str:
        return normalize_book_start_date(value)










class LinuxDoBookReadingStateUpdate(BaseModel):
    chapter_id: str = ""
    character_offset: int = Field(default=0, ge=0)
    chapter_revision: str = ""
    current_page: int = Field(default=1, ge=1)
    page_count: int = Field(default=1, ge=1)


class HtmlBookArticleUpdate(BaseModel):
    content_html: str = Field(min_length=1, max_length=2_000_000)
    revision: str = Field(min_length=1, max_length=128)


class EbookSourceContent(BaseModel):
    content: str
    revision: str
    format: Literal["html", "markdown", "text"]
    filename: str


class EbookSourceUpdate(BaseModel):
    content: str = Field(max_length=10_000_000)
    revision: str = Field(min_length=1, max_length=128)


class EbookSourceSyncRequest(BaseModel):
    mode: Literal["preview", "apply"] = "preview"
    revision: str = Field(min_length=1, max_length=128)








def _cover_average_color(imported: ImportedEbook) -> str:
    if not imported.cover_resource_name or imported.cover_resource_name not in imported.resources:
        return "#315f53"
    try:
        payload, _media_type = imported.resources[imported.cover_resource_name]
        with Image.open(io.BytesIO(payload)) as image:
            red, green, blue = image.convert("RGB").resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
        return f"#{int(red):02x}{int(green):02x}{int(blue):02x}"
    except Exception:
        return "#315f53"






def _read_summary_document(asset: LibraryBookAsset) -> LinuxDoBookDocument:
    metadata = dict(asset.metadata_json or {})
    estimated_page_count = int(
        metadata.get("estimated_page_count")
        or metadata.get("virtual_page_count")
        or 1
    )
    return LinuxDoBookDocument(
        topic_id=int(metadata.get("topic_id") or 0),
        title=asset.title,
        author=asset.author,
        source_url=str(metadata.get("source_url") or ""),
        content_html="",
        content_markdown="",
        toc=[],
        revision=str(metadata.get("revision") or ""),
        post_count=int(metadata.get("post_count") or 0),
        selected_reply_count=int(metadata.get("selected_reply_count") or 0),
        imported_at=float(metadata.get("imported_at") or asset.created_at),
        estimated_page_count=max(1, estimated_page_count),
    )
















@router.post("/upload", response_model=LinuxDoBookSummary, status_code=status.HTTP_201_CREATED)
async def upload_ebook(
    file: UploadFile = File(...),
    bookshelf_id: str | None = Form(default=None),
    shelf_index: int = Form(default=0, ge=0),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    if current_user.id is None:
        raise HTTPException(status_code=403, detail="当前用户无效")
    filename = Path(file.filename or "").name
    if not supported_ebook_filename(filename):
        raise HTTPException(status_code=400, detail="支持 EPUB、HTML、Markdown 和 TXT 电子书")
    suffix = Path(filename).suffix.lower()
    temp_path = codeyun_temp_root("ebook_uploads") / f"{uuid.uuid4().hex}{suffix}"
    total_bytes = 0
    digest = hashlib.sha256()
    try:
        with temp_path.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                total_bytes += len(chunk)
                if total_bytes > EBOOK_UPLOAD_MAX_BYTES:
                    raise HTTPException(status_code=413, detail="电子书不能超过 1GB")
                digest.update(chunk)
                output.write(chunk)
        if total_bytes == 0:
            raise HTTPException(status_code=400, detail="上传文件不能为空")

        content_hash = digest.hexdigest()
        asset_id = f"ebook:{current_user.id}:{content_hash[:24]}"
        try:
            imported = import_ebook(temp_path, book_id=asset_id, filename=filename)
        except EbookImportError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        bookshelf = _ensure_bookshelf(session, current_user, bookshelf_id)
        topic_id = -int(content_hash[:14], 16)
        now = time.time()
        asset = session.get(LibraryBookAsset, asset_id)
        created = asset is None
        if created:
            asset = LibraryBookAsset(
                id=asset_id,
                resource_type=BOOK_RESOURCE_TYPE,
                owner_user_id=current_user.id,
                source_kind=f"ebook:{content_hash}",
                created_at=now,
            )
        asset.title = imported.title
        asset.author = imported.author[:160]
        asset.cover_color = _cover_average_color(imported)
        estimated_page_count = dynamic_book_html_page_count(imported.content_html)
        metadata = dict(asset.metadata_json or {})
        asset.metadata_json = {
            **metadata,
            **dict(asset.metadata_json or {}),
            "storage_version": STORAGE_VERSION,
            "topic_id": topic_id,
            "book_kind": "ebook",
            "format": imported.format,
            "original_filename": filename,
            "content_hash": content_hash,
            "revision": imported.revision,
            "cover_resource_name": imported.cover_resource_name,
            "toc_count": len(imported.toc),
            "post_count": len(imported.toc),
            "estimated_page_count": estimated_page_count,
            "imported_at": now,
        }
        asset.updated_at = now
        session.add(asset)
        ensure_library_asset_identity(session, asset)

        placement = session.exec(
            select(LibraryBookPlacement)
            .where(LibraryBookPlacement.book_asset_id == asset_id)
            .where(LibraryBookPlacement.user_id == current_user.id)
        ).first()
        if placement is None:
            placement = LibraryBookPlacement(
                book_asset_id=asset_id,
                user_id=current_user.id,
                bookshelf_id=bookshelf.id,
                shelf_index=shelf_index,
                position_index=_next_position(session, current_user.id, bookshelf.id),
                orientation="spine_vertical",
                created_at=now,
                updated_at=now,
            )
        else:
            placement.bookshelf_id = bookshelf.id
            placement.folder_id = None
            placement.shelf_index = shelf_index
            placement.updated_at = now
        session.add(placement)

        document = LinuxDoBookDocument(
            topic_id=topic_id,
            title=imported.title,
            author=imported.author,
            source_url="",
            content_html=imported.content_html,
            content_markdown=imported.content_text,
            toc=imported.toc,
            revision=imported.revision,
            post_count=len(imported.toc),
            selected_reply_count=0,
            imported_at=now,
            estimated_page_count=estimated_page_count,
        )
        _write_imported_ebook(asset, document, imported, temp_path)
        session.commit()
        session.refresh(asset)
        session.refresh(placement)
        return _summary(asset, placement, document)
    finally:
        await file.close()
        temp_path.unlink(missing_ok=True)


EBOOK_RESOURCE_MEDIA_TYPE = "application/vnd.codeyun.ebook-resource-file+json"


@router.get("/{book_id}/resources/{resource_name}")
def get_ebook_resource(
    book_id: str,
    resource_name: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    *,
    request: Request = None,
):
    asset = _get_owned_asset(session, current_user, book_id)
    safe_name = Path(resource_name).name
    if safe_name != resource_name:
        raise HTTPException(status_code=404, detail="电子书资源不存在")
    resource_path = _asset_storage_dir(asset) / "resources" / safe_name
    if not resource_path.is_file():
        raise HTTPException(status_code=404, detail="电子书资源不存在")
    return gateway_file_response(request, resource_path, library_books_root(), EBOOK_RESOURCE_MEDIA_TYPE)




def _read_editable_source(source_path: Path) -> str:
    return decode_ebook_source(source_path.read_bytes())


@router.get("/{book_id}/source", response_model=EbookSourceContent)
def get_ebook_source(
    book_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    asset = _get_owned_asset(session, current_user, book_id)
    source_path, source_format, filename = _editable_ebook_source_path(asset)
    document = _read_document(asset)
    return EbookSourceContent(
        content=_read_editable_source(source_path),
        revision=document.revision,
        format=source_format,
        filename=filename,
    )


@router.put("/{book_id}/source", response_model=LinuxDoBookContent)
def update_ebook_source(
    book_id: str,
    payload: EbookSourceUpdate,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    asset = _get_owned_asset(session, current_user, book_id)
    with FileLock(str(_asset_storage_dir(asset) / ".source.lock"), timeout=60):
        return _update_ebook_source_unlocked(book_id, payload, session, current_user)




@router.post("/{book_id}/source-sync")
def sync_ebook_source(
    book_id: str,
    payload: EbookSourceSyncRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    """Preview/apply chapter deltas without reimporting or changing reader records.

    Only the official FDE source is supported. A baseline is established on first
    apply; uncertain local differences are conflicts, never assumed overwriteable.
    """
    from backend.core.library.source_sync import chapters, fetch_sources, plan_sync
    asset = _get_owned_asset(session, current_user, book_id)
    path, source_format, _ = _editable_ebook_source_path(asset)
    if source_format != "html":
        raise HTTPException(422, "原站增量同步目前支持绑定 FDE 原站的 HTML 书籍")
    content = _read_editable_source(path)
    if _read_document(asset).revision != payload.revision:
        raise HTTPException(409, "书籍已更新，请重新检查同步")
    try:
        if not chapters(content):
            raise ValueError("书籍没有绑定可同步的 FDE 原站章节")
        pages, catalog, errors = fetch_sources(content)
    except (ValueError, OSError) as exc:
        raise HTTPException(502, f"原站读取失败，本地内容未改动：{exc}") from exc
    with FileLock(str(_asset_storage_dir(asset) / ".source.lock"), timeout=60):
        session.refresh(asset)
        if _read_document(asset).revision != payload.revision or _read_editable_source(path) != content:
            raise HTTPException(409, "检查期间书籍已更新，请重新检查同步")
        annotations = session.exec(select(LibraryAnnotation).where(
            LibraryAnnotation.resource_id == asset.id,
            LibraryAnnotation.resource_type.in_(["rich-text", BOOK_RESOURCE_TYPE]),
        )).all()
        metadata = dict(asset.metadata_json or {})
        plan = plan_sync(content, pages, metadata.get("source_sync_baseline", {}), catalog=catalog,
                         annotations=[a.model_dump() for a in annotations], errors=errors)
        if payload.mode == "apply":
            if plan["content"] != content:
                _update_ebook_source_unlocked(book_id, EbookSourceUpdate(
                    content=plan["content"], revision=payload.revision), session, current_user)
                metadata = dict(asset.metadata_json or {})
            metadata["source_sync_baseline"] = plan["baseline"]
            metadata["source_sync_checked_at"] = time.time()
            asset.metadata_json = metadata
            session.add(asset)
            session.commit()
        return {key: value for key, value in plan.items() if key not in {"content", "baseline"}} | {
            "book_id": asset.id, "mode": payload.mode, "revision": _read_document(asset).revision,
            "checked": len(pages), "baseline_count": len(plan["baseline"]),
        }










@router.post("/import", response_model=LinuxDoBookSummary, status_code=status.HTTP_201_CREATED)
def import_book(
    payload: LinuxDoBookImportRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    if current_user.id is None:
        raise HTTPException(status_code=403, detail="当前用户无效")
    try:
        document = import_linux_do_book(str(payload.url))
    except LinuxDoBookError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    bookshelf = _ensure_bookshelf(session, current_user, payload.bookshelf_id)
    asset_id = f"linux-do:{current_user.id}:{document.topic_id}"
    source_kind = f"linux-do-topic:{document.topic_id}"
    now = time.time()
    asset = session.get(LibraryBookAsset, asset_id)
    created = asset is None
    if created:
        asset = LibraryBookAsset(
            id=asset_id,
            resource_type=BOOK_RESOURCE_TYPE,
            owner_user_id=current_user.id,
            source_kind=source_kind,
            created_at=now,
        )
    asset.title = document.title
    asset.author = document.author
    asset.cover_color = "#294f6d"
    metadata = dict(asset.metadata_json or {})
    asset.metadata_json = {
        **metadata,
        "storage_version": STORAGE_VERSION,
        "topic_id": document.topic_id,
        "book_kind": "linux-do",
        "format": "html",
        "source_url": document.source_url,
        "revision": document.revision,
        "toc_count": len(document.toc),
        "post_count": document.post_count,
        "selected_reply_count": document.selected_reply_count,
        "estimated_page_count": document.estimated_page_count,
        "imported_at": document.imported_at,
    }
    asset.updated_at = now
    session.add(asset)
    ensure_library_asset_identity(session, asset)
    placement = session.exec(
        select(LibraryBookPlacement)
        .where(LibraryBookPlacement.book_asset_id == asset_id)
        .where(LibraryBookPlacement.user_id == current_user.id)
    ).first()
    if placement is None:
        placement = LibraryBookPlacement(
            book_asset_id=asset_id,
            user_id=current_user.id,
            bookshelf_id=bookshelf.id,
            shelf_index=0,
            position_index=_next_position(session, current_user.id, bookshelf.id),
            orientation="spine_vertical",
            created_at=now,
            updated_at=now,
        )
    elif payload.bookshelf_id:
        placement.bookshelf_id = bookshelf.id
        placement.folder_id = None
        placement.updated_at = now
    session.add(placement)
    _write_document(current_user.id, document)
    session.commit()
    session.refresh(asset); session.refresh(placement)
    return _summary(asset, placement, document)


def _ebook_snapshot(inputs: dict[str, Any], media_type: str) -> JSONResponse | None:
    if not uses_safe_json_numbers(inputs):
        return None
    try:
        result = JSONResponse(inputs, media_type=media_type)
    except (TypeError, ValueError):
        return None
    return result if len(result.body) <= EBOOK_VIEW_MAX_BYTES else None


@router.get("", response_model=list[LinuxDoBookSummary])
def list_books(
    bookshelf_id: str | None = Query(default=None),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    *,
    request: Request = None,
):
    statement = (
        select(LibraryBookAsset, LibraryBookPlacement)
        .join(
            LibraryBookPlacement,
            LibraryBookPlacement.book_asset_id == LibraryBookAsset.id,
        )
        .where(LibraryBookAsset.owner_user_id == current_user.id)
        .where(LibraryBookAsset.resource_type == BOOK_RESOURCE_TYPE)
        .where(LibraryBookPlacement.user_id == current_user.id)
        .order_by(LibraryBookAsset.updated_at.desc())
    )
    if bookshelf_id:
        statement = statement.where(LibraryBookPlacement.bookshelf_id == bookshelf_id)
    rows = session.exec(statement).all()
    asset_ids = [asset.id for asset, _placement in rows]
    reading_states = {
        state.resource_id: state
        for state in session.exec(
            select(LibraryReadingState)
            .where(LibraryReadingState.resource_type == BOOK_RESOURCE_TYPE)
            .where(LibraryReadingState.resource_id.in_(asset_ids))
            .where(LibraryReadingState.user_id == current_user.id)
        ).all()
    } if asset_ids else {}
    inputs = [
        book_summary_inputs(
            asset,
            placement,
            _read_summary_document(asset),
            reading_states.get(asset.id),
        )
        for asset, placement in rows
    ]
    if request is not None and accepts_local_gateway_snapshot(request, EBOOK_LIST_MEDIA_TYPE):
        snapshot = _ebook_snapshot({"books": inputs}, EBOOK_LIST_MEDIA_TYPE)
        if snapshot is not None:
            return snapshot
    return [render_book_summary(book) for book in inputs]


@router.get("/{book_id}", response_model=LinuxDoBookContent)
def get_book(
    book_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    *,
    request: Request = None,
):
    """读取当前用户的富文本书籍；正文和书柜权限由共享读取接口核验。"""
    if request is None or not accepts_local_gateway_snapshot(request, EBOOK_DETAIL_MEDIA_TYPE):
        return read_rich_text_book(book_id, session, current_user)
    inputs = read_rich_text_book_inputs(book_id, session, current_user)
    snapshot = _ebook_snapshot(inputs, EBOOK_DETAIL_MEDIA_TYPE)
    return snapshot if snapshot is not None else render_rich_text_book(inputs)


@router.delete("/{book_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_book(
    book_id: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
) -> Response:
    asset = _get_owned_asset(session, current_user, book_id)
    storage_dir = _asset_storage_dir(asset)
    related_rows = [
        *session.exec(
            select(LibraryBookPlacement).where(LibraryBookPlacement.book_asset_id == asset.id)
        ).all(),
        *session.exec(
            select(LibraryReadingState)
            .where(LibraryReadingState.resource_type == BOOK_RESOURCE_TYPE)
            .where(LibraryReadingState.resource_id == asset.id)
        ).all(),
        *session.exec(
            select(LibraryAnnotation)
            .where(LibraryAnnotation.resource_type == BOOK_RESOURCE_TYPE)
            .where(LibraryAnnotation.resource_id == asset.id)
        ).all(),
    ]
    for row in related_rows:
        session.delete(row)
    session.delete(asset)
    session.commit()
    try:
        shutil.rmtree(storage_dir, ignore_errors=True)
    except OSError:
        # The database is the source of truth. A stale imported-book cache is
        # safer than rolling a user-requested deletion back into the library.
        pass
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/{book_id}/metadata", response_model=LinuxDoBookSummary)
def update_book_metadata(
    book_id: str,
    payload: LinuxDoBookMetadataUpdate,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    asset = _get_owned_asset(session, current_user, book_id)
    placement = _placement_for(session, asset)
    document = _read_document(asset)
    asset.title = payload.title.strip()
    asset.author = payload.author.strip()
    metadata = dict(asset.metadata_json or {})
    metadata["start_date"] = payload.start_date
    asset.metadata_json = metadata
    asset.cover_color = payload.cover_color.strip()
    asset.updated_at = time.time()
    session.add(asset)
    ensure_library_asset_identity(session, asset)
    session.commit()
    session.refresh(asset)
    return _summary(asset, placement, document)


@router.put("/{book_id}/articles/{article_id}", response_model=LinuxDoBookContent)
def update_html_book_article(
    book_id: str,
    article_id: str,
    payload: HtmlBookArticleUpdate,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    asset = _get_owned_asset(session, current_user, book_id)
    metadata = dict(asset.metadata_json or {})
    book_kind = str(metadata.get("book_kind") or "")
    if book_kind not in {"brainstorm", "article-collection"}:
        raise HTTPException(status_code=403, detail="这本书不支持直接编辑")

    placement = _placement_for(session, asset)
    document = _read_document(asset)
    if payload.revision != document.revision:
        raise HTTPException(status_code=409, detail="文章已在其他位置更新，请重新打开后再编辑")

    content_soup = BeautifulSoup(document.content_html, "html.parser")
    target = next((
        article
        for article in content_soup.select("article[data-article-id]")
        if str(article.get("data-article-id") or "") == article_id
    ), None)
    if target is None:
        raise HTTPException(status_code=404, detail="文章不存在")

    article_soup = _sanitize_html_book_article(payload.content_html)
    heading = article_soup.find("h1")
    if not isinstance(heading, Tag) or not heading.get_text(" ", strip=True):
        raise HTTPException(status_code=422, detail="文章需要保留一个标题")
    heading["id"] = article_id

    target.clear()
    for node in list(article_soup.contents):
        target.append(node.extract())

    toc = _rebuild_html_book_toc(content_soup)
    if not toc:
        raise HTTPException(status_code=422, detail="书中至少需要保留一篇有标题的文章")

    now = time.time()
    content_html = str(content_soup)
    revision = hashlib.sha256(content_html.encode("utf-8")).hexdigest()
    document.content_html = content_html
    document.content_markdown = ""
    document.toc = toc
    document.revision = revision
    document.estimated_page_count = dynamic_book_html_page_count(content_html)

    articles = [dict(item) for item in metadata.get("articles") or [] if isinstance(item, dict)]
    article_title = heading.get_text(" ", strip=True)
    matched_article = False
    for item in articles:
        if str(item.get("id") or "") == article_id:
            item["title"] = article_title
            item["updated_at"] = now
            matched_article = True
            break
    if not matched_article:
        articles.append({"id": article_id, "title": article_title, "updated_at": now})
    metadata.update({
        "revision": revision,
        "toc_count": len(toc),
        "post_count": document.post_count,
        "selected_reply_count": document.selected_reply_count,
        "estimated_page_count": document.estimated_page_count,
        "imported_at": document.imported_at,
        "article_count": len(toc),
        "articles": articles,
    })
    asset.metadata_json = metadata
    asset.updated_at = now
    session.add(asset)
    ensure_library_asset_identity(session, asset)
    _write_document(current_user.id, document)
    session.commit()
    session.refresh(asset)
    return _content_payload(asset, placement, document)


@router.put("/{book_id}/placement", response_model=LinuxDoBookPlacementPayload)
def update_book_placement(
    book_id: str,
    payload: LinuxDoBookPlacementUpdate,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    asset = _get_owned_asset(session, current_user, book_id)
    placement = _placement_for(session, asset)
    target_bookshelf = session.get(PdfLibraryBookshelf, payload.bookshelf_id)
    if target_bookshelf is None or target_bookshelf.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Bookshelf not found")
    target_folder = None
    if payload.folder_id:
        target_folder = session.get(LibraryFolder, payload.folder_id)
        if (
            target_folder is None
            or target_folder.owner_user_id != current_user.id
            or target_folder.bookshelf_id != target_bookshelf.id
        ):
            raise HTTPException(status_code=404, detail="Library folder not found")
    placement.bookshelf_id = target_bookshelf.id
    placement.folder_id = target_folder.id if target_folder else None
    placement.shelf_index = target_folder.shelf_index if target_folder else payload.shelf_index
    placement.position_index = payload.position_index
    placement.orientation = payload.orientation
    if "article_reading_mode" in payload.model_fields_set:
        placement.article_reading_mode = payload.article_reading_mode
    placement.updated_at = time.time()
    session.add(placement)
    session.commit()
    session.refresh(placement)
    return LinuxDoBookPlacementPayload(
        bookshelf_id=placement.bookshelf_id or "",
        shelf_index=placement.shelf_index,
        position_index=placement.position_index,
        orientation=placement.orientation,
        folder_id=placement.folder_id,
        article_reading_mode=placement.article_reading_mode,
    )


@router.get("/{book_id}/reading-state", response_model=LinuxDoBookReadingState)
def get_reading_state(
    book_id: str,
    response: Response,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    _get_owned_asset(session, current_user, book_id)
    state = session.exec(
        select(LibraryReadingState)
        .where(LibraryReadingState.resource_type == BOOK_RESOURCE_TYPE)
        .where(LibraryReadingState.resource_id == book_id)
        .where(LibraryReadingState.user_id == current_user.id)
    ).first()
    response.headers["Cache-Control"] = "no-store"
    if state is None:
        return LinuxDoBookReadingState(book_id=book_id)
    return _reading_state_payload(book_id, state)


@router.put("/{book_id}/reading-state", response_model=LinuxDoBookReadingState)
def update_reading_state(
    book_id: str,
    payload: LinuxDoBookReadingStateUpdate,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
):
    _get_owned_asset(session, current_user, book_id)
    state = session.exec(
        select(LibraryReadingState)
        .where(LibraryReadingState.resource_type == BOOK_RESOURCE_TYPE)
        .where(LibraryReadingState.resource_id == book_id)
        .where(LibraryReadingState.user_id == current_user.id)
    ).first()
    now = time.time()
    if state is None:
        state = LibraryReadingState(
            resource_type=BOOK_RESOURCE_TYPE,
            resource_id=book_id,
            user_id=current_user.id,
            created_at=now,
        )
    state.chapter_id = payload.chapter_id
    state.character_offset = payload.character_offset
    state.chapter_revision = payload.chapter_revision
    state.state_json = {
        **(state.state_json or {}),
        "current_page": payload.current_page,
        "page_count": payload.page_count,
    }
    state.updated_at = now
    session.add(state); session.commit(); session.refresh(state)
    return _reading_state_payload(book_id, state)
