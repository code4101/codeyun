from __future__ import annotations

import json
from dataclasses import replace
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session

from backend.core.ai.chat import (
    AiProviderConfig,
    OllamaClientError,
    chat_with_provider,
    get_ai_provider,
    get_ai_provider_status,
    get_default_ai_provider_id,
    list_ai_provider_summaries,
    stream_chat_with_provider,
)
from backend.core.ai.app_config import (
    AiAppConfigError,
    list_user_ai_app_configs,
    save_user_ai_app_config,
)
from backend.core.ai.model_visibility import (
    AiModelVisibilityError,
    list_user_hidden_ai_models,
    replace_user_hidden_ai_models,
)
from backend.core.ai.provider_visibility import (
    AiProviderVisibilityError,
    hide_user_ai_provider,
    list_user_ai_model_channel_order,
    list_user_ai_provider_order,
    list_user_hidden_ai_providers,
    save_user_ai_model_channel_order,
    save_user_ai_provider_order,
    show_user_ai_provider,
)
from backend.core.access.codex_access_keys import (
    create_codex_access_key,
    delete_codex_access_key,
    ensure_codex_access_key_allowed,
    list_codex_access_keys,
    reveal_codex_access_key,
)
from backend.core.ai.chat_prompt_cards import (
    list_user_ai_chat_prompt_cards,
    save_user_ai_chat_prompt_cards,
)
from backend.core.ai.chat_session import (
    get_user_ai_chat_sessions,
    save_user_ai_chat_sessions,
)
from backend.core.ai.ollama_access_keys import (
    create_ollama_access_key,
    delete_ollama_access_key,
    ensure_ollama_access_key_allowed,
    list_ollama_access_keys,
    reveal_ollama_access_key,
)
from backend.core.ai.chat_user_config import (
    AiChatUserConfigError,
    activate_user_ai_chat_provider_api_key,
    activate_user_ai_chat_provider_base_url,
    delete_user_ai_chat_custom_provider,
    delete_user_ai_chat_provider_api_key,
    delete_user_ai_chat_provider_base_url,
    delete_user_ai_chat_provider_config,
    get_user_ai_chat_provider_runtime_config,
    list_public_ai_chat_custom_provider_configs,
    list_user_ai_chat_custom_provider_configs,
    list_user_ai_chat_provider_configs,
    reveal_user_ai_chat_provider_api_key,
    save_user_ai_chat_custom_provider,
    save_user_ai_chat_provider_config,
    set_user_ai_chat_provider_disabled,
    update_user_ai_chat_provider_api_key,
    update_user_ai_chat_provider_base_url,
)
from backend.core.access.auth import get_current_active_superuser, get_current_user_from_token, get_optional_current_user_from_token
from backend.core.settings import get_settings
from backend.db import get_session
from backend.models import User


router = APIRouter()
ANONYMOUS_DEFAULT_PROVIDER_ID = "ollama"


class AiChatImageInput(BaseModel):
    name: Optional[str] = None
    mime_type: Optional[str] = None
    data_base64: str


class AiChatMessageInput(BaseModel):
    role: Literal["user", "assistant"]
    content: str = ""
    images: list[AiChatImageInput] = Field(default_factory=list)


class AiChatRequest(BaseModel):
    provider: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    messages: list[AiChatMessageInput] = Field(default_factory=list)
    model: Optional[str] = None
    system_prompt: Optional[str] = None
    temperature: Optional[float] = None
    stream: Optional[bool] = None


class AiChatResponse(BaseModel):
    model: str
    content: str
    resource: Optional[str] = None
    provider: Optional[str] = None
    created_at: Optional[str] = None
    done_reason: Optional[str] = None
    prompt_eval_count: Optional[int] = None
    eval_count: Optional[int] = None
    total_duration: Optional[int] = None


class AiCompleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    prompt: str = Field(min_length=1, max_length=16000, examples=["用一句话解释什么是 API"])
    system_prompt: str | None = Field(default=None, max_length=8000)
    temperature: float = Field(default=0, ge=0, le=2)
    response_format: Literal["text", "json"] = "text"


complete_bearer = HTTPBearer(auto_error=False)


class AiChatStatusResponse(BaseModel):
    provider: str
    label: str
    kind: str
    is_custom: bool
    sharing_mode: str = "builtin"
    can_manage: bool = False
    available: bool
    requires_auth: bool
    configured: bool
    supports_stream: bool
    supports_vision: bool
    requires_api_key: bool
    base_url: str
    default_model: str
    models: list[str] = Field(default_factory=list)
    error: Optional[str] = None


class AiChatProviderSummary(BaseModel):
    id: str
    resource: Optional[str] = None
    provider: Optional[str] = None
    label: str
    kind: str
    is_custom: bool
    sharing_mode: str = "builtin"
    can_manage: bool = False
    configured: bool
    requires_api_key: bool
    base_url: str
    default_model: str
    models: list[str] = Field(default_factory=list)
    supports_stream: bool
    supports_vision: bool


class AiChatProvidersResponse(BaseModel):
    default_provider: str
    items: list[AiChatProviderSummary] = Field(default_factory=list)


class AiChatStatusRequest(BaseModel):
    provider: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None


class AiChatSavedApiKeySummary(BaseModel):
    id: str
    label: str
    masked_value: str
    is_active: bool
    models: list[str] = Field(default_factory=list, description="Key 级模型清单；为空表示该 Key 可调来源全部模型")
    updated_at: Optional[float] = None


class AiChatSavedApiKeyDetail(AiChatSavedApiKeySummary):
    plaintext_value: str


class AiChatSavedBaseUrlSummary(BaseModel):
    id: str
    label: str
    value: str
    is_active: bool
    updated_at: Optional[float] = None


class AiChatSavedProviderConfig(BaseModel):
    provider: str
    base_url: str
    active_base_url_id: Optional[str] = None
    base_url_count: int = 0
    base_urls: list[AiChatSavedBaseUrlSummary] = Field(default_factory=list)
    preferred_model: str = ""
    preferred_models: list[str] = Field(default_factory=list)
    has_key_models: bool = Field(default=False, description="是否有 Key 带模型清单；为真时预设模型是各 Key 清单的并集")
    has_api_key: bool
    active_key_id: Optional[str] = None
    key_count: int = 0
    keys: list[AiChatSavedApiKeySummary] = Field(default_factory=list)
    disabled: bool = Field(default=False, description="已停用：Key 保留但任何调用都拒绝取用，须用户本人在 AI 配置页启用")
    disabled_reason: str = ""
    updated_at: Optional[float] = None


class AiChatSetProviderDisabledRequest(BaseModel):
    disabled: bool
    reason: Optional[str] = None


class AiChatSavedConfigsResponse(BaseModel):
    signed_in: bool
    items: list[AiChatSavedProviderConfig] = Field(default_factory=list)


class AiChatAppConfig(BaseModel):
    id: str
    group: str = ""
    label: str = ""
    description: str = ""
    enabled: bool = True
    provider: str = ""
    task_models: dict[str, str] = Field(default_factory=dict)
    model: str = ""
    updated_at: Optional[float] = None


class AiChatAppConfigsResponse(BaseModel):
    signed_in: bool
    items: list[AiChatAppConfig] = Field(default_factory=list)


class AiChatSaveAppConfigRequest(BaseModel):
    enabled: bool = True
    provider: str = ""
    task_models: dict[str, str] = Field(default_factory=dict)
    model: str = ""


class AiChatOllamaAccessKeySummary(BaseModel):
    id: str
    label: str
    masked_value: str
    created_at: Optional[float] = None
    updated_at: Optional[float] = None
    created_by_user_id: Optional[int] = None


class AiChatOllamaAccessKeysResponse(BaseModel):
    items: list[AiChatOllamaAccessKeySummary] = Field(default_factory=list)


class AiChatCreateOllamaAccessKeyRequest(BaseModel):
    label: Optional[str] = None


class AiChatOllamaAccessKeyDetail(AiChatOllamaAccessKeySummary):
    plaintext_value: str


class AiChatCodexAccessKeySummary(BaseModel):
    id: str
    label: str
    masked_value: str
    created_at: Optional[float] = None
    updated_at: Optional[float] = None
    created_by_user_id: Optional[int] = None


class AiChatCodexAccessKeysResponse(BaseModel):
    items: list[AiChatCodexAccessKeySummary] = Field(default_factory=list)


class AiChatCreateCodexAccessKeyRequest(BaseModel):
    label: Optional[str] = None


class AiChatCodexAccessKeyDetail(AiChatCodexAccessKeySummary):
    plaintext_value: str


class AiChatPromptCard(BaseModel):
    id: str
    title: str
    content: str
    updated_at: Optional[float] = None


class AiChatPromptCardsResponse(BaseModel):
    signed_in: bool
    selected_id: Optional[str] = None
    items: list[AiChatPromptCard] = Field(default_factory=list)


class AiChatPromptCardsUpdateRequest(BaseModel):
    selected_id: Optional[str] = None
    items: list[AiChatPromptCard] = Field(default_factory=list)


class AiChatSessionImage(BaseModel):
    id: str
    name: str = ""
    mime_type: str = ""
    data_base64: str


class AiChatSessionMessage(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    content: str = ""
    images: list[AiChatSessionImage] = Field(default_factory=list)
    target_model_option_ids: list[str] = Field(default_factory=list)
    provider_id: str = ""
    model_option_id: str = ""
    model: str = ""
    display_model: str = ""
    created_at: Optional[str] = None
    total_duration: Optional[float] = None
    error: bool = False


class AiChatSessionItem(BaseModel):
    id: str
    title: str = ""
    preview: str = ""
    provider_id: str = ""
    model: str = ""
    selected_model_option_ids: list[str] = Field(default_factory=list)
    selected_assistant_message_id: Optional[str] = None
    draft: str = ""
    messages: list[AiChatSessionMessage] = Field(default_factory=list)
    updated_at: Optional[float] = None


class AiChatSessionsResponse(BaseModel):
    signed_in: bool
    active_session_id: Optional[str] = None
    items: list[AiChatSessionItem] = Field(default_factory=list)


class AiChatSessionsUpdateRequest(BaseModel):
    active_session_id: Optional[str] = None
    items: list[AiChatSessionItem] = Field(default_factory=list)


class AiChatSaveProviderConfigRequest(BaseModel):
    base_url: Optional[str] = None
    preferred_model: Optional[str] = None
    preferred_models: Optional[list[str]] = None
    api_key: Optional[str] = None
    api_key_label: Optional[str] = None
    clear_api_key: bool = False


class AiChatDeleteSavedConfigResponse(BaseModel):
    success: bool = True


class AiChatHiddenProvidersResponse(BaseModel):
    items: list[str] = Field(default_factory=list)


class AiChatProviderOrderPayload(BaseModel):
    items: list[str] = Field(default_factory=list)


class AiChatModelChannelOrderPayload(BaseModel):
    items: dict[str, list[str]] = Field(default_factory=dict)


class AiChatHiddenModelsPayload(BaseModel):
    items: list[str] = Field(default_factory=list, description="聚合表里隐藏的模型归并键（小写、去厂家前缀、. _ - 统一为 -）")


class AiChatUpdateSavedBaseUrlRequest(BaseModel):
    base_url: str


class AiChatUpdateSavedApiKeyRequest(BaseModel):
    api_key: Optional[str] = None
    models: Optional[list[str]] = Field(default=None, description="Key 级模型清单；传 [] 清空，表示可调来源全部模型")


class AiChatCreateCustomProviderRequest(BaseModel):
    label: str
    kind: Literal["openai_compatible", "codex_cli"] = "openai_compatible"
    visibility: Literal["private", "public"] = "private"
    base_url: str
    default_model: Optional[str] = None
    models: list[str] = Field(default_factory=list)


def _ensure_ai_chat_access(current_user: Optional[User]) -> None:
    settings = get_settings()
    if settings.is_production and current_user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="AI聊天在生产环境下仅对登录用户开放",
        )


def _normalize_chat_request(payload: AiChatRequest) -> list[dict[str, object]]:
    if not payload.messages:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="至少需要一条聊天消息")

    if payload.temperature is not None and not 0 <= payload.temperature <= 2:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="temperature 需在 0 到 2 之间")

    messages: list[dict[str, object]] = []
    has_effective_input = False
    for message in payload.messages:
        image_payloads = [item.data_base64 for item in message.images if item.data_base64.strip()]
        if image_payloads and message.role != "user":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="只有用户消息可以附带图片")

        if message.content.strip() or image_payloads:
            has_effective_input = True

        messages.append(
            {
                "role": message.role,
                "content": message.content,
                "images": image_payloads,
            }
        )

    if not has_effective_input and not (payload.system_prompt or "").strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="消息内容不能为空")

    return messages


def _encode_stream_event(payload: dict[str, object]) -> bytes:
    return (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")


def _get_extra_providers(current_user: Optional[User], session: Session) -> tuple[AiProviderConfig, ...]:
    if current_user is None:
        return ()
    items: list[AiProviderConfig] = []
    for provider in (
        *list_user_ai_chat_custom_provider_configs(session, current_user.id),
        *list_public_ai_chat_custom_provider_configs(session, current_user.id),
    ):
        if provider.kind == "codex_cli":
            if provider.can_manage and not current_user.is_superuser:
                continue
            if not current_user.is_superuser and not provider.can_manage and provider.sharing_mode == "public":
                provider = replace(provider, requires_api_key=True, configured=False)
        items.append(provider)
    return tuple(items)


def _ollama_requires_access_key(provider_id: Optional[str]) -> bool:
    return (provider_id or "").strip().lower() == "ollama"


def _apply_ollama_access_policy_to_provider_item(item: dict[str, object]) -> dict[str, object]:
    normalized_id = str(item.get("id") or "").strip().lower()
    if normalized_id != "ollama":
        return item

    next_item = dict(item)
    next_item["requires_api_key"] = True
    return next_item


def _apply_anonymous_provider_policy(item: dict[str, object]) -> dict[str, object]:
    normalized_id = str(item.get("id") or "").strip().lower()
    if normalized_id == "ollama":
        return item
    if not bool(item.get("requires_api_key")):
        return item

    next_item = dict(item)
    next_item["configured"] = False
    return next_item


def _get_default_provider_id_for_request(
    current_user: Optional[User],
    provider_items: list[dict[str, object]],
) -> str:
    provider_ids = [
        str(item.get("id") or "").strip().lower()
        for item in provider_items
        if str(item.get("id") or "").strip()
    ]

    if current_user is None and ANONYMOUS_DEFAULT_PROVIDER_ID in provider_ids:
        return ANONYMOUS_DEFAULT_PROVIDER_ID

    preferred = get_default_ai_provider_id().strip().lower()
    if preferred in provider_ids:
        preferred_item = next(
            (item for item in provider_items if str(item.get("id") or "").strip().lower() == preferred),
            None,
        )
        if preferred_item and bool(preferred_item.get("configured")):
            return preferred

    for item in provider_items:
        provider_id = str(item.get("id") or "").strip().lower()
        if provider_id and bool(item.get("configured")):
            return provider_id

    if preferred in provider_ids:
        return preferred
    if provider_ids:
        return provider_ids[0]
    return ANONYMOUS_DEFAULT_PROVIDER_ID


def _resolve_runtime_provider_config(
    *,
    provider: Optional[str],
    base_url: Optional[str],
    api_key: Optional[str],
    current_user: Optional[User],
    session: Session,
    extra_providers: tuple[AiProviderConfig, ...],
    model: Optional[str] = None,
) -> tuple[str, Optional[str], Optional[str]]:
    resolved_provider = (provider or "").strip().lower()
    if not resolved_provider:
        resolved_provider = (
            ANONYMOUS_DEFAULT_PROVIDER_ID
            if current_user is None
            else get_default_ai_provider_id().strip().lower()
        ) or ANONYMOUS_DEFAULT_PROVIDER_ID
    resolved_base_url = (base_url or "").strip()
    resolved_api_key = (api_key or "").strip()
    provider_config = get_ai_provider(resolved_provider, extra_providers=extra_providers)

    if current_user is None:
        if _ollama_requires_access_key(resolved_provider):
            ensure_ollama_access_key_allowed(session, resolved_api_key)
            return resolved_provider, resolved_base_url or None, resolved_api_key or None
        if provider_config.kind == "codex_cli" and provider_config.requires_api_key:
            ensure_codex_access_key_allowed(session, resolved_api_key)
        return resolved_provider, resolved_base_url or None, resolved_api_key

    saved_config = get_user_ai_chat_provider_runtime_config(session, current_user.id, resolved_provider, model=model)
    resolved_api_key = resolved_api_key or saved_config["api_key"] or None
    if _ollama_requires_access_key(resolved_provider):
        ensure_ollama_access_key_allowed(session, resolved_api_key)
    if provider_config.kind == "codex_cli" and provider_config.requires_api_key:
        ensure_codex_access_key_allowed(session, resolved_api_key)
    if provider_config.kind == "codex_cli" and not provider_config.can_manage:
        resolved_base_url = provider_config.base_url
    return (
        resolved_provider,
        resolved_base_url or saved_config["base_url"] or None,
        resolved_api_key,
    )


def _build_ai_chat_status_response(
    *,
    provider: Optional[str],
    base_url: Optional[str],
    api_key: Optional[str],
    settings,
    current_user: Optional[User],
    session: Session,
) -> AiChatStatusResponse:
    saved_runtime_config: dict[str, object] | None = None
    extra_providers = _get_extra_providers(current_user, session)
    try:
        resolved_provider, resolved_base_url, resolved_api_key = _resolve_runtime_provider_config(
            provider=provider,
            base_url=base_url,
            api_key=api_key,
            current_user=current_user,
            session=session,
            extra_providers=extra_providers,
        )
        provider_status = get_ai_provider_status(
            provider_id=resolved_provider,
            base_url=resolved_base_url,
            api_key=resolved_api_key,
            extra_providers=extra_providers,
        )
        if current_user is not None:
            saved_runtime_config = get_user_ai_chat_provider_runtime_config(session, current_user.id, resolved_provider)
    except (OllamaClientError, AiChatUserConfigError) as exc:
        fallback_provider: AiProviderConfig | None = None
        try:
            fallback_provider = get_ai_provider(provider, extra_providers=extra_providers)
        except OllamaClientError:
            fallback_provider = None
        return AiChatStatusResponse(
            provider=fallback_provider.id if fallback_provider is not None else (provider or get_default_ai_provider_id()),
            label=fallback_provider.label if fallback_provider is not None else (provider or get_default_ai_provider_id()),
            kind=fallback_provider.kind if fallback_provider is not None else "unknown",
            is_custom=fallback_provider.is_custom if fallback_provider is not None else False,
            sharing_mode=fallback_provider.sharing_mode if fallback_provider is not None else "builtin",
            can_manage=fallback_provider.can_manage if fallback_provider is not None else False,
            available=False,
            requires_auth=settings.is_production,
            configured=False,
            supports_stream=fallback_provider.supports_stream if fallback_provider is not None else True,
            supports_vision=fallback_provider.supports_vision if fallback_provider is not None else False,
            requires_api_key=(
                True
                if _ollama_requires_access_key(
                    fallback_provider.id if fallback_provider is not None else (provider or get_default_ai_provider_id())
                )
                else (fallback_provider.requires_api_key if fallback_provider is not None else False)
            ),
            base_url=base_url or (fallback_provider.base_url if fallback_provider is not None else ""),
            default_model=fallback_provider.default_model if fallback_provider is not None else "",
            models=list(fallback_provider.models) if fallback_provider is not None else [],
            error=str(exc),
        )

    models = list(provider_status["models"])
    preferred_models: list[str] = []
    if isinstance(saved_runtime_config, dict):
        raw_preferred_models = saved_runtime_config.get("preferred_models")
        if isinstance(raw_preferred_models, list):
            preferred_models = [item.strip() for item in raw_preferred_models if isinstance(item, str) and item.strip()]
        if not preferred_models:
            raw_preferred_model = saved_runtime_config.get("preferred_model")
            if isinstance(raw_preferred_model, str) and raw_preferred_model.strip():
                preferred_models = [raw_preferred_model.strip()]
    if preferred_models and not (provider_status.get("resource") == "codex" and not provider_status["is_custom"]):
        for model_name in reversed(preferred_models):
            if model_name in models:
                models.remove(model_name)
            models.insert(0, model_name)
        provider_status["default_model"] = preferred_models[0]

    return AiChatStatusResponse(
        provider=provider_status["id"],
        label=provider_status["label"],
        kind=provider_status["kind"],
        is_custom=provider_status["is_custom"],
        sharing_mode=str(provider_status.get("sharing_mode") or "builtin"),
        can_manage=bool(provider_status.get("can_manage")),
        available=provider_status["available"],
        requires_auth=settings.is_production,
        configured=provider_status["configured"],
        supports_stream=provider_status["supports_stream"],
        supports_vision=provider_status["supports_vision"],
        requires_api_key=True if _ollama_requires_access_key(provider_status["id"]) else provider_status["requires_api_key"],
        base_url=provider_status["base_url"],
        default_model=provider_status["default_model"],
        models=models,
        error=provider_status["error"],
    )


@router.get("/status", response_model=AiChatStatusResponse)
def get_ai_chat_status(
    provider: Optional[str] = None,
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    settings = get_settings()
    return _build_ai_chat_status_response(
        provider=provider,
        base_url=None,
        api_key=None,
        settings=settings,
        current_user=current_user,
        session=session,
    )


@router.post("/status", response_model=AiChatStatusResponse)
def post_ai_chat_status(
    payload: AiChatStatusRequest,
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    settings = get_settings()
    return _build_ai_chat_status_response(
        provider=payload.provider,
        base_url=payload.base_url,
        api_key=payload.api_key,
        settings=settings,
        current_user=current_user,
        session=session,
    )


@router.get("/providers", response_model=AiChatProvidersResponse)
def get_ai_chat_providers(
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    extra_providers = _get_extra_providers(current_user, session)
    provider_items = [
        _apply_ollama_access_policy_to_provider_item(item)
        for item in list_ai_provider_summaries(extra_providers=extra_providers)
    ]
    if current_user is None:
        provider_items = [_apply_anonymous_provider_policy(item) for item in provider_items]

    return AiChatProvidersResponse(
        default_provider=_get_default_provider_id_for_request(current_user, provider_items),
        items=[AiChatProviderSummary.model_validate(item) for item in provider_items],
    )


@router.get("/saved-configs", response_model=AiChatSavedConfigsResponse)
def get_ai_chat_saved_configs(
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    if current_user is None:
        return AiChatSavedConfigsResponse(signed_in=False, items=[])

    return AiChatSavedConfigsResponse(
        signed_in=True,
        items=[
            AiChatSavedProviderConfig.model_validate(item)
            for item in list_user_ai_chat_provider_configs(session, current_user.id)
        ],
    )


@router.get("/app-configs", response_model=AiChatAppConfigsResponse)
def get_ai_chat_app_configs(
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    if current_user is None:
        return AiChatAppConfigsResponse(signed_in=False, items=[])
    return AiChatAppConfigsResponse(
        signed_in=True,
        items=[
            AiChatAppConfig.model_validate(item)
            for item in list_user_ai_app_configs(session, current_user.id)
        ],
    )


@router.put("/app-configs/{app_id}", response_model=AiChatAppConfig)
def put_ai_chat_app_config(
    app_id: str,
    payload: AiChatSaveAppConfigRequest,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    try:
        saved = save_user_ai_app_config(
            session,
            current_user.id,
            app_id,
            enabled=payload.enabled,
            provider=payload.provider,
            model=payload.model,
            task_models=payload.task_models,
        )
        definition = next(
            (item for item in list_user_ai_app_configs(session, current_user.id) if item["id"] == saved["id"]),
            saved,
        )
    except AiAppConfigError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AiChatAppConfig.model_validate(definition)


@router.get("/ollama-access-keys", response_model=AiChatOllamaAccessKeysResponse)
def get_ai_chat_ollama_access_keys(
    current_user: User = Depends(get_current_active_superuser),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    return AiChatOllamaAccessKeysResponse(
        items=[
            AiChatOllamaAccessKeySummary.model_validate(item)
            for item in list_ollama_access_keys(session)
        ],
    )


@router.post("/ollama-access-keys", response_model=AiChatOllamaAccessKeyDetail)
def post_ai_chat_ollama_access_key(
    payload: AiChatCreateOllamaAccessKeyRequest,
    current_user: User = Depends(get_current_active_superuser),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    try:
        created = create_ollama_access_key(
            session,
            created_by_user_id=current_user.id,
            label=payload.label,
        )
    except (AiChatUserConfigError, OllamaClientError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AiChatOllamaAccessKeyDetail.model_validate(created)


@router.get("/ollama-access-keys/{key_id}", response_model=AiChatOllamaAccessKeyDetail)
def get_ai_chat_ollama_access_key_detail(
    key_id: str,
    current_user: User = Depends(get_current_active_superuser),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    try:
        item = reveal_ollama_access_key(session, key_id)
    except AiChatUserConfigError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return AiChatOllamaAccessKeyDetail.model_validate(item)


@router.delete("/ollama-access-keys/{key_id}", response_model=AiChatDeleteSavedConfigResponse)
def delete_ai_chat_ollama_access_key(
    key_id: str,
    current_user: User = Depends(get_current_active_superuser),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    try:
        delete_ollama_access_key(session, key_id)
    except AiChatUserConfigError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return AiChatDeleteSavedConfigResponse()


@router.get("/prompt-cards", response_model=AiChatPromptCardsResponse)
def get_ai_chat_prompt_cards(
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    if current_user is None:
        return AiChatPromptCardsResponse(signed_in=False, selected_id=None, items=[])

    payload = list_user_ai_chat_prompt_cards(session, current_user.id)
    return AiChatPromptCardsResponse(
        signed_in=True,
        selected_id=payload["selected_id"],
        items=[AiChatPromptCard.model_validate(item) for item in payload["items"]],
    )


@router.put("/prompt-cards", response_model=AiChatPromptCardsResponse)
def put_ai_chat_prompt_cards(
    payload: AiChatPromptCardsUpdateRequest,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    saved = save_user_ai_chat_prompt_cards(
        session,
        current_user.id,
        selected_id=payload.selected_id,
        items=[item.model_dump() for item in payload.items],
    )
    return AiChatPromptCardsResponse(
        signed_in=True,
        selected_id=saved["selected_id"],
        items=[AiChatPromptCard.model_validate(item) for item in saved["items"]],
    )


@router.get("/sessions", response_model=AiChatSessionsResponse)
def get_ai_chat_sessions(
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    if current_user is None:
        return AiChatSessionsResponse(signed_in=False)

    payload = get_user_ai_chat_sessions(session, current_user.id)
    return AiChatSessionsResponse(
        signed_in=True,
        active_session_id=payload["active_session_id"],
        items=[AiChatSessionItem.model_validate(item) for item in payload["items"]],
    )


@router.put("/sessions", response_model=AiChatSessionsResponse)
def put_ai_chat_sessions(
    payload: AiChatSessionsUpdateRequest,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    saved = save_user_ai_chat_sessions(
        session,
        current_user.id,
        active_session_id=payload.active_session_id,
        items=[item.model_dump() for item in payload.items],
    )
    return AiChatSessionsResponse(
        signed_in=True,
        active_session_id=saved["active_session_id"],
        items=[AiChatSessionItem.model_validate(item) for item in saved["items"]],
    )


@router.post("/custom-providers", response_model=AiChatProviderSummary)
def post_ai_chat_custom_provider(
    payload: AiChatCreateCustomProviderRequest,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    if payload.kind == "codex_cli" and not current_user.is_superuser:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="只有管理员可以新增 Codex CLI 来源")
    try:
        custom_provider = save_user_ai_chat_custom_provider(
            session,
            current_user.id,
            label=payload.label,
            kind=payload.kind,
            visibility=payload.visibility,
            base_url=payload.base_url,
            default_model=payload.default_model,
            models=payload.models,
        )
    except (AiChatUserConfigError, OllamaClientError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return AiChatProviderSummary.model_validate(custom_provider)


@router.delete("/custom-providers/{provider_id}", response_model=AiChatDeleteSavedConfigResponse)
def delete_ai_chat_custom_provider(
    provider_id: str,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    try:
        delete_user_ai_chat_custom_provider(session, current_user.id, provider_id)
    except AiChatUserConfigError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AiChatDeleteSavedConfigResponse()


@router.put("/saved-configs/{provider_id}", response_model=AiChatSavedProviderConfig)
def put_ai_chat_saved_config(
    provider_id: str,
    payload: AiChatSaveProviderConfigRequest,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    try:
        extra_providers = _get_extra_providers(current_user, session)
        provider_config = get_ai_provider(provider_id, extra_providers=extra_providers)
        saved_config = save_user_ai_chat_provider_config(
            session,
            current_user.id,
            provider_id,
            base_url="" if provider_config.kind == "codex_cli" and not provider_config.can_manage else payload.base_url,
            preferred_model=payload.preferred_model,
            preferred_models=payload.preferred_models,
            api_key=payload.api_key,
            api_key_label=payload.api_key_label,
            clear_api_key=payload.clear_api_key,
        )
    except AiChatUserConfigError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return AiChatSavedProviderConfig.model_validate(saved_config)


@router.put("/saved-configs/{provider_id}/disabled", response_model=AiChatSavedProviderConfig)
def put_ai_chat_saved_config_disabled(
    provider_id: str,
    payload: AiChatSetProviderDisabledRequest,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    """停用/启用来源；启用是用户本人在 AI 配置页的确认操作。"""
    _ensure_ai_chat_access(current_user)
    try:
        saved_config = set_user_ai_chat_provider_disabled(
            session, current_user.id, provider_id, payload.disabled, reason=payload.reason,
        )
    except AiChatUserConfigError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AiChatSavedProviderConfig.model_validate(saved_config)


@router.post("/saved-configs/{provider_id}/base-urls/{base_url_id}/activate", response_model=AiChatSavedProviderConfig)
def post_ai_chat_saved_config_activate_base_url(
    provider_id: str,
    base_url_id: str,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    try:
        saved_config = activate_user_ai_chat_provider_base_url(
            session,
            current_user.id,
            provider_id,
            base_url_id,
        )
    except AiChatUserConfigError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return AiChatSavedProviderConfig.model_validate(saved_config)


@router.delete("/saved-configs/{provider_id}/base-urls/{base_url_id}", response_model=AiChatSavedProviderConfig)
def delete_ai_chat_saved_config_base_url(
    provider_id: str,
    base_url_id: str,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    try:
        saved_config = delete_user_ai_chat_provider_base_url(
            session,
            current_user.id,
            provider_id,
            base_url_id,
        )
    except AiChatUserConfigError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return AiChatSavedProviderConfig.model_validate(saved_config)


@router.patch("/saved-configs/{provider_id}/base-urls/{base_url_id}", response_model=AiChatSavedProviderConfig)
def patch_ai_chat_saved_config_base_url(
    provider_id: str,
    base_url_id: str,
    payload: AiChatUpdateSavedBaseUrlRequest,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    try:
        saved_config = update_user_ai_chat_provider_base_url(
            session,
            current_user.id,
            provider_id,
            base_url_id,
            base_url=payload.base_url,
        )
    except AiChatUserConfigError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return AiChatSavedProviderConfig.model_validate(saved_config)


@router.get("/codex-access-keys", response_model=AiChatCodexAccessKeysResponse)
def get_ai_chat_codex_access_keys(
    current_user: User = Depends(get_current_active_superuser),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    return AiChatCodexAccessKeysResponse(
        items=[
            AiChatCodexAccessKeySummary.model_validate(item)
            for item in list_codex_access_keys(session)
        ],
    )


@router.post("/codex-access-keys", response_model=AiChatCodexAccessKeyDetail)
def post_ai_chat_codex_access_key(
    payload: AiChatCreateCodexAccessKeyRequest,
    current_user: User = Depends(get_current_active_superuser),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    try:
        created = create_codex_access_key(
            session,
            created_by_user_id=current_user.id,
            label=payload.label,
        )
    except AiChatUserConfigError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AiChatCodexAccessKeyDetail.model_validate(created)


@router.get("/codex-access-keys/{key_id}", response_model=AiChatCodexAccessKeyDetail)
def get_ai_chat_codex_access_key_detail(
    key_id: str,
    current_user: User = Depends(get_current_active_superuser),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    try:
        item = reveal_codex_access_key(session, key_id)
    except AiChatUserConfigError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return AiChatCodexAccessKeyDetail.model_validate(item)


@router.delete("/codex-access-keys/{key_id}", response_model=AiChatDeleteSavedConfigResponse)
def delete_ai_chat_codex_access_key(
    key_id: str,
    current_user: User = Depends(get_current_active_superuser),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    try:
        delete_codex_access_key(session, key_id)
    except AiChatUserConfigError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return AiChatDeleteSavedConfigResponse()


@router.get("/saved-configs/{provider_id}/keys/{key_id}", response_model=AiChatSavedApiKeyDetail)
def get_ai_chat_saved_config_key_detail(
    provider_id: str,
    key_id: str,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    try:
        item = reveal_user_ai_chat_provider_api_key(
            session,
            current_user.id,
            provider_id,
            key_id,
        )
    except AiChatUserConfigError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return AiChatSavedApiKeyDetail.model_validate(item)


@router.post("/saved-configs/{provider_id}/keys/{key_id}/activate", response_model=AiChatSavedProviderConfig)
def post_ai_chat_saved_config_activate_key(
    provider_id: str,
    key_id: str,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    try:
        saved_config = activate_user_ai_chat_provider_api_key(
            session,
            current_user.id,
            provider_id,
            key_id,
        )
    except AiChatUserConfigError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return AiChatSavedProviderConfig.model_validate(saved_config)


@router.delete("/saved-configs/{provider_id}/keys/{key_id}", response_model=AiChatSavedProviderConfig)
def delete_ai_chat_saved_config_key(
    provider_id: str,
    key_id: str,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    try:
        saved_config = delete_user_ai_chat_provider_api_key(
            session,
            current_user.id,
            provider_id,
            key_id,
        )
    except AiChatUserConfigError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return AiChatSavedProviderConfig.model_validate(saved_config)


@router.patch("/saved-configs/{provider_id}/keys/{key_id}", response_model=AiChatSavedProviderConfig)
def patch_ai_chat_saved_config_key(
    provider_id: str,
    key_id: str,
    payload: AiChatUpdateSavedApiKeyRequest,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    try:
        saved_config = update_user_ai_chat_provider_api_key(
            session,
            current_user.id,
            provider_id,
            key_id,
            api_key=payload.api_key,
            models=payload.models,
        )
    except AiChatUserConfigError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return AiChatSavedProviderConfig.model_validate(saved_config)


@router.delete("/saved-configs/{provider_id}", response_model=AiChatDeleteSavedConfigResponse)
def delete_ai_chat_saved_config(
    provider_id: str,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    delete_user_ai_chat_provider_config(session, current_user.id, provider_id)
    return AiChatDeleteSavedConfigResponse()


@router.get("/hidden-providers", response_model=AiChatHiddenProvidersResponse)
def get_ai_chat_hidden_providers(
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    """当前用户在 AI 配置页隐藏的来源 ID；隐藏只影响卡片列表，不删除来源定义。"""
    _ensure_ai_chat_access(current_user)
    return AiChatHiddenProvidersResponse(items=list_user_hidden_ai_providers(session, current_user.id))


@router.put("/hidden-providers/{provider_id}", response_model=AiChatHiddenProvidersResponse)
def put_ai_chat_hidden_provider(
    provider_id: str,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    """隐藏一个来源（幂等），返回隐藏后的完整列表。"""
    _ensure_ai_chat_access(current_user)
    try:
        items = hide_user_ai_provider(session, current_user.id, provider_id)
    except AiProviderVisibilityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AiChatHiddenProvidersResponse(items=items)


@router.delete("/hidden-providers/{provider_id}", response_model=AiChatHiddenProvidersResponse)
def delete_ai_chat_hidden_provider(
    provider_id: str,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    """恢复显示一个来源（幂等），返回恢复后的完整列表。"""
    _ensure_ai_chat_access(current_user)
    try:
        items = show_user_ai_provider(session, current_user.id, provider_id)
    except AiProviderVisibilityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AiChatHiddenProvidersResponse(items=items)


@router.get("/provider-order", response_model=AiChatProviderOrderPayload)
def get_ai_chat_provider_order(
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    """当前用户的来源卡片顺序（即渠道优先级）；未列出的来源按默认顺序排在后面。"""
    _ensure_ai_chat_access(current_user)
    return AiChatProviderOrderPayload(items=list_user_ai_provider_order(session, current_user.id))


@router.put("/provider-order", response_model=AiChatProviderOrderPayload)
def put_ai_chat_provider_order(
    payload: AiChatProviderOrderPayload,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    """整体替换来源卡片顺序（幂等），返回保存后的顺序。"""
    _ensure_ai_chat_access(current_user)
    return AiChatProviderOrderPayload(items=save_user_ai_provider_order(session, current_user.id, payload.items))


@router.get("/model-channel-order", response_model=AiChatModelChannelOrderPayload)
def get_ai_chat_model_channel_order(
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    """当前用户各模型的渠道优先级（键为聚合表归并后的模型名）；未列出的渠道按卡片顺序排在后面。"""
    _ensure_ai_chat_access(current_user)
    return AiChatModelChannelOrderPayload(items=list_user_ai_model_channel_order(session, current_user.id))


@router.put("/model-channel-order", response_model=AiChatModelChannelOrderPayload)
def put_ai_chat_model_channel_order(
    payload: AiChatModelChannelOrderPayload,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    """整体替换各模型的渠道优先级（幂等），返回保存后的结果。"""
    _ensure_ai_chat_access(current_user)
    return AiChatModelChannelOrderPayload(items=save_user_ai_model_channel_order(session, current_user.id, payload.items))


@router.get("/hidden-models", response_model=AiChatHiddenModelsPayload)
def get_ai_chat_hidden_models(
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    """当前用户在 AI 配置页聚合表隐藏的模型；隐藏只影响聚合表显示，不改预设模型或 Key。"""
    _ensure_ai_chat_access(current_user)
    return AiChatHiddenModelsPayload(items=list_user_hidden_ai_models(session, current_user.id))


@router.put("/hidden-models", response_model=AiChatHiddenModelsPayload)
def put_ai_chat_hidden_models(
    payload: AiChatHiddenModelsPayload,
    current_user: User = Depends(get_current_user_from_token),
    session: Session = Depends(get_session),
):
    """整表替换隐藏模型列表（幂等），返回规范化后的完整列表。"""
    _ensure_ai_chat_access(current_user)
    try:
        items = replace_user_hidden_ai_models(session, current_user.id, payload.items)
    except AiModelVisibilityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return AiChatHiddenModelsPayload(items=items)


@router.post("/complete", response_model=AiChatResponse, summary="本地 Qwen 4B 轻量文本推理")
def post_ai_complete(
    payload: AiCompleteRequest,
    credentials: HTTPAuthorizationCredentials | None = Depends(complete_bearer),
    session: Session = Depends(get_session),
):
    """固定 qwen3.5:4b-instruct（关闭思考），适合分类、提取、改写和简单问答。

    Authorization: Bearer <CodeYun Ollama 访问 Key>，无需用户登录会话。
    管理员在 AI 配置页或 POST /api/ai-chat/ollama-access-keys 生成 Key。
    最小请求：{"prompt": "用一句话解释什么是 API"}，结果读取 content。
    response_format=json 时通过 system_prompt 说明需要的 JSON 字段。
    仅文本、无工具、无会话状态；需要历史或流式输出时使用 /chat 或 /chat-stream。
    """
    try:
        ensure_ollama_access_key_allowed(session, credentials.credentials if credentials else None)
    except AiChatUserConfigError as exc:
        raise HTTPException(
            status_code=401, detail="需要有效的 CodeYun Ollama 访问 Key",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    try:
        response = chat_with_provider(
            provider_id="ollama",
            model="qwen3.5:4b-instruct",
            messages=[{"role": "user", "content": payload.prompt}],
            system_prompt=payload.system_prompt,
            temperature=payload.temperature,
            response_format="json" if payload.response_format == "json" else None,
            timeout_seconds=60,
        )
    except OllamaClientError as exc:
        raise HTTPException(status_code=502, detail="本地模型推理失败，请稍后重试") from exc
    return AiChatResponse.model_validate(response)


@router.post("/chat", response_model=AiChatResponse)
def post_ai_chat(
    payload: AiChatRequest,
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    messages = _normalize_chat_request(payload)

    try:
        extra_providers = _get_extra_providers(current_user, session)
        resolved_provider, resolved_base_url, resolved_api_key = _resolve_runtime_provider_config(
            provider=payload.provider,
            base_url=payload.base_url,
            api_key=payload.api_key,
            current_user=current_user,
            session=session,
            extra_providers=extra_providers,
            model=payload.model,
        )
        resolved_model = (payload.model or "").strip()
        if not resolved_model and current_user is not None and resolved_provider not in {"codex", "codex-cli"}:
            saved_runtime_config = get_user_ai_chat_provider_runtime_config(session, current_user.id, resolved_provider)
            raw_preferred_models = saved_runtime_config.get("preferred_models")
            if isinstance(raw_preferred_models, list):
                resolved_model = next(
                    (item.strip() for item in raw_preferred_models if isinstance(item, str) and item.strip()),
                    "",
                )
            if not resolved_model:
                resolved_model = str(saved_runtime_config.get("preferred_model") or "").strip()
        response = chat_with_provider(
            provider_id=resolved_provider,
            base_url=resolved_base_url,
            api_key=resolved_api_key,
            extra_providers=extra_providers,
            messages=messages,
            model=resolved_model or None,
            system_prompt=payload.system_prompt,
            temperature=payload.temperature,
        )
    except (OllamaClientError, AiChatUserConfigError) as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    return AiChatResponse.model_validate(response)


@router.post("/chat-stream")
def post_ai_chat_stream(
    payload: AiChatRequest,
    current_user: Optional[User] = Depends(get_optional_current_user_from_token),
    session: Session = Depends(get_session),
):
    _ensure_ai_chat_access(current_user)
    messages = _normalize_chat_request(payload)
    try:
        extra_providers = _get_extra_providers(current_user, session)
        resolved_provider, resolved_base_url, resolved_api_key = _resolve_runtime_provider_config(
            provider=payload.provider,
            base_url=payload.base_url,
            api_key=payload.api_key,
            current_user=current_user,
            session=session,
            extra_providers=extra_providers,
            model=payload.model,
        )
        resolved_model = (payload.model or "").strip()
        if not resolved_model and current_user is not None and resolved_provider not in {"codex", "codex-cli"}:
            saved_runtime_config = get_user_ai_chat_provider_runtime_config(session, current_user.id, resolved_provider)
            raw_preferred_models = saved_runtime_config.get("preferred_models")
            if isinstance(raw_preferred_models, list):
                resolved_model = next(
                    (item.strip() for item in raw_preferred_models if isinstance(item, str) and item.strip()),
                    "",
                )
            if not resolved_model:
                resolved_model = str(saved_runtime_config.get("preferred_model") or "").strip()
    except AiChatUserConfigError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    def event_generator():
        try:
            for event in stream_chat_with_provider(
                provider_id=resolved_provider,
                base_url=resolved_base_url,
                api_key=resolved_api_key,
                extra_providers=extra_providers,
                messages=messages,
                model=resolved_model or None,
                system_prompt=payload.system_prompt,
                temperature=payload.temperature,
            ):
                yield _encode_stream_event(event)
        except (OllamaClientError, AiChatUserConfigError) as exc:
            yield _encode_stream_event(
                {
                    "type": "error",
                    "detail": str(exc),
                }
            )

    return StreamingResponse(
        event_generator(),
        media_type="application/x-ndjson",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
