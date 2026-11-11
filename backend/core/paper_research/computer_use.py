"""Computer Use 数据：甲方外发的「Computer use数据采集」需求文档，页面直接预览 Word 原件。

原文不进源码：docx 原件放项目目录 <projects_dir>/m2610computeruse/sources/，本接口取最新一份「*需求文档*.docx」。
对方发来修订版时把新 docx 放进去即可。
"""

from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from backend.core.access.feature_access_guard import require_feature_access_dependency
from .settings import get_settings
from backend.models import User

FEATURE_KEY = "paper-research.computer-use"
PROJECT_FOLDER = "m2610computeruse"

router = APIRouter(prefix="/computer-use", tags=["computer-use"])


def sources_dir() -> Path:
    return get_settings().projects_dir / PROJECT_FOLDER / "sources"


def latest_spec() -> Optional[Path]:
    # 文件名带日期（…-需求文档-20261030.docx），按名字取最新一版
    files = sorted(sources_dir().glob("*需求文档*.docx"))
    return files[-1] if files else None


def _spec_or_404() -> Path:
    path = latest_spec()
    if path is None:
        raise HTTPException(status_code=404, detail=f"项目目录里还没有需求文档：把甲方的 Word 原件放进 {sources_dir()}")
    return path


@router.get("")
def get_computer_use(
    user: Optional[User] = Depends(require_feature_access_dependency(FEATURE_KEY)),
) -> dict[str, Any]:
    path = _spec_or_404()
    return {"source": path.name, "updated_at": datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")}


@router.get("/word")
def download_word(
    user: Optional[User] = Depends(require_feature_access_dependency(FEATURE_KEY)),
) -> FileResponse:
    """需求文档 Word 原件，页面预览和下载都用它。"""
    path = _spec_or_404()
    return FileResponse(path, filename=path.name, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
