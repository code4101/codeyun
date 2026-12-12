"""Task packages are the entry point of a Bench run.

A task owns its materials, prompt and check script. Agents only reference a
task by id; nothing in this module knows about harnesses or providers, so task
packages stay independent from the agent implementation.
"""
from __future__ import annotations

import os
import re
import threading
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from backend.core.settings import get_settings

ROOT = Path(__file__).resolve().parents[3]
TASKS_ROOT = ROOT / "benchmarks"
DEFAULT_TASK_ID = "interface-patterns-reader"
_TASK_ID = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
_LOCK = threading.RLock()

TEXT_SUFFIXES = {
    ".bash", ".c", ".cfg", ".cpp", ".css", ".csv", ".go", ".h", ".htm", ".html",
    ".ini", ".java", ".js", ".json", ".jsx", ".md", ".markdown", ".mjs", ".py",
    ".rb", ".rs", ".sh", ".sql", ".toml", ".ts", ".tsx", ".txt", ".xml", ".yaml",
    ".yml",
}
IMAGE_SUFFIXES = {".gif", ".jpeg", ".jpg", ".png", ".svg", ".webp"}
TEXT_NAMES = {"Dockerfile", "Makefile", "README", "LICENSE"}
SKIP_NAMES = {"__pycache__", ".DS_Store", "Thumbs.db"}
MAX_PACKAGE_FILES = 2000
MAX_PREVIEW_BYTES = 512 * 1024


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


def _file_kind(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        return "image"
    if suffix == ".pdf":
        return "pdf"
    if suffix in TEXT_SUFFIXES or path.name in TEXT_NAMES:
        return "text"
    return "binary"


def package_files(task_id: str) -> list[dict[str, Any]]:
    """List the task package without following symlinks or entering tool caches."""
    root = task_dir(task_id)
    rows: list[dict[str, Any]] = []
    for current, dirs, files in os.walk(root, followlinks=False):
        base = Path(current)
        dirs[:] = sorted(
            name for name in dirs
            if name not in SKIP_NAMES and not name.startswith(".") and not (base / name).is_symlink()
        )
        for name in dirs:
            path = base / name
            rows.append({
                "path": path.relative_to(root).as_posix(),
                "name": name,
                "kind": "dir",
                "size": 0,
            })
        for name in sorted(files):
            if name in SKIP_NAMES or name.startswith("."):
                continue
            path = base / name
            if path.is_symlink() or not path.is_file():
                continue
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            rows.append({
                "path": path.relative_to(root).as_posix(),
                "name": name,
                "kind": _file_kind(path),
                "size": size,
            })
        if len(rows) >= MAX_PACKAGE_FILES:
            break
    rows.sort(key=lambda row: str(row["path"]).lower())
    return rows[:MAX_PACKAGE_FILES]


def package_file(task_id: str, relative: str) -> Path:
    """Resolve one package file, rejecting absolute paths, traversal and symlinks."""
    root = task_dir(task_id).resolve()
    raw = str(relative or "").replace("\\", "/").strip()
    if not raw or raw.startswith("/") or any(part == ".." for part in raw.split("/")):
        raise ValueError("任务文件不存在")
    target = (root / PurePosixPath(raw)).resolve()
    if not target.is_relative_to(root) or target.is_symlink() or not target.is_file():
        raise ValueError("任务文件不存在")
    return target


def read_package_file(task_id: str, relative: str) -> dict[str, Any]:
    target = package_file(task_id, relative)
    try:
        size = target.stat().st_size
    except OSError:
        raise ValueError("任务文件不存在") from None
    kind = _file_kind(target)
    if kind != "text":
        return {"path": relative, "size": size, "kind": kind, "text": "", "truncated": False}
    with target.open("rb") as handle:
        data = handle.read(MAX_PREVIEW_BYTES + 1)
    if b"\x00" in data[:8192]:
        return {"path": relative, "size": size, "kind": "binary", "text": "", "truncated": False}
    return {
        "path": relative,
        "size": size,
        "kind": "text",
        "text": data[:MAX_PREVIEW_BYTES].decode("utf-8", "replace"),
        "truncated": size > MAX_PREVIEW_BYTES,
    }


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
