"""Per-user UI layout preferences, stored beside navigation preferences."""

from pathlib import Path
from typing import Any

from filelock import FileLock
from pyxllib.prog import read_json_state_dict, write_json_state

from backend.core.settings import get_settings

MAX_LAYOUT_ENTRIES = 16


def _path(user_id: int) -> Path:
    return get_settings().data_dir / "layout-preferences" / f"{user_id}.json"


def read_layout_preference(user_id: int, key: str, default: Any = None) -> Any:
    path = _path(user_id)
    if not path.exists():
        return default
    with FileLock(str(path) + ".lock", timeout=5):
        return read_json_state_dict(path).get(key, default)


def write_layout_preference(user_id: int, key: str, value: Any) -> Any:
    """Replace one layout key without dropping other pages' preferences."""
    path = _path(user_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + ".lock", timeout=5):
        items = read_json_state_dict(path) if path.exists() else {}
        if key not in items and len(items) >= MAX_LAYOUT_ENTRIES:
            raise ValueError("已达到个人界面布局偏好数量上限")
        items[key] = value
        write_json_state(path, items)
    return value
