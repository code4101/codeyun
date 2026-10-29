"""把同一供应商拆成多张自定义来源卡片的配置合并成一张卡（每个 Key 带自己的模型清单）。

一次性、幂等：目标来源已存在时只补并尚未并入的 Key（按加密值去重），
随后把 AI 应用里引用旧来源的配置改指目标来源，最后删除旧来源。
Key 的加密值原样搬运，不解密。
"""
from __future__ import annotations

import re
import time
from typing import Any

from sqlmodel import Session, select

from backend.core.ai.app_config import _load_app_config_map, _save_app_config_map
from backend.core.ai.chat_user_config import (
    CUSTOM_PROVIDER_VISIBILITY_PUBLIC,
    CUSTOM_PROVIDER_VISIBILITY_PRIVATE,
    _effective_preferred_models,
    _load_custom_provider_map,
    _load_provider_map,
    _save_all_maps,
)
from backend.models import AppSetting

HAHAMODEL_PROVIDER_ID = "custom-hahamodel"
HAHAMODEL_LABEL = "hahamodel"
HAHAMODEL_BASE_URL = "https://hahamodel.com/v1"
# Key 标签 → 旧来源 id；顺序即合并后 Key 的顺序
HAHAMODEL_SPLIT_SOURCES: tuple[tuple[str, str], ...] = (
    ("claude", "custom-hahamodel-claude"),
    ("gpt", "custom-hahamodel-gpt"),
    ("gemini", "custom-hahamodel-gemini"),
    ("qwen", "custom-hahamodel-qwen"),
)


def merge_split_custom_providers(
    session: Session,
    user_id: int,
    *,
    target_provider_id: str,
    label: str,
    base_url: str,
    sources: tuple[tuple[str, str], ...],
) -> dict[str, Any]:
    """把 sources 里的旧来源合并进 target_provider_id；返回本次处理摘要（只含打码 Key）。"""
    providers = _load_provider_map(session, user_id)
    custom_providers = _load_custom_provider_map(session, user_id)
    present = [(key_label, source_id) for key_label, source_id in sources if source_id in custom_providers]
    result: dict[str, Any] = {
        "user_id": user_id,
        "target": target_provider_id,
        "merged_sources": [source_id for _key_label, source_id in present],
        "moved_keys": [],
        "updated_apps": [],
    }
    if not present:
        return result

    now = time.time()
    target_custom = custom_providers.get(target_provider_id)
    if target_custom is None:
        first_source = custom_providers[present[0][1]]
        catalog_models: list[str] = []
        for _key_label, source_id in present:
            for name in custom_providers[source_id]["models"]:
                if name not in catalog_models:
                    catalog_models.append(name)
        visibility = (
            CUSTOM_PROVIDER_VISIBILITY_PUBLIC
            if any(custom_providers[source_id]["visibility"] == CUSTOM_PROVIDER_VISIBILITY_PUBLIC for _l, source_id in present)
            else CUSTOM_PROVIDER_VISIBILITY_PRIVATE
        )
        target_custom = {
            **first_source,
            "id": target_provider_id,
            "label": label,
            "visibility": visibility,
            "base_url": base_url,
            "models": catalog_models,
            "updated_at": now,
        }
        custom_providers[target_provider_id] = target_custom

    target = providers.get(target_provider_id) or {
        "base_url": base_url,
        "base_urls": {"base-url-merged": {"label": "地址 1", "value": base_url, "updated_at": now}},
        "active_base_url_id": "base-url-merged",
        "preferred_models": [],
        "api_keys": {},
        "active_key_id": "",
        "updated_at": now,
    }
    existing_encrypted = {item["api_key_encrypted"] for item in target["api_keys"].values()}
    for index, (key_label, source_id) in enumerate(present):
        source = providers.get(source_id)
        if not source:
            continue
        models = _effective_preferred_models(source) or list(custom_providers[source_id]["models"])
        source_keys = sorted(
            source["api_keys"].items(),
            key=lambda pair: (pair[0] != source["active_key_id"], pair[0]),
        )
        for key_index, (_source_key_id, key_item) in enumerate(source_keys):
            if key_item["api_key_encrypted"] in existing_encrypted:
                continue
            key_id = f"key-{re.sub(r'[^a-z0-9]+', '-', key_label.lower()).strip('-') or 'merged'}"
            if key_index:
                key_id = f"{key_id}-{key_index + 1}"
            while key_id in target["api_keys"]:
                key_id = f"{key_id}-x"
            target["api_keys"][key_id] = {
                "label": key_label if not key_index else f"{key_label} {key_index + 1}",
                "api_key_encrypted": key_item["api_key_encrypted"],
                "masked_value": key_item["masked_value"],
                # 用递增时间戳固定 Key 顺序（列表按 updated_at 排序）
                "updated_at": now + index * 0.001 + key_index * 0.0001,
                "models": list(models),
            }
            existing_encrypted.add(key_item["api_key_encrypted"])
            result["moved_keys"].append({"label": target["api_keys"][key_id]["label"], "masked_value": key_item["masked_value"], "from": source_id})
    if not target["active_key_id"] or target["active_key_id"] not in target["api_keys"]:
        target["active_key_id"] = next(iter(sorted(target["api_keys"], key=lambda k: target["api_keys"][k]["updated_at"] or 0)), "")
    target["updated_at"] = now
    providers[target_provider_id] = target
    # 第 1 步：先落盘目标来源（旧来源暂留），中断后重跑会按加密值去重续做
    _save_all_maps(session, user_id, providers, custom_providers)

    # 第 2 步：AI 应用改指目标来源，模型不变
    source_ids = {source_id for _key_label, source_id in present}
    apps = _load_app_config_map(session, user_id)
    changed_apps = False
    for app_id, app_item in apps.items():
        if app_item.get("provider") in source_ids:
            apps[app_id] = {**app_item, "provider": target_provider_id, "updated_at": now}
            result["updated_apps"].append(app_id)
            changed_apps = True
    if changed_apps:
        _save_app_config_map(session, user_id, apps)

    # 第 3 步：删除旧来源
    providers = _load_provider_map(session, user_id)
    custom_providers = _load_custom_provider_map(session, user_id)
    for source_id in source_ids:
        providers.pop(source_id, None)
        custom_providers.pop(source_id, None)
    _save_all_maps(session, user_id, providers, custom_providers)
    return result


def migrate_hahamodel_split_providers(session: Session) -> list[dict[str, Any]]:
    """对所有存在 hahamodel 拆分卡片的用户执行合并；已合并的用户跳过。"""
    results: list[dict[str, Any]] = []
    source_ids = {source_id for _key_label, source_id in HAHAMODEL_SPLIT_SOURCES}
    rows = session.exec(select(AppSetting).where(AppSetting.key.like("user:%:ai_chat_provider_configs"))).all()
    for row in rows:
        match = re.fullmatch(r"user:(\d+):ai_chat_provider_configs", row.key or "")
        raw_custom = row.value.get("custom_providers") if match and isinstance(row.value, dict) else None
        if not isinstance(raw_custom, dict) or not source_ids & {str(key).lower() for key in raw_custom}:
            continue
        results.append(
            merge_split_custom_providers(
                session,
                int(match.group(1)),
                target_provider_id=HAHAMODEL_PROVIDER_ID,
                label=HAHAMODEL_LABEL,
                base_url=HAHAMODEL_BASE_URL,
                sources=HAHAMODEL_SPLIT_SOURCES,
            )
        )
    return results
