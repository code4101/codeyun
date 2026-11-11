"""成绩时间轴：一个基准历年的成绩记录（谁、哪天、多少分、出自哪篇论文），供「成绩时间轴」工具和挂了它的论文页使用。

记录由各基准的抓取脚本生成（如 scripts/learning/fetch_osworld_scores.py，每日任务自动更新），
存在 CODEHUB_DATA_DIR/learning/scores/<基准>.json；格式见脚本说明。
"""

import json
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException

from backend.core.access.feature_access_guard import require_feature_access_dependency
from .settings import get_settings
from backend.models import User

FEATURE_KEY = "paper-research.computer-use"
router = APIRouter(prefix="/scores", tags=["scores"])
guard = Depends(require_feature_access_dependency(FEATURE_KEY))


def scores_dir() -> Path:
    return get_settings().data_dir / "learning" / "scores"


def has_scores(bench: str) -> bool:
    return (scores_dir() / f"{bench}.json").exists()


@router.get("")
def list_scores(user: Optional[User] = guard) -> list[dict[str, Any]]:
    out = []
    for p in sorted(scores_dir().glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        out.append({"bench": d["bench"], "name": d["name"], "records": len(d["records"]), "fetched": d.get("fetched")})
    return out


@router.get("/{bench}")
def get_scores(bench: str, user: Optional[User] = guard) -> dict[str, Any]:
    p = scores_dir() / f"{bench}.json"
    if "/" in bench or not p.exists():
        raise HTTPException(404, "这个基准还没有成绩记录")
    return json.loads(p.read_text(encoding="utf-8"))
