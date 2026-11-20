"""Sealed Docs persistence tables."""
from typing import Any, Optional, List
from sqlmodel import Field, SQLModel, Relationship
from sqlalchemy import Column, Index, JSON, String, Text, UniqueConstraint, LargeBinary
import time
import socket
import uuid
import secrets


# --- Sealed Docs ---

class SealedDoc(SQLModel, table=True):
    """Sensitive Markdown kept out of notes, search, vectors and AI flows."""
    __tablename__ = "sealeddoc"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    slug: str = Field(index=True, unique=True)
    title: str = Field(default="")
    content_encrypted: str = Field(default="", sa_column=Column(Text))
    owner_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class SealedDocPickupCode(SQLModel, table=True):
    """One-shot, time-limited pickup code; only the sha256 is stored."""
    __tablename__ = "sealeddocpickupcode"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    doc_id: str = Field(foreign_key="sealeddoc.id", index=True)
    code_hash: str = Field(index=True, unique=True)
    note: str = Field(default="")
    created_by: str = Field(default="")
    created_at: float = Field(default_factory=time.time)
    expires_at: float = Field(index=True)
    used_at: Optional[float] = Field(default=None)
    used_ip: str = Field(default="")
    revoked_at: Optional[float] = Field(default=None)

