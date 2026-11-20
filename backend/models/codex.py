"""Codex persistence tables."""
from typing import Any, Optional, List
from sqlmodel import Field, SQLModel, Relationship
from sqlalchemy import Column, Index, JSON, String, Text, UniqueConstraint, LargeBinary
import time
import socket
import uuid
import secrets


class CodexDailySummaryRun(SQLModel, table=True):
    __tablename__ = "codexdailysummaryrun"
    __table_args__ = {'extend_existing': True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    scope_key: str = Field(default="", index=True)
    user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    root_key: str = Field(default="", index=True)
    root_dir: str = Field(default="", index=True)
    summary_date: str = Field(default="", index=True)
    timezone: str = Field(default="Asia/Shanghai")
    provider: str = Field(default="", index=True)
    generated_by: str = Field(default="deepseek", index=True)
    model: str = Field(default="", index=True)
    prompt_version: str = Field(default="", index=True)
    force_requested: bool = Field(default=False, index=True)
    status: str = Field(default="pending", index=True)
    stage: str = Field(default="pending", index=True)
    stage_label: str = Field(default="等待中")
    thread_count: int = Field(default=0)
    turn_count: int = Field(default=0)
    user_message_count: int = Field(default=0)
    assistant_message_count: int = Field(default=0)
    summary_text: str = Field(default="")
    error_message: Optional[str] = Field(default=None)
    result_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    heartbeat_at: Optional[float] = Field(default=None, index=True)
    created_at: float = Field(default_factory=time.time, index=True)
    finished_at: Optional[float] = Field(default=None, index=True)
    updated_at: float = Field(default_factory=time.time)


class CodexDiaryImportRun(SQLModel, table=True):
    __tablename__ = "codexdiaryimportrun"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    diary_date: str = Field(default="", index=True)
    timezone: str = Field(default="Asia/Shanghai")
    scope_key: str = Field(default="", index=True)
    entry_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    entry_snapshot: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    confirm_duplicate: bool = Field(default=False, index=True)
    replace_existing: bool = Field(default=False, index=True)
    status: str = Field(default="pending", index=True)
    stage: str = Field(default="pending", index=True)
    stage_label: str = Field(default="等待中")
    source_thread_count: int = Field(default=0)
    source_turn_count: int = Field(default=0)
    source_user_message_count: int = Field(default=0)
    source_assistant_message_count: int = Field(default=0)
    created_note_count: int = Field(default=0)
    created_note_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    duplicate_note_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    error_message: Optional[str] = Field(default=None)
    result_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    heartbeat_at: Optional[float] = Field(default=None, index=True)
    created_at: float = Field(default_factory=time.time, index=True)
    finished_at: Optional[float] = Field(default=None, index=True)
    updated_at: float = Field(default_factory=time.time)


class CodexMaintenanceFeedback(SQLModel, table=True):
    __tablename__ = "codexmaintenancefeedback"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    status: str = Field(default="pending", index=True)
    source_kind: str = Field(default="", index=True)
    source_ref_id: str = Field(default="", index=True)
    source_date: str = Field(default="", index=True)
    stage: str = Field(default="", index=True)
    error_type: str = Field(default="", index=True)
    error_message: str = Field(default="")
    context_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    event_count: int = Field(default=1)
    consumer_run_id: Optional[str] = Field(default=None, index=True)
    first_event_at: float = Field(default_factory=time.time, index=True)
    last_event_at: float = Field(default_factory=time.time, index=True)
    consumed_at: Optional[float] = Field(default=None, index=True)
    compressed_at: Optional[float] = Field(default=None, index=True)
    created_at: float = Field(default_factory=time.time, index=True)
    updated_at: float = Field(default_factory=time.time)


class CodexTextCacheRoot(SQLModel, table=True):
    __tablename__ = "codextextcacheroot"
    __table_args__ = {"extend_existing": True}

    root_key: str = Field(primary_key=True)
    root_dir: str = Field(index=True)
    default_root_dir: str = Field(default="")
    state_db_path: str = Field(default="")
    session_index_path: str = Field(default="")
    global_state_path: str = Field(default="")
    workspace_roots: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    state_db_mtime_ns: Optional[int] = Field(default=None)
    state_db_size: Optional[int] = Field(default=None)
    session_index_mtime_ns: Optional[int] = Field(default=None)
    session_index_size: Optional[int] = Field(default=None)
    global_state_mtime_ns: Optional[int] = Field(default=None)
    global_state_size: Optional[int] = Field(default=None)
    refreshed_at: float = Field(default_factory=time.time)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class CodexTextCacheThread(SQLModel, table=True):
    __tablename__ = "codextextcachethread"
    __table_args__ = (
        UniqueConstraint("root_key", "thread_id", name="uq_codextextcachethread_root_thread"),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    root_key: str = Field(index=True)
    thread_id: str = Field(index=True)
    title: str = Field(default="")
    preview: Optional[str] = Field(default=None)
    cwd: Optional[str] = Field(default=None, index=True)
    original_cwd: Optional[str] = Field(default=None)
    rollout_path: Optional[str] = Field(default=None)
    created_at_source: Optional[float] = Field(default=None, index=True)
    updated_at_source: Optional[float] = Field(default=None, index=True)
    archived: bool = Field(default=False, index=True)
    project_label: str = Field(default="", index=True)
    project_secondary_label: Optional[str] = Field(default=None)
    workspace_root: Optional[str] = Field(default=None)
    rollout_mtime_ns: Optional[int] = Field(default=None)
    rollout_size: Optional[int] = Field(default=None)
    message_count: int = Field(default=0)
    user_message_count: int = Field(default=0)
    assistant_message_count: int = Field(default=0)
    refreshed_at: float = Field(default_factory=time.time)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class CodexTextCacheMessage(SQLModel, table=True):
    __tablename__ = "codextextcachemessage"
    __table_args__ = (
        UniqueConstraint("root_key", "thread_id", "seq", name="uq_codextextcachemessage_root_thread_seq"),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    root_key: str = Field(index=True)
    thread_id: str = Field(index=True)
    seq: int = Field(index=True)
    timestamp: Optional[str] = Field(default=None)
    role: str = Field(default="", index=True)
    phase: Optional[str] = Field(default=None, index=True)
    text: str = Field(default="")
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class CodexTextCacheTurn(SQLModel, table=True):
    __tablename__ = "codextextcacheturn"
    __table_args__ = (
        UniqueConstraint("root_key", "thread_id", "turn_index", name="uq_codextextcacheturn_root_thread_turn"),
        {"extend_existing": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    root_key: str = Field(index=True)
    thread_id: str = Field(index=True)
    turn_index: int = Field(index=True)
    user_seq: int = Field(default=0)
    assistant_seq: Optional[int] = Field(default=None)
    start_at: float = Field(default=0, index=True)
    end_at: float = Field(default=0, index=True)
    duration_seconds: float = Field(default=0)
    completed: bool = Field(default=False, index=True)
    preview: Optional[str] = Field(default=None)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)

