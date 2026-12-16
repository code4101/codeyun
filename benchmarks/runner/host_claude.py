"""Host-isolated Claude Code run for environments where Docker is unavailable.

This is a fallback for the Harbor runner, not a replacement.  It creates a
fresh run directory outside the repository, copies task materials into it,
uses an empty HOME, disables skills/MCP discovery and confines Claude Code's
file tools to the run directory (``--restricted``).  The harness/model pair is
still read from ``benchmarks/config`` so the same run can move to Harbor later.

    uv run python benchmarks/runner/host_claude.py --model opencode-go-deepseek-v4-pro
    uv run python benchmarks/runner/host_claude.py --model claude-sonnet-5.5 --run-id sonnet55-01
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "benchmarks" / "config"
TASK = ROOT / "benchmarks" / "interface-patterns-reader" / "task"
DEFAULT_PDF = Path(
    r"C:\home\chenkunze\data\m2603codeyun\codepc_mf\pdf-documents\user_2"
    r"\4234852928ae49d2df87b328424e2fa4d5d6010ccd4a8627fdd4ef154a0b5995.pdf"
)
OPENCODE_AUTH = Path.home() / ".local" / "share" / "opencode" / "auth.json"
CLAUDE_SETTINGS = Path.home() / ".claude" / "settings.json"


def load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def model_config(model_id: str) -> dict:
    path = CONFIG / "model" / f"{model_id}.yaml"
    if not path.exists():
        raise SystemExit(f"模型未定义：{path}")
    return load_yaml(path)


def section_sample(section: dict, limit: int = 2) -> dict:
    patterns = []
    for pattern in section.get("patterns", []):
        if len(patterns) >= limit:
            break
        patterns.append({
            "id": pattern.get("id"),
            "no": pattern.get("no"),
            "title": pattern.get("title"),
            "content": (pattern.get("content") or [])[:2],
            "raw": (pattern.get("raw") or [])[:1],
        })
    return {
        "id": section.get("id"),
        "no": section.get("no"),
        "title": section.get("title"),
        "intro": (section.get("intro") or [])[:2],
        "introFigures": [figure for figure in section.get("introFigures", []) if figure.get("image")][:2],
        "patterns": patterns,
    }


def write_material_guide(materials: Path, book: dict) -> None:
    (materials / "book.js").write_text(
        "window.BOOK_DATA = " + json.dumps(book, ensure_ascii=False, separators=(",", ":")) + ";\n",
        encoding="utf-8",
    )
    sample = {"meta": book["meta"], "chapters": []}
    for chapter in book["chapters"]:
        sections = [section_sample(section) for section in chapter["sections"]
                    if section.get("patterns") or section.get("introFigures")]
        if sections:
            sample["chapters"].append({"id": chapter["id"], "title": chapter["title"],
                                       "sections": sections[:2]})
        if len(sample["chapters"]) >= 2:
            break
    (materials / "sample.json").write_text(
        json.dumps(sample, ensure_ascii=False, indent=1), encoding="utf-8")
    for chapter in book["chapters"]:
        for section in chapter["sections"]:
            if section.get("no") == "5.4":
                pattern = next((item for item in section["patterns"] if item.get("content")),
                               section["patterns"][0] if section["patterns"] else {})
                (materials / "sample-5.4.json").write_text(json.dumps(
                    {"meta": book["meta"], "chapter": chapter["title"],
                     "section": section, "pattern": pattern},
                    ensure_ascii=False, indent=1), encoding="utf-8")
                break
    (materials / "schema.md").write_text(
        "# 素材结构\n\n"
        "`materials/book.js` 加载后赋值 `window.BOOK_DATA`，内容与 `materials/book.json` 相同。"
        "`materials/sample.json` 是两章的缩小样本，`materials/sample-5.4.json` 是带插图的 5.4 节样本。"
        "不要在页面里内联整本 `book.json`。\n\n"
        "```\n"
        "BOOK_DATA\n"
        "  meta: {title, subtitle, edition, author, translator, chapterCount, sectionCount, patternCount}\n"
        "  chapters[]: {id, title, sections[]}\n"
        "    sections[]: {id, no, title, intro: string[], introFigures: Figure[], patterns[]}\n"
        "      patterns[]: {id, no, title, content: Block[], raw: string[], rawFigures?: Figure[]}\n"
        "        Block: {label: string, paras: string[], figures: Figure[]}\n"
        "        Figure: {caption: string, image: string|null, confidence: high|medium|missing}\n"
        "  appendices[]: {id, title, parts[]} 或 {id, title, paras: string[]}\n"
        "    parts[]: {id, title, paras: string[], figures?: Figure[]}\n"
        "```\n\n"
        "- `content` 的五个 Block：它是什么 / 什么时候使用 / 为什么使用 / 如何使用 / 示例；短篇用 `raw`。\n"
        "- 短篇的插图在 `rawFigures`；结构化模式的首段插图在 `introFigures`。\n"
        "- `image` 相对 `materials/`，例如 `figures/5.4/fig-5-1.webp`；`null` 表示图未裁出，只保留图注。\n"
        "- 不展示原书页码或印刷目录；素材中的页眉页脚断句可按上下文清理，但不要编造。\n"
        "- 推荐 `<script src=\"../materials/book.js\"></script>`，从 `window.BOOK_DATA` 渲染；图片用 `../materials/figures/...`。\n",
        encoding="utf-8",
    )


def prepare(task: Path, model: dict, run_id: str, work_root: Path, pdf: Path) -> Path:
    meta = load_yaml(task / "task.yaml")
    run_dir = work_root / run_id
    if run_dir.exists():
        raise SystemExit(f"run 目录已存在：{run_dir}")
    (run_dir / "output").mkdir(parents=True)
    (run_dir / "logs").mkdir()
    (run_dir / ".home").mkdir()
    (run_dir / ".tmp").mkdir()
    materials = (task / meta.get("materials", "../materials")).resolve()
    shutil.copytree(materials, run_dir / "materials")
    book = json.loads((run_dir / "materials" / "book.json").read_text(encoding="utf-8"))
    write_material_guide(run_dir / "materials", book)
    readme = materials.parent / "README.md"
    if readme.exists():
        shutil.copyfile(readme, run_dir / "materials" / "README.md")
    (run_dir / "source").mkdir()
    if pdf.exists():
        try:
            os.link(pdf, run_dir / "source" / "book.pdf")
        except OSError:
            shutil.copyfile(pdf, run_dir / "source" / "book.pdf")
    instruction = (task / "instruction.md").read_text(encoding="utf-8").strip()
    prompt = (
        "你当前的工作目录是任务根目录。素材在 `materials/`，产物写入 `output/`，"
        "入口为 `output/index.html`。\n\n" + instruction + "\n"
    )
    (run_dir / "prompt.md").write_text(prompt, encoding="utf-8")
    record = {
        "id": run_id,
        "taskId": meta.get("id"),
        "harnessId": "claude-code",
        "harnessVersion": "2.1",
        "modelId": model["id"],
        "provider": model.get("provider"),
        "model": model.get("model"),
        "isolation": "host-fallback: clean HOME, temp workdir, --restricted, no skills/MCP",
        "startedAt": datetime.now().astimezone().isoformat(),
        "timeoutSeconds": meta.get("timeout_seconds"),
    }
    (run_dir / "meta.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    return run_dir


def credential_script(model: dict) -> str:
    provider = str(model.get("provider") or "")
    lines = []
    if provider == "opencode-go":
        lines += [
            f"$authPath = '{OPENCODE_AUTH}'",
            "$env:ANTHROPIC_API_KEY = (Get-Content $authPath -Raw | ConvertFrom-Json).'opencode-go'.key",
            "$env:ANTHROPIC_AUTH_TOKEN = ''",
            "$env:ANTHROPIC_CUSTOM_HEADERS = 'x-opencode-session: ' + [guid]::NewGuid().ToString()",
        ]
    elif provider == "origincode":
        lines += [
            f"$settingsPath = '{CLAUDE_SETTINGS}'",
            "$settings = Get-Content $settingsPath -Raw | ConvertFrom-Json",
            "$env:ANTHROPIC_AUTH_TOKEN = $settings.env.ANTHROPIC_AUTH_TOKEN",
            "$env:ANTHROPIC_API_KEY = ''",
        ]
    else:
        lines += ["$env:ANTHROPIC_API_KEY = $env:DEEPSEEK_API_KEY", "$env:ANTHROPIC_AUTH_TOKEN = ''"]
    return "\n".join(lines)


def write_runner(run_dir: Path, model: dict, full_tools: bool) -> Path:
    base_url = (model.get("env") or {}).get("ANTHROPIC_BASE_URL", "")
    base_url = base_url.replace("${ORIGINCODE_ANTHROPIC_BASE_URL}", "https://origincoder.com")
    tool_flags = "--dangerously-skip-permissions" if full_tools else "--restricted --permission-mode acceptEdits"
    script = f"""$ErrorActionPreference = 'Continue'
$PSNativeCommandUseErrorActionPreference = $false
[Console]::OutputEncoding = [Text.UTF8Encoding]::new()
$OutputEncoding = [Text.UTF8Encoding]::new()
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$env:HOME = Join-Path $root '.home'
$env:USERPROFILE = $env:HOME
$env:TEMP = Join-Path $root '.tmp'
$env:TMP = $env:TEMP
$env:HTTPS_PROXY = 'http://127.0.0.1:7897'
$env:HTTP_PROXY = 'http://127.0.0.1:7897'
$env:ANTHROPIC_BASE_URL = '{base_url}'
$env:CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC = '1'
{credential_script(model)}
Set-Location $root
$prompt = Get-Content -Raw -Encoding UTF8 (Join-Path $root 'prompt.md')
$start = Get-Date
Set-Content -Path (Join-Path $root 'logs/started.txt') -Value $start.ToString('o') -Encoding utf8
$code = 1
try {{
  & claude -p $prompt --model {model['model']} --output-format stream-json --verbose {tool_flags} --strict-mcp-config --disable-slash-commands --no-session-persistence --max-turns 24 --max-budget-usd 1.00 --debug-file (Join-Path $root 'logs/claude-debug.log') 2>&1 |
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
    parser.add_argument("--model", required=True, help="benchmarks/config/model 下的 id")
    parser.add_argument("--run-id")
    parser.add_argument("--task", default=str(TASK))
    parser.add_argument("--work-root", default=str(Path(os.environ["TEMP"]) / "codeyun" / "bench"))
    parser.add_argument("--pdf", default=str(DEFAULT_PDF))
    parser.add_argument("--foreground", action="store_true")
    parser.add_argument("--full-tools", action="store_true",
                        help="allow shell/edits instead of --restricted; still uses clean HOME and isolated cwd")
    args = parser.parse_args()

    model = model_config(args.model)
    run_id = args.run_id or f"claude-code__{args.model}__{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    run_dir = prepare(Path(args.task), model, run_id, Path(args.work_root), Path(args.pdf))
    runner = write_runner(run_dir, model, args.full_tools)
    if args.full_tools:
        meta_path = run_dir / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["isolation"] = "host-fallback: clean HOME, isolated cwd, full tools, no skills/MCP"
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(runner)]
    if args.foreground:
        code = subprocess.call(command)
    else:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        process = subprocess.Popen(command, creationflags=flags,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        (run_dir / "pid.txt").write_text(str(process.pid), encoding="utf-8")
        code = 0
    print(json.dumps({"run": str(run_dir), "pidFile": str(run_dir / "pid.txt"),
                      "exitCode": code}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
