"""Publish a host-isolated run into the CodeYun Bench preview directory.

Copies the run's ``output/`` and ``materials/`` side by side so a site that
references ``../materials/...`` keeps working, runs the mechanical contract
check, and upserts the run in ``frontend/public/bench/runs/index.json``.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "frontend" / "public" / "bench" / "runs"
CHECKER = ROOT / "benchmarks" / "interface-patterns-reader" / "task" / "tests" / "check_output.py"


def finished(run_dir: Path) -> tuple[int, int]:
    path = run_dir / "logs" / "finished.txt"
    if not path.exists():
        return 1, 0
    values = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return int(values.get("exit", "1")), int(values.get("durationMs", "0"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir")
    parser.add_argument("--status", choices=["success", "failed", "running"])
    parser.add_argument("--notes", default="")
    args = parser.parse_args()

    run_dir = Path(args.run_dir).resolve()
    meta_path = run_dir / "meta.json"
    if not meta_path.exists():
        raise SystemExit(f"缺少 meta.json：{run_dir}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    exit_code, duration_ms = finished(run_dir)
    output = run_dir / "output"
    index_file = output / "index.html"
    check = subprocess.run([sys.executable, str(CHECKER), str(output)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    passed = check.returncode == 0
    status = args.status or ("success" if exit_code == 0 and passed else "failed")
    notes = args.notes
    if not notes:
        notes = "宿主机隔离运行；通过结构检查，等待人工评审。" if status == "success" else "运行或结构检查未通过。"

    target = PUBLIC / str(meta["id"])
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    if output.exists():
        shutil.copytree(output, target / "output")
    materials = run_dir / "materials"
    if materials.exists():
        shutil.copytree(materials, target / "materials")
    shutil.copyfile(meta_path, target / "meta.json")

    index_path = PUBLIC / "index.json"
    rows = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else []
    rows = [row for row in rows if row.get("id") != meta["id"]]
    rows.append({
        **meta,
        "status": status,
        "durationMs": duration_ms,
        "outputUrl": f"/bench/runs/{meta['id']}/output/index.html",
        "notes": notes,
        "check": {"passed": passed, "output": (check.stdout or check.stderr).strip()},
        "publishedAt": datetime.now().astimezone().isoformat(),
    })
    rows.sort(key=lambda row: str(row.get("startedAt", "")), reverse=True)
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    published = next(row for row in rows if row["id"] == meta["id"])
    print(json.dumps({"run": meta["id"], "status": status, "checkPassed": passed,
                      "durationMs": duration_ms, "outputUrl": published["outputUrl"],
                      "checkOutput": (check.stdout or check.stderr).strip()}, ensure_ascii=False))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
