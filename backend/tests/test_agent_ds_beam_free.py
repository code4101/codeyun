import types

import pytest

from backend.core.agents import cli, policy


def _config(model="beam-free"):
    config = policy.load_config()
    config["resources"]["ds"]["agent_primary"] = {"provider": "opencode-go", "model": model,
                                                  "base_url": "https://opencode.ai/zen/go/v1"}
    return config


def test_agent_routes_free_go_first_then_official():
    routes = policy.ds_agent_routes(_config())
    assert [(r["provider"], r["model"]) for r in routes] == [
        ("opencode-go", "beam-free"), ("deepseek-official", "deepseek-flash")]
    assert [r["provider"] for r in policy.ds_agent_routes(_config(), "deepseek-official")] == ["deepseek-official"]


def test_paid_go_model_rejected():
    with pytest.raises(ValueError):
        policy.ds_agent_routes(_config("deepseek-v4.1-flash"))


def test_direct_api_route_stays_official():
    assert policy.select_ds_route()[0]["provider"] == "deepseek-official"


@pytest.mark.parametrize("outcome,expected", [
    ({"ok": False, "status": "agent_error", "stderr": "RegionError: This model is not available in your country"}, True),
    ({"ok": False, "status": "cli_failed", "error": "429 Too Many Requests"}, True),
    ({"ok": False, "status": "timeout"}, True),
    ({"ok": False, "status": "missing_final_text"}, True),
    ({"ok": True, "status": "completed"}, False),
])
def test_should_fallback(outcome, expected):
    assert policy.should_fallback(outcome) is expected


def _args(tmp_path, session=""):
    prompt = tmp_path / "p.md"
    prompt.write_text("hi", encoding="utf-8")
    return types.SimpleNamespace(role="aux", session=session, session_provider="opencode-go" if session else "",
                                 directory=str(tmp_path), prompt_file=str(prompt), thinking=False, timeout=30,
                                 privacy=False, privacy_session="", allowed_tools=None, disallowed_tools=None)


def test_execute_falls_back_on_region_error(monkeypatch, tmp_path):
    calls = []

    def fake_run(driver, cli_args, env, directory, timeout, options):
        model = cli_args[cli_args.index("--model") + 1]
        calls.append(model)
        if model == "opencode-go/beam-free":
            return {"ok": False, "status": "agent_error", "error": "agent_error",
                    "stderr": "This model is not available in your country", "session_id": "", "text": ""}
        return {"ok": True, "status": "completed", "error": "", "session_id": "s1", "text": "done"}

    monkeypatch.setattr(cli, "bootstrap", lambda config: None)
    monkeypatch.setattr(cli, "_run_cli", fake_run)
    monkeypatch.setattr(cli, "read_official_ds_key", lambda: "k")
    out = cli.execute(_args(tmp_path), _config(), {"main": "codex", "aux": "ds"})
    assert calls == ["opencode-go/beam-free", "deepseek-official/deepseek-flash"]
    assert out["ok"] and out["provider"] == "deepseek-official"
    assert [a["status"] for a in out["attempts"]] == ["agent_error", "completed"]


def test_execute_success_on_free_go_does_not_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "bootstrap", lambda config: None)
    monkeypatch.setattr(cli, "_run_cli", lambda *a: {"ok": True, "status": "completed", "error": "",
                                                     "session_id": "g1", "text": "ok"})
    out = cli.execute(_args(tmp_path), _config(), {"main": "codex", "aux": "ds"})
    assert out["provider"] == "opencode-go" and out["model"] == "beam-free" and len(out["attempts"]) == 1


def test_go_route_inherits_system_proxy(monkeypatch):
    import urllib.request
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": "http://127.0.0.1:7897", "http": "http://127.0.0.1:7897"})
    env = cli.system_proxy_environment({"PATH": "x"})
    assert env["HTTPS_PROXY"] == "http://127.0.0.1:7897" and env["HTTP_PROXY"] == "http://127.0.0.1:7897"
    assert cli.system_proxy_environment({"HTTPS_PROXY": "http://other:1"})["HTTPS_PROXY"] == "http://other:1"


def test_execute_passes_proxy_only_to_go_route(monkeypatch, tmp_path):
    import urllib.request
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": "http://127.0.0.1:7897"})
    for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        monkeypatch.delenv(name, raising=False)
    seen = {}

    def fake_run(driver, cli_args, env, directory, timeout, options):
        seen[cli_args[cli_args.index("--model") + 1]] = env.get("HTTPS_PROXY")
        return {"ok": True, "status": "completed", "error": "", "session_id": "g", "text": "ok"}

    monkeypatch.setattr(cli, "bootstrap", lambda config: None)
    monkeypatch.setattr(cli, "_run_cli", fake_run)
    cli.execute(_args(tmp_path), _config(), {"main": "codex", "aux": "ds"})
    assert seen == {"opencode-go/beam-free": "http://127.0.0.1:7897"}


def test_opencode_permission_allows_only_material_dirs():
    import json as _json
    env = cli.opencode_permission_environment(
        {"OPENCODE_CONFIG_CONTENT": _json.dumps({"provider": {"x": {}}})}, [r"F:\CodeYun\materials"])
    inline = _json.loads(env["OPENCODE_CONFIG_CONTENT"])
    rules = inline["permission"]["external_directory"]
    assert list(rules)[0] == "*" and rules["*"] == "deny"  # last match wins: the catch-all deny goes first
    assert rules["F:\CodeYun\materials\*"] == "allow" and rules["F:/CodeYun/materials/*"] == "allow"
    assert rules["f:\codeyun\materials\*"] == "allow"
    assert inline["permission"]["edit"] == inline["permission"]["bash"] == "allow"
    assert inline["provider"] == {"x": {}}
    dirs = cli.opencode_external_dirs()
    assert r"F:\data\m2610skilldep" in dirs and dirs[-1].endswith("codeyun")


def test_every_opencode_route_gets_permission(monkeypatch):
    import json as _json
    seen = []
    monkeypatch.setattr(cli, "bootstrap", lambda config: None)
    monkeypatch.setattr(cli, "read_official_ds_key", lambda: "k")
    monkeypatch.setattr(cli, "_run_cli", lambda driver, a, env, d, t, o: seen.append(env) or {
        "ok": False, "status": "missing_final_text", "error": "missing_final_text"})
    args = types.SimpleNamespace(role=None, privacy=False, privacy_session="", session="", session_provider="",
                                 directory=".", prompt_file=__file__, thinking=False, timeout=5)
    cli.execute(args, _config(), {"main": "ds", "aux": None})
    assert seen and all("external_directory" in _json.loads(e["OPENCODE_CONFIG_CONTENT"])["permission"] for e in seen)
