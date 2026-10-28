"""公司与岗位情报的数据目录；所有持久文件都位于 ``data_dir/job_intel``。"""
from __future__ import annotations

from pathlib import Path


def data_root() -> Path:
    """Return the module's private data directory, creating it on demand."""
    from backend.core.settings import get_settings

    root = Path(get_settings().data_dir) / "job_intel"
    root.mkdir(parents=True, exist_ok=True)
    return root


def profile_path() -> Path:
    return data_root() / "profile.json"


def sources_path() -> Path:
    return data_root() / "sources.json"


def database_path() -> Path:
    return data_root() / "job_intel.sqlite3"


def crawl_lock_path() -> Path:
    return data_root() / "crawl.lock"
