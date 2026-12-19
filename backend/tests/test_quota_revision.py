from __future__ import annotations

import os

from backend.core.ai.providers import quota_revision


def test_revision_changes_with_source_file_metadata(tmp_path):
    source = tmp_path / "snapshot.json"
    missing = quota_revision.revision_from_sources((source,))
    source.write_text('{"value": 1}', encoding="utf-8")
    first = quota_revision.revision_from_sources((source,))
    assert first != missing
    assert quota_revision.revision_from_sources((source,)) == first

    os.utime(source, ns=(1_000_000_000, 1_000_000_000))
    second = quota_revision.revision_from_sources((source,))
    assert second != first
    os.utime(source, ns=(2_000_000_000, 2_000_000_000))
    assert quota_revision.revision_from_sources((source,)) != second


def test_quota_revisions_cover_every_panel_and_follow_their_files(tmp_path, monkeypatch):
    from backend.core.ai.providers import (
        balances,
        deepseek_balance,
        hahamodel_errors,
        hahamodel_usage,
        openai_credit_usage,
        opencode_usage,
        origincoder_balance,
    )
    from backend.core.codex import weekly_quota

    def source(name: str):
        return tmp_path / name

    codex_snapshot = source("codex_snapshot.json")
    monkeypatch.setattr(weekly_quota, "get_codex_quota_snapshot_path", lambda: codex_snapshot)
    monkeypatch.setattr(weekly_quota, "get_codex_weekly_quota_history_path", lambda: source("codex_history.json"))
    monkeypatch.setattr(openai_credit_usage, "credit_state_path", lambda: source("openai_credits.json"))
    monkeypatch.setattr(balances, "get_provider_balance_snapshot_path", lambda: source("provider_balances.json"))
    monkeypatch.setattr(origincoder_balance, "get_origincoder_history_path", lambda: source("origin_history.json"))
    monkeypatch.setattr(origincoder_balance, "get_origincoder_budget_path", lambda: source("origin_budget.json"))
    monkeypatch.setattr(opencode_usage, "list_opencode_go_accounts", lambda: [{
        "credential_id": "account-1", "resource": "go1", "label": "OpenCode Go1",
    }])
    monkeypatch.setattr(
        opencode_usage,
        "get_opencode_usage_snapshot_path",
        lambda *, credential_id="": source(f"opencode_{credential_id}_snapshot.json"),
    )
    monkeypatch.setattr(
        opencode_usage,
        "get_opencode_usage_history_path",
        lambda *, credential_id="": source(f"opencode_{credential_id}_history.json"),
    )
    monkeypatch.setattr(deepseek_balance, "get_deepseek_balance_snapshot_path", lambda: source("deepseek_snapshot.json"))
    monkeypatch.setattr(deepseek_balance, "get_deepseek_balance_history_path", lambda: source("deepseek_history.json"))
    monkeypatch.setattr(hahamodel_usage, "get_hahamodel_snapshot_path", lambda: source("hahamodel_snapshot.json"))
    monkeypatch.setattr(hahamodel_usage, "get_hahamodel_history_path", lambda: source("hahamodel_history.json"))
    monkeypatch.setattr(hahamodel_usage, "get_hahamodel_daily_history_path", lambda: source("hahamodel_daily.json"))
    monkeypatch.setattr(hahamodel_errors, "error_history_path", lambda: source("hahamodel_errors.json"))
    monkeypatch.setattr(hahamodel_errors, "codehub_history_path", lambda: source("codehub_errors.json"))

    first = quota_revision.quota_revisions()
    assert set(first) == {"codex", "openai", "origin", "opencode", "deepseek", "hahamodel"}
    assert all(isinstance(value, str) and len(value) == 16 for value in first.values())
    assert quota_revision.quota_revisions() == first

    codex_snapshot.write_text('{"groups": []}', encoding="utf-8")
    after = quota_revision.quota_revisions()
    assert after["codex"] != first["codex"]
    assert {key: value for key, value in after.items() if key != "codex"} == {
        key: value for key, value in first.items() if key != "codex"
    }
