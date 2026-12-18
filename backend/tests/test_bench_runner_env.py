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


def test_clean_environment_inherits_os_proxy_when_missing(tmp_path, monkeypatch) -> None:
    import urllib.request

    from backend.standard.bench import runner

    monkeypatch.setattr(urllib.request, "getproxies",
                        lambda: {"http": "http://127.0.0.1:7897", "https": "http://127.0.0.1:7897"})
    run_dir = tmp_path / "run-proxy"
    run_dir.mkdir()

    env = runner._clean_environment({"PATH": "x"}, run_dir, "claude-code", "custom-origincoder")
    assert env["HTTPS_PROXY"] == "http://127.0.0.1:7897"
    assert env["HTTP_PROXY"] == "http://127.0.0.1:7897"


def test_clean_environment_keeps_explicit_proxy(tmp_path, monkeypatch) -> None:
    import urllib.request

    from backend.standard.bench import runner

    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": "http://127.0.0.1:7897"})
    run_dir = tmp_path / "run-explicit-proxy"
    run_dir.mkdir()

    env = runner._clean_environment({"HTTPS_PROXY": "http://other:1"}, run_dir,
                                    "claude-code", "custom-origincoder")
    assert env["HTTPS_PROXY"] == "http://other:1"
    assert "HTTP_PROXY" not in env


def test_clean_environment_raises_claude_stream_timeouts(tmp_path, monkeypatch) -> None:
    import urllib.request

    from backend.standard.bench import runner

    monkeypatch.setattr(urllib.request, "getproxies", lambda: {})
    run_dir = tmp_path / "run-timeouts"
    run_dir.mkdir()

    env = runner._clean_environment({"PATH": "x"}, run_dir, "claude-code", "custom-origincoder")
    assert env["CLAUDE_STREAM_IDLE_TIMEOUT_MS"] == "1800000"
    assert env["API_TIMEOUT_MS"] == "1800000"

    custom = runner._clean_environment(
        {"CLAUDE_STREAM_IDLE_TIMEOUT_MS": "600000", "API_TIMEOUT_MS": "900000"},
        run_dir, "claude-code", "custom-origincoder",
    )
    assert custom["CLAUDE_STREAM_IDLE_TIMEOUT_MS"] == "600000"
    assert custom["API_TIMEOUT_MS"] == "900000"
