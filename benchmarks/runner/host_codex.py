"""Host-isolated Codex CLI run for the CodeYun Bench fallback path.

Uses the local OpenCode Go Responses proxy, an empty CODEX_HOME and the run
directory as the workspace root.  The model axis still comes from
``benchmarks/config/model``; only the harness implementation differs from
``host_claude.py``.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from host_claude import DEFAULT_PDF, TASK, model_config, prepare

PROXY_BASE = "http://127.0.0.1:8787/v1"
CODEX_MODEL_ALIASES = {
    "deepseek-flash": "deepseek-v4.1-flash",
    "deepseek-v4-pro": "deepseek-v4.1-flash",
}


def write_config(run_dir: Path, model: dict, sandbox: str) -> Path:
    codex_home = run_dir / ".codex"
    codex_home.mkdir()
    codex_model = CODEX_MODEL_ALIASES.get(str(model.get("model")), str(model.get("model")))
    (codex_home / "config.toml").write_text(
        f'model = "{codex_model}"\n'
        'model_provider = "opencode-go"\n'
        'approval_policy = "never"\n'
        f'sandbox_mode = "{sandbox}"\n\n'
        '[model_providers.opencode-go]\n'
        'name = "OpenCode Go"\n'
        f'base_url = "{PROXY_BASE}"\n'
        'wire_api = "responses"\n'
        'experimental_bearer_token = "opencode-proxy"\n',
        encoding="utf-8",
    )
    return codex_home


def write_runner(run_dir: Path, codex_model: str, sandbox: str) -> Path:
    script = f"""$ErrorActionPreference = 'Continue'
$PSNativeCommandUseErrorActionPreference = $false
[Console]::OutputEncoding = [Text.UTF8Encoding]::new()
$OutputEncoding = [Text.UTF8Encoding]::new()
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$env:CODEX_HOME = Join-Path $root '.codex'
$env:HOME = Join-Path $root '.home'
$env:USERPROFILE = $env:HOME
$env:TEMP = Join-Path $root '.tmp'
$env:TMP = $env:TEMP
Set-Location $root
$prompt = Get-Content -Raw -Encoding UTF8 (Join-Path $root 'prompt.md')
$start = Get-Date
Set-Content -Path (Join-Path $root 'logs/started.txt') -Value $start.ToString('o') -Encoding utf8
$code = 1
try {{
  codex exec --sandbox {sandbox} --skip-git-repo-check --json --model {codex_model} $prompt 2>&1 |
    ForEach-Object {{ Add-Content -Path (Join-Path $root 'logs/agent.jsonl') -Value $_ -Encoding utf8 }}
  $code = $LASTEXITCODE
}} catch {{
  Add-Content -Path (Join-Path $root 'logs/error.txt') -Value $_.Exception.Message -Encoding utf8
}} finally {{
  $end = Get-Date
  Set-Content -Path (Join-Path $root 'logs/finished.txt') -Value (($end.ToString('o')) + "`nexit=$code`ndurationMs=" + [int](($end - $start).TotalMilliseconds)) -Encoding utf8
}}
"""
    path = run_dir / "run.ps1"
    path.write_text(script, encoding="utf-8-sig")
    return path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="opencode-go-deepseek-flash")
    parser.add_argument("--run-id")
    parser.add_argument("--task", default=str(TASK))
    parser.add_argument("--work-root", default=str(Path(os.environ["TEMP"]) / "codeyun" / "bench"))
    parser.add_argument("--pdf", default=str(DEFAULT_PDF))
    parser.add_argument("--sandbox", default="workspace-write",
                        choices=["read-only", "workspace-write", "danger-full-access"])
    args = parser.parse_args()

    model = model_config(args.model)
    run_id = args.run_id or f"codex-cli__{args.model}__{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    run_dir = prepare(Path(args.task), model, run_id, Path(args.work_root), Path(args.pdf))
    codex_home = write_config(run_dir, model, args.sandbox)
    codex_model = CODEX_MODEL_ALIASES.get(str(model.get("model")), str(model.get("model")))
    runner = write_runner(run_dir, codex_model, args.sandbox)
    meta_path = run_dir / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta.update(harnessId="codex-cli", harnessVersion="0.166",
                isolation=f"host-fallback: clean CODEX_HOME + isolated workspace + {args.sandbox}")
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    process = subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(runner)],
                               creationflags=flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    (run_dir / "pid.txt").write_text(str(process.pid), encoding="utf-8")
    print(json.dumps({"run": str(run_dir), "model": codex_model, "codexHome": str(codex_home),
                      "pid": process.pid}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
