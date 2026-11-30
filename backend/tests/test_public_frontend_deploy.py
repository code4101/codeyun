from __future__ import annotations

import os
import re
import socket
import threading
import time
from datetime import datetime

import pytest
from pathlib import Path

from backend.core.runtime import public_frontend_deploy
from backend.core.services import _subprocess as subprocess_utils


def test_release_ids_keep_timestamp_order_and_avoid_same_second_collisions(monkeypatch):
    values = iter(["000001", "000002"])
    monkeypatch.setattr(public_frontend_deploy.secrets, "token_hex", lambda _: next(values))

    now = datetime(2026, 11, 30, 9, 30, 15)
    first = public_frontend_deploy._new_release_id(now)
    second = public_frontend_deploy._new_release_id(now)

    assert re.fullmatch(r"20261130093015000000-[0-9a-f]{6}", first)
    assert first == "20261130093015000000-000001"
    assert second == "20261130093015000000-000002"
    assert first < second


def test_node_npm_command_avoids_npm_cmd_on_windows(monkeypatch, tmp_path):
    npm_dir = tmp_path / "node"
    npm_cli = npm_dir / "node_modules" / "npm" / "bin" / "npm-cli.js"
    npm_cli.parent.mkdir(parents=True)
    npm_cli.write_text("", encoding="utf-8")
    npm_cmd = npm_dir / "npm.cmd"
    npm_cmd.write_text("", encoding="utf-8")
    node = npm_dir / "node.exe"
    node.write_text("", encoding="utf-8")

    monkeypatch.setattr(subprocess_utils.os, "name", "nt")
    monkeypatch.setattr(
        subprocess_utils.shutil,
        "which",
        lambda name: str(node) if name == "node.exe" else str(npm_cmd) if name == "npm.cmd" else None,
    )

    command = subprocess_utils.node_npm_command("run", "build")

    assert command == [str(node), str(npm_cli), "run", "build"]
    assert all(Path(part).name.lower() != "npm.cmd" for part in command)


@pytest.mark.parametrize('node_options,expected', [
    ('', '--max-old-space-size=8192'),
    ('--trace-warnings', '--trace-warnings --max-old-space-size=8192'),
    ('--max-old-space-size=12288', '--max-old-space-size=12288'),
    ('--max_old_space_size=4096', '--max_old_space_size=4096'),
])
def test_build_frontend_runs_vite_directly_without_npm_script(monkeypatch, tmp_path, node_options, expected):
    monkeypatch.setenv('NODE_OPTIONS', node_options)
    frontend = tmp_path / "frontend"
    vite = frontend / "node_modules" / "vite" / "bin" / "vite.js"
    vite.parent.mkdir(parents=True)
    vite.write_text("", encoding="utf-8")
    log = tmp_path / "build.log"
    calls = []

    monkeypatch.setattr(public_frontend_deploy, "_frontend_dir", lambda: frontend)
    monkeypatch.setattr(public_frontend_deploy, "_log_path", lambda: log)
    monkeypatch.setattr(
        public_frontend_deploy,
        "node_script_command",
        lambda script, *args: ["node.exe", str(script), *args],
    )

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return public_frontend_deploy.subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(public_frontend_deploy, "run_quiet", fake_run)

    public_frontend_deploy._build_frontend(timeout_seconds=5)

    assert calls
    assert calls[0][0] == ["node.exe", str(vite), "build", "--manifest"]
    assert "npm" not in " ".join(calls[0][0]).lower()
    assert calls[0][1]["env"]["NODE_OPTIONS"].endswith(expected)


def test_ssh_config_reads_direct_interface_index(monkeypatch):
    monkeypatch.setenv("YUN_SERVER_HOST", "203.0.113.10")
    monkeypatch.setenv("YUN_USER_PASS_CHENKUNZE", "test-password")
    monkeypatch.setenv("YUN_SERVER_DIRECT_INTERFACE_INDEX", "8")
    monkeypatch.setattr(public_frontend_deploy, "_load_env_file", lambda: None)

    config = public_frontend_deploy._ssh_config()

    assert config["direct_interface_index"] == 8


def test_ssh_config_falls_back_to_xlproject_service_config(monkeypatch):
    for name in (
        "YUN_SERVER_HOST",
        "YUN_SERVER_PORT",
        "YUN_USER_CHENKUNZE",
        "YUN_SERVER_USER",
        "YUN_USER_PASS_CHENKUNZE",
        "YUN_SERVER_PASS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(public_frontend_deploy, "_load_env_file", lambda: None)
    monkeypatch.setattr(
        public_frontend_deploy,
        "_shared_ssh_password",
        lambda username: "shared-password" if username == "chenkunze" else None,
    )

    config = public_frontend_deploy._ssh_config()

    assert config["host"] == "code4101.com"
    assert config["port"] == 22
    assert config["username"] == "chenkunze"
    assert config["password"] == "shared-password"


def test_load_env_file_reads_shared_xlproject_env_before_codeyun_env(monkeypatch, tmp_path):
    root = tmp_path / "codeyun"
    shared_env = tmp_path / "xlproject" / ".env"
    shared_env.parent.mkdir(parents=True)
    shared_env.write_text("XL_SERVICES=[]\n", encoding="utf-8")
    root.mkdir()
    codeyun_env = root / ".env"
    codeyun_env.write_text("CODEYUN_TEST=1\n", encoding="utf-8")
    loaded = []

    monkeypatch.setattr(public_frontend_deploy, "ROOT_DIR", root)
    monkeypatch.setattr("dotenv.load_dotenv", lambda path: loaded.append(Path(path)))

    public_frontend_deploy._load_env_file()

    assert loaded == [shared_env, codeyun_env]


def test_open_direct_socket_pins_windows_interface(monkeypatch):
    calls = []

    class FakeSocket:
        def settimeout(self, value):
            calls.append(("timeout", value))

        def setsockopt(self, level, option, value):
            calls.append(("setsockopt", level, option, value))

        def connect(self, address):
            calls.append(("connect", address))

        def close(self):
            calls.append(("close",))

    fake_socket = FakeSocket()
    monkeypatch.setattr(public_frontend_deploy.os, "name", "nt")
    monkeypatch.setattr(
        public_frontend_deploy.socket,
        "getaddrinfo",
        lambda *args: [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("203.0.113.10", 22))],
    )
    monkeypatch.setattr(public_frontend_deploy.socket, "socket", lambda *args: fake_socket)

    result = public_frontend_deploy._open_direct_socket("yun.example", 22, 8)

    assert result is fake_socket
    assert ("setsockopt", socket.IPPROTO_IP, 31, socket.htonl(8)) in calls
    assert ("connect", ("203.0.113.10", 22)) in calls


@pytest.fixture
def lock_env(monkeypatch, tmp_path):
    monkeypatch.setattr(public_frontend_deploy, "_state_path", lambda: tmp_path / "public_frontend_deploy_state.json")
    monkeypatch.setattr(public_frontend_deploy, "_log_path", lambda: tmp_path / "deploy.log")
    monkeypatch.setattr(public_frontend_deploy, "LOCK_POLL_SECONDS", 0.01)
    return tmp_path


def test_explicit_rebuild_invalidates_dist_reuse_even_when_sources_are_unchanged(monkeypatch, lock_env, tmp_path):
    import json
    state = tmp_path / 'public_frontend_deploy_state.json'
    state.write_text(json.dumps({'built_source_fingerprint': 'built', 'deployed_fingerprint': 'live'}))
    def run(*, force=False):
        current = json.loads(state.read_text())
        assert force and 'built_source_fingerprint' not in current
        assert current['deployed_fingerprint'] == 'live'
        return {'status': 'rebuilt'}
    monkeypatch.setattr(public_frontend_deploy, '_run_public_frontend_deploy_check', run)
    assert public_frontend_deploy.run_public_frontend_deploy_check(rebuild=True) == {'status': 'rebuilt'}


def test_source_change_during_build_keeps_live_release_until_a_stable_rebuild(monkeypatch, lock_env):
    import json

    state = public_frontend_deploy._state_path()
    state.write_text(json.dumps({'built_source_fingerprint': 'live', 'deployed_fingerprint': 'live'}))
    dist = lock_env / 'dist'
    dist.mkdir()
    revision = 'candidate'
    built, uploads = [], []

    def fingerprint(**options):
        return {'fingerprint': revision, 'file_count': 1}

    def build():
        nonlocal revision
        built.append(revision)
        (dist / 'index.html').write_text(revision)
        revision = 'edited'

    def deploy(*args, **kwargs):
        uploads.append((dist / 'index.html').read_text())
        return '/test/release'

    monkeypatch.setattr(public_frontend_deploy, '_dist_dir', lambda: dist)
    monkeypatch.setattr(public_frontend_deploy, 'compute_frontend_fingerprint', fingerprint)
    monkeypatch.setattr(public_frontend_deploy, 'capture_frontend_compression', lambda *args: None)
    monkeypatch.setattr(public_frontend_deploy, 'precompress', lambda *args, **kwargs: 0)
    monkeypatch.setattr(public_frontend_deploy, '_build_frontend', build)
    monkeypatch.setattr(public_frontend_deploy, '_deploy_zip_to_yun', deploy)

    assert public_frontend_deploy.run_public_frontend_deploy_check()['status'] == 'deferred'
    saved = json.loads(state.read_text())
    assert saved['deployed_fingerprint'] == 'live' and 'built_source_fingerprint' not in saved
    assert uploads == []
    assert public_frontend_deploy.run_public_frontend_deploy_check()['status'] == 'deployed'
    assert built == ['candidate', 'edited'] and uploads == ['edited']


def test_deploy_runs_are_serialized_and_a_waiter_rechecks_without_force(monkeypatch, lock_env):
    calls, active, overlap = [], [0], []

    def fake_run(*, force=False):
        active[0] += 1
        overlap.append(active[0])
        calls.append(force)
        time.sleep(0.1)
        active[0] -= 1
        return {"status": "deployed" if force else "skipped"}

    monkeypatch.setattr(public_frontend_deploy, "_run_public_frontend_deploy_check", fake_run)
    first = threading.Thread(target=public_frontend_deploy.run_public_frontend_deploy_check, kwargs={"force": True})
    first.start()
    time.sleep(0.03)
    second = public_frontend_deploy.run_public_frontend_deploy_check(force=True)
    first.join()
    assert max(overlap) == 1, "two builds never share frontend/dist"
    assert calls == [True, False], "the waiting request decides on the fresh fingerprint"
    assert second["status"] == "skipped"
    assert not public_frontend_deploy._lock_path().exists()


def test_stale_lock_of_a_dead_process_is_cleared(monkeypatch, lock_env):
    lock = public_frontend_deploy._lock_path()
    lock.write_text('{"pid": 999999999, "token": "dead"}', encoding="utf-8")
    monkeypatch.setattr(public_frontend_deploy, "_run_public_frontend_deploy_check", lambda force=False: {"force": force})
    assert public_frontend_deploy.run_public_frontend_deploy_check(force=True) == {"force": True}
    assert not lock.exists()


def test_live_lock_times_out_with_a_clear_error(monkeypatch, lock_env):
    import os
    lock = public_frontend_deploy._lock_path()
    lock.write_text(f'{{"pid": {os.getpid()}, "token": "other"}}', encoding="utf-8")
    with pytest.raises(public_frontend_deploy.PublicFrontendDeployError, match="等待超时"):
        with public_frontend_deploy._deploy_lock(timeout_seconds=0.05):
            pass
    assert lock.exists(), "another owner's lock is never removed"


def test_frontend_fingerprint_tracks_contents_not_mtimes(monkeypatch, tmp_path):
    frontend = tmp_path / "frontend"
    source = frontend / "src" / "main.ts"
    source.parent.mkdir(parents=True)
    source.write_text("same bytes", encoding="utf-8")
    monkeypatch.setattr(public_frontend_deploy, "_frontend_dir", lambda: frontend)
    monkeypatch.setattr(public_frontend_deploy, "_iter_frontend_inputs", lambda: [source])

    first = public_frontend_deploy.compute_frontend_fingerprint()
    stamp = source.stat().st_mtime + 10
    os.utime(source, (stamp, stamp))
    touched = public_frontend_deploy.compute_frontend_fingerprint()
    assert touched["fingerprint"] == first["fingerprint"]

    source.write_text("changed bytes", encoding="utf-8")
    changed = public_frontend_deploy.compute_frontend_fingerprint()
    assert changed["fingerprint"] != first["fingerprint"]


def test_frontend_fingerprint_tracks_shared_lingnet_but_not_its_archive(monkeypatch, tmp_path):
    frontend = tmp_path / "frontend"
    lingnet = tmp_path / "lingnet-web"
    shared = lingnet / "SessionsPanel.vue"
    archive = lingnet / "standalone" / "conversation" / "FolderDirectoryDialog.vue"
    nested_shared = lingnet / "chat" / "standalone" / "shared.ts"
    for source in (shared, archive, nested_shared):
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text("before", encoding="utf-8")

    monkeypatch.setattr(public_frontend_deploy, "_frontend_dir", lambda: frontend)
    monkeypatch.setenv("CODEYUN_LINGNET_WEB", str(lingnet))
    first = public_frontend_deploy.compute_frontend_fingerprint(exclude_plugins=True, include_files=True)
    assert set(first["files"]) == {shared.as_posix(), nested_shared.as_posix()}

    archive.write_text("after", encoding="utf-8")
    archived = public_frontend_deploy.compute_frontend_fingerprint(exclude_plugins=True, include_files=True)
    assert archived == first

    shared.write_text("after", encoding="utf-8")
    changed = public_frontend_deploy.compute_frontend_fingerprint(exclude_plugins=True)
    assert changed["fingerprint"] != first["fingerprint"]
