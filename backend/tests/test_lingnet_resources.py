"""CodeYun 宿主向灵网提供的模型资源：取自最早创建的活跃超级管理员的 AI 配置。"""
from __future__ import annotations

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

import backend.db
from backend.core.ai.chat_user_config import save_user_ai_chat_custom_provider, save_user_ai_chat_provider_config
from backend.models import AppSetting, User
from backend.plugins.modules.lingnet import CodeYunHost


@pytest.fixture
def engine(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    User.__table__.create(engine)
    AppSetting.__table__.create(engine)
    monkeypatch.setattr(backend.db, "engine", engine)
    yield engine
    engine.dispose()


def test_resources_come_from_earliest_superuser_with_keys_and_hide_keys(engine):
    with Session(engine) as session:
        session.add(User(username="bare-admin", hashed_password="x", is_superuser=True, is_active=True, created_at=0))
        session.add(User(username="inactive", hashed_password="x", is_superuser=True, is_active=False, created_at=1))
        session.add(User(username="admin", hashed_password="x", is_superuser=True, is_active=True, created_at=2))
        session.add(User(username="later", hashed_password="x", is_superuser=True, is_active=True, created_at=3))
        session.commit()
        custom = save_user_ai_chat_custom_provider(session, 3, label="OpenCode Go", kind="openai_compatible",
            visibility="private", base_url="https://opencode.ai/zen/go/v1", default_model="glm-5")
        save_user_ai_chat_provider_config(session, 3, custom["id"], preferred_models=["glm-5", "kimi-k2"],
            api_key="sk-admin-plaintext-0001")
        save_user_ai_chat_provider_config(session, 3, "302ai", base_url="https://api.302.ai/v1")
        save_user_ai_chat_provider_config(session, 4, "openrouter", api_key="sk-later-plaintext-0002")

    host = CodeYunHost()
    items = host.list_resources()
    assert [item["id"] for item in items] == [custom["id"]]
    item = items[0]
    assert item["label"] == "OpenCode Go"
    assert item["base_url"] == "https://opencode.ai/zen/go/v1"
    assert (item["default_model"], item["models"]) == ("glm-5", ["glm-5", "kimi-k2"])
    assert "api_key" not in item and "plaintext" not in str(items)
    assert item["key_hint"].endswith("0001")

    full = host.get_resource(custom["id"])
    assert full["api_key"] == "sk-admin-plaintext-0001"
    assert {k: v for k, v in full.items() if k != "api_key"} == item
    assert host.get_resource("302ai") is None
    assert host.get_resource("openrouter") is None


def test_resources_fail_soft(monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("db down")

    monkeypatch.setattr(backend.db, "engine", None)
    monkeypatch.setattr("sqlmodel.Session.__init__", broken)
    host = CodeYunHost()
    assert host.list_resources() == []
    assert host.get_resource("anything") is None
