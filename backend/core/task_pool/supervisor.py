"""Owner controls of the task pool: cancel, retry and replan.

Each control validates owner, active superuser and ``expected_version`` under
``scheduling.scheduler_guard`` and returns a detached ``TaskPoolItem``. Errors:
``KeyError`` (missing/foreign task), ``store.StaleTask`` (version moved),
``ValueError`` (not allowed), ``RuntimeError`` (unsafe now: a live or unproven
actor, unknown external outcome, active children). Locks are released only
after the old actors are proven stopped. Mode and counters change at claim,
never here. ``wake()`` is only a hint; the database stays authoritative.
"""
from __future__ import annotations

import os
import threading
import time

from sqlmodel import Session

from backend.db import engine
from backend.models import User

from . import store
from .scheduling import (ACTIVE, DEFAULT_TASK_SECONDS, actor_identities, default_is_alive, scheduler_guard,
                         stop_proof)
from .worker import MISMATCH, unresolved_operations

WAKE = threading.Event()
PENDING = frozenset({'planning', 'waiting', 'ready', 'retry_wait'})


def wake() -> None:
    """Hint the supervisor loop to tick now."""
    WAKE.set()


def _load(session, task_id: str, owner_id: int, expected_version) -> store.TaskPoolItem:
    task = store.require(session, task_id, owner_id)
    user = session.get(User, owner_id)
    if user is None or not user.is_active or not user.is_superuser:
        raise ValueError('只有有效的超级用户可以控制任务')
    if expected_version is not None and task.version != expected_version:
        raise store.StaleTask(task_id)
    if task.state == 'completed' and (task.outputs_json or {}).get('accepted') is True:
        raise ValueError('已验收的任务不能再控制')
    return task


def _detached(session, task):
    session.refresh(task)
    session.expunge(task)
    return task


def _descendants(session, task) -> list:
    found, queue = [], [task]
    while queue:
        for child in store.children(session, queue.pop()):
            found.append(child)
            queue.append(child)
    return found


def _exact(identity) -> bool:
    return isinstance(identity, dict) and bool(identity.get('pid')) and identity.get('created') is not None


def _stop_proof(task, is_alive) -> str:
    """'' when no earlier actor can act (``scheduling.stop_proof``); else a readable reason."""
    reason = stop_proof(task, is_alive)
    return '上一次执行的进程仍在运行' if reason == 'actor_alive' else reason


def default_stop(identities: list[dict]) -> None:
    """Stop verified process trees: descendants only from a root matching PID + creation; never self."""
    import psutil
    from backend.core.agents.background import process_alive, stop_exact
    owned = []
    for identity in identities:
        if not _exact(identity) or int(identity['pid']) == os.getpid() or not process_alive(identity):
            continue
        try:
            kids = psutil.Process(int(identity['pid'])).children(recursive=True)
            owned += [{'pid': p.pid, 'created': p.create_time()} for p in kids if p.pid != os.getpid()]
        except psutil.Error:
            pass
        owned.append(identity)
    stop_exact(owned)


def default_cancel_job(job_id: str, db_engine) -> None:
    from backend.core.jobs.local_runtime import request_local_job_cancel
    try:
        request_local_job_cancel(job_id, db_engine=db_engine, terminate=False)
    except (KeyError, ValueError, RuntimeError, LookupError):
        pass  # Unknown or already terminal job: nothing left to stop there.


def _finish_cancel(session, task, now: float, reason: str = '') -> None:
    """Cancelled with stop proof (or ``needs_attention`` keeping its locks when unproven)."""
    stamp = {**(task.session_json or {}), 'cancelRequestedAt': (task.session_json or {}).get('cancelRequestedAt', now)}
    if reason:
        store.transition(session, task, event='attention', event_payload={'reason': reason},
                         state='needs_attention', attention_reason=reason, wait_reason='', session_json=stamp)
        return
    if actor_identities(task) or task.state == 'running':
        stamp['stopConfirmedAt'] = now
    store.transition(session, task, event='cancelled', state='cancelled', wait_reason='', retry_at=None,
                     session_json=stamp, finished_at=now)
    store.release(session, task.id)


def cancel_task(task_id: str, owner_id: int, expected_version: int | None = None, *, db_engine=engine,
                lock_root=None, stop=None, is_alive=None, cancel_job=None) -> store.TaskPoolItem:
    """Cancel a task and its unfinished descendants; accepted receipts stay.

    1. Under the guard: mark ``cancelRequestedAt`` (a claimed attempt that has
       not started must not start) and capture each target's actors and job.
       Targets without any actor are cancelled right away.
    2. Guard released: cancel known jobs and stop only exact verified trees.
    3. Under the guard again, per unchanged generation: proven stopped ->
       ``cancelled`` and locks released; alive or unknown -> ``needs_attention``
       with locks retained.
    """
    stop, is_alive = stop or default_stop, is_alive or default_is_alive
    cancel_job = cancel_job or default_cancel_job
    now = time.time()
    pending, jobs = [], []
    with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
        task = _load(session, task_id, owner_id, expected_version)
        if task.state == 'cancelled':
            return _detached(session, task)
        for item in [task, *_descendants(session, task)]:
            if item.state in ('completed', 'cancelled'):
                continue
            actors, job_id = actor_identities(item), (item.session_json or {}).get('jobId', '')
            if not actors:  # Unstarted claim or no attempt: cancel now; unproven: attention, locks kept.
                _finish_cancel(session, item, now, _stop_proof(item, is_alive))
                jobs += [job_id] if job_id else []
                continue
            store.transition(session, item, event='cancel_requested',
                             session_json={**(item.session_json or {}), 'cancelRequestedAt': now})
            pending.append((item.id, item.attempt_count, list(actors.values()), job_id))
        session.commit()
    for job_id in jobs:
        cancel_job(job_id, db_engine)
    for _, _, identities, job_id in pending:
        if job_id:
            cancel_job(job_id, db_engine)
        stop([i for i in identities if _exact(i)])
    with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
        for item_id, generation, _, _ in pending:
            item = store.get(session, item_id)
            if item is None or item.attempt_count != generation or item.state in ('completed', 'cancelled'):
                continue  # A newer generation or a finished task owns the row now.
            _finish_cancel(session, item, now, _stop_proof(item, is_alive))
        session.commit()
        return _detached(session, store.require(session, task_id, owner_id))


def _reopen_checks(session, task, is_alive) -> None:
    """Raise unless no old actor, external operation or child of ``task`` can still act."""
    if task.state == 'running':
        raise RuntimeError('任务正在运行，请先取消')
    reason = _stop_proof(task, is_alive)
    if reason:
        raise RuntimeError(reason)
    if unresolved_operations(task):
        raise RuntimeError('存在结果未知的外部操作，需要人工确认')
    for child in _descendants(session, task):
        if child.state in ACTIVE - PENDING or _stop_proof(child, is_alive):
            raise RuntimeError(f'子任务仍在执行：{child.id}')


def _retire_plan(session, task, now: float) -> dict:
    """Cancel pending children of the current plan; returns the plan with history (no subtaskIds)."""
    for child in _descendants(session, task):
        if child.state in PENDING:
            store.transition(session, child, event='retired', event_payload={'reason': 'replanned'},
                             state='cancelled', wait_reason='', finished_at=now)
            store.release(session, child.id)
    plan = task.plan_json or {}
    return {'revision': plan.get('revision', 0), 'previousPlans': [
        *plan.get('previousPlans', []), {k: v for k, v in plan.items() if k != 'previousPlans'}]}


def _mismatched(task) -> bool:
    session, last = task.session_json or {}, (task.attempts_json or [{}])[-1]
    observed = session.get('observedSessionId')
    return MISMATCH in {task.error, last.get('error')} or bool(observed and observed != session.get('sessionId'))


def retry_task(task_id: str, owner_id: int, expected_version: int | None = None, *, db_engine=engine,
               lock_root=None, is_alive=None, now: float | None = None) -> store.TaskPoolItem:
    """Explicitly run one more attempt of a stopped task (beyond automatic recovery budgets).

    Resumes the confirmed session when there is one, else hands off with a
    recap (or starts fresh before any attempt): ``session_json.nextMode``.
    History, counters and input stay; the deadline is renewed once here.
    """
    is_alive, now = is_alive or default_is_alive, time.time() if now is None else now
    with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
        task = _load(session, task_id, owner_id, expected_version)
        if task.state not in ('failed', 'cancelled', 'needs_attention', 'completed', 'retry_wait'):
            raise ValueError(f'任务当前状态不能重试：{task.state}')
        _reopen_checks(session, task, is_alive)
        prev = dict(task.session_json or {})
        prev.pop('cancelRequestedAt', None)
        mode = ('resume' if prev.get('sessionId') and prev.get('sessionConfirmed') and not _mismatched(task)
                else 'handoff' if task.attempt_count else 'fresh')
        plan, state = task.plan_json or {}, 'ready' if (task.plan_json or {}).get('action') else 'planning'
        if plan.get('subtaskIds'):  # A split/revised parent never runs itself: back to the planner.
            plan, state = _retire_plan(session, task, now), 'planning'
        store.transition(session, task, event='retry', event_payload={'mode': mode}, state=state, plan_json=plan,
                         session_json={**prev, 'nextMode': mode}, wait_reason='', error='', attention_reason='',
                         retry_at=None, finished_at=None, deadline_at=now + DEFAULT_TASK_SECONDS)
        store.release(session, task.id)
        session.commit()
        wake()
        return _detached(session, task)


def replan_task(task_id: str, owner_id: int, expected_version: int | None = None, *, db_engine=engine,
                lock_root=None, is_alive=None, now: float | None = None) -> store.TaskPoolItem:
    """Send a stopped or waiting task back to the planner.

    Refused while it, a descendant or an old actor can still act. Pending
    children of the current revision are retired (cancelled); accepted
    children, outputs, attempts and the original input stay as evidence.
    """
    is_alive, now = is_alive or default_is_alive, time.time() if now is None else now
    with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
        task = _load(session, task_id, owner_id, expected_version)
        if task.state == 'planning':
            raise ValueError('任务已在等待规划')
        _reopen_checks(session, task, is_alive)
        store.transition(session, task, event='replan', state='planning', wait_reason='', error='',
                         attention_reason='', retry_at=None, finished_at=None, deadline_at=now + DEFAULT_TASK_SECONDS,
                         plan_json=_retire_plan(session, task, now))
        store.release(session, task.id)
        session.commit()
        wake()
        return _detached(session, task)


TICK_SECONDS = 5.0


async def supervisor_loop(*, tick=None, interval: float = TICK_SECONDS) -> None:
    """Run ``coordinator.tick`` forever off the event loop: on ``wake()`` or every ``interval`` seconds.

    Ticks run in a worker thread (SQLite/artifact I/O never blocks the UI
    loop). An unexpected error is logged by type and the next tick retries;
    there is no provider fallback. Cancellation stops the loop only; durable
    jobs keep running and are reconciled by the next process.
    """
    import asyncio
    import logging
    if tick is None:
        from .coordinator import tick
    log = logging.getLogger(__name__)
    while True:
        WAKE.clear()  # A wake during the tick triggers the next one at once.
        try:
            await asyncio.to_thread(tick)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.error('task pool supervisor tick failed (%s)', type(exc).__name__)
        await asyncio.to_thread(WAKE.wait, interval)
