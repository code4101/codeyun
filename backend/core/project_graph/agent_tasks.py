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
        keys = ('question', 'blocks', 'context', 'replyBlocks', 'previousReports', 'lastText', 'lastReport')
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
    return {k: v for k, v in task.items() if k not in {'blocks', 'question', 'context', 'replyBlocks', 'prompt',
                                                      'previousReports', 'lastText', 'lastReport'}}


def _claims_path() -> Path:
    return agent_root() / 'document-claims.json'


def _claims_lock() -> FileLock:
    return FileLock(str(agent_root() / 'document-claims.lock'), timeout=10)


def document_claim_holder(claim: str) -> dict | None:
    """The unfinished task holding a document-scoped execution claim, across graphs.

    Call under the claims lock. A reservation whose task file does not exist is
    a crashed creation (reservations are written before tasks) and is free.
    """
    held = read_json(_claims_path(), {}).get(claim)
    if not held:
        return None
    try:
        task = get_task(held['docId'], held['taskId'], include_payload=False)
    except (ValueError, KeyError, TypeError):
        return None
    return task if task['state'] not in {'completed', 'superseded'} else None


def _reserve(claim: str, doc_id: int, task_id: str) -> None:
    registry = read_json(_claims_path(), {})
    registry[claim] = {'docId': doc_id, 'taskId': task_id}
    write_json(_claims_path(), registry)


def claim_document_task(doc_id: int, task_id: str) -> bool:
    """Acquire the execution claim of an existing document-sourced task.

    Used before (re)queueing a task that was recorded without one (a blocked
    context-only observation). False if another unfinished task holds it.
    """
    task = get_task(doc_id, task_id, include_payload=False)
    if not task.get('documentId') or task.get('executionClaimed'):
        return True
    with _claims_lock():
        holder = document_claim_holder(task['claimKey'])
        if holder and holder['id'] != task_id:
            return False
        _reserve(task['claimKey'], doc_id, task_id)
        update_task(doc_id, task_id, executionClaimed=True)
        return True


def create_task(doc_id: int, node: dict, mention: dict, context: dict, owner, base_url: str,
                source: dict | None = None, state: str = 'queued', error: str = '') -> dict | None:
    """Durably record one task for a mention; idempotent per claim.

    ``source`` (agent_sources.resolve_source) of kind ``document`` is claimed by
    document identity in one registry shared by every graph. Under its lock the
    chosen task ID is reserved BEFORE the task is published, so an executable
    document task is never unindexed; a mention held by an unfinished task (any
    node, any graph) returns None. Blocked context-only observations
    (``state='blocked'``) take no execution claim, so they never stop the
    document's authorized owner elsewhere; claim_document_task acquires it on
    an explicit retry. Inline sources keep node-scoped claims, which callers
    deduplicate per graph as before.
    """
    from .agent_content import claim_key
    subject = (source or {}).get('subject') or node['uuid']
    claim = claim_key(subject, mention)
    identity = uuid4().hex
    if (source or {}).get('documentId') and state != 'blocked':
        with _claims_lock():
            if document_claim_holder(claim):
                return None
            _reserve(claim, doc_id, identity)
            return _write_task(doc_id, node, mention, context, owner, base_url, claim, subject, source, state, error,
                               identity, claimed=True)
    return _write_task(doc_id, node, mention, context, owner, base_url, claim, subject, source, state, error, identity)


def _write_task(doc_id, node, mention, context, owner, base_url, claim, subject, source, state, error,
                identity, claimed=False) -> dict:
    now = time.time()
    task = {**mention, 'id': identity, 'docId': doc_id, 'nodeId': node['uuid'],
            'nodeTitle': node.get('text', ''), 'claimKey': claim, 'claimSubject': subject,
            'documentId': (source or {}).get('documentId'), 'executionClaimed': claimed,
            'ownerId': owner.id, 'username': owner.username, 'baseUrl': base_url.rstrip('/'),
            'context': context, 'state': state, 'sessionId': '', 'sessions': [],
            'retryCount': 0, 'generation': 0, 'progress': '', 'error': error,
            'worker': {}, 'child': {}, 'createdAt': now, 'updatedAt': now}
    cold = {key: task.pop(key) for key in ('question', 'blocks', 'context')}
    write_json(payload_path(doc_id, identity), cold)
    write_json(task_path(doc_id, identity), task)
    return task


def launch_task(doc_id: int, task_id: str) -> dict:
    path = task_path(doc_id, task_id)
    with FileLock(str(path.with_suffix('.lock')), timeout=10):
        task = get_task(doc_id, task_id, include_payload=False)
        if task['state'] not in ACTIVE or task.get('retryAt', 0) > time.time():
            return task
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


# Real obstacles: permissions, login, CLI/configuration, identity and an
# application's own declared blocker. Never retried automatically.
HARD_BLOCK_ERRORS = frozenset({'permission_denied', 'missing_cli', 'configuration_error', 'authentication_error',
                               'session_identity_mismatch', 'blocked', 'invalid_source'})
# The turn may have produced effects without a valid final report: the same
# session must verify those effects and report, never start the work over.
REPORT_ERRORS = frozenset({'invalid_reply', 'missing_final'})
SAME_SESSION_ERRORS = REPORT_ERRORS | {'incomplete'}
TRANSIENT_ERRORS = SAME_SESSION_ERRORS | {'api_error', 'timeout', 'transport_error', 'worker_error', 'writeback'}
SAME_SESSION_LIMIT = 3
WORKER_FAULT_LIMIT = 3
# Engineering cooldown rounds once bounded recovery is exhausted; each round
# allows one more bounded same-session recovery, never dense paid retries.
COOLDOWN_SECONDS = (900, 1800, 3600, 7200, 14400, 21600)
WRITEBACK_RETRYABLE = frozenset({408, 429, 500, 502, 503, 504})


def error_kind(error: str) -> str:
    """Normalize a durable task error: ``transport_error:X`` -> ``transport_error``,
    ``回写未完成：503`` -> ``writeback`` (retryable codes only), others unchanged."""
    error = error or ''
    for prefix in ('transport_error', 'worker_error'):
        if error == prefix or error.startswith(prefix + ':'):
            return prefix
    if error.startswith('回写未完成：'):
        code = error.removeprefix('回写未完成：')
        return 'writeback' if code.isdigit() and int(code) in WRITEBACK_RETRYABLE else 'writeback_rejected'
    return error


def recovery_action(task: dict, error: str) -> str:
    """Next step for a failed turn: ``resume`` | ``replace`` | ``block``.

    Hard obstacles and unknown errors block at once. Missing/invalid final
    reports and ``incomplete`` resume the same session (SAME_SESSION_LIMIT) so
    it verifies effects already made, then reports or continues; while that
    session exists they never get a fresh one. Other transient errors resume
    three times, then one bounded fresh-session handoff. Successful model
    output with a failed writeback is retried as writeback, never as model
    work. ``block`` after exhaustion of a transient error is not final:
    ``cooldown_changes`` records when ``blocked_task_recovery`` allows one more
    engineering round.
    """
    kind = error_kind(error)
    if kind in HARD_BLOCK_ERRORS or kind not in TRANSIENT_ERRORS:
        return 'block'
    if task.get('sessionId') and task.get('retryCount', 0) < SAME_SESSION_LIMIT:
        return 'resume'
    if kind in SAME_SESSION_ERRORS and task.get('sessionId'):
        return 'block'
    if task.get('generation', 0) < 1:
        return 'replace'
    return 'block'


def cooldown_changes(task: dict, error: str, now: float | None = None) -> dict:
    """Fields to store with ``state='blocked'``: ``recoverAt`` for transient
    errors with cooldown rounds left, else ``None`` (needs a person)."""
    now = time.time() if now is None else now
    rounds = task.get('cooldownCount', 0)
    if error_kind(error) in TRANSIENT_ERRORS and rounds < len(COOLDOWN_SECONDS):
        return {'recoverAt': now + COOLDOWN_SECONDS[rounds]}
    return {'recoverAt': None}


def worker_fault_changes(task: dict, error: str, now: float | None = None) -> dict:
    """Changes for an unexpected worker crash (``worker_error:*``).

    Active tasks return to ``retry_wait`` (the scheduler relaunches ACTIVE
    tasks and the saved session is resumed) up to WORKER_FAULT_LIMIT times,
    then ``blocked`` with an engineering cooldown. Terminal tasks: ``{}``.
    """
    if task.get('state') not in ACTIVE:
        return {}
    now = time.time() if now is None else now
    faults = task.get('workerFaults', 0) + 1
    if faults <= WORKER_FAULT_LIMIT:
        return {'state': 'retry_wait', 'error': error, 'workerFaults': faults, 'retryAt': now + 30 * 2 ** faults}
    return {'state': 'blocked', 'error': error, 'workerFaults': faults, **cooldown_changes(task, error, now)}


def blocked_task_recovery(task: dict, *, now: float | None = None, question_current: bool | None = None) -> dict:
    """Pure scheduler check for a ``blocked`` task, including legacy records.

    Returns ``{'recoverable', 'due', 'at', 'mode', 'reason'}``. ``mode`` is
    ``writeback`` (saved verified reply; no model turn), ``report`` (the same
    session verifies effects and supplies the missing final report) or
    ``continue``. Not recoverable: hard obstacles (permission, login, CLI or
    configuration, declared ``blocked``), unknown errors, ``supersededBy`` set,
    ``question_current is False`` (caller found the original @ removed or
    changed) and exhausted cooldown rounds. Legacy tasks without ``recoverAt``
    cool down from ``updatedAt``. ``question_current=None`` defers the source
    check to the worker's context gate (409 -> conflict before any paid turn);
    callers able to resolve the mention should pass it.
    """
    now = time.time() if now is None else now
    def verdict(reason, at=None, mode=None):
        return {'recoverable': at is not None, 'due': at is not None and at <= now,
                'at': at, 'mode': mode, 'reason': reason}
    if task.get('state') != 'blocked':
        return verdict('not_blocked')
    if task.get('supersededBy'):
        return verdict('superseded')
    if question_current is False:
        return verdict('question_changed')
    kind = error_kind(task.get('error', ''))
    if kind in HARD_BLOCK_ERRORS:
        return verdict('hard_block')
    if kind not in TRANSIENT_ERRORS or ('recoverAt' in task and task['recoverAt'] is None):
        return verdict('not_transient')
    rounds = task.get('cooldownCount', 0)
    if rounds >= len(COOLDOWN_SECONDS):
        return verdict('cooldown_exhausted')
    at = task.get('recoverAt') or (task.get('updatedAt') or 0) + COOLDOWN_SECONDS[rounds]
    mode = 'writeback' if task.get('replyBlocks') or kind == 'writeback' else (
        'report' if kind in REPORT_ERRORS else 'continue')
    return verdict(kind, at, mode)


def requeue_blocked_task(doc_id: int, task_id: str, *, now: float | None = None,
                         question_current: bool | None = None) -> dict | None:
    """Requeue a due recoverable blocked task for one bounded round.

    Applies ``blocked_task_recovery``; returns the requeued task (the caller
    then calls ``launch_task``) or None. Keeps session, generation, history
    and error so the worker resumes the same session; resets only the
    same-session budget. A saved reply goes to ``applying``: writeback only.
    """
    now = time.time() if now is None else now
    task = get_task(doc_id, task_id)
    plan = blocked_task_recovery(task, now=now, question_current=question_current)
    if not plan['due']:
        return None
    return update_task(doc_id, task_id, state='applying' if task.get('replyBlocks') else 'queued',
                       retryCount=0, workerFaults=0, recoveryMode=plan['mode'], recoverAt=None,
                       cooldownCount=task.get('cooldownCount', 0) + 1, retryAt=0)
