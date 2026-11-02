"""Independent service ownership outlives the writer that requested startup.

PID plus creation time prevents stale registrations protecting a reused PID.
Registration and cleanup share one lock, including process creation, so a
writer timeout cannot race a service's publication. Services retain their own
normal shutdown API; this registry grants no game or writer permissions.
"""
from __future__ import annotations

import json
from pathlib import Path

import psutil
from filelock import FileLock

from backend.core.temp_paths import codeyun_temp_root


def _path(path):
    return Path(path) if path is not None else codeyun_temp_root('service-ownership') / 'processes.json'


def _live(row):
    try:
        return abs(psutil.Process(row['pid']).create_time() - row['created']) < .01
    except (psutil.NoSuchProcess, KeyError, TypeError):
        return False


def read_independent_services(*, registry_path=None):
    """Read live lifecycle-owned process identities without starting services."""
    path = _path(registry_path)
    if not path.exists():
        return []
    with FileLock(str(path) + '.lock'):
        return [row for row in json.loads(path.read_text()) if _live(row)]


def popen_independent_service(command, *, service_key: str, registry_path=None, **kwargs):
    """Launch and publish a service owned by its lifecycle API, not its caller."""
    from .launcher import popen_service
    if not service_key.strip():
        raise ValueError('Independent service requires an owner key')
    path = _path(registry_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + '.lock'):
        rows = json.loads(path.read_text()) if path.exists() else []
        rows = [row for row in rows if _live(row)]
        process = popen_service(command, **kwargs)
        try:
            rows.append({'service_key': service_key, 'pid': process.pid,
                         'created': psutil.Process(process.pid).create_time()})
            path.write_text(json.dumps(rows), encoding='utf-8')
        except Exception:
            process.terminate()
            raise
        return process


def stop_writer_process_tree(identity: dict, *, registry_path=None, timeout=10):
    """Stop exact writer descendants while preserving live registered services.

Snapshot before stopping, recheck every identity, and never use taskkill /T:
that command cannot express the independent-service ownership boundary.
"""
    path = _path(registry_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + '.lock'):
        if not _live(identity):
            return []
        rows = json.loads(path.read_text()) if path.exists() else []
        protected = set()
        for row in rows:
            if _live(row):
                service = psutil.Process(row['pid'])
                protected.add(service.pid)
                protected.update(p.pid for p in service.children(recursive=True))
        writer = psutil.Process(identity['pid'])
        owned = [*reversed(writer.children(recursive=True)), writer]
        targets = [{'pid': p.pid, 'created': p.create_time()} for p in owned
                   if p.pid not in protected
                   and not any(parent.pid in protected for parent in p.parents())]
        stopped = []
        for row in targets:
            if not _live(row):
                continue
            process = psutil.Process(row['pid'])
            process.terminate()
            try:
                process.wait(timeout=timeout)
            except psutil.TimeoutExpired:
                if _live(row):
                    process.kill()
                    process.wait(timeout=timeout)
            stopped.append(row)
        return stopped
