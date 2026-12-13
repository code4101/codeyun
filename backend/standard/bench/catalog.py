"""Build the Bench agent catalog from Lingnet's shared supply resources.

The catalog is deliberately a read-only projection. It contains enough for the
UI to choose a harness, a supply resource, a model and a reasoning effort, but
it never carries API keys, base URLs or key hints. Lingnet remains the single
source of truth for compatibility; this module only reshapes its public view.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from backend.core.runtime.lingnet_combinations import canonical_model_name, combination_manager, combination_view
from backend.core.settings import get_settings

_CACHE_LOCK = threading.Lock()
_CACHE: tuple[float, dict[str, Any]] | None = None
_CACHE_SECONDS = 45

# The harness accepts these values even when the selected third-party model has
# no model-level capability entry. Known models below still narrow the choices.
_HARNESS_EFFORTS = {
    "claude-code": ["low", "medium", "high", "xhigh", "max"],
    "codex": ["low", "medium", "high", "xhigh"],
}


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _claude_capabilities() -> dict[str, Any]:
    return _read_json(Path(get_settings().data_dir) / "lingnet" / "claude-model-capabilities.json")


def _codex_capabilities() -> dict[str, Any]:
    return _read_json(Path.home() / ".codex" / "models_cache.json")


def _claude_effort(caps: dict[str, Any], model: str) -> dict[str, Any]:
    aliases = caps.get("aliases") or {}
    models = caps.get("models") or {}
    key = aliases.get(model, model)
    entry = models.get(key) or models.get(model)
    if not isinstance(entry, dict):
        return {"levels": [], "default": ""}
    levels = [str(level) for level in entry.get("efforts") or [] if level]
    return {"levels": levels, "default": ""}


def _codex_effort(caps: dict[str, Any], model: str) -> dict[str, Any]:
    for entry in caps.get("models") or []:
        if not isinstance(entry, dict) or entry.get("slug") != model:
            continue
        levels = [str(level.get("effort")) for level in entry.get("supported_reasoning_levels") or []
                  if isinstance(level, dict) and level.get("effort")]
        return {"levels": levels, "default": str(entry.get("default_reasoning_level") or "")}
    return {"levels": [], "default": ""}


def _efforts_for(harness: str, model: str, claude: dict[str, Any], codex: dict[str, Any]) -> dict[str, Any]:
    if harness == "claude-code":
        known = _claude_effort(claude, model)
        return known if known["levels"] else {"levels": _HARNESS_EFFORTS[harness], "default": ""}
    if harness == "codex":
        known = _codex_effort(codex, model)
        return known if known["levels"] else {"levels": _HARNESS_EFFORTS[harness], "default": ""}
    # OpenCode/DSH/API have no verified, model-level effort catalog here.
    # Leave the field empty instead of presenting invented choices.
    return {"levels": [], "default": ""}


def _native_account_models(harness_id: str, codex: dict[str, Any]) -> list[str]:
    """Models the signed-in official Codex account advertises to its own CLI.

    Lingnet's host view only knows models declared by API resources. The native
    account also accepts the models in the CLI's model cache, so include them
    without inventing entries for other harnesses.
    """
    if harness_id != "codex":
        return []
    return [str(entry.get("slug")) for entry in codex.get("models") or []
            if isinstance(entry, dict) and entry.get("slug")]


def _build_catalog() -> dict[str, Any]:
    view = combination_view()
    manager = combination_manager()
    claude = _claude_capabilities()
    codex = _codex_capabilities()
    raw_resources = [resource for resource in view.get("resources") or []
                     if isinstance(resource, dict) and not resource.get("disabled")]
    defaults = view.get("defaults") or {}
    harnesses: list[dict[str, Any]] = []

    for harness in view.get("harnesses") or []:
        if not isinstance(harness, dict):
            continue
        hid = str(harness.get("id") or "")
        if not hid or hid == "api":
            continue
        resources: list[dict[str, Any]] = []
        all_models: set[str] = set()
        for raw in raw_resources:
            rid = str(raw.get("id") or "")
            if not rid:
                continue
            models = [str(model) for model in raw.get("models") or [] if model]
            if rid == f"account:{hid}":
                models = list(dict.fromkeys([*models, *_native_account_models(hid, codex)]))
            compatible = list(dict.fromkeys(
                canonical_model_name(model) for model in models
                if manager.check(raw, harness, model).get("status") == "ok"
            ))
            if not compatible:
                continue
            all_models.update(compatible)
            resources.append({
                "id": rid,
                # Lingnet names the signed-in Codex account "gpt"; show which harness owns it.
                "label": f"{harness.get('label') or hid} 账号" if rid.startswith("account:") else str(raw.get("label") or rid),
                "provider": str(raw.get("provider") or ""),
                "providerLabel": str(raw.get("provider_label") or raw.get("provider") or ""),
                "models": compatible,
            })
        resources.sort(key=lambda item: (item["providerLabel"].casefold(), item["label"].casefold()))
        default_model = str(defaults.get(hid) or (resources[0]["models"][0] if resources else ""))
        if default_model and default_model not in all_models:
            default_model = resources[0]["models"][0] if resources else ""
        efforts = {model: _efforts_for(hid, model, claude, codex) for model in sorted(all_models)}
        harnesses.append({
            "id": hid,
            "label": str(harness.get("label") or hid),
            "version": str(harness.get("version") or ""),
            "installed": bool(harness.get("installed")),
            "protocols": list(harness.get("protocols") or []),
            "defaultModel": default_model,
            "resources": resources,
            "efforts": efforts,
        })

    harnesses.sort(key=lambda item: (not item["installed"], item["label"].casefold()))
    return {
        "harnesses": harnesses,
        "defaults": defaults,
        "errors": view.get("errors") or [],
    }


def build_catalog(*, force: bool = False) -> dict[str, Any]:
    """Return a short-lived read model; Lingnet's full view is not identical per request."""
    global _CACHE
    now = time.monotonic()
    with _CACHE_LOCK:
        if not force and _CACHE and now - _CACHE[0] < _CACHE_SECONDS:
            return _CACHE[1]
        value = _build_catalog()
        _CACHE = (now, value)
        return value


def catalog_by_id(catalog: dict[str, Any]) -> tuple[dict[str, Any], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Return harness/resource/model lookup tables for validation and run labels."""
    harnesses = {item["id"]: item for item in catalog.get("harnesses") or []}
    resources: dict[str, dict[str, Any]] = {}
    models: dict[str, dict[str, Any]] = {}
    for harness in harnesses.values():
        for resource in harness.get("resources") or []:
            resources[resource["id"]] = resource
            for model in resource.get("models") or []:
                models[model] = {"label": model}
    return harnesses, resources, models
