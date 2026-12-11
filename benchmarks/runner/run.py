"""Thin runner: one run = task x harness x model, one container.

Creates an isolated run directory, mounts task materials read-only, injects
credentials, starts the harness in a disposable container, records metadata and
publishes the output so the Bench page can preview it.

    uv run python benchmarks/runner/run.py --list
    uv run python benchmarks/runner/run.py --task benchmarks/interface-patterns-reader/task \
        --harness claude-code --models deepseek-flash,claude-sonnet-5.5 --parallel 2 --dry-run
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "benchmarks" / "config"
RUNS = ROOT / "benchmarks" / "runs"
PUBLIC = ROOT / "frontend" / "public" / "bench" / "runs"


def load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def catalog(kind: str) -> dict[str, dict]:
    rows = {}
    for path in sorted((CONFIG / kind).glob("*.yaml")):
        data = load_yaml(path)
        rows[data["id"]] = data
    return rows


def expand(value: str) -> str:
    return re.sub(r"\$\{([A-Za-z0-9_]+)\}", lambda match: os.getenv(match.group(1), ""), str(value))


def compose_prompt(instruction: str) -> str:
    return (
        "你当前的工作目录是 /task。素材在 materials/，产物写入 output/，入口为 output/index.html。\n\n"
        + instruction.strip()
        + "\n"
    )


def mount(path: Path) -> str:
    return str(path).replace("\\", "/")


def docker_command(harness: dict, model: dict, run_dir: Path) -> list[str]:
    command = [
        "docker", "run", "--rm",
        "--network", "none",
        "--cpus", "2", "--memory", "4g", "--pids-limit", "512",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "-v", mount(run_dir / "materials") + ":/task/materials:ro",
        "-v", mount(run_dir / "output") + ":/task/output",
        "-v", mount(run_dir / "prompt.md") + ":/task/prompt.md:ro",
        "-w", harness.get("workdir", "/task"),
    ]
    names = list(harness.get("env") or [])
    if model.get("credential_env") and model["credential_env"] not in names:
        names.append(model["credential_env"])
    for name in names:
        if os.getenv(name):
            command += ["-e", name]
    for key, value in (model.get("env") or {}).items():
        command += ["-e", f"{key}={expand(value)}"]
    command += ["-e", f"BENCH_MODEL={model.get('model', '')}"]
    return command + [harness["image"]] + list(harness["command"])


def prepare(task: Path, harness: dict, model: dict, run_id: str, runs_dir: Path) -> Path:
    meta = load_yaml(task / "task.yaml")
    materials = (task / meta.get("materials", "materials")).resolve()
    instruction = (task / "instruction.md").read_text(encoding="utf-8")

    run_dir = runs_dir / run_id
    if run_dir.exists():
        raise SystemExit(f"run 目录已存在：{run_dir}")
    (run_dir / "output").mkdir(parents=True)
    (run_dir / "logs").mkdir()
    shutil.copytree(materials, run_dir / "materials")
    (run_dir / "prompt.md").write_text(compose_prompt(instruction), encoding="utf-8")

    record = {
        "id": run_id,
        "taskId": meta.get("id"),
        "harnessId": harness["id"],
        "harnessVersion": harness.get("version"),
        "modelId": model["id"],
        "provider": model.get("provider"),
        "model": model.get("model"),
        "image": harness.get("image"),
        "startedAt": datetime.now(timezone.utc).isoformat(),
        "network": meta.get("network", "none"),
        "timeoutSeconds": meta.get("timeout_seconds"),
    }
    (run_dir / "meta.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    return run_dir


def publish(run_id: str, run_dir: Path, record: dict, status: str, duration_ms: int) -> None:
    target = PUBLIC / run_id
    if target.exists():
        shutil.rmtree(target)
    source = run_dir / "output"
    if source.is_dir():
        shutil.copytree(source, target)
    index_path = PUBLIC / "index.json"
    rows = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else []
    rows = [row for row in rows if row.get("id") != run_id]
    rows.append({
        **record,
        "status": status,
        "durationMs": duration_ms,
        "outputUrl": f"/bench/runs/{run_id}/index.html",
        "publishedAt": datetime.now(timezone.utc).isoformat(),
    })
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


def required_env(harness: dict, model: dict) -> set[str]:
    names = {name for name in (harness.get("env") or []) if os.getenv(name)}
    if model.get("credential_env") and os.getenv(model["credential_env"]):
        names.add(model["credential_env"])
    for value in (model.get("env") or {}).values():
        for match in re.findall(r"\$\{([A-Za-z0-9_]+)\}", str(value)):
            if os.getenv(match):
                names.add(match)
    return names


def execute(task: Path, harness: dict, model: dict, run_id: str, runs_dir: Path, publish_output: bool) -> dict:
    run_dir = prepare(task, harness, model, run_id, runs_dir)
    command = docker_command(harness, model, run_dir)
    started = time.time()
    log_path = run_dir / "logs" / "container.log"
    with log_path.open("w", encoding="utf-8") as log:
        code = subprocess.call(command, stdout=log, stderr=subprocess.STDOUT)
    duration_ms = int((time.time() - started) * 1000)
    record = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    status = "success" if code == 0 else "failed"
    if publish_output:
        publish(run_id, run_dir, record, status, duration_ms)
    return {"id": run_id, "status": status, "exitCode": code, "durationMs": duration_ms, "run": str(run_dir)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", default=str(ROOT / "benchmarks/interface-patterns-reader/task"))
    parser.add_argument("--harness")
    parser.add_argument("--models", help="逗号分隔的 model id；并行时每个 model 一次 run")
    parser.add_argument("--run-id")
    parser.add_argument("--runs-dir", default=str(RUNS))
    parser.add_argument("--parallel", type=int, default=1)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-publish", action="store_true")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()

    harnesses, models = catalog("harness"), catalog("model")
    if args.list:
        print("harnesses:", ", ".join(harnesses))
        print("models:", ", ".join(models))
        return 0
    if not args.harness or not args.models:
        parser.error("需要 --harness 与 --models（可用逗号分隔多个）")

    harness = harnesses.get(args.harness)
    picked = [models.get(item.strip()) for item in args.models.split(",") if item.strip()]
    if not harness or not all(picked):
        parser.error("harness 或 model 未在 config/ 中定义")

    task = Path(args.task)
    runs_dir = Path(args.runs_dir)
    jobs = []
    for model in picked:
        assert model is not None
        run_id = args.run_id if (args.run_id and len(picked) == 1) else f"{task.name}-{harness['id']}-{model['id']}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        if args.dry_run:
            run_dir = prepare(task, harness, model, run_id, runs_dir)
            print(f"run: {run_dir}")
            print(" ".join(f'"{part}"' if " " in part else part for part in docker_command(harness, model, run_dir)))
        else:
            jobs.append((harness, model, run_id))

    if args.dry_run or not jobs:
        return 0

    needed = set()
    for harness_item, model_item, _ in jobs:
        needed |= required_env(harness_item, model_item)
        for value in (model_item.get("env") or {}).values():
            for match in re.findall(r"\$\{([A-Za-z0-9_]+)\}", str(value)):
                needed.add(match)
    missing = sorted(name for name in needed if not os.getenv(name))
    if missing:
        raise SystemExit("缺少凭据环境变量：" + ", ".join(missing))

    with ThreadPoolExecutor(max_workers=max(1, args.parallel)) as pool:
        futures = [pool.submit(execute, task, harness_item, model_item, run_id, runs_dir, not args.no_publish)
                   for harness_item, model_item, run_id in jobs]
        for future in futures:
            print(json.dumps(future.result(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
