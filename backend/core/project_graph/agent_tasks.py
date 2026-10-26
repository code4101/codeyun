"""Durable PG task/config authority. Files and locks are owned by this API.

Workers outlive HTTP reloads. One task records every actual application session,
retry and progress checkpoint; finding an @ again never creates a second writer.
"""
from __future__ import annotations

import json
import math
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from filelock import FileLock
from backend.core.agents.background import process_alive, process_identity
from backend.core.services.launcher import popen_service, resolve_python
from backend.core.settings import ROOT_DIR, get_settings
from backend.core.temp_paths import codeyun_temp_root

ACTIVE = {'queued', 'running', 'retry_wait', 'applying'}


def agent_root() -> Path:
    path = get_settings().data_dir / 'project-graph-agents'
    path.mkdir(parents=True, exist_ok=True)
    return path


def document_root(doc_id: int) -> Path:
    if int(doc_id) <= 0:
        raise ValueError('Invalid document identity')
    path = agent_root() / str(int(doc_id))
    path.mkdir(parents=True, exist_ok=True)
    return path


def task_path(doc_id: int, task_id: str) -> Path:
    if len(task_id) != 32 or any(c not in '0123456789abcdef' for c in task_id):
        raise ValueError('Invalid task identity')
    path = document_root(doc_id) / 'tasks'
    path.mkdir(exist_ok=True)
    return path / (task_id + '.json')


def read_json(path: Path, default=None):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


def write_json(path: Path, value) -> None:
    temporary = path.with_name(path.name + '.' + uuid4().hex + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)


@contextmanager
def document_lock(doc_id: int):
    # Async HTTP callers must never block the event loop waiting for another
    # coroutine that itself needs that loop. Contention is a retryable 409.
    with FileLock(str(document_root(doc_id) / 'document.lock'), timeout=0):
        yield


def next_boundary(now: float, interval_minutes: int) -> float:
    step = interval_minutes * 60
    return (math.floor(now / step) + 1) * step


def get_config(doc_id: int) -> dict:
    return read_json(document_root(doc_id) / 'config.json', {
        'enabled': False, 'intervalMinutes': 1, 'nextScanAt': None,
        'lastScanAt': None, 'lastError': '', 'nodeIds': []})


def configure(doc_id: int, *, enabled: bool, interval_minutes: int,
              owner_id: int, username: str, node_ids=(), now=None) -> dict:
    if not 1 <= interval_minutes <= 1440:
        raise ValueError('检测周期须为 1–1440 分钟')
    now = time.time() if now is None else now
    with document_lock(doc_id):
        old = get_config(doc_id)
        config = {**old, 'enabled': enabled, 'intervalMinutes': interval_minutes,
                  'ownerId': owner_id, 'username': username, 'nodeIds': list(node_ids),
                  'nextScanAt': next_boundary(now, interval_minutes) if enabled else None}
        write_json(document_root(doc_id) / 'config.json', config)
        return config


def payload_path(doc_id: int, task_id: str) -> Path:
    path = document_root(doc_id) / 'payloads'
    path.mkdir(exist_ok=True)
    return path / (task_id + '.json')


def get_task(doc_id: int, task_id: str, *, include_payload: bool = True) -> dict:
    task = read_json(task_path(doc_id, task_id))
    if task is None:
        raise ValueError('Task not found')
    if include_payload:
        task.update(read_json(payload_path(doc_id, task_id), {}))
    return task


def update_task(doc_id: int, task_id: str, **changes) -> dict:
    path = task_path(doc_id, task_id)
    with FileLock(str(path.with_suffix('.lock')), timeout=10):
        task = get_task(doc_id, task_id, include_payload=False)
        # Cold payloads may contain large images. Keep the hot status/heartbeat
        # records small so scheduler and UI polls never deserialize image blobs.
        keys = ('question', 'blocks', 'context', 'replyBlocks')
        cold_changed = any(key in task or key in changes for key in keys)
        cold = read_json(payload_path(doc_id, task_id), {}) if cold_changed else {}
        for key in keys:
            if key in task:
                cold[key] = task.pop(key)
            if key in changes:
                cold[key] = changes.pop(key)
        if cold_changed:
            write_json(payload_path(doc_id, task_id), cold)
        task.update(changes, updatedAt=time.time())
        write_json(path, task)
        return {**task, **cold}


def list_tasks(doc_id: int) -> list[dict]:
    folder = document_root(doc_id) / 'tasks'
    return sorted((read_json(p) for p in folder.glob('*.json')), key=lambda x: x['createdAt'], reverse=True)


def public_task(task: dict) -> dict:
    return {k: v for k, v in task.items() if k not in {'blocks', 'question', 'context', 'replyBlocks', 'prompt'}}


def create_task(doc_id: int, node: dict, mention: dict, context: dict, owner, base_url: str) -> dict:
    from .agent_content import claim_key
    now, identity = time.time(), uuid4().hex
    task = {**mention, 'id': identity, 'docId': doc_id, 'nodeId': node['uuid'],
            'nodeTitle': node.get('text', ''), 'claimKey': claim_key(node['uuid'], mention),
            'ownerId': owner.id, 'username': owner.username, 'baseUrl': base_url.rstrip('/'),
            'context': context, 'state': 'queued', 'sessionId': '', 'sessions': [],
            'retryCount': 0, 'generation': 0, 'progress': '', 'error': '',
            'worker': {}, 'child': {}, 'createdAt': now, 'updatedAt': now}
    cold = {key: task.pop(key) for key in ('question', 'blocks', 'context')}
    write_json(payload_path(doc_id, identity), cold)
    write_json(task_path(doc_id, identity), task)
    return task


def launch_task(doc_id: int, task_id: str) -> dict:
    path = task_path(doc_id, task_id)
    with FileLock(str(path.with_suffix('.lock')), timeout=10):
        task = get_task(doc_id, task_id, include_payload=False)
        if process_alive(task.get('worker', {})) or process_alive(task.get('child', {})):
            return task
        # All applications work in the same checkout. Keep one writer across
        # documents/providers, rather than starting conflicting coding agents.
        with FileLock(str(agent_root() / 'dispatch.lock'), timeout=0):
            for other_path in agent_root().glob('*/tasks/*.json'):
                other = read_json(other_path)
                if other['id'] != task_id and other['state'] in ACTIVE and (
                    process_alive(other.get('worker', {})) or process_alive(other.get('child', {}))):
                    return task
            logs = codeyun_temp_root('pgraph-agent', task_id)
            with (logs / 'worker.log').open('ab', buffering=0) as output:
                process = popen_service([resolve_python(), '-m', 'backend.core.project_graph.agent_worker',
                                         str(doc_id), task_id], cwd=str(ROOT_DIR),
                                        stdin=subprocess.DEVNULL, stdout=output, stderr=output, close_fds=True)
            task.update(worker=process_identity(process.pid), updatedAt=time.time())
            write_json(path, task)
            return task


def recovery_action(task: dict, error: str) -> str:
    """Three same-session attempts, then one bounded fresh-session handoff.

    Permissions/configuration/conflicts require intervention. Successful model
    output with a failed writeback is retried as writeback, never as model work.
    """
    if error in {'permission_denied', 'missing_cli', 'configuration_error', 'authentication_error',
                 'session_identity_mismatch', 'blocked', 'invalid_reply', 'invalid_source'}:
        return 'block'
    if task.get('sessionId') and task.get('retryCount', 0) < 3:
        return 'resume'
    if task.get('generation', 0) < 1:
        return 'replace'
    return 'block'
