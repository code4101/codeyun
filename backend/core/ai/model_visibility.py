"""Per-user model visibility for the AI config page aggregate table.

Hiding only affects which model rows a user sees in the aggregate table; it
never touches provider preset models or saved keys.
"""

from __future__ import annotations

import time

from sqlmodel import Session

from backend.models import AppSetting


AI_HIDDEN_MODELS_SETTING_KEY_PREFIX = "ai_chat.hidden_models.user"
MAX_MODEL_KEY_LENGTH = 200
MAX_HIDDEN_MODELS = 2000


class AiModelVisibilityError(ValueError):
    pass


def build_ai_hidden_models_setting_key(user_id: int) -> str:
    return f"{AI_HIDDEN_MODELS_SETTING_KEY_PREFIX}.{int(user_id)}"


def _normalize_model_key(model_key: str) -> str:
    normalized = model_key.strip().lower() if isinstance(model_key, str) else ""
    if not normalized or len(normalized) > MAX_MODEL_KEY_LENGTH:
        raise AiModelVisibilityError("无效的模型名")
    return normalized


def _normalize_model_keys(raw_items: list[str], *, strict: bool) -> list[str]:
    items: list[str] = []
    for raw_item in raw_items:
        try:
            model_key = _normalize_model_key(raw_item)
        except AiModelVisibilityError:
            if strict:
                raise
            continue
        if model_key not in items:
            items.append(model_key)
    return items


def list_user_hidden_ai_models(session: Session, user_id: int) -> list[str]:
    row = session.get(AppSetting, build_ai_hidden_models_setting_key(user_id))
    raw_items = row.value.get("models") if row is not None and isinstance(row.value, dict) else None
    if not isinstance(raw_items, list):
        return []
    return _normalize_model_keys(raw_items, strict=False)


def replace_user_hidden_ai_models(session: Session, user_id: int, model_keys: list[str]) -> list[str]:
    """整表替换隐藏列表（幂等），返回规范化后的完整列表。"""
    items = _normalize_model_keys(list(model_keys), strict=True)
    if len(items) > MAX_HIDDEN_MODELS:
        raise AiModelVisibilityError(f"隐藏模型最多 {MAX_HIDDEN_MODELS} 个")
    setting_key = build_ai_hidden_models_setting_key(user_id)
    row = session.get(AppSetting, setting_key)
    payload = {"models": items}
    now = time.time()
    if row is None:
        row = AppSetting(key=setting_key, value=payload, updated_at=now)
    else:
        row.value = payload
        row.updated_at = now
    session.add(row)
    session.commit()
    return items
