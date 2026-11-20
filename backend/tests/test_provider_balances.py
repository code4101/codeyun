"""灵网 AI 搭配页的供应余额：按 Key 采集、单家失败保留上次读数、按 base_url 映射到资源。"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.core.ai.providers import balances as provider_balances


@pytest.fixture
def snapshots(monkeypatch, tmp_path):
    monkeypatch.setattr(provider_balances, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(provider_balances, "SNAPSHOT_READERS", {"deepseek": lambda: {"text": "¥18.52", "low": False, "observed_at": 1}})
    return tmp_path


def test_failed_probe_keeps_last_reading_and_other_providers(snapshots, monkeypatch):
    monkeypatch.setattr(provider_balances, "KEY_COLLECTORS", {
        "openrouter": lambda key: {"text": "$9.65", "low": False},
        "aihubmix": lambda key: {"text": "$3.20", "low": False},
    })
    provider_balances.collect_provider_balance_snapshots(lambda provider_id: "sk-x")

    def fail(key):
        raise RuntimeError("HTTP 401")

    monkeypatch.setattr(provider_balances, "KEY_COLLECTORS", {
        "openrouter": lambda key: {"text": "$9.00", "low": False},
        "aihubmix": fail,
        "302ai": fail,
    })
    result = provider_balances.collect_provider_balance_snapshots(lambda provider_id: "" if provider_id == "302ai" else "sk-x")
    assert set(result["errors"]) == {"aihubmix"}

    balances = provider_balances.read_provider_balances()
    assert balances["openrouter"]["text"] == "$9.00"
    assert balances["aihubmix"]["text"] == "$3.20"
    assert balances["aihubmix"]["url"].startswith("https://aihubmix.com")
    assert balances["deepseek"]["text"] == "¥18.52"
    assert "302ai" not in balances


def test_balance_provider_matches_base_url_host():
    assert provider_balances.balance_provider_for("https://api.deepseek.com/v1") == "deepseek"
    assert provider_balances.balance_provider_for("https://api.aihubmix.com/v1") == "aihubmix"
    assert provider_balances.balance_provider_for("https://api.302.ai/v1") == "302ai"
    assert provider_balances.balance_provider_for("https://opencode.ai/zen/go/v1") == "opencode-go"
    assert provider_balances.balance_provider_for(
        "https://ws-e3eno85dctgs0pak.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
    ) == "bailian"
    assert provider_balances.balance_provider_for("https://hahamodel.com/v1") == "hahamodel"
    assert provider_balances.balance_provider_for("http://127.0.0.1:11434") is None
    assert provider_balances.balance_provider_for("https://notopenrouter.ai/v1") is None


def test_recorded_balance_survives_collection_and_cli_writes_it(snapshots, monkeypatch, capsys):
    provider_balances.main(["record", "bailian", "¥20.00", "--low"])
    assert '"¥20.00"' in capsys.readouterr().out
    monkeypatch.setattr(provider_balances, "KEY_COLLECTORS", {"openrouter": lambda key: {"text": "$9.65", "low": False}})
    provider_balances.collect_provider_balance_snapshots(lambda provider_id: "sk-x")

    balances = provider_balances.read_provider_balances()
    assert balances["bailian"]["text"] == "¥20.00" and balances["bailian"]["low"] is True
    assert balances["bailian"]["url"] == "https://billing-cost.console.aliyun.com/home"
    assert balances["openrouter"]["text"] == "$9.65"

    provider_balances.main(["clear", "bailian"])
    assert "bailian" not in provider_balances.read_provider_balances()
    provider_balances.main(["record", "bailian", "CNY20.00"])
    assert provider_balances.read_provider_balances()["bailian"]["text"] == "¥20.00"
