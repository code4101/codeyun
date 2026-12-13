"""Bench runner isolation tests."""
from __future__ import annotations

from pathlib import Path


def test_official_codex_account_keeps_native_home(tmp_path, monkeypatch) -> None:
    from backend.standard.bench import runner

    native = tmp_path / "native-codex"
    native.mkdir()
    (native / "auth.json").write_text("{}", encoding="utf-8")
    (native / "models_cache.json").write_text('{"models": []}', encoding="utf-8")
    (native / "config.toml").write_text(
        'model = "x"\n\n[model_providers.combo]\nname = "x"\n', encoding="utf-8")
    monkeypatch.setenv("CODEX_HOME", str(native))
    (tmp_path / "run-account").mkdir()
    (tmp_path / "run-supplier").mkdir()

    account = runner._clean_environment({}, tmp_path / "run-account", "codex", "account:codex")
    assert account["CODEX_HOME"] == str(native.resolve())

    supplier = runner._clean_environment({"CODEX_HOME": str(native)}, tmp_path / "run-supplier", "codex", "302ai")
    assert supplier["CODEX_HOME"] != str(native.resolve())
    assert supplier["CODEX_HOME"].endswith(".codex")
    target = Path(supplier["CODEX_HOME"])
    assert (target / "models_cache.json").is_file()
    assert (target / "models.json").is_file()
    config = (target / "config.toml").read_text(encoding="utf-8")
    assert "model_catalog_json" in config
    assert config.index("model_catalog_json") < config.index("[model_providers.combo]")
