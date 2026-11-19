"""Revision-aware sheet read caches, shared by request and maintenance callers.

This module alone owns the process-local JSON LRU and lock, and the database
page-snapshot read/store/invalidate/prune policy. SheetDocument remains the
source of truth; SheetPageSnapshot is a disposable projection in the caller's
database. Authorization and workbook/attendance projection belong to callers.
Importing this provider starts no worker and opens no database connection.

JSON reads retain the existing 300-second/3-document bound and shallow-copy
contract. The lock protects LRU bookkeeping, not database IO or single-flight
loading. Page snapshots retain at most 16 entries per sheet's current revision;
attendance sheets bypass them. Invalidation joins the caller's write transaction;
store flushes and commits the supplied session as before. Callers still own
rollback on failure and must pass the current persisted document revision.
"""
from __future__ import annotations

from collections import OrderedDict
import threading
import time
from typing import Any, Optional

from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import attributes
from sqlmodel import Session, delete, select

from backend.core.notes.sheet_document import DEFAULT_NOTE_SHEET_PAGE_SIZE, _normalize_sheet_text
from backend.models import SheetDocument, SheetPageSnapshot, WorkbookDocument


NOTE_SHEET_DOCUMENT_JSON_CACHE_TTL_SECONDS = 300
NOTE_SHEET_DOCUMENT_JSON_CACHE_MAX_ITEMS = 3
NOTE_SHEET_PAGE_SNAPSHOT_MAX_ITEMS_PER_SHEET = 16
_NOTE_SHEET_DOCUMENT_JSON_CACHE_LOCK = threading.RLock()
_NOTE_SHEET_DOCUMENT_JSON_CACHE: OrderedDict[str, tuple[int, float, float, dict[str, Any]]] = OrderedDict()


class NoteSheetPaginationResponse(BaseModel):
    page: int = 1
    page_size: int = DEFAULT_NOTE_SHEET_PAGE_SIZE
    total_rows: int = 0
    unfiltered_total_rows: Optional[int] = None
    page_count: int = 1
    row_offset: int = 0
    loaded_row_count: int = 0
    row_indexes: Optional[list[int]] = None


def _sheet_document_json_cache_key(document: SheetDocument) -> str:
    return str(document.id)


def get_cached_sheet_document_json(session: Session, document: SheetDocument) -> dict[str, Any]:
    """Read by sheet id/revision, returning a shallow copy without committing.

    The caller authorizes access first. On a miss, refresh the ORM document's
    committed JSON value without marking it dirty; failed reads are not cached.
    """
    key = _sheet_document_json_cache_key(document)
    version = int(document.version or 1)
    updated_at = float(document.updated_at or 0)
    now = time.monotonic()
    with _NOTE_SHEET_DOCUMENT_JSON_CACHE_LOCK:
        cached = _NOTE_SHEET_DOCUMENT_JSON_CACHE.get(key)
        if cached is not None:
            cached_version, cached_updated_at, cached_at, cached_document = cached
            if (
                cached_version == version
                and cached_updated_at == updated_at
                and now - cached_at <= NOTE_SHEET_DOCUMENT_JSON_CACHE_TTL_SECONDS
            ):
                _NOTE_SHEET_DOCUMENT_JSON_CACHE.move_to_end(key)
                return dict(cached_document)
            _NOTE_SHEET_DOCUMENT_JSON_CACHE.pop(key, None)

    document_json = session.exec(
        select(SheetDocument.document_json).where(SheetDocument.id == document.id)
    ).first()
    normalized_document = dict(document_json or {})
    attributes.set_committed_value(document, "document_json", normalized_document)
    with _NOTE_SHEET_DOCUMENT_JSON_CACHE_LOCK:
        _NOTE_SHEET_DOCUMENT_JSON_CACHE[key] = (version, updated_at, now, dict(normalized_document))
        _NOTE_SHEET_DOCUMENT_JSON_CACHE.move_to_end(key)
        while len(_NOTE_SHEET_DOCUMENT_JSON_CACHE) > NOTE_SHEET_DOCUMENT_JSON_CACHE_MAX_ITEMS:
            _NOTE_SHEET_DOCUMENT_JSON_CACHE.popitem(last=False)
    return dict(normalized_document)


def _sheet_page_snapshot_page_size_key(page_size: int | None) -> int:
    return int(page_size or 0)


def _sheet_page_snapshot_paginate_key(paginate: bool | None) -> str:
    if paginate is True:
        return "true"
    if paginate is False:
        return "false"
    return ""


def _sheet_page_snapshot_workbook_id(workbook: WorkbookDocument | None) -> int:
    if workbook is None:
        return 0
    return int(workbook.numeric_id or 0)


def is_sheet_page_snapshot_enabled(document: SheetDocument) -> bool:
    """Attendance projections remain live; other sheets may cache pages."""
    return _normalize_sheet_text(document.sheet_key) != "attendance"


def invalidate_sheet_page_snapshots(session: Session, document: SheetDocument) -> None:
    """Drop derived page projections after the authoritative sheet changes."""

    if not is_sheet_page_snapshot_enabled(document):
        return
    session.exec(
        delete(SheetPageSnapshot).where(
            SheetPageSnapshot.sheet_id == str(document.id),
        )
    )


def _prune_sheet_page_snapshots(session: Session, document: SheetDocument) -> None:
    """Keep only bounded snapshots for the sheet's current persisted revision."""

    sheet_id = str(document.id)
    current_version = int(document.version or 1)
    current_updated_at = float(document.updated_at or 0.0)
    session.exec(
        delete(SheetPageSnapshot).where(
            SheetPageSnapshot.sheet_id == sheet_id,
            or_(
                SheetPageSnapshot.sheet_version != current_version,
                SheetPageSnapshot.sheet_updated_at != current_updated_at,
            ),
        )
    )
    current_snapshot_ids = list(
        session.exec(
            select(SheetPageSnapshot.id)
            .where(
                SheetPageSnapshot.sheet_id == sheet_id,
                SheetPageSnapshot.sheet_version == current_version,
                SheetPageSnapshot.sheet_updated_at == current_updated_at,
            )
            .order_by(SheetPageSnapshot.updated_at.desc(), SheetPageSnapshot.id.desc())
        ).all()
    )
    overflow_ids = [
        snapshot_id
        for snapshot_id in current_snapshot_ids[NOTE_SHEET_PAGE_SNAPSHOT_MAX_ITEMS_PER_SHEET:]
        if snapshot_id is not None
    ]
    if overflow_ids:
        session.exec(delete(SheetPageSnapshot).where(SheetPageSnapshot.id.in_(overflow_ids)))


def get_sheet_page_snapshot(
    session: Session,
    document: SheetDocument,
    *,
    workbook: WorkbookDocument | None,
    page: int,
    page_size: int | None,
    paginate: bool | None,
    include_workbook_context: bool,
) -> SheetPageSnapshot | None:
    """Return the exact persisted revision and page/workbook-context variant.

    Authorization and response assembly stay with the caller; a cache hit does
    not grant access to a sheet or reuse another caller's permission projection.
    """
    if not is_sheet_page_snapshot_enabled(document):
        return None
    return session.exec(
        select(SheetPageSnapshot).where(
            SheetPageSnapshot.sheet_id == str(document.id),
            SheetPageSnapshot.sheet_version == int(document.version or 1),
            SheetPageSnapshot.sheet_updated_at == float(document.updated_at or 0.0),
            SheetPageSnapshot.workbook_id == _sheet_page_snapshot_workbook_id(workbook),
            SheetPageSnapshot.page == int(page or 1),
            SheetPageSnapshot.page_size_key == _sheet_page_snapshot_page_size_key(page_size),
            SheetPageSnapshot.paginate_key == _sheet_page_snapshot_paginate_key(paginate),
            SheetPageSnapshot.include_workbook_context == bool(include_workbook_context),
        )
    ).first()


def store_sheet_page_snapshot(
    session: Session,
    document: SheetDocument,
    *,
    workbook: WorkbookDocument | None,
    page: int,
    page_size: int | None,
    paginate: bool | None,
    include_workbook_context: bool,
    payload: dict[str, Any],
) -> None:
    """Store an eligible page, prune stale/overflow rows, and commit the session.

    A payload without pagination is skipped. Errors propagate for caller-owned rollback;
    this provider neither schedules a rebuild nor substitutes stale revisions.
    """
    if not is_sheet_page_snapshot_enabled(document):
        return
    pagination = payload.get("pagination")
    if pagination is None:
        return

    now = time.time()
    snapshot = get_sheet_page_snapshot(
        session,
        document,
        workbook=workbook,
        page=page,
        page_size=page_size,
        paginate=paginate,
        include_workbook_context=include_workbook_context,
    )
    if snapshot is None:
        snapshot = SheetPageSnapshot(
            sheet_id=str(document.id),
            sheet_numeric_id=int(document.numeric_id) if document.numeric_id is not None else None,
            sheet_version=int(document.version or 1),
            sheet_updated_at=float(document.updated_at or 0.0),
            workbook_id=_sheet_page_snapshot_workbook_id(workbook),
            page=int(page or 1),
            page_size_key=_sheet_page_snapshot_page_size_key(page_size),
            paginate_key=_sheet_page_snapshot_paginate_key(paginate),
            include_workbook_context=bool(include_workbook_context),
            created_at=now,
            updated_at=now,
        )
    snapshot.document_json = dict(payload.get("document_json") or {})
    snapshot.pagination_json = (
        pagination.model_dump()
        if isinstance(pagination, NoteSheetPaginationResponse)
        else dict(pagination)
        if isinstance(pagination, dict)
        else None
    )
    snapshot.workbook_items_json = [
        item.model_dump() if hasattr(item, "model_dump") else dict(item)
        for item in (payload.get("workbook_items") or [])
        if hasattr(item, "model_dump") or isinstance(item, dict)
    ]
    snapshot.parent_workbook_id = payload.get("parent_workbook_id")
    snapshot.defined_names_context_json = (
        dict(payload.get("defined_names_context"))
        if isinstance(payload.get("defined_names_context"), dict)
        else None
    )
    snapshot.updated_at = now
    session.add(snapshot)
    session.flush()
    _prune_sheet_page_snapshots(session, document)
    session.commit()
