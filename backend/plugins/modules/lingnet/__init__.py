"""灵网插件：本机 AI 主体由独立的 lingnet 包提供，CodeYun 只做宿主适配。

节点接口同时挂在 /api/lingnet 与 device-agent v1 的 /api/device-agent，
其他设备和微信中转仍可带 CodeYun 设备 token 访问本机。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, HTTPException
from lingnet import Host, Lingnet

# 旧 Device Agent 的节点配置；灵网首次启动时沿用为默认值，之后以灵网配置页为准。
LEGACY_DEVICE_AGENT_CONFIG_KEY = "system:device_agent:config"
LEGACY_CONFIG_FIELDS = ("enabled", "display_name", "device_role", "local_context", "responsibilities")


class CodeYunHost(Host):
    name = "CodeYun"

    def data_dir(self) -> Path:
        from backend.core.settings import get_settings

        return get_settings().data_dir

    def admin_dependency(self) -> Callable[..., Any]:
        from backend.core.access.auth import get_current_active_superuser

        return get_current_active_superuser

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
        try:
            return _list_model_resources()
        except Exception:
            return []

    def get_resource(self, resource_id: str) -> dict[str, Any] | None:
        try:
            return _get_model_resource(resource_id)
        except Exception:
            return None


def _resource_owner_id(session: Any) -> int | None:
    """模型资源取自 AI 配置页里最早创建、且保存过 Key 的活跃超级管理员。"""
    from sqlmodel import select

    from backend.core.ai.chat_user_config import list_user_ai_chat_provider_configs
    from backend.models import User

    statement = (
        select(User.id)
        .where(User.is_superuser == True, User.is_active == True)  # noqa: E712
        .order_by(User.created_at, User.id)
    )
    for user_id in session.exec(statement).all():
        if any(config["has_api_key"] for config in list_user_ai_chat_provider_configs(session, user_id)):
            return user_id
    return None


def _model_resource_items(session: Any, user_id: int) -> list[dict[str, Any]]:
    from backend.core.ai.chat import list_ai_provider_summaries
    from backend.core.ai.chat_user_config import (
        list_user_ai_chat_custom_provider_configs,
        list_user_ai_chat_provider_configs,
    )

    catalog = {
        item["id"]: item
        for item in list_ai_provider_summaries(
            extra_providers=list_user_ai_chat_custom_provider_configs(session, user_id),
        )
    }
    items: list[dict[str, Any]] = []
    for config in list_user_ai_chat_provider_configs(session, user_id):
        if not config["has_api_key"]:
            continue
        provider_id = config["provider"]
        provider = catalog.get(provider_id, {})
        active_key = next((key for key in config["keys"] if key["is_active"]), config["keys"][0])
        item = {
            "id": provider_id,
            "label": provider.get("label") or provider_id,
            "kind": provider.get("kind") or "openai_compatible",
            "base_url": config["base_url"] or provider.get("base_url") or "",
            "default_model": config["preferred_model"] or provider.get("default_model") or "",
            "models": list(config["preferred_models"]) or list(provider.get("models") or []),
            "key_hint": active_key["masked_value"],
            "_provider_id": provider_id,
            "_key_id": None,
        }
        if not config.get("has_key_models"):
            items.append(item)
            continue
        # 带 Key 级模型清单的来源按 Key 展开：资源 id = 来源 id-Key 标签
        for key in config["keys"]:
            key_models = list(key.get("models") or []) or item["models"]
            suffix = re.sub(r"[^a-z0-9]+", "-", (key["label"] or key["id"]).lower()).strip("-") or key["id"]
            items.append({
                **item,
                "id": f"{provider_id}-{suffix}",
                "label": f"{item['label']} · {key['label'] or suffix}",
                "default_model": key_models[0] if key_models else item["default_model"],
                "models": key_models,
                "key_hint": key["masked_value"],
                "_key_id": key["id"],
            })
    return items


def _public_resource(item: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in item.items() if not key.startswith("_")}


def _list_model_resources() -> list[dict[str, Any]]:
    from sqlmodel import Session

    from backend.db import engine

    with Session(engine) as session:
        user_id = _resource_owner_id(session)
        return [_public_resource(item) for item in _model_resource_items(session, user_id)] if user_id is not None else []


def _get_model_resource(resource_id: str) -> dict[str, Any] | None:
    from sqlmodel import Session

    from backend.core.ai.chat_user_config import get_user_ai_chat_provider_runtime_config
    from backend.db import engine

    with Session(engine) as session:
        user_id = _resource_owner_id(session)
        if user_id is None:
            return None
        item = next((entry for entry in _model_resource_items(session, user_id) if entry["id"] == resource_id), None)
        if item is None:
            return None
        api_key = get_user_ai_chat_provider_runtime_config(
            session, user_id, item["_provider_id"], key_id=item["_key_id"],
        )["api_key"]
    return {**_public_resource(item), "api_key": api_key} if api_key else None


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
    lingnet = Lingnet(CodeYunHost())
    for router in lingnet.routers():
        app.include_router(router)
    lingnet.startup()
    app.state.lingnet = lingnet
