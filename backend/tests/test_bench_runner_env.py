"""Bench runner isolation tests."""
from __future__ import annotations

from pathlib import Path


def test_official_codex_account_gets_clean_home_with_login(tmp_path, monkeypatch) -> None:
    from backend.standard.bench import runner

    native = tmp_path / "native-codex"
    native.mkdir()
    (native / "auth.json").write_text('{"auth_mode": "chatgpt"}', encoding="utf-8")
    (native / "models_cache.json").write_text('{"models": []}', encoding="utf-8")
    (native / "AGENTS.md").write_text("global instructions", encoding="utf-8")
    (native / "config.toml").write_text(
        'model = "x"\n\n[model_providers.combo]\nname = "x"\n', encoding="utf-8")
    monkeypatch.setenv("CODEX_HOME", str(native))
    (tmp_path / "run-account").mkdir()
    (tmp_path / "run-supplier").mkdir()

    account = runner._clean_environment({}, tmp_path / "run-account", "codex", "account:codex")
    account_home = Path(account["CODEX_HOME"])
    assert account_home == (tmp_path / "run-account" / ".codex").resolve()
    assert (account_home / "auth.json").read_text(encoding="utf-8") == '{"auth_mode": "chatgpt"}'
    assert (account_home / "models_cache.json").is_file()
    assert (account_home / "models.json").is_file()
    assert not (account_home / "config.toml").exists()
    assert not (account_home / "AGENTS.md").exists()

    supplier = runner._clean_environment({"CODEX_HOME": str(native)}, tmp_path / "run-supplier", "codex", "302ai")
    assert supplier["CODEX_HOME"] != str(native.resolve())
    assert supplier["CODEX_HOME"].endswith(".codex")
    target = Path(supplier["CODEX_HOME"])
    assert (target / "models_cache.json").is_file()
    assert (target / "models.json").is_file()
    config = (target / "config.toml").read_text(encoding="utf-8")
    assert "model_catalog_json" in config
    assert config.index("model_catalog_json") < config.index("[model_providers.combo]")


def test_official_codex_account_requires_login(tmp_path, monkeypatch) -> None:
    from backend.standard.bench import runner

    native = tmp_path / "native-codex"
    native.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(native))
    (tmp_path / "run-account").mkdir()

    try:
        runner._clean_environment({}, tmp_path / "run-account", "codex", "account:codex")
    except ValueError as error:
        assert "未登录" in str(error)
    else:
        raise AssertionError("missing auth.json must fail before launching the harness")
