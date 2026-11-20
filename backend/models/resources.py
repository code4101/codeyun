"""Resources persistence tables."""
from typing import Any, Optional, List
from sqlmodel import Field, SQLModel, Relationship
from sqlalchemy import Column, Index, JSON, String, Text, UniqueConstraint, LargeBinary
import time
import socket
import uuid
import secrets


class DeviceFile(SQLModel, table=True):
    """
    Track a logical file on a device, even if it later moves, renames, or
    temporarily loses a concrete path match.
    """
    __tablename__ = "devicefile"
    __table_args__ = (
        UniqueConstraint("device_id", "absolute_path", name="uq_devicefile_device_path"),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    numeric_id: Optional[int] = Field(default=None, index=True, unique=True)
    device_id: str = Field(index=True)
    absolute_path: Optional[str] = Field(default=None, index=True)
    last_known_path: Optional[str] = Field(default=None, index=True)
    content_hash: Optional[str] = Field(default=None, index=True)
    hash_algorithm: str = Field(default="sha256")
    visual_hash: Optional[str] = Field(default=None)
    visual_hash_algorithm: str = Field(default="dhash-8")
    file_size: Optional[int] = Field(default=None, index=True)
    modified_at_ms: Optional[int] = Field(default=None, index=True)
    duration_ms: Optional[int] = Field(default=None, index=True)
    width_px: Optional[int] = Field(default=None)
    height_px: Optional[int] = Field(default=None)
    media_kind: Optional[str] = Field(default=None, index=True)
    mime_type: Optional[str] = Field(default=None)
    match_status: str = Field(default="matched", index=True)
    cover_path: Optional[str] = Field(default=None)
    cover_mime_type: Optional[str] = Field(default=None)
    cover_source: Optional[str] = Field(default=None, index=True)
    cover_updated_at: Optional[float] = None
    weight: int = Field(default=0)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    last_seen_at: Optional[float] = None
    hash_updated_at: Optional[float] = None
    visual_hash_updated_at: Optional[float] = None


class ResourceIdentity(SQLModel, table=True):
    __tablename__ = "resourceidentity"
    __table_args__ = (
        UniqueConstraint("resource_type", "legacy_pk", name="uq_resourceidentity_type_legacy"),
        {"extend_existing": True},
    )

    id: int = Field(primary_key=True)
    resource_type: str = Field(index=True)
    legacy_pk: str = Field(index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)

