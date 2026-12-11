"""Task packages are the entry point of a Bench run.

A task owns its materials, prompt and check script. Agents only reference a
task by id; nothing in this module knows about harnesses or providers, so task
packages stay independent from the agent implementation.
"""
from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any

import yaml

from backend.core.settings import get_settings

ROOT = Path(__file__).resolve().parents[3]
TASKS_ROOT = ROOT / "benchmarks"
DEFAULT_TASK_ID = "interface-patterns-reader"
_TASK_ID = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
_LOCK = threading.RLock()


def task_dir(task_id: str) -> Path:
    """Resolve one task package; reject ids that could escape the tasks root."""
    if not isinstance(task_id, str) or not _TASK_ID.match(task_id):
        raise ValueError("任务不存在")
    path = TASKS_ROOT / task_id / "task"
    if not path.is_dir():
        raise ValueError("任务不存在")
    return path


def task_exists(task_id: str) -> bool:
    try:
        task_dir(task_id)
        return True
    except ValueError:
        return False


def task_meta(task_id: str) -> dict[str, Any]:
    try:
        return yaml.safe_load((task_dir(task_id) / "task.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, ValueError, yaml.YAMLError):
        return {}


def check_script(task_id: str) -> Path:
    return task_dir(task_id) / "tests" / "check_output.py"


def default_instruction(task_id: str) -> str:
    try:
        return (task_dir(task_id) / "instruction.md").read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return ""


def instruction_file(task_id: str) -> Path:
    """User edits are stored per task under the data dir, never in the package."""
    return Path(get_settings().data_dir) / "bench" / "tasks" / task_id / "instruction.md"


def _legacy_instruction_file() -> Path:
    return Path(get_settings().data_dir) / "bench" / "task-instruction.md"


def read_instruction(task_id: str) -> str:
    path = instruction_file(task_id)
    legacy = _legacy_instruction_file()
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        text = ""
    if not text and task_id == DEFAULT_TASK_ID:
        try:
            text = legacy.read_text(encoding="utf-8").strip()
        except OSError:
            text = ""
    return text or default_instruction(task_id)


def write_instruction(task_id: str, text: str) -> str:
    """Empty input, or a copy of the packaged prompt, clears the override."""
    cleaned = str(text or "").strip()
    path = instruction_file(task_id)
    if cleaned and cleaned == default_instruction(task_id):
        cleaned = ""
    with _LOCK:
        if not cleaned:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            return default_instruction(task_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(cleaned + chr(10), encoding="utf-8")
    return cleaned
