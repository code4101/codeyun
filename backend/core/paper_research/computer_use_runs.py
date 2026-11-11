"""Computer Use 题目与测评回放：题包、仿真站预览、每次运行的轨迹 / 终端录屏 / 判分 / 产物。

数据都在项目目录 <projects_dir>/m2610computeruse：
- 题包：tasks/<题>（正式）和 local-eval/tasks/<题>（迭代中的版本），含 task.toml、instruction.md、environment/site（仿真站）。
- 测评：local-eval/jobs/<job>/<trial>，Harbor 产物；agent/trajectory.json 是逐步轨迹，agent/recording.cast 是 asciinema 终端录屏，
  verifier/ 是判分，artifacts/ 是交付文件。
仿真站预览用题包自带的 environment/site/Dockerfile 按需起容器（只映射到 127.0.0.1），站点代码改了换新镜像；闲置 30 分钟自动回收。
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import re
import subprocess
import sys
import tomllib
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse

from .background_loops import BackgroundLoop
from backend.core.access.feature_access_guard import require_feature_access_dependency
from .settings import get_settings
from backend.models import User
from .computer_use_validity import ROLLOUTS, screen_verdict, trial_status

FEATURE_KEY = "paper-research.computer-use"
PROJECT_FOLDER = "m2610computeruse"
guard = Depends(require_feature_access_dependency(FEATURE_KEY))

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/computer-use", tags=["computer-use"])


def project_dir() -> Path:
    return get_settings().projects_dir / PROJECT_FOLDER


def jobs_dir() -> Path:
    return project_dir() / "local-eval" / "jobs"


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _read_text(path: Path, limit: int = 400_000) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text if len(text) <= limit else text[:limit] + f"\n…（截断，原文 {len(text)} 字）"


# ---------- 题包 ----------

def task_dirs() -> dict[str, tuple[Path, str]]:
    """题名 → (题包目录, 来源)。正式题在 tasks/，迭代版本在 local-eval/tasks/。"""
    out: dict[str, tuple[Path, str]] = {}
    for root, kind in ((project_dir() / "tasks", "正式"), (project_dir() / "local-eval" / "tasks", "迭代版")):
        if root.is_dir():
            for d in sorted(root.iterdir()):
                if (d / "task.toml").is_file():
                    out.setdefault(d.name, (d, kind))
    return out


def _task_dir(name: str) -> Path:
    found = task_dirs().get(name)
    if not found:
        raise HTTPException(status_code=404, detail=f"没有这道题：{name}")
    return found[0]


def _credentials(task: Path) -> tuple[str, str]:
    """后台账号说明（input_files 里的 *账号*.md）和仿真站入口路径。"""
    for f in sorted((task / "environment" / "input_files").glob("*账号*.md")):
        text = _read_text(f)
        entry = "/"
        for word in text.split():
            if "localhost:8080" in word:
                entry = word.split("localhost:8080", 1)[1].rstrip("，。)") or "/"
                break
        return text, entry
    return "", "/"


def _task_meta(task: Path) -> dict[str, Any]:
    try:
        meta = tomllib.loads((task / "task.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    return meta


# ---------- 测评运行 ----------

def _trial_summary(trial: Path) -> Optional[dict[str, Any]]:
    result = _read_json(trial / "result.json")
    if not isinstance(result, dict):
        return None
    reward = ((result.get("verifier_result") or {}).get("rewards") or {}).get("reward")
    if reward is None and (trial / "verifier" / "reward.txt").is_file():
        try:
            reward = float((trial / "verifier" / "reward.txt").read_text().strip())
        except ValueError:
            reward = None
    agent = result.get("agent_result") or {}
    exc = result.get("exception_info") or {}
    execution = result.get("agent_execution") or {}
    seconds = None
    if execution.get("started_at") and execution.get("finished_at"):
        seconds = (datetime.fromisoformat(execution["finished_at"].replace("Z", "+00:00"))
                   - datetime.fromisoformat(execution["started_at"].replace("Z", "+00:00"))).total_seconds()
    state, void_reason, _ = trial_status(trial)
    return {
        "trial": trial.name,
        "reward": reward,
        "valid": state == "有效",
        "void_reason": void_reason,
        "exception": exc.get("exception_type") or "",
        "started_at": result.get("started_at"),
        "agent_seconds": seconds,
        "input_tokens": agent.get("n_input_tokens"),
        "output_tokens": agent.get("n_output_tokens"),
        "cost_usd": agent.get("cost_usd"),
        "has_cast": (trial / "agent" / "recording.cast").is_file(),
        "finished": bool(result.get("finished_at")),
    }


def list_jobs() -> list[dict[str, Any]]:
    """所有测评任务（job），按开始时间倒序；每个 job 带所属题名、agent、模型和各次尝试（trial）摘要。"""
    root = jobs_dir()
    if not root.is_dir():
        return []
    by_path = {str(d.resolve()): name for name, (d, _) in task_dirs().items()}
    jobs = []
    for job in root.iterdir():
        config = _read_json(job / "config.json")
        if not isinstance(config, dict) or not config.get("tasks"):
            continue
        task_path = str(Path(config["tasks"][0].get("path", "")).resolve())
        trials = [s for s in (_trial_summary(t) for t in sorted(job.iterdir()) if t.is_dir()) if s]
        agent = (config.get("agents") or [{}])[0]
        if not agent.get("name"):  # 没写 agents 的 job 用 Harbor 默认的 oracle（跑参考解），以 trial 里记的为准
            first = next((t for t in sorted(job.iterdir()) if (t / "result.json").is_file()), None)
            agent = {"name": ((_read_json(first / "result.json") or {}).get("agent_info") or {}).get("name", "oracle") if first else "oracle"}
        model = "参考解" if agent.get("name") == "oracle" else (agent.get("model_name") or "").split("/")[-1] or agent["name"]
        started = min((t["started_at"] for t in trials if t["started_at"]), default=None)
        jobs.append({
            "job": job.name,
            "task": by_path.get(task_path, Path(task_path).name),
            "agent": agent.get("name") or "",
            "model": model,
            "max_turns": (agent.get("kwargs") or {}).get("max_turns"),
            "started_at": started,
            "trials": trials,
        })
    jobs.sort(key=lambda j: j["started_at"] or "", reverse=True)
    _mark_counted(jobs)
    return jobs


def _mark_counted(jobs: list[dict[str, Any]]) -> None:
    """每次运行标 counted：计入该题该模型均分的运行。有效（computer_use_validity）、在登记的起算时间之后、
    不是轮数上限不到 20 的冒烟测试；甲方口径每题 rollout 5 次，每个模型只取最早的 ROLLOUTS 次（参考解不限）。"""
    families = task_families()
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for j in jobs:
        since = (families.get(j["task"]) or {}).get("since", "")
        smoke = j["max_turns"] is not None and j["max_turns"] < 20
        for t in j["trials"]:
            t["counted"] = False
            if t["valid"] and not smoke and (t["started_at"] or "") >= since:
                groups.setdefault((j["task"], j["model"]), []).append(t)
    for (_, model), trials in groups.items():
        trials.sort(key=lambda t: t["started_at"] or "")
        for t in trials if model == "参考解" else trials[:ROLLOUTS]:
            t["counted"] = True


def task_families() -> dict[str, dict[str, Any]]:
    """项目目录 tasks.json 登记的“题 → 版本”：题包目录名 → {family, order, version, current, retired}。order 是题在 tasks.json 里的登记顺序；没登记的题包自成一题、排最后。"""
    data = _read_json(project_dir() / "tasks.json")
    out: dict[str, dict[str, Any]] = {}
    for order, fam in enumerate((data or {}).get("families", []) if isinstance(data, dict) else []):
        for name, version in (fam.get("versions") or {}).items():
            out[name] = {"family": fam.get("title", name), "order": order, "version": version, "current": name == fam.get("current"),
                         "retired": fam.get("retired", ""), "since": (fam.get("since") or {}).get(name, "")}
    return out


def _screens(jobs: list[dict[str, Any]]) -> dict[str, tuple[str, str]]:
    """每题按计入的各模型成绩（按时间先后）给难度初筛结论，见 computer_use_validity.screen_verdict。"""
    scores: dict[str, dict[str, list[tuple[str, float]]]] = {}
    for j in jobs:
        for t in j["trials"]:
            if t.get("counted") and t.get("reward") is not None:
                scores.setdefault(j["task"], {}).setdefault(j["model"], []).append((t["started_at"] or "", t["reward"]))
    return {task: screen_verdict({m: [r for _, r in sorted(xs)] for m, xs in by.items()}) for task, by in scores.items()}


@router.get("/tasks")
def get_tasks(user: Optional[User] = guard) -> dict[str, Any]:
    jobs = list_jobs()
    families = task_families()
    screens = _screens(jobs)
    tasks = []
    for name, (d, kind) in task_dirs().items():
        meta = _task_meta(d)
        fam = families.get(name) or {"family": name, "order": len(families), "version": "", "current": True, "retired": "", "since": ""}
        tasks.append({
            "name": name,
            **fam,
            "kind": kind,
            "description": (meta.get("task") or {}).get("description", ""),
            "has_site": (d / "environment" / "site" / "Dockerfile").is_file(),
            "screen": dict(zip(("verdict", "reason"), screens.get(name, screen_verdict({})))),
            "updated_at": datetime.fromtimestamp((d / "instruction.md").stat().st_mtime).isoformat(timespec="seconds")
            if (d / "instruction.md").is_file() else None,
        })
    return {"tasks": tasks, "jobs": jobs}


@router.get("/tasks/{name}")
def get_task(name: str, user: Optional[User] = guard) -> dict[str, Any]:
    d = _task_dir(name)
    meta = _task_meta(d)
    credentials, entry = _credentials(d)
    inputs = sorted(p.name for p in (d / "environment" / "input_files").glob("*") if p.is_file())
    families = task_families()
    fam = families.get(name) or {"family": name, "version": "", "current": True, "retired": "", "since": ""}
    versions = [{"name": n, "version": f["version"], "current": f["current"]} for n, f in families.items() if f["family"] == fam["family"]]
    env = meta.get("environment") or {}
    jobs = list_jobs()
    return {
        "name": name,
        "kind": task_dirs()[name][1],
        "path": str(d),
        **fam,
        "description": (meta.get("task") or {}).get("description", ""),
        "instruction": _read_text(d / "instruction.md"),
        "credentials": credentials,
        "site_entry": entry,
        "has_site": (d / "environment" / "site" / "Dockerfile").is_file(),
        "inputs": inputs,
        "artifacts": meta.get("artifacts") or [],
        "rubric": _rubric(d),
        "limits": {
            "agent_timeout_sec": (meta.get("agent") or {}).get("timeout_sec"),
            "network": env.get("network_mode", ""),
            "allowed_hosts": env.get("allowed_hosts") or [],
            "cpus": env.get("cpus"), "memory_mb": env.get("memory_mb"),
        },
        "versions": versions,
        "jobs": [j for j in jobs if j["task"] == name],
        # 同一道题各版本的运行，概览页画“版本演进”用
        "family_jobs": [j for j in jobs if j["task"] in {v["name"] for v in versions}],
    }


def _rubric(task: Path) -> str:
    """判分规则：tests/checks.py 开头的文档字符串（出题时把各考点和分值写在这里）。"""
    import ast

    try:
        return ast.get_docstring(ast.parse((task / "tests" / "checks.py").read_text(encoding="utf-8"))) or ""
    except (OSError, SyntaxError, ValueError):
        return ""


# ---------- 题包文件 ----------

def _package_files(task: Path) -> list[tuple[Path, str]]:
    return [(p, str(p.relative_to(task))) for p in sorted(task.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts and p.name != ".DS_Store"]


@router.get("/tasks/{name}/tree")
def get_task_tree(name: str, user: Optional[User] = guard) -> list[tuple[str, int]]:
    """题包全部文件 [相对路径, 字节数]，页面画冰柱图。"""
    return [(rel, p.stat().st_size) for p, rel in _package_files(_task_dir(name))]


@router.get("/tasks/{name}/files/{relative:path}")
def get_task_file(name: str, relative: str, user: Optional[User] = guard) -> FileResponse:
    root = _task_dir(name).resolve()
    target = (root / relative).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise HTTPException(status_code=404, detail="题包里没有这个文件")
    return FileResponse(target, filename=target.name, content_disposition_type="inline")


# ---------- 考点对照 ----------

def _leaves(value: Any, prefix: str = "") -> dict[str, Any]:
    """判分明细里能比对的叶子：布尔值和“a/b”计数，按点分路径展开。"""
    out: dict[str, Any] = {}
    if isinstance(value, dict):
        for k, v in value.items():
            out.update(_leaves(v, f"{prefix}{k}" if not prefix else f"{prefix}.{k}"))
    elif isinstance(value, bool):
        out[prefix] = value
    elif isinstance(value, str) and re.fullmatch(r"\d+/\d+", value):
        out[prefix] = value
    elif isinstance(value, int) and prefix.endswith("_correct"):  # 只记对了几条（如 rows_correct），分母取参考解
        out[prefix] = value
    return out


def _ratio(v: Any) -> Optional[float]:
    if isinstance(v, str) and "/" in v:
        a, b = (int(x) for x in v.split("/"))
        return a / b if b else 1.0
    return None


@router.get("/tasks/{name}/checks")
def get_checks(name: str, user: Optional[User] = guard) -> dict[str, Any]:
    """考点对照：以参考解那次运行的判分明细为标准答案，逐次运行逐个考点比对。
    布尔考点与参考解一致算过；“a/b”计数按比例给分。参考解里不存在的项（如报错信息）不列。"""
    jobs = [j for j in list_jobs() if j["task"] == name]
    runs = []
    for j in jobs:
        for t in j["trials"]:
            details = _read_json(jobs_dir() / j["job"] / t["trial"] / "verifier" / "reward-details.json")
            if isinstance(details, dict):
                runs.append({"job": j["job"], "trial": t["trial"], "model": j["model"], "reward": t["reward"],
                             "started_at": t["started_at"], "max_turns": j.get("max_turns"), "leaves": _leaves(details)})
    oracle = next((r for r in sorted(runs, key=lambda r: r["started_at"] or "", reverse=True) if r["model"] == "参考解"), None)
    if not oracle:
        return {"checks": [], "runs": [], "labels": {}}
    reference = oracle["leaves"]
    checks = [k for k in reference if k != "all_correct"]
    out = []
    for r in runs:
        if r["model"] == "参考解":
            continue
        cells = {}
        for k in checks:
            got = r["leaves"].get(k)
            if got is None:
                cells[k] = None
            elif isinstance(reference[k], bool):
                cells[k] = 1.0 if got == reference[k] else 0.0
            elif isinstance(reference[k], int):
                cells[k] = min(1.0, got / reference[k]) if reference[k] else 1.0
            else:
                cells[k] = _ratio(got)
        out.append({**{x: r[x] for x in ("job", "trial", "model", "reward", "started_at", "max_turns")},
                    "cells": cells, "raw": {k: r["leaves"].get(k) for k in checks}})
    labels = _read_json(project_dir() / "check-labels.json")
    return {"checks": checks, "reference": {k: reference[k] for k in checks}, "runs": out,
            "labels": labels if isinstance(labels, dict) else {}}


@router.get("/tasks/{name}/inputs/{filename}")
def get_task_input(name: str, filename: str, user: Optional[User] = guard):
    folder = (_task_dir(name) / "environment" / "input_files").resolve()
    path = (folder / filename).resolve()
    if path.parent != folder or not path.is_file():
        raise HTTPException(status_code=404, detail="没有这个输入文件")
    if path.suffix == ".xlsx":
        return {"kind": "xlsx", "sheets": read_xlsx(path)}
    return {"kind": "text", "text": _read_text(path)}


# ---------- 单次运行回放 ----------

def _trial_dir(job: str, trial: str) -> Path:
    root = jobs_dir().resolve()
    path = (root / job / trial).resolve()
    if path.parent.parent != root or not (path / "result.json").is_file():
        raise HTTPException(status_code=404, detail="没有这次运行")
    return path


def _ts(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _site_routes(task: Path) -> list[str]:
    """仿真站 app.py 里登记的接口路径（带参数的只取参数前的前缀），用来从命令里认出模型调了站点哪些接口。"""
    text = _read_text(task / "environment" / "site" / "app.py")
    routes = {m.group(1).split("{")[0] for m in re.finditer(r'@app\.\w+\(\s*"([^"]+)"', text)}
    return sorted((r for r in routes if r.startswith("/") and len(r) > 2 and not r.startswith("/__")), key=len, reverse=True)


def _sites(text: str, routes: list[str]) -> list[str]:
    """命令文本里出现的站点接口，按出现先后去重；长路径优先匹配，短前缀被覆盖的不重复计。"""
    hits: dict[int, str] = {}
    for r in routes:
        for m in re.finditer(re.escape(r), text):
            if not any(i <= m.start() < i + len(h) for i, h in hits.items()):
                hits[m.start()] = r
    return list(dict.fromkeys(hits[i] for i in sorted(hits)))


def _steps(trial: Path, routes: list[str] = ()) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    """轨迹压成页面要的样子：首条 user 消息是系统提示 + 题面，单独返回；其余每步是模型的分析/计划、敲的命令和终端输出。"""
    data = _read_json(trial / "agent" / "trajectory.json")
    if not isinstance(data, dict):
        return "", [], {}
    prompt = ""
    steps = []
    for s in data.get("steps") or []:
        if s.get("source") == "user" and not prompt:
            prompt = s.get("message") or ""
            continue
        calls = s.get("tool_calls") or []
        commands = []
        for c in calls:
            args = c.get("arguments") or {}
            if c.get("function_name") == "bash_command":
                commands.append({"keys": args.get("keystrokes", ""), "duration": args.get("duration")})
            else:
                commands.append({"keys": "", "tool": c.get("function_name")})
        observation = "\n".join(r.get("content") or "" for r in ((s.get("observation") or {}).get("results") or [])
                                if isinstance(r.get("content"), str))
        metrics = s.get("metrics") or {}
        steps.append({
            "sites": _sites("\n".join(c["keys"] for c in commands), list(routes)),
            "id": s.get("step_id"),
            "time": _ts(s.get("timestamp")),
            "source": s.get("source"),
            "message": s.get("message") or "",
            "reasoning": s.get("reasoning_content") or "",
            "commands": commands,
            "observation": observation.rstrip("\n"),
            "prompt_tokens": metrics.get("prompt_tokens"),
            "completion_tokens": metrics.get("completion_tokens"),
        })
    return prompt, steps, data.get("final_metrics") or {}


IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}


def _files(trial: Path) -> list[dict[str, Any]]:
    """交付文件：普通文件逐个列出；图片按所在的顶层目录合成一项（测肤题一次交几千张图），点开看缩略图。"""
    root = trial / "artifacts"
    if not root.is_dir():
        return []
    files, image_dirs = [], {}
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.name == "manifest.json":
            continue
        rel = p.relative_to(trial)
        if p.suffix.lower() in IMAGE_SUFFIXES and len(rel.parts) > 4:
            key = str(Path(*rel.parts[:4]))  # artifacts/app/output/<目录>
            d = image_dirs.setdefault(key, {"path": key, "size": 0, "count": 0, "images": True})
            d["size"] += p.stat().st_size
            d["count"] += 1
        else:
            files.append({"path": str(rel), "size": p.stat().st_size, "images": p.suffix.lower() in IMAGE_SUFFIXES})
    return files + list(image_dirs.values())


@router.get("/runs/{job}/{trial}")
def get_run(job: str, trial: str, user: Optional[User] = guard) -> dict[str, Any]:
    d = _trial_dir(job, trial)
    result = _read_json(d / "result.json") or {}
    task_name = Path(((result.get("task_id") or {}).get("path")) or "").name
    found = task_dirs().get(task_name)
    prompt, steps, final = _steps(d, _site_routes(found[0]) if found else [])
    cast_start = None
    cast = d / "agent" / "recording.cast"
    if cast.is_file():
        with cast.open(encoding="utf-8") as f:
            cast_start = (json.loads(f.readline() or "{}") or {}).get("timestamp")
    phases = {k: {"started_at": (result.get(k) or {}).get("started_at"), "finished_at": (result.get(k) or {}).get("finished_at")}
              for k in ("environment_setup", "agent_setup", "agent_execution", "verifier") if result.get(k)}
    details = _read_json(d / "verifier" / "reward-details.json")
    return {
        "job": job,
        "summary": _trial_summary(d),
        "model": ((result.get("agent_info") or {}).get("model_info") or {}).get("name") or (result.get("agent_info") or {}).get("name"),
        "task": task_name,
        "phases": phases,
        "exception": result.get("exception_info") or None,
        "prompt": prompt,
        "steps": steps,
        "final_metrics": final,
        "cast_start": cast_start,
        "reward_details": details,
        "test_stdout": _read_text(d / "verifier" / "test-stdout.txt"),
        "trial_log": _read_text(d / "trial.log"),
        "files": _files(d),
    }


@router.get("/runs/{job}/{trial}/cast", response_class=PlainTextResponse)
def get_cast(job: str, trial: str, user: Optional[User] = guard) -> PlainTextResponse:
    path = _trial_dir(job, trial) / "agent" / "recording.cast"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="这次运行没有终端录屏")
    return PlainTextResponse(path.read_text(encoding="utf-8", errors="replace"), media_type="text/plain; charset=utf-8")


def _artifact(job: str, trial: str, rel: str, allow_dir: bool = False) -> Path:
    d = _trial_dir(job, trial)
    path = (d / rel).resolve()
    if not path.is_relative_to((d / "artifacts").resolve()) or not (path.is_file() or (allow_dir and path.is_dir())):
        raise HTTPException(status_code=404, detail="没有这个产物文件")
    return path


@router.get("/runs/{job}/{trial}/file")
def get_artifact(job: str, trial: str, path: str, user: Optional[User] = guard) -> FileResponse:
    p = _artifact(job, trial, path)
    return FileResponse(p, filename=p.name)


@router.get("/runs/{job}/{trial}/view")
def view_artifact(job: str, trial: str, path: str, user: Optional[User] = guard) -> dict[str, Any]:
    p = _artifact(job, trial, path, allow_dir=True)
    if p.is_dir() or p.suffix.lower() in IMAGE_SUFFIXES:
        d = _trial_dir(job, trial)
        images = [x for x in sorted(p.rglob("*")) if x.is_file() and x.suffix.lower() in IMAGE_SUFFIXES] if p.is_dir() else [p]
        return {"kind": "images", "total": len(images), "items": [str(x.relative_to(d)) for x in images[:60]]}
    if p.suffix == ".xlsx":
        return {"kind": "xlsx", "sheets": read_xlsx(p)}
    return {"kind": "text", "text": _read_text(p)}


def read_xlsx(path: Path) -> list[dict[str, Any]]:
    """xlsx 各工作表转成 {name, columns, rows}，首行当表头；页面用通用表格只读显示。"""
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    sheets = []
    for ws in wb.worksheets:
        values = [["" if v is None else str(v) for v in row] for row in ws.iter_rows(values_only=True)]
        values = [r for r in values if any(c.strip() for c in r)]
        if not values:
            sheets.append({"name": ws.title, "columns": [], "rows": []})
            continue
        width = max(len(r) for r in values)
        # 表头取前几行里填得最满的一行（上面常有合并单元格的大标题），标题行丢掉
        top = max(range(min(5, len(values))), key=lambda i: (sum(1 for c in values[i] if c.strip()), -i))
        values = values[top:]
        header, seen = [], set()
        for i in range(width):
            h = (values[0][i] if i < len(values[0]) else "").strip() or f"列{i + 1}"
            while h in seen:
                h += "_"
            seen.add(h)
            header.append(h)
        rows = [{header[i]: (r[i] if i < len(r) else "") for i in range(width)} for r in values[1:2001]]
        sheets.append({"name": ws.title, "columns": header, "rows": rows})
    wb.close()
    return sheets


# ---------- 仿真站预览 ----------
# 用题包自带的 environment/site/Dockerfile 起容器（和测评同一份），逻辑在 scripts/computer_use/site_preview.py。

def _load_site_preview():
    path = Path(__file__).with_name("site_preview.py")
    spec = importlib.util.spec_from_file_location("codeyun_cu_site_preview", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


site_preview = sys.modules.get("codeyun_cu_site_preview") or _load_site_preview()


def _site(name: str) -> tuple[Path, str]:
    task = _task_dir(name)
    site = task / "environment" / "site"
    if not (site / "Dockerfile").is_file():
        raise HTTPException(status_code=404, detail="这道题没有仿真站")
    return site, _credentials(task)[1]


@router.post("/tasks/{name}/site")
def start_site(name: str, reset: bool = False, user: Optional[User] = guard) -> dict[str, Any]:
    """起（或复用）这道题的仿真站容器。没就绪先回 status=building（要现建镜像）或 starting，前端隔两秒再调；
    就绪回 status=ready 和端口、入口路径。仿真站数据在容器内存里，reset=1 删容器重起，回到初始数据。"""
    site, entry = _site(name)
    try:
        result = site_preview.request(name, site, entry, reset)
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        raise HTTPException(status_code=500, detail=f"仿真站启动失败：{exc}") from exc
    if result["status"] == "error":
        raise HTTPException(status_code=500, detail="仿真站启动失败：" + result["detail"])
    return {**result, "entry": entry}


@router.post("/tasks/{name}/site/heartbeat")
def site_heartbeat(name: str, user: Optional[User] = guard) -> dict[str, Any]:
    """仿真站页签开着时前端每分钟调一次；闲置超过 30 分钟由「仿真站预览回收」停掉。"""
    _site(name)
    site_preview.heartbeat(name)
    return {"ok": True}


_last_reap: dict[str, str] = {}


def reap_once() -> list[str]:
    stopped = site_preview.reap()
    _last_reap["at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    return stopped


async def reaper() -> None:
    while True:
        try:
            await asyncio.to_thread(reap_once)
        except Exception:  # noqa: BLE001 —— docker 没开等情况下次再试
            logger.exception("仿真站预览回收失败")
        await asyncio.sleep(REAP_INTERVAL)


def _next_reap() -> str | None:
    last = _last_reap.get("at")
    return (datetime.fromisoformat(last) + timedelta(seconds=REAP_INTERVAL)).isoformat(timespec="seconds") if last else None


REAP_INTERVAL = 5 * 60
SITE_PREVIEW_LOOP = BackgroundLoop(
    key="computer-use-site-preview-reap", title="仿真站预览回收", schedule="每 5 分钟（停掉 30 分钟没人看的，最多留 3 个）",
    run=reaper, last_run=lambda: _last_reap.get("at"), next_run=_next_reap, run_once=reap_once,
    page="/data-platform/computer-use/tasks",
)
