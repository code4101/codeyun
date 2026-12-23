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

from .diagnosis import FAILURE_LABELS, classify_failure, diagnose_log, failure_notes
from .tasks import DEFAULT_TASK_ID

_AGENT_LOCK = threading.RLock()
_RUN_LOCK = threading.RLock()
_FAVORITE_LOCK = threading.RLock()

# Starter agents used to be named after their full harness/model combination.
# Keep the tab and tree readable by migrating only those exact seed names.
_LEGACY_SEED_NAMES = {
    "Claude Code · DeepSeek V4 Pro": "Claude Code",
    "Codex · DeepSeek Flash": "Codex",
}

# Initial seed order only. A valid explicit selection must survive reconciliation.
_OPENCODE_GO_RESOURCES = ("custom-opencode-go-go2", "custom-opencode-go")


def bench_root() -> Path:
    return Path(get_settings().data_dir) / "bench"


def agents_file() -> Path:
    return bench_root() / "agents.json"


def runs_root() -> Path:
    return bench_root() / "runs"


def favorites_file() -> Path:
    return bench_root() / "favorites.json"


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


def switch_agent_resource(agent_id: str, expected: str, resource: str, model: str) -> None:
    """Change only the selected agent, preserving concurrent edits to other fields."""
    with _AGENT_LOCK:
        rows = list_agents()
        agent = next((row for row in rows if row['id'] == agent_id), None)
        if not agent or agent.get('resource') != expected or agent.get('model') != model:
            raise ValueError('Agent 供应或模型已变化，请重新预览')
        agent.update(resource=resource, updatedAt=datetime.now().astimezone().isoformat())
        save_agents(rows)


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


def list_favorite_run_ids() -> set[str]:
    """Favorite run ids live apart from run files so published runs can be marked too."""
    with _FAVORITE_LOCK:
        rows = _read_json(favorites_file(), [])
    if not isinstance(rows, list):
        return set()
    return {str(item).strip() for item in rows if isinstance(item, str) and item.strip()}


def set_run_favorite(run_id: str, favorite: bool) -> bool:
    with _FAVORITE_LOCK:
        ids = list_favorite_run_ids()
        if favorite:
            if run_id not in ids:
                _write_json(favorites_file(), sorted(ids | {run_id}))
        elif run_id in ids:
            _write_json(favorites_file(), sorted(ids - {run_id}))
    return favorite


def remove_run_favorite(run_id: str) -> bool:
    with _FAVORITE_LOCK:
        ids = list_favorite_run_ids()
        if run_id not in ids:
            return False
        _write_json(favorites_file(), sorted(ids - {run_id}))
        return True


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


def run_process_alive(meta: dict[str, Any]) -> bool:
    """Whether a run still has a live worker or harness process."""
    for key in ("pid", "workerPid"):
        try:
            pid = int(meta.get(key) or 0)
        except (TypeError, ValueError):
            pid = 0
        if _pid_alive(pid):
            return True
    return False


def _process_matches_run(proc: Any, run_dir: Path) -> bool:
    """Verify ownership before signalling a recorded PID that may have been reused."""
    target = str(run_dir.resolve()).replace("\\", "/").rstrip("/").lower()
    if not target:
        return False
    try:
        cmdline = " ".join(str(part) for part in proc.cmdline()).replace("\\", "/").lower()
        if target in cmdline:
            return True
    except Exception:  # noqa: BLE001 - access to another process may be denied
        pass
    try:
        cwd = str(proc.cwd()).replace("\\", "/").rstrip("/").lower()
        if cwd == target or cwd.startswith(target + "/"):
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


def stop_run_processes(run_dir: Path, meta: dict[str, Any]) -> tuple[bool, list[int]]:
    """Terminate only processes proven to belong to this run directory.

    The detached worker owns the harness process, so children are included in
    the shutdown. Returns ``(stopped, remaining_pids)``; a stale PID that has
    been reused by another process is ignored instead of being signalled.
    """
    recorded: list[int] = []
    for key in ("workerPid", "pid"):
        try:
            pid = int(meta.get(key) or 0)
        except (TypeError, ValueError):
            pid = 0
        if pid > 0:
            recorded.append(pid)
    if not recorded:
        return True, []
    try:
        import psutil
    except ImportError:
        return False, recorded

    targets: dict[int, Any] = {}
    for pid in recorded:
        try:
            proc = psutil.Process(pid)
        except psutil.Error:
            continue
        try:
            if not proc.is_running() or not _process_matches_run(proc, run_dir):
                continue
        except psutil.Error:
            continue
        targets.setdefault(proc.pid, proc)
        try:
            for child in proc.children(recursive=True):
                targets.setdefault(child.pid, child)
        except psutil.Error:
            pass
    if not targets:
        return True, []

    processes = list(targets.values())
    for proc in processes:
        try:
            proc.terminate()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(processes, timeout=3)
    for proc in alive:
        try:
            proc.kill()
        except psutil.Error:
            pass
    if alive:
        _, alive = psutil.wait_procs(alive, timeout=3)
    remaining: list[int] = []
    for proc in alive:
        try:
            if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE:
                remaining.append(proc.pid)
        except psutil.Error:
            pass
    return not remaining, remaining


_DIAGNOSTIC_KINDS = {"harness", "upstream", "quota", "auth", "model"}
_GENERIC_FAILURE_NOTES = (
    "Harness 未正常结束。",
    "",
    "运行中断：Harness 进程已退出，未完成收尾。",
)


def _read_finished_values(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            key, separator, value = line.partition("=")
            if separator:
                values[key.strip()] = value.strip()
    except OSError:
        return {}
    return values


def _split_diagnosis_notes(notes: str) -> tuple[str, str]:
    """Return the kind evidenced by a formatted note and its raw message."""
    text = notes.strip()
    for kind, label in FAILURE_LABELS.items():
        for separator in ("：", ":"):
            prefix = f"{label}{separator}"
            if text.startswith(prefix):
                return kind, text[len(prefix):].strip()
    return "", text


def _normalize_failed_record(run_dir: Path, meta: dict[str, Any]) -> dict[str, Any]:
    """Repair legacy generic and misclassified failure metadata in place."""
    notes = str(meta.get("notes") or "").strip()
    stored = str(meta.get("failureKind") or "").strip()
    changed = False
    if not stored and notes in _GENERIC_FAILURE_NOTES:
        diagnosis = diagnose_log(
            run_dir / "logs" / "agent.log",
            interrupted=notes.startswith("运行中断"),
        )
        if diagnosis:
            meta.update({"notes": diagnosis["notes"], "failureKind": diagnosis["kind"]})
            changed = True
        elif notes.startswith("运行中断"):
            meta["failureKind"] = "interrupted"
            changed = True
        else:
            meta["failureKind"] = "harness"
            changed = True
    elif not stored and notes.startswith("运行完成，但结构检查未通过"):
        meta["failureKind"] = "check"
        changed = True
    elif stored == "harness" and notes.startswith("Harness 未正常结束"):
        diagnosis = diagnose_log(run_dir / "logs" / "agent.log")
        if diagnosis and diagnosis["kind"] != "harness":
            meta.update({"notes": diagnosis["notes"], "failureKind": diagnosis["kind"]})
            changed = True
    elif notes and (stored in _DIAGNOSTIC_KINDS or not stored):
        label_kind, message = _split_diagnosis_notes(notes)
        if message and (label_kind in _DIAGNOSTIC_KINDS or stored in _DIAGNOSTIC_KINDS):
            derived = classify_failure(message)
            replace = (
                (stored == "harness" and derived != "harness")
                or (stored in _DIAGNOSTIC_KINDS and derived not in ("harness", stored))
            )
            if replace:
                meta["failureKind"] = derived
                meta["notes"] = failure_notes(derived, message)
                changed = True
            elif not stored and label_kind:
                derived_kind = derived if derived != "harness" else label_kind
                meta["failureKind"] = derived_kind
                changed = True
    if changed:
        write_run_meta(run_dir, meta)
    return meta


def _recover_from_finished(run_dir: Path, meta: dict[str, Any], finished: Path) -> dict[str, Any]:
    values = _read_finished_values(finished)
    completed = values.get("checkPassed") == "true"
    notes = str(values.get("notes") or "").strip()
    failure_kind = str(values.get("failureKind") or "").strip()
    if not completed and not failure_kind:
        if values.get("timedOut") == "true":
            failure_kind = "timeout"
        elif values.get("exit", "0") != "0":
            diagnosis = diagnose_log(run_dir / "logs" / "agent.log")
            if diagnosis:
                failure_kind = diagnosis["kind"]
                notes = notes or diagnosis["notes"]
            else:
                failure_kind = "harness"
                notes = notes or f"Harness 未正常结束（退出码 {values.get('exit') or '未知'}）。"
        else:
            failure_kind = "check"
    if not notes:
        if completed:
            notes = "运行完成，已通过结构检查。"
        elif failure_kind == "timeout":
            notes = "运行超时。"
        elif failure_kind == "budget":
            notes = "运行预算已用尽。"
        elif failure_kind == "check":
            notes = "运行完成，但结构检查未通过。"
        else:
            notes = "Harness 未正常结束。"
    meta.update({
        "status": "success" if completed else "failed",
        "outputUrl": f"/api/bench/runs/{meta['id']}/output/index.html" if completed else "",
        "notes": notes,
    })
    if completed:
        meta.pop("failureKind", None)
    elif failure_kind:
        meta["failureKind"] = failure_kind
    for key in ("durationMs", "attempts", "retryCount"):
        raw = values.get(key, "")
        if raw.isdigit():
            meta[key] = int(raw)
    raw_check = values.get("check", "")
    if raw_check:
        try:
            parsed_check = json.loads(raw_check)
        except ValueError:
            parsed_check = None
        if isinstance(parsed_check, dict):
            meta["check"] = parsed_check
    write_run_meta(run_dir, meta)
    return meta


def _reconcile_interrupted_run(run_dir: Path, meta: dict[str, Any]) -> dict[str, Any]:
    """Close runs whose in-process finalizer died with the backend.

    The launcher finalizes a run from a daemon thread. If the backend restarts
    mid-run that thread disappears and meta.json would stay "running" forever.
    A recorded process that is gone and a log quiet for three minutes is enough
    to mark the run interrupted; the evidence directory stays untouched.
    """
    finished = run_dir / "logs" / "finished.txt"
    if meta.get("status") != "running":
        if meta.get("status") == "failed":
            notes = str(meta.get("notes") or "").strip()
            if finished.is_file() and notes in _GENERIC_FAILURE_NOTES and not meta.get("failureKind"):
                return _recover_from_finished(run_dir, meta, finished)
            return _normalize_failed_record(run_dir, meta)
        return meta

    if finished.is_file():
        return _recover_from_finished(run_dir, meta, finished)

    log = run_dir / "logs" / "agent.log"
    touched = [log.stat().st_mtime if log.exists() else 0.0]
    meta_file = run_dir / "meta.json"
    if meta_file.exists():
        touched.append(meta_file.stat().st_mtime)
    quiet_seconds = time.time() - max(touched)
    alive = run_process_alive(meta)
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
