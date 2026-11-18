"""Git tool and reduction-run wire contracts shared by HTTP and background jobs.

These types carry data only; importing them does not register routes or start work.
The API modules re-export the same classes for existing callers.
"""
from typing import Literal, Optional
from pydantic import BaseModel, Field


class GitChangedFile(BaseModel):
    path: str
    status: str
    staged: bool = False
    unstaged: bool = False
    untracked: bool = False



class GitSuggestedSplitGroup(BaseModel):
    label: str
    file_count: int = 0
    sample_paths: list[str] = Field(default_factory=list)



class GitPrecheckContextLine(BaseModel):
    line_number: Optional[int] = None
    text: str = ""
    is_match: bool = False



class GitPrecheckIssue(BaseModel):
    issue_type: Literal["ignore_candidate", "sensitive_content", "local_artifact"]
    severity: Literal["warning", "error"]
    blocking: bool = False
    path: str
    line: Optional[int] = None
    message: str
    suggestion: str = ""
    context_lines: list[GitPrecheckContextLine] = Field(default_factory=list)



class GitPrecheckReport(BaseModel):
    checked_file_count: int = 0
    issue_count: int = 0
    warning_count: int = 0
    error_count: int = 0
    blocking_issue_count: int = 0
    has_blocking_issues: bool = False
    issues: list[GitPrecheckIssue] = Field(default_factory=list)



class GitReductionSourceUnit(BaseModel):
    unit_id: str
    path: str
    group: str
    content: str
    truncated: bool = False



class GitToolInspectRequest(BaseModel):
    cwd: str



class GitToolContextRequest(BaseModel):
    cwd: str
    max_files: int = Field(default=8, ge=1, le=20)



class GitToolHistoryStatsRequest(BaseModel):
    cwd: str
    days: int = Field(default=180, ge=0, le=1825)



class GitToolFileDiffRequest(BaseModel):
    cwd: str
    path: str



class GitToolInspectResponse(BaseModel):
    cwd: str
    repo_root: str
    branch: str
    branch_status: str = ""
    clean: bool
    status_lines: list[str] = Field(default_factory=list)
    diff_stat: str = ""
    staged_diff_stat: str = ""
    changed_files: list[GitChangedFile] = Field(default_factory=list)
    changed_file_count: int = 0
    estimated_changed_line_count: int = 0
    added_line_count: int = 0
    deleted_line_count: int = 0
    split_recommended: bool = False
    split_reason: str = ""
    oversized: bool = False
    suggested_split_groups: list[GitSuggestedSplitGroup] = Field(default_factory=list)
    precheck: GitPrecheckReport = Field(default_factory=GitPrecheckReport)



class GitToolContextResponse(GitToolInspectResponse):
    prompt_context: str
    selected_paths: list[str] = Field(default_factory=list)
    omitted_path_count: int = 0
    context_truncated: bool = False
    context_mode: Literal["sampled", "overview_only"] = "sampled"



class GitToolHistoryStatsPoint(BaseModel):
    date: str
    added_line_count: int = 0
    deleted_line_count: int = 0
    commit_count: int = 0



class GitToolHistoryStatsResponse(BaseModel):
    cwd: str
    repo_root: str
    branch: str
    days: int
    start_date: str
    end_date: str
    total_added_line_count: int = 0
    total_deleted_line_count: int = 0
    total_commit_count: int = 0
    points: list[GitToolHistoryStatsPoint] = Field(default_factory=list)



class GitToolFileDiffSection(BaseModel):
    kind: Literal["unstaged", "staged", "untracked", "empty"]
    title: str
    content: str = ""
    truncated: bool = False



class GitToolFileDiffResponse(BaseModel):
    cwd: str
    repo_root: str
    branch: str
    path: str
    status: str = ""
    staged: bool = False
    unstaged: bool = False
    untracked: bool = False
    truncated: bool = False
    sections: list[GitToolFileDiffSection] = Field(default_factory=list)



class GitToolReductionInputRequest(BaseModel):
    cwd: str



class GitToolReductionInputResponse(GitToolInspectResponse):
    source_units: list[GitReductionSourceUnit] = Field(default_factory=list)
    source_unit_count: int = 0
    source_unit_truncated_count: int = 0



class GitToolGenerateMessageRequest(BaseModel):
    cwd: str
    provider: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None
    style: Literal["summary", "conventional"] = "summary"
    include_body: bool = True
    max_files: int = Field(default=8, ge=1, le=20)



class GitToolGenerateMessageResponse(BaseModel):
    inspect: GitToolInspectResponse
    subject: str
    body: list[str] = Field(default_factory=list)
    full_message: str
    needs_split: bool = False
    reason: str = ""
    model: str = ""
    raw_content: str = ""



class GitToolGenerateAndCommitRequest(GitToolGenerateMessageRequest):
    add_all: bool = True



class GitToolReduceRequest(BaseModel):
    cwd: str
    provider: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None
    style: Literal["summary", "conventional"] = "summary"
    include_body: bool = True
    branch_factor: int = Field(default=10, ge=2, le=20)



class GitToolReduceAndCommitRequest(GitToolReduceRequest):
    add_all: bool = True



class GitToolReductionPreviewNode(BaseModel):
    node_id: str
    topic: str = ""
    summary: str = ""
    candidate_subject: str = ""
    source_ref_count: int = 0



class GitToolReductionLevel(BaseModel):
    level: int
    input_kind: Literal["source", "summary"]
    chunk_count: int
    node_count: int
    preview_nodes: list[GitToolReductionPreviewNode] = Field(default_factory=list)



class GitToolReductionMeta(BaseModel):
    run_id: str
    profile_id: str
    level_count: int
    source_unit_count: int
    source_unit_truncated_count: int = 0
    node_count: int = 0
    leaf_chunk_count: int = 0
    levels: list[GitToolReductionLevel] = Field(default_factory=list)



class GitToolReduceResponse(BaseModel):
    inspect: GitToolInspectResponse
    subject: str
    body: list[str] = Field(default_factory=list)
    full_message: str
    needs_split: bool = False
    reason: str = ""
    model: str = ""
    raw_content: str = ""
    topic: str = ""
    summary: str = ""
    key_points: list[str] = Field(default_factory=list)
    risk_points: list[str] = Field(default_factory=list)
    reduction: GitToolReductionMeta



class GitToolCommitRequest(BaseModel):
    cwd: str
    subject: str
    body: list[str] = Field(default_factory=list)
    add_all: bool = True



class GitToolCommitResponse(BaseModel):
    cwd: str
    repo_root: str
    branch: str
    commit_hash: str
    short_hash: str
    summary: str
    full_message: str
    clean: bool
    status_lines: list[str] = Field(default_factory=list)



class GitToolGenerateAndCommitResponse(GitToolGenerateMessageResponse):
    commit: GitToolCommitResponse



class GitToolReduceAndCommitResponse(GitToolReduceResponse):
    commit: GitToolCommitResponse



class GitToolStartReductionRunRequest(BaseModel):
    cwd: str
    provider: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None
    style: str = "summary"
    include_body: bool = True
    branch_factor: int = Field(default=10, ge=2, le=20)
    auto_commit: bool = False
    add_all: bool = True



class GitReductionRunRead(BaseModel):
    id: str
    entry_id: str
    cwd: str
    provider: str
    model: str
    style: str
    include_body: bool
    branch_factor: int
    auto_commit: bool
    add_all: bool
    status: str
    repo_root: str = ""
    branch: str = ""
    source_unit_count: int = 0
    source_unit_truncated_count: int = 0
    estimated_level_count: int = 0
    current_level_index: int = 0
    current_level_chunk_count: int = 0
    current_level_completed_chunk_count: int = 0
    completed_chunk_count: int = 0
    level_count: int = 0
    node_count: int = 0
    error_message: Optional[str] = None
    result: Optional[GitToolReduceResponse] = None
    commit: Optional[GitToolCommitResponse] = None
    created_at: float
    finished_at: Optional[float] = None
    updated_at: float

