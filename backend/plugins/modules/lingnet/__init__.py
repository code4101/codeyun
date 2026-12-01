"""灵网插件：本机 AI 主体由独立的 lingnet 包提供，CodeYun 只做宿主适配。

节点接口同时挂在 /api/lingnet 与 device-agent v1 的 /api/device-agent，
其他设备和微信中转仍可带 CodeYun 设备 token 访问本机。
网页登录账号以 cluster.lingnet 功能权限取得完整灵网管理能力，无需网站超管身份。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from lingnet import Host, Lingnet
from sqlmodel import Session, select

from backend.core.ai import resource_service
from backend.core.ai.resource_service import provider_api_key  # legacy public export
from backend.core.access.auth import get_current_active_user
from backend.core.access.feature_access import is_feature_access_allowed
from backend.core.access.feature_access_guard import ensure_feature_access
from backend.db import get_session
from backend.models import User

# 旧 Device Agent 的节点配置；灵网首次启动时沿用为默认值，之后以灵网配置页为准。
LEGACY_DEVICE_AGENT_CONFIG_KEY = "system:device_agent:config"
LEGACY_CONFIG_FIELDS = ("enabled", "display_name", "device_role", "local_context", "responsibilities")
PREVIEW_IDENTITY_PATH = "/api/lingnet-host/preview-identity"
PRODUCTION_IDENTITY_PATH = "/api/lingnet-host/production-identity"


def require_preview_identity_enabled() -> None:
    if os.environ.get("LINGNET2_PREVIEW_IDENTITY") != "1":
        raise HTTPException(404, "灵网二代身份预演未启用")


def require_lingnet_admin(
    current_user: User = Depends(get_current_active_user),
    session: Session = Depends(get_session),
) -> User:
    """灵网完整管理能力由功能授权决定，独立于网站超管身份；始终要求活跃登录账号。"""
    ensure_feature_access(session, feature_key="cluster.lingnet", current_user=current_user)
    return current_user


class CodeYunHost(Host):
    name = "CodeYun"
    legacy_default_folder_audience = "codeyun"
    _quota_resources_cache: tuple[float, list[dict[str, Any]]] | None = None

    def quota_resources(self) -> list[dict[str, Any]]:
        """额度只按 base_url 匹配供应；同一轮汇总的多次读取共享 2 秒资源列表。"""
        import time

        now = time.monotonic()
        cached = self._quota_resources_cache
        if cached and now - cached[0] < 2.0:
            return cached[1]
        items = self.list_resources() or []
        self._quota_resources_cache = (now, items)
        return items

    def maintenance_defaults(self, name: str) -> dict[str, Any]:
        if name != '凡修':
            return {}
        instructions = ('继续由本逻辑维护会话独占处理；不要启动其他修复agent。'
            '先检查工程运行权、到期队列、原正式Job和实际业务进展。正常则交回工程；'
            '故障须定位修复并通过原正式Job真实验收、核对next_time和实际派发。'
            '本轮结束后由灵网负责工程持权期间的定时检查，不创建Goal或自动化。')
        return {'label': '凡修维护', 'exclusive': True,
            'message': '【凡修维护唤醒】工程运行{minutes}分钟兜底检查：核对业务进展，发现静默停摆则接管修复。\n' + instructions,
            'event_template': '【凡修维护唤醒】{reason}\n' + instructions}

    def maintenance_observation(self, name: str) -> dict[str, Any]:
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

    def data_dir(self) -> Path:
        from backend.core.settings import get_settings

        return get_settings().data_dir

    def admin_dependency(self) -> Callable[..., Any]:
        return require_lingnet_admin

    def describe_admin(self, admin: Any) -> dict[str, Any] | None:
        """登录账号就是灵网用户；分组权限按这个 id 记，超管不写进权限配置。"""
        if not isinstance(admin, User):
            return None
        return {"id": str(admin.id), "name": admin.nickname or admin.username,
                "superuser": bool(admin.is_superuser)}

    def list_users(self) -> list[dict[str, Any]]:
        from backend.db import engine

        with Session(engine) as session:
            users = session.exec(select(User).where(User.is_active == True)  # noqa: E712
                                .order_by(User.is_superuser, User.username)).all()
        return [{"id": str(user.id), "name": user.nickname or user.username,
                 "superuser": bool(user.is_superuser)} for user in users]

    def node_id(self) -> str | None:
        from backend.core.devices.device import get_device_id

        return get_device_id()

    def verify_peer_token(self, token: str) -> bool:
        from backend.core.access.auth import validate_api_token_value

        try:
            validate_api_token_value(token)
        except HTTPException:
            return False
        return True

    def node_defaults(self) -> dict[str, Any]:
        from backend.core.settings import ROOT_DIR

        return {"cwd": str(ROOT_DIR), "device_role": "CodeYun 设备节点", **_legacy_device_agent_config()}

    def list_resources(self) -> list[dict[str, Any]] | None:
        return resource_service.list_model_resources()

    def get_resource(self, resource_id: str) -> dict[str, Any] | None:
        return resource_service.get_model_resource(resource_id)

    def resource_quota(self, resource_id: str) -> dict[str, Any] | None:
        from backend.core.ai.providers.quota import resource_quota

        return resource_quota(resource_id, self.quota_resources())

    def refresh_resource_quota(self, resource_id: str, *, force: bool = False) -> dict[str, Any] | None:
        from backend.core.ai.providers.quota import refresh_resource_quota
        return refresh_resource_quota(resource_id, self.quota_resources(), force=force)

    def save_resource(self, resource_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
        return resource_service.save_model_resource(resource_id, fields)

    def delete_resource(self, resource_id: str) -> bool:
        return resource_service.delete_model_resource(resource_id)

    def reorder_resources(self, ids: list[str]) -> bool:
        return resource_service.reorder_model_resources(ids)

    def list_apps(self) -> list[dict[str, Any]] | None:
        return resource_service.list_ai_apps()

    def save_app(self, app_id: str, chosen: dict[str, str]) -> None:
        resource_service.save_ai_app(app_id, chosen)


def _legacy_device_agent_config() -> dict[str, Any]:
    from sqlalchemy.exc import OperationalError
    from sqlmodel import Session

    from backend.db import engine
    from backend.models import AppSetting

    # 插件在应用导入时注册，早于迁移；新库还没有 appsetting 表时没有旧配置可沿用。
    try:
        with Session(engine) as session:
            row = session.get(AppSetting, LEGACY_DEVICE_AGENT_CONFIG_KEY)
    except OperationalError:
        return {}
    value = row.value if row is not None and isinstance(row.value, dict) else {}
    return {key: value[key] for key in LEGACY_CONFIG_FIELDS if value.get(key) not in (None, "")}


def register(app: FastAPI) -> None:
    from backend.core.runtime import lingnet2_service
    from backend.core.runtime.lingnet_service import register_runtime_proxy
    app.add_api_route(PREVIEW_IDENTITY_PATH, preview_identity, methods=["GET"],
                      dependencies=[Depends(require_preview_identity_enabled)], include_in_schema=False)
    app.add_api_route(PREVIEW_IDENTITY_PATH + "/accounts/{account_id}", preview_account_access, methods=["GET"],
                      dependencies=[Depends(require_preview_identity_enabled)],
                      include_in_schema=False)
    app.add_api_route(PREVIEW_IDENTITY_PATH + "/folder-owners", folder_owner_names, methods=["GET"],
                      dependencies=[Depends(require_preview_identity_enabled)], include_in_schema=False)
    app.add_api_route(PRODUCTION_IDENTITY_PATH, preview_identity, methods=["GET"],
                      dependencies=[Depends(lingnet2_service.require_identity)], include_in_schema=False)
    app.add_api_route(PRODUCTION_IDENTITY_PATH + "/accounts/{account_id}", preview_account_access, methods=["GET"],
                      dependencies=[Depends(lingnet2_service.require_identity)], include_in_schema=False)
    app.add_api_route(PRODUCTION_IDENTITY_PATH + "/folder-owners", folder_owner_names, methods=["GET"],
                      dependencies=[Depends(lingnet2_service.require_identity)], include_in_schema=False)
    lingnet2_service.register(app)
    register_runtime_proxy(app)


def preview_identity(response: Response, user: User = Depends(require_lingnet_admin)):
    response.headers["Cache-Control"] = "no-store"
    identity = CodeYunHost().describe_admin(user)
    return {**(identity or {}), "issuer": "codeyun"}


def preview_account_access(account_id: int, response: Response, session: Session = Depends(get_session),
                           reviewer: User = Depends(get_current_active_user)):
    if not reviewer.is_superuser:
        raise HTTPException(403, "仅超管可核验迁移账号")
    response.headers["Cache-Control"] = "no-store"
    user = session.get(User, account_id) if 0 < account_id < 2**63 else None
    if user is None:
        return {"issuer": "codeyun", "id": str(account_id), "exists": False}
    allowed = user.is_active and is_feature_access_allowed(session, feature_key="cluster.lingnet", current_user=user)
    return {"issuer": "codeyun", "id": str(user.id), "exists": True, "active": bool(user.is_active),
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
