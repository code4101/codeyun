"""Persistent Bench state. Agent definitions and run metadata live under the
CodeYun data directory, never in the repository or in frontend assets."""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.core.settings import get_settings

from .diagnosis import diagnose_log
from .tasks import DEFAULT_TASK_ID

_AGENT_LOCK = threading.RLock()
_RUN_LOCK = threading.RLock()

# Starter agents used to be named after their full harness/model combination.
# Keep the tab and tree readable by migrating only those exact seed names.
_LEGACY_SEED_NAMES = {
    "Claude Code · DeepSeek V4 Pro": "Claude Code",
    "Codex · DeepSeek Flash": "Codex",
}

# OpenCode Go1 (Google) is retired from automations; Go2 (GitHub) is the active
# credential. Keep Go1 as a fallback for hosts that have not configured Go2.
_OPENCODE_GO_RESOURCES = ("custom-opencode-go-go2", "custom-opencode-go")


def bench_root() -> Path:
    return Path(get_settings().data_dir) / "bench"


def agents_file() -> Path:
    return bench_root() / "agents.json"


def runs_root() -> Path:
    return bench_root() / "runs"


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temporary, path)


def _read_json(path: Path, fallback: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback


def list_agents(task_id: str = "") -> list[dict[str, Any]]:
    with _AGENT_LOCK:
        rows = _read_json(agents_file(), [])
        items = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
        # Agents belong to a task; records created before the field default to the first task.
        for row in items:
            row.setdefault("taskId", DEFAULT_TASK_ID)
        if task_id:
            return [row for row in items if row.get("taskId") == task_id]
        return items


def save_agents(rows: list[dict[str, Any]]) -> None:
    with _AGENT_LOCK:
        _write_json(agents_file(), rows)


def _migrate_seed_names() -> None:
    rows = list_agents()
    changed = False
    now = datetime.now().astimezone().isoformat()
    for row in rows:
        replacement = _LEGACY_SEED_NAMES.get(str(row.get("name") or ""))
        if replacement:
            row["name"] = replacement
            row["updatedAt"] = now
            changed = True
    if changed:
        save_agents(rows)


def reconcile_agents(catalog: dict[str, Any]) -> list[dict[str, Any]]:
    """Repair Agent records whose supply resource was renamed upstream.

    Lingnet resource ids are not stable across catalog rebuilds (for example
    ``custom-opencode-go`` became ``custom-opencode-go-go1``). An Agent is
    still valid when its model exists on another resource of the same
    harness, so move it to the first matching resource instead of leaving the
    UI with an empty model list. Never guess a different model.
    """
    with _AGENT_LOCK:
        rows = list_agents()
        harnesses = {str(item.get("id") or ""): item for item in catalog.get("harnesses") or []}
        changed = False
        now = datetime.now().astimezone().isoformat()
        for row in rows:
            harness = harnesses.get(str(row.get("harness") or ""))
            if not harness:
                continue
            resources = harness.get("resources") or []
            model = str(row.get("model") or "")
            previous = str(row.get("resource") or "")
            if previous == _OPENCODE_GO_RESOURCES[-1]:
                migrated = next((item for item in resources
                                 if str(item.get("id") or "") == _OPENCODE_GO_RESOURCES[0]
                                 and model in (item.get("models") or [])), None)
                if migrated:
                    row["resource"] = _OPENCODE_GO_RESOURCES[0]
                    row["updatedAt"] = now
                    changed = True
                    continue
            exact = next((item for item in resources
                          if str(item.get("id") or "") == previous), None)
            if exact and model in (exact.get("models") or []):
                continue
            candidates = [item for item in resources if model in (item.get("models") or [])]
            if not candidates:
                continue
            candidates.sort(key=lambda item: (
                not str(item.get("id") or "").startswith(previous),
                _OPENCODE_GO_RESOURCES.index(str(item.get("id") or ""))
                if str(item.get("id") or "") in _OPENCODE_GO_RESOURCES else len(_OPENCODE_GO_RESOURCES),
                str(item.get("id") or ""),
            ))
            row["resource"] = str(candidates[0].get("id") or "")
            row["updatedAt"] = now
            changed = True
        if changed:
            save_agents(rows)
        return rows


def decorate_agents(rows: list[dict[str, Any]], catalog: dict[str, Any]) -> list[dict[str, Any]]:
    """Attach a display name without inventing a stored nickname.

    An empty nickname is valid. Its display name falls back to the Harness
    label, with a numeric suffix only when another Agent in the same task
    already uses that name. The raw ``name`` stays empty so the editor can
    keep showing the default as a gray placeholder.
    """
    harnesses = {str(item.get("id") or ""): item for item in catalog.get("harnesses") or []}
    used: dict[str, set[str]] = {}
    prepared: list[tuple[dict[str, Any], str]] = []
    # Reserve explicit nicknames first so a blank Agent that appears earlier in
    # the list cannot take a name another Agent already chose.
    for source in rows:
        row = dict(source)
        task_id = str(row.get("taskId") or DEFAULT_TASK_ID)
        display = str(row.get("name") or "").strip()
        if display:
            used.setdefault(task_id, set()).add(display)
        prepared.append((row, display))
    result: list[dict[str, Any]] = []
    for row, display in prepared:
        task_id = str(row.get("taskId") or DEFAULT_TASK_ID)
        if not display:
            harness = harnesses.get(str(row.get("harness") or ""))
            base = str((harness or {}).get("label") or row.get("harness") or "Agent").strip() or "Agent"
            names = used.setdefault(task_id, set())
            display = base
            index = 2
            while display in names:
                display = f"{base} {index}"
                index += 1
            names.add(display)
        row["displayName"] = display
        result.append(row)
    return result


def next_agent_id() -> str:
    return "agent-" + uuid.uuid4().hex[:10]


def normalize_agent(body: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, Any]:
    now = datetime.now().astimezone().isoformat()
    base = dict(existing or {})
    for key in ("taskId", "name", "harness", "resource", "model", "effort"):
        if key in body:
            base[key] = str(body.get(key) or "").strip()
    base["taskId"] = str(base.get("taskId") or DEFAULT_TASK_ID).strip() or DEFAULT_TASK_ID
    base["name"] = str(base.get("name") or "").strip()
    base["harness"] = str(base.get("harness") or "").strip()
    base["resource"] = str(base.get("resource") or "").strip()
    base["model"] = str(base.get("model") or "").strip()
    base["effort"] = str(base.get("effort") or "").strip()
    base.setdefault("createdAt", now)
    base["updatedAt"] = now
    return base


def seed_agents(catalog: dict[str, Any]) -> list[dict[str, Any]]:
    """Create two real starter configurations once; users can rename or delete them."""
    with _AGENT_LOCK:
        if agents_file().exists():
            _migrate_seed_names()
            return reconcile_agents(catalog)
        seeds = [
            ("Claude Code", "claude-code", _OPENCODE_GO_RESOURCES, "deepseek-v4-pro"),
            ("Codex", "codex", _OPENCODE_GO_RESOURCES, "deepseek-v4.1-flash"),
        ]
        by_harness = {row["id"]: row for row in catalog.get("harnesses") or []}
        rows: list[dict[str, Any]] = []
        for name, harness, resource_ids, model in seeds:
            item = by_harness.get(harness)
            if not item or not item.get("installed"):
                continue
            candidate = next((entry for resource_id in resource_ids
                              for entry in item.get("resources") or []
                              if entry["id"] == resource_id and model in entry.get("models", [])), None)
            if not candidate:
                continue
            rows.append({
                "id": next_agent_id(),
                "taskId": DEFAULT_TASK_ID,
                "name": name,
                "harness": harness,
                "resource": candidate["id"],
                "model": model,
                "effort": "",
                "createdAt": datetime.now().astimezone().isoformat(),
                "updatedAt": datetime.now().astimezone().isoformat(),
            })
        save_agents(rows)
        return rows


def list_runtime_runs() -> list[dict[str, Any]]:
    root = runs_root()
    if not root.exists():
        return []
    rows: list[dict[str, Any]] = []
    for path in sorted(root.glob("*/meta.json"), key=lambda item: item.stat().st_mtime, reverse=True):
        meta = _read_json(path, {})
        if isinstance(meta, dict) and meta.get("id"):
            rows.append(_reconcile_interrupted_run(path.parent, meta))
    return rows


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        if os.name == "nt":
            result = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                capture_output=True, text=True, timeout=10,
            )
            return str(pid) in (result.stdout or "")
        os.kill(pid, 0)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def _reconcile_interrupted_run(run_dir: Path, meta: dict[str, Any]) -> dict[str, Any]:
    """Close runs whose in-process finalizer died with the backend.

    The launcher finalizes a run from a daemon thread. If the backend restarts
    mid-run that thread disappears and meta.json would stay "running" forever.
    A recorded process that is gone and a log quiet for three minutes is enough
    to mark the run interrupted; the evidence directory stays untouched.
    """
    if meta.get("status") != "running":
        notes = str(meta.get("notes") or "")
        generic = ("Harness 未正常结束。", "", "运行中断：Harness 进程已退出，未完成收尾。")
        if meta.get("status") == "failed" and notes in generic and not meta.get("failureKind"):
            diagnosis = diagnose_log(run_dir / "logs" / "agent.log", interrupted=notes.startswith("运行中断"))
            if diagnosis:
                meta.update({"notes": diagnosis["notes"], "failureKind": diagnosis["kind"]})
                write_run_meta(run_dir, meta)
        return meta

    finished = run_dir / "logs" / "finished.txt"
    if finished.is_file():
        values: dict[str, str] = {}
        try:
            for line in finished.read_text(encoding="utf-8").splitlines():
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip()
        except OSError:
            values = {}
        completed = values.get("checkPassed") == "true"
        meta.update({
            "status": "success" if completed else "failed",
            "outputUrl": f"/api/bench/runs/{meta['id']}/output/index.html" if completed else "",
            "notes": "运行完成，已通过结构检查。" if completed else "运行完成，但结构检查未通过。",
        })
        if values.get("durationMs", "").isdigit():
            meta["durationMs"] = int(values["durationMs"])
        write_run_meta(run_dir, meta)
        return meta

    log = run_dir / "logs" / "agent.log"
    touched = [log.stat().st_mtime if log.exists() else 0.0]
    meta_file = run_dir / "meta.json"
    if meta_file.exists():
        touched.append(meta_file.stat().st_mtime)
    quiet_seconds = time.time() - max(touched)
    alive = any(_pid_alive(int(meta.get(key) or 0)) for key in ("pid", "workerPid"))
    if quiet_seconds < 180 or alive:
        return meta

    started = str(meta.get("startedAt") or "")
    duration_ms = 0
    if started:
        try:
            duration_ms = max(0, int((datetime.now().astimezone() - datetime.fromisoformat(started)).total_seconds() * 1000))
        except ValueError:
            duration_ms = 0
    diagnosis = diagnose_log(log, interrupted=True)
    meta.update({
        "status": "failed",
        "durationMs": duration_ms,
        "outputUrl": "",
        "notes": diagnosis["notes"] if diagnosis else "运行中断：Harness 进程已退出，未完成收尾。",
        "failureKind": diagnosis["kind"] if diagnosis else "interrupted",
    })
    write_run_meta(run_dir, meta)
    return meta


def write_run_meta(run_dir: Path, meta: dict[str, Any]) -> None:
    with _RUN_LOCK:
        _write_json(run_dir / "meta.json", {key: value for key, value in meta.items() if not key.startswith("_")})


def new_run_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
