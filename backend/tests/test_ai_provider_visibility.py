from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from backend.api.ai_chat import (
    delete_ai_chat_hidden_provider,
    get_ai_chat_hidden_providers,
    put_ai_chat_hidden_provider,
)
from backend.core.ai.provider_visibility import (
    build_ai_hidden_providers_setting_key,
    hide_user_ai_provider,
    list_user_hidden_ai_providers,
    show_user_ai_provider,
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


def test_hide_and_show_are_idempotent_and_per_user():
    with _build_session() as session:
        alice = _create_user(session, "alice")
        bob = _create_user(session, "bob")

        assert hide_user_ai_provider(session, alice.id, " OpenRouter ") == ["openrouter"]
        assert hide_user_ai_provider(session, alice.id, "openrouter") == ["openrouter"]
        assert hide_user_ai_provider(session, alice.id, "302ai") == ["openrouter", "302ai"]
        assert list_user_hidden_ai_providers(session, bob.id) == []

        assert show_user_ai_provider(session, alice.id, "openrouter") == ["302ai"]
        assert show_user_ai_provider(session, alice.id, "openrouter") == ["302ai"]
        assert list_user_hidden_ai_providers(session, alice.id) == ["302ai"]


def test_list_ignores_malformed_stored_items():
    with _build_session() as session:
        alice = _create_user(session, "alice")
        session.add(AppSetting(
            key=build_ai_hidden_providers_setting_key(alice.id),
            value={"providers": ["ollama", "", 3, "OLLAMA", "x" * 200]},
        ))
        session.commit()

        assert list_user_hidden_ai_providers(session, alice.id) == ["ollama", "3"]


def test_api_round_trip_and_rejects_invalid_id():
    with _build_session() as session:
        alice = _create_user(session, "alice")

        assert put_ai_chat_hidden_provider("codex", current_user=alice, session=session).items == ["codex"]
        assert get_ai_chat_hidden_providers(current_user=alice, session=session).items == ["codex"]
        assert delete_ai_chat_hidden_provider("codex", current_user=alice, session=session).items == []

        with pytest.raises(HTTPException) as exc_info:
            put_ai_chat_hidden_provider("   ", current_user=alice, session=session)
        assert exc_info.value.status_code == 400
