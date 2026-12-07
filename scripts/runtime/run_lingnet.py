"""Run CodeYun's native LingNet workspace independently of the web host."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit

_REPOSITORY = Path(__file__).resolve().parents[2]
for source in (_REPOSITORY, _REPOSITORY.parent / "xlproject" / "src"):
    sys.path.insert(0, str(source))
import xlproject.loadenv  # noqa: F401
from filelock import FileLock

from backend.core.ai.providers.opencode_usage import read_opencode_go_key
from backend.core.runtime.lingnet_peer_auth import shared_peer_verifier
from backend.core.runtime.lingnet_quota import shared_codex_quota
from backend.core.runtime.lingnet_trigger_feed import shared_trigger_observations
from backend.core.runtime.lingnet_supplier_feed import shared_legacy_suppliers
from backend.core.runtime.lingnet_service import MOUNT, ORIGIN, PRODUCTION_BINDING
from backend.core.services.launcher import apply_background_node_env, node_script_command, run_quiet
from backend.core.settings import ROOT_DIR, get_settings


# Only a successfully drained child uses this exit code to request replacement.
MANAGED_RESTART_EXIT = 86


def supervise_workspace(command, *, cwd, env, output):
    while True:
        result = run_quiet(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=output, stderr=output)
        if result.returncode != MANAGED_RESTART_EXIT:
            return result.returncode


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    raise SystemExit(launch_workspace())


def launch_workspace() -> int:
    root = get_settings().data_dir
    data = root / 'lingnet'
    repository = Path(ROOT_DIR).parent / "lingnet-native"
    values = json.loads((data / "runtime.json").read_text(encoding="utf-8"))
    if not isinstance(values, dict) or any(
        not key.startswith("LINGNET_") or not isinstance(value, str) for key, value in values.items()
    ):
        raise ValueError("灵网运行配置无效")
    settings = {key: value for key, value in os.environ.items() if not key.startswith("LINGNET_")}
    settings.update(values)
    for stale in ('LINGNET_WEB_DIST', 'LINGNET_LEGACY_FOLDER_DEFAULTS', 'LINGNET_HOST_PEER_VERIFY_URL',
                  'LINGNET_HOST_PEER_VERIFY_TOKEN', 'LINGNET_DESKTOP_REVEAL_COMMAND',
                  'LINGNET_PEER_NOTIFY_COMMAND', 'LINGNET_PEER_ROSTER_SEED', 'LINGNET_PEER_SPLIT_TRANSPORT'):
        settings.pop(stale, None)
    settings.update(
        LINGNET_NATIVE="1",
        LINGNET_MANAGED_RESTART="1",
        LINGNET_PORT=str(urlsplit(ORIGIN).port),
        LINGNET_MOUNT_PATH=MOUNT,
        LINGNET_HOST_ORIGIN=PRODUCTION_BINDING['origin'],
        LINGNET_HOST_VERIFY_URL=PRODUCTION_BINDING['verifier'],
    )
    for name in ("DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL"):
        if settings.get(name):
            settings.setdefault(f"LINGNET_DSH_ENV_{name}", settings[name])
    claude_provider = settings.get("LINGNET_HOST_CLAUDE_PROVIDER", "opencode").strip() or "opencode"
    if claude_provider == "deepseek":
        if not settings.get("DEEPSEEK_API_KEY"):
            raise ValueError("Claude Code 的 DeepSeek 供应缺少授权")
        settings.update(
            LINGNET_CLAUDE_ENV_ANTHROPIC_BASE_URL="https://api.deepseek.com/anthropic",
            LINGNET_CLAUDE_ENV_ANTHROPIC_API_KEY=settings["DEEPSEEK_API_KEY"],
            LINGNET_CLAUDE_ENV_ANTHROPIC_AUTH_TOKEN="",
        )
    elif claude_provider in {"opencode", "opencode-go"}:
        key = read_opencode_go_key()
        if not key:
            raise ValueError("Claude Code / DSH 的 OpenCode Go 供应缺少授权")
        aliases = {"deepseek-flash": "deepseek-v4.1-flash", "deepseek-v4-flash": "deepseek-v4.1-flash"}

        def opencode_models(value: str, default: str) -> str:
            items = [aliases.get(item.strip(), item.strip()) for item in str(value or "").split(",") if item.strip()]
            return ",".join(dict.fromkeys(items)) or default

        settings["LINGNET_CLAUDE_MODEL"] = opencode_models(
            settings.get("LINGNET_CLAUDE_MODEL", ""), "deepseek-v4.1-flash")
        settings["LINGNET_CLAUDE_MODELS"] = opencode_models(
            settings.get("LINGNET_CLAUDE_MODELS", ""), "deepseek-v4.1-flash,deepseek-v4-pro")
        settings["LINGNET_DSH_MODEL"] = opencode_models(
            settings.get("LINGNET_DSH_MODEL", ""), "deepseek-v4.1-flash")
        settings["LINGNET_DSH_MODELS"] = opencode_models(
            settings.get("LINGNET_DSH_MODELS", ""), "deepseek-v4.1-flash,deepseek-v4-pro")
        settings.update(
            LINGNET_HOST_CLAUDE_PROVIDER="opencode",
            LINGNET_CLAUDE_ENV_ANTHROPIC_BASE_URL="https://opencode.ai/inference/go/anthropic",
            LINGNET_CLAUDE_ENV_ANTHROPIC_API_KEY=key,
            LINGNET_CLAUDE_ENV_ANTHROPIC_AUTH_TOKEN="",
            LINGNET_DSH_ENV_DEEPSEEK_API_KEY=key,
            LINGNET_DSH_ENV_DEEPSEEK_BASE_URL="https://opencode.ai/inference/go/openai/v1",
        )
    else:
        raise ValueError("未知的 Claude Code 供应")
    for harness in ("CODEX", "CLAUDE", "DSH"):
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"):
            if settings.get(name):
                settings.setdefault(f"LINGNET_{harness}_ENV_{name}", settings[name])
    if any(settings.get(key) for key in ("LINGNET_LEGACY_URL", "LINGNET_IN_MEMORY", "LINGNET_RECOVERY",
                                        "LINGNET_LEGACY_WRITE_REHEARSAL")):
        raise ValueError("生产灵网需要原生工作区")

    apply_background_node_env(settings, root_dir=ROOT_DIR)
    log = root / 'logs' / 'lingnet.log'
    log.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(data / 'service.lock'), timeout=0), log.open('ab') as output:
        from backend.plugins.modules.lingnet import maintenance_observation, verify_peer_token

        claude_dir = Path.home() / '.claude'
        workspace = data / 'workspace'
        previous_workdir = data / 'work'
        default_workdir = previous_workdir
        if settings.get('LINGNET_NODE_ID'):
            settings['LINGNET_DESKTOP_REVEAL_COMMAND'] = json.dumps(
                [sys.executable, str(_REPOSITORY / 'scripts' / 'runtime' / 'lingnet_reveal.py')])
            if sys.platform == 'darwin':
                settings['LINGNET_PEER_NOTIFY_COMMAND'] = json.dumps(
                    [sys.executable, str(_REPOSITORY / 'scripts' / 'runtime' / 'lingnet_notify.py')])
        settings.setdefault('LINGNET_TERMINAL_CLAUDE_HOME', str(claude_dir))
        if not settings.get('LINGNET_WORKDIR'):
            settings['LINGNET_WORKDIR'] = str(default_workdir)
        # Sessions started with the earlier fallback still resolve their pinned directory.
        if Path(settings['LINGNET_WORKDIR']) != previous_workdir and previous_workdir.is_dir():
            workdirs = json.loads(settings.get('LINGNET_WORKDIRS', '[]'))
            if not isinstance(workdirs, list):
                raise ValueError('灵网可选工作目录配置无效')
            if str(previous_workdir) not in workdirs:
                settings['LINGNET_WORKDIRS'] = json.dumps([*workdirs, str(previous_workdir)])
        settings['LINGNET_LEGACY_AUTOMATIC_SESSIONS'] = '1'
        settings['LINGNET_DATA_DIR'] = str(workspace)
        settings['LINGNET_LEGACY_HOSTED_TAKEOVER'] = '0'
        settings['LINGNET_LEGACY_TERMINAL_HANDOFF'] = '0'
        settings['LINGNET_SHARED_AGENT_HOME'] = str(Path.home())
        with shared_legacy_suppliers(settings) as suppliers:
            settings.update(suppliers)
            with shared_codex_quota(settings, Path.home() / ".codex") as quota, \
                    shared_trigger_observations(maintenance_observation) as observers, \
                    shared_peer_verifier(verify_peer_token) as device_auth:
                settings.update(quota)
                settings.update(observers)
                settings.update(device_auth)
                return supervise_workspace(node_script_command(repository / 'server' / 'main.ts'), cwd=repository,
                                           env=settings, output=output)


if __name__ == "__main__":
    main()
