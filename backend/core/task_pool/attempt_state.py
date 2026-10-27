"""Fenced persistence of one running attempt's native observations.

``record_attempt_event`` stores sanitized native events (session, process,
progress, activity, provider_retry, session_mismatch) into ``session_json``
and the current ``attempts_json`` entry (shared runtime-contract fields).
Observation is not a state change: under the shared ``scheduler_guard`` it
is one conditional UPDATE on id/version/state/attempt that rewrites copied
JSON and ``updated_at`` only, so ``version`` (the owner's cancel/edit token)
stays stable and serialized observers never lose each other's fields.
A session mismatch is recorded the same way (expected ``sessionId`` kept,
``observedSessionId``/``error`` set); the finishing step makes it a state
change. Anything not owned by this exact attempt raises ``AttemptFenced``,
which a native ``on_event`` callback propagates to stop the child tree.

``finish_attempt`` ends the attempt with one semantic transition (version
bump): a valid structured report (any business status) -> ``verifying``
with ``accepted: false``; native failure, permission denials, an invalid
report or an external operation without a confirmed receipt ->
``retry_wait``. It never completes a task or releases locks; the
supervisor picks recovery (``worker.recovery_decision``) after the worker
and child are confirmed stopped.
"""
from __future__ import annotations

import copy
import json
import re
import time
from types import SimpleNamespace

from sqlalchemy import update
from sqlmodel import Session

from backend.db import engine
from backend.models import TaskPoolItem, User

from .scheduling import scheduler_guard
from . import store
from .worker import MISMATCH, process_alive, unresolved_operations

MAX_PROGRESS = 8000


class AttemptFenced(RuntimeError):
    """This attempt no longer owns the task (stale, cancelled, missing or unauthorized)."""


def _identity(value) -> dict:
    if isinstance(value, dict) and value.get('pid'):
        return {'pid': int(value['pid']), 'created': value.get('created')}
    return {}


def _fenced(session, task_id: str, attempt: int, nonce: str):
    """``(task, copied session_json)`` if this exact attempt still owns the task, else ``AttemptFenced``."""
    task = session.get(TaskPoolItem, task_id)
    current = copy.deepcopy(task.session_json or {}) if task else {}
    owner = session.get(User, task.owner_id) if task else None
    if (task is None or task.state != 'running' or task.attempt_count != attempt or not nonce
            or current.get('nonce') != nonce or current.get('cancelRequestedAt')
            or owner is None or not owner.is_active or not owner.is_superuser):
        raise AttemptFenced(task_id)
    return task, current


def _apply(current: dict, attempt: dict, event: dict, now: float, is_alive) -> None:
    kind = event.get('type')
    if kind == 'session' and event.get('session_id'):
        observed = str(event['session_id'])[:200]
        expected = current.get('sessionId', '')
        if expected and observed != expected and (current.get('sessionConfirmed') or current.get('mode') == 'resume'):
            kind, event = 'session_mismatch', {'observed': observed}
        else:
            current['sessionId'] = attempt['sessionId'] = observed
            current['sessionConfirmed'] = attempt['sessionConfirmed'] = bool(event.get('confirmed'))
    if kind == 'session_mismatch':
        current['observedSessionId'] = str(event.get('observed', ''))[:200]
        current['error'] = attempt['error'] = MISMATCH
    elif kind == 'phase' and event.get('phase') == 'launching':
        current['phase'], current['launchingAt'] = 'launching', now
    elif kind == 'process':
        identity = _identity(event.get('identity'))
        current['child'] = identity
        if identity:
            current['lastChild'] = identity
            current['phase'] = 'executing'
            current.pop('stopConfirmedAt', None)
        elif current.get('lastChild') and not is_alive(current['lastChild']):
            current['stopConfirmedAt'] = now
            current['phase'] = 'native_stopped'
    elif kind == 'progress':
        current['progress'] = str(event.get('text', ''))[-MAX_PROGRESS:]
        current['progressAt'] = now
    elif kind == 'activity':
        current['activity'] = {'phase': str(event.get('phase', ''))[:20], 'tool': str(event.get('tool', ''))[:80],
                               'id': str(event.get('id', ''))[:120], 'error': bool(event.get('error')), 'at': now}
        current['activityAt'] = now
    elif kind == 'provider_retry':
        current['providerRetries'] = int(current.get('providerRetries') or 0) + 1
        current['lastProviderRetry'] = {k: event.get(k) if isinstance(event.get(k), int) else None
                                        for k in ('attempt', 'status')} | {'at': now}
    current['heartbeatAt'] = now


def record_attempt_event(task_id: str, attempt: int, nonce: str, event: dict, *, db_engine=engine,
                         lock_root=None, now: float | None = None, is_alive=process_alive) -> dict:
    """Persist one native event of attempt ``attempt``/``nonce``; returns the new ``session_json`` (no nonce).

    Requires: task exists, ``state == 'running'``, ``attempt_count == attempt``,
    ``session_json.nonce == nonce``, no ``cancelRequestedAt`` and an active
    superuser owner; otherwise ``AttemptFenced``. Internal ``{type: 'phase',
    phase: 'launching'}`` (before native spawn) sets ``phase='launching'``,
    so a launch window without a known child stays unproven. A process
    identity sets ``phase='executing'``; ``process {}`` keeps ``lastChild``
    and stamps ``stopConfirmedAt``/``phase='native_stopped'`` only when that
    exact identity is confirmed dead. ``progressAt`` moves only on real progress;
    ``heartbeatAt`` on every event. Does not change ``version``.
    """
    now = time.time() if now is None else now
    with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
        task, current = _fenced(session, task_id, attempt, nonce)
        attempts = copy.deepcopy(task.attempts_json or [])
        entry = attempts[-1] if attempts and attempts[-1].get('n') == attempt else {}
        _apply(current, entry, event if isinstance(event, dict) else {}, now, is_alive)
        _observe(session, task, attempt, now, session_json=current, attempts_json=attempts)
    return {k: v for k, v in current.items() if k != 'nonce'}


def _observe(session, task, attempt: int, now: float, **values) -> None:
    """Commit observation-only JSON (no state change, no ``version`` bump); fenced by id/version/attempt."""
    result = session.execute(update(TaskPoolItem).where(
        TaskPoolItem.id == task.id, TaskPoolItem.version == task.version, TaskPoolItem.state == 'running',
        TaskPoolItem.attempt_count == attempt).values(updated_at=now, **values))
    if result.rowcount != 1:
        session.rollback()
        raise AttemptFenced(task.id)
    session.commit()


# ---------------------------------------------------------------- final report

REPORT_STATUSES = ('completed', 'blocked', 'failed')
ARTIFACT_KINDS = ('file', 'diff', 'url', 'note')
RECEIPT_KINDS = ('local', 'external')
RECEIPT_STATUSES = ('succeeded', 'failed', 'unknown')
LIMITS = {'summary': 2000, 'details': 60_000, 'ref': 2000, 'description': 4000, 'evidence': 4000,
          'operationId': 120, 'artifacts': 100, 'receipts': 200}
_FENCE = re.compile(r'```(?:json)?\s*(\{.*?\})\s*```', re.S)


def _string(value, name: str, *, required=False) -> str:
    if value is None and not required:
        return ''
    if not isinstance(value, str) or (required and not value.strip()):
        raise ValueError(f'报告字段 {name} 必须是{"非空" if required else ""}字符串')
    if len(value) > LIMITS[name]:
        raise ValueError(f'报告字段 {name} 超过 {LIMITS[name]} 字，拒绝截断')
    return value


def _items(raw, name: str, keys: dict) -> list[dict]:
    raw = [] if raw is None else raw
    if not isinstance(raw, list) or len(raw) > LIMITS[name]:
        raise ValueError(f'报告字段 {name} 必须是不超过 {LIMITS[name]} 项的列表')
    out = []
    for item in raw:
        if not isinstance(item, dict) or set(item) - set(keys):
            raise ValueError(f'{name} 项格式无效')
        row = {}
        for key, rule in keys.items():
            if isinstance(rule, tuple):
                if item.get(key) not in rule:
                    raise ValueError(f'{name}.{key} 必须是 {"|".join(rule)}')
                row[key] = item[key]
            else:
                row[key] = _string(item.get(key), key, required=rule)
        out.append(row)
    return out


def parse_report(text: str) -> dict:
    """Strict final report from bare or fenced JSON; ``ValueError`` otherwise.

    ``{status: completed|blocked|failed, summary (non-empty), details,
    artifacts: [{kind, ref, description}], receipts: [{operationId, kind,
    status, evidence}]}``. Unknown keys and oversize values are rejected,
    never truncated; plain text or an exit code is never a report.
    """
    text = str(text or '').strip()
    candidates = [*reversed(_FENCE.findall(text)), text]
    if '{' in text:
        candidates.append(text[text.index('{'):text.rindex('}') + 1])
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(value, dict) and 'status' in value:
            break
    else:
        raise ValueError('没有结构化 JSON 报告')
    if set(value) - {'status', 'summary', 'details', 'artifacts', 'receipts'}:
        raise ValueError('报告包含未知字段')
    if value['status'] not in REPORT_STATUSES:
        raise ValueError('报告 status 必须是 completed|blocked|failed')
    return {'status': value['status'], 'summary': _string(value.get('summary'), 'summary', required=True),
            'details': _string(value.get('details'), 'details'),
            'artifacts': _items(value.get('artifacts'), 'artifacts',
                                {'kind': ARTIFACT_KINDS, 'ref': True, 'description': False}),
            'receipts': _items(value.get('receipts'), 'receipts',
                               {'operationId': True, 'kind': RECEIPT_KINDS, 'status': RECEIPT_STATUSES,
                                'evidence': False})}


def retry_backoff(attempt: int) -> float:
    """Small bounded delay before the supervisor re-examines a failed attempt."""
    return float(min(300, 15 * 2 ** max(0, attempt - 1)))


def finish_attempt(task_id: str, attempt: int, nonce: str, native_reply: dict, *, db_engine=engine,
                   lock_root=None, now: float | None = None) -> dict:
    """End attempt ``attempt``/``nonce`` from its native reply; returns a public receipt.

    Same fence as ``record_attempt_event``. ``native_reply`` is the
    ``run_native_agent`` dict (``ok``/``text``/``error``/``permission_denials``).
    Report receipts are journaled into ``checkpoints_json`` through
    ``merge_checkpoint`` (``source: 'report'``) before any gate; a receipt
    that would downgrade a final receipt or relabel an external operation
    local makes the reply ``invalid_report`` (``retry_wait``) with the
    journal untouched, so recovery can never replay an
    external operation whose outcome is unknown. The task input,
    ``session_json`` (session/lastChild) and locks are kept.
    Receipt: ``{taskId, attempt, state, outcome, error, retryAt, version,
    reportStatus, unresolved}``.
    """
    now = time.time() if now is None else now
    reply = native_reply if isinstance(native_reply, dict) else {}
    report, error = None, ''
    if not reply.get('ok'):
        error = str(reply.get('error') or 'native_error')[:200]
    elif reply.get('permission_denials'):
        error = 'permission_denied'
    else:
        try:
            report = parse_report(reply.get('text', ''))
        except ValueError as exc:
            error, detail = 'invalid_report', str(exc)[:500]
    with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
        task, current = _fenced(session, task_id, attempt, nonce)
        original = copy.deepcopy(task.checkpoints_json or [])
        checkpoints = copy.deepcopy(original)
        try:
            for receipt in (report or {}).get('receipts', []):
                merge_checkpoint(checkpoints, receipt['operationId'], kind=receipt['kind'],
                                 phase='unknown' if receipt['status'] == 'unknown' else 'receipt',
                                 status=receipt['status'], evidence=receipt['evidence'], attempt=attempt, now=now,
                                 source='report')
        except ValueError as exc:
            report, checkpoints, error, detail = None, original, 'invalid_report', f'回执冲突: {exc}'[:500]
        unresolved = unresolved_operations(SimpleNamespace(checkpoints_json=checkpoints))
        if report and unresolved:
            error = 'external_outcome_unknown'
        attempts = copy.deepcopy(task.attempts_json or [])
        entry = attempts[-1] if attempts and attempts[-1].get('n') == attempt else {}
        entry.update(endedAt=now, error=error, outcome='reported' if not error else 'failed')
        if report:
            entry['reportStatus'] = report['status']
        if error == 'invalid_report':
            entry.update(reportError=detail, excerpt=str(reply.get('text', ''))[-2000:])
        if reply.get('permission_denials'):
            entry['permissionDenials'] = [str(x)[:80] for x in reply['permission_denials']][:20]
        changes = {'attempts_json': attempts, 'checkpoints_json': checkpoints, 'session_json': current}
        if report:
            changes['outputs_json'] = {'report': report, 'summary': report['summary'], 'details': report['details'],
                                       'artifacts': report['artifacts'], 'receipts': report['receipts'],
                                       'accepted': False}
        if error:
            store.transition(session, task, from_states=['running'], state='retry_wait', error=error,
                             retry_at=now + retry_backoff(attempt), event='attempt_failed',
                             event_payload={'attempt': attempt, 'error': error}, **changes)
        else:
            store.transition(session, task, from_states=['running'], state='verifying', error='', retry_at=None,
                             wait_reason='', attention_reason='', event='attempt_reported',
                             event_payload={'attempt': attempt, 'status': report['status']}, **changes)
        session.commit()
        return {'taskId': task.id, 'attempt': attempt, 'state': task.state, 'outcome': entry['outcome'],
                'error': task.error, 'retryAt': task.retry_at, 'version': task.version,
                'reportStatus': report['status'] if report else '', 'unresolved': unresolved}


# ---------------------------------------------------------------- start / checkpoints

CHECKPOINT_PHASES = ('intent', 'receipt', 'unknown')
FINAL_STATUSES = ('succeeded', 'failed')
MAX_CHECKPOINTS = 500
_OPERATION_ID = re.compile(r'^[A-Za-z0-9._:/-]{1,120}$')


def start_attempt(task_id: str, attempt: int, nonce: str, job_id: str, *, db_engine=engine, lock_root=None,
                  worker_identity: dict | None = None, now: float | None = None) -> TaskPoolItem:
    """Bind the real worker process to the attempt before any preparation or native spawn.

    Same fence as ``record_attempt_event`` plus ``session_json.jobId ==
    job_id`` (attached by the supervisor before launch). Records
    ``worker={pid, created}`` (``process_identity(os.getpid())`` unless
    injected), ``workerStartedAt`` and ``phase='preparing'``; session lineage
    is kept and ``version`` is not bumped. Repeating with the same worker is
    a no-op; another job or worker raises ``AttemptFenced``. Returns the
    detached task.
    """
    if worker_identity is None:
        import os
        from backend.core.agents.background import process_identity
        worker_identity = process_identity(os.getpid())
    identity = _identity(worker_identity)
    now = time.time() if now is None else now
    with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
        task, current = _fenced(session, task_id, attempt, nonce)
        if not job_id or current.get('jobId') != job_id or not identity:
            raise AttemptFenced(task_id)
        if current.get('worker') and current['worker'] != identity:
            raise AttemptFenced(task_id)
        if not current.get('worker'):
            attempts = copy.deepcopy(task.attempts_json or [])
            if attempts and attempts[-1].get('n') == attempt:
                attempts[-1].update(jobId=job_id, worker=identity)
            current.update(worker=identity, workerStartedAt=now, phase='preparing', heartbeatAt=now)
            _observe(session, task, attempt, now, session_json=current, attempts_json=attempts)
        task = session.get(TaskPoolItem, task_id)
        session.refresh(task)
        session.expunge(task)
        return task


def _operation_state(entries: list[dict]) -> str:
    finals = [e['status'] for e in entries if e.get('phase') == 'receipt' and e.get('status') in FINAL_STATUSES]
    if finals:
        return finals[0]
    return 'unknown' if any(e.get('phase') == 'unknown' for e in entries) else 'intent' if entries else 'none'


def record_checkpoint(task_id: str, attempt: int, nonce: str, operation_id: str, *, kind: str, phase: str,
                      status: str | None = None, evidence: str = '', db_engine=engine, lock_root=None,
                      now: float | None = None) -> dict:
    """Journal one operation intent/receipt/unknown of the current attempt; returns its standing.

    Entries ``{operationId, kind, phase, status, evidence, attempt, at}`` are
    append-only. Receipts need ``status`` succeeded|failed; a final receipt
    is never downgraded or contradicted, and an external operation is never
    relabelled local. A repeated acknowledgement is not appended. An intent
    for an operation that already has an unfinished or final record returns
    ``allowed: False`` (no second write is authorized). Overflow is rejected,
    never dropped. Observation only: ``version`` is not bumped. The program
    executes nothing; this only records what the executor reports.
    Returns ``{operationId, kind, state, allowed, appended, pending}``.
    """
    now = time.time() if now is None else now
    with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
        task, _ = _fenced(session, task_id, attempt, nonce)
        journal = copy.deepcopy(task.checkpoints_json or [])
        standing = merge_checkpoint(journal, operation_id, kind=kind, phase=phase, status=status,
                                    evidence=evidence, attempt=attempt, now=now)
        if standing['appended']:
            _observe(session, task, attempt, now, checkpoints_json=journal)
    return standing


def merge_checkpoint(journal: list, operation_id: str, *, kind: str, phase: str, status: str | None = None,
                     evidence: str = '', attempt: int, now: float, source: str = '') -> dict:
    """Pure journal rule shared by ``record_checkpoint`` and ``finish_attempt`` (no DB, no guard).

    Validates one entry against ``journal`` and appends it in place when
    needed; any violation raises ``ValueError`` with ``journal`` untouched.
    Returns ``{operationId, kind, state, allowed, appended, pending}``.
    """
    if not isinstance(operation_id, str) or not _OPERATION_ID.match(operation_id):
        raise ValueError('operationId 无效')
    if kind not in RECEIPT_KINDS or phase not in CHECKPOINT_PHASES:
        raise ValueError('kind/phase 无效')
    if phase == 'receipt' and status not in FINAL_STATUSES:
        raise ValueError('receipt 需要 status succeeded|failed')
    status = status if phase == 'receipt' else 'unknown' if phase == 'unknown' else None
    evidence = _string(evidence, 'evidence')
    entries = [e for e in journal if e.get('operationId') == operation_id]
    state = _operation_state(entries)
    external = any(e.get('kind') == 'external' for e in entries)
    if kind == 'local' and external:
        raise ValueError('外部操作不能改记为本地操作')
    kind = 'external' if external else kind
    allowed, append = True, True
    if phase == 'intent':
        allowed = state == 'none' or (kind == 'local' and state == 'intent')
        append = state == 'none'
    elif state in FINAL_STATUSES:
        if phase != 'receipt' or status != state:
            raise ValueError('已有最终回执，不能降级或改写')
        append = False
    elif phase == 'unknown' and state == 'unknown':
        append = False
    if append:
        if len(journal) >= MAX_CHECKPOINTS:
            raise ValueError(f'检查点超过 {MAX_CHECKPOINTS} 条，拒绝丢弃')
        entry = {'operationId': operation_id, 'kind': kind, 'phase': phase, 'status': status,
                 'evidence': evidence, 'attempt': attempt, 'at': now, **({'source': source} if source else {})}
        journal.append(entry)
        entries.append(entry)
    state = _operation_state(entries)
    return {'operationId': operation_id, 'kind': kind, 'state': state, 'allowed': allowed, 'appended': append,
            'pending': state in {'intent', 'unknown'}}
