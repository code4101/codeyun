"""Persistent Bench state. Agent definitions and run metadata live under the
CodeYun data directory, never in the repository or in frontend assets."""
from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.core.settings import get_settings

from .tasks import DEFAULT_TASK_ID

_AGENT_LOCK = threading.RLock()
_RUN_LOCK = threading.RLock()

# Starter agents used to be named after their full harness/model combination.
# Keep the tab and tree readable by migrating only those exact seed names.
_LEGACY_SEED_NAMES = {
    "Claude Code · DeepSeek V4 Pro": "Claude Code",
    "Codex · DeepSeek Flash": "Codex",
}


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
            exact = next((item for item in resources
                          if str(item.get("id") or "") == str(row.get("resource") or "")), None)
            if exact and model in (exact.get("models") or []):
                continue
            candidates = [item for item in resources if model in (item.get("models") or [])]
            if not candidates:
                continue
            previous = str(row.get("resource") or "")
            candidates.sort(key=lambda item: (
                not str(item.get("id") or "").startswith(previous),
                str(item.get("id") or ""),
            ))
            row["resource"] = str(candidates[0].get("id") or "")
            row["updatedAt"] = now
            changed = True
        if changed:
            save_agents(rows)
        return rows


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
            ("Claude Code", "claude-code", "custom-opencode-go", "deepseek-v4-pro"),
            ("Codex", "codex", "custom-opencode-go", "deepseek-v4.1-flash"),
        ]
        by_harness = {row["id"]: row for row in catalog.get("harnesses") or []}
        rows: list[dict[str, Any]] = []
        for name, harness, resource, model in seeds:
            item = by_harness.get(harness)
            if not item or not item.get("installed"):
                continue
            candidate = next((entry for entry in item.get("resources") or []
                              if entry["id"] == resource and model in entry.get("models", [])), None)
            if not candidate:
                continue
            rows.append({
                "id": next_agent_id(),
                "taskId": DEFAULT_TASK_ID,
                "name": name,
                "harness": harness,
                "resource": resource,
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
            rows.append(meta)
    return rows


def write_run_meta(run_dir: Path, meta: dict[str, Any]) -> None:
    with _RUN_LOCK:
        _write_json(run_dir / "meta.json", {key: value for key, value in meta.items() if not key.startswith("_")})


def new_run_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
