"""Devices persistence tables."""
from typing import Any, Optional, List
from sqlmodel import Field, SQLModel, Relationship
from sqlalchemy import Column, Index, JSON, String, Text, UniqueConstraint, LargeBinary
import time
import socket
import uuid
import secrets

# Removed global Device table as it is no longer used.
# UserDevice now contains all necessary information for connection and configuration.

class UserDevice(SQLModel, table=True):
    """
    User-owned connection entry to a device.
    Multiple entries may point at the same physical device_id.
    """
    __tablename__ = "userdeviceentry"
    __table_args__ = {'extend_existing': True}

    entry_id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    device_id: str = Field(index=True)

    name: str
    mode: str = Field(default="remote", index=True)  # 'local' or 'remote'
    server_url: Optional[str] = Field(
        default=None,
        sa_column=Column("url", String, nullable=True),
    )
    token: str

    is_active: bool = Field(default=True)
    order_index: int = Field(default=0)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)

