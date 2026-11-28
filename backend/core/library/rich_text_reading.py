"""Shared rich-text book read contract for the reader and Q&A.

Owns existing owner/placement checks and disk-to-content projection; no import,
editing, synchronization or worker lifecycle is executed here.
"""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any, Literal
from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select
from backend.core.library.linux_do_book import LinuxDoBookDocument, LinuxDoTocItem, normalize_discussion_numbering
from backend.core.library.dynamic_book_pagination import dynamic_book_html_page_count, dynamic_book_page_count
from backend.models import LibraryBookAsset, LibraryBookPlacement, LibraryReadingState, User

BOOK_RESOURCE_TYPE = "linux-do-book"


class LinuxDoBookPlacementPayload(BaseModel):
    bookshelf_id: str
    shelf_index: int = 0
    position_index: int = 0
    orientation: Literal["spine_vertical", "spine_horizontal", "cover_front"] = "spine_vertical"
    folder_id: str | None = None
    article_reading_mode: Literal["scroll", "paginated"] | None = None


class LinuxDoBookCapabilities(BaseModel):
    can_annotate: bool = True
    can_edit_content: bool = False
    edit_mode: Literal["html", "source"] | None = None
    source_policy: Literal["owned", "derived", "external"] = "derived"


class LinuxDoBookReadingState(BaseModel):
    book_id: str
    chapter_id: str = ""
    character_offset: int = 0
    chapter_revision: str = ""
    current_page: int = 1
    page_count: int = 1
    updated_at: float | None = None


class LinuxDoBookMetadata(BaseModel):
    id: str
    topic_id: int
    title: str
    author: str
    start_date: str = ""
    source_url: str
    book_kind: str = "linux-do"
    format: str = "html"
    original_filename: str = ""
    cover_color: str
    revision: str
    toc_count: int
    post_count: int
    selected_reply_count: int
    estimated_page_count: int
    imported_at: float
    updated_at: float
    latest_issue: int | None = None


class LinuxDoBookSummary(LinuxDoBookMetadata):
    capabilities: LinuxDoBookCapabilities = Field(default_factory=LinuxDoBookCapabilities)
    bookshelf_placement: LinuxDoBookPlacementPayload
    reading_state: LinuxDoBookReadingState | None = None


class LinuxDoBookBody(BaseModel):
    content_html: str
    content_markdown: str
    toc: list[LinuxDoTocItem]


class LinuxDoBookContent(LinuxDoBookSummary, LinuxDoBookBody):
    pass


def _storage_path(owner_user_id: int, topic_id: int) -> Path:
    from backend.core.library.storage import library_book_path
    return library_book_path(owner_user_id, topic_id)


def _read_document(asset: LibraryBookAsset) -> LinuxDoBookDocument:
    topic_id = int((asset.metadata_json or {}).get("topic_id") or 0)
    path = _storage_path(asset.owner_user_id, topic_id)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["toc"] = [LinuxDoTocItem(**item) for item in payload.get("toc") or []]
        document = normalize_discussion_numbering(LinuxDoBookDocument(**payload))
        document.estimated_page_count = (
            dynamic_book_html_page_count(document.content_html)
            if document.content_html
            else dynamic_book_page_count(document.content_markdown)
        )
        return document
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(status_code=404, detail="电子书内容文件不存在或已损坏") from exc


def _get_owned_asset(session: Session, current_user: User, book_id: str) -> LibraryBookAsset:
    asset = session.get(LibraryBookAsset, book_id)
    if asset is None or asset.resource_type != BOOK_RESOURCE_TYPE or asset.owner_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="电子书不存在")
    return asset


def _placement_for(session: Session, asset: LibraryBookAsset) -> LibraryBookPlacement:
    placement = session.exec(
        select(LibraryBookPlacement)
        .where(LibraryBookPlacement.book_asset_id == asset.id)
        .where(LibraryBookPlacement.user_id == asset.owner_user_id)
    ).first()
    if placement is None or placement.bookshelf_id is None:
        raise HTTPException(status_code=404, detail="电子书尚未放入书柜")
    return placement


def _reading_state_payload(
    book_id: str,
    state: LibraryReadingState | None,
) -> LinuxDoBookReadingState | None:
    if state is None:
        return None
    state_json = state.state_json or {}
    return LinuxDoBookReadingState(
        book_id=book_id,
        chapter_id=state.chapter_id,
        character_offset=state.character_offset,
        chapter_revision=state.chapter_revision,
        current_page=max(1, int(state_json.get("current_page") or 1)),
        page_count=max(1, int(state_json.get("page_count") or 1)),
        updated_at=state.updated_at,
    )


def book_summary_inputs(
    asset: LibraryBookAsset,
    placement: LibraryBookPlacement,
    document: LinuxDoBookDocument,
    reading_state: LibraryReadingState | None = None,
) -> dict[str, Any]:
    metadata = asset.metadata_json or {}
    values = LinuxDoBookMetadata(
        id=asset.id,
        topic_id=document.topic_id,
        title=asset.title.strip() or document.title,
        author=asset.author.strip(),
        start_date=str(metadata.get("start_date") or ""),
        source_url=document.source_url,
        book_kind=str(metadata.get("book_kind") or "linux-do"),
        format=str(metadata.get("format") or "html"),
        original_filename=str(metadata.get("original_filename") or ""),
        cover_color=asset.cover_color,
        revision=document.revision,
        toc_count=int(metadata.get("toc_count") or len(document.toc)),
        post_count=document.post_count,
        selected_reply_count=document.selected_reply_count,
        estimated_page_count=document.estimated_page_count,
        imported_at=document.imported_at,
        updated_at=asset.updated_at,
        latest_issue=(
            int(metadata["latest_issue"])
            if metadata.get("latest_issue") is not None
            else None
        ),
    )
    placement_values = LinuxDoBookPlacementPayload(
        bookshelf_id=str(placement.bookshelf_id),
        shelf_index=placement.shelf_index,
        position_index=placement.position_index,
        orientation=placement.orientation,
        folder_id=placement.folder_id,
        article_reading_mode=placement.article_reading_mode,
    )
    state = _reading_state_payload(asset.id, reading_state)
    return {
        **values.model_dump(), "bookshelf_placement": placement_values.model_dump(),
        "reading_state": state.model_dump() if state is not None else None,
    }


def render_book_summary(inputs: dict[str, Any]) -> LinuxDoBookSummary:
    edit_html = inputs["book_kind"] in {"brainstorm", "article-collection"}
    edit_source = inputs["book_kind"] == "ebook" and inputs["format"] in {"html", "markdown", "text"}
    can_edit = edit_html or edit_source
    return LinuxDoBookSummary(
        **inputs,
        capabilities=LinuxDoBookCapabilities(
            can_edit_content=can_edit,
            edit_mode="html" if edit_html else "source" if edit_source else None,
            source_policy="owned" if can_edit else "derived",
        ),
    )


def _summary(asset: LibraryBookAsset, placement: LibraryBookPlacement, document: LinuxDoBookDocument,
             reading_state: LibraryReadingState | None = None) -> LinuxDoBookSummary:
    return render_book_summary(book_summary_inputs(asset, placement, document, reading_state))


def _content_inputs(asset: LibraryBookAsset, placement: LibraryBookPlacement,
                    document: LinuxDoBookDocument) -> dict[str, Any]:
    body = LinuxDoBookBody(content_html=document.content_html, content_markdown=document.content_markdown, toc=document.toc)
    return {"summary": book_summary_inputs(asset, placement, document), "body": body.model_dump()}


def render_rich_text_book(inputs: dict[str, Any]) -> LinuxDoBookContent:
    return LinuxDoBookContent(**render_book_summary(inputs["summary"]).model_dump(), **inputs["body"])


def _content_payload(
    asset: LibraryBookAsset,
    placement: LibraryBookPlacement,
    document: LinuxDoBookDocument,
) -> LinuxDoBookContent:
    return render_rich_text_book(_content_inputs(asset, placement, document))


def read_rich_text_book_inputs(book_id: str, session: Session, current_user: User) -> dict[str, Any]:
    asset = _get_owned_asset(session, current_user, book_id)
    placement = _placement_for(session, asset)
    return _content_inputs(asset, placement, _read_document(asset))


def read_rich_text_book(book_id: str, session: Session, current_user: User) -> LinuxDoBookContent:
    """Read the owned book using the same placement and storage rules as its HTTP API."""
    return render_rich_text_book(read_rich_text_book_inputs(book_id, session, current_user))
