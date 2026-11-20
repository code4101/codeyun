"""Application providers and maintenance scripts must not load HTTP adapters.

Inspect syntax without importing application code. FastAPI's legacy exception
types remain allowed; HTTP adapters may also share protocol helpers or assemble
facades. Core providers also cannot depend on standard/plugin assembly: generic
plugin discovery and policy dispatch live in core.plugins. External linked
repositories retain their own contracts.
"""
from __future__ import annotations

import ast
from importlib.util import resolve_name
import os
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]


def _source_files(root: Path):
    for directory, names, files in os.walk(root, followlinks=False):
        names[:] = sorted(
            name for name in names
            if not name.startswith(".") and name not in {"__pycache__", "_compat"}
            and not (Path(directory) / name).is_symlink()
            and not getattr(Path(directory) / name, "is_junction", lambda: False)()
        )
        for name in sorted(files):
            path = Path(directory) / name
            if path.suffix == ".py" and not path.is_symlink():
                yield path


def _imports(tree: ast.AST, package: str):
    """Yield static imports and literal importlib/__import__ calls, not prose."""
    nodes = list(ast.walk(tree))
    importlib_names = {"importlib"}
    import_module_names: set[str] = set()
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
                if alias.name == "importlib":
                    importlib_names.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                module = resolve_name("." * node.level + module, package)
            yield node.lineno, module
            for alias in node.names:
                # Also cover `from backend import api` and relative equivalents.
                if alias.name != "*":
                    yield node.lineno, f"{module}.{alias.name}"
                if module == "importlib" and alias.name == "import_module":
                    import_module_names.add(alias.asname or alias.name)
    for node in nodes:
        if not isinstance(node, ast.Call):
            continue
        function = node.func
        is_import_module = (
            isinstance(function, ast.Name) and function.id in import_module_names
        ) or (
            isinstance(function, ast.Attribute) and function.attr == "import_module"
            and isinstance(function.value, ast.Name)
            and function.value.id in importlib_names
        )
        is_builtin = isinstance(function, ast.Name) and function.id == "__import__"
        if not (is_import_module or is_builtin):
            continue
        arguments = {keyword.arg: keyword.value for keyword in node.keywords}
        target = node.args[0] if node.args else arguments.get("name")
        if not isinstance(target, ast.Constant) or not isinstance(target.value, str):
            continue
        module = target.value
        if module.startswith(".") and is_import_module:
            anchor = node.args[1] if len(node.args) > 1 else arguments.get("package")
            if isinstance(anchor, ast.Constant) and isinstance(anchor.value, str):
                module = resolve_name(module, anchor.value)
            elif isinstance(anchor, ast.Name) and anchor.id == "__package__":
                module = resolve_name(module, package)
            else:
                continue  # A computed package cannot be resolved statically.
        yield node.lineno, module


def _api_dependencies(tree: ast.AST, package: str):
    return {
        (line, module) for line, module in _imports(tree, package)
        if module == "backend.api" or module.startswith("backend.api.")
    }


@pytest.mark.parametrize("source_root", ["backend/core", "backend/services", "scripts"])
def test_providers_and_scripts_do_not_import_http_adapters(source_root):
    violations = []
    for path in _source_files(REPO_ROOT / source_root):
        relative = path.relative_to(REPO_ROOT)
        package = ".".join(relative.parent.parts)
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(relative))
        violations.extend(
            f"{relative.as_posix()}:{line}: {module}"
            for line, module in sorted(_api_dependencies(tree, package))
        )
    assert not violations, (
        "Use the owning core provider; HTTP routing/authentication belongs to the caller:\n"
        + "\n".join(violations)
    )


def test_import_scan_resolves_real_edges_without_treating_prose_as_imports():
    tree = ast.parse('''
"""from backend.api import documentation_only"""
from fastapi import HTTPException
from backend.core.resources import filesystem_paths
from ...api import filesystem
from backend import api
import backend.api.routes.devices.device as device
import importlib as modules
from importlib import import_module as load_module
modules.import_module("backend.api.routes.notes.notes")
load_module("...api.auth", __package__)
load_module(name=".note_sheets", package="backend.api")
__import__("backend.api.codex")
description = "import backend.api.prose_only"
# import backend.api.comment_only
''')
    targets = {module for _, module in _api_dependencies(tree, "backend.core.example")}
    assert targets == {
        "backend.api", "backend.api.filesystem", "backend.api.routes.devices.device",
        "backend.api.routes.notes.notes", "backend.api.auth", "backend.api.note_sheets",
        "backend.api.codex",
    }


def test_core_does_not_import_host_or_plugin_assembly():
    violations = []
    for path in _source_files(REPO_ROOT / "backend/core"):
        relative = path.relative_to(REPO_ROOT)
        package = ".".join(relative.parent.parts)
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(relative))
        for line, module in _imports(tree, package):
            if any(module == root or module.startswith(root + ".")
                   for root in ("backend.plugins", "backend.standard", "backend.app")):
                violations.append(f"{relative.as_posix()}:{line}: {module}")
    assert not violations, (
        "Core must use domain providers or core.plugins infrastructure, not host assembly:\n"
        + "\n".join(sorted(set(violations)))
    )
