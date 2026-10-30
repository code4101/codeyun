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


class WechatBotGroupMembers(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=500)
    group: str = Field(default='', max_length=80)


class WechatBotGroupSetting(BaseModel):
    group: str = Field(min_length=1, max_length=80)
    field: str = Field(min_length=1, max_length=40)
    value: Any = None


class WechatBotGroupRename(BaseModel):
    old: str = Field(min_length=1, max_length=80)
    new: str = Field(min_length=1, max_length=80)


class WechatBotFollowGroup(BaseModel):
    field: str = Field(min_length=1, max_length=40)


def _edit(action):
    try:
        return action()
    except overview.EditError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("")
def list_wechat_bots() -> dict:
    """配置表：每行是一个旧 hook 或直连聊天，按用户排好的顺序；不含 wxid、chat_id 与凭据。

    group_settings 是组头上设的档位/智能体；行的 overrides 列出与组值不同（单独设置）的字段。
    """
    root = overview.default_root()
    settings = overview.load_group_settings(root)
    return {"rows": overview.annotate_rows(default_rows(), settings), "options": overview.edit_options(),
            "group_order": overview.load_group_order(root), "group_settings": settings}


@router.patch("/{row_id}")
def update_wechat_bot(row_id: str, payload: WechatBotFieldUpdate) -> dict:
    """改一个白名单字段并写回对应配置；旧版有变化时请求空闲后平滑重载。改 group 等同放入该组（跟组）。"""
    root = overview.default_root()
    if payload.field == 'group':
        return _edit(lambda: overview.assign_group(root, [row_id], payload.value if isinstance(payload.value, str) else ''))
    return _edit(lambda: overview.update_entry(root, row_id, payload.field, payload.value))


@router.post("/{row_id}/follow-group")
def follow_wechat_bot_group(row_id: str, payload: WechatBotFollowGroup) -> dict:
    """单条恢复跟组：把组头上的值写回这一条。"""
    return _edit(lambda: overview.reset_to_group(overview.default_root(), row_id, payload.field))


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


@router.put("/groups/members")
def assign_wechat_bot_group(payload: WechatBotGroupMembers) -> dict:
    """把若干条放进分组（group 为空即移出）；进组后组头上设了的项写进这些条。"""
    return _edit(lambda: overview.assign_group(overview.default_root(), payload.ids, payload.group))


@router.put("/groups/settings")
def set_wechat_bot_group_setting(payload: WechatBotGroupSetting) -> dict:
    """组头上设档位/跟聊分钟/智能体（value 为 null 即取消）；跟组的成员一起改，单独设置过的不动。"""
    return _edit(lambda: overview.set_group_setting(overview.default_root(), payload.group, payload.field,
                                                    payload.value))


@router.put("/groups/rename")
def rename_wechat_bot_group(payload: WechatBotGroupRename) -> dict:
    return _edit(lambda: overview.rename_group(overview.default_root(), payload.old, payload.new))


@router.delete("/groups")
def delete_wechat_bot_group(name: str) -> dict:
    """删分组：成员移到未分组，各自的值不变。"""
    return _edit(lambda: overview.delete_group(overview.default_root(), name))


@router.get("/xlsx")
def download_wechat_bots_xlsx() -> Response:
    return Response(
        rows_to_xlsx(overview.grouped_rows(default_rows(), overview.load_group_order(overview.default_root()))),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename*=UTF-8''wechat-bots.xlsx"},
    )
