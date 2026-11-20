from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from backend.api.routes.ai.ai_chat import AiChatHiddenModelsPayload, get_ai_chat_hidden_models, put_ai_chat_hidden_models
from backend.core.ai.chat_user_config import list_user_ai_chat_provider_configs, save_user_ai_chat_provider_config
from backend.core.ai.model_visibility import (
    build_ai_hidden_models_setting_key,
    list_user_hidden_ai_models,
    replace_user_hidden_ai_models,
)
from backend.models import AppSetting, User


def _build_session() -> Session:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    User.__table__.create(engine, checkfirst=True)
    AppSetting.__table__.create(engine, checkfirst=True)
    return Session(engine)


def _create_user(session: Session, username: str) -> User:
    user = User(username=username, nickname=username, hashed_password="x", is_active=True)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def test_replace_is_idempotent_normalized_and_per_user():
    with _build_session() as session:
        alice = _create_user(session, "alice")
        bob = _create_user(session, "bob")

        assert replace_user_hidden_ai_models(session, alice.id, [" Qwen3-8-Max ", "qwen3-8-max", "gpt-6-sol"]) == [
            "qwen3-8-max",
            "gpt-6-sol",
        ]
        assert replace_user_hidden_ai_models(session, alice.id, ["qwen3-8-max", "gpt-6-sol"]) == ["qwen3-8-max", "gpt-6-sol"]
        assert list_user_hidden_ai_models(session, bob.id) == []
        assert replace_user_hidden_ai_models(session, alice.id, []) == []
        assert list_user_hidden_ai_models(session, alice.id) == []


def test_hiding_models_does_not_touch_provider_presets():
    with _build_session() as session:
        alice = _create_user(session, "alice")
        save_user_ai_chat_provider_config(session, alice.id, "openrouter", preferred_models=["gpt-6-sol"], api_key="sk-x-0001")
        before = list_user_ai_chat_provider_configs(session, alice.id)
        replace_user_hidden_ai_models(session, alice.id, ["gpt-6-sol"])
        assert list_user_ai_chat_provider_configs(session, alice.id) == before


def test_list_ignores_malformed_stored_items():
    with _build_session() as session:
        alice = _create_user(session, "alice")
        session.add(AppSetting(
            key=build_ai_hidden_models_setting_key(alice.id),
            value={"models": ["glm-5-3", "", 3, "GLM-5-3", "x" * 300]},
        ))
        session.commit()
        assert list_user_hidden_ai_models(session, alice.id) == ["glm-5-3"]


def test_api_get_put_and_reject_invalid():
    with _build_session() as session:
        alice = _create_user(session, "alice")
        assert get_ai_chat_hidden_models(current_user=alice, session=session).items == []
        saved = put_ai_chat_hidden_models(AiChatHiddenModelsPayload(items=["kimi-k3"]), current_user=alice, session=session)
        assert saved.items == ["kimi-k3"]
        assert get_ai_chat_hidden_models(current_user=alice, session=session).items == ["kimi-k3"]
        with pytest.raises(HTTPException) as exc_info:
            put_ai_chat_hidden_models(AiChatHiddenModelsPayload(items=["  "]), current_user=alice, session=session)
        assert exc_info.value.status_code == 400
        assert get_ai_chat_hidden_models(current_user=alice, session=session).items == ["kimi-k3"]
