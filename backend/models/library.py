"""Library persistence tables."""
from typing import Any, Optional, List
from sqlmodel import Field, SQLModel, Relationship
from sqlalchemy import Column, Index, JSON, String, Text, UniqueConstraint, LargeBinary
import time
import socket
import uuid
import secrets


class PdfDocument(SQLModel, table=True):
    __tablename__ = "pdfdocument"
    __table_args__ = (
        UniqueConstraint("owner_user_id", "source_device_id", "source_absolute_path", name="uq_pdfdocument_owner_source"),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    numeric_id: Optional[int] = Field(default=None, index=True, unique=True)
    legacy_id: Optional[str] = Field(default=None, index=True, unique=True)
    title: str = Field(default="")
    source_device_file_id: Optional[int] = Field(default=None, foreign_key="devicefile.id", index=True)
    source_entry_id: str = Field(default="", index=True)
    source_device_id: str = Field(default="", index=True)
    source_absolute_path: str = Field(default="", index=True)
    mime_type: str = Field(default="application/pdf", index=True)
    size_bytes: Optional[int] = Field(default=None, index=True)
    content_hash: Optional[str] = Field(default=None, index=True)
    hash_algorithm: str = Field(default="sha256")
    metadata_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    owner_user_id: int = Field(foreign_key="user.id", index=True)
    created_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    updated_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class PdfUserState(SQLModel, table=True):
    __tablename__ = "pdfuserstate"
    __table_args__ = (
        UniqueConstraint("pdf_document_id", "user_id", name="uq_pdfuserstate_document_user"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    pdf_document_id: str = Field(index=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    current_page: int = Field(default=1)
    zoom: str = Field(default="auto")
    sidebar_open: bool = Field(default=True)
    state_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class LibraryReadingState(SQLModel, table=True):
    __tablename__ = "libraryreadingstate"
    __table_args__ = (
        UniqueConstraint("resource_type", "resource_id", "user_id", name="uq_libraryreadingstate_resource_user"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    resource_type: str = Field(default="rich-text", index=True, max_length=40)
    resource_id: str = Field(index=True, max_length=160)
    user_id: int = Field(foreign_key="user.id", index=True)
    chapter_id: str = Field(default="", max_length=512)
    character_offset: int = Field(default=0)
    chapter_revision: str = Field(default="", max_length=128)
    state_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class LibraryQaConversation(SQLModel, table=True):
    """Personal reading conversation per book; revisions prevent cross-window overwrite."""
    __tablename__ = "libraryqaconversation"
    id: str = Field(primary_key=True, max_length=64)
    user_id: int = Field(foreign_key="user.id", index=True)
    resource_type: str = Field(max_length=40)
    resource_id: str = Field(index=True, max_length=300)
    turns: list[dict] = Field(default_factory=list, sa_column=Column(JSON))
    revision: int = Field(default=0)
    updated_at: float = Field(default_factory=time.time)


class LibraryReadingNote(SQLModel, table=True):
    """One personal notebook page per book/catalog scope; empty chapter means book."""
    __tablename__ = "libraryreadingnote"
    id: str = Field(primary_key=True, max_length=64)
    user_id: int = Field(foreign_key="user.id", index=True)
    resource_type: str = Field(max_length=40)
    resource_id: str = Field(index=True, max_length=160)
    chapter_id: str = Field(default="", max_length=512)
    content: str = Field(default="", sa_column=Column(Text))
    revision: int = Field(default=0)
    updated_at: float = Field(default_factory=time.time)


class LibraryAnnotation(SQLModel, table=True):
    __tablename__ = "libraryannotation"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "resource_type",
            "resource_id",
            "chapter_id",
            "id",
            name="uq_libraryannotation_user_resource_id",
        ),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    resource_type: str = Field(default="rich-text", index=True, max_length=40)
    resource_id: str = Field(index=True, max_length=160)
    chapter_id: str = Field(default="", index=True, max_length=512)
    kind: str = Field(default="highlight", index=True, max_length=24)
    color: str = Field(default="yellow", max_length=32)
    quote_text: str = Field(default="", sa_column=Column(Text))
    prefix_text: str = Field(default="", sa_column=Column(Text))
    suffix_text: str = Field(default="", sa_column=Column(Text))
    start_offset: int = Field(default=0)
    end_offset: int = Field(default=0)
    source_revision: str = Field(default="", max_length=128)
    comment_text: str = Field(default="", sa_column=Column(Text))
    position_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class LibraryBookAsset(SQLModel, table=True):
    __tablename__ = "librarybookasset"
    __table_args__ = (
        UniqueConstraint("owner_user_id", "source_kind", name="uq_librarybookasset_owner_source"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    resource_type: str = Field(default="rich-text", index=True, max_length=40)
    owner_user_id: int = Field(foreign_key="user.id", index=True)
    source_kind: str = Field(index=True, max_length=80)
    title: str = Field(default="", max_length=240)
    author: str = Field(default="", max_length=160)
    cover_color: str = Field(default="#315f53", max_length=32)
    metadata_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class LibraryBookPlacement(SQLModel, table=True):
    __tablename__ = "librarybookplacement"
    __table_args__ = (
        UniqueConstraint("book_asset_id", "user_id", name="uq_librarybookplacement_asset_user"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    book_asset_id: str = Field(foreign_key="librarybookasset.id", index=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    bookshelf_id: Optional[str] = Field(default=None, index=True)
    folder_id: Optional[str] = Field(default=None, index=True)
    shelf_index: int = Field(default=0, index=True)
    position_index: int = Field(default=0, index=True)
    orientation: str = Field(default="spine_vertical", max_length=32)
    article_reading_mode: Optional[str] = Field(default=None, max_length=16)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class PdfLibraryBookshelf(SQLModel, table=True):
    __tablename__ = "pdflibrarybookshelf"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_pdflibrarybookshelf_user_name"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    name: str = Field(default="", max_length=80)
    sort_index: int = Field(default=0, index=True)
    logical_page_target_characters: int = Field(default=1600)
    article_reading_mode: str = Field(default="scroll", max_length=16)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class PdfBookshelfViewSetting(SQLModel, table=True):
    __tablename__ = "pdfbookshelfviewsetting"
    __table_args__ = (
        UniqueConstraint("bookshelf_id", "user_id", name="uq_pdfbookshelfviewsetting_bookshelf_user"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    bookshelf_id: str = Field(foreign_key="pdflibrarybookshelf.id", index=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    thickness_scale: float = Field(default=1.0)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class PdfBookshelfPlacement(SQLModel, table=True):
    __tablename__ = "pdfbookshelfplacement"
    __table_args__ = (
        UniqueConstraint("pdf_document_id", "user_id", name="uq_pdfbookshelfplacement_document_user"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    pdf_document_id: str = Field(index=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    bookshelf_id: Optional[str] = Field(default=None, index=True)
    folder_id: Optional[str] = Field(default=None, index=True)
    shelf_index: int = Field(default=0, index=True)
    position_index: int = Field(default=0, index=True)
    orientation: str = Field(default="spine_vertical", max_length=32)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class LibraryFolder(SQLModel, table=True):
    __tablename__ = "libraryfolder"
    __table_args__ = (
        UniqueConstraint("bookshelf_id", "owner_user_id", "name", name="uq_libraryfolder_shelf_owner_name"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    owner_user_id: int = Field(foreign_key="user.id", index=True)
    bookshelf_id: str = Field(foreign_key="pdflibrarybookshelf.id", index=True)
    name: str = Field(default="资料夹", max_length=80)
    color_override: Optional[str] = Field(default=None, max_length=32)
    min_thickness_mm: Optional[float] = Field(default=None)
    fixed_thickness_mm: Optional[float] = Field(default=None)
    shelf_index: int = Field(default=0, index=True)
    position_index: int = Field(default=0, index=True)
    orientation: str = Field(default="spine_vertical", max_length=32)
    metadata_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class PdfPageNote(SQLModel, table=True):
    __tablename__ = "pdfpagenote"
    __table_args__ = (
        UniqueConstraint("pdf_document_id", "user_id", "page_number", name="uq_pdfpagenote_document_user_page"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    pdf_document_id: str = Field(index=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    page_number: int = Field(index=True)
    content_html: str = Field(default="", sa_column=Column(Text))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)

