"""Settings persistence tables."""
from typing import Any, Optional, List
from sqlmodel import Field, SQLModel, Relationship
from sqlalchemy import Column, Index, JSON, String, Text, UniqueConstraint, LargeBinary
import time
import socket
import uuid
import secrets


class AppSetting(SQLModel, table=True):
    __table_args__ = {'extend_existing': True}
    key: str = Field(primary_key=True)
    value: dict = Field(default_factory=dict, sa_column=Column(JSON))
    updated_at: float = Field(default_factory=time.time)

