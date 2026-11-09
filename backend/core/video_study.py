"""Local video study assets. The transcript's seconds always refer to source media."""
from __future__ import annotations

import json
import re
from pathlib import Path

from backend.core.settings import get_settings


def study_directory(video_id: str) -> Path:
    if not re.fullmatch(r"BV[0-9A-Za-z]{10}", video_id):
        raise ValueError("无效的视频 ID")
    return get_settings().data_dir / "video-study" / video_id


def load_study(video_id: str) -> dict:
    directory = study_directory(video_id)
    media = json.loads((directory / "media.json").read_text(encoding="utf-8"))
    transcript = json.loads((directory / "subtitles.json").read_text(encoding="utf-8"))
    return {"id": video_id, "title": media["title"], "duration": media["duration"],
            "source_url": f"https://www.bilibili.com/video/{video_id}/",
            "subtitle_source": transcript["source"], "segments": transcript["segments"]}


def study_media_path(video_id: str) -> Path:
    directory = study_directory(video_id)
    media = json.loads((directory / "media.json").read_text(encoding="utf-8"))
    path = Path(media["video_path"]).resolve()
    root = directory.parent.resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise FileNotFoundError("视频文件不存在")
    return path
