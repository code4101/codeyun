"""Computer Use 相关公开榜单（桌面、网页、手机、界面定位）的中文版快照。

数据是源码里的公开快照：data/computer_use_leaderboards.json 每个榜照官方榜的列翻成中文，附测什么、题量、判分方式和抓取日期；
data/computer_use_board_examples.json 按基准（榜的 bench，缺省为榜 id）存评测流程和官方原题题例，几个榜共用一套题时只存一份。
基准的全部公开题在项目目录 m2610computeruse/benchmarks/<基准>/tasks.json（scripts/computer_use/boards/ 抓取、补中文），
列表接口只给分类、标题、中文题面和少量字段，单题接口给原文、开局、判分和原始配置；没有 tasks.json 的基准退回题例。
榜单的论文是论文库里的一篇（id 即基准，见 paper_library.py），榜单带 has_paper / has_paper_html / paper_meta，阅读和文件接口都在 papers.py。
"""

from __future__ import annotations

import json
from pathlib import Path
from functools import lru_cache
from typing import Any, Optional

from fastapi import APIRouter, HTTPException

from .settings import get_settings
from backend.models import User
from .scores import has_scores

from .computer_use_runs import guard
from .paper_library import papers
from .papers import summary

router = APIRouter(prefix="/computer-use", tags=["computer-use"])
DATA = Path(__file__).parent / "data"
BOARDS = DATA / "computer_use_leaderboards.json"
EXAMPLES = DATA / "computer_use_board_examples.json"
ORGS = DATA / "computer_use_orgs.json"


@router.get("/leaderboards")
def get_leaderboards(user: Optional[User] = guard) -> dict[str, Any]:
    data = json.loads(BOARDS.read_text(encoding="utf-8"))
    examples = json.loads(EXAMPLES.read_text(encoding="utf-8")) if EXAMPLES.exists() else {}
    site_papers = papers()
    for board in data["boards"]:
        extra = examples.get(board.get("bench") or board["id"], {})
        board["flow"] = extra.get("flow", "")
        bench = board.get("bench") or board["id"]
        paper = summary(bench) if bench in site_papers else {"has_pdf": False, "has_html": False, "meta": None}
        board["has_paper"], board["has_paper_html"], board["paper_meta"] = paper["has_pdf"], paper["has_html"], paper["meta"]
        board["scores"] = (board.get("bench") or board["id"]) if has_scores(board.get("bench") or board["id"]) else None
    data["orgs"] = json.loads(ORGS.read_text(encoding="utf-8"))["orgs"]  # 出品方机构名的悬停解释
    return data


def _bench_dir(bench: str) -> Path:
    if not bench.replace("-", "").replace("_", "").isalnum():
        raise HTTPException(404, "没有这个基准")
    return get_settings().projects_dir / "m2610computeruse" / "benchmarks" / bench


def _tasks_path(bench: str) -> Path:
    return _bench_dir(bench) / "tasks.json"


@lru_cache(maxsize=8)
def _load(path: str, mtime: float) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    data["by_id"] = {str(t["id"]): t for t in data["tasks"]}
    return data


def _bench_tasks(bench: str) -> dict[str, Any]:
    path = _tasks_path(bench)
    if path.exists():
        return _load(str(path), path.stat().st_mtime)
    examples = json.loads(EXAMPLES.read_text(encoding="utf-8")).get(bench, {}).get("examples", []) if EXAMPLES.exists() else []
    if not examples:
        raise HTTPException(404, "该基准没有公开题目")
    names = list(dict.fromkeys(e.get("domain") or "其他" for e in examples))
    keys = {n: f"g{i}" for i, n in enumerate(names)}
    tasks = [{**e, "id": str(i + 1), "group": keys[e.get("domain") or "其他"]} for i, e in enumerate(examples)]
    return {"bench": bench, "groups": {v: k for k, v in keys.items()}, "tasks": tasks, "note": "全部题目尚未整理，这里只有题例",
            "by_id": {t["id"]: t for t in tasks}}


@router.get("/benchmarks/{bench}/tasks")
def list_tasks(bench: str, user: Optional[User] = guard) -> dict[str, Any]:
    data = _bench_tasks(bench)
    keep = ("id", "group", "title", "instruction_zh", "extra")
    return {"groups": data.get("groups", {}), "note": data.get("note", ""),
            "tasks": [{k: t[k] for k in keep if t.get(k)} | ({} if t.get("instruction_zh") else {"instruction_zh": t.get("instruction", "")})
                      for t in data["tasks"]]}


@router.get("/benchmarks/{bench}/tasks/{task_id:path}")
def get_task(bench: str, task_id: str, user: Optional[User] = guard) -> dict[str, Any]:
    task = _bench_tasks(bench)["by_id"].get(task_id)
    if task is None:
        raise HTTPException(404, "没有这道题")
    return task
