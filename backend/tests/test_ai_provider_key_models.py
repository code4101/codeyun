"""Key 级模型清单：按模型路由 Key、hahamodel 拆分卡片合并迁移、灵网资源按 Key 展开。"""
from __future__ import annotations

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

import backend.db
from backend.core.ai.app_config import AI_APP_GIT_COMMIT, get_user_ai_app_config, save_user_ai_app_config
from backend.core.ai.chat_user_config import (
    activate_user_ai_chat_provider_api_key,
    get_user_ai_chat_provider_runtime_config,
    list_user_ai_chat_custom_providers,
    list_user_ai_chat_provider_configs,
    save_user_ai_chat_custom_provider,
    save_user_ai_chat_provider_config,
    update_user_ai_chat_provider_api_key,
)
from backend.core.ai.provider_key_merge import migrate_hahamodel_split_providers
from backend.models import AppSetting, User
from backend.plugins.modules.lingnet import CodeYunHost


@pytest.fixture
def engine(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    User.__table__.create(engine)
    AppSetting.__table__.create(engine)
    monkeypatch.setattr(backend.db, "engine", engine)
    with Session(engine) as session:
        session.add(User(id=1, username="admin", hashed_password="x", is_superuser=True, is_active=True, created_at=0))
        session.commit()
    yield engine
    engine.dispose()


def _config(session, provider_id):
    return next(item for item in list_user_ai_chat_provider_configs(session, 1) if item["provider"] == provider_id)


def _two_key_provider(session):
    custom = save_user_ai_chat_custom_provider(session, 1, label="Multi", kind="openai_compatible",
        visibility="private", base_url="https://multi.example/v1", default_model="claude-opus-5-5")
    pid = custom["id"]
    save_user_ai_chat_provider_config(session, 1, pid, api_key="sk-claude-plain-0001", api_key_label="claude")
    save_user_ai_chat_provider_config(session, 1, pid, api_key="sk-qwen-plain-0002", api_key_label="qwen")
    keys = _config(session, pid)["keys"]
    update_user_ai_chat_provider_api_key(session, 1, pid, keys[0]["id"], models=["claude-opus-5-5", "claude-haiku-5-5"])
    update_user_ai_chat_provider_api_key(session, 1, pid, keys[1]["id"], models=["qwen3.8-max-0902", "qwen3.7-plus"])
    return pid


def test_key_level_models_route_calls_and_union_presets(engine):
    with Session(engine) as session:
        pid = _two_key_provider(session)
        config = _config(session, pid)
        assert config["has_key_models"] is True
        assert config["preferred_models"] == ["claude-opus-5-5", "claude-haiku-5-5", "qwen3.8-max-0902", "qwen3.7-plus"]
        assert [key["models"] for key in config["keys"]] == [
            ["claude-opus-5-5", "claude-haiku-5-5"],
            ["qwen3.8-max-0902", "qwen3.7-plus"],
        ]

        def key_for(model):
            return get_user_ai_chat_provider_runtime_config(session, 1, pid, model=model)["api_key"]

        assert key_for("qwen3.7-plus") == "sk-qwen-plain-0002"
        assert key_for("qwen3.8-max-0902") == "sk-qwen-plain-0002"
        assert key_for("qwen3-7-plus") == "sk-qwen-plain-0002"  # 点/横线写法差异视为同一个
        assert key_for("vendor/qwen3.7-plus") == "sk-qwen-plain-0002"  # 忽略 vendor/ 前缀
        assert key_for("claude-opus-5-5") == "sk-claude-plain-0001"
        active = next(key for key in config["keys"] if key["is_active"])
        expected_active = "sk-claude-plain-0001" if active["label"] == "claude" else "sk-qwen-plain-0002"
        assert key_for("unknown-model") == expected_active  # 都不含时退回激活 Key
        # 日期快照不归并：只有 -0902 的 Key 不会被选给 qwen3.8-max，退回激活 Key
        claude_key_id = next(key["id"] for key in config["keys"] if key["label"] == "claude")
        activate_user_ai_chat_provider_api_key(session, 1, pid, claude_key_id)
        assert key_for("qwen3.8-max") == "sk-claude-plain-0001"
        assert key_for(None) == "sk-claude-plain-0001"  # 未指定模型按首个预设模型

        # 卡片回传并集不应把 Key 级模型写进来源级清单
        save_user_ai_chat_provider_config(session, 1, pid, preferred_models=[*config["preferred_models"], "extra-model"])
        assert _config(session, pid)["preferred_models"][-1] == "extra-model"
        assert _config(session, pid)["preferred_models"].count("qwen3.7-plus") == 1

        # 清空 Key 级清单后恢复普通单清单行为
        for key in config["keys"]:
            update_user_ai_chat_provider_api_key(session, 1, pid, key["id"], models=[])
        assert _config(session, pid)["has_key_models"] is False


def test_single_key_provider_behaviour_unchanged(engine):
    with Session(engine) as session:
        save_user_ai_chat_provider_config(session, 1, "openrouter", preferred_models=["a", "b"], api_key="sk-or-plain-0003")
        runtime = get_user_ai_chat_provider_runtime_config(session, 1, "openrouter", model="zzz")
        assert runtime["api_key"] == "sk-or-plain-0003"
        assert runtime["preferred_models"] == ["a", "b"]
        assert _config(session, "openrouter")["has_key_models"] is False


def _split_cards(session):
    ids = {}
    for name, models, secret in (
        ("Claude", ["claude-opus-5-5", "claude-haiku-5-5"], "sk-haha-claude-0001"),
        ("GPT", ["gpt-6-astra", "gpt-6-sol"], "sk-haha-gpt-0002"),
        ("Gemini", ["gemini-3.8-flash"], "sk-haha-gemini-0003"),
        ("Qwen", ["qwen3.8-max-0902", "qwen3.7-plus"], "sk-haha-qwen-0004"),
    ):
        custom = save_user_ai_chat_custom_provider(session, 1, label=f"hahamodel · {name}", kind="openai_compatible",
            visibility="private", base_url="https://hahamodel.com/v1", default_model=models[0], models=models)
        ids[name.lower()] = custom["id"]
        save_user_ai_chat_provider_config(session, 1, custom["id"], preferred_models=models, api_key=secret,
            api_key_label=name.lower())
    save_user_ai_app_config(session, 1, AI_APP_GIT_COMMIT, provider=ids["gpt"], model="gpt-6-sol")
    return ids


def test_hahamodel_migration_is_idempotent(engine):
    with Session(engine) as session:
        ids = _split_cards(session)
        assert ids["claude"] == "custom-hahamodel-claude"
        before = {item["provider"]: item["keys"][0]["masked_value"] for item in list_user_ai_chat_provider_configs(session, 1)}

        results = migrate_hahamodel_split_providers(session)
        assert [len(item["moved_keys"]) for item in results] == [4]
        assert results[0]["updated_apps"] == [AI_APP_GIT_COMMIT]

        assert [item["id"] for item in list_user_ai_chat_custom_providers(session, 1)] == ["custom-hahamodel"]
        config = _config(session, "custom-hahamodel")
        assert config["base_url"] == "https://hahamodel.com/v1"
        assert [key["label"] for key in config["keys"]] == ["claude", "gpt", "gemini", "qwen"]
        assert [key["masked_value"] for key in config["keys"]] == [before[ids[n]] for n in ("claude", "gpt", "gemini", "qwen")]
        assert config["keys"][2]["models"] == ["gemini-3.8-flash"]
        app = get_user_ai_app_config(session, 1, AI_APP_GIT_COMMIT)
        assert (app["provider"], app["model"]) == ("custom-hahamodel", "gpt-6-sol")
        runtime = get_user_ai_chat_provider_runtime_config(session, 1, "custom-hahamodel", model="gpt-6-sol")
        assert runtime["api_key"] == "sk-haha-gpt-0002"

        snapshot = session.get(AppSetting, "user:1:ai_chat_provider_configs").value
        assert migrate_hahamodel_split_providers(session) == []
        assert session.get(AppSetting, "user:1:ai_chat_provider_configs").value == snapshot


def test_lingnet_resources_expand_key_level_models(engine):
    with Session(engine) as session:
        _split_cards(session)
        migrate_hahamodel_split_providers(session)
        save_user_ai_chat_provider_config(session, 1, "openrouter", preferred_models=["x"], api_key="sk-or-plain-0005")

    host = CodeYunHost()
    items = {item["id"]: item for item in host.list_resources()}
    assert set(items) == {
        "custom-hahamodel-claude", "custom-hahamodel-gpt", "custom-hahamodel-gemini", "custom-hahamodel-qwen", "openrouter",
    }
    assert "plain" not in str(items)
    assert all(not key.startswith("_") for item in items.values() for key in item)
    assert items["custom-hahamodel-qwen"]["models"] == ["qwen3.8-max-0902", "qwen3.7-plus"]
    assert items["custom-hahamodel-qwen"]["base_url"] == "https://hahamodel.com/v1"
    assert host.get_resource("custom-hahamodel-gemini")["api_key"] == "sk-haha-gemini-0003"
    assert host.get_resource("custom-hahamodel-claude")["api_key"] == "sk-haha-claude-0001"
    assert host.get_resource("openrouter")["api_key"] == "sk-or-plain-0005"
    assert host.get_resource("custom-hahamodel") is None
