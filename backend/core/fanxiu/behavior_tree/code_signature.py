from __future__ import annotations

import hashlib
from pathlib import Path


_REPO_ROOT = Path(__file__).resolve().parents[4]
_FANXIU_SOURCE_ROOT = _REPO_ROOT / "backend" / "core" / "fanxiu"
_AGENT_SOURCE_ROOT = _REPO_ROOT / 'backend' / 'core' / 'agents'
# Only this audited pure projection is owned by LocalFunctions in each process.
# Its stable facade and all shared providers remain fingerprinted.
_LOCAL_PROJECTION = "backend/core/fanxiu/activity/daily_activity_projection.py"

_AI_SOURCE_ROOT = _REPO_ROOT / 'backend' / 'core' / 'ai'
_OCR_SOURCE_ROOT = _REPO_ROOT / 'backend' / 'core' / 'ocr'
_OCR_SERVICE = _REPO_ROOT / 'backend' / 'core' / 'runtime' / 'ocr_service.py'


def _runtime_sources() -> list[Path]:
    # Both the Kernel and external dispatcher import the escalation boundary.
    # A transport change must not leave either process dispatching via old CLI code.
    # The Kernel caches OCR modules but imports the client lazily. A provider
    # change can otherwise pair a new client with old cached exception types.
    return sorted(path for path in [*_FANXIU_SOURCE_ROOT.rglob('*.py'),
                  *_AGENT_SOURCE_ROOT.rglob('*.py'), *_AI_SOURCE_ROOT.rglob('*.py'),
                  *_OCR_SOURCE_ROOT.rglob('*.py'), _OCR_SERVICE]
                  if path.relative_to(_REPO_ROOT).as_posix() != _LOCAL_PROJECTION)


def _digest_sources(source_paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for source_path in source_paths:
        if not source_path.is_file():
            continue
        digest.update(source_path.relative_to(_REPO_ROOT).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(source_path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def fanxiu_behavior_tree_code_signature() -> str:
    """Fingerprint the Python code loaded by the long-lived Fanxiu Kernel."""

    return _digest_sources(_runtime_sources())


def fanxiu_scheduler_code_signature() -> str:
    """Fingerprint the external Scheduler and the Fanxiu modules it imports."""

    source_paths = _runtime_sources()
    source_paths.append(_REPO_ROOT / "scripts" / "fanxiu/fanxiu_bt.py")
    return _digest_sources(source_paths)
