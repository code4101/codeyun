"""灵网插件：CodeYun 只提供宿主账号、资源与运行观察，灵网本身独立运行。

节点接口同时挂在 /api/lingnet 与 device-agent v1 的 /api/device-agent，
其他设备和微信中转仍可带 CodeYun 设备 token 访问本机。
网页登录账号以 cluster.lingnet 功能权限进入灵网；分组可见性与读写仍由灵网自身分组权限控制，
不因拥有该功能权限而获得超管身份或未授权的分组数据。
灵网已归入「AI工具」导航目录；权限键与旧地址保持稳定，兼容既有授权和外部链接。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from sqlmodel import Session, select

from backend.core.access.auth import get_current_active_user
from backend.core.access.feature_access import is_feature_access_allowed
from backend.core.access.feature_access_guard import ensure_feature_access
from backend.db import get_session
from backend.models import User

PREVIEW_IDENTITY_PATH = "/api/lingnet-host/preview-identity"
PRODUCTION_IDENTITY_PATH = "/api/lingnet-host/production-identity"


def require_preview_identity_enabled() -> None:
    if os.environ.get("LINGNET_PREVIEW_IDENTITY") != "1":
        raise HTTPException(404, "灵网身份预演未启用")


def require_lingnet_admin(
    current_user: User = Depends(get_current_active_user),
    session: Session = Depends(get_session),
) -> User:
    """灵网完整管理能力由功能授权决定，独立于网站超管身份；始终要求活跃登录账号。"""
    ensure_feature_access(session, feature_key="cluster.lingnet", current_user=current_user)
    return current_user


def maintenance_defaults(name: str) -> dict[str, Any]:
    if name != '凡修':
        return {}
    instructions = ('继续由本逻辑维护会话独占处理；不要启动其他修复agent。'
        '先检查工程运行权、到期队列、原正式Job和实际业务进展。正常则交回工程；'
        '故障须定位修复并通过原正式Job真实验收、核对next_time和实际派发。'
        '本轮结束后由灵网负责工程持权期间的定时检查，不创建Goal或自动化。')
    return {'label': '凡修维护', 'exclusive': True,
        'message': '【凡修维护唤醒】工程运行{minutes}分钟兜底检查：核对业务进展，发现静默停摆则接管修复。\n' + instructions,
        'event_template': '【凡修维护唤醒】{reason}\n' + instructions}


def maintenance_observation(name: str) -> dict[str, Any]:
    if name != '凡修':
        return {}
    from backend.core.fanxiu.data_annotation.kernel_scheduler_control import (
        read_scheduler_settings, active_dispatch_holds, kernel_scheduler_status)
    holds = active_dispatch_holds()
    engineering = bool(read_scheduler_settings().get('job_group_enabled'))
    error = '；'.join(str(hold.get('reason') or hold.get('label')) for hold in holds.values())
    if not engineering:
        from backend.core.fanxiu.behavior_tree.jupyter_kernel import fanxiu_kernel_manager_status
        if fanxiu_kernel_manager_status().get('execution_state') == 'busy':
            return {'engineering': False, 'busy': True}
    if not engineering and not error:
        status = kernel_scheduler_status()
        if not status.get('running') and status.get('kernel', {}).get('execution_state') != 'busy':
            error = '维护会话已空闲，但工程运行权尚未归还：核验原作业终态并完成交接，不能停在无人运行状态。'
    return {'engineering': engineering, 'error': error}


def verify_peer_token(token: str) -> bool:
    from backend.core.access.auth import validate_api_token_value

    try:
        validate_api_token_value(token)
    except HTTPException:
        return False
    return True


def describe_admin(admin: Any) -> dict[str, Any] | None:
    """登录账号就是灵网用户；分组权限按这个 id 记，超管不写进权限配置。"""
    if not isinstance(admin, User):
        return None
    return {"id": str(admin.id), "name": admin.nickname or admin.username,
            "superuser": bool(admin.is_superuser)}


def list_accounts(session: Session) -> list[dict[str, Any]]:
    users = session.exec(select(User).where(User.is_active == True)  # noqa: E712
                         .order_by(User.is_superuser, User.username)).all()
    return [account for user in users if (account := describe_admin(user)) is not None]


def register(app: FastAPI) -> None:
    from backend.core.runtime import lingnet_combinations, lingnet_service
    app.add_api_route(PREVIEW_IDENTITY_PATH, preview_identity, methods=["GET"],
                      dependencies=[Depends(require_preview_identity_enabled)], include_in_schema=False)
    app.add_api_route(PREVIEW_IDENTITY_PATH + "/accounts", preview_accounts, methods=["GET"],
                      dependencies=[Depends(require_preview_identity_enabled)], include_in_schema=False)
    app.add_api_route(PREVIEW_IDENTITY_PATH + "/accounts/{account_id}", preview_account_access, methods=["GET"],
                      dependencies=[Depends(require_preview_identity_enabled)],
                      include_in_schema=False)
    app.add_api_route(PREVIEW_IDENTITY_PATH + "/folder-owners", folder_owner_names, methods=["GET"],
                      dependencies=[Depends(require_preview_identity_enabled)], include_in_schema=False)
    app.add_api_route(PRODUCTION_IDENTITY_PATH, preview_identity, methods=["GET"], include_in_schema=False)
    app.add_api_route(PRODUCTION_IDENTITY_PATH + "/accounts", preview_accounts, methods=["GET"],
                      include_in_schema=False)
    app.add_api_route(PRODUCTION_IDENTITY_PATH + "/accounts/{account_id}", preview_account_access, methods=["GET"],
                      include_in_schema=False)
    app.add_api_route(PRODUCTION_IDENTITY_PATH + "/folder-owners", folder_owner_names, methods=["GET"],
                      include_in_schema=False)
    # The original AI combination store stays authoritative; LingNet2 only
    # receives a host bridge for viewing and editing it with the same account.
    app.include_router(lingnet_combinations.router, dependencies=[Depends(require_lingnet_admin)])
    lingnet_service.register(app)


def preview_identity(response: Response, user: User = Depends(require_lingnet_admin)):
    response.headers["Cache-Control"] = "no-store"
    identity = describe_admin(user)
    return {**(identity or {}), "issuer": "codeyun"}


def preview_accounts(response: Response, session: Session = Depends(get_session),
                     reviewer: User = Depends(get_current_active_user)):
    """超管切换身份时读取可选账号；只返回活跃账号，权限判断仍在灵网侧取交集。"""
    if not reviewer.is_superuser:
        raise HTTPException(403, "仅超管可切换身份")
    response.headers["Cache-Control"] = "no-store"
    return {"issuer": "codeyun", "accounts": list_accounts(session)}


def preview_account_access(account_id: int, response: Response, session: Session = Depends(get_session),
                           reviewer: User = Depends(get_current_active_user)):
    if not reviewer.is_superuser:
        raise HTTPException(403, "仅超管可核验迁移账号")
    response.headers["Cache-Control"] = "no-store"
    user = session.get(User, account_id) if 0 < account_id < 2**63 else None
    if user is None:
        return {"issuer": "codeyun", "id": str(account_id), "exists": False}
    allowed = user.is_active and is_feature_access_allowed(session, feature_key="cluster.lingnet", current_user=user)
    return {"issuer": "codeyun", "id": str(user.id), "name": user.nickname or user.username,
            "exists": True, "active": bool(user.is_active),
            "preview": bool(allowed), "canonical": bool(allowed), "superuser": bool(user.is_superuser)}


def folder_owner_names(response: Response, ids: str = Query(min_length=1, max_length=1280),
                       session: Session = Depends(get_session), _user: User = Depends(require_lingnet_admin)):
    """Look up public display names for the IDs in the caller's LingNet folder view."""
    keys = ids.split(',')
    if (len(keys) > 64 or any(not key.isascii() or not key.isdecimal() or not 0 < int(key) < 2**63 for key in keys)):
        raise HTTPException(422, "分组拥有者编号无效")
    account_ids = {int(key) for key in keys}
    accounts = session.exec(select(User).where(User.id.in_(account_ids), User.is_active == True)).all()  # noqa: E712
    response.headers['Cache-Control'] = 'no-store'
    return {'issuer': 'codeyun', 'names': {str(account.id): account.nickname or account.username for account in accounts}}
