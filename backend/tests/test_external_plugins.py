from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI

from backend.core import settings as settings_module
from backend.core.access import feature_access
from backend.core.plugins import external


class FakeSettings:
    def __init__(self, home: Path) -> None:
        self.home_dir = home
        self.config_dir = home / "config"
        self.data_dir = home / "data"
        self.is_test = True

    def plugin_data_dir(self, plugin_id: str) -> Path:
        return self.data_dir / "plugins" / plugin_id

    def plugin_home_dir(self) -> Path:
        return self.home_dir

    @property
    def plugin_config_root(self) -> Path:
        return self.config_dir / "plugins"


def _manifest(tmp_path: Path) -> Path:
    path = tmp_path / "external.json"
    path.write_text(json.dumps({"plugins": [
        {
            "id": "user-auth",
            "title": "用户认证",
            "api_prefixes": ["/api/user-auth"],
            "navigation": {"parent_key": "admin-tools", "sort_order": 20},
        },
        {
            "id": "passwords",
            "title": "密码数据",
            "api_prefixes": ["/api/vault"],
            "depends_on": ["user-auth"],
            "navigation": {"parent_key": "tools", "sort_order": 30},
        },
    ]}, ensure_ascii=False), encoding="utf-8")
    return path


def test_manifest_navigation_and_longest_api_prefix_routing(monkeypatch, tmp_path):
    manifest = _manifest(tmp_path)
    monkeypatch.setenv("CODEYUN_EXTERNAL_PLUGINS", str(manifest))
    settings = FakeSettings(tmp_path / "home")
    manager = external.ExternalPluginManager(FastAPI(), settings)
    manager._ensure_processes()

    auth = manager.find_api_plugin("/api/user-auth/session")
    vault = manager.find_api_plugin("/api/vault/accounts")
    assert auth and auth[0].spec.id == "user-auth"
    assert vault and vault[0].spec.id == "passwords"
    assert manager.find_api_plugin("/api/vault-extra") is None

    nodes = external.external_navigation_nodes(settings)
    assert [(node["key"], node["parent_key"], node["sort_order"]) for node in nodes] == [
        ("external-plugin.user-auth", "admin-tools", 20),
        ("external-plugin.passwords", "tools", 30),
    ]
    assert all(node["route_paths"][0].startswith("/external-plugins/") for node in nodes)


def test_environment_uses_shared_home_and_dependency_url(monkeypatch, tmp_path):
    monkeypatch.setenv("LINGNET_SECRET", "must-not-leak")
    settings = FakeSettings(tmp_path / "home")
    spec = external.ExternalPluginSpec(
        id="passwords",
        title="密码数据",
        env={"CODEYUN_USER_AUTH_URL": "$PLUGIN_URL:user-auth", "EXTRA": "$DATA_DIR"},
    )
    data_dir = settings.plugin_data_dir(spec.id)
    env = external.build_environment(spec, settings, data_dir, {"user-auth": "http://127.0.0.1:4321"})

    assert env["CODEYUN_HOME"] == str(settings.home_dir)
    assert env["CODEYUN_PLUGIN_DATA_DIR"] == str(data_dir)
    assert env["CODEYUN_USER_AUTH_URL"] == "http://127.0.0.1:4321"
    assert env["EXTRA"] == str(data_dir)
    assert "LINGNET_SECRET" not in env


def test_missing_plugin_wait_does_not_block(tmp_path):
    settings = FakeSettings(tmp_path / "home")
    spec = external.ExternalPluginSpec(id="missing", title="缺失", path=str(tmp_path / "absent"))
    process = external.ExternalPluginProcess(spec, settings)
    process.start({})
    started = time.monotonic()
    assert process.wait_ready(timeout=5) is None
    assert time.monotonic() - started < 0.5
    assert process.status == "missing"


def test_resolve_entry_prefers_compiled_server_over_typescript(tmp_path):
    source = tmp_path / "src" / "node" / "server.ts"
    compiled = tmp_path / "dist-server" / "src" / "node" / "server.js"
    source.parent.mkdir(parents=True)
    compiled.parent.mkdir(parents=True)
    source.write_text("", encoding="utf-8")
    compiled.write_text("", encoding="utf-8")
    assert external.resolve_entry(tmp_path, "src/node/server.ts") == compiled.resolve()


def test_output_reader_keeps_draining_after_ready():
    settings = SimpleNamespace(home_dir=None, data_dir=Path("."), plugin_data_dir=lambda _id: Path("."))
    spec = external.ExternalPluginSpec(id="sample", title="示例")
    process = external.ExternalPluginProcess(spec, settings)

    class Stream:
        def __init__(self) -> None:
            self.lines = iter([
                "listening http://127.0.0.1:4321\n",
                "log line 1\n",
                "log line 2\n",
            ])

        def __iter__(self):
            return self

        def __next__(self):
            return next(self.lines)

    class FakeProcess:
        stdout = Stream()

        def poll(self):
            return None

    process._read_output(FakeProcess())
    assert process.status == "ready"
    assert process.url == "http://127.0.0.1:4321"
    assert next(FakeProcess.stdout.lines, None) is None


def test_host_registers_routes_without_autostart_in_tests(monkeypatch, tmp_path):
    manifest = _manifest(tmp_path)
    monkeypatch.setenv("CODEYUN_EXTERNAL_PLUGINS", str(manifest))
    app = FastAPI()
    manager = external.register_external_plugin_host(app, FakeSettings(tmp_path / "home"))
    paths = {getattr(route, "path", "") for route in app.routes}
    assert "/api/plugins/catalog" in paths
    assert "/external-plugins/{plugin_id}/{path:path}" in paths
    manager.ensure_started()
    assert all(process.status == "stopped" for process in manager.processes.values())


def test_feature_access_registry_includes_external_plugin_navigation(monkeypatch, tmp_path):
    manifest = _manifest(tmp_path)
    monkeypatch.setenv("CODEYUN_LOAD_DOTENV", "0")
    monkeypatch.setenv("CODEYUN_EXTERNAL_PLUGINS", str(manifest))
    monkeypatch.setenv("CODEYUN_HOME", str(tmp_path / "home"))
    settings_module.get_settings.cache_clear()
    feature_access.clear_feature_access_registry_cache()
    try:
        nodes = {node["key"]: node for node in feature_access._read_feature_access_registry_payload()["nodes"]}
        assert nodes["external-plugin.user-auth"]["parent_key"] == "admin-tools"
        assert nodes["external-plugin.passwords"]["menu_paths"] == ["/external-plugins/passwords"]
    finally:
        settings_module.get_settings.cache_clear()
        feature_access.clear_feature_access_registry_cache()
