"""Git persistence tables."""
from typing import Any, Optional, List
from sqlmodel import Field, SQLModel, Relationship
from sqlalchemy import Column, Index, JSON, String, Text, UniqueConstraint, LargeBinary
import time
import socket
import uuid
import secrets


class GitReductionRun(SQLModel, table=True):
    __tablename__ = "gitreductionrun"
    __table_args__ = {'extend_existing': True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    entry_id: str = Field(index=True)
    cwd: str = Field(default="", index=True)
    provider: str = Field(default="", index=True)
    model: str = Field(default="", index=True)
    style: str = Field(default="summary")
    include_body: bool = Field(default=True)
    branch_factor: int = Field(default=10)
    auto_commit: bool = Field(default=False, index=True)
    add_all: bool = Field(default=True)
    status: str = Field(default="pending", index=True)
    repo_root: str = Field(default="")
    branch: str = Field(default="")
    source_unit_count: int = Field(default=0)
    source_unit_truncated_count: int = Field(default=0)
    estimated_level_count: int = Field(default=0)
    current_level_index: int = Field(default=0)
    current_level_chunk_count: int = Field(default=0)
    current_level_completed_chunk_count: int = Field(default=0)
    completed_chunk_count: int = Field(default=0)
    level_count: int = Field(default=0)
    node_count: int = Field(default=0)
    error_message: Optional[str] = Field(default=None)
    result_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    commit_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time)
    finished_at: Optional[float] = Field(default=None, index=True)
    updated_at: float = Field(default_factory=time.time)


class AutoGitCommitRun(SQLModel, table=True):
    __tablename__ = "autogitcommitrun"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    status: str = Field(default="pending", index=True)
    trigger_reason: str = Field(default="scheduled", index=True)
    run_date: str = Field(default="", index=True)
    stage: str = Field(default="pending", index=True)
    stage_label: str = Field(default="等待中")
    repo_count: int = Field(default=0)
    changed_repo_count: int = Field(default=0)
    committed_repo_count: int = Field(default=0)
    skipped_repo_count: int = Field(default=0)
    failed_repo_count: int = Field(default=0)
    result_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    error_message: Optional[str] = Field(default=None)
    queue_task_id: Optional[str] = Field(default=None, index=True)
    heartbeat_at: Optional[float] = Field(default=None, index=True)
    started_at: Optional[float] = Field(default=None, index=True)
    finished_at: Optional[float] = Field(default=None, index=True)
    created_at: float = Field(default_factory=time.time, index=True)
    updated_at: float = Field(default_factory=time.time)

