"""灵网插件：本机 AI 主体由独立的 lingnet 包提供，CodeYun 只做宿主适配。

节点接口同时挂在 /api/lingnet 与 device-agent v1 的 /api/device-agent，
其他设备和微信中转仍可带 CodeYun 设备 token 访问本机。
网页登录账号以 cluster.lingnet 功能权限取得完整灵网管理能力，无需网站超管身份。
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any, Callable

from fastapi import Depends, FastAPI, HTTPException
from lingnet import Host, Lingnet
from lingnet.errors import LingnetError
from sqlmodel import Session

from backend.core.access.auth import get_current_active_user
from backend.core.access.feature_access_guard import ensure_feature_access
from backend.db import get_session
from backend.models import User

# 旧 Device Agent 的节点配置；灵网首次启动时沿用为默认值，之后以灵网配置页为准。
LEGACY_DEVICE_AGENT_CONFIG_KEY = "system:device_agent:config"
LEGACY_CONFIG_FIELDS = ("enabled", "display_name", "device_role", "local_context", "responsibilities")


def require_lingnet_admin(
    current_user: User = Depends(get_current_active_user),
    session: Session = Depends(get_session),
) -> User:
    """灵网完整管理能力由功能授权决定，独立于网站超管身份；始终要求活跃登录账号。"""
    ensure_feature_access(session, feature_key="cluster.lingnet", current_user=current_user)
    return current_user


class CodeYunHost(Host):
    name = "CodeYun"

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
        from sqlmodel import select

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
        try:
            return _list_model_resources()
        except Exception:
            return []

    def get_resource(self, resource_id: str) -> dict[str, Any] | None:
        try:
            return _get_model_resource(resource_id)
        except LingnetError:
            raise  # 停用等业务拒绝要带原因返回给调用方，不能当成“没有这个资源”
        except Exception:
            return None

    def resource_quota(self, resource_id: str) -> dict[str, Any] | None:
        from backend.core.provider_quota import resource_quota

        return resource_quota(resource_id, self.list_resources() or [])

    def refresh_resource_quota(self, resource_id: str, *, force: bool = False) -> dict[str, Any] | None:
        from backend.core.provider_quota import refresh_resource_quota
        return refresh_resource_quota(resource_id, self.list_resources() or [], force=force)

    def save_resource(self, resource_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
        from backend.core.ai.resource_model_catalog import refresh_resource_model_catalog
        if fields.get('refresh_models'):
            return refresh_resource_model_catalog(resource_id, force=bool(fields.get('force_refresh')))
        from filelock import FileLock
        from backend.core.settings import get_settings
        lock = get_settings().data_dir / 'cache' / 'resource-model-catalog' / 'write.lock'
        lock.parent.mkdir(parents=True, exist_ok=True)
        with FileLock(str(lock), timeout=60):
            return _save_model_resource(resource_id, fields)

    def delete_resource(self, resource_id: str) -> bool:
        return _delete_model_resource(resource_id)

    def reorder_resources(self, ids: list[str]) -> bool:
        return _reorder_model_resources(ids)

    def list_apps(self) -> list[dict[str, Any]] | None:
        return _list_ai_apps()

    def save_app(self, app_id: str, chosen: dict[str, str]) -> None:
        _save_ai_app(app_id, chosen)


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
    from backend.core.ai.resource_model_catalog import read_resource_model_catalog, resource_model_families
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
    rank = {provider_id: index for index, provider_id in enumerate(_provider_display_order(session, user_id, list(catalog)))}
    configs = sorted(
        list_user_ai_chat_provider_configs(session, user_id),
        key=lambda config: (rank.get(_card_id(config["provider"]), len(rank)), config["provider"]),
    )
    items: list[dict[str, Any]] = []
    for config in configs:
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
            # 停用只禁止运行取 Key；模型目录与配置继续保留。
            "disabled": config["disabled"],
            "disabled_reason": config["disabled_reason"],
            "_provider_id": provider_id,
            "_key_id": None,
        }
        # 勾选清空后仍保持 Key 级资源身份，不能因空清单塌缩成整个供应商。
        has_key_catalog = any(read_resource_model_catalog(session, user_id,
            f"{provider_id}-{re.sub(r'[^a-z0-9]+', '-', (key['label'] or key['id']).lower()).strip('-') or key['id']}")
            for key in config['keys'])
        if not config.get("has_key_models") and not has_key_catalog:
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
    for item in items:
        catalog = read_resource_model_catalog(session, user_id, item['id'])
        if catalog:
            item['model_catalog'] = catalog
            if catalog.get('empty_selection'):
                item['models'] = []
                item['default_model'] = ''
        item['model_families'] = resource_model_families(catalog, item['models'])
    return items


def _card_id(provider_id: str) -> str:
    """配置里的旧 DeepSeek 来源 id 在页面上显示为 DS 卡片。"""
    from backend.core.ai.chat import DS_RESOURCE_ID, LEGACY_DEEPSEEK_PROVIDER_IDS

    return DS_RESOURCE_ID if provider_id in LEGACY_DEEPSEEK_PROVIDER_IDS else provider_id


def _provider_display_order(session: Any, user_id: int, default_ids: list[str]) -> list[str]:
    """同 AI 配置页左栏：用户排过的来源按其顺序在前，其余按默认目录顺序在后。"""
    from backend.core.ai.provider_visibility import list_user_ai_provider_order

    saved = list_user_ai_provider_order(session, user_id)
    return [*saved, *(provider_id for provider_id in default_ids if provider_id not in saved)]


def _public_resource(item: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in item.items() if not key.startswith("_")}


def _list_model_resources() -> list[dict[str, Any]]:
    from sqlmodel import Session

    from backend.core.provider_balances import balance_provider_for, read_provider_balances
    from backend.db import engine

    with Session(engine) as session:
        user_id = _resource_owner_id(session)
        items = [_public_resource(item) for item in _model_resource_items(session, user_id)] if user_id is not None else []
    balances = read_provider_balances()
    for item in items:
        provider_id = balance_provider_for(item["base_url"])
        # 闲忙属于官方供应渠道的实时元数据，不依赖余额是否已采集。
        if provider_id == "deepseek":
            try:
                from backend.core.deepseek_pricing import deepseek_phase_status

                item["availability"] = deepseek_phase_status()
            except Exception:  # noqa: BLE001 - 状态读取失败不影响供应与模型列表
                pass
        balance = balances.get(provider_id or "")
        if balance:
            item["balance"] = dict(balance)
    return items


def provider_api_key(provider_id: str) -> str:
    """AI 配置里该来源当前启用的 Key（余额采集用）；没有返回空串。"""
    from sqlmodel import Session

    from backend.core.ai.chat_user_config import get_user_ai_chat_provider_runtime_config
    from backend.db import engine

    with Session(engine) as session:
        user_id = _resource_owner_id(session)
        if user_id is None:
            return ""
        items = [item for item in _model_resource_items(session, user_id) if item["_provider_id"] == provider_id]
        if not items or any(item["disabled"] for item in items):
            return ""
        return str(get_user_ai_chat_provider_runtime_config(session, user_id, provider_id)["api_key"] or "")


def _get_model_resource(resource_id: str) -> dict[str, Any] | None:
    from sqlmodel import Session

    from backend.core.ai.chat_user_config import get_user_ai_chat_provider_runtime_config, provider_disabled_message
    from backend.db import engine

    with Session(engine) as session:
        user_id = _resource_owner_id(session)
        if user_id is None:
            return None
        item = next((entry for entry in _model_resource_items(session, user_id) if entry["id"] == resource_id), None)
        if item is None:
            return None
        if item["disabled"]:
            raise LingnetError(provider_disabled_message(resource_id, item["disabled_reason"]))
        api_key = get_user_ai_chat_provider_runtime_config(
            session, user_id, item["_provider_id"], key_id=item["_key_id"],
        )["api_key"]
    return {**_public_resource(item), "api_key": api_key} if api_key else None


def _resource_writer_id(session: Any) -> int | None:
    """写入沿用读取的属主；还没有任何 Key 时落到最早创建的活跃超级管理员。"""
    from sqlmodel import select

    from backend.models import User

    user_id = _resource_owner_id(session)
    if user_id is not None:
        return user_id
    statement = (
        select(User.id)
        .where(User.is_superuser == True, User.is_active == True)  # noqa: E712
        .order_by(User.created_at, User.id)
    )
    return session.exec(statement).first()


def _ordered_models(models: list[str], default_model: str | None) -> list[str]:
    """AI 配置里清单首项即默认模型：把 default_model 放到首位。"""
    default_model = (default_model or "").strip()
    if not default_model:
        return models
    return [default_model, *(name for name in models if name != default_model)]


def _save_model_resource(resource_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    from sqlmodel import Session

    from backend.core.ai.chat_user_config import (
        AiChatUserConfigError,
        list_user_ai_chat_custom_providers,
        list_user_ai_chat_provider_configs,
        save_user_ai_chat_custom_provider,
        save_user_ai_chat_provider_config,
        set_user_ai_chat_provider_disabled,
        update_user_ai_chat_custom_provider,
        update_user_ai_chat_provider_api_key,
    )
    from backend.db import engine

    resource_id = (resource_id or "").strip()
    api_key = str(fields.get("api_key") or "").strip()
    models = [str(name).strip() for name in fields["models"] if str(name).strip()] if fields.get("models") is not None else None
    default_model = fields.get("default_model")
    with Session(engine) as session:
        user_id = _resource_writer_id(session)
        if user_id is None:
            raise ValueError("本机没有可写入 AI 配置的超级管理员")
        from backend.core.ai.resource_model_catalog import (
            read_resource_model_catalog, save_resource_model_catalog, merge_resource_model_catalog,
            select_resource_families)
        catalog = read_resource_model_catalog(session, user_id, resource_id) if resource_id else {}
        if fields.get('discovered_models') is not None:
            current = next((r for r in _model_resource_items(session, user_id) if r['id'] == resource_id), None)
            if current is None:
                raise ValueError(f'资源不存在：{resource_id}')
            catalog, models = merge_resource_model_catalog(catalog, fields['discovered_models'], current['models'])
            catalog['base_url'] = current['base_url']
            if fields.get('catalog_source') == 'public':
                catalog.update(source_status='public', source_url=fields.get('catalog_source_url', ''))
        elif fields.get('enabled_families') is not None:
            current = next((r for r in _model_resource_items(session, user_id) if r['id'] == resource_id), None)
            if current is None:
                raise ValueError('供应不存在')
            catalog, models = select_resource_families(catalog, current['models'], fields['enabled_families'])
        elif models is not None and resource_id:
            catalog = {**catalog, 'empty_selection': not models}
            catalog.setdefault('available', list(models))
            from lingnet.combos import catalog_family_of, normalize_catalog_family
            catalog['enabled_families'] = sorted({normalize_catalog_family(f) for f in catalog.get('enabled_families', [])} | {catalog_family_of(m) for m in models})
            # 手工编辑不伪造接口更新时间；下次打开仍会按需发现完整目录。
        if fields.get('catalog_error'):
            catalog.setdefault('available', [])
            catalog.update(error=str(fields['catalog_error'])[:180], last_attempt_at=time.time(),
                           source_status='public' if fields.get('catalog_source') == 'public' else 'unavailable')
        changed_source = bool(catalog and (api_key or (fields.get('base_url') and fields['base_url'] != catalog.get('base_url', fields['base_url']))))
        if changed_source:
            catalog.pop('updated_at', None)
            catalog.pop('last_attempt_at', None)
            catalog['source_status'] = 'unverified'
            catalog['error'] = ''
        pending_catalog = catalog if models is not None or fields.get('catalog_error') or changed_source else None
        try:
            if not resource_id and fields.get("sibling"):
                return _add_sibling_key(session, user_id, str(fields["sibling"]), str(fields.get("label") or ""), api_key, models)
            if resource_id and fields.get("disabled") is not None:
                item = next((entry for entry in _model_resource_items(session, user_id) if entry["id"] == resource_id), None)
                if item is None:
                    raise ValueError(f"资源不存在：{resource_id}")
                # 点击灵网供应开关即为明确的启停操作，直接写回共享配置。
                set_user_ai_chat_provider_disabled(
                    session, user_id, item["_provider_id"], bool(fields["disabled"]),
                    reason="在灵网搭配页停用" if fields["disabled"] else None,
                )
            if not resource_id:
                if not api_key:
                    raise ValueError("新建资源需要提供 api_key")
                custom = save_user_ai_chat_custom_provider(
                    session, user_id, label=str(fields.get("label") or ""), kind=fields.get("kind"),
                    visibility="private", base_url=str(fields.get("base_url") or ""),
                    default_model=default_model, models=models,
                )
                resource_id = custom["id"]
                save_user_ai_chat_provider_config(
                    session, user_id, resource_id,
                    preferred_models=_ordered_models(models or [], default_model or custom["default_model"]),
                    api_key=api_key,
                )
            else:
                item = next((entry for entry in _model_resource_items(session, user_id) if entry["id"] == resource_id), None)
                if item is None:
                    raise ValueError(f"资源不存在：{resource_id}")
                provider_id, key_id = item["_provider_id"], item["_key_id"]
                custom_ids = {entry["id"] for entry in list_user_ai_chat_custom_providers(session, user_id)}
                renamed = {name: fields[name] for name in ("label", "kind") if fields.get(name) not in (None, "", item[name])}
                if renamed:
                    if provider_id not in custom_ids or key_id is not None:
                        raise ValueError("只有自定义来源（未按 Key 展开）能改 label/kind")
                    update_user_ai_chat_custom_provider(session, user_id, provider_id, **renamed)
                if fields.get("base_url") not in (None, "", item["base_url"]):
                    base_url = str(fields["base_url"])
                    if provider_id in custom_ids:
                        update_user_ai_chat_custom_provider(session, user_id, provider_id, base_url=base_url)
                    save_user_ai_chat_provider_config(session, user_id, provider_id, base_url=base_url)
                if models is not None or default_model:
                    next_models = _ordered_models(item["models"] if models is None else models, default_model)
                    if key_id is not None:
                        update_user_ai_chat_provider_api_key(session, user_id, provider_id, key_id, models=next_models)
                    else:
                        save_user_ai_chat_provider_config(session, user_id, provider_id, preferred_models=next_models)
                if api_key:
                    if key_id is None:
                        config = next(c for c in list_user_ai_chat_provider_configs(session, user_id) if c["provider"] == provider_id)
                        key_id = config["active_key_id"]
                    update_user_ai_chat_provider_api_key(session, user_id, provider_id, key_id, api_key=api_key)
        except AiChatUserConfigError as exc:
            raise ValueError(str(exc)) from exc
        if pending_catalog is not None and resource_id:
            save_resource_model_catalog(session, user_id, resource_id, pending_catalog)
        saved = next((entry for entry in _model_resource_items(session, user_id) if entry["id"] == resource_id), None)
        if saved is None:
            # 按 Key 展开的资源 id 由 Key 标签派生，改动后仍可按来源前缀找回
            saved = next((entry for entry in _model_resource_items(session, user_id) if entry["_provider_id"] == resource_id), None)
    return _public_resource(saved) if saved is not None else None


def _add_sibling_key(session: Any, user_id: int, sibling: str, label: str, api_key: str,
                     models: list[str] | None) -> dict[str, Any] | None:
    """给 sibling 所属来源再加一把 Key（带自己的模型清单）；原来启用的 Key 不变。"""
    from backend.core.ai.chat_user_config import (
        activate_user_ai_chat_provider_api_key,
        list_user_ai_chat_provider_configs,
        save_user_ai_chat_provider_config,
        update_user_ai_chat_provider_api_key,
    )

    if not api_key:
        raise ValueError("新 Key 要填 Key")
    item = next((entry for entry in _model_resource_items(session, user_id) if entry["id"] == sibling), None)
    if item is None:
        raise ValueError(f"资源不存在：{sibling}")
    provider_id = item["_provider_id"]

    def config() -> dict[str, Any]:
        return next(c for c in list_user_ai_chat_provider_configs(session, user_id) if c["provider"] == provider_id)

    before = config()
    old_ids = {key["id"] for key in before["keys"]}
    save_user_ai_chat_provider_config(session, user_id, provider_id, api_key=api_key, api_key_label=label.strip() or None)
    new_id = next(key["id"] for key in config()["keys"] if key["id"] not in old_ids)
    if before["active_key_id"]:
        activate_user_ai_chat_provider_api_key(session, user_id, provider_id, before["active_key_id"])
    if models:
        update_user_ai_chat_provider_api_key(session, user_id, provider_id, new_id, models=models)
    saved = next((entry for entry in _model_resource_items(session, user_id) if entry["_key_id"] == new_id), None)
    return _public_resource(saved or item)


# ---------- 业务：AI 配置「业务」里各功能用哪个来源、模型，在灵网「应用」里看和改 ----------

def _app_resource(items: list[dict[str, Any]], provider: str, model: str) -> str:
    """业务存的是来源 id（按 Key 展开的来源按模型挑 Key）：换成灵网资源 id；对不上就原样返回来源 id。"""
    matches = [item for item in items if provider in (item["_provider_id"], _card_id(item["_provider_id"]))]
    hit = next((item for item in matches if model and model in item["models"]), None) or (matches[0] if matches else None)
    return hit["id"] if hit else provider


def _list_ai_apps() -> list[dict[str, Any]]:
    from sqlmodel import Session

    from backend.core.ai import app_config as ac
    from backend.db import engine

    with Session(engine) as session:
        user_id = _resource_owner_id(session)
        if user_id is None:
            return []
        items = _model_resource_items(session, user_id)
        saved = ac._load_app_config_map(session, user_id)
        rows = []
        for definition in ac.AI_APP_DEFINITIONS:
            app_id = definition["id"]
            config = ac.get_user_ai_app_config(session, user_id, app_id)
            provider, model = config["provider"], config["model"]
            row = {"id": app_id, "label": definition["label"], "group": definition.get("group") or "",
                   "note": definition.get("description") or "", "custom": app_id in saved,
                   "enabled": config["enabled"], "model": model, "resource": ""}
            if app_id in ac._LOCAL_CC_APP_IDS:  # 固定用本机 Claude Code
                row |= {"harness": "claude-code", "harnesses": ["claude-code"], "model": ""}
            elif ac._is_codex_cli_provider(provider):
                row |= {"harness": "codex", "harnesses": ["api", "codex"]}
            else:
                resource = _app_resource(items, provider, model)
                item = next((entry for entry in items if entry["id"] == resource), None)
                # 没指定模型时运行时用来源的首选模型
                row |= {"harness": "api", "harnesses": ["api", "codex"], "resource": resource,
                        "model": model or (item["default_model"] if item else "")}
            rows.append(row)
        return rows


def _save_ai_app(app_id: str, chosen: dict[str, str]) -> None:
    from sqlmodel import Session

    from backend.core.ai import app_config as ac
    from backend.db import engine

    with Session(engine) as session:
        user_id = _resource_writer_id(session)
        if user_id is None:
            raise LingnetError("本机没有可写入 AI 配置的超级管理员")
        try:
            if not chosen:  # 恢复默认
                apps = ac._load_app_config_map(session, user_id)
                if apps.pop(ac._normalize_app_id(app_id), None) is not None:
                    ac._save_app_config_map(session, user_id, apps)
                return
            enabled = ac.get_user_ai_app_config(session, user_id, app_id)["enabled"]
            harness = chosen.get("harness") or ""
            if app_id in ac._LOCAL_CC_APP_IDS:
                if harness != "claude-code":
                    raise LingnetError("这个业务固定用本机 Claude Code")
                return
            if harness == "codex":
                ac.save_user_ai_app_config(session, user_id, app_id, enabled=enabled,
                                           provider=ac.AI_APP_CODEX_CLI_PROVIDER, model=chosen.get("model") or "")
                return
            if harness != "api":
                raise LingnetError(f"业务不支持 {harness}")
            item = next((entry for entry in _model_resource_items(session, user_id) if entry["id"] == chosen.get("resource")), None)
            if item is None:
                raise LingnetError(f"没有资源 {chosen.get('resource')}")
            ac.save_user_ai_app_config(session, user_id, app_id, enabled=enabled,
                                       provider=item["_provider_id"], model=chosen.get("model") or "")
        except ac.AiAppConfigError as exc:
            raise LingnetError(str(exc)) from exc


def _delete_model_resource(resource_id: str) -> bool:
    from sqlmodel import Session

    from backend.core.ai.chat_user_config import (
        delete_user_ai_chat_custom_provider,
        delete_user_ai_chat_provider_api_key,
        delete_user_ai_chat_provider_config,
        list_user_ai_chat_custom_providers,
    )
    from backend.db import engine

    with Session(engine) as session:
        user_id = _resource_owner_id(session)
        if user_id is None:
            return False
        item = next((entry for entry in _model_resource_items(session, user_id) if entry["id"] == resource_id), None)
        if item is None:
            return False
        provider_id, key_id = item["_provider_id"], item["_key_id"]
        if key_id is not None:
            delete_user_ai_chat_provider_api_key(session, user_id, provider_id, key_id)
        elif provider_id in {entry["id"] for entry in list_user_ai_chat_custom_providers(session, user_id)}:
            delete_user_ai_chat_custom_provider(session, user_id, provider_id)
        else:
            delete_user_ai_chat_provider_config(session, user_id, provider_id)
    return True


def _reorder_model_resources(ids: list[str]) -> bool:
    from sqlmodel import Session

    from backend.core.ai.chat import list_ai_provider_summaries
    from backend.core.ai.chat_user_config import (
        list_user_ai_chat_custom_provider_configs,
        reorder_user_ai_chat_provider_api_keys,
    )
    from backend.core.ai.provider_visibility import save_user_ai_provider_order
    from backend.db import engine

    with Session(engine) as session:
        user_id = _resource_owner_id(session)
        if user_id is None:
            return False
        by_id = {item["id"]: item for item in _model_resource_items(session, user_id)}
        listed = [by_id[resource_id] for resource_id in dict.fromkeys(ids) if resource_id in by_id]
        provider_ids = list(dict.fromkeys(item["_provider_id"] for item in listed))
        card_ids = list(dict.fromkeys(_card_id(provider_id) for provider_id in provider_ids))
        default_ids = [
            item["id"] for item in list_ai_provider_summaries(
                extra_providers=list_user_ai_chat_custom_provider_configs(session, user_id),
            )
        ]
        current = _provider_display_order(session, user_id, default_ids)
        save_user_ai_provider_order(
            session, user_id, [*card_ids, *(provider_id for provider_id in current if provider_id not in card_ids)],
        )
        for provider_id in provider_ids:
            key_ids = [item["_key_id"] for item in listed if item["_provider_id"] == provider_id and item["_key_id"]]
            if key_ids:
                reorder_user_ai_chat_provider_api_keys(session, user_id, provider_id, key_ids)
    return True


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
    from backend.core.runtime.lingnet_service import register_runtime_proxy
    register_runtime_proxy(app)
