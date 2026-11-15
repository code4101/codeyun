"""Stable window request contracts shared by Codex and desktop HTTP adapters.

No GUI calls or session state live here. Window projection/stream providers own
leases, frame tokens and video sessions across HTTP replacement.
"""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

class StreamSignal(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['answer', 'candidate']
    data: dict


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
