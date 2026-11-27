"""Run CodeYun's native LingNet2 workspace independently of the web host."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "xlproject" / "src"))
import xlproject.loadenv  # noqa: F401
from filelock import FileLock

from backend.core.runtime.lingnet2_quota import shared_codex_quota
from backend.core.runtime.lingnet_cutover import hold_marker
from backend.core.services.launcher import apply_background_node_env, node_script_command, run_quiet
from backend.core.settings import ROOT_DIR, get_settings


def main() -> None:
    data = get_settings().data_dir / "lingnet2"
    repository = Path(ROOT_DIR).parent / "lingnet2"
    values = json.loads((data / "runtime.json").read_text(encoding="utf-8"))
    if not isinstance(values, dict) or any(
        not key.startswith("LINGNET2_") or not isinstance(value, str) for key, value in values.items()
    ):
        raise ValueError("灵网二代运行配置无效")
    settings = {key: value for key, value in os.environ.items() if not key.startswith("LINGNET2_")}
    settings.update(values)
    settings.update(
        LINGNET2_NATIVE="1",
        LINGNET2_MIGRATION_HOLD_FILE=str(hold_marker('native', data.parent)),
        LINGNET2_DATA_DIR=str(data / "workspace"),
        LINGNET2_PORT="8793",
        LINGNET2_MOUNT_PATH="/api/lingnet2",
        LINGNET2_HOST_ORIGIN="https://code4101.com",
        LINGNET2_HOST_VERIFY_URL="http://127.0.0.1:8000/api/lingnet-host/production-identity",
        LINGNET2_WORKDIR=str(data / "work"),
    )
    for prefix, name in (("DSH", "DEEPSEEK_API_KEY"), ("DSH", "DEEPSEEK_BASE_URL")):
        if settings.get(name):
            settings.setdefault(f"LINGNET2_{prefix}_ENV_{name}", settings[name])
    if settings.get("LINGNET2_HOST_CLAUDE_PROVIDER") == "deepseek":
        if not settings.get("DEEPSEEK_API_KEY"):
            raise ValueError("Claude Code 的 DeepSeek 供应缺少授权")
        settings.update(
            LINGNET2_CLAUDE_ENV_ANTHROPIC_BASE_URL="https://api.deepseek.com/anthropic",
            LINGNET2_CLAUDE_ENV_ANTHROPIC_API_KEY=settings["DEEPSEEK_API_KEY"],
            LINGNET2_CLAUDE_ENV_ANTHROPIC_AUTH_TOKEN="",
        )
    for harness in ("CODEX", "CLAUDE", "DSH"):
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"):
            if settings.get(name):
                settings.setdefault(f"LINGNET2_{harness}_ENV_{name}", settings[name])
    if any(settings.get(key) for key in ("LINGNET2_LEGACY_URL", "LINGNET2_IN_MEMORY", "LINGNET2_RECOVERY",
                                        "LINGNET2_LEGACY_WRITE_REHEARSAL")):
        raise ValueError("生产灵网二代需要原生工作区")

    apply_background_node_env(settings, root_dir=ROOT_DIR)
    log = get_settings().data_dir / "logs" / "lingnet2.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(data / "service.lock"), timeout=0), log.open("ab") as output:
        with shared_codex_quota(settings, Path.home() / ".codex") as quota:
            settings.update(quota)
            result = run_quiet(node_script_command(repository / "server" / "main.ts"), cwd=repository, env=settings,
                               stdin=subprocess.DEVNULL, stdout=output, stderr=output)
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
