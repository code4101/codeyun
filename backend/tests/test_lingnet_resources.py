"""CodeYun 宿主向灵网提供的模型资源：取自最早创建的活跃超级管理员的 AI 配置。"""
from __future__ import annotations

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

import backend.db
from backend.core.ai.chat_user_config import save_user_ai_chat_custom_provider, save_user_ai_chat_provider_config
from backend.models import AppSetting, User
from backend.plugins.modules.lingnet import CodeYunHost


def test_resource_model_catalog_initial_incremental_and_empty_selection(engine):
    with Session(engine) as session:
        user = User(username='catalog-owner', hashed_password='x', is_superuser=True, is_active=True)
        session.add(user)
        session.commit()
        save_user_ai_chat_provider_config(session, user.id, 'openai', api_key='fake-key', preferred_models=['gpt-6'])
    host = CodeYunHost()
    catalog = ['gpt-6', 'gpt-6.1', 'gpt-6.1-20261101', 'text-embedding-3-large', 'gpt-image-2']
    saved = host.save_resource('openai', {'discovered_models': catalog})
    assert set(saved['model_catalog']['available']) == set(catalog)
    assert len(saved['models']) < len(catalog)
    assert 'text-embedding-3-large' not in saved['models']
    host.save_resource('openai', {'models': []})
    assert next(r for r in host.list_resources() if r['id'] == 'openai')['models'] == []
    assert host.save_resource('openai', {'discovered_models': catalog})['models'] == []
    updated = host.save_resource('openai', {'discovered_models': [*catalog, 'gpt-6.2']})
    assert updated['models'] == ['gpt-6.2']
    host.save_resource('openai', {'models': []})
    host.save_resource('openai', {'discovered_models': catalog})
    assert host.save_resource('openai', {'discovered_models': [*catalog, 'gpt-6.2']})['models'] == []
    with pytest.raises(ValueError, match='空模型目录'):
        host.save_resource('openai', {'discovered_models': []})
    assert len(host.get_resource('openai')['model_catalog']['available']) == len(catalog) + 1


def test_initial_resource_models_are_small_and_skip_specialized_snapshots():
    from backend.core.ai.resource_model_catalog import merge_resource_model_catalog
    models = ['gpt-6', 'gpt-6.1', 'gpt-6.1-20261101', 'gpt-image-2',
              'text-embedding-3-large', 'whisper-1', 'claude-opus-4-6', 'deepseek-v4']
    catalog, enabled = merge_resource_model_catalog({}, models, [])
    assert set(enabled) == {'gpt-6.1', 'claude-opus-4-6', 'deepseek-v4'}
    assert set(catalog['available']) == set(models)


def test_supplier_families_use_own_catalog_and_can_be_selected_while_off(engine):
    with Session(engine) as session:
        user = User(username='families-owner', hashed_password='x', is_superuser=True, is_active=True)
        session.add(user)
        session.commit()
        save_user_ai_chat_provider_config(session, user.id, 'openai', api_key='fake-key', preferred_models=['gpt-6.1'])
        save_user_ai_chat_provider_config(session, user.id, 'deepseek', api_key='fake-key', preferred_models=['deepseek-v4'])
    h = CodeYunHost()
    item = h.save_resource('openai', {'discovered_models': ['gpt-6.1', 'gpt-6.2', 'gemini-3']})
    assert {g['family'] for g in item['model_families']} == {'GPT', 'Gemini'}
    assert next(g for g in item['model_families'] if g['family'] == 'GPT')['enabled'] is True
    assert next(g for g in item['model_families'] if g['family'] == 'Gemini')['enabled'] is False
    h.save_resource('openai', {'disabled': True})
    item = h.save_resource('openai', {'enabled_families': ['Gemini']})
    assert item['models'] == ['gemini-3'] and item['disabled'] is True
    item = h.save_resource('openai', {'discovered_models': ['gpt-6.1', 'gemini-3', 'gemini-3.1', 'llama-4']})
    assert item['models'] == ['gemini-3', 'gemini-3.1']
    with pytest.raises(ValueError, match='不支持'):
        h.save_resource('openai', {'enabled_families': ['Qwen']})
    assert next(r for r in h.list_resources() if r['id'] == 'openai')['disabled'] is True


def test_resource_catalog_refresh_is_cached_and_failure_does_not_fabricate_models(engine, monkeypatch):
    from urllib.error import HTTPError
    with Session(engine) as session:
        user = User(username='discovery-owner', hashed_password='x', is_superuser=True, is_active=True)
        session.add(user)
        session.commit()
        save_user_ai_chat_provider_config(session, user.id, 'openai', api_key='fake-key', preferred_models=['gpt-6'])
    h = CodeYunHost()
    calls = []
    def discover(*args):
        calls.append(True)
        return ['gpt-6', 'gpt-6.1']
    monkeypatch.setattr('backend.core.ai.model_catalog.discover_resource_models', discover)
    item = h.save_resource('openai', {'refresh_models': True})
    assert item['model_catalog']['source_status'] == 'api'
    h.save_resource('openai', {'refresh_models': True})
    assert len(calls) == 1
    h.save_resource('openai', {'disabled': True})
    h.save_resource('openai', {'refresh_models': True, 'force_refresh': True})
    assert len(calls) == 1
    h.save_resource('openai', {'disabled': False})
    def denied(*args):
        calls.append(True)
        raise HTTPError('https://api.example/models', 401, 'denied', {}, None)
    monkeypatch.setattr('backend.core.ai.model_catalog.discover_resource_models', denied)
    failed = h.save_resource('openai', {'refresh_models': True, 'force_refresh': True})
    assert '401' in failed['model_catalog']['error']
    assert failed['model_catalog']['available'] == item['model_catalog']['available']
    h.save_resource('openai', {'refresh_models': True})
    assert len(calls) == 2


def test_public_catalog_only_reads_documented_model_fields():
    import html
    import json
    from backend.core.ai.resource_model_sources import parse_302_public_catalog
    data = [{'list': [{'model': 'gpt-5.4'}, {'model': 'claude-sonnet-4-6'}, {'model': 'gpt-5.4'}, {'title': 'not-a-model'}]}]
    page = '<astro-input data-message="' + html.escape(json.dumps(data), quote=True) + '"></astro-input>'
    assert parse_302_public_catalog(page) == ['claude-sonnet-4-6', 'gpt-5.4']
    with pytest.raises(ValueError, match='结构'):
        parse_302_public_catalog('<p>GPT Qwen Gemini</p>')


def test_unknown_model_prefixes_do_not_create_supplier_families():
    from backend.core.ai.resource_model_catalog import resource_model_families, select_resource_families
    models = ['coding-model-a', 'cc-model-b', 'gpt-6.1']
    families = resource_model_families({}, models)
    assert {g['family'] for g in families} == {'GPT', '其他'}
    with pytest.raises(ValueError, match='不支持'):
        select_resource_families({}, models, ['Coding'])


def test_public_catalog_fallback_keeps_credential_failure_visible(engine, monkeypatch):
    from urllib.error import HTTPError
    with Session(engine) as session:
        user = User(username='fallback-owner', hashed_password='x', is_superuser=True, is_active=True)
        session.add(user)
        session.commit()
        save_user_ai_chat_provider_config(session, user.id, '302ai', api_key='fake-key')
    def denied(*args):
        raise HTTPError('https://api.302.ai/v1/models', 401, 'denied', {}, None)
    monkeypatch.setattr('backend.core.ai.model_catalog.discover_resource_models', denied)
    monkeypatch.setattr('backend.core.ai.resource_model_sources.discover_public_model_catalog',
        lambda item: {'models': ['gpt-5.4', 'claude-sonnet-4-6'], 'source_url': 'https://price.302.ai/pricing/'})
    item = CodeYunHost().save_resource('302ai', {'refresh_models': True, 'force_refresh': True})
    assert item['model_catalog']['source_status'] == 'public'
    assert '401' in item['model_catalog']['error']
    assert {g['family'] for g in item['model_families']} == {'GPT', 'Claude'}


def test_key_model_catalog_keeps_identity_after_clearing(engine):
    from backend.core.ai.chat_user_config import update_user_ai_chat_provider_api_key
    with Session(engine) as session:
        user = User(username='key-owner', hashed_password='x', is_superuser=True, is_active=True)
        session.add(user)
        session.commit()
        config = save_user_ai_chat_provider_config(session, user.id, 'openai', api_key='fake-key', api_key_label='one')
        update_user_ai_chat_provider_api_key(session, user.id, 'openai', config['active_key_id'], models=['gpt-6'])
    h = CodeYunHost()
    resource = next(r for r in h.list_resources() if r['id'] == 'openai-one')
    h.save_resource(resource['id'], {'discovered_models': ['gpt-6', 'gpt-6.1']})
    saved = h.save_resource(resource['id'], {'models': []})
    assert saved['id'] == resource['id']
    assert saved['models'] == []
    assert h.get_resource(resource['id'])['models'] == []


@pytest.fixture
def engine(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    User.__table__.create(engine)
    AppSetting.__table__.create(engine)
    monkeypatch.setattr(backend.db, "engine", engine)
    monkeypatch.setattr("backend.core.ai.providers.balances.read_provider_balances", dict)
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


def test_deepseek_resource_carries_phase_without_balance_snapshot(engine, monkeypatch):
    with Session(engine) as session:
        session.add(User(username="admin", hashed_password="x", is_superuser=True, is_active=True, created_at=0))
        session.commit()
        save_user_ai_chat_provider_config(
            session,
            1,
            "deepseek",
            base_url="https://api.deepseek.com/v1",
            preferred_models=["deepseek-flash"],
            api_key="sk-deepseek-secret",
        )

    monkeypatch.setattr(
        "backend.core.ai.providers.deepseek_pricing.deepseek_phase_status",
        lambda: {"phase": "peak", "phase_label": "忙时", "phase_title": "工作日高峰时段"},
    )
    [item] = CodeYunHost().list_resources()
    assert item["availability"] == {
        "phase": "peak",
        "phase_label": "忙时",
        "phase_title": "工作日高峰时段",
    }
    assert "balance" not in item


def test_opencode_go_deepseek_carries_its_own_phase(engine, monkeypatch):
    with Session(engine) as session:
        session.add(User(username="admin", hashed_password="x", is_superuser=True, is_active=True, created_at=0))
        session.commit()
        save_user_ai_chat_provider_config(
            session,
            1,
            "opencode-go",
            base_url="https://opencode.ai/zen/go/v1",
            preferred_models=["deepseek-v4.1-flash"],
            api_key="sk-opencode-secret",
        )
        custom = save_user_ai_chat_custom_provider(session, 1, label="Go 非 DS", kind="openai_compatible",
            visibility="private", base_url="https://opencode.ai/zen/go/v1", default_model="glm-5")
        save_user_ai_chat_provider_config(session, 1, custom["id"], preferred_models=["glm-5"],
            api_key="sk-opencode-secret-2")

    monkeypatch.setattr(
        "backend.core.ai.providers.opencode_pricing.opencode_go_phase_status",
        lambda: {"phase": "offpeak", "phase_label": "闲时 5 折", "phase_title": "OpenCode Go 基础价"},
    )
    items = {item["id"]: item for item in CodeYunHost().list_resources()}
    assert items["opencode-go"]["availability"] == {
        "phase": "offpeak",
        "phase_label": "闲时 5 折",
        "phase_title": "OpenCode Go 基础价",
    }
    # 同一地址但清单里没有 DeepSeek 时，不展示 DeepSeek 的计价状态。
    assert "availability" not in items[custom["id"]]


def test_resources_fail_soft(monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("db down")

    monkeypatch.setattr(backend.db, "engine", None)
    monkeypatch.setattr("sqlmodel.Session.__init__", broken)
    host = CodeYunHost()
    assert host.list_resources() == []
    assert host.get_resource("anything") is None


def test_save_and_delete_resources_write_ai_config(engine):
    from backend.core.ai.chat_user_config import (
        get_user_ai_chat_provider_runtime_config,
        list_user_ai_chat_custom_providers,
        list_user_ai_chat_provider_configs,
    )

    with Session(engine) as session:
        session.add(User(username="admin", hashed_password="x", is_superuser=True, is_active=True, created_at=0))
        session.commit()

    host = CodeYunHost()
    with pytest.raises(ValueError):
        host.save_resource("", {"label": "No Key", "base_url": "https://x/v1"})

    created = host.save_resource("", {
        "label": "Relay", "base_url": "https://relay.example/v1/", "kind": "openai_compatible",
        "models": ["m1", "m2"], "default_model": "m2", "api_key": "sk-relay-secret-a1b2",
    })
    rid = created["id"]
    assert created["label"] == "Relay"
    assert created["base_url"] == "https://relay.example/v1"
    assert (created["default_model"], created["models"]) == ("m2", ["m2", "m1"])
    assert created["key_hint"] == "sk-r...a1b2" and "api_key" not in created
    assert host.get_resource(rid)["api_key"] == "sk-relay-secret-a1b2"
    with Session(engine) as session:
        raw = session.get(AppSetting, "user:1:ai_chat_provider_configs").value
    assert "sk-relay-secret-a1b2" not in str(raw)

    # 只改给出的键；api_key 空串不改 Key
    updated = host.save_resource(rid, {"label": "Relay 2", "default_model": "m1", "api_key": ""})
    assert (updated["id"], updated["label"], updated["models"]) == (rid, "Relay 2", ["m1", "m2"])
    assert updated["base_url"] == "https://relay.example/v1"
    assert host.get_resource(rid)["api_key"] == "sk-relay-secret-a1b2"

    updated = host.save_resource(rid, {"base_url": "https://relay2.example/v1", "api_key": "sk-new-secret-c3d4"})
    assert updated["base_url"] == "https://relay2.example/v1"
    assert updated["key_hint"].endswith("c3d4")
    assert host.get_resource(rid)["api_key"] == "sk-new-secret-c3d4"
    with Session(engine) as session:
        [config] = list_user_ai_chat_provider_configs(session, 1)
        assert config["key_count"] == 1
        assert get_user_ai_chat_provider_runtime_config(session, 1, rid)["api_key"] == "sk-new-secret-c3d4"

    with pytest.raises(ValueError):
        host.save_resource("missing", {"label": "x"})

    assert host.delete_resource(rid) is True
    assert host.delete_resource(rid) is False
    assert host.list_resources() == []
    with Session(engine) as session:
        assert list_user_ai_chat_custom_providers(session, 1) == []


def test_save_builtin_resource_models_and_key(engine):
    with Session(engine) as session:
        session.add(User(username="admin", hashed_password="x", is_superuser=True, is_active=True, created_at=0))
        session.commit()
        save_user_ai_chat_provider_config(session, 1, "openrouter", api_key="sk-or-secret-0001")

    host = CodeYunHost()
    with pytest.raises(ValueError):
        host.save_resource("openrouter", {"label": "Renamed"})
    item = host.save_resource("openrouter", {"models": ["a/b", "c/d"]})
    assert (item["default_model"], item["models"]) == ("a/b", ["a/b", "c/d"])
    host.save_resource("openrouter", {"api_key": "sk-or-secret-0002"})
    assert host.get_resource("openrouter")["api_key"] == "sk-or-secret-0002"
    assert host.delete_resource("openrouter") is True
    assert host.get_resource("openrouter") is None


def test_resource_order_follows_ai_config_page_and_reorder_persists(engine):
    from backend.core.ai.chat_user_config import (
        list_user_ai_chat_provider_configs,
        update_user_ai_chat_provider_api_key,
    )
    from backend.core.ai.provider_visibility import list_user_ai_provider_order, save_user_ai_provider_order

    with Session(engine) as session:
        session.add(User(username="admin", hashed_password="x", is_superuser=True, is_active=True, created_at=0))
        session.commit()
        for provider_id in ("302ai", "deepseek", "openrouter"):
            save_user_ai_chat_provider_config(session, 1, provider_id, api_key=f"sk-{provider_id}-secret")
        for label in ("claude", "gpt", "gemini"):
            save_user_ai_chat_provider_config(session, 1, "aihubmix", api_key=f"sk-{label}-secret", api_key_label=label)
        keys = {key["label"]: key["id"] for key in list_user_ai_chat_provider_configs(session, 1)[1]["keys"]}
        for label, key_id in keys.items():
            update_user_ai_chat_provider_api_key(session, 1, "aihubmix", key_id, models=[f"{label}-model"])
        # 页面左栏：排过的来源在前，其余按默认目录顺序
        save_user_ai_provider_order(session, 1, ["openrouter", "ds"])

    host = CodeYunHost()
    ids = [item["id"] for item in host.list_resources()]
    assert ids[:2] == ["openrouter", "deepseek"]
    assert ids[2:] == sorted(ids[2:], key=["302ai", "aihubmix-claude", "aihubmix-gpt", "aihubmix-gemini"].index)

    assert host.reorder_resources(["aihubmix-gemini", "unknown", "deepseek", "aihubmix-claude"]) is True
    ids = [item["id"] for item in host.list_resources()]
    assert ids == ["aihubmix-gemini", "aihubmix-claude", "aihubmix-gpt", "deepseek", "openrouter", "302ai"]
    with Session(engine) as session:
        # 写进页面同一份存储：卡片顺序与来源内 Key 顺序
        # 旧 deepseek 配置对应页面上的 ds 卡片
        order = list_user_ai_provider_order(session, 1)
        assert order[:3] == ["aihubmix", "ds", "openrouter"] and "302ai" in order[3:]
        aihubmix = next(c for c in list_user_ai_chat_provider_configs(session, 1) if c["provider"] == "aihubmix")
        assert [key["label"] for key in aihubmix["keys"]] == ["gemini", "claude", "gpt"]
        # 之后新加的 Key 排在已排序的后面
        save_user_ai_chat_provider_config(session, 1, "aihubmix", api_key="sk-qwen-secret", api_key_label="qwen")
        aihubmix = next(c for c in list_user_ai_chat_provider_configs(session, 1) if c["provider"] == "aihubmix")
        assert [key["label"] for key in aihubmix["keys"]] == ["gemini", "claude", "gpt", "qwen"]


def test_disabled_resource_is_listed_but_never_hands_out_its_key(engine):
    from backend.core.devices.lingnet_directory import LingnetError

    from backend.core.ai.chat_user_config import (
        AiChatProviderDisabledError,
        get_user_ai_chat_provider_runtime_config,
        list_user_ai_chat_provider_configs,
        set_user_ai_chat_provider_disabled,
    )
    from backend.core.ai.system_resources import SystemAiResourceError, resolve_system_ai_resource
    from backend.plugins.modules.lingnet import provider_api_key

    with Session(engine) as session:
        session.add(User(username="code4101", hashed_password="x", is_superuser=True, is_active=True, created_at=0))
        session.commit()
        custom = save_user_ai_chat_custom_provider(session, 1, label="bailian · qwen", kind="openai_compatible",
            visibility="private", base_url="https://ws-x.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
            default_model="qwen3.8-max")
        rid = custom["id"]
        save_user_ai_chat_provider_config(session, 1, rid, preferred_models=["qwen3.8-max"], api_key="sk-bailian-secret-9999")
        set_user_ai_chat_provider_disabled(session, 1, rid, True, reason="百炼已停用，须用户同意")

    host = CodeYunHost()
    [item] = host.list_resources()
    assert (item["id"], item["disabled"], item["models"], item["default_model"]) == (rid, True, ["qwen3.8-max"], "qwen3.8-max")
    assert item["key_hint"].endswith("9999") and "sk-bailian-secret" not in str(item)
    with pytest.raises(LingnetError, match="百炼已停用，须用户同意"):
        host.get_resource(rid)
    assert provider_api_key(rid) == ""
    with Session(engine) as session:
        with pytest.raises(AiChatProviderDisabledError, match="须用户同意"):
            get_user_ai_chat_provider_runtime_config(session, 1, rid)
        with pytest.raises(SystemAiResourceError, match="须用户同意"):
            resolve_system_ai_resource(session=session, provider_id=rid)

    # 改模型、换 Key 都不会顺带解除停用；Key 本身保留
    host.save_resource(rid, {"models": ["qwen3.8-max", "qwen-flash"], "api_key": "sk-bailian-secret-8888"})
    [configured] = host.list_resources()
    assert configured['models'] == ['qwen3.8-max', 'qwen-flash']
    assert configured['disabled'] is True
    with Session(engine) as session:
        [config] = list_user_ai_chat_provider_configs(session, 1)
        assert config["disabled"] is True and config["key_count"] == 1
    with pytest.raises(LingnetError):
        host.get_resource(rid)

    # 只有显式启用才恢复
    with Session(engine) as session:
        set_user_ai_chat_provider_disabled(session, 1, rid, False)
    assert host.get_resource(rid)["api_key"] == "sk-bailian-secret-8888"
    assert host.list_resources()[0]["disabled"] is False
