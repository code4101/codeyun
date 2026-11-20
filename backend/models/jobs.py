"""Jobs persistence tables."""
from typing import Any, Optional, List
from sqlmodel import Field, SQLModel, Relationship
from sqlalchemy import Column, Index, JSON, String, Text, UniqueConstraint, LargeBinary
import time
import socket
import uuid
import secrets

# --- Task Models ---

class Task(SQLModel, table=True):
    __table_args__ = {'extend_existing': True}
    id: str = Field(primary_key=True)
    name: str
    command: str
    cwd: Optional[str] = None
    
    description: Optional[str] = None
    device_id: str = Field(index=True) # Removed foreign key to device table
    runtime_kind: Optional[str] = Field(default=None, index=True)
    schedule: Optional[str] = None 
    schedule_policy: Optional[dict] = Field(default=None, sa_column=Column(JSON))
    schedule_state: dict = Field(default_factory=dict, sa_column=Column(JSON))
    next_run_at: Optional[str] = Field(default=None, index=True)
    timeout: Optional[int] = None 
    order: Optional[int] = Field(default=0)
    created_at: float = Field(default_factory=time.time)


class TaskRuntime(SQLModel, table=True):
    __table_args__ = {'extend_existing': True}
    task_id: str = Field(primary_key=True)
    device_id: str = Field(index=True)
    pid: Optional[int] = Field(default=None, index=True)
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    updated_at: float = Field(default_factory=time.time)


class LocalJobRun(SQLModel, table=True):
    """Durable execution record for a whitelisted local one-shot job."""

    __tablename__ = "localjobrun"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: Optional[int] = Field(default=None, index=True)
    job_type: str = Field(index=True)
    resource_key: str = Field(default="", index=True)
    status: str = Field(default="queued", index=True)
    stage: str = Field(default="queued", index=True)
    message: str = Field(default="等待本地 Worker 执行")
    input_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    result_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    error_message: Optional[str] = Field(default=None)
    worker_pid: Optional[int] = Field(default=None, index=True)
    worker_started_at: Optional[float] = Field(default=None)
    heartbeat_at: Optional[float] = Field(default=None, index=True)
    cancel_requested_at: Optional[float] = Field(default=None, index=True)
    stdout_path: str = Field(default="")
    stderr_path: str = Field(default="")
    attempt_count: int = Field(default=0)
    queued_at: float = Field(default_factory=time.time, index=True)
    started_at: Optional[float] = Field(default=None, index=True)
    finished_at: Optional[float] = Field(default=None, index=True)
    updated_at: float = Field(default_factory=time.time, index=True)

# --- Pydantic Models for API (Optional, if we want strict separation) ---
# For simplicity, we can reuse SQLModel classes as Pydantic models in FastAPI


class TaskPoolItem(SQLModel, table=True):
    """One durable task of an owner's global task pool (backend/core/task_pool).

    Roots are explicit conversation submissions (immutable ``input_json``);
    subtasks come only from validated planner proposals. ``version`` is the
    compare-and-set token of every state transition.
    """

    __tablename__ = "taskpoolitem"
    __table_args__ = (
        UniqueConstraint("owner_id", "submission_key", name="uq_taskpoolitem_owner_submission"),
        {"extend_existing": True},
    )

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    owner_id: int = Field(index=True)
    submission_key: Optional[str] = Field(default=None, index=True)
    kind: str = Field(default="submission", index=True)
    root_id: str = Field(default="", index=True)
    parent_id: Optional[str] = Field(default=None, index=True)
    executor: str = Field(default="cc")
    title: str = Field(default="")
    state: str = Field(default="planning", index=True)
    wait_reason: str = Field(default="")
    input_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    input_hash: str = Field(default="")
    document_id: Optional[str] = Field(default=None, index=True)
    conversation_id: Optional[str] = Field(default=None, index=True)
    round_id: Optional[str] = Field(default=None, index=True)
    workspace: str = Field(default="")
    depends_on: list = Field(default_factory=list, sa_column=Column(JSON))
    resources: list = Field(default_factory=list, sa_column=Column(JSON))
    plan_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    input_artifacts: list = Field(default_factory=list, sa_column=Column(JSON))
    outputs_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    session_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    attempts_json: list = Field(default_factory=list, sa_column=Column(JSON))
    checkpoints_json: list = Field(default_factory=list, sa_column=Column(JSON))
    attempt_count: int = Field(default=0)
    resume_count: int = Field(default=0)
    handoff_count: int = Field(default=0)
    resume_limit: int = Field(default=2)
    handoff_limit: int = Field(default=1)
    deadline_at: Optional[float] = Field(default=None)
    retry_at: Optional[float] = Field(default=None, index=True)
    error: str = Field(default="")
    attention_reason: str = Field(default="")
    answer_state: str = Field(default="")
    version: int = Field(default=1)
    created_at: float = Field(default_factory=time.time, index=True)
    updated_at: float = Field(default_factory=time.time, index=True)
    started_at: Optional[float] = Field(default=None)
    finished_at: Optional[float] = Field(default=None)


class TaskPoolEvent(SQLModel, table=True):
    """Durable outbox of task-pool events; the supervisor consumes them."""

    __tablename__ = "taskpoolevent"
    __table_args__ = {"extend_existing": True}

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_id: int = Field(index=True)
    task_id: str = Field(default="", index=True)
    kind: str = Field(index=True)
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: float = Field(default_factory=time.time, index=True)
    processed_at: Optional[float] = Field(default=None, index=True)


class TaskPoolLock(SQLModel, table=True):
    """Held canonical resource claim of a running task attempt."""

    __tablename__ = "taskpoollock"
    __table_args__ = {"extend_existing": True}

    resource_key: str = Field(primary_key=True)
    task_id: str = Field(primary_key=True)
    mode: str = Field(default="write")
    attempt: int = Field(default=0)
    acquired_at: float = Field(default_factory=time.time)


class TaskPlannerSetting(SQLModel, table=True):
    """Per-owner planner backend and the single active planner run."""

    __tablename__ = "taskplannersetting"
    __table_args__ = {"extend_existing": True}

    owner_id: int = Field(primary_key=True)
    backend: str = Field(default="cc")
    ollama_model: str = Field(default="")
    allow_paid_fallback: bool = Field(default=False)
    max_parallel: int = Field(default=2)
    planner_run: dict = Field(default_factory=dict, sa_column=Column(JSON))
    updated_at: float = Field(default_factory=time.time)

