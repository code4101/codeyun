"""Owner-only native window tools, independent of Codex sessions."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.core.access.auth import get_current_user_from_token
from backend.models import User
from backend.core.devices import window_projection as projection

router = APIRouter()


class StreamSignal(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['answer', 'candidate']
    data: dict


def require_owner(user: User = Depends(get_current_user_from_token)):
    if not user.is_superuser:
        raise HTTPException(403, '本机窗口操作仅对管理员开放')
    return user


class PointerPoint(BaseModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


class WindowInput(BaseModel):
    """Forward individual remote gestures; paste uses the user's current caret."""
    model_config = ConfigDict(extra='forbid')
    window_id: str = Field(min_length=1, max_length=128)
    token: str = Field(min_length=1, max_length=256)
    action: Literal['click', 'double_click', 'drag', 'scroll', 'type', 'paste', 'copy', 'key', 'undo']
    key: Literal['enter', 'ctrl_enter', 'tab', 'escape', 'backspace', 'delete', 'select_all', 'left', 'right', 'up', 'down'] = 'enter'
    button: Literal['left', 'right', 'middle'] = 'left'
    path: list[PointerPoint] = Field(default_factory=list, max_length=96)
    duration_ms: int = Field(default=600, ge=0, le=2000)
    axis: Literal['vertical', 'horizontal'] = 'vertical'
    x: float = Field(default=.5, ge=0, le=1)
    y: float = Field(default=.5, ge=0, le=1)
    delta: int = Field(default=0, ge=-1200, le=1200)
    text: str = Field(default='', max_length=100000)
    image: str = Field(default='', max_length=14_000_000, description='Base64 图片 data URL，最多 10 MB、1600 万像素')

    @model_validator(mode='after')
    def validate_action_payload(self):
        if self.action == 'drag' and len(self.path) < 2:
            raise ValueError('拖拽至少需要起点和终点')
        if self.action == 'paste' and not (self.image or self.text):
            raise ValueError('剪贴板中没有可粘贴的文字或图片')
        if self.action == 'type' and (not self.text or len(self.text) > 4096):
            raise ValueError('打字内容必须为 1–4096 个字符')
        return self


class WindowSelection(BaseModel):
    window_id: str = Field(min_length=1, max_length=128)


@router.get('/stream/status')
def stream_status(_: User = Depends(require_owner)):
    from backend.core.devices.window_stream import window_stream
    return {'available': window_stream.available()}


@router.post('/stream')
def start_stream(payload: WindowSelection, user: User = Depends(require_owner)):
    from backend.core.devices.window_stream import window_stream
    try:
        return window_stream.create(payload.window_id, int(user.id))
    except Exception:
        # Native signalling errors may contain SDP/credentials. Keep them local.
        raise HTTPException(503, '实时画面无法连接，请使用截图模式或稍后重试') from None


@router.get('/stream/{session_id}')
def poll_stream(session_id: str, wait_ms: int = Query(default=0,ge=0,le=1000), include_metadata: bool = True, user: User = Depends(require_owner)):
    from backend.core.devices.window_stream import window_stream
    try:
        return window_stream.poll(session_id, int(user.id), wait_ms=wait_ms, include_metadata=include_metadata)
    except Exception:
        raise HTTPException(409, '实时窗口已变化或连接已结束，请重新连接') from None


@router.post('/stream/{session_id}')
def signal_stream(session_id: str, payload: StreamSignal, user: User = Depends(require_owner)):
    from backend.core.devices.window_stream import window_stream
    if len(str(payload.data)) > 100_000:
        raise HTTPException(413, '信令过大')
    if payload.action == 'answer' and payload.data.get('type') != 'answer':
        raise HTTPException(422, '需要视频应答')
    try:
        return window_stream.signal(session_id, int(user.id),
            'setAnswer' if payload.action == 'answer' else 'addIceCandidate', payload.data)
    except Exception:
        raise HTTPException(409, '实时连接信令未确认，请重新连接') from None


@router.delete('/stream/{session_id}')
def stop_stream(session_id: str, user: User = Depends(require_owner)):
    from backend.core.devices.window_stream import window_stream
    window_stream.close(session_id, int(user.id))
    return {'closed': True}


@router.post('/activate')
def activate(payload: WindowSelection, _: User = Depends(require_owner)):
    try:
        return projection.activate_projection_window(payload.window_id)
    except Exception as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get('')
def windows(_: User = Depends(require_owner)):
    return {'windows': projection.list_projection_windows()}


@router.get('/frame')
def frame(window_id: str, token: str | None = None, _: User = Depends(require_owner)):
    try:
        return projection.projection_frame(token, window_id)
    except Exception as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post('/input')
def window_input(payload: WindowInput, _: User = Depends(require_owner)):
    try:
        return projection.projection_input(**payload.model_dump())
    except Exception as exc:
        # Never retry a GUI mutation: a failed response may follow an accepted paste.
        raise HTTPException(409, f'操作未确认，请刷新画面核对，不要重复操作：{exc}') from exc


@router.get('/clipboard/image')
def clipboard_image(_: User = Depends(require_owner)):
    try:
        return projection.projection_clipboard_image()
    except Exception as exc:
        raise HTTPException(409, str(exc)) from exc
