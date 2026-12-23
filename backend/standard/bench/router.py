from __future__ import annotations

import json
import os
import re
import shutil
import stat
import threading
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse

from backend.core.runtime.lingnet_combinations import canonical_model_name

from .catalog import build_catalog
from .runner import launch_run, validate_agent
from . import tasks
from .store import (
    decorate_agents, list_agents, list_runtime_runs, next_agent_id, normalize_agent,
    list_favorite_run_ids, remove_run_favorite, run_process_alive, runs_root, save_agents,
    seed_agents, set_run_favorite, stop_run_processes,
)

router = APIRouter()
ROOT = Path(__file__).resolve().parents[3]
PUBLIC_RUNS = ROOT / "frontend" / "public" / "bench" / "runs"
DIST_RUNS = ROOT / "frontend" / "dist" / "bench" / "runs"
_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_DELETE_LOCK = threading.RLock()


def _safe_run_target(root: Path, run_id: str) -> Path:
    """Resolve one run directory while rejecting traversal and symlink escapes."""
    if not _RUN_ID.fullmatch(run_id or ""):
        raise HTTPException(404, "运行不存在")
    root_resolved = root.resolve(strict=False)
    target = root / run_id
    if target.is_symlink():
        raise HTTPException(400, "运行路径无效")
    resolved = target.resolve(strict=False)
    if resolved == root_resolved or not resolved.is_relative_to(root_resolved):
        raise HTTPException(400, "运行路径无效")
    return target


def _remove_path(target: Path) -> bool:
    if not target.exists() and not target.is_symlink():
        return False
    if target.is_symlink() or target.is_file():
        target.unlink()
        return True

    def retry_after_chmod(function: Any, path: str, _error: BaseException) -> None:
        try:
            os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
        except OSError:
            pass
        function(path)

    shutil.rmtree(target, onexc=retry_after_chmod)
    return True


def _read_index_rows(path: Path) -> list[Any]:
    if not path.is_file():
        return []
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise HTTPException(500, f"运行索引读取失败：{path.name}") from error
    if not isinstance(rows, list):
        raise HTTPException(500, f"运行索引格式无效：{path.name}")
    return rows


def _remove_index_entries(path: Path, rows: list[Any], run_id: str) -> bool:
    if not path.is_file():
        return False
    remaining = [row for row in rows
                 if not (isinstance(row, dict) and str(row.get("id") or "") == run_id)]
    if len(remaining) == len(rows):
        return False
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(remaining, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temporary, path)
    # A smaller index may fall below the precompress threshold; stale sidecars
    # would otherwise keep serving the deleted entry from nginx gzip_static.
    for suffix in (".gz", ".br"):
        path.with_name(path.name + suffix).unlink(missing_ok=True)
    return True


def _refresh_dist_compression() -> None:
    if not DIST_RUNS.is_dir():
        return
    try:
        from backend.core.runtime.frontend_delta import precompress

        precompress(DIST_RUNS)
    except Exception:  # noqa: BLE001 - the uncompressed index is already updated
        pass


def _validate(agent: dict[str, Any], catalog: dict[str, Any], *, require_clean: bool = False) -> None:
    if not tasks.task_exists(str(agent.get("taskId") or "")):
        raise HTTPException(400, "Agent 必须挂在存在的任务下")
    if agent.get("harness") == "api":
        raise HTTPException(400, "API 不是可运行的 Agent Harness")
    try:
        validate_agent(agent, catalog)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    if require_clean:
        try:
            tasks.require_clean_task(str(agent.get("taskId") or ""))
        except ValueError as error:
            raise HTTPException(400, str(error)) from error


def _published_runs() -> list[dict[str, Any]]:
    try:
        rows = json.loads((PUBLIC_RUNS / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [row for row in rows if isinstance(row, dict) and row.get("id")] if isinstance(rows, list) else []


def _decorate_runs(rows: list[dict[str, Any]], catalog: dict[str, Any]) -> list[dict[str, Any]]:
    harnesses = {item["id"]: item for item in catalog.get("harnesses") or []}
    favorite_ids = list_favorite_run_ids()
    result = []
    for source in rows:
        row = {key: value for key, value in source.items() if not key.startswith("_")}
        harness = harnesses.get(str(row.get("harnessId") or ""), {})
        row["harnessLabel"] = row.get("harnessLabel") or harness.get("label") or row.get("harnessId")
        row["harnessVersion"] = row.get("harnessVersion") or harness.get("version") or ""
        row["resourceLabel"] = row.get("resourceLabel") or row.get("provider") or row.get("resourceId") or "—"
        model = str(row.get("model") or row.get("modelId") or row.get("modelLabel") or "").strip()
        row["modelLabel"] = canonical_model_name(model) if model else "—"
        row["favorite"] = str(row.get("id") or "") in favorite_ids
        result.append(row)
    result.sort(key=lambda item: str(item.get("startedAt") or ""), reverse=True)
    return result


@router.get("/catalog")
def get_catalog() -> dict[str, Any]:
    return build_catalog()


@router.get("/tasks")
def get_tasks() -> list[dict[str, Any]]:
    return tasks.list_task_versions()


@router.get("/task")
def get_task(task: str = tasks.DEFAULT_TASK_ID) -> dict[str, Any]:
    try:
        tasks.task_dir(task)
    except ValueError as error:
        raise HTTPException(404, "任务不存在") from error
    return {
        "id": task,
        "instruction": tasks.read_instruction(task),
        "defaultInstruction": tasks.committed_instruction(task) or tasks.read_instruction(task),
        "version": tasks.task_version(task),
    }


@router.get("/task/versions")
def get_task_versions(task: str = tasks.DEFAULT_TASK_ID) -> dict[str, Any]:
    if not tasks.task_exists(task):
        raise HTTPException(404, "任务不存在")
    try:
        return tasks.task_version_history(task)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@router.get("/task/diff")
def get_task_diff(
    task: str = tasks.DEFAULT_TASK_ID,
    from_version: str = Query(..., alias="from"),
    to_version: str = Query(..., alias="to"),
) -> dict[str, Any]:
    if not tasks.task_exists(task):
        raise HTTPException(404, "任务不存在")
    try:
        return tasks.task_diff(task, from_version, to_version)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@router.get("/task/files")
def get_task_files(task: str = tasks.DEFAULT_TASK_ID) -> dict[str, Any]:
    try:
        rows = tasks.package_files(task)
    except ValueError as error:
        raise HTTPException(404, str(error)) from error
    return {"taskId": task, "root": "task", "files": rows}


@router.get("/task/file")
def get_task_file(task: str = tasks.DEFAULT_TASK_ID, path: str = "") -> dict[str, Any]:
    try:
        return tasks.read_package_file(task, path)
    except ValueError as error:
        raise HTTPException(404, str(error)) from error


@router.get("/task/raw")
def get_task_raw(task: str = tasks.DEFAULT_TASK_ID, path: str = "") -> FileResponse:
    try:
        target = tasks.package_file(task, path)
    except ValueError as error:
        raise HTTPException(404, str(error)) from error
    return FileResponse(target, filename=target.name, content_disposition_type="inline",
                        headers={"Cache-Control": "no-store"})


@router.put("/task/instruction")
def save_task_instruction(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    task = str(body.get("taskId") or tasks.DEFAULT_TASK_ID)
    text = body.get("instruction")
    if not isinstance(text, str):
        raise HTTPException(400, "请提交任务说明文本")
    if len(text) > 20000:
        raise HTTPException(400, "任务说明不能超过 20000 字")
    try:
        tasks.task_dir(task)
    except ValueError as error:
        raise HTTPException(404, "任务不存在") from error
    try:
        instruction = tasks.write_instruction(task, text)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    return {
        "id": task,
        "taskId": task,
        "instruction": instruction,
        "defaultInstruction": tasks.committed_instruction(task) or instruction,
        "version": tasks.task_version(task),
    }


@router.get("/agents")
def get_agents(task: str = "") -> list[dict[str, Any]]:
    catalog = build_catalog()
    seed_agents(catalog)
    rows = decorate_agents(list_agents(), catalog)
    return [row for row in rows if not task or row.get("taskId") == task]


@router.post("/agents")
def create_agent(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    catalog = build_catalog()
    agent = normalize_agent(body)
    agent["id"] = next_agent_id()
    _validate(agent, catalog)
    rows = list_agents()
    rows.append(agent)
    save_agents(rows)
    return next(row for row in decorate_agents(rows, catalog) if row.get("id") == agent["id"])


@router.put("/agents/{agent_id}")
def update_agent(agent_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    catalog = build_catalog()
    rows = list_agents()
    index = next((index for index, row in enumerate(rows) if row.get("id") == agent_id), -1)
    if index < 0:
        raise HTTPException(404, "Agent 不存在")
    agent = normalize_agent(body, rows[index])
    agent["id"] = agent_id
    _validate(agent, catalog)
    rows[index] = agent
    save_agents(rows)
    return next(row for row in decorate_agents(rows, catalog) if row.get("id") == agent_id)


@router.delete("/agents/{agent_id}")
def delete_agent(agent_id: str) -> dict[str, Any]:
    rows = list_agents()
    remaining = [row for row in rows if row.get("id") != agent_id]
    if len(remaining) == len(rows):
        raise HTTPException(404, "Agent 不存在")
    save_agents(remaining)
    return {"deleted": agent_id}


@router.post("/agents/{agent_id}/run")
def run_agent(agent_id: str) -> dict[str, Any]:
    catalog = build_catalog()
    rows = decorate_agents(list_agents(), catalog)
    agent = next((row for row in rows if row.get("id") == agent_id), None)
    if not agent:
        raise HTTPException(404, "Agent 不存在")
    _validate(agent, catalog, require_clean=True)
    try:
        return launch_run(agent, catalog)
    except HTTPException:
        raise
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    except Exception as error:  # noqa: BLE001 - surface harness startup errors to the UI
        raise HTTPException(400, f"启动失败：{str(error)[:300]}") from error


@router.post("/runs")
def create_run(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Start one submission from a transient configuration.

    Runs are the single source of truth for a task. The UI no longer keeps a
    separate Agent directory, so the configuration is validated and passed
    straight to the runner; it is snapshotted into run metadata.
    """
    catalog = build_catalog()
    agent = {
        "id": "",
        "taskId": str(body.get("taskId") or tasks.DEFAULT_TASK_ID),
        "name": "",
        "harness": str(body.get("harness") or ""),
        "resource": str(body.get("resource") or ""),
        "model": str(body.get("model") or ""),
        "effort": str(body.get("effort") or ""),
        "maxTurns": body.get("maxTurns"),
        "maxBudgetUsd": body.get("maxBudgetUsd"),
        "maxTotalTokens": body.get("maxTotalTokens"),
    }
    _validate(agent, catalog, require_clean=True)
    try:
        return launch_run(agent, catalog)
    except HTTPException:
        raise
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    except Exception as error:  # noqa: BLE001 - surface harness startup errors to the UI
        raise HTTPException(400, f"启动失败：{str(error)[:300]}") from error


@router.get("/runs")
def get_runs() -> list[dict[str, Any]]:
    catalog = build_catalog()
    return _decorate_runs([*_published_runs(), *list_runtime_runs()], catalog)


@router.get("/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    catalog = build_catalog()
    rows = _decorate_runs([*_published_runs(), *list_runtime_runs()], catalog)
    row = next((item for item in rows if item.get("id") == run_id), None)
    if not row:
        raise HTTPException(404, "运行不存在")
    return row


@router.put("/runs/{run_id}/favorite")
def update_run_favorite(run_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Mark or unmark one run as a favorite without rewriting run artifacts."""
    if not _RUN_ID.fullmatch(run_id or ""):
        raise HTTPException(404, "运行不存在")
    favorite = body.get("favorite")
    if not isinstance(favorite, bool):
        raise HTTPException(400, "favorite 必须是布尔值")
    exists = any(str(row.get("id") or "") == run_id
                 for row in [*_published_runs(), *list_runtime_runs()])
    if not exists:
        raise HTTPException(404, "运行不存在")
    set_run_favorite(run_id, favorite)
    return {"id": run_id, "favorite": favorite}


@router.delete("/runs/{run_id}")
def delete_run(run_id: str, confirm: bool = False) -> dict[str, Any]:
    """Delete one run and every generated copy of its packaged result.

    Failed records can be removed directly; successful or still-running
    records require an explicit confirmation from the UI. The cleanup covers
    the full runtime directory (output, materials, logs, checks, source and
    harness caches), the published preview directory, the built frontend copy,
    and both run-list indexes with their compressed sidecars.
    """
    with _DELETE_LOCK:
        runtime_dir = _safe_run_target(runs_root(), run_id)
        public_dir = _safe_run_target(PUBLIC_RUNS, run_id)
        dist_dir = _safe_run_target(DIST_RUNS, run_id)

        runtime_row = next((row for row in list_runtime_runs()
                            if str(row.get("id") or "") == run_id), None)
        public_index = PUBLIC_RUNS / "index.json"
        dist_index = DIST_RUNS / "index.json"
        public_rows = _read_index_rows(public_index)
        dist_rows = _read_index_rows(dist_index)
        public_row = next((row for row in public_rows
                           if isinstance(row, dict) and str(row.get("id") or "") == run_id), None)
        dist_row = next((row for row in dist_rows
                         if isinstance(row, dict) and str(row.get("id") or "") == run_id), None)

        exists = any((runtime_row, public_row, dist_row)) or any(
            target.exists() or target.is_symlink()
            for target in (runtime_dir, public_dir, dist_dir)
        )
        if not exists:
            raise HTTPException(404, "运行不存在")

        statuses = [str(row.get("status") or "")
                    for row in (runtime_row, public_row, dist_row) if row]
        needs_confirmation = not statuses or any(status != "failed" for status in statuses)
        if needs_confirmation and not confirm:
            raise HTTPException(409, "该运行记录需要确认后才能删除")

        if runtime_row and runtime_row.get("status") == "running" and run_process_alive(runtime_row):
            stopped, remaining = stop_run_processes(runtime_dir, runtime_row)
            if not stopped:
                detail = "运行进程仍在执行，暂时无法删除"
                if remaining:
                    detail += f"（PID {', '.join(str(pid) for pid in remaining)}）"
                raise HTTPException(409, detail)

        removed: list[str] = []
        try:
            if _remove_path(runtime_dir):
                removed.append("runtime")
            if _remove_path(public_dir):
                removed.append("public")
            if _remove_path(dist_dir):
                removed.append("dist")
            if _remove_index_entries(public_index, public_rows, run_id):
                removed.append("public-index")
            dist_index_changed = _remove_index_entries(dist_index, dist_rows, run_id)
            if dist_index_changed:
                removed.append("dist-index")
            if remove_run_favorite(run_id):
                removed.append("favorite")
        except OSError as error:
            raise HTTPException(500, f"清理运行数据失败：{str(error)[:200]}") from error

        if dist_index_changed or "dist" in removed:
            _refresh_dist_compression()
        return {"deleted": run_id, "removed": removed}


@router.get("/runs/{run_id}/log", response_class=PlainTextResponse)
def get_run_log(run_id: str, tail: int = 200) -> PlainTextResponse:
    if "/" in run_id or "\\" in run_id or run_id.startswith("."):
        raise HTTPException(404, "运行不存在")
    path = runs_root() / run_id / "logs" / "agent.log"
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return PlainTextResponse("日志尚未生成。", headers={"Cache-Control": "no-store"})
    limit = max(1, min(tail, 2000))
    return PlainTextResponse("\n".join(lines[-limit:]), headers={"Cache-Control": "no-store"})


@router.get("/runs/{run_id}/{relative:path}")
def get_run_file(run_id: str, relative: str) -> FileResponse:
    if "/" in run_id or "\\" in run_id or run_id.startswith("."):
        raise HTTPException(404, "运行不存在")
    root = (runs_root() / run_id).resolve()
    target = (root / relative).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise HTTPException(404, "运行产物不存在")
    return FileResponse(target, filename=target.name, content_disposition_type="inline",
                        headers={"Cache-Control": "no-store"})
