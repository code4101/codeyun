"""Notes persistence tables."""
from typing import Any, Optional, List
from sqlmodel import Field, SQLModel, Relationship
from sqlalchemy import Column, Index, JSON, String, Text, UniqueConstraint, LargeBinary
import time
import socket
import uuid
import secrets


class NoteMetadataFeedback(SQLModel, table=True):
    __tablename__ = "notemetadatafeedback"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    note_id: str = Field(index=True)
    status: str = Field(default="pending", index=True)
    source_kind: str = Field(default="manual_update", index=True)
    source_kinds: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    source_ref_id: Optional[str] = Field(default=None, index=True)
    field_signature: str = Field(default="", index=True)
    field_names: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    before_snapshot: Optional[dict[str, Any]] = Field(default_factory=dict, sa_column=Column(JSON, nullable=True))
    after_snapshot: Optional[dict[str, Any]] = Field(default_factory=dict, sa_column=Column(JSON, nullable=True))
    title_sample: str = Field(default="")
    content_summary: str = Field(default="")
    content_hash: str = Field(default="", index=True)
    content_length: int = Field(default=0)
    event_count: int = Field(default=1)
    consumer_run_id: Optional[str] = Field(default=None, index=True)
    first_event_at: float = Field(default_factory=time.time, index=True)
    last_event_at: float = Field(default_factory=time.time, index=True)
    consumed_at: Optional[float] = Field(default=None, index=True)
    compressed_at: Optional[float] = Field(default=None, index=True)
    created_at: float = Field(default_factory=time.time, index=True)
    updated_at: float = Field(default_factory=time.time)


class NoteMetadataFeedbackOptimizationRun(SQLModel, table=True):
    __tablename__ = "notemetadatafeedbackoptimizationrun"
    __table_args__ = {"extend_existing": True}

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    status: str = Field(default="pending", index=True)
    trigger_reason: str = Field(default="manual", index=True)
    stage: str = Field(default="pending", index=True)
    stage_label: str = Field(default="等待中")
    provider: str = Field(default="codex_cli", index=True)
    model: str = Field(default="", index=True)
    sample_count: int = Field(default=0)
    consumed_feedback_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    changed_files: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    backup_json: dict = Field(default_factory=dict, sa_column=Column(JSON))
    result_text: str = Field(default="")
    test_results: dict = Field(default_factory=dict, sa_column=Column(JSON))
    error_message: Optional[str] = Field(default=None)
    queue_task_id: Optional[str] = Field(default=None, index=True)
    heartbeat_at: Optional[float] = Field(default=None, index=True)
    started_at: Optional[float] = Field(default=None, index=True)
    finished_at: Optional[float] = Field(default=None, index=True)
    created_at: float = Field(default_factory=time.time, index=True)
    updated_at: float = Field(default_factory=time.time)

# --- Note Models ---

class NoteNode(SQLModel, table=True):
    __table_args__ = {'extend_existing': True}
    # Runtime migrations rebuild this column as INTEGER; the Python type stays string-tolerant
    # during the legacy_id transition window for old tests/import helpers that construct refs.
    id: Optional[str] = Field(default=None, primary_key=True)
    numeric_id: Optional[int] = Field(default=None, index=True, unique=True)
    legacy_id: Optional[str] = Field(default=None, index=True, unique=True)
    user_id: int = Field(foreign_key="user.id", index=True)
    title: Optional[str] = Field(default="Untitled")
    content: str = Field(default="") # Body encoded according to format_type
    format_type: str = Field(default="html", index=True) # "html" | "markdown" (legacy) | "plate"
    version: int = Field(default=1)
    
    # Visual weight level for notes. Non-memo nodes interpret this exponentially.
    weight: int = Field(default=0)
    
    # Legacy primary type mirror kept for transition compatibility.
    node_type: Optional[str] = Field(default="note", index=True)

    # Legacy weighted type system mirror. New code should prefer note_categories.
    note_types: List[dict] = Field(default_factory=list, sa_column=Column(JSON))

    # New naming-aligned category system. Derived from note_types during transition.
    note_categories: List[dict] = Field(default_factory=list, sa_column=Column(JSON))
    primary_category: Optional[str] = Field(default=None, index=True)

    # Content form: note / document / memo.
    note_form: Optional[str] = Field(default="note", index=True)

    # Semantic kind for specialized note flows. Kept separate from visual type.
    note_kind: Optional[str] = Field(default="note", index=True)
    note_scene: Optional[str] = Field(default="note", index=True)

    # Legacy lifecycle stage mirror kept for transition compatibility.
    node_status: Optional[str] = Field(default="idea", index=True)
    lifecycle_stage: Optional[str] = Field(default="idea", index=True)

    # Legacy per-node color override retained for future migration into tags/types.
    color: Optional[str] = Field(default=None)

    # Independent weight semantics so runtime behavior no longer depends on node_type.
    weight_mode: Optional[str] = Field(default=None, index=True)

    # Private marker for doc-like notes. Kept as int to allow future levels.
    private_level: int = Field(default=0, index=True)
    
    # Visual coordinates for graph are dynamically calculated by frontend layout algorithm
    # No persistent storage for position in backend as requested.
    
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    start_at: float = Field(default_factory=time.time)
    deleted_at: Optional[float] = Field(default=None, index=True)
    deleted_by_user_id: Optional[int] = Field(default=None, foreign_key="user.id", index=True)
    
    # Operation logs: list of {"ts": int, "f": str, "v": any}
    history: List[dict] = Field(default=[], sa_column=Column(JSON))

    # Custom attributes: currently stored as list rows [key, type, value], with legacy dict rows tolerated.
    custom_fields: Any = Field(default_factory=list, sa_column=Column(JSON))

class NoteEdge(SQLModel, table=True):
    """
    Directed edge between two NoteNodes.
    """
    __table_args__ = {'extend_existing': True}
    id: Optional[str] = Field(default=None, primary_key=True) # UUID
    user_id: int = Field(foreign_key="user.id", index=True)
    
    source_id: str = Field(index=True)
    target_id: str = Field(index=True)
    
    label: Optional[str] = None # Edge label (optional)
    
    created_at: float = Field(default_factory=time.time)

