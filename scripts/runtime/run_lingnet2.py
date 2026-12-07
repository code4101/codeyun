"""Run CodeYun's native LingNet2 workspace independently of the web host."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlsplit

_REPOSITORY = Path(__file__).resolve().parents[2]
for source in (_REPOSITORY, _REPOSITORY.parent / "xlproject" / "src"):
    sys.path.insert(0, str(source))
import xlproject.loadenv  # noqa: F401
from filelock import FileLock
import psutil

from backend.core.ai.providers.opencode_usage import read_opencode_go_key
from backend.core.runtime.lingnet2_peer_auth import shared_peer_verifier
from backend.core.runtime.lingnet2_quota import shared_codex_quota
from backend.core.runtime.lingnet2_trigger_feed import shared_trigger_observations
from backend.core.runtime.lingnet2_supplier_feed import shared_legacy_suppliers
from backend.core.runtime.lingnet2_service import CANDIDATE_ORIGIN, MOUNT, ORIGIN, PRODUCTION_BINDING
from backend.core.runtime.lingnet_cutover import (
    candidate_launch_settings, candidate_service_lock, candidate_workspace, hold_marker, live_node_transport_settings,
    read_takeover_selection, request_live_node_launcher_reload,
)
from backend.core.services.launcher import apply_background_node_env, node_script_command, run_quiet
from backend.core.settings import ROOT_DIR, get_settings


# Only a successfully drained child uses this exit code to request replacement.
MANAGED_RESTART_EXIT = 86


def supervise_workspace(command, *, cwd, env, output, before_restart):
    while True:
        result = run_quiet(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=output, stderr=output)
        if result.returncode != MANAGED_RESTART_EXIT:
            return result.returncode
        before_restart()


def orphaned_candidate() -> psutil.Process | None:
    """Find a Windows production listener whose Python supplier feed died with its parent."""
    if sys.platform != 'win32':
        return None
    origin = urlsplit(CANDIDATE_ORIGIN)
    listener = next((conn for conn in psutil.net_connections(kind='tcp4')
                     if conn.status == psutil.CONN_LISTEN and conn.laddr == (origin.hostname, origin.port)), None)
    if not listener or not listener.pid:
        return None
    try:
        child = psutil.Process(listener.pid)
        if child.name().lower() != 'node.exe' or child.parent() is not None:
            return None
        entry = Path(ROOT_DIR).parent / 'lingnet2' / 'server' / 'main.ts'
        return child if any(Path(arg) == entry for arg in child.cmdline()[1:]) else None
    except psutil.NoSuchProcess:
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', action='store_true', help='run the registered cutover candidate on its own loopback port')
    options = parser.parse_args()
    while True:
        result, relaunch = launch_workspace(explicit_candidate=options.candidate)
        if not relaunch:
            raise SystemExit(result)
        print('灵网二代进程正常退出，重新加载当前正式工作区', file=sys.stderr, flush=True)
        time.sleep(1)


def launch_workspace(*, explicit_candidate: bool) -> tuple[int, bool]:
    root = get_settings().data_dir
    selection = read_takeover_selection(root) if not explicit_candidate else None
    candidate = explicit_candidate or (selection or {}).get('state') == 'live'
    data = root / 'lingnet2'
    repository = Path(ROOT_DIR).parent / "lingnet2"
    values = json.loads((data / "runtime.json").read_text(encoding="utf-8"))
    if not isinstance(values, dict) or any(
        not key.startswith("LINGNET2_") or not isinstance(value, str) for key, value in values.items()
    ):
        raise ValueError("灵网二代运行配置无效")
    settings = {key: value for key, value in os.environ.items() if not key.startswith("LINGNET2_")}
    settings.update(values)
    settings.pop('LINGNET2_WEB_DIST', None)  # Only a verified candidate may override the built-in frontend.
    settings.pop('LINGNET2_LEGACY_FOLDER_DEFAULTS', None)
    settings.pop('LINGNET2_HOST_PEER_VERIFY_URL', None)
    settings.pop('LINGNET2_HOST_PEER_VERIFY_TOKEN', None)
    settings.pop('LINGNET2_DESKTOP_REVEAL_COMMAND', None)
    settings.pop('LINGNET2_PEER_NOTIFY_COMMAND', None)
    settings.pop('LINGNET2_PEER_ROSTER_SEED', None)
    settings.pop('LINGNET2_PEER_SPLIT_TRANSPORT', None)
    settings.update(
        LINGNET2_NATIVE="1",
        LINGNET2_MANAGED_RESTART="1",
        LINGNET2_MIGRATION_HOLD_FILE=str(hold_marker('candidate' if candidate else 'native', root)),
        LINGNET2_PORT=str(urlsplit(CANDIDATE_ORIGIN if candidate else ORIGIN).port),
        LINGNET2_MOUNT_PATH=MOUNT,
        LINGNET2_HOST_ORIGIN=PRODUCTION_BINDING['origin'],
        LINGNET2_HOST_VERIFY_URL=PRODUCTION_BINDING['verifier'],
    )
    for prefix, name in (("DSH", "DEEPSEEK_API_KEY"), ("DSH", "DEEPSEEK_BASE_URL")):
        if settings.get(name):
            settings.setdefault(f"LINGNET2_{prefix}_ENV_{name}", settings[name])
    claude_provider = settings.get("LINGNET2_HOST_CLAUDE_PROVIDER", "opencode").strip() or "opencode"
    if claude_provider == "deepseek":
        if not settings.get("DEEPSEEK_API_KEY"):
            raise ValueError("Claude Code 的 DeepSeek 供应缺少授权")
        settings.update(
            LINGNET2_CLAUDE_ENV_ANTHROPIC_BASE_URL="https://api.deepseek.com/anthropic",
            LINGNET2_CLAUDE_ENV_ANTHROPIC_API_KEY=settings["DEEPSEEK_API_KEY"],
            LINGNET2_CLAUDE_ENV_ANTHROPIC_AUTH_TOKEN="",
        )
    elif claude_provider in {"opencode", "opencode-go"}:
        key = read_opencode_go_key()
        if not key:
            raise ValueError("Claude Code / DSH 的 OpenCode Go 供应缺少授权")
        aliases = {"deepseek-flash": "deepseek-v4.1-flash", "deepseek-v4-flash": "deepseek-v4.1-flash"}

        def opencode_models(value: str, default: str) -> str:
            items = [aliases.get(item.strip(), item.strip()) for item in str(value or "").split(",") if item.strip()]
            return ",".join(dict.fromkeys(items)) or default

        settings["LINGNET2_CLAUDE_MODEL"] = opencode_models(
            settings.get("LINGNET2_CLAUDE_MODEL", ""), "deepseek-v4.1-flash")
        settings["LINGNET2_CLAUDE_MODELS"] = opencode_models(
            settings.get("LINGNET2_CLAUDE_MODELS", ""), "deepseek-v4.1-flash,deepseek-v4-pro")
        settings["LINGNET2_DSH_MODEL"] = opencode_models(
            settings.get("LINGNET2_DSH_MODEL", ""), "deepseek-v4.1-flash")
        settings["LINGNET2_DSH_MODELS"] = opencode_models(
            settings.get("LINGNET2_DSH_MODELS", ""), "deepseek-v4.1-flash,deepseek-v4-pro")
        settings.update(
            LINGNET2_HOST_CLAUDE_PROVIDER="opencode",
            LINGNET2_CLAUDE_ENV_ANTHROPIC_BASE_URL="https://opencode.ai/inference/go/anthropic",
            LINGNET2_CLAUDE_ENV_ANTHROPIC_API_KEY=key,
            LINGNET2_CLAUDE_ENV_ANTHROPIC_AUTH_TOKEN="",
            LINGNET2_DSH_ENV_DEEPSEEK_API_KEY=key,
            LINGNET2_DSH_ENV_DEEPSEEK_BASE_URL="https://opencode.ai/inference/go/openai/v1",
        )
    else:
        raise ValueError("未知的 Claude Code 供应")
    for harness in ("CODEX", "CLAUDE", "DSH"):
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"):
            if settings.get(name):
                settings.setdefault(f"LINGNET2_{harness}_ENV_{name}", settings[name])
    if any(settings.get(key) for key in ("LINGNET2_LEGACY_URL", "LINGNET2_IN_MEMORY", "LINGNET2_RECOVERY",
                                        "LINGNET2_LEGACY_WRITE_REHEARSAL")):
        raise ValueError("生产灵网二代需要原生工作区")

    apply_background_node_env(settings, root_dir=ROOT_DIR)
    log = root / 'logs' / ('lingnet2-candidate.log' if candidate else 'lingnet2.log')
    log.parent.mkdir(parents=True, exist_ok=True)
    lock = candidate_service_lock(root) if candidate else data / 'service.lock'
    # After the switch, the normal scheduled startup can take over when the publisher's child exits.
    wait_for_publisher = candidate and not explicit_candidate
    with FileLock(str(lock), timeout=-1 if wait_for_publisher else 0), log.open('ab') as output:
        from backend.plugins.modules.lingnet import CodeYunHost

        claude_dir = Path.home() / '.claude'
        host = CodeYunHost()
        verify_peer = None
        workspace = data / 'workspace'
        previous_workdir = data / 'work'
        default_workdir = previous_workdir
        if candidate:
            workspace, additions = candidate_launch_settings(root, settings)
            settings.update(additions)
            if settings.get('LINGNET2_HOST_TOOL_APPROVALS') == '1':
                settings.setdefault('LINGNET2_CLAUDE_APPROVALS', '1')
            settings.update(live_node_transport_settings(root))
            if not settings.get('LINGNET2_WORKDIR'):
                # 接管候选沿用旧节点的默认工作目录；文件属于待迁移数据，按原路径只读。
                try:
                    node = json.loads((root / 'lingnet' / 'node.json').read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    node = {}
                if isinstance(node, dict) and isinstance(node.get('cwd'), str) and node['cwd']:
                    default_workdir = Path(node['cwd']).expanduser()
            if 'LINGNET2_LEGACY_WEB_OWNER' not in settings:
                from backend.core.access.auth import create_local_owner_session

                try:
                    owner = create_local_owner_session(username='code4101', expires_minutes=1)
                except ValueError:
                    pass  # Hosts without the original CodeYun owner retain their configured runtime policy.
                else:
                    settings['LINGNET2_LEGACY_WEB_OWNER'] = str(owner['user_id'])
            if settings.get('LINGNET2_NODE_ID'):
                verify_peer = host.verify_peer_token
                settings['LINGNET2_DESKTOP_REVEAL_COMMAND'] = json.dumps(
                    [sys.executable, str(_REPOSITORY / 'scripts' / 'runtime' / 'lingnet2_reveal.py')])
                if sys.platform == 'darwin':
                    settings['LINGNET2_PEER_NOTIFY_COMMAND'] = json.dumps(
                        [sys.executable, str(_REPOSITORY / 'scripts' / 'runtime' / 'lingnet2_notify.py')])
            settings.setdefault('LINGNET2_TERMINAL_CLAUDE_HOME', str(claude_dir))
        if not settings.get('LINGNET2_WORKDIR'):
            settings['LINGNET2_WORKDIR'] = str(default_workdir)
        # Sessions started with the earlier fallback still resolve their pinned directory.
        if Path(settings['LINGNET2_WORKDIR']) != previous_workdir and previous_workdir.is_dir():
            workdirs = json.loads(settings.get('LINGNET2_WORKDIRS', '[]'))
            if not isinstance(workdirs, list):
                raise ValueError('灵网二代可选工作目录配置无效')
            if str(previous_workdir) not in workdirs:
                settings['LINGNET2_WORKDIRS'] = json.dumps([*workdirs, str(previous_workdir)])
        terminal_home = settings.get('LINGNET2_TERMINAL_CLAUDE_HOME')
        # Original addresses and feature-level access apply only to the same directory as LingNet 1.
        settings['LINGNET2_LEGACY_AUTOMATIC_SESSIONS'] = (
            '1' if candidate and terminal_home and Path(terminal_home).resolve() == claude_dir.resolve() else '0'
        )
        settings['LINGNET2_DATA_DIR'] = str(workspace)
        settings['LINGNET2_LEGACY_HOSTED_TAKEOVER'] = '1' if candidate else '0'
        settings['LINGNET2_LEGACY_TERMINAL_HANDOFF'] = '1' if candidate else '0'
        if candidate:
            settings['LINGNET2_ACL_REHEARSAL_ISSUER'] = PRODUCTION_BINDING['issuer']
            settings['LINGNET2_SHARED_AGENT_HOME'] = str(Path.home())

        def same_live_candidate(current: dict | None) -> bool:
            return bool(current and current['state'] == 'live' and candidate_workspace(root) == workspace)

        def verify_restart():
            current = read_takeover_selection(root)
            if candidate:
                if not same_live_candidate(current):
                    raise RuntimeError('接管入口已变化，不能按原工作区重启灵网二代')
            elif current and current['state'] in ('serving', 'live'):
                raise RuntimeError('接管入口已换到候选工作区，原二代进程退出')

        if wait_for_publisher:
            # The launch lock excludes a second supervisor. Let the orphan checkpoint
            # its work and release the database before spawning the replacement.
            orphan = orphaned_candidate()
            if orphan is not None:
                request_live_node_launcher_reload(expected_pid=orphan.pid)
                orphan.wait(timeout=15)
        with shared_legacy_suppliers(settings) as suppliers:
            settings.update(suppliers)
            with shared_codex_quota(settings, Path.home() / ".codex") as quota, \
                    shared_trigger_observations(host.maintenance_observation) as observers, \
                    shared_peer_verifier(verify_peer) as device_auth:
                settings.update(quota)
                settings.update(observers)
                settings.update(device_auth)
                result = supervise_workspace(node_script_command(repository / 'server' / 'main.ts'), cwd=repository,
                                             env=settings, output=output, before_restart=verify_restart)
        # A drained launcher reload also exits 0. The scheduled task stays responsible
        # for an unchanged live workspace and reloads the host settings before spawning again.
        relaunch = result == 0 and wait_for_publisher and same_live_candidate(read_takeover_selection(root))
    return result, relaunch


if __name__ == "__main__":
    main()
