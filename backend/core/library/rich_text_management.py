"""Shared rich-text writes for reader HTTP and generated-book consumers.

Owns storage projection and write transactions; source-edit callers retain the
same per-book FileLock and revision checks. No worker starts at import.
"""
from __future__ import annotations
import hashlib
import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Any
from bs4 import BeautifulSoup, Tag
from fastapi import HTTPException
from sqlmodel import Session, select
from backend.core.library.linux_do_book import LinuxDoBookDocument, LinuxDoTocItem
from backend.core.library.dynamic_book_pagination import dynamic_book_html_page_count
from backend.core.library.ebook_import import EbookImportError, ImportedEbook, import_ebook, normalize_ebook_source_newlines
from backend.core.temp_paths import codeyun_temp_root
from backend.core.library.identity import ensure_library_asset_identity
from backend.models import LibraryBookAsset, LibraryBookPlacement, PdfBookshelfPlacement, PdfLibraryBookshelf, User
from backend.core.library.rich_text_reading import BOOK_RESOURCE_TYPE, LinuxDoBookSummary, _content_payload, _get_owned_asset, _placement_for, _read_document, _storage_path, _summary

STORAGE_VERSION = 1


def _asset_storage_dir(asset: LibraryBookAsset) -> Path:
    topic_id = int((asset.metadata_json or {}).get("topic_id") or 0)
    return _storage_path(asset.owner_user_id, topic_id).parent


def _write_imported_ebook(asset: LibraryBookAsset, document: LinuxDoBookDocument, imported: ImportedEbook, source_path: Path) -> None:
    storage_dir = _asset_storage_dir(asset)
    resources_dir = storage_dir / "resources"
    # HTML edits/synchronization must retain existing local images and cover.
    if imported.format == "epub":
        shutil.rmtree(resources_dir, ignore_errors=True)
    resources_dir.mkdir(parents=True, exist_ok=True)
    for resource_name, (payload, _media_type) in imported.resources.items():
        (resources_dir / Path(resource_name).name).write_bytes(payload)
    source_extension = Path(str((asset.metadata_json or {}).get("original_filename") or source_path.name)).suffix.lower()
    shutil.copyfile(source_path, storage_dir / f"source{source_extension}")
    _write_document(asset.owner_user_id, document)


def _write_document(owner_user_id: int, document: LinuxDoBookDocument) -> None:
    path = _storage_path(owner_user_id, document.topic_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(document.to_dict(), ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    os.replace(temporary, path)


def _ensure_bookshelf(session: Session, user: User, requested_id: str | None) -> PdfLibraryBookshelf:
    if user.id is None:
        raise HTTPException(status_code=403, detail="当前用户无效")
    shelves = list(session.exec(
        select(PdfLibraryBookshelf)
        .where(PdfLibraryBookshelf.user_id == user.id)
        .order_by(PdfLibraryBookshelf.sort_index, PdfLibraryBookshelf.created_at)
    ).all())
    if requested_id:
        requested = next((shelf for shelf in shelves if shelf.id == requested_id), None)
        if requested is None:
            raise HTTPException(status_code=404, detail="目标书柜不存在")
        return requested
    if shelves:
        return shelves[0]
    now = time.time()
    for sort_index, name in enumerate(("1", "2", "4", "5")):
        session.add(PdfLibraryBookshelf(
            user_id=user.id,
            name=name,
            sort_index=sort_index,
            created_at=now,
            updated_at=now,
        ))
    session.commit()
    return session.exec(
        select(PdfLibraryBookshelf)
        .where(PdfLibraryBookshelf.user_id == user.id)
        .order_by(PdfLibraryBookshelf.sort_index, PdfLibraryBookshelf.created_at)
    ).first()


def _next_position(session: Session, user_id: int, bookshelf_id: str) -> int:
    positions = [
        *session.exec(
            select(PdfBookshelfPlacement.position_index)
            .where(PdfBookshelfPlacement.user_id == user_id)
            .where(PdfBookshelfPlacement.bookshelf_id == bookshelf_id)
            .where(PdfBookshelfPlacement.shelf_index == 0)
        ).all(),
        *session.exec(
            select(LibraryBookPlacement.position_index)
            .where(LibraryBookPlacement.user_id == user_id)
            .where(LibraryBookPlacement.bookshelf_id == bookshelf_id)
            .where(LibraryBookPlacement.shelf_index == 0)
        ).all(),
    ]
    return max([int(value) for value in positions], default=-1) + 1


def upsert_derived_rich_text_book(
    *,
    session: Session,
    current_user: User,
    document: LinuxDoBookDocument,
    source_kind: str,
    book_kind: str,
    bookshelf_id: str | None = None,
    cover_color: str = "#315f53",
    metadata: dict[str, Any] | None = None,
) -> LinuxDoBookSummary:
    """Persist a generated HTML book through the same asset model used by the library."""
    if current_user.id is None:
        raise HTTPException(status_code=403, detail="当前用户无效")
    normalized_source_kind = source_kind.strip()
    if not normalized_source_kind or len(normalized_source_kind) > 80:
        raise ValueError("source_kind 必须为 1-80 个字符")
    bookshelf = _ensure_bookshelf(session, current_user, bookshelf_id)
    source_digest = hashlib.sha256(normalized_source_kind.encode("utf-8")).hexdigest()[:24]
    asset_id = f"derived:{current_user.id}:{source_digest}"
    now = time.time()
    asset = session.exec(
        select(LibraryBookAsset)
        .where(LibraryBookAsset.owner_user_id == current_user.id)
        .where(LibraryBookAsset.source_kind == normalized_source_kind)
    ).first()
    if asset is None:
        asset = session.get(LibraryBookAsset, asset_id)
    if asset is None:
        asset = LibraryBookAsset(
            id=asset_id,
            resource_type=BOOK_RESOURCE_TYPE,
            owner_user_id=current_user.id,
            source_kind=normalized_source_kind,
            created_at=now,
        )
    asset.title = document.title
    asset.author = document.author
    asset.cover_color = cover_color
    existing_metadata = dict(asset.metadata_json or {})
    asset.metadata_json = {
        **existing_metadata,
        **dict(metadata or {}),
        "storage_version": STORAGE_VERSION,
        "topic_id": document.topic_id,
        "book_kind": book_kind,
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
    elif bookshelf_id:
        placement.bookshelf_id = bookshelf.id
        placement.folder_id = None
        placement.updated_at = now
    session.add(placement)
    _write_document(current_user.id, document)
    session.commit()
    session.refresh(asset)
    session.refresh(placement)
    return _summary(asset, placement, document)


def _editable_ebook_source_path(asset: LibraryBookAsset) -> tuple[Path, str, str]:
    metadata = dict(asset.metadata_json or {})
    if str(metadata.get("book_kind") or "") != "ebook":
        raise HTTPException(status_code=403, detail="这本书没有可编辑的源文件")
    source_format = str(metadata.get("format") or "")
    if source_format not in {"html", "markdown", "text"}:
        raise HTTPException(status_code=403, detail="这种电子书暂不支持修改正文")
    filename = Path(str(metadata.get("original_filename") or "")).name
    suffix = Path(filename).suffix.lower()
    source_path = _asset_storage_dir(asset) / f"source{suffix}"
    if not suffix or not source_path.is_file():
        raise HTTPException(status_code=404, detail="电子书源文件不存在")
    if source_path.stat().st_size > 10_000_000:
        raise HTTPException(status_code=413, detail="源文件超过 10MB，不适合在浏览器中直接编辑")
    return source_path, source_format, filename


def _update_ebook_source_unlocked(book_id, payload, session, current_user):
    asset = _get_owned_asset(session, current_user, book_id)
    source_path, _source_format, filename = _editable_ebook_source_path(asset)
    placement = _placement_for(session, asset)
    current_document = _read_document(asset)
    if payload.revision != current_document.revision:
        raise HTTPException(status_code=409, detail="正文已在其他位置更新，请重新打开后再编辑")

    temporary = codeyun_temp_root("ebook_source_edits") / f"{uuid.uuid4().hex}{source_path.suffix}"
    try:
        # Never let Windows text mode add CRs to already-CRLF input. Without
        # canonicalization each edit/save adds visible blank lines in code.
        temporary.write_text(normalize_ebook_source_newlines(payload.content), encoding="utf-8", newline='\n')
        try:
            imported = import_ebook(temporary, book_id=asset.id, filename=filename)
        except EbookImportError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        now = time.time()
        document = LinuxDoBookDocument(
            topic_id=current_document.topic_id,
            title=imported.title,
            author=current_document.author,
            source_url=current_document.source_url,
            content_html=imported.content_html,
            content_markdown=imported.content_text,
            toc=imported.toc,
            revision=imported.revision,
            post_count=len(imported.toc),
            selected_reply_count=current_document.selected_reply_count,
            imported_at=current_document.imported_at,
            estimated_page_count=dynamic_book_html_page_count(imported.content_html),
        )
        metadata = dict(asset.metadata_json or {})
        metadata.update({
            "format": imported.format,
            "revision": imported.revision,
            "toc_count": len(imported.toc),
            "post_count": len(imported.toc),
            "estimated_page_count": document.estimated_page_count,
        })
        asset.title = imported.title
        asset.metadata_json = metadata
        asset.updated_at = now
        session.add(asset)
        ensure_library_asset_identity(session, asset)
        _write_imported_ebook(asset, document, imported, temporary)
        session.commit()
        session.refresh(asset)
        return _content_payload(asset, placement, document)
    finally:
        temporary.unlink(missing_ok=True)


def _sanitize_html_book_article(content_html: str) -> BeautifulSoup:
    soup = BeautifulSoup(content_html, "html.parser")
    for node in soup.select("script, style, iframe, object, embed, form"):
        node.decompose()
    for node in soup.find_all(True):
        for attribute in list(node.attrs):
            if attribute.lower().startswith("on"):
                node.attrs.pop(attribute, None)
        for attribute in ("href", "src"):
            value = str(node.get(attribute) or "")
            if re.match(r"^\s*javascript:", value, re.IGNORECASE):
                node.attrs.pop(attribute, None)
    return soup


def _rebuild_html_book_toc(content_soup: BeautifulSoup) -> list[LinuxDoTocItem]:
    toc: list[LinuxDoTocItem] = []
    for index, article in enumerate(content_soup.select("article[data-article-id]"), start=1):
        article_id = str(article.get("data-article-id") or "").strip()
        parent_anchor = str(article.get("data-parent-article-id") or "").strip() or None
        heading = article.find("h1")
        title = heading.get_text(" ", strip=True) if isinstance(heading, Tag) else ""
        if not article_id or not title:
            continue
        heading["id"] = article_id
        toc.append(LinuxDoTocItem(
            title=title,
            number="",
            level=2 if parent_anchor else 1,
            anchor=article_id,
            parent_anchor=parent_anchor,
            source_post_number=index,
        ))
    return toc


def upsert_article_collection_entry(
    *,
    session: Session,
    current_user: User,
    collection_source_kind: str,
    collection_title: str,
    article_id: str,
    article_title: str,
    article_content_html: str,
    article_author: str = "",
    article_source_url: str = "",
    article_date: str = "",
    collection_author: str = "多人作者",
    bookshelf_id: str | None = None,
    cover_color: str = "#315f53",
) -> LinuxDoBookSummary:
    """Add or replace one article in a stable, multi-article library collection."""
    if current_user.id is None:
        raise HTTPException(status_code=403, detail="当前用户无效")
    normalized_article_id = article_id.strip()
    normalized_article_title = article_title.strip()
    if not normalized_article_id or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,119}", normalized_article_id):
        raise ValueError("article_id 必须为 1-120 个安全字符")
    if not normalized_article_title:
        raise ValueError("article_title 不能为空")

    normalized_source_kind = collection_source_kind.strip()
    existing_asset = session.exec(
        select(LibraryBookAsset)
        .where(LibraryBookAsset.owner_user_id == current_user.id)
        .where(LibraryBookAsset.source_kind == normalized_source_kind)
    ).first()
    now = time.time()
    if existing_asset is None:
        digest = hashlib.sha256(normalized_source_kind.encode("utf-8")).hexdigest()
        document = LinuxDoBookDocument(
            topic_id=-int(digest[:15], 16),
            title=collection_title.strip(),
            author=collection_author.strip(),
            source_url="",
            content_html="",
            content_markdown="",
            toc=[],
            revision="",
            post_count=0,
            selected_reply_count=0,
            imported_at=now,
        )
        metadata: dict[str, Any] = {}
    else:
        document = _read_document(existing_asset)
        metadata = dict(existing_asset.metadata_json or {})

    content_soup = BeautifulSoup(document.content_html, "html.parser")
    body_soup = _sanitize_html_book_article(article_content_html)
    outer_article = body_soup.find("article")
    if isinstance(outer_article, Tag):
        body_soup = BeautifulSoup(outer_article.decode_contents(), "html.parser")
    for heading in list(body_soup.find_all("h1")):
        if heading.get_text(" ", strip=True) == normalized_article_title:
            heading.decompose()
        else:
            heading.name = "h2"

    replacement = content_soup.new_tag("article")
    replacement["data-article-id"] = normalized_article_id
    title_heading = content_soup.new_tag("h1", id=normalized_article_id)
    title_heading.string = normalized_article_title
    replacement.append(title_heading)
    for node in list(body_soup.contents):
        replacement.append(node.extract())

    existing_article = next((
        article
        for article in content_soup.select("article[data-article-id]")
        if str(article.get("data-article-id") or "") == normalized_article_id
    ), None)
    if existing_article is None:
        content_soup.append(replacement)
    else:
        existing_article.replace_with(replacement)

    toc = _rebuild_html_book_toc(content_soup)
    content_html = str(content_soup)
    revision = hashlib.sha256(content_html.encode("utf-8")).hexdigest()
    document.title = collection_title.strip()
    document.author = collection_author.strip()
    document.content_html = content_html
    document.content_markdown = ""
    document.toc = toc
    document.revision = revision
    document.post_count = len(toc)
    document.estimated_page_count = dynamic_book_html_page_count(content_html)

    articles = [dict(item) for item in metadata.get("articles") or [] if isinstance(item, dict)]
    article_metadata = {
        "id": normalized_article_id,
        "title": normalized_article_title,
        "author": article_author.strip(),
        "source_url": article_source_url.strip(),
        "date": article_date.strip(),
        "updated_at": now,
    }
    for index, item in enumerate(articles):
        if str(item.get("id") or "") == normalized_article_id:
            articles[index] = {**item, **article_metadata}
            break
    else:
        articles.append(article_metadata)

    return upsert_derived_rich_text_book(
        session=session,
        current_user=current_user,
        document=document,
        source_kind=normalized_source_kind,
        book_kind="article-collection",
        bookshelf_id=bookshelf_id,
        cover_color=cover_color,
        metadata={
            **metadata,
            "article_count": len(toc),
            "articles": articles,
        },
    )

