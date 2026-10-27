"""Deterministic scheduling of the task pool.

Every scheduling decision that reads and then changes locks or claims tasks -
readiness reconciliation, atomic claim of a ready task, and the supervisor's
lock release after a confirmed stop - runs inside ``scheduler_guard`` for the
task database. The guard is one cross-process mutex per database identity, so
threads and processes sharing a database serialize, while different databases
(tests, other instances) stay independent. Row versions still fence every
write; the guard only removes check-then-act races between schedulers.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from filelock import FileLock
from sqlmodel import Session

from . import store
from .resources import canonical_claims

GUARD_TIMEOUT = 30.0


def database_identity(db_engine) -> str:
    """Stable identity of the database behind ``db_engine`` (no credentials)."""
    url = db_engine.url
    if url.get_backend_name() == 'sqlite' and url.database not in (None, '', ':memory:'):
        path = os.path.normcase(os.path.realpath(url.database)).replace('\\', '/')
        return 'sqlite:' + path
    return url.render_as_string(hide_password=True)


def default_lock_root() -> Path:
    from backend.core.settings import get_settings
    return get_settings().data_dir / 'task-pool' / 'locks'


def guard_path(db_engine, lock_root: Path | str | None = None) -> Path:
    key = hashlib.sha256(database_identity(db_engine).encode()).hexdigest()[:32]
    root = Path(lock_root) if lock_root is not None else default_lock_root()
    root.mkdir(parents=True, exist_ok=True)
    return root / f'scheduler-{key}.lock'


@contextmanager
def scheduler_guard(db_engine, *, lock_root: Path | str | None = None, timeout: float = GUARD_TIMEOUT):
    """Hold the scheduler mutex of ``db_engine``'s database; released on any exit.

    Open the task write transaction inside the guard and commit before leaving
    it. Launching jobs (their own transactions) happens after the guard.
    Raises ``filelock.Timeout`` when another scheduler holds it too long.
    """
    lock = FileLock(str(guard_path(db_engine, lock_root)), timeout=timeout, thread_local=False)
    with lock:
        yield


# ---------------------------------------------------------------- readiness

ACTIVE = frozenset({'planning', 'waiting', 'ready', 'running', 'retry_wait', 'verifying'})
STOPPED = frozenset({'failed', 'cancelled', 'needs_attention'})
DEFAULT_TASK_SECONDS = 21600  # Bounded default deadline set on the first claim.
MAX_REVISIONS = 3  # Planner revisions per root (future coordinator).
# Ready-task wait reasons owned by ``claim_next``; readiness keeps them to avoid churn.
CLAIM_REASONS = ('capacity', 'resource', 'actor_alive')


def default_is_alive(identity) -> bool:
    from .worker import process_alive
    return process_alive(identity)


def actor_identities(task) -> dict:
    """Recorded ``worker``/``child``/``lastChild`` identities of the current attempt."""
    session = task.session_json or {}
    return {name: session[name] for name in ('worker', 'child', 'lastChild') if session.get(name)}


def _prior_active(session, prior, is_alive) -> bool:
    """An earlier root still owns the conversation: active itself, live children or live actors."""
    if prior.state in ACTIVE:
        return True
    if any(is_alive(identity) for identity in actor_identities(prior).values()):
        return True
    rows = store.list_tasks(session, prior.owner_id, states=ACTIVE, root_id=prior.id, limit=None)
    return any(row.id != prior.id for row in rows)


def _accepted(task) -> bool:
    return task.state == 'completed' and (task.outputs_json or {}).get('accepted') is True


def _record(task) -> dict:
    """Deep-copied accepted receipt; later edits of the upstream row can't leak in."""
    return json.loads(json.dumps({'taskId': task.id, 'version': task.version, 'inputHash': task.input_hash,
                                  'outputs': task.outputs_json or {}}, ensure_ascii=False))


def _evaluate(session, task, now: float, is_alive) -> dict:
    """Target column values of one waiting/ready task (pure read)."""
    def attention(reason):
        return {'state': 'needs_attention', 'attention_reason': reason, 'wait_reason': ''}

    if task.deadline_at is not None and now >= task.deadline_at:
        return attention('已超过截止时间')
    records = []
    for dep_id in task.depends_on or []:
        dep = store.get(session, dep_id)
        if dep is None or dep.owner_id != task.owner_id:
            return attention(f'前置任务不存在：{dep_id}')
        if dep.state in STOPPED:
            return {'state': 'waiting', 'wait_reason': f'前置任务未成功（{dep.state}）：{dep_id}'}
        if not _accepted(dep):
            return {'state': 'waiting', 'wait_reason': 'dependencies'}
        records.append(_record(dep))
    child_ids = (task.plan_json or {}).get('subtaskIds') or []
    if child_ids:
        kids = []
        for child_id in child_ids:
            child = store.get(session, child_id)
            if child is None or child.owner_id != task.owner_id or child.parent_id != task.id:
                return attention(f'子任务不存在：{child_id}')
            if child.state in STOPPED:
                return attention(f'子任务未成功（{child.state}）：{child_id}')
            if not _accepted(child):
                return {'state': 'waiting', 'wait_reason': 'subtasks'}
            kids.append(_record(child))
        return {'state': 'verifying', 'wait_reason': '', 'input_artifacts': records + kids,
                'outputs_json': {**(task.outputs_json or {}), 'children': kids}}
    if task.kind == 'submission' and not task.parent_id:
        for prior_id in ((task.input_json or {}).get('context') or {}).get('priorTaskIds') or []:
            prior = store.get(session, prior_id)
            if prior is not None and prior.owner_id == task.owner_id and _prior_active(session, prior, is_alive):
                return {'state': 'waiting', 'wait_reason': f'等待同一对话的前序任务：{prior_id}'}
    return {'state': 'ready', 'wait_reason': '', 'input_artifacts': records}


def reconcile_readiness(db_engine, owner_id: int, *, now: float | None = None,
                        lock_root: Path | str | None = None, is_alive=None) -> list[str]:
    """Move the owner's waiting/ready tasks to their current wait condition; returns changed IDs.

    Only ``waiting``/``ready`` rows are touched: prerequisites need completed
    *and* accepted outputs; a failed one keeps the dependent visibly waiting
    until it is retried and accepted. Split/revised parents never run again:
    they wait for ``plan_json.subtaskIds`` and become ``verifying`` once all are
    accepted. Same-conversation ``priorTaskIds`` only order roots (context,
    not success prerequisites) while they, their children or recorded actors
    are alive. A claim-owned ready reason is kept. Unchanged conditions write nothing. Locks are
    never released here. ``StaleTask`` rolls the whole tick back.
    """
    now = time.time() if now is None else now
    is_alive = is_alive or default_is_alive
    changed = []
    with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
        for task in store.list_tasks(session, owner_id, states=('waiting', 'ready'), limit=None):
            if _apply(session, task, _evaluate(session, task, now, is_alive)):
                changed.append(task.id)
        session.commit()
    return changed


def _apply(session, task, target: dict) -> bool:
    """Write ``target`` unless the row already has it; False when nothing changed."""
    if (target['state'] == 'ready' == task.state and task.wait_reason.split(':')[0] in CLAIM_REASONS):
        target = {**target, 'wait_reason': task.wait_reason}
    if all(getattr(task, key) == value for key, value in target.items()):
        return False
    event = {'ready': 'ready', 'verifying': 'subtasks_accepted', 'needs_attention': 'attention'}
    store.transition(session, task, from_states=(task.state,), event=event.get(target['state']),
                     event_payload={'reason': target['wait_reason'] or target.get('attention_reason', '')}, **target)
    return True


# ---------------------------------------------------------------- claim

UNKNOWN_OWNER = '上一次执行的进程归属未知，无法确认已停止'


def stop_proof(task, is_alive) -> str:
    """'' when no earlier actor of ``task`` can still act; else ``actor_alive`` or an attention reason.

    Proof is: no attempt yet, an explicit ``stopConfirmedAt``, an unstarted
    claim (nonce, no ``workerStartedAt``, no actors), or every recorded actor
    with an exact dead identity. A started worker without recorded actors, or
    a ``launching`` phase without ``lastChild``, cannot prove an unregistered
    child is gone.
    """
    actors = actor_identities(task)
    if any(is_alive(identity) for identity in actors.values()):
        return 'actor_alive'
    session = task.session_json or {}
    if task.attempt_count == 0 or session.get('stopConfirmedAt'):
        return ''
    if not actors and session.get('nonce') and not session.get('workerStartedAt'):
        return ''
    if session.get('phase') == 'launching' and not session.get('lastChild') and not session.get('child'):
        return UNKNOWN_OWNER
    exact = all(isinstance(i, dict) and i.get('pid') and i.get('created') is not None for i in actors.values())
    return '' if actors and exact else UNKNOWN_OWNER


def _next_session(task, now: float) -> tuple[dict, dict]:
    """``(session_json, attempt history entry)`` of the next attempt."""
    prev = task.session_json or {}
    mode = (prev.get('nextMode') or 'fresh') if task.attempt_count else 'fresh'
    previous = [*prev.get('previousSessionIds', [])]
    if prev.get('sessionId') and prev['sessionId'] not in previous:
        previous.append(prev['sessionId'])
    session_id = prev.get('sessionId', '') if mode == 'resume' else ''
    if mode == 'resume' and not (session_id and prev.get('sessionConfirmed')):
        raise ValueError('没有可恢复的已确认会话')
    n = task.attempt_count + 1
    state = {'attempt': n, 'nonce': uuid.uuid4().hex, 'mode': mode, 'jobId': '', 'worker': {}, 'child': {},
             'lastChild': {}, 'sessionId': session_id, 'sessionConfirmed': bool(session_id), 'progress': '',
             'progressAt': now, 'heartbeatAt': now, 'previousSessionIds': previous, 'providerRetries': 0}
    entry = {'n': n, 'mode': mode, 'provider': task.executor, 'sessionId': session_id,
             'sessionConfirmed': bool(session_id), 'startedAt': now, 'endedAt': None, 'error': '', 'outcome': '',
             'previousSessionIds': list(previous)}
    return state, entry


def _hold(session, task, reason: str) -> None:
    """Keep a ready task ready with a visible claim reason (written only when it changes)."""
    if task.wait_reason != reason:
        store.transition(session, task, from_states=('ready',), wait_reason=reason)


def claim_next(db_engine, owner_id: int, *, max_parallel: int = 2, now: float | None = None,
               lock_root: Path | str | None = None, is_alive=None) -> dict | None:
    """Atomically claim the owner's oldest runnable ready task; ``{taskId, attempt, nonce, mode}`` or None.

    One transaction under ``scheduler_guard``: re-evaluates readiness, checks
    capacity, the old attempt's actors and all resource locks (all-or-none,
    shared across owners), then commits running state, the new generation,
    nonce, session, attempt history, lock rows and the default deadline
    together. Creating and launching the LocalJob is the caller's next step.
    """
    from backend.models import User
    now = time.time() if now is None else now
    is_alive = is_alive or default_is_alive
    with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
        user = session.get(User, owner_id)
        if user is None or not user.is_active or not user.is_superuser:
            return None
        running = len(store.list_tasks(session, owner_id, states=('running',), limit=None))
        claim = None
        for task in store.list_tasks(session, owner_id, states=('ready',), limit=None):
            target = _evaluate(session, task, now, is_alive)
            if target['state'] != 'ready':
                _apply(session, task, target)
                continue
            if running >= max_parallel:
                _hold(session, task, 'capacity')
                continue
            gate = stop_proof(task, is_alive)
            if gate:
                if gate == 'actor_alive':
                    _hold(session, task, gate)
                else:
                    _apply(session, task, {'state': 'needs_attention', 'attention_reason': gate, 'wait_reason': ''})
                continue
            try:
                state, entry = _next_session(task, now)
            except ValueError as exc:
                _apply(session, task, {'state': 'needs_attention', 'attention_reason': str(exc), 'wait_reason': ''})
                continue
            claims = canonical_claims(task.resources, task.workspace)
            conflict = store.try_acquire(session, task, claims, state['attempt'])
            if conflict:
                _hold(session, task, 'resource:' + conflict[1]['key'])
                continue
            mode = state['mode']
            store.transition(session, task, from_states=('ready',), event='claimed',
                             event_payload={'attempt': state['attempt'], 'mode': mode},
                             state='running', wait_reason='', attempt_count=state['attempt'], session_json=state,
                             attempts_json=[*(task.attempts_json or []), entry],
                             input_artifacts=target['input_artifacts'],
                             resume_count=task.resume_count + (mode == 'resume'),
                             handoff_count=task.handoff_count + (mode == 'handoff'),
                             deadline_at=task.deadline_at or now + DEFAULT_TASK_SECONDS,
                             started_at=task.started_at or now)
            claim = {'taskId': task.id, 'attempt': state['attempt'], 'nonce': state['nonce'], 'mode': mode}
            break
        session.commit()
    return claim
