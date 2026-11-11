"""论文库：站里所有能读的论文统一按论文 id 登记，各篇的文件放在同一种目录结构里。

两个来源：
- 榜单论文：computer_use_leaderboards.json 里带 arXiv 链接的榜，id 是基准（榜的 bench，缺省为榜 id），
  文件在项目目录 m2610computeruse/benchmarks/<基准>/；
- 论文库合集：data/paper_library.json 按合集（如 DeepSeek）登记 id 和 arXiv 号，文件在运行数据目录 paper-library/<id>/。

每篇的目录下都是 sources/：paper.pdf、paper.meta.json（fetch_papers.py）、paper_html/（paper_html.py、paper_refs.py）、
paper_metrics.json（paper_metrics.py）、paper_chat/（读论文会话的工作目录）。脚本和接口都只经 paper_dir(id) 取目录。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .settings import get_settings

DATA = Path(__file__).parent / "data"
BOARDS = DATA / "computer_use_leaderboards.json"
LIBRARY = DATA / "paper_library.json"
ARXIV_RE = re.compile(r"arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5})")
BOARD_COLLECTION = {"id": "computer-use", "name": "Computer Use 榜单", "desc": "Computer Use / Browser Use 公开榜单所依据的基准论文。"}


class UnknownPaper(KeyError):
    pass


def collections() -> list[dict[str, Any]]:
    """全部合集，每个带 papers: [{id, arxiv, topic?, board?}]；榜单论文合成一个合集放在最后。"""
    lib = json.loads(LIBRARY.read_text(encoding="utf-8"))["collections"]
    boards: dict[str, dict[str, Any]] = {}
    for b in json.loads(BOARDS.read_text(encoding="utf-8"))["boards"]:
        m = ARXIV_RE.search(b.get("paper") or "")
        if m:
            boards.setdefault(b.get("bench") or b["id"], {"id": b.get("bench") or b["id"], "arxiv": m.group(1), "board": b["id"], "topic": b.get("name", "")})
    return [*lib, {**BOARD_COLLECTION, "papers": list(boards.values())}]


def papers() -> dict[str, dict[str, Any]]:
    """论文 id → {arxiv, collection, board?, topic?}，按合集顺序。"""
    out: dict[str, dict[str, Any]] = {}
    for c in collections():
        for p in c["papers"]:
            out.setdefault(p["id"], {**p, "collection": c["id"]})
    return out


def paper_dir(key: str) -> Path:
    """一篇论文的目录（其下是 sources/）。榜单论文在项目目录 m2610computeruse，论文库合集的在运行数据目录。"""
    p = papers().get(key) if re.fullmatch(r"[\w-]+", key or "") else None
    if p is None:
        raise UnknownPaper(key)
    if p["collection"] == BOARD_COLLECTION["id"]:
        return get_settings().projects_dir / "m2610computeruse" / "benchmarks" / key
    return get_settings().data_dir / "paper-library" / key


def key_by_arxiv() -> dict[str, str]:
    """arXiv 号 → 论文 id（参考文献正好是站里某篇时，链到那篇的阅读页）。"""
    return {p["arxiv"]: k for k, p in papers().items()}
