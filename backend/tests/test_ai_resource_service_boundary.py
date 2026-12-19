"""One resource owner serves plugin adapters, refreshes and scheduled balances."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, create_engine

from backend.core.ai import resource_service


def test_balance_job_uses_the_core_key_provider(monkeypatch):
    from backend.core.ai import quota_refresh as ai_quota_refresh
    from backend.core.ai.providers import balances as provider_balances

    providers = []
    monkeypatch.setattr(provider_balances, "collect_provider_balance_snapshots", providers.append)
    ai_quota_refresh.collect_provider_balances()
    assert providers == [resource_service.provider_api_key]


def test_refresh_uses_core_without_a_plugin_host(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from backend.core.ai import resource_model_catalog
    from backend.core import settings
    import backend.core.ai.model_catalog as model_catalog

    item = {"id": "provider", "model_catalog": {}, "disabled": False}
    calls = []
    monkeypatch.setattr(settings, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(resource_service, "list_model_resources", lambda: [item])
    monkeypatch.setattr(resource_service, "get_model_resource", lambda resource: {"api_key": "synthetic"})
    monkeypatch.setattr(model_catalog, "discover_resource_models", lambda item, key: ["model"])
    monkeypatch.setattr(resource_service, "save_model_resource",
                        lambda resource, fields: calls.append((resource, fields)) or fields)
    assert resource_model_catalog.refresh_resource_model_catalog("provider") == {"discovered_models": ["model"]}
    assert calls == [("provider", {"discovered_models": ["model"]})]
    item["disabled"] = True
    monkeypatch.setattr(resource_service, "get_model_resource",
                        lambda resource: (_ for _ in ()).throw(AssertionError("disabled credential read")))
    assert resource_model_catalog.refresh_resource_model_catalog("provider", force=True) is item
    assert len(calls) == 1


def test_resource_import_does_not_load_host_assembly_or_start_workers():
    script = """
import subprocess, sys, threading
before = set(threading.enumerate())
class ForbiddenPopen(subprocess.Popen):
    def __init__(self, *args, **kwargs):
        raise AssertionError('resource import started a process')
subprocess.Popen = ForbiddenPopen
from backend.core.ai import resource_service, resource_model_catalog
assert not any(name == 'backend.plugins' or name.startswith('backend.plugins.') for name in sys.modules)
assert set(threading.enumerate()) == before
"""
    kwargs = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    result = subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[2],
                            capture_output=True, text=True, timeout=30, **kwargs)
    assert result.returncode == 0, result.stderr


def test_plugin_compatibility_aliases_share_one_cache_and_discovery():
    from backend.core.plugins import discovery, extensions
    from backend.plugins import discovery as legacy_discovery, extensions as legacy_extensions

    assert legacy_discovery is discovery
    assert legacy_extensions is extensions
    assert legacy_extensions._extensions is extensions._extensions


@pytest.fixture
def resource_engine(monkeypatch):
    import backend.db
    from backend.models import AppSetting, User
    from backend.core.ai.chat_user_config import save_user_ai_chat_provider_config

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    User.__table__.create(engine)
    AppSetting.__table__.create(engine)
    monkeypatch.setattr(backend.db, "engine", engine)
    with Session(engine) as session:
        user = User(id=1, username="owner", hashed_password="x", is_superuser=True, is_active=True)
        session.add(user)
        session.commit()
        save_user_ai_chat_provider_config(session, user.id, "openai", api_key="synthetic-secret")
    yield engine
    engine.dispose()


def test_adding_sibling_keeps_existing_resource_identity_and_credentials(resource_engine, monkeypatch, tmp_path):
    from types import SimpleNamespace

    from backend.core import settings

    monkeypatch.setattr(settings, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    original = resource_service.save_model_resource("", {
        "label": "OpenCode Go", "base_url": "https://opencode.ai/inference/go/openai/v1",
        "models": ["deepseek-v4.1-flash"], "api_key": "go1-test-key",
    })
    go2 = resource_service.save_model_resource("", {
        "sibling": original["id"], "label": "Go2", "models": ["deepseek-v4-pro"], "api_key": "go2-test-key",
    })

    assert resource_service.get_model_resource(original["id"]) == {**original, "api_key": "go1-test-key"}
    assert resource_service.get_model_resource(go2["id"]) == {**go2, "api_key": "go2-test-key"}
    assert go2["id"] != original["id"]
    assert go2["base_url"] == original["base_url"]
    assert go2["models"] == ["deepseek-v4-pro"]
    assert "api_key" not in go2


def test_application_projection_uses_current_policy_and_preserves_reset(resource_engine):
    from backend.core.ai import app_config
    from backend.core.devices.lingnet_directory import LingnetError

    app_id = app_config.AI_APP_LIBRARY_QA
    before = next(item for item in resource_service.list_ai_apps() if item["id"] == app_id)
    assert before["custom"] is False
    resource_service.save_ai_app(app_id, {"harness": "codex", "model": "custom-model"})
    selected = next(item for item in resource_service.list_ai_apps() if item["id"] == app_id)
    assert (selected["custom"], selected["harness"], selected["model"]) == (True, "codex", "custom-model")
    resource_service.save_ai_app(app_id, {})
    assert next(item for item in resource_service.list_ai_apps() if item["id"] == app_id) == before
    resource_service.save_ai_app(app_id, {"harness": "api", "resource": "openai", "model": "selected-model"})
    api = next(item for item in resource_service.list_ai_apps() if item["id"] == app_id)
    assert (api["harness"], api["resource"], api["model"]) == ("api", "openai", "selected-model")
    with pytest.raises(LingnetError, match="应用供应或模型已变化"):
        resource_service.save_ai_app(app_id, api, expected_resource="old-provider")
    resource_service.save_ai_app(app_id, api, expected_resource="openai")
    assert "synthetic-secret" not in str(resource_service.list_ai_apps())
    attendance = app_config.AI_APP_NOTE_SHEET_EXCEL_IMPORT
    locked = next(item for item in resource_service.list_ai_apps() if item["id"] == attendance)
    assert locked["harness"] == "codex" and locked["harnesses"] == ["codex"]
    with pytest.raises(LingnetError, match="不支持"):
        resource_service.save_ai_app(attendance, {"harness": "api", "resource": "openai"})
    with Session(resource_engine) as session:
        assert not app_config.get_user_ai_app_selection(session, 1, attendance)["custom"]
