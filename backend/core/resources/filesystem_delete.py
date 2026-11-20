"""File deletion policy, execution and persisted task projections.

This provider owns the existing process map and parent-process RLock. Task records
retain their original JSON path and parent/worker read-modify-replace behavior;
the lock is not cross-process coordination. Inline failures and worker partial
failures intentionally retain different behavior. HTTP adapters only delegate.

The legacy standalone worker remains a process launched by services.launcher,
not a Local Job. Importing this module launches no process and reads no records.
Shared changes require staged backend publication.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path
from threading import RLock
from typing import Any, Iterator, Optional
from uuid import uuid4

import psutil
from fastapi import HTTPException

from backend.core.settings import ROOT_DIR, get_settings
from backend.core.services.launcher import popen_service, python_service_command
from backend.core.resources.filesystem_paths import resolve_request_path, resolve_root_path

FILESYSTEM_DELETE_TASK_NAME = "filesystem_delete"


FILESYSTEM_DELETE_TASKS_STATE_FILE = "filesystem-delete-tasks.json"


_filesystem_delete_task_lock = RLock()


_filesystem_delete_processes: dict[str, subprocess.Popen] = {}


def _is_filesystem_root_path(path: Path) -> bool:
    try:
        resolved = path.resolve(strict=False)
    except Exception:
        resolved = path
    return resolved.parent == resolved


def _find_protected_repository_metadata(target_path: Path, *, recursive: bool) -> Path | None:
    """Return Git metadata that would be removed with ``target_path``."""

    try:
        resolved = target_path.resolve(strict=False)
    except Exception:
        resolved = target_path

    if any(part.casefold() == ".git" for part in resolved.parts):
        return resolved

    direct_metadata = resolved / ".git"
    if direct_metadata.exists():
        return direct_metadata

    if not recursive or not resolved.is_dir():
        return None

    try:
        for current_root, directory_names, file_names in os.walk(resolved):
            git_directory = next((name for name in directory_names if name.casefold() == ".git"), None)
            if git_directory is not None:
                return Path(current_root) / git_directory
            git_file = next((name for name in file_names if name.casefold() == ".git"), None)
            if git_file is not None:
                return Path(current_root) / git_file
    except OSError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot verify recursive delete target for Git metadata: {exc}",
        ) from exc
    return None


def delete_scoped_entry(
    root_key: Optional[str] = None,
    rel_path: str = "",
    *,
    absolute_path: str = "",
    recursive: bool = False,
    metadata: dict[str, Any] | None = None,
) -> dict:
    """Validate the target, execute inline and persist its success or failure record."""
    target_path, resolved = _resolve_deletable_entry(
        root_key,
        rel_path,
        absolute_path=absolute_path,
        recursive=recursive,
    )
    delete_record_id = _start_inline_delete_record(
        target_path,
        resolved,
        recursive=recursive,
        metadata=metadata,
    )

    try:
        _delete_path_with_permission_retry(target_path)
    except PermissionError as exc:
        _finish_inline_delete_record(delete_record_id, error=exc)
        raise HTTPException(status_code=403, detail=_format_delete_permission_error(exc)) from exc
    except OSError as exc:
        _finish_inline_delete_record(delete_record_id, error=exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        _finish_inline_delete_record(delete_record_id, error=exc)
        raise

    _finish_inline_delete_record(delete_record_id)

    return {
        "ok": True,
        "root": resolved["root"],
        "path": resolved["path"],
        "absolute_path": resolved["absolute_path"],
        "delete_record_id": delete_record_id,
    }


def _resolve_deletable_entry(
    root_key: Optional[str] = None,
    rel_path: str = "",
    *,
    absolute_path: str = "",
    recursive: bool = False,
) -> tuple[Path, dict]:
    target_path, resolved = resolve_request_path(root_key, rel_path, absolute_path=absolute_path)
    if not target_path.exists():
        raise HTTPException(status_code=404, detail="Path not found")
    if _is_filesystem_root_path(target_path):
        raise HTTPException(status_code=400, detail="Filesystem root cannot be deleted")
    if not resolved["is_absolute"] and target_path == resolve_root_path(resolved["root"]):
        raise HTTPException(status_code=400, detail="Root path cannot be deleted")
    protected_metadata = _find_protected_repository_metadata(target_path, recursive=recursive)
    if protected_metadata is not None:
        raise HTTPException(
            status_code=400,
            detail=f"Git repository metadata cannot be deleted: {protected_metadata}",
        )
    if target_path.is_dir() and not recursive:
        raise HTTPException(status_code=400, detail="Directory deletion requires recursive=true")
    permanent_library_root = _find_permanent_media_library_root(target_path)
    if permanent_library_root is not None:
        raise HTTPException(
            status_code=409,
            detail=f"第1组是永久收藏区：{permanent_library_root}",
        )

    return target_path, resolved


def _find_permanent_media_library_root(path: Path) -> Path | None:
    """Return the owning ``1、平台`` root for a permanent-library path."""

    from backend.core.plugins.extensions import plugin_values

    permanent_root_names = {name.casefold() for group in plugin_values("permanent_media_root_names") for name in group}
    resolved = path.expanduser().resolve(strict=False)
    for candidate in (resolved, *resolved.parents):
        if candidate.name.casefold() in permanent_root_names:
            return candidate
    if resolved.is_dir():
        try:
            for directory, child_names, _file_names in os.walk(
                resolved,
                onerror=lambda error: (_ for _ in ()).throw(error),
            ):
                for child_name in child_names:
                    if child_name.casefold() in permanent_root_names:
                        return Path(directory) / child_name
        except OSError as exc:
            raise HTTPException(
                status_code=409,
                detail=f"无法确认目录中的第1组永久收藏区：{resolved}",
            ) from exc
    return None


def _make_path_writable(path: str | Path) -> None:
    try:
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    except OSError:
        pass


def _delete_path_with_permission_retry(target_path: Path) -> None:
    if target_path.is_dir():
        def retry_after_chmod(function, path, excinfo):
            _make_path_writable(path)
            function(path)

        shutil.rmtree(target_path, onexc=retry_after_chmod)
        return

    try:
        target_path.unlink()
    except PermissionError:
        _make_path_writable(target_path)
        target_path.unlink()


def _format_delete_permission_error(exc: BaseException) -> str:
    return f"Permission denied. Close apps using this file or check ACL permissions: {exc}"


def _compact_task_error(error_message: Any) -> str | None:
    if not isinstance(error_message, str):
        return None
    first_line = error_message.strip().splitlines()[0] if error_message.strip() else ""
    return first_line or None


_DELETE_SCOPED_ENTRY_PROCESS_CODE = r"""
import json
import os
import pathlib
import shutil
import stat
import sys
import time
import traceback


def read_records(state_path):
    path = pathlib.Path(state_path)
    if not path.exists():
        return {}
    for attempt in range(5):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            if attempt == 4:
                return {}
            time.sleep(0.02)
    return {}


def write_records(state_path, records):
    path = pathlib.Path(state_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temp_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp_path, path)


def update_record(state_path, task_id, updates):
    records = read_records(state_path)
    record = dict(records.get(task_id) or {"id": task_id, "task_id": task_id, "name": "filesystem_delete"})
    record.setdefault("id", task_id)
    record.setdefault("task_id", task_id)
    record.setdefault("name", "filesystem_delete")
    updates["updated_at"] = time.time()
    record.update(updates)
    records[task_id] = record
    write_records(state_path, records)


def make_path_writable(path):
    try:
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    except OSError:
        pass


def format_delete_error(exc):
    if isinstance(exc, PermissionError):
        return f"Permission denied. Close apps using this file or check ACL permissions: {exc}"
    return str(exc)


def append_skipped(skipped, path, exc):
    skipped.append({"path": str(path), "error": format_delete_error(exc)})


def delete_path_with_permission_retry(target):
    skipped = []
    if target.is_dir():
        def retry_after_chmod(function, path, excinfo):
            make_path_writable(path)
            try:
                function(path)
            except Exception as retry_exc:
                append_skipped(skipped, path, retry_exc)

        try:
            shutil.rmtree(target, onexc=retry_after_chmod)
        except Exception as exc:
            if not skipped:
                raise
            append_skipped(skipped, target, exc)
        return skipped

    try:
        target.unlink()
    except PermissionError:
        make_path_writable(target)
        try:
            target.unlink()
        except Exception as retry_exc:
            append_skipped(skipped, target, retry_exc)
    except Exception as exc:
        append_skipped(skipped, target, exc)
    return skipped


def main():
    task_id, target_path, recursive_raw, state_path = sys.argv[1:5]
    try:
        target = pathlib.Path(target_path)
        from backend.core.resources.filesystem_delete import _find_permanent_media_library_root

        permanent_library_root = _find_permanent_media_library_root(target)
        if permanent_library_root is not None:
            raise RuntimeError(f"第1组是永久收藏区：{permanent_library_root}")
        if target.is_dir():
            if recursive_raw != "1":
                raise RuntimeError("Directory deletion requires recursive=true")
            skipped = delete_path_with_permission_retry(target)
        else:
            skipped = delete_path_with_permission_retry(target)
        if skipped:
            first_skipped = skipped[0]
            update_record(
                state_path,
                task_id,
                {
                    "status": "partial_failed",
                    "finished_at": time.time(),
                    "return_code": 2,
                    "error_message": f"Skipped {len(skipped)} entries; first: {first_skipped['path']}: {first_skipped['error']}",
                    "skipped_count": len(skipped),
                    "skipped_paths": skipped[:50],
                },
            )
            return
        update_record(
            state_path,
            task_id,
            {
                "status": "completed",
                "finished_at": time.time(),
                "return_code": 0,
                "error_message": None,
                "skipped_count": 0,
                "skipped_paths": [],
            },
        )
    except Exception as exc:
        update_record(
            state_path,
            task_id,
            {
                "status": "failed",
                "finished_at": time.time(),
                "return_code": 1,
                "error_message": f"{format_delete_error(exc)}\n{traceback.format_exc()}",
            },
        )
        raise


if __name__ == "__main__":
    main()
"""


def _delete_tasks_state_path() -> Path:
    settings = get_settings()
    return settings.data_dir / FILESYSTEM_DELETE_TASKS_STATE_FILE


def _read_delete_task_records_unlocked() -> dict[str, dict[str, Any]]:
    state_path = _delete_tasks_state_path()
    if not state_path.exists():
        return {}
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): value for key, value in data.items() if isinstance(value, dict)}


def _write_delete_task_records_unlocked(records: dict[str, dict[str, Any]]) -> None:
    state_path = _delete_tasks_state_path()
    state_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = state_path.with_name(f"{state_path.name}.{os.getpid()}.tmp")
    temp_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp_path, state_path)


def _read_delete_task_records() -> dict[str, dict[str, Any]]:
    with _filesystem_delete_task_lock:
        return _read_delete_task_records_unlocked()


def _update_delete_task_record(task_id: str, updates: dict[str, Any]) -> dict[str, Any]:
    with _filesystem_delete_task_lock:
        records = _read_delete_task_records_unlocked()
        record = dict(records.get(task_id) or {})
        updates["updated_at"] = time.time()
        record.update(updates)
        records[task_id] = record
        _write_delete_task_records_unlocked(records)
        return record


def _start_inline_delete_record(
    target_path: Path,
    resolved: dict[str, Any],
    *,
    recursive: bool,
    metadata: dict[str, Any] | None,
) -> str:
    record_id = uuid4().hex
    now = time.time()
    record_metadata = {
        "root": resolved["root"],
        "path": resolved["path"],
        "absolute_path": resolved["absolute_path"],
        "target_path": os.fspath(target_path),
        "entry_name": target_path.name or os.fspath(target_path),
        "recursive": bool(recursive),
        "is_directory": target_path.is_dir(),
        "execution": "inline",
    }
    record_metadata.update(dict(metadata or {}))
    _update_delete_task_record(
        record_id,
        {
            "id": record_id,
            "task_id": record_id,
            "name": FILESYSTEM_DELETE_TASK_NAME,
            "status": "running",
            "queued_at": now,
            "started_at": now,
            "finished_at": None,
            "pid": os.getpid(),
            "pid_started_at": _process_create_time(os.getpid()),
            "return_code": None,
            "skipped_count": 0,
            "skipped_paths": [],
            "error_message": None,
            "metadata": record_metadata,
        },
    )
    return record_id


def _finish_inline_delete_record(record_id: str, *, error: BaseException | None = None) -> None:
    _update_delete_task_record(
        record_id,
        {
            "status": "failed" if error is not None else "completed",
            "finished_at": time.time(),
            "return_code": 1 if error is not None else 0,
            "error_message": str(error) if error is not None else None,
        },
    )


def _process_create_time(pid: int) -> float | None:
    try:
        return float(psutil.Process(pid).create_time())
    except (psutil.NoSuchProcess, psutil.AccessDenied, ValueError):
        return None


def _delete_process_is_alive(pid: Any, pid_started_at: Any = None) -> bool:
    try:
        normalized_pid = int(pid)
    except (TypeError, ValueError):
        return False
    try:
        process = psutil.Process(normalized_pid)
        if not process.is_running() or process.status() == psutil.STATUS_ZOMBIE:
            return False
        if pid_started_at is not None:
            try:
                expected_started_at = float(pid_started_at)
            except (TypeError, ValueError):
                expected_started_at = 0.0
            if expected_started_at and abs(float(process.create_time()) - expected_started_at) > 2:
                return False
        return True
    except psutil.AccessDenied:
        return True
    except psutil.NoSuchProcess:
        return False


def _poll_known_delete_process(task_id: str) -> int | None:
    with _filesystem_delete_task_lock:
        process = _filesystem_delete_processes.get(task_id)
    if process is None:
        return None

    return_code = process.poll()
    if return_code is not None:
        with _filesystem_delete_task_lock:
            _filesystem_delete_processes.pop(task_id, None)
    return return_code


def _target_path_exists(record: dict[str, Any]) -> bool:
    metadata = dict(record.get("metadata") or {})
    target_path = str(record.get("target_path") or metadata.get("target_path") or "")
    if not target_path:
        return False
    try:
        return Path(target_path).exists()
    except OSError:
        return True


def _refresh_delete_task_record(record: dict[str, Any]) -> dict[str, Any]:
    task_id = str(record.get("id") or record.get("task_id") or "")
    if not task_id:
        return record

    latest = dict(_read_delete_task_records().get(task_id) or record)
    status = str(latest.get("status") or "unknown")
    if status not in {"pending", "running"}:
        return latest

    return_code = _poll_known_delete_process(task_id)
    refreshed = dict(_read_delete_task_records().get(task_id) or latest)
    if str(refreshed.get("status") or "unknown") not in {"pending", "running"}:
        return refreshed
    latest = refreshed
    pid = latest.get("pid")
    if _delete_process_is_alive(pid, latest.get("pid_started_at")):
        return _update_delete_task_record(
            task_id,
            {
                "status": "running",
                "started_at": latest.get("started_at") or time.time(),
            },
        )

    finished_at = latest.get("finished_at") or time.time()
    if _target_path_exists(latest):
        if int(latest.get("skipped_count") or 0) > 0 or str(latest.get("error_message") or "").startswith("Skipped "):
            return _update_delete_task_record(
                task_id,
                {
                    "status": "partial_failed",
                    "finished_at": finished_at,
                    "return_code": latest.get("return_code") if latest.get("return_code") is not None else 2,
                },
            )
        try:
            updated_age = time.time() - float(latest.get("updated_at") or 0)
        except (TypeError, ValueError):
            updated_age = 999.0
        if status == "running" and updated_age < 1.0:
            return latest
        return _update_delete_task_record(
            task_id,
            {
                "status": "failed",
                "finished_at": finished_at,
                "return_code": return_code,
                "error_message": latest.get("error_message") or "Delete process exited before reporting completion",
            },
        )

    return _update_delete_task_record(
        task_id,
        {
            "status": "completed",
            "finished_at": finished_at,
            "return_code": 0 if return_code is None else return_code,
            "error_message": None,
        },
    )


def _iter_delete_task_snapshots() -> Iterator[dict[str, Any]]:
    records = _read_delete_task_records()
    snapshots = sorted(
        records.values(),
        key=lambda item: float(item.get("queued_at") or 0),
        reverse=True,
    )
    for snapshot in snapshots:
        yield _refresh_delete_task_record(snapshot)


def _serialize_delete_task_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    metadata = dict(snapshot.get("metadata") or {})
    return {
        "id": snapshot.get("id") or "",
        "task_id": snapshot.get("task_id") or snapshot.get("id") or "",
        "name": snapshot.get("name") or "",
        "status": snapshot.get("status") or "unknown",
        "queued_at": snapshot.get("queued_at"),
        "started_at": snapshot.get("started_at"),
        "updated_at": snapshot.get("updated_at"),
        "finished_at": snapshot.get("finished_at"),
        "pid": snapshot.get("pid"),
        "pid_started_at": snapshot.get("pid_started_at"),
        "return_code": snapshot.get("return_code"),
        "skipped_count": snapshot.get("skipped_count") or 0,
        "skipped_paths": snapshot.get("skipped_paths") or [],
        "error_message": _compact_task_error(snapshot.get("error_message")),
        "metadata": metadata,
        "target_path": metadata.get("target_path") or "",
        "entry_name": metadata.get("entry_name") or "",
    }


def list_delete_task_snapshots(*, entry_id: str | None = None) -> dict:
    """Refresh task projections, preserving legacy records without an entry identifier."""
    normalized_entry_id = str(entry_id or "").strip()
    tasks: list[dict[str, Any]] = []
    for snapshot in _iter_delete_task_snapshots():
        if snapshot.get("name") != FILESYSTEM_DELETE_TASK_NAME:
            continue
        metadata = dict(snapshot.get("metadata") or {})
        if normalized_entry_id and metadata.get("entry_id") not in {normalized_entry_id, None, ""}:
            continue
        tasks.append(_serialize_delete_task_snapshot(snapshot))
    return {"tasks": tasks}


def get_delete_task_snapshot(task_id: str, *, entry_id: str | None = None) -> dict:
    """Return one visible task projection or the existing HTTP-compatible 404."""
    normalized_task_id = str(task_id or "").strip()
    if not normalized_task_id:
        raise HTTPException(status_code=404, detail="Delete task not found")

    for task in list_delete_task_snapshots(entry_id=entry_id)["tasks"]:
        if task["id"] == normalized_task_id:
            return task
    raise HTTPException(status_code=404, detail="Delete task not found")


def enqueue_delete_scoped_entry(
    root_key: Optional[str] = None,
    rel_path: str = "",
    *,
    absolute_path: str = "",
    recursive: bool = False,
    metadata: dict[str, Any] | None = None,
) -> dict:
    """Validate and launch the existing standalone worker; return its persisted task projection."""
    target_path, resolved = _resolve_deletable_entry(
        root_key,
        rel_path,
        absolute_path=absolute_path,
        recursive=recursive,
    )
    task_metadata = {
        "root": resolved["root"],
        "path": resolved["path"],
        "absolute_path": resolved["absolute_path"],
        "target_path": os.fspath(target_path),
        "entry_name": target_path.name or os.fspath(target_path),
        "recursive": bool(recursive),
        "is_directory": target_path.is_dir(),
    }
    task_metadata.update(dict(metadata or {}))
    task_id = uuid4().hex
    now = time.time()
    _update_delete_task_record(
        task_id,
        {
            "id": task_id,
            "task_id": task_id,
            "name": FILESYSTEM_DELETE_TASK_NAME,
            "status": "pending",
            "queued_at": now,
            "started_at": None,
            "finished_at": None,
            "pid": None,
            "pid_started_at": None,
            "return_code": None,
            "skipped_count": 0,
            "skipped_paths": [],
            "error_message": None,
            "metadata": task_metadata,
        },
    )
    state_path = _delete_tasks_state_path()
    command = python_service_command(
        "-c",
        _DELETE_SCOPED_ENTRY_PROCESS_CODE,
        task_id,
        os.fspath(target_path),
        "1" if recursive else "0",
        os.fspath(state_path),
        preferred_root=ROOT_DIR,
        executable=sys.executable,
    )
    try:
        process = popen_service(
            command,
            cwd=os.fspath(ROOT_DIR),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        _update_delete_task_record(
            task_id,
            {
                "status": "failed",
                "finished_at": time.time(),
                "error_message": str(exc),
            },
        )
        raise HTTPException(status_code=500, detail=f"Failed to start delete process: {exc}") from exc

    with _filesystem_delete_task_lock:
        _filesystem_delete_processes[task_id] = process
    pid_started_at = _process_create_time(process.pid)
    return_code = process.poll()
    current_record = _read_delete_task_records().get(task_id) or {}
    current_status = str(current_record.get("status") or "pending")
    if current_status in {"pending", "running"} and return_code is None:
        _update_delete_task_record(
            task_id,
            {
                "status": "running",
                "started_at": time.time(),
                "pid": process.pid,
                "pid_started_at": pid_started_at,
            },
        )
    else:
        _update_delete_task_record(
            task_id,
            {
                "pid": process.pid,
                "pid_started_at": pid_started_at,
            },
        )
    return {
        "ok": True,
        "queued": True,
        "task_id": task_id,
        "pid": process.pid,
        "task": get_delete_task_snapshot(task_id, entry_id=metadata.get("entry_id") if metadata else None),
    }
