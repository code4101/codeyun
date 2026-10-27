"""Engineering supervision of task attempts (runs before readiness/planning; no LLM, no launch, no writeback).

``reconcile_attempts`` reads the owner's running/retry_wait/verifying tasks
and any task still holding locks, consults each attached LocalJob outside
the task transaction, stops deadline-exceeded exact actors outside the
mutex, then re-reads every task under ``scheduler_guard`` and applies only
transitions whose snapshot (version/state/attempt/nonce, no cancel request)
is unchanged. Exact identities (session ``worker``/``child``/``lastChild``
plus the job's ``worker_pid``/``worker_started_at``) are authoritative;
``scheduling.stop_proof`` decides whether a stop is proven. It never
spawns, never increments generations (``claim_next`` does) and never
churns ``version`` for observation or lock cleanup.
"""
from __future__ import annotations

import os
import time

from sqlmodel import Session, select

from backend.db import engine
from backend.models import TaskPoolItem, TaskPoolLock

from . import store
from .attempt_state import retry_backoff
from .scheduling import scheduler_guard, stop_proof
from .worker import process_alive, recovery_decision

WATCHED = ('running', 'retry_wait', 'verifying')
QUEUED = ('planning', 'waiting', 'ready')  # selected only once their persisted deadline passed
LIVE_PHASES = QUEUED + WATCHED  # unaccepted phases bounded by ``deadline_at``
COUNTS = ('examined', 'live', 'grace', 'interrupted', 'notStarted', 'launchUnknown', 'deadline', 'recovered',
          'attention', 'released', 'stale', 'jobUnknown')
_UNKNOWN = object()


def _job_identity(job) -> dict:
    pid, created = getattr(job, 'worker_pid', None), getattr(job, 'worker_started_at', None)
    return {'pid': int(pid), 'created': created} if pid and created is not None else {}


def _snapshot(task) -> tuple:
    session = task.session_json or {}
    return task.version, task.state, task.attempt_count, session.get('nonce'), bool(session.get('cancelRequestedAt'))


def _actors(task, job) -> list[dict]:
    session = task.session_json or {}
    found = [session[k] for k in ('worker', 'child', 'lastChild') if session.get(k)] + [_job_identity(job)]
    exact = [i for i in found if isinstance(i, dict) and i.get('pid') and i.get('created') is not None]
    return [i for i in {(i['pid'], i['created']): i for i in exact}.values() if int(i['pid']) != os.getpid()]


def _read_job(get_job, job_id):
    if not job_id:
        return None
    try:
        return get_job(job_id)
    except Exception:
        return _UNKNOWN


def reconcile_attempts(owner_id: int, *, db_engine=engine, lock_root=None, now: float | None = None,
                       is_alive=process_alive, get_job=None, stop_actors=None, cancel_job=None,
                       launch_grace_seconds: float = 45) -> dict:
    """One supervision pass for ``owner_id``; returns counts ``{examined, live, grace, interrupted,
    notStarted, launchUnknown, deadline, recovered, attention, released, stale, jobUnknown}``.

    running: live worker/child/job -> untouched; unstarted claim within
    ``launch_grace_seconds`` -> untouched (the coordinator launches it once);
    unstarted past grace with no live job -> ``retry_wait`` (``not_started``,
    stop proven, late jobs are fenced by ``start_attempt``); started worker
    stopped without finishing -> ``retry_wait`` (``interrupted``); launching
    without a known child or unprovable ownership -> ``needs_attention``
    keeping locks. At ``deadline_at`` (any unaccepted phase: planning, waiting,
    ready, running, retry_wait, verifying) an active attempt job is cancelled
    and live exact task actors stopped outside the mutex, then the fenced task
    becomes ``needs_attention`` (``deadline``) with input, outputs and history
    kept; an unfinished current attempt gets outcome ``deadline`` (a root
    without attempts gets no entry). Locks are released only when the stop is
    proven; a surviving actor keeps them until the cleanup below sees it dead.
    The planner job is not touched (the version change stales its result). retry_wait past ``retry_at`` with proven stop:
    ``worker.recovery_decision`` -> resume/handoff = ``ready`` with
    ``session_json.nextMode``, else ``needs_attention``; old locks released.
    retry_wait with no live actor but unprovable ownership -> ``needs_attention``
    keeping locks (never left waiting forever, never replayed).
    verifying/terminal/attention (cancelled ones included): locks released once
    the stop is proven. Completed tasks (e.g. pending writeback) never expire.
    A cancel request fences running/retry_wait (the cancel owner finishes
    them); an unreadable job leaves the task untouched (``jobUnknown``).
    """
    now = time.time() if now is None else now
    if get_job is None:
        from backend.core.jobs.local_runtime import get_local_job_run

        def get_job(job_id):
            return get_local_job_run(job_id, db_engine=db_engine)
    counts = dict.fromkeys(COUNTS, 0)
    with Session(db_engine) as session:
        locked = select(TaskPoolLock.task_id)
        rows = list(session.exec(select(TaskPoolItem).where(TaskPoolItem.owner_id == owner_id).where(
            TaskPoolItem.state.in_(WATCHED) | TaskPoolItem.id.in_(locked)
            | (TaskPoolItem.state.in_(QUEUED) & (TaskPoolItem.deadline_at <= now)))))
        snapshots = {t.id: _snapshot(t) for t in rows}
        job_ids = {t.id: (t.session_json or {}).get('jobId') for t in rows}
    jobs = {tid: _read_job(get_job, jid) for tid, jid in job_ids.items()}
    overdue = [t for t in rows if t.state in LIVE_PHASES and t.deadline_at and now >= t.deadline_at
               and not snapshots[t.id][4] and jobs[t.id] is not _UNKNOWN]
    for task in overdue:  # outside mutex/transaction; the stop proof is rechecked below
        job = jobs[task.id]
        active_job = job is not None and getattr(job, 'status', '') in ('queued', 'running')
        live = [i for i in _actors(task, job) if is_alive(i)]
        if not (active_job or live):
            continue  # e.g. an unstarted planning root: nothing to kill
        if stop_actors is None or cancel_job is None:
            from .supervisor import default_cancel_job, default_stop
            stop_actors, cancel_job = stop_actors or default_stop, cancel_job or default_cancel_job
        try:
            if active_job:
                cancel_job(job_ids[task.id], db_engine)
            if live:
                stop_actors(live)
        except Exception:
            pass
    overdue_ids = {t.id for t in overdue}
    with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
        for task_id, snap in snapshots.items():
            task = session.get(TaskPoolItem, task_id)
            if task is None or _snapshot(task) != snap or (snap[4] and snap[1] in ('running', 'retry_wait')):
                counts['stale'] += 1
                continue
            counts['examined'] += 1
            if jobs[task_id] is _UNKNOWN:
                counts['jobUnknown'] += 1
                continue
            outcome = _decide(session, task, jobs[task_id], now, is_alive, launch_grace_seconds, task_id in overdue_ids)
            if outcome:
                counts[outcome] += 1
        session.commit()
    return counts


def _decide(session, task, job, now, is_alive, grace, overdue) -> str:
    identity = _job_identity(job)
    job_live = getattr(job, 'status', '') == 'running' and bool(identity) and is_alive(identity)
    proof = stop_proof(task, is_alive)
    stopped = proof == '' and not job_live
    session_json = dict(task.session_json or {})
    if overdue:
        return _deadline(session, task, now, stopped, session_json)
    if task.state == 'running':
        return _running(session, task, now, proof, job_live, grace, session_json)
    if task.state == 'retry_wait':
        if proof == 'actor_alive' or job_live:
            return 'live'
        if proof:  # no live actor but ownership unprovable (e.g. launching without child): never replay
            _attention(session, task, proof, release=False)
            return 'launchUnknown'
        if task.retry_at and now < task.retry_at:
            return ''
        decision = recovery_decision(task, now=now, is_alive=is_alive)
        if decision['action'] == 'wait':
            return 'live'
        if decision['action'] in ('resume', 'handoff'):
            store.transition(session, task, from_states=('retry_wait',), event='attempt_recovery',
                             event_payload={'action': decision['action'], 'reason': decision['reason']},
                             state='ready', retry_at=None, error='', wait_reason='',
                             session_json={**session_json, 'nextMode': decision['action'],
                                           'stopConfirmedAt': session_json.get('stopConfirmedAt') or now})
            store.release(session, task.id)
            return 'recovered'
        _attention(session, task, decision['reason'], release=True)
        return 'attention'
    if stopped and store.task_locks(session, task.id):
        store.release(session, task.id)  # verifying/terminal/attention: lock rows only, no version bump
        return 'released'
    return ''


def _attention(session, task, reason: str, *, release: bool, **changes) -> None:
    store.transition(session, task, event='attention', event_payload={'reason': reason}, state='needs_attention',
                     attention_reason=reason, wait_reason='', retry_at=None, **changes)
    if release:
        store.release(session, task.id)


def _deadline(session, task, now, stopped, session_json) -> str:
    attempts = [dict(a) for a in task.attempts_json or []]
    if task.attempt_count and attempts and attempts[-1].get('n') == task.attempt_count             and not attempts[-1].get('endedAt'):
        attempts[-1].update(endedAt=now, outcome='deadline', error='deadline')
    if stopped and task.attempt_count:
        session_json['stopConfirmedAt'] = session_json.get('stopConfirmedAt') or now
    _attention(session, task, 'deadline', release=stopped, error='deadline',
               attempts_json=attempts, session_json=session_json)
    return 'deadline'


def _running(session, task, now, proof, job_live, grace, session_json) -> str:
    attempts = [dict(a) for a in task.attempts_json or []]
    entry = attempts[-1] if attempts and attempts[-1].get('n') == task.attempt_count else {}
    if proof == 'actor_alive' or job_live:
        return 'live'
    started = bool(session_json.get('workerStartedAt'))
    if not started and now - (entry.get('startedAt') or task.updated_at) < grace:
        return 'grace'  # the coordinator launches the queued job exactly once; never spawned here
    if proof:  # launching without a known child / unprovable ownership: never replay
        _attention(session, task, proof, release=False)
        return 'launchUnknown'
    outcome = 'interrupted' if started else 'not_started'
    entry.update(endedAt=now, outcome=outcome, error=outcome)
    session_json['stopConfirmedAt'] = session_json.get('stopConfirmedAt') or now
    store.transition(session, task, from_states=('running',), event='attempt_failed',
                     event_payload={'attempt': task.attempt_count, 'error': outcome}, state='retry_wait',
                     error=outcome, retry_at=now + retry_backoff(1), attempts_json=attempts, session_json=session_json)
    return 'interrupted' if started else 'notStarted'
