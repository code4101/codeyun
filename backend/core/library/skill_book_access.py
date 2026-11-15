"""Stable local-skill-book identity, placement bootstrap and permission boundary.

Existing lazy creation/commit order and owner-only management are preserved.
Scanning caches and HTTP rendering stay with their current owners."""
from __future__ import annotations

import time
from typing import Literal
from fastapi import HTTPException
from sqlmodel import Session, select
from backend.core.library.identity import ensure_library_asset_identity
from backend.models import LibraryBookAsset, LibraryBookPlacement, PdfBookshelfPlacement, PdfLibraryBookshelf, User
from backend.core.library.resource_access import resolve_bookshelf_resource_access

SKILL_BOOK_ASSET_ID = "skill-book:local-skills"


SKILL_BOOK_TITLE = "本地 Skill 手册"


SKILL_BOOK_AUTHOR = "CodeYun"


LOCAL_SKILL_BOOK_OWNER_USERNAME = "code4101"


DEFAULT_SKILL_BOOK_PAGE_FORMAT = "A4"


def ensure_local_skill_book_asset(
    session: Session,
) -> tuple[LibraryBookAsset, LibraryBookPlacement, PdfLibraryBookshelf, User]:
    owner = session.exec(
        select(User).where(User.username == LOCAL_SKILL_BOOK_OWNER_USERNAME)
    ).first()
    if owner is None or owner.id is None:
        raise HTTPException(status_code=404, detail="Local skill book not found")

    asset = session.get(LibraryBookAsset, SKILL_BOOK_ASSET_ID)
    now = time.time()
    changed = False
    if asset is None:
        asset = LibraryBookAsset(
            id=SKILL_BOOK_ASSET_ID,
            resource_type="skill-book",
            owner_user_id=owner.id,
            source_kind="local-skills",
            title=SKILL_BOOK_TITLE,
            author=SKILL_BOOK_AUTHOR,
            cover_color="#315f53",
            metadata_json={"page_format": DEFAULT_SKILL_BOOK_PAGE_FORMAT},
            created_at=now,
            updated_at=now,
        )
        session.add(asset)
        ensure_library_asset_identity(session, asset)
        changed = True
    elif bool((asset.metadata_json or {}).get("library_hidden")):
        raise HTTPException(status_code=404, detail="Local skill book not found")

    shelves = list(session.exec(
        select(PdfLibraryBookshelf)
        .where(PdfLibraryBookshelf.user_id == owner.id)
        .order_by(PdfLibraryBookshelf.sort_index, PdfLibraryBookshelf.created_at)
    ).all())
    if not shelves:
        for sort_index, name in enumerate(("1", "2", "4", "5")):
            session.add(PdfLibraryBookshelf(
                user_id=owner.id,
                name=name,
                sort_index=sort_index,
                created_at=now,
                updated_at=now,
            ))
        changed = True
        session.flush()
        shelves = list(session.exec(
            select(PdfLibraryBookshelf)
            .where(PdfLibraryBookshelf.user_id == owner.id)
            .order_by(PdfLibraryBookshelf.sort_index, PdfLibraryBookshelf.created_at)
        ).all())
    default_shelf = shelves[0]

    placement = session.exec(
        select(LibraryBookPlacement)
        .where(LibraryBookPlacement.book_asset_id == asset.id)
        .where(LibraryBookPlacement.user_id == owner.id)
    ).first()
    if placement is None:
        pdf_positions = session.exec(
            select(PdfBookshelfPlacement.position_index)
            .where(PdfBookshelfPlacement.user_id == owner.id)
            .where(PdfBookshelfPlacement.bookshelf_id == default_shelf.id)
            .where(PdfBookshelfPlacement.shelf_index == 0)
        ).all()
        dynamic_positions = session.exec(
            select(LibraryBookPlacement.position_index)
            .where(LibraryBookPlacement.user_id == owner.id)
            .where(LibraryBookPlacement.bookshelf_id == default_shelf.id)
            .where(LibraryBookPlacement.shelf_index == 0)
        ).all()
        placement = LibraryBookPlacement(
            book_asset_id=asset.id,
            user_id=owner.id,
            bookshelf_id=default_shelf.id,
            shelf_index=0,
            position_index=max([*pdf_positions, *dynamic_positions], default=-1) + 1,
            orientation="spine_vertical",
            created_at=now,
            updated_at=now,
        )
        session.add(placement)
        changed = True
    if changed:
        session.commit()
        session.refresh(asset)
        session.refresh(placement)
    shelf = session.get(PdfLibraryBookshelf, placement.bookshelf_id) or default_shelf
    return asset, placement, shelf, owner


def get_local_skill_book_context(
    session: Session,
    current_user: User,
    *,
    bookshelf_id: str | None = None,
    required_role: Literal["viewer", "manager"] = "viewer",
) -> tuple[LibraryBookAsset, LibraryBookPlacement, PdfLibraryBookshelf, User, Literal["viewer", "manager"]]:
    asset, placement, shelf, owner = ensure_local_skill_book_asset(session)
    if bookshelf_id is not None and placement.bookshelf_id != bookshelf_id:
        raise HTTPException(status_code=404, detail="Local skill book not found")
    access = resolve_bookshelf_resource_access(session, shelf, current_user)
    role: Literal["viewer", "manager"] = "manager" if current_user.id == owner.id else "viewer"
    if current_user.id != owner.id and not access.capabilities.can_read:
        raise HTTPException(status_code=404, detail="Local skill book not found")
    if required_role == "manager" and current_user.id != owner.id:
        raise HTTPException(status_code=403, detail="没有该动态书本的管理权限")
    return asset, placement, shelf, owner, role
