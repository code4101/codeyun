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
_VERSION_LABEL = re.compile(r"^v?(\d+)$", re.IGNORECASE)
_DIFF_FILE_MAX_LINES = 500
_DIFF_TOTAL_MAX_LINES = 1500
_DIFF_FILE_MAX_CHARS = 80_000
_DIFF_TOTAL_MAX_CHARS = 240_000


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


def _version_commits(task_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    relative = _task_relative(task_id)
    version = task_version(task_id)
    if version.get("error"):
        raise ValueError(str(version["error"]))
    commit = str(version.get("commit") or "")
    if not commit:
        raise ValueError("题目尚未纳入 Git 版本记录")
    output = _git([
        "log", "--reverse", "--no-color", "--format=%H%x09%cI", commit, "--", relative,
    ]).stdout
    rows: list[dict[str, Any]] = []
    for line in output.splitlines():
        commit_id, separator, date = line.partition("\t")
        if not separator or not commit_id or not date:
            continue
        number = len(rows) + 1
        rows.append({
            "commit": commit_id,
            "versionNumber": number,
            "versionLabel": f"v{number}",
            "date": date,
        })
    if not rows:
        raise ValueError("题目没有可用的 Git 版本记录")
    return version, rows


def _public_version(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "versionNumber": row["versionNumber"],
        "versionLabel": row["versionLabel"],
        "date": row["date"],
    }


def task_version_history(task_id: str) -> dict[str, Any]:
    """Committed versions of one task package, newest last, without Git hashes."""
    version, rows = _version_commits(task_id)
    return {
        "taskId": task_id,
        "current": {
            "versionNumber": version["versionNumber"],
            "versionLabel": version["versionLabel"],
            "dirty": version["dirty"],
            "dirtyFiles": version["dirtyFiles"],
        },
        "versions": [_public_version(row) for row in rows],
    }


def _parse_version_number(value: str) -> int:
    match = _VERSION_LABEL.fullmatch(str(value or "").strip())
    if not match:
        raise ValueError("版本标识无效")
    number = int(match.group(1))
    if number < 1:
        raise ValueError("版本不存在")
    return number


def _unquote_diff_path(value: str) -> str:
    text = value.strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        return text[1:-1]
    return text


def _strip_diff_prefix(value: str, prefix: str) -> str:
    text = _unquote_diff_path(value)
    if text == "/dev/null":
        return ""
    return text[len(prefix):] if text.startswith(prefix) else text


def _diff_header_paths(line: str) -> tuple[str, str]:
    """Best-effort paths from ``diff --git a/... b/...`` without shell parsing."""
    rest = line[len("diff --git "):].strip()
    if not rest.startswith("a/"):
        return "", ""
    candidates: list[tuple[str, str]] = []
    index = rest.find(" b/", 2)
    while index >= 0:
        old_path = _unquote_diff_path(rest[2:index])
        new_path = _unquote_diff_path(rest[index + 3:])
        if old_path == new_path:
            return old_path, new_path
        candidates.append((old_path, new_path))
        index = rest.find(" b/", index + 1)
    return candidates[0] if candidates else ("", "")


def _binary_diff_paths(line: str) -> tuple[str, str]:
    prefix = "Binary files "
    suffix = " differ"
    if not line.startswith(prefix) or not line.endswith(suffix):
        return "", ""
    inner = line[len(prefix):-len(suffix)]
    fallback: tuple[str, str] | None = None
    index = inner.find(" and ")
    while index >= 0:
        left = inner[:index].strip()
        right = inner[index + 5:].strip()
        if (left == "/dev/null" or left.startswith("a/")) and (
            right == "/dev/null" or right.startswith("b/")
        ):
            return left, right
        if fallback is None:
            fallback = (left, right)
        index = inner.find(" and ", index + 1)
    return fallback or ("", "")


def _parse_diff_section(header: str, lines: list[str]) -> dict[str, Any]:
    old_path = ""
    new_path = ""
    rename_from = ""
    rename_to = ""
    added = False
    deleted = False
    binary = False
    hunk_index: int | None = None
    for index, line in enumerate(lines):
        if line.startswith("@@"):
            hunk_index = index
            break
        if line.startswith("new file mode "):
            added = True
        elif line.startswith("deleted file mode "):
            deleted = True
        elif line.startswith("rename from "):
            rename_from = _unquote_diff_path(line[len("rename from "):])
        elif line.startswith("rename to "):
            rename_to = _unquote_diff_path(line[len("rename to "):])
        elif line.startswith("--- "):
            old_path = _strip_diff_prefix(line[4:], "a/")
        elif line.startswith("+++ "):
            new_path = _strip_diff_prefix(line[4:], "b/")
        elif line.startswith("Binary files ") and line.endswith(" differ"):
            binary = True
            old_raw, new_raw = _binary_diff_paths(line)
            if old_raw:
                old_path = _strip_diff_prefix(old_raw, "a/")
            if new_raw:
                new_path = _strip_diff_prefix(new_raw, "b/")
    header_old, header_new = _diff_header_paths(header)
    if rename_from or rename_to:
        old_path = rename_from or old_path or header_old
        new_path = rename_to or new_path or header_new
    else:
        if not old_path and not added:
            old_path = header_old
        if not new_path and not deleted:
            new_path = header_new
    renamed = bool(rename_from or rename_to)
    if renamed:
        status = "renamed"
    elif added or (not old_path and new_path):
        status = "added"
    elif deleted or (not new_path and old_path):
        status = "deleted"
    else:
        status = "modified"
    return {
        "path": new_path or old_path,
        "oldPath": old_path if status == "renamed" and old_path != new_path else "",
        "status": status,
        "binary": binary,
        "lines": lines[hunk_index:] if hunk_index is not None else [],
    }


def _parse_task_diff(raw: str) -> tuple[list[dict[str, Any]], dict[str, int], bool]:
    sections: list[tuple[str, list[str]]] = []
    header = ""
    body: list[str] = []
    for line in raw.splitlines():
        if line.startswith("diff --git "):
            if header:
                sections.append((header, body))
            header = line
            body = []
        elif header:
            body.append(line)
    if header:
        sections.append((header, body))

    kept_lines = 0
    kept_chars = 0
    truncated = False
    files: list[dict[str, Any]] = []
    additions = 0
    deletions = 0
    binary_count = 0
    for section_header, section_lines in sections:
        parsed = _parse_diff_section(section_header, section_lines)
        if not parsed["path"]:
            continue
        patch_lines = parsed.pop("lines")
        if parsed["binary"]:
            binary_count += 1
            patch = ""
            file_truncated = False
            file_additions = 0
            file_deletions = 0
        else:
            file_additions = sum(1 for line in patch_lines if line.startswith("+"))
            file_deletions = sum(1 for line in patch_lines if line.startswith("-"))
            selected: list[str] = []
            file_chars = 0
            file_truncated = False
            for line in patch_lines:
                extra = len(line) + (1 if selected else 0)
                if (
                    len(selected) >= _DIFF_FILE_MAX_LINES
                    or file_chars + extra > _DIFF_FILE_MAX_CHARS
                    or kept_lines >= _DIFF_TOTAL_MAX_LINES
                    or kept_chars + extra > _DIFF_TOTAL_MAX_CHARS
                ):
                    file_truncated = True
                    break
                selected.append(line)
                file_chars += extra
            kept_lines += len(selected)
            kept_chars += file_chars
            patch = "\n".join(selected)
        if file_truncated:
            truncated = True
        additions += file_additions
        deletions += file_deletions
        files.append({
            **parsed,
            "additions": file_additions,
            "deletions": file_deletions,
            "patch": patch,
            "truncated": file_truncated,
        })
    summary = {
        "files": len(files),
        "additions": additions,
        "deletions": deletions,
        "binary": binary_count,
    }
    return files, summary, truncated


def task_diff(task_id: str, from_version: str, to_version: str) -> dict[str, Any]:
    """Compare two committed versions of one task package without exposing hashes."""
    relative = _task_relative(task_id)
    _version, rows = _version_commits(task_id)
    by_number = {row["versionNumber"]: row for row in rows}
    from_number = _parse_version_number(from_version)
    to_number = _parse_version_number(to_version)
    from_row = by_number.get(from_number)
    to_row = by_number.get(to_number)
    if from_row is None or to_row is None:
        raise ValueError("所选版本不存在")
    if from_number == to_number:
        files: list[dict[str, Any]] = []
        summary = {"files": 0, "additions": 0, "deletions": 0, "binary": 0}
        truncated = False
    else:
        result = _git([
            "-c", "core.quotepath=false",
            "diff", "--no-color", "--no-ext-diff", "--no-textconv",
            "--unified=3", "--find-renames", f"--relative={relative}",
            from_row["commit"], to_row["commit"], "--", relative,
        ], timeout=60)
        files, summary, truncated = _parse_task_diff(result.stdout)
    return {
        "taskId": task_id,
        "from": _public_version(from_row),
        "to": _public_version(to_row),
        "summary": summary,
        "files": files,
        "truncated": truncated,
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
