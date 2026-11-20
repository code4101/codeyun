"""Access persistence tables."""
from typing import Any, Optional, List
from sqlmodel import Field, SQLModel, Relationship
from sqlalchemy import Column, Index, JSON, String, Text, UniqueConstraint, LargeBinary
import time
import socket
import uuid
import secrets

# --- User Models ---

class User(SQLModel, table=True):
    __table_args__ = {'extend_existing': True}
    id: Optional[int] = Field(default=None, primary_key=True)
    username: str = Field(index=True, unique=True)
    nickname: str = Field(default="")
    admin_note: str = Field(default="")
    email: Optional[str] = Field(default=None, index=True)
    phone: Optional[str] = Field(default=None, index=True)
    hashed_password: str
    password_plain: str = Field(default="未知")
    is_active: bool = Field(default=True)
    is_superuser: bool = Field(default=False)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class ServiceAccessToken(SQLModel, table=True):
    __tablename__ = "serviceaccesstoken"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    label: str = Field(default="未命名服务 Token", index=True)
    secret_hash: str = Field(index=True, unique=True)
    secret_encrypted: str = Field(default="", sa_column=Column(Text))
    masked_value: str = Field(default="")
    scopes: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    enabled: bool = Field(default=True, index=True)
    is_legacy: bool = Field(default=False, index=True)
    notes: str = Field(default="", sa_column=Column(Text))
    call_count: int = Field(default=0)
    last_used_at: Optional[float] = Field(default=None, index=True)
    created_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class FeatureAccessPolicy(SQLModel, table=True):
    __tablename__ = "featureaccesspolicy"
    __table_args__ = {'extend_existing': True}

    subject_key: str = Field(primary_key=True)
    subject_type: str = Field(index=True)
    subject_user_id: Optional[int] = Field(default=None, index=True)
    overrides: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    updated_by_user_id: Optional[int] = Field(default=None, index=True)


class ResourceAccessGrant(SQLModel, table=True):
    __tablename__ = "resourceaccessgrant"
    __table_args__ = (
        UniqueConstraint("resource_type", "resource_id", "subject_key", name="uq_resourceaccessgrant_resource_subject"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    resource_type: str = Field(index=True)
    resource_id: str = Field(index=True)
    subject_key: str = Field(index=True)
    subject_type: str = Field(index=True)
    subject_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    role: str = Field(default="viewer", index=True)
    # Explicit functions (view/download/edit/manage); NULL means the legacy role's mapping.
    capabilities: Optional[list[str]] = Field(default=None, sa_column=Column(JSON, nullable=True))
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    updated_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)

