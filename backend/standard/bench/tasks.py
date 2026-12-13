"""Task packages are the entry point of a Bench run.

A task owns its materials, prompt and check script. Agents only reference a
task by id; nothing in this module knows about harnesses or providers, so task
packages stay independent from the agent implementation.
"""
from __future__ import annotations

import os
import re
import subprocess
import tarfile
import threading
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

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
    return task_meta_from_dir(task_dir(task_id))


def task_meta_from_dir(task_path: Path) -> dict[str, Any]:
    try:
        return yaml.safe_load((task_path / "task.yaml").read_text(encoding="utf-8")) or {}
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


def _git(args: list[str], *, check: bool = True, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        result = subprocess.run(
            ["git", "-C", str(ROOT), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, creationflags=creationflags,
        )
    except (OSError, subprocess.SubprocessError) as error:
        if check:
            raise ValueError(f"Git 不可用：{error}") from error
        return subprocess.CompletedProcess(["git", *args], 1, "", str(error))
    if check and result.returncode != 0:
        message = (result.stderr or result.stdout or "Git 命令失败").strip()
        raise ValueError(message[:300])
    return result


def _task_relative(task_id: str) -> str:
    task_dir(task_id)
    return f"benchmarks/{task_id}"


def _status_paths(output: str, relative: str) -> list[str]:
    paths: list[str] = []
    prefix = relative + "/"
    for line in output.splitlines():
        if len(line) < 4:
            continue
        path = line[3:].strip().strip('"')
        if " -> " in path:
            path = path.rsplit(" -> ", 1)[1].strip().strip('"')
        if path.startswith(prefix):
            path = path[len(prefix):]
        paths.append(path)
    return paths


def task_version(task_id: str) -> dict[str, Any]:
    """Git commit, tree and per-task sequential version for the task directory.

    ``versionNumber`` counts commits that touch ``benchmarks/<task_id>`` up to
    the task's last commit, so every task has its own ``v1``, ``v2``... order
    independent of the dataset or the repository HEAD.

    A dirty task directory cannot be run: the run must point at a committed
    prompt, materials and check script. Only ``benchmarks/<task_id>`` is
    considered, so unrelated repository edits do not block a benchmark.
    """
    relative = _task_relative(task_id)
    empty = {
        "commit": "", "commitShort": "", "tree": "", "treeShort": "",
        "headCommit": "", "headCommitShort": "", "dirty": True,
        "dirtyFiles": [], "versionNumber": 0, "versionLabel": "",
        "nextVersionLabel": "", "error": "",
    }
    try:
        status = _git(["status", "--porcelain=v1", "--untracked-files=all", "--", relative], check=False)
        if status.returncode != 0:
            raise ValueError((status.stderr or "无法读取题目 Git 状态").strip()[:300])
        head = _git(["rev-parse", "HEAD"]).stdout.strip()
        commit = _git(["log", "-1", "--format=%H", "--", relative]).stdout.strip()
        if not commit:
            raise ValueError("题目尚未纳入 Git 版本记录")
        tree = _git(["rev-parse", f"{commit}:{relative}"]).stdout.strip()
        count_text = _git(["rev-list", "--count", commit, "--", relative]).stdout.strip()
        version_number = int(count_text)
        if version_number < 1:
            raise ValueError("题目没有可用的版本序号")
    except (TypeError, ValueError) as error:
        return {**empty, "error": str(error)}
    dirty_files = _status_paths(status.stdout, relative)
    return {
        "commit": commit,
        "commitShort": commit[:12],
        "tree": tree,
        "treeShort": tree[:12],
        "headCommit": head,
        "headCommitShort": head[:12],
        "dirty": bool(dirty_files),
        "dirtyFiles": dirty_files,
        "versionNumber": version_number,
        "versionLabel": f"v{version_number}",
        "nextVersionLabel": f"v{version_number + 1}",
        "error": "",
    }


def list_task_versions() -> list[dict[str, Any]]:
    """Task cards for the panel: display title plus that task's own version.

    The task list is derived from package directories, so every row carries its
    own ``vN`` instead of one dataset- or repository-level number.
    """
    try:
        entries = sorted(TASKS_ROOT.iterdir(), key=lambda item: item.name)
    except OSError:
        return []
    rows: list[dict[str, Any]] = []
    for path in entries:
        task_path = path / "task"
        if not path.is_dir() or not task_path.is_dir() or not _TASK_ID.match(path.name):
            continue
        meta = task_meta_from_dir(task_path)
        rows.append({
            "id": path.name,
            "title": str(meta.get("title") or path.name),
            "version": task_version(path.name),
        })
    return rows


def require_clean_task(task_id: str) -> dict[str, Any]:
    version = task_version(task_id)
    if version.get("error"):
        raise ValueError(f"题目版本不可用：{version['error']}")
    if version.get("dirty"):
        files = version.get("dirtyFiles") or []
        detail = f"（{len(files)} 个文件）" if files else ""
        raise ValueError(f"题目有未提交的修改{detail}，请先 git commit 后再提交运行。")
    if not version.get("commit"):
        raise ValueError("题目没有可用的 Git 版本，请先提交题目。")
    return version


def _instruction_from_dir(task_path: Path) -> str:
    try:
        return (task_path / "instruction.md").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def default_instruction(task_id: str) -> str:
    return _instruction_from_dir(task_dir(task_id))


def committed_instruction(task_id: str) -> str:
    """Instruction from the task's last Git commit, used to mark local edits."""
    relative = _task_relative(task_id)
    commit = str(task_version(task_id).get("commit") or "")
    if not commit:
        return ""
    result = _git(["show", f"{commit}:{relative}/task/instruction.md"], check=False)
    return result.stdout.strip() if result.returncode == 0 else ""


def instruction_file(task_id: str) -> Path:
    """The prompt is part of the task package and therefore part of its version."""
    return task_dir(task_id) / "instruction.md"


def read_instruction(task_id: str) -> str:
    return _instruction_from_dir(task_dir(task_id))


def read_instruction_from_dir(task_path: Path) -> str:
    return _instruction_from_dir(task_path)


def write_instruction(task_id: str, text: str) -> str:
    cleaned = str(text or "").strip()
    if not cleaned:
        raise ValueError("任务说明不能为空")
    path = instruction_file(task_id)
    with _LOCK:
        try:
            current = path.read_text(encoding="utf-8").strip()
        except OSError:
            current = ""
        if cleaned != current:
            path.write_text(cleaned + chr(10), encoding="utf-8")
    return cleaned


def export_task_snapshot(task_id: str, version: dict[str, Any], destination: Path) -> Path:
    """Export the committed task into a run-local snapshot.

    The large source PDF is an ignored local input; it is linked separately by
    the runner. Everything that defines the prompt, materials and checker comes
    from the recorded commit so the run cannot silently use newer files.
    """
    relative = _task_relative(task_id)
    commit = str(version.get("commit") or "").strip()
    if not commit:
        raise ValueError("题目没有可用的 Git 版本")
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination / "task.tar"
    exclude_source = f":(exclude){relative}/task/environment/source"
    result = _git([
        "archive", "--format=tar", "--output", str(archive), commit,
        "--", relative, exclude_source,
    ], check=False, timeout=180)
    if result.returncode != 0:
        raise ValueError((result.stderr or "无法导出题目快照").strip()[:300])
    try:
        with tarfile.open(archive, "r:") as handle:
            handle.extractall(destination, filter="data")
    finally:
        archive.unlink(missing_ok=True)
    root = destination / "benchmarks" / task_id
    if not (root / "task").is_dir():
        raise ValueError("题目快照不完整")
    return root
