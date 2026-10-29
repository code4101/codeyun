from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend.core.access.auth import get_current_user_from_token
from backend.core.access.feature_access_guard import require_feature_access_dependency
from backend.core.messaging import wechat_bot_overview as overview
from backend.core.messaging.wechat_bot_overview import default_rows, rows_to_xlsx
from backend.models import User


def _require_admin(current_user: User = Depends(get_current_user_from_token)) -> User:
    if not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="仅管理员可查看")
    return current_user


router = APIRouter(
    dependencies=[Depends(_require_admin), Depends(require_feature_access_dependency("tools.wechat-bots"))],
)


class WechatBotFieldUpdate(BaseModel):
    field: str = Field(min_length=1, max_length=40)
    value: Any = None


class WechatBotOrder(BaseModel):
    ids: list[str] = Field(max_length=500)


class WechatBotGroupOrder(BaseModel):
    groups: list[str] = Field(max_length=200)


@router.get("")
def list_wechat_bots() -> dict:
    """配置表：每行是一个旧 hook 或直连聊天，按用户排好的顺序；不含 wxid、chat_id 与凭据。"""
    return {"rows": default_rows(), "options": overview.edit_options(),
            "group_order": overview.load_group_order(overview.default_root())}


@router.patch("/{row_id}")
def update_wechat_bot(row_id: str, payload: WechatBotFieldUpdate) -> dict:
    """改一个白名单字段并写回对应配置；旧版有变化时请求空闲后平滑重载。"""
    try:
        return overview.update_entry(overview.default_root(), row_id, payload.field, payload.value)
    except overview.EditError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/order")
def save_wechat_bot_order(payload: WechatBotOrder) -> dict:
    try:
        return overview.save_order(overview.default_root(), payload.ids)
    except overview.EditError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/group-order")
def save_wechat_bot_group_order(payload: WechatBotGroupOrder) -> dict:
    """分组段的先后顺序，存在页面专用的 wechat-bots-page.json；不触发机器人重载。"""
    try:
        return overview.save_group_order(overview.default_root(), payload.groups)
    except overview.EditError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/xlsx")
def download_wechat_bots_xlsx() -> Response:
    return Response(
        rows_to_xlsx(overview.grouped_rows(default_rows(), overview.load_group_order(overview.default_root()))),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename*=UTF-8''wechat-bots.xlsx"},
    )
