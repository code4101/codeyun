from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from backend.core.access.auth import verify_api_token
from backend.core.ai.git_tools import (
    GitToolError,
    collect_git_history_stats,
    collect_git_commit_context,
    collect_git_file_diff,
    collect_git_reduction_source_units,
    create_git_commit,
    inspect_git_repository,
)


router = APIRouter(dependencies=[Depends(verify_api_token)])


from backend.core.ai.git_contracts import (
    GitChangedFile,
    GitSuggestedSplitGroup,
    GitPrecheckContextLine,
    GitPrecheckIssue,
    GitPrecheckReport,
    GitReductionSourceUnit,
    GitToolInspectRequest,
    GitToolContextRequest,
    GitToolHistoryStatsRequest,
    GitToolFileDiffRequest,
    GitToolInspectResponse,
    GitToolContextResponse,
    GitToolHistoryStatsPoint,
    GitToolHistoryStatsResponse,
    GitToolFileDiffSection,
    GitToolFileDiffResponse,
    GitToolReductionInputRequest,
    GitToolReductionInputResponse,
    GitToolGenerateMessageRequest,
    GitToolGenerateMessageResponse,
    GitToolGenerateAndCommitRequest,
    GitToolReduceRequest,
    GitToolReduceAndCommitRequest,
    GitToolReductionPreviewNode,
    GitToolReductionLevel,
    GitToolReductionMeta,
    GitToolReduceResponse,
    GitToolCommitRequest,
    GitToolCommitResponse,
    GitToolGenerateAndCommitResponse,
    GitToolReduceAndCommitResponse,
)


def _raise_git_error(exc: GitToolError) -> None:
    raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/inspect", response_model=GitToolInspectResponse)
def inspect_git_repository_endpoint(req: GitToolInspectRequest):
    try:
        return inspect_git_repository(req.cwd)
    except GitToolError as exc:
        _raise_git_error(exc)


@router.post("/context", response_model=GitToolContextResponse)
def collect_git_commit_context_endpoint(req: GitToolContextRequest):
    try:
        return collect_git_commit_context(req.cwd, max_files=req.max_files)
    except GitToolError as exc:
        _raise_git_error(exc)


@router.post("/history-stats", response_model=GitToolHistoryStatsResponse)
def collect_git_history_stats_endpoint(req: GitToolHistoryStatsRequest):
    try:
        return collect_git_history_stats(req.cwd, days=req.days)
    except GitToolError as exc:
        _raise_git_error(exc)


@router.post("/file-diff", response_model=GitToolFileDiffResponse)
def collect_git_file_diff_endpoint(req: GitToolFileDiffRequest):
    try:
        return collect_git_file_diff(req.cwd, req.path)
    except GitToolError as exc:
        _raise_git_error(exc)


@router.post("/reduction-input", response_model=GitToolReductionInputResponse)
def collect_git_reduction_input_endpoint(req: GitToolReductionInputRequest):
    try:
        return collect_git_reduction_source_units(req.cwd)
    except GitToolError as exc:
        _raise_git_error(exc)


@router.post("/commit", response_model=GitToolCommitResponse)
def create_git_commit_endpoint(req: GitToolCommitRequest):
    try:
        return create_git_commit(
            req.cwd,
            subject=req.subject,
            body=req.body,
            add_all=req.add_all,
        )
    except GitToolError as exc:
        _raise_git_error(exc)
