from __future__ import annotations

import datetime as dt

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.routes.codex import codex_setup as codex_setup_api
from backend.models import User


_ADMIN = User(username="quota-projection-admin", hashed_password="", is_active=True, is_superuser=True)


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(codex_setup_api.router)
    app.dependency_overrides[codex_setup_api.get_optional_current_user_from_token] = lambda: _ADMIN
    app.dependency_overrides[codex_setup_api.get_session] = lambda: None
    return TestClient(app)


def _history(minutes: int, point_count: int = 1) -> dict:
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    return {
        "name": f"窗口 {minutes}",
        "window_start": now,
        "window_end": now,
        "reset_at": now,
        "period_minutes": minutes,
        "periods": [{"start_at": now, "reset_at": now}],
        "remaining_percent": 80,
        "points": [{"at": now, "remaining_percent": 80}] * point_count,
    }


def test_codex_compact_omits_duplicate_general_window(monkeypatch):
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    groups = [{
        "id": "codex", "name": "Codex",
        "windows": [{"label": "5 小时", "remaining_percent": 80, "window_minutes": 300}],
    }]
    history = _history(300)
    from backend.core.codex import weekly_quota

    monkeypatch.setattr(codex_setup_api, "load_codex_quota_snapshot", lambda: {"observed_at": now, "groups": groups})
    monkeypatch.setattr(codex_setup_api, "list_codex_weekly_quota_snapshots", lambda: [])
    monkeypatch.setattr(codex_setup_api, "build_codex_general_quota_window", lambda *_: history)
    monkeypatch.setattr(codex_setup_api, "build_codex_window_histories", lambda *_: {"codex:300": history})
    monkeypatch.setattr(weekly_quota, "codex_quota_snapshot_warning", lambda *_: "")

    with _client() as client:
        full = client.get("/quota").json()
        compact = client.get("/quota?compact=true").json()

    assert full["general_window"] is not None
    assert compact["general_window"] is None
    assert compact["window_histories"]["codex:300"]["points"]


def test_opencode_compact_keeps_monthly_points_and_cycle_metadata(monkeypatch):
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    histories = {
        "rolling": _history(300),
        "weekly": _history(10080),
        "monthly": _history(43200),
    }
    snapshot = {
        "observed_at": now,
        "payload": {
            "available": True,
            "windows": [{"id": "rolling", "label": "5 小时", "remaining_percent": 80, "reset_at": now}],
            "error": "",
        },
        "last_error": "",
        "last_error_at": "",
    }
    monkeypatch.setattr(codex_setup_api, "load_opencode_usage_snapshot", lambda *, credential_id="": snapshot)
    monkeypatch.setattr(codex_setup_api, "read_opencode_usage_history", lambda *, credential_id="": [])
    monkeypatch.setattr(codex_setup_api, "build_opencode_window_histories", lambda *_args, **_kwargs: histories)
    account = {"resource": "go1", "label": "OpenCode Go1", "credential_id": "account-1"}

    full = codex_setup_api._opencode_account_response(account)
    compact = codex_setup_api._opencode_account_response(account, compact=True)

    assert full.monthly_window is not None
    assert full.window_histories["rolling"].points
    assert compact.monthly_window is None
    assert compact.window_histories["rolling"].points == []
    assert compact.window_histories["weekly"].points == []
    assert compact.window_histories["rolling"].periods
    assert compact.window_histories["monthly"].points


def test_hahamodel_compact_skips_unused_weekly_curve(monkeypatch):
    observed_at = (dt.datetime.now().astimezone() - dt.timedelta(hours=1)).isoformat()
    history_calls = []
    from backend.core.ai.providers import hahamodel_errors

    monkeypatch.setattr(codex_setup_api, "read_hahamodel_daily_usage", lambda *, observed_at: [
        {"date": "2026-11-01", "values": {"gpt": 1.5}},
    ])
    monkeypatch.setattr(codex_setup_api, "read_hahamodel_token_config", lambda: {"token": "abcdefghijklmnop"})
    monkeypatch.setattr(codex_setup_api, "read_hahamodel_history", lambda: history_calls.append(1) or {"1": 1.0})
    monkeypatch.setattr(codex_setup_api, "read_hahamodel_aligned_history", lambda *, observed_at: {})
    monkeypatch.setattr(codex_setup_api, "build_hahamodel_weekly_window", lambda *_args, **_kwargs: {
        "window_start": observed_at, "window_end": observed_at, "max": 10.0,
        "periods": [], "weeks": [], "points": [{"at": observed_at, "value": 5.0}],
    })
    monkeypatch.setattr(hahamodel_errors, "read_hahamodel_errors", lambda: {
        "days": [{"date": "2026-11-01", "total": 2, "categories": {"http_500": 2}, "keys": {"gpt": 2}}],
        "observed_at": observed_at,
        "error": "",
    })
    monkeypatch.setattr(hahamodel_errors, "read_codehub_errors", lambda: {
        "days": [{
            "date": "2026-11-01", "final_errors": 1, "requests": 0, "retries": 0,
            "error_total": 1, "error_categories": {"quota": 1}, "by_status": {}, "by_kind": {},
        }],
        "observed_at": observed_at,
        "error": "",
    })
    payload = {
        "configured": True, "available": True, "balance": 10.0, "used_total": 2.0,
        "request_count": 3, "source": "account",
    }

    compact = codex_setup_api._hahamodel_response(payload, observed_at, compact=True)
    assert compact.weekly_window is None
    assert compact.daily_errors == []
    assert compact.daily_usage
    assert compact.codehub_errors
    assert history_calls == []

    full = codex_setup_api._hahamodel_response(payload, observed_at)
    assert full.weekly_window is not None
    assert full.daily_errors
    assert history_calls == [1]
