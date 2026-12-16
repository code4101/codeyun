"""Quota-aware OpenCode Go account selection for chat, CLI, and proxy paths."""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import replace

import requests

from backend.core.ai import chat
from backend.core.ai.providers import opencode_usage as usage


NOW = dt.datetime(2026, 12, 16, 4, 0, tzinfo=dt.timezone.utc)


def _accounts() -> list[dict]:
    return [
        {
            "resource": "custom-opencode-go",
            "label": "OpenCode Go1",
            "credential_id": usage.credential_id_for_key("key-go1"),
            "key": "key-go1",
        },
        {
            "resource": "custom-opencode-go-go2",
            "label": "OpenCode Go2",
            "credential_id": usage.credential_id_for_key("key-go2"),
            "key": "key-go2",
        },
    ]


def _payload(remaining: int, reset_at: str, status: str = "ok") -> dict:
    return {
        "available": True,
        "windows": [
            {
                "id": "weekly",
                "label": "每周",
                "remaining_percent": remaining,
                "reset_at": reset_at,
                "status": status,
            }
        ],
        "error": "",
    }


def _install(monkeypatch, snapshots: dict[str, dict], *, auth_key: str = "key-go2") -> None:
    monkeypatch.setattr(usage, "list_opencode_go_accounts", lambda **_: _accounts())
    monkeypatch.setattr(usage, "read_opencode_go_key", lambda: auth_key)

    def load_snapshot(*, credential_id: str = "", path=None):
        return {
            "observed_at": "2026-12-16T03:00:00+00:00",
            "payload": snapshots.get(credential_id) or {},
            "last_error": "",
            "last_error_at": "",
            "credential_id": credential_id,
        }

    monkeypatch.setattr(usage, "load_opencode_usage_snapshot", load_snapshot)


def test_exhausted_go2_falls_back_to_go1_without_leaving_opencode_go(monkeypatch) -> None:
    go1 = usage.credential_id_for_key("key-go1")
    go2 = usage.credential_id_for_key("key-go2")
    _install(monkeypatch, {
        go1: _payload(87, "2026-12-21T00:00:00Z"),
        go2: _payload(0, "2026-12-21T00:00:00Z", "rate-limited"),
    })

    selected = usage.select_opencode_go_credential(preferred_key="key-go2", now=NOW)

    assert selected["key"] == "key-go1"
    assert selected["resource"] == "custom-opencode-go"
    assert selected["fallback"] is True
    assert selected["state"] == "available"


def test_preferred_go2_resource_uses_auth_account_then_falls_back(monkeypatch) -> None:
    go1 = usage.credential_id_for_key("key-go1")
    go2 = usage.credential_id_for_key("key-go2")
    _install(monkeypatch, {
        go1: _payload(87, "2026-12-21T00:00:00Z"),
        go2: _payload(0, "2026-12-21T00:00:00Z", "rate-limited"),
    })

    selected = usage.select_opencode_go_credential(
        preferred_resource="custom-opencode-go-go2", now=NOW
    )

    assert selected["key"] == "key-go1"
    assert selected["fallback"] is True


def test_expired_zero_window_does_not_block_go2(monkeypatch) -> None:
    go2 = usage.credential_id_for_key("key-go2")
    _install(monkeypatch, {go2: _payload(0, "2026-12-15T00:00:00Z", "rate-limited")})

    selected = usage.select_opencode_go_credential(preferred_key="key-go2", now=NOW)

    assert selected["key"] == "key-go2"
    assert selected["fallback"] is False
    assert selected["state"] == "available"


def test_unknown_snapshot_keeps_preferred_key_without_loading_accounts(monkeypatch) -> None:
    monkeypatch.setattr(usage, "list_opencode_go_accounts", lambda **_: (_ for _ in ()).throw(AssertionError()))
    monkeypatch.setattr(usage, "load_opencode_usage_snapshot", lambda **_: {
        "observed_at": "", "payload": {}, "last_error": "", "last_error_at": "", "credential_id": "",
    })

    selected = usage.select_opencode_go_credential(preferred_key="manual-key", now=NOW)

    assert selected["key"] == "manual-key"
    assert selected["state"] == "unknown"
    assert selected["fallback"] is False


def test_all_exhausted_accounts_keep_preferred_key_and_report_state(monkeypatch) -> None:
    go1 = usage.credential_id_for_key("key-go1")
    go2 = usage.credential_id_for_key("key-go2")
    _install(monkeypatch, {
        go1: _payload(0, "2026-12-21T00:00:00Z", "rate-limited"),
        go2: _payload(0, "2026-12-21T00:00:00Z", "rate-limited"),
    })

    selected = usage.select_opencode_go_credential(preferred_key="key-go2", now=NOW)

    assert selected["key"] == "key-go2"
    assert selected["state"] == "exhausted"
    assert selected["reset_at"] == "2026-12-21T00:00:00+00:00"


def test_resource_quota_state_exposes_exhaustion_for_bench_precheck(monkeypatch) -> None:
    go2 = usage.credential_id_for_key("key-go2")
    _install(monkeypatch, {go2: _payload(0, "2026-12-21T00:00:00Z", "rate-limited")})

    state = usage.opencode_go_resource_quota_state("custom-opencode-go-go2", now=NOW)

    assert state and state["state"] == "exhausted"
    assert state["label"] == "OpenCode Go2"
    assert state["blocking_window"] == "weekly"
    assert state["reset_at"] == "2026-12-21T00:00:00+00:00"
    assert usage.opencode_go_resource_quota_state("aihubmix", now=NOW) is None


def test_chat_switches_away_from_exhausted_custom_go2_key(monkeypatch) -> None:
    base = chat.get_ai_provider("302ai", api_key="key-go2")
    custom = replace(
        base,
        id="custom-opencode-go-go2",
        provider="",
        base_url="https://opencode.ai/zen/go/v1",
        api_key="key-go2",
        configured=True,
    )
    seen: dict[str, object] = {}
    monkeypatch.setattr(
        usage,
        "select_opencode_go_credential",
        lambda **kwargs: {"key": "key-go1"} if kwargs.get("preferred_key") == "key-go2" else {"key": ""},
    )

    def post(url, **kwargs):
        seen.update(url=url, authorization=kwargs["headers"]["Authorization"])
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps({
            "model": "deepseek-v4.1-flash",
            "choices": [{"message": {"content": "OK"}}],
        }).encode()
        response._content_consumed = True
        return response

    monkeypatch.setattr(chat.requests, "post", post)
    result = chat.chat_with_provider(
        provider_id="custom-opencode-go-go2",
        extra_providers=(custom,),
        messages=[{"role": "user", "content": "hi"}],
    )

    assert result["content"] == "OK"
    assert seen["url"] == "https://opencode.ai/zen/go/v1/chat/completions"
    assert seen["authorization"] == "Bearer key-go1"


def test_opencode_cli_environment_uses_selected_key_via_env_placeholder(monkeypatch) -> None:
    from backend.core.agents import background, cli, policy

    env = {"OPENCODE_CONFIG_CONTENT": json.dumps({"provider": {"other": {"options": {"baseUrl": "x"}}}})}
    result = cli.opencode_go_environment(env, "key-go1")
    inline = json.loads(result["OPENCODE_CONFIG_CONTENT"])
    assert result["CODEYUN_OPENCODE_GO_API_KEY"] == "key-go1"
    assert inline["provider"]["other"]["options"]["baseUrl"] == "x"
    assert inline["provider"]["opencode-go"]["options"]["apiKey"] == "{env:CODEYUN_OPENCODE_GO_API_KEY}"
    assert "key-go1" not in result["OPENCODE_CONFIG_CONTENT"]

    monkeypatch.setattr(policy, "read_ds_key", lambda route: "key-go1")
    monkeypatch.setattr(cli, "cli_command", lambda driver, args, child_env: (args, child_env))
    _command, child_env = background.incident_command({
        "provider": "opencode", "workspace_dir": "C:/work", "resume": False,
    })
    assert child_env["CODEYUN_OPENCODE_GO_API_KEY"] == "key-go1"
    assert json.loads(child_env["OPENCODE_CONFIG_CONTENT"])["provider"]["opencode-go"]["options"]["apiKey"] \
        == "{env:CODEYUN_OPENCODE_GO_API_KEY}"


def test_proxy_default_headers_use_quota_selected_go_key(monkeypatch) -> None:
    from backend.services import opencode_proxy

    monkeypatch.setattr(opencode_proxy, "read_opencode_go_key", lambda: "key-go2")
    monkeypatch.setattr(
        opencode_proxy,
        "select_opencode_go_credential",
        lambda **kwargs: {"key": "key-go1"} if kwargs.get("preferred_key") == "key-go2" else {"key": ""},
    )

    headers = opencode_proxy._upstream_headers("chat/completions")

    assert headers["Authorization"] == "Bearer key-go1"


def test_provider_catalog_projection_skips_ds_credential_resolution(monkeypatch) -> None:
    monkeypatch.setattr(
        chat,
        "read_ds_key",
        lambda route: (_ for _ in ()).throw(AssertionError("catalog must not resolve keys")),
    )

    providers = chat._build_provider_map(resolve_ds_credential=False)

    ds = providers[chat.DS_RESOURCE_ID]
    assert ds.base_url == "https://opencode.ai/zen/go/v1"
    assert ds.configured is False


def test_account_cache_timestamp_starts_after_scan(monkeypatch) -> None:
    from types import SimpleNamespace

    usage.invalidate_opencode_accounts_cache()
    scans: list[str] = []

    def fake_credentials(provider_id: str = "") -> list[dict]:
        scans.append(provider_id)
        return [{
            "id": "custom-opencode-go",
            "label": "OpenCode Go1",
            "base_url": "https://opencode.ai/zen/go/v1",
            "disabled": False,
            "api_key": "key-go1",
        }]

    monkeypatch.setattr(
        "backend.core.ai.resource_service.list_model_resource_credentials",
        fake_credentials,
    )
    # Scan begins at t=100 but finishes at t=120. The cache must be stamped at
    # 120, otherwise the next call at 121 sees an already-expired entry.
    ticks = iter([100.0, 120.0, 121.0])
    monkeypatch.setattr(usage, "time", SimpleNamespace(monotonic=lambda: next(ticks)))

    first = usage.list_opencode_go_accounts(refresh=True)
    second = usage.list_opencode_go_accounts()

    assert [account["credential_id"] for account in first] == [usage.credential_id_for_key("key-go1")]
    assert second == first
    assert scans == ["opencode-go"]
    usage.invalidate_opencode_accounts_cache()


def test_resource_credentials_do_not_recurse_into_ds_quota(monkeypatch, tmp_path) -> None:
    from sqlalchemy.pool import StaticPool
    from sqlmodel import Session, create_engine

    import backend.db
    from backend.core import settings
    from backend.core.ai import resource_service
    from backend.core.ai.chat_user_config import save_user_ai_chat_provider_config
    from backend.models import AppSetting, User

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    User.__table__.create(engine)
    AppSetting.__table__.create(engine)
    monkeypatch.setattr(backend.db, "engine", engine)
    monkeypatch.setattr(settings, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    with Session(engine) as session:
        user = User(id=1, username="owner", hashed_password="x", is_superuser=True, is_active=True)
        session.add(user)
        session.commit()
        save_user_ai_chat_provider_config(session, user.id, "openai", api_key="synthetic-secret")

    monkeypatch.setattr(
        chat,
        "read_ds_key",
        lambda route: (_ for _ in ()).throw(AssertionError("recursive DS key resolution")),
    )

    credentials = resource_service.list_model_resource_credentials()

    assert any(item["id"] == "openai" and item["api_key"] == "synthetic-secret" for item in credentials)
    engine.dispose()
