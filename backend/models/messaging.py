"""Messaging persistence tables."""
from typing import Any, Optional, List
from sqlmodel import Field, SQLModel, Relationship
from sqlalchemy import Column, Index, JSON, String, Text, UniqueConstraint, LargeBinary
import time
import socket
import uuid
import secrets


class MobileSmsMessage(SQLModel, table=True):
    __tablename__ = "mobilesmsmessage"
    __table_args__ = (
        UniqueConstraint("device_id", "sms_id", name="uq_mobilesmsmessage_device_sms"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    device_id: str = Field(index=True)
    sms_id: str = Field(index=True)
    thread_id: str = Field(default="", index=True)
    address: str = Field(default="", index=True)
    person: str = Field(default="")
    body: str = Field(default="", sa_column=Column(Text))
    date_ms: int = Field(default=0, index=True)
    date_sent_ms: Optional[int] = Field(default=None, index=True)
    message_type: str = Field(default="inbox", index=True)
    read: Optional[bool] = Field(default=None, index=True)
    seen: Optional[bool] = Field(default=None, index=True)
    status: Optional[int] = Field(default=None, index=True)
    service_center: str = Field(default="")
    subscription_id: Optional[int] = Field(default=None, index=True)
    sim_slot_index: Optional[int] = Field(default=None, index=True)
    sim_display_name: str = Field(default="")
    sim_carrier_name: str = Field(default="")
    raw_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    source: str = Field(default="android", index=True)
    first_seen_at: float = Field(default_factory=time.time, index=True)
    last_seen_at: float = Field(default_factory=time.time, index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class WeChatMoment(SQLModel, table=True):
    """Durable CodeYun projection of a WeChat Moments timeline item."""

    __tablename__ = "wechatmoment"
    __table_args__ = (
        UniqueConstraint("account_key", "moment_id", name="uq_wechatmoment_account_moment"),
        Index("ix_wechatmoment_account_published", "account_key", "published_at"),
        {"extend_existing": True},
    )

    id: str = Field(primary_key=True)
    device_id: str = Field(default="", index=True)
    account_key: str = Field(index=True)
    moment_id: str = Field(index=True)
    source_tid: str = Field(default="")
    author_username: str = Field(default="", index=True)
    author_nickname: str = Field(default="", index=True)
    published_at: int = Field(default=0, index=True)
    content_available: bool = Field(default=False, index=True)
    content_type: int = Field(default=0, index=True)
    content_text: str = Field(default="", sa_column=Column(Text))
    title: str = Field(default="", sa_column=Column(Text))
    description: str = Field(default="", sa_column=Column(Text))
    content_url: str = Field(default="", sa_column=Column(Text))
    location_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    media_json: list = Field(default_factory=list, sa_column=Column(JSON))
    likes_json: list = Field(default_factory=list, sa_column=Column(JSON))
    comments_json: list = Field(default_factory=list, sa_column=Column(JSON))
    source_archive_path: str = Field(default="")
    source_content_hash: str = Field(default="", index=True)
    source_is_read: Optional[bool] = Field(default=None, index=True)
    source_last_read_at: Optional[int] = Field(default=None, index=True)
    first_seen_at: float = Field(default_factory=time.time, index=True)
    last_seen_at: float = Field(default_factory=time.time, index=True)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time, index=True)

