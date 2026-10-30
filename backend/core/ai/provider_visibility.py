"""Per-user provider visibility for the AI config page.

Hiding only affects which provider cards a user sees; it never deletes
provider definitions or saved connection data.
"""

from __future__ import annotations

import time

from sqlmodel import Session

from backend.models import AppSetting


AI_HIDDEN_PROVIDERS_SETTING_KEY_PREFIX = "ai_chat.hidden_providers.user"
MAX_PROVIDER_ID_LENGTH = 128


class AiProviderVisibilityError(ValueError):
    pass


def build_ai_hidden_providers_setting_key(user_id: int) -> str:
    return f"{AI_HIDDEN_PROVIDERS_SETTING_KEY_PREFIX}.{int(user_id)}"


def _normalize_provider_id(provider_id: str) -> str:
    normalized = str(provider_id or "").strip().lower()
    if not normalized or len(normalized) > MAX_PROVIDER_ID_LENGTH:
        raise AiProviderVisibilityError("无效的来源 ID")
    return normalized


def list_user_hidden_ai_providers(session: Session, user_id: int) -> list[str]:
    row = session.get(AppSetting, build_ai_hidden_providers_setting_key(user_id))
    raw_items = row.value.get("providers") if row is not None and isinstance(row.value, dict) else None
    if not isinstance(raw_items, list):
        return []
    items: list[str] = []
    for raw_item in raw_items:
        try:
            provider_id = _normalize_provider_id(raw_item)
        except AiProviderVisibilityError:
            continue
        if provider_id not in items:
            items.append(provider_id)
    return items


def _save_hidden_providers(session: Session, user_id: int, items: list[str]) -> list[str]:
    setting_key = build_ai_hidden_providers_setting_key(user_id)
    row = session.get(AppSetting, setting_key)
    payload = {"providers": items}
    now = time.time()
    if row is None:
        row = AppSetting(key=setting_key, value=payload, updated_at=now)
    else:
        row.value = payload
        row.updated_at = now
    session.add(row)
    session.commit()
    return items


def hide_user_ai_provider(session: Session, user_id: int, provider_id: str) -> list[str]:
    """Idempotent: hiding an already hidden provider keeps the list unchanged."""
    normalized = _normalize_provider_id(provider_id)
    items = list_user_hidden_ai_providers(session, user_id)
    if normalized in items:
        return items
    return _save_hidden_providers(session, user_id, [*items, normalized])


def show_user_ai_provider(session: Session, user_id: int, provider_id: str) -> list[str]:
    """Idempotent: showing a visible provider keeps the list unchanged."""
    normalized = _normalize_provider_id(provider_id)
    items = list_user_hidden_ai_providers(session, user_id)
    if normalized not in items:
        return items
    return _save_hidden_providers(session, user_id, [item for item in items if item != normalized])


AI_PROVIDER_ORDER_SETTING_KEY_PREFIX = "ai_chat.provider_order.user"


def build_ai_provider_order_setting_key(user_id: int) -> str:
    return f"{AI_PROVIDER_ORDER_SETTING_KEY_PREFIX}.{int(user_id)}"


def _normalize_provider_ids(raw_items: object) -> list[str]:
    items: list[str] = []
    for raw_item in raw_items if isinstance(raw_items, list) else []:
        try:
            provider_id = _normalize_provider_id(raw_item)
        except AiProviderVisibilityError:
            continue
        if provider_id not in items:
            items.append(provider_id)
    return items


def list_user_ai_provider_order(session: Session, user_id: int) -> list[str]:
    """Card order chosen by the user (their channel priority); unlisted providers follow in default order."""
    row = session.get(AppSetting, build_ai_provider_order_setting_key(user_id))
    return _normalize_provider_ids(row.value.get("providers") if row is not None and isinstance(row.value, dict) else None)


def save_user_ai_provider_order(session: Session, user_id: int, provider_ids: list[str]) -> list[str]:
    """Replace the whole order; invalid and duplicate IDs are dropped."""
    items = _normalize_provider_ids(list(provider_ids))
    setting_key = build_ai_provider_order_setting_key(user_id)
    row = session.get(AppSetting, setting_key)
    payload = {"providers": items}
    now = time.time()
    if row is None:
        row = AppSetting(key=setting_key, value=payload, updated_at=now)
    else:
        row.value = payload
        row.updated_at = now
    session.add(row)
    session.commit()
    return items


AI_MODEL_CHANNEL_ORDER_SETTING_KEY_PREFIX = "ai_chat.model_channel_order.user"
MAX_MODEL_KEY_LENGTH = 256


def build_ai_model_channel_order_setting_key(user_id: int) -> str:
    return f"{AI_MODEL_CHANNEL_ORDER_SETTING_KEY_PREFIX}.{int(user_id)}"


def _normalize_model_channel_order(raw_items: object) -> dict[str, list[str]]:
    items: dict[str, list[str]] = {}
    for raw_model, raw_channels in (raw_items.items() if isinstance(raw_items, dict) else []):
        model = str(raw_model or "").strip().lower()
        channels = _normalize_provider_ids(raw_channels)
        if model and len(model) <= MAX_MODEL_KEY_LENGTH and channels:
            items[model] = channels
    return items


def list_user_ai_model_channel_order(session: Session, user_id: int) -> dict[str, list[str]]:
    """Per-model channel priority keyed by the merged model key; unlisted channels follow in card order."""
    row = session.get(AppSetting, build_ai_model_channel_order_setting_key(user_id))
    return _normalize_model_channel_order(row.value.get("models") if row is not None and isinstance(row.value, dict) else None)


def save_user_ai_model_channel_order(session: Session, user_id: int, items: dict[str, list[str]]) -> dict[str, list[str]]:
    """Replace the whole map; empty or invalid entries are dropped."""
    normalized = _normalize_model_channel_order(dict(items))
    setting_key = build_ai_model_channel_order_setting_key(user_id)
    row = session.get(AppSetting, setting_key)
    payload = {"models": normalized}
    now = time.time()
    if row is None:
        row = AppSetting(key=setting_key, value=payload, updated_at=now)
    else:
        row.value = payload
        row.updated_at = now
    session.add(row)
    session.commit()
    return normalized
