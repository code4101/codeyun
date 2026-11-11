"""Computer Use 出题坐标：难点树、场景树、动作，以及现有题标在哪些叶子上、各模型在各难点上的得分。

- 两棵树是通用知识，存在源码 data/computer_use_coords.json。
- 题的坐标写在项目目录 tasks.json 每道题的 coords（scenes / actions / difficulty 叶子编号）。
- 考点标难点写在项目目录 check-tags.json（判分明细字段路径 → 难点编号列表）；按它把每道在用题的考点对照
  （computer_use_runs.get_checks）汇总成「模型 × 难点」。口径和题目页考点对照一致：去掉冒烟测试（max_turns < 20）和起算时间之前的运行。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter

from backend.models import User

from .computer_use_runs import _read_json, get_checks, guard, project_dir, task_dirs
from .settings import PLAN, PROBLEM_MAP

router = APIRouter(prefix="/computer-use", tags=["computer-use"])
TREES = Path(__file__).parent / "data" / "computer_use_coords.json"


def _tags() -> dict[str, list[str]]:
    data = _read_json(project_dir() / "check-tags.json")
    return {k: v for k, v in data.items() if isinstance(v, list)} if isinstance(data, dict) else {}


def score_rows(families: list[dict[str, Any]], tags: dict[str, list[str]]) -> list[dict[str, Any]]:
    """每道在用题 × 每个标了难点的考点 × 每个模型：平均得分率和运行次数。"""
    labels = _read_json(project_dir() / "check-labels.json") or {}
    existing = task_dirs()
    rows = []
    for fam in families:
        name = fam.get("current")
        if fam.get("retired") or name not in existing:
            continue
        since = (fam.get("since") or {}).get(name, "")
        data = get_checks(name, None)
        runs = [r for r in data["runs"] if not (r.get("max_turns") is not None and r["max_turns"] < 20)
                and (r.get("started_at") or "") >= since]
        for check in data["checks"]:
            ids = tags.get(check)
            if not ids:
                continue
            by_model: dict[str, list[float]] = {}
            for r in runs:
                v = r["cells"].get(check)
                if v is not None:
                    by_model.setdefault(r["model"], []).append(v)
            for model, xs in by_model.items():
                rows.append({"task": fam["title"], "package": name, "check": check, "label": labels.get(check, check),
                             "difficulty": ids, "model": model, "score": sum(xs) / len(xs), "runs": len(xs)})
    return rows


def skilldep_points() -> dict[str, dict[str, Any]]:
    """场景叶子的 skilldep 引用「二级/三级名」→ SkillDep 场景问题图里的三级说明和它用到的素材。"""
    plan = json.loads(PLAN.read_text(encoding="utf-8"))["domains"]
    names = {m["id"]: m["name"] for d in plan for m in d.get("items", [])}
    domains = {d["code"]: d["name"] for d in plan}
    out = {}
    for p in json.loads(PROBLEM_MAP.read_text(encoding="utf-8"))["points"]:
        ids = [i for n in p.get("needs", []) for i in n.get("have", [])] + list(p.get("adds", []))
        code = p["label"].rstrip("0123456789")
        out[f"{p['label']}/{p['name']}"] = {
            "label": p["label"], "name": p["name"], "desc": p.get("desc", ""), "domain": code, "domain_name": domains.get(code, ""),
            "materials": [{"id": i, "name": names[i]} for i in dict.fromkeys(ids) if i in names]}
    return out


def _attach_skilldep(nodes: list[dict[str, Any]], points: dict[str, dict[str, Any]]) -> None:
    for n in nodes:
        if n.get("skilldep"):
            n["skilldep"] = [points[r] for r in n["skilldep"] if r in points]
        _attach_skilldep(n.get("children", []), points)


@router.get("/coords")
def get_coords(user: Optional[User] = guard) -> dict[str, Any]:
    trees = json.loads(TREES.read_text(encoding="utf-8"))
    _attach_skilldep(trees.get("scenes", []), skilldep_points())
    tasks_json = _read_json(project_dir() / "tasks.json")
    families = tasks_json.get("families", []) if isinstance(tasks_json, dict) else []
    tags = _tags()
    scores = score_rows(families, tags)
    tagged: dict[str, set[str]] = {}
    for r in scores:
        tagged.setdefault(r["package"], set()).update(r["difficulty"])
    tasks = [{"title": f.get("title", ""), "package": f.get("current", ""), "retired": f.get("retired", ""),
              **{k: (f.get("coords") or {}).get(k, []) for k in ("scenes", "actions", "difficulty")}}
             for f in families if f.get("coords")]
    for t in tasks:  # 难点坐标 = 手填的 + 考点标到的，两处不会对不上
        t["difficulty"] = sorted(set(t["difficulty"]) | tagged.get(t["package"], set()))
    return {**{k: trees.get(k, []) for k in ("difficulty", "scenes", "actions", "combos")},
            **{k: trees.get(k, "") for k in ("scene_sources", "scene_note")}, "rules": trees.get("rules", []), "tasks": tasks, "scores": scores}
