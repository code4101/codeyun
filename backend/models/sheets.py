"""Sheets persistence tables."""
from typing import Any, Optional, List
from sqlmodel import Field, SQLModel, Relationship
from sqlalchemy import Column, Index, JSON, String, Text, UniqueConstraint, LargeBinary
import time
import socket
import uuid
import secrets


_SHEET_DOCUMENT_ID_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz"


def generate_sheet_document_id(length: int = 12) -> str:
    return "".join(secrets.choice(_SHEET_DOCUMENT_ID_ALPHABET) for _ in range(length))


class SheetDocument(SQLModel, table=True):
    __tablename__ = "sheetdocument"
    __table_args__ = (
        UniqueConstraint("scope", "owner_type", "owner_key", "sheet_key", name="uq_sheetdocument_owner_locator"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=generate_sheet_document_id, primary_key=True)
    numeric_id: Optional[int] = Field(default=None, index=True, unique=True)
    legacy_id: Optional[str] = Field(default=None, index=True, unique=True)
    scope: str = Field(default="", index=True)
    owner_type: str = Field(default="", index=True)
    owner_key: str = Field(default="", index=True)
    sheet_key: str = Field(default="", index=True)
    title: str = Field(default="")
    engine: str = Field(default="handsontable", index=True)
    document_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    version: int = Field(default=1)
    owner_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    created_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    updated_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    deleted_at: Optional[float] = Field(default=None, index=True)
    deleted_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)


class SheetPageSnapshot(SQLModel, table=True):
    __tablename__ = "sheetpagesnapshot"
    __table_args__ = (
        UniqueConstraint(
            "sheet_id",
            "sheet_version",
            "sheet_updated_at",
            "workbook_id",
            "page",
            "page_size_key",
            "paginate_key",
            "include_workbook_context",
            name="uq_sheetpagesnapshot_lookup",
        ),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    sheet_id: str = Field(index=True)
    sheet_numeric_id: Optional[int] = Field(default=None, index=True)
    sheet_version: int = Field(index=True)
    sheet_updated_at: float = Field(index=True)
    workbook_id: int = Field(default=0, index=True)
    page: int = Field(default=1, index=True)
    page_size_key: int = Field(default=0, index=True)
    paginate_key: str = Field(default="", index=True)
    include_workbook_context: bool = Field(default=True, index=True)
    document_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    pagination_json: Optional[dict[str, Any]] = Field(default=None, sa_column=Column(JSON, nullable=True))
    workbook_items_json: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    parent_workbook_id: Optional[int] = Field(default=None, index=True)
    defined_names_context_json: Optional[dict[str, Any]] = Field(default=None, sa_column=Column(JSON, nullable=True))
    created_at: float = Field(default_factory=time.time, index=True)
    updated_at: float = Field(default_factory=time.time, index=True)


class WorkbookDocument(SQLModel, table=True):
    __tablename__ = "workbookdocument"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=generate_sheet_document_id, primary_key=True)
    numeric_id: Optional[int] = Field(default=None, index=True, unique=True)
    legacy_id: Optional[str] = Field(default=None, index=True, unique=True)
    title: str = Field(default="")
    owner_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    created_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    updated_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    deleted_at: Optional[float] = Field(default=None, index=True)
    deleted_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)


class WorkbookSheetLink(SQLModel, table=True):
    __tablename__ = "workbooksheetlink"
    __table_args__ = (
        UniqueConstraint("workbook_id", "sheet_id", name="uq_workbooksheetlink_workbook_sheet"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    workbook_id: str = Field(index=True)
    sheet_id: str = Field(index=True)
    order_index: int = Field(default=0, index=True)
    created_at: float = Field(default_factory=time.time)

