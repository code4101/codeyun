"""Shared session-query, workload and daily-summary protocol models.

HTTP adapters on host and device paths use these same classes. They carry no
session-cache state, execute no summary jobs and import no transport or runtime.
Business operations and persistence remain in core.codex.sessions.
"""
from __future__ import annotations

from typing import Literal
from pydantic import BaseModel


class CodexThreadSummary(BaseModel):
    id: str
    title: str
    preview: str | None = None
    cwd: str | None = None
    original_cwd: str | None = None
    rollout_path: str | None = None
    created_at: float | int | None = None
    updated_at: float | int | None = None
    archived: bool = False
    project_label: str
    project_secondary_label: str | None = None
    workspace_root: str | None = None

class CodexProjectGroup(BaseModel):
    key: str
    label: str
    secondary_label: str | None = None
    cwd: str | None = None
    workspace_root: str | None = None
    thread_count: int
    archived_thread_count: int = 0
    latest_updated_at: float | int | None = None
    threads: list[CodexThreadSummary]

class CodexOverviewResponse(BaseModel):
    root_dir: str
    default_root_dir: str
    state_db_path: str
    session_index_path: str
    global_state_path: str
    total_groups: int
    total_threads: int
    archived_threads: int
    groups: list[CodexProjectGroup]
    thread_offset: int = 0
    thread_limit: int | None = None
    returned_threads: int = 0
    has_more: bool = False

class CodexThreadMessage(BaseModel):
    seq: int
    timestamp: str | None = None
    role: Literal["user", "assistant"]
    phase: str | None = None
    text: str

class CodexThreadDetailSummary(CodexThreadSummary):
    group_key: str
    group_label: str
    group_secondary_label: str | None = None

class CodexThreadDetailResponse(BaseModel):
    root_dir: str
    thread: CodexThreadDetailSummary
    message_count: int
    user_message_count: int
    assistant_message_count: int
    messages: list[CodexThreadMessage]

class CodexThreadMessageImage(BaseModel):
    index: int
    type: str
    image_url: str

class CodexThreadMessageImagesResponse(BaseModel):
    root_dir: str
    thread_id: str
    message_seq: int
    images: list[CodexThreadMessageImage]

class CodexWorkloadTurn(BaseModel):
    id: str
    thread_id: str | None = None
    turn_index: int | None = None
    thread_title: str | None = None
    project_label: str | None = None
    project_secondary_label: str | None = None
    workspace_root: str | None = None
    group_key: str | None = None
    group_label: str | None = None
    user_seq: int | None = None
    assistant_seq: int | None = None
    start_at: float
    end_at: float
    duration_seconds: float
    completed: bool = False
    preview: str | None = None

class CodexWorkloadSegment(BaseModel):
    start_at: float
    end_at: float
    duration_seconds: float
    concurrency: int

class CodexWorkloadResponse(BaseModel):
    root_dir: str
    total_threads: int
    total_turns: int
    returned_turns: int = 0
    summarized_turns: int = 0
    skipped_threads: int = 0
    max_concurrency: int = 0
    time_range_start: float | None = None
    time_range_end: float | None = None
    day_seconds: dict[str, float] = {}
    turns: list[CodexWorkloadTurn]
    segments: list[CodexWorkloadSegment]

class CodexDailySummaryGenerateRequest(BaseModel):
    date: str
    root_dir: str | None = None
    model: str | None = None

class CodexDailySummaryThread(BaseModel):
    thread_id: str
    title: str
    project_label: str
    project_secondary_label: str | None = None
    workspace_root: str | None = None
    source_entry_id: str | None = None
    source_device_name: str | None = None
    source_root_dir: str | None = None
    start_at: float
    end_at: float
    turn_count: int
    user_message_count: int
    assistant_message_count: int
    preview: str | None = None

class CodexDailySummaryTypeItem(BaseModel):
    key: str
    label: str
    color: str | None = None
    order: int
    builtin: bool = False

class CodexDailySummaryResponse(BaseModel):
    root_dir: str
    date: str
    timezone: str
    generated_at: str | None = None
    generated_by: Literal["openai", "deepseek", "codex_cli", "empty"]
    model: str | None = None
    prompt_version: str
    summary_text: str
    thread_count: int
    turn_count: int
    user_message_count: int
    assistant_message_count: int
    threads: list[CodexDailySummaryThread]
    type_items: list[CodexDailySummaryTypeItem] = []

class CodexDailySummaryRunRequest(CodexDailySummaryGenerateRequest):
    force: bool = False

class CodexDailySummaryRunRead(BaseModel):
    id: str
    root_dir: str
    date: str
    timezone: str
    provider: str
    generated_by: str
    model: str | None = None
    prompt_version: str
    force_requested: bool = False
    reused_existing_run: bool = False
    status: str
    stage: str
    stage_label: str
    thread_count: int = 0
    turn_count: int = 0
    user_message_count: int = 0
    assistant_message_count: int = 0
    summary_text: str = ""
    error_message: str | None = None
    heartbeat_at: float | None = None
    result: CodexDailySummaryResponse | None = None
    created_at: float
    finished_at: float | None = None
    updated_at: float
