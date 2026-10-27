"""Canonical resource claims of task-pool work, and their conflict rules.

A claim is ``{'key': '<kind>:<scope>', 'mode': 'read'|'write'}``. Keys are
canonicalized against the task's workspace so two spellings of one file are
one resource:

- ``workspace:<ws>``      the whole checkout (default for unknown claims)
- ``dir:<ws>:<rel>``      a directory subtree
- ``file:<ws>:<rel>``     one file
- ``feature:<ws>:<name>`` a named logical feature/area inside the workspace

Canonicalization is idempotent: an already canonical claim maps to itself, so
stored proposals can be re-validated. Absolute paths (workspace and claims)
resolve ``..`` and symlinks to the real checkout before keying.

Two claims conflict when either writes and their scopes overlap: a workspace
overlaps everything in it, a directory overlaps its subtree, features overlap
only the same feature (and the workspace). Unknown kinds, escaping paths or
other workspaces' paths fall back to an exclusive workspace claim. A task
without any claim writes the whole workspace; planning text is never a lock.
"""
from __future__ import annotations

import os
import re
from pathlib import PurePosixPath, PureWindowsPath

MODES = ('read', 'write')
KINDS = ('workspace', 'dir', 'file', 'feature')


_ABSOLUTE = re.compile(r'^(?:[a-z]:)?/', re.I)


def _is_absolute(text: str) -> bool:
    return PureWindowsPath(text).is_absolute() or text.startswith('/')


def normalize_workspace(path: str) -> str:
    """Case-folded forward-slash real path; ``..`` and symlinks are resolved."""
    text = str(path or '').strip().replace('\\', '/')
    if text and _is_absolute(text):
        text = os.path.realpath(text).replace('\\', '/')
    while '//' in text:
        text = text.replace('//', '/')
    return text.rstrip('/').casefold()


def _relative(path: str, workspace: str) -> str | None:
    text = str(path or '').strip().replace('\\', '/')
    if not text:
        return None
    if _is_absolute(text):
        absolute = normalize_workspace(text)
        if absolute != workspace and not absolute.startswith(workspace + '/'):
            return None
        text = absolute[len(workspace):].lstrip('/')
    parts = []
    for part in PurePosixPath(text).parts:
        if part in {'', '.'}:
            continue
        if part == '..':
            if not parts:
                return None
            parts.pop()
            continue
        if ':' in part:
            return None  # Not a file name; would make the key ambiguous.
        parts.append(part)
    return '/'.join(parts).casefold() if parts else ''


def workspace_claim(workspace: str, mode: str = 'write') -> dict:
    return {'key': 'workspace:' + normalize_workspace(workspace), 'mode': mode}


def canonical_claim(claim, workspace: str) -> dict:
    """Canonical claim; anything not understood is an exclusive workspace claim."""
    ws = normalize_workspace(workspace)
    if isinstance(claim, str):
        claim = {'key': claim, 'mode': 'write'}
    if not isinstance(claim, dict):
        return workspace_claim(ws)
    mode = claim.get('mode') if claim.get('mode') in MODES else 'write'
    key = str(claim.get('key') or '').strip()
    kind, _, rest = key.partition(':')
    kind = kind.strip().casefold()
    if kind in {'file', 'dir', 'feature'}:
        if rest.casefold().startswith(ws + ':'):
            # Already canonical: ``<kind>:<ws>:<rel|name>``.
            rest = rest[len(ws) + 1:]
        elif kind == 'feature' and _ABSOLUTE.match(rest):
            return workspace_claim(ws)  # A canonical key of another workspace.
    if kind == 'workspace':
        target = normalize_workspace(rest) if rest else ws
        return {'key': 'workspace:' + target, 'mode': mode} if target == ws else workspace_claim(ws)
    if kind in {'file', 'dir'}:
        relative = _relative(rest, ws)
        if relative is None:
            return workspace_claim(ws)
        if not relative:
            return {'key': 'workspace:' + ws, 'mode': mode}
        return {'key': f'{kind}:{ws}:{relative}', 'mode': mode}
    if kind == 'feature':
        name = ' '.join(rest.replace(':', '-').split()).casefold()
        if name:
            return {'key': f'feature:{ws}:{name}', 'mode': mode}
    return workspace_claim(ws)


def canonical_claims(claims, workspace: str) -> list[dict]:
    """Deduplicated canonical claims; write wins over read for the same key."""
    if not claims:
        return [workspace_claim(workspace)]
    merged: dict[str, str] = {}
    for claim in claims:
        item = canonical_claim(claim, workspace)
        if merged.get(item['key']) != 'write':
            merged[item['key']] = item['mode']
    return [{'key': key, 'mode': mode} for key, mode in sorted(merged.items())]


def _split(key: str) -> tuple[str, str, str]:
    kind, _, rest = key.partition(':')
    if kind == 'workspace':
        return kind, rest, ''
    # Workspaces may contain ':' (drive letters); names and paths cannot.
    ws, _, name = rest.rpartition(':')
    return kind, ws, name


def overlaps(left: str, right: str) -> bool:
    lk, lws, lname = _split(left)
    rk, rws, rname = _split(right)
    if lws != rws:
        return False
    if lk == 'workspace' or rk == 'workspace':
        return True
    if lk == 'feature' or rk == 'feature':
        return lk == rk and lname == rname
    if lname == rname:
        return True
    if lk == 'dir' and rname.startswith(lname + '/'):
        return True
    if rk == 'dir' and lname.startswith(rname + '/'):
        return True
    return False


def conflicts(left: dict, right: dict) -> bool:
    return 'write' in {left['mode'], right['mode']} and overlaps(left['key'], right['key'])


def first_conflict(wanted: list[dict], held: list[tuple[str, dict]]) -> tuple[str, dict] | None:
    """First ``(holder_task_id, claim)`` of ``held`` conflicting with ``wanted``."""
    for holder, claim in held:
        if any(conflicts(item, claim) for item in wanted):
            return holder, claim
    return None
