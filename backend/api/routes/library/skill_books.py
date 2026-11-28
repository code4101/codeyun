"""Replaceable skill-book HTTP adapter; scan state and jobs belong to core."""
from __future__ import annotations
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlmodel import Session
from backend.models import User
from backend.db import get_session
from backend.core.access.auth import get_current_active_user
from backend.core.services.gateway_snapshots import accepts_local_gateway_snapshot, uses_safe_json_numbers
from backend.core.library import skill_book_management as management
from backend.core.library.skill_book_management import (
    SkillBookPageFormatOption,
    SkillBookChapter,
    SkillBookSkill,
    SkillBookPlacementPayload,
    SkillBookCatalog,
    SkillBookPlacementUpdate,
    SkillBookTranslationPayload,
    SkillBookChapterContent,
    SkillBookTranslationSyncPayload,
    SkillBookReadingStatePayload,
    SkillBookReadingStateUpdate,
    SkillBookMetadataUpdate,
    _asset_page_format,
    _normalize_page_format,
    _page_format_options,
    _page_capacity,
    _skills_root,
    _read_markdown,
    _split_frontmatter,
    _markdown_title,
    _chapter_id,
    _file_created_at,
    _character_width_units,
    _estimate_markdown_reading_units,
    _chapter_payload,
    _scan_skill_book,
    _skill_book_source_signature,
    _scan_skill_book_cached,
    _reading_page,
    _get_reading_state,
    _serialize_reading_state,
    run_skill_book_translation_local_job_payload,
    SKILL_BOOK_ASSET_ID,
    SKILL_BOOK_ID,
    _ensure_local_skill_book_asset,
    _get_local_skill_book_context,
)

router = APIRouter()
SKILL_BOOK_READING_MEDIA_TYPE = "application/vnd.codeyun.skill-book-reading-snapshot+json"
SKILL_BOOK_READING_MAX_BYTES = 64 * 1024

def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"

@router.get("/local/catalog", response_model=SkillBookCatalog)
def get_local_skill_book_catalog(
    response: Response,
    bookshelf_id: str = Query(...),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
) -> SkillBookCatalog:
    """读取已授权书柜的技能目录；目录扫描缓存由共享业务提供方持有。"""
    _no_store(response)
    return management.get_local_skill_book_catalog(bookshelf_id, session, current_user)


@router.delete("/local", status_code=204)
def delete_local_skill_book(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
) -> Response:
    management.delete_local_skill_book(session, current_user)
    return Response(status_code=204)


@router.get("/local/chapters/{chapter_id}", response_model=SkillBookChapterContent)
def get_local_skill_book_chapter(
    chapter_id: str,
    response: Response,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
) -> SkillBookChapterContent:
    _no_store(response)
    return management.get_local_skill_book_chapter(chapter_id, session, current_user)


@router.post("/local/translations/sync", response_model=SkillBookTranslationSyncPayload)
def sync_local_skill_book_translations(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
) -> SkillBookTranslationSyncPayload:
    return management.sync_local_skill_book_translations(session, current_user)


@router.get("/local/my-state", response_model=SkillBookReadingStatePayload)
def get_local_skill_book_reading_state(
    response: Response,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
    *,
    request: Request = None,
) -> SkillBookReadingStatePayload | Response:
    _no_store(response)
    # A hot-reloaded adapter can precede the next release of the stateful core.
    reader = getattr(management, "get_local_skill_book_reading_inputs", None)
    if reader is None or request is None or not accepts_local_gateway_snapshot(request, SKILL_BOOK_READING_MEDIA_TYPE):
        return management.get_local_skill_book_reading_state(session, current_user)
    state, chapter, page_format, page_capacity_units = reader(session, current_user)
    inputs = {
        "book_id": SKILL_BOOK_ID,
        "pagination_version": management.SKILL_BOOK_PAGINATION_VERSION,
        "page_format": page_format,
        "page_capacity_units": page_capacity_units,
        "anchor": {
            "chapter_id": chapter.id,
            "character_count": chapter.character_count,
            "book_character_start": chapter.book_character_start,
            "character_offset": state.character_offset,
            "chapter_revision": state.chapter_revision,
            "updated_at": state.updated_at,
        } if chapter is not None and state is not None else None,
    }
    # Check the combined character position as well as each individual value.
    position_bound = chapter.book_character_start + chapter.character_count + 1 if chapter is not None else 1
    if uses_safe_json_numbers(inputs) and uses_safe_json_numbers(position_bound):
        snapshot = JSONResponse(inputs, media_type=SKILL_BOOK_READING_MEDIA_TYPE, headers=dict(response.headers))
        if len(snapshot.body) <= SKILL_BOOK_READING_MAX_BYTES:
            return snapshot
    return management.render_skill_book_reading_state(
        state, chapter, page_format=page_format, page_capacity_units=page_capacity_units,
    )


@router.put("/local/my-state", response_model=SkillBookReadingStatePayload)
def update_local_skill_book_reading_state(
    payload: SkillBookReadingStateUpdate,
    response: Response,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
) -> SkillBookReadingStatePayload:
    _no_store(response)
    return management.update_local_skill_book_reading_state(payload, session, current_user)


@router.put("/local/metadata", response_model=SkillBookCatalog)
def update_local_skill_book_metadata(
    payload: SkillBookMetadataUpdate,
    response: Response,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
) -> SkillBookCatalog:
    _no_store(response)
    return management.update_local_skill_book_metadata(payload, session, current_user)


@router.put("/local/placement", response_model=SkillBookPlacementPayload)
def update_local_skill_book_placement(
    payload: SkillBookPlacementUpdate,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_active_user),
) -> SkillBookPlacementPayload:
    return management.update_local_skill_book_placement(payload, session, current_user)
