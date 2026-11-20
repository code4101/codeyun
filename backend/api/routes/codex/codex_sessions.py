from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlmodel import Session

from backend.api.protocols.codex import translate_codex_error as _translate_codex_error
from backend.core.codex.session_contracts import (
    CodexThreadSummary,
    CodexProjectGroup,
    CodexOverviewResponse,
    CodexThreadMessage,
    CodexThreadDetailSummary,
    CodexThreadDetailResponse,
    CodexThreadMessageImage,
    CodexThreadMessageImagesResponse,
    CodexWorkloadTurn,
    CodexWorkloadSegment,
    CodexWorkloadResponse,
    CodexDailySummaryGenerateRequest,
    CodexDailySummaryThread,
    CodexDailySummaryTypeItem,
    CodexDailySummaryResponse,
    CodexDailySummaryRunRequest,
    CodexDailySummaryRunRead,
)
from backend.core.ai.chat import OllamaClientError
from backend.core.access.auth import verify_api_token
from backend.core.access.auth import get_current_user_from_token
from backend.core.codex.desktop import call_desktop_tool, create_desktop_repair, create_desktop_project_chat, DesktopDispatchUncertain
from backend.core.codex.message_presentation import present_desktop_thread
from backend.core.settings import ROOT_DIR
from backend.models import User
from backend.core.codex.sessions import (
    CodexCacheRefreshBusyError,
    CodexCacheSourceChangedError,
    build_codex_daily_summary,
    build_codex_overview,
    build_codex_thread_detail,
    build_codex_thread_message_images,
    build_codex_workload,
    get_codex_daily_summary_latest_run,
    get_codex_daily_summary_run,
    start_codex_daily_summary_run,
)
from backend.core.devices.device import BaseDevice
from backend.db import get_session
from backend.core.devices.window_contracts import WindowInput


router = APIRouter()


def require_desktop_owner(user: User = Depends(get_current_user_from_token)):
    """Desktop controls expose the host owner's chats, so only admins may use them."""
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="桌面聊天仅对管理员开放")
    return user


class DesktopPrompt(BaseModel):
    prompt: str = Field(min_length=1, max_length=100000)


class DesktopCreatePrompt(DesktopPrompt):
    project_id: str | None = None


class ProjectionInput(WindowInput):
    """Codex window shortcut sharing the generic remote-input contract."""
    window_id: str | None = Field(default=None, min_length=1, max_length=128)


@router.get('/desktop/window/frame')
def desktop_window_frame(token: str | None = None, _: User = Depends(require_desktop_owner)):
    from backend.core.devices.window_projection import projection_frame
    try:
        return projection_frame(token)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post('/desktop/window/input')
def desktop_window_input(payload: ProjectionInput, _: User = Depends(require_desktop_owner)):
    from backend.core.devices.window_projection import projection_input
    try:
        return projection_input(**payload.model_dump())
    except Exception as exc:
        raise HTTPException(status_code=409, detail=f'操作未确认，请刷新画面核对，不要重复操作：{exc}') from exc


def desktop_read(name: str, arguments: dict):
    try:
        return call_desktop_tool(name, arguments)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get('/desktop/threads')
def desktop_threads(limit: int = Query(default=50, ge=1, le=50),
                    _: User = Depends(require_desktop_owner)):
    """Read the live desktop sidebar through its public provider, without resuming chats."""
    return desktop_read('list_threads', {'limit': limit})


@router.get('/desktop/projects')
def desktop_projects(_: User = Depends(require_desktop_owner)):
    return desktop_read('list_projects', {})


@router.get('/desktop/threads/{thread_id}')
def desktop_thread(thread_id: str, cursor: str | None = None,
                   _: User = Depends(require_desktop_owner)):
    arguments = dict(threadId=thread_id, hostId='local', turnLimit=10,
                     includeOutputs=True, maxOutputCharsPerItem=12000)
    if cursor:
        arguments['cursor'] = cursor
    return present_desktop_thread(desktop_read('read_thread', arguments))


@router.post('/desktop/threads/{thread_id}/messages')
def desktop_message(thread_id: str, payload: DesktopPrompt,
                    _: User = Depends(require_desktop_owner)):
    """One user submission makes one dispatch. Ambiguous failures must never auto-retry."""
    prompt = payload.prompt.strip()
    if not prompt:
        raise HTTPException(status_code=422, detail='消息不能为空')
    try:
        return call_desktop_tool('send_message_to_thread', dict(threadId=thread_id, hostId='local', prompt=prompt))
    except Exception as exc:
        raise HTTPException(status_code=409, detail=f'发送结果不明，请先刷新聊天核对，避免重复发送：{exc}') from exc


@router.post('/desktop/threads')
def desktop_create(payload: DesktopCreatePrompt, _: User = Depends(require_desktop_owner)):
    prompt = payload.prompt.strip()
    if not prompt:
        raise HTTPException(status_code=422, detail='消息不能为空')
    try:
        if payload.project_id:
            return create_desktop_project_chat(project_id=payload.project_id, prompt=prompt, title=prompt[:60])
        return create_desktop_repair(prompt=prompt, title=prompt[:60], workspace=ROOT_DIR)
    except DesktopDispatchUncertain as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/overview", response_model=CodexOverviewResponse)
def get_codex_overview(
    root_dir: str | None = Query(default=None),
    thread_offset: int = Query(default=0, ge=0),
    thread_limit: int | None = Query(default=None, ge=1, le=2000),
    session: Session = Depends(get_session),
    _: BaseDevice = Depends(verify_api_token),
):
    try:
        return build_codex_overview(
            root_dir,
            session=session,
            thread_offset=thread_offset,
            thread_limit=thread_limit,
        )
    except Exception as exc:  # pragma: no cover - translated for HTTP callers
        raise _translate_codex_error(exc) from exc


@router.get("/threads/{thread_id}", response_model=CodexThreadDetailResponse)
def get_codex_thread_detail(
    thread_id: str,
    root_dir: str | None = Query(default=None),
    session: Session = Depends(get_session),
    _: BaseDevice = Depends(verify_api_token),
):
    try:
        return build_codex_thread_detail(root_dir, thread_id, session=session)
    except Exception as exc:  # pragma: no cover - translated for HTTP callers
        raise _translate_codex_error(exc) from exc


@router.get("/threads/{thread_id}/messages/{message_seq}/images", response_model=CodexThreadMessageImagesResponse)
def get_codex_thread_message_images(
    thread_id: str,
    message_seq: int,
    root_dir: str | None = Query(default=None),
    session: Session = Depends(get_session),
    _: BaseDevice = Depends(verify_api_token),
):
    try:
        return build_codex_thread_message_images(root_dir, thread_id, message_seq, session=session)
    except Exception as exc:  # pragma: no cover - translated for HTTP callers
        raise _translate_codex_error(exc) from exc


@router.get("/workload", response_model=CodexWorkloadResponse)
def get_codex_workload(
    root_dir: str | None = Query(default=None),
    start_at: float | None = Query(default=None),
    end_at: float | None = Query(default=None),
    compact: bool = Query(default=False),
    include_segments: bool = Query(default=True),
    historical_day_summary_before: float | None = Query(default=None),
    session: Session = Depends(get_session),
    _: BaseDevice = Depends(verify_api_token),
):
    try:
        return build_codex_workload(
            root_dir,
            session=session,
            start_at=start_at,
            end_at=end_at,
            compact=compact,
            include_segments=include_segments,
            historical_day_summary_before=historical_day_summary_before,
        )
    except Exception as exc:  # pragma: no cover - translated for HTTP callers
        raise _translate_codex_error(exc) from exc


@router.post("/daily-summary/generate", response_model=CodexDailySummaryResponse)
def generate_codex_daily_summary(
    payload: CodexDailySummaryGenerateRequest,
    session: Session = Depends(get_session),
    _: BaseDevice = Depends(verify_api_token),
):
    try:
        return build_codex_daily_summary(
            payload.root_dir,
            payload.date,
            model=payload.model,
            session=session,
        )
    except Exception as exc:  # pragma: no cover - translated for HTTP callers
        raise _translate_codex_error(exc) from exc


@router.get("/daily-summary/latest", response_model=CodexDailySummaryRunRead)
def get_latest_codex_daily_summary(
    date: str,
    root_dir: str | None = Query(default=None),
    session: Session = Depends(get_session),
    device: BaseDevice = Depends(verify_api_token),
):
    try:
        return get_codex_daily_summary_latest_run(
            f"device:{device.device_id}",
            root_dir,
            date,
            session=session,
        )
    except Exception as exc:  # pragma: no cover - translated for HTTP callers
        raise _translate_codex_error(exc) from exc


@router.post("/daily-summary/runs", response_model=CodexDailySummaryRunRead)
def create_codex_daily_summary_run(
    payload: CodexDailySummaryRunRequest,
    session: Session = Depends(get_session),
    device: BaseDevice = Depends(verify_api_token),
):
    try:
        return start_codex_daily_summary_run(
            f"device:{device.device_id}",
            payload.root_dir,
            payload.date,
            model=payload.model,
            force=payload.force,
            session=session,
        )
    except Exception as exc:  # pragma: no cover - translated for HTTP callers
        raise _translate_codex_error(exc) from exc


@router.get("/daily-summary/runs/{run_id}", response_model=CodexDailySummaryRunRead)
def get_codex_daily_summary_run_state(
    run_id: str,
    session: Session = Depends(get_session),
    device: BaseDevice = Depends(verify_api_token),
):
    try:
        return get_codex_daily_summary_run(
            f"device:{device.device_id}",
            run_id,
            session=session,
        )
    except Exception as exc:  # pragma: no cover - translated for HTTP callers
        raise _translate_codex_error(exc) from exc
