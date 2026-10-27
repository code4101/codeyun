"""Engineering supervision of the owner's single planner run (no model calls, no job creation).

``reconcile_planner`` reads ``TaskPlannerSetting.planner_run`` and its LocalJob
outside any transaction, records whitelisted actor observations in
``planner_run.activity`` (never on tasks), applies a successful result via
``plan_apply.apply_plan_result`` outside the scheduler guard, and at the
run's absolute ``deadline`` cancels the job and stops exact actors outside
the guard. Every write re-reads the run under ``scheduler_guard`` and is
fenced by ``(id, state, jobId)``.

Expected planner job (``task-pool.plan``): ``input_json.planRunId`` names the
run, ``user_id`` the owner; ``result_json`` is ``PlannerResult.to_dict()``
(optionally with ``planRunId``); ``__progress__.metadata`` may carry
``worker``/``child``/``lastChild`` ``{pid, created}``, ``sessionId`` and
``phase`` (``'launching'`` until the native child is registered).

A run stays active (blocking any replacement) while any recorded actor is
alive or ownership can't be proven; only then is ``attentionReason`` set.
A failed run marks its still-current targets ``needs_attention`` (explicit
replan retries); nothing re-plans or falls back to another backend here.
"""
from __future__ import annotations

import time

from sqlmodel import Session

from backend.db import engine
from backend.models import TaskPlannerSetting

from . import store
from .plan_apply import error_code
from .scheduling import scheduler_guard
from .worker import process_alive

PLAN_JOB = 'task-pool.plan'
WATCHED = ('preparing', 'queued', 'running', 'deferred')
LAUNCH_GRACE = 45.0
FAILURE_BACKOFF = 60.0
ACTIVE_JOB = ('queued', 'running')
NATIVE = ('cc', 'codex')
UNPROVEN = '规划进程无法确认已停止，需要人工处理'
ALIVE = '规划进程仍在运行'
_UNKNOWN = object()


def _identity(value) -> dict | None:
    """``{pid, created}``; ``{'pid'}`` alone (unknown creation) is kept so it can block."""
    if not isinstance(value, dict) or not value.get('pid'):
        return None
    try:
        created = value.get('created')
        return {'pid': int(value['pid']), 'created': None if created is None else float(created)}
    except (TypeError, ValueError):
        return None


def _observe(run: dict, job, result: dict) -> dict:
    """Whitelisted activity: actor identities, session ID and phase. ``lastChild`` is never forgotten."""
    old = dict(run.get('activity') or {})
    meta = (((getattr(job, 'result_json', None) or {}).get('__progress__') or {}).get('metadata') or {}) if job else {}
    meta = meta if isinstance(meta, dict) else {}
    worker = _identity(meta.get('worker')) or old.get('worker')
    pid, created = getattr(job, 'worker_pid', None), getattr(job, 'worker_started_at', None)
    if pid and created is not None:
        worker = {'pid': int(pid), 'created': float(created)}
    child = _identity(meta.get('child'))
    last = (_identity(result.get('process')) or _identity(meta.get('lastChild')) or child
            or old.get('lastChild') or old.get('child'))
    session, runtime = meta.get('session'), meta.get('runtime')
    session_id = meta.get('sessionId') or (session.get('id') if isinstance(session, dict) else session)
    phase = meta.get('phase') or (runtime.get('phase') if isinstance(runtime, dict) else '')
    activity = {'worker': worker, 'child': child, 'lastChild': last,
                'sessionId': str(session_id or old.get('sessionId') or '')[:200],
                'phase': str(phase or old.get('phase') or '')[:40]}
    return {k: v for k, v in activity.items() if v}


def _proof(activity: dict, is_alive, backend: str = '') -> str:
    """'' when every recorded actor is proven gone; else ``ALIVE`` or ``UNPROVEN``.

    ``phase == 'launching'`` without a child is uncertain only for native
    backends (a CLI child may exist unregistered); Ollama's HTTP call runs
    inside the registered worker, so its worker's death is proof.
    """
    actors = [activity.get(k) for k in ('worker', 'child', 'lastChild') if activity.get(k)]
    if any(a.get('created') is not None and is_alive(a) for a in actors):
        return ALIVE
    if any(a.get('created') is None for a in actors):
        return UNPROVEN
    if (backend in NATIVE and activity.get('phase') == 'launching'
            and not (activity.get('child') or activity.get('lastChild'))):
        return UNPROVEN  # The worker's death alone can't prove an unregistered child is gone.
    return ''


def _backend(run: dict) -> str:
    return str((run.get('config') or {}).get('backend') or '')


def _job_ok(job, run: dict, owner_id: int) -> bool:
    payload = getattr(job, 'input_json', None) or {}
    return (getattr(job, 'job_type', '') == PLAN_JOB and getattr(job, 'user_id', None) == owner_id
            and payload.get('planRunId') == run.get('id'))


def _result(job, run: dict) -> dict | None:
    raw = dict(getattr(job, 'result_json', None) or {})
    raw.pop('__progress__', None)
    if raw.get('planRunId', run.get('id')) != run.get('id'):
        return None  # A result of another run is never applied here.
    return raw


def _read_run(db_engine, owner_id: int) -> dict:
    with Session(db_engine) as session:
        row = session.get(TaskPlannerSetting, owner_id)
        return dict((row.planner_run if row else None) or {})


def _mark_targets(session, run: dict, owner_id: int, reason: str) -> list[str]:
    """Captured targets still in their captured phase and version -> ``needs_attention`` (idempotent).

    Changed targets (cancelled, replanned, edited) and non-targets are never touched or reactivated.
    """
    marked = []
    for tid, phase in (run.get('targets') or {}).items():
        task = store.get(session, tid)
        if (task is not None and task.owner_id == owner_id and task.state == phase
                and task.version == (run.get('versions') or {}).get(tid)):
            store.transition(session, task, from_states=(phase,), event='attention',
                             event_payload={'reason': reason, 'planRunId': run['id']},
                             state='needs_attention', attention_reason=reason, wait_reason='')
            marked.append(tid)
    return marked


def _write(db_engine, lock_root, owner_id: int, seen: dict, now: float, *, fail: str = '', attention: str = '',
           **changes) -> bool:
    """Fenced run update. ``fail`` finalizes the run; ``fail``/``attention`` put still-current targets
    in attention (``attention`` keeps the run active, so it still blocks a replacement)."""
    with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
        row = session.get(TaskPlannerSetting, owner_id)
        run = dict((row.planner_run if row else None) or {})
        if any(run.get(k) != seen.get(k) for k in ('id', 'state', 'jobId')):
            return False  # Replaced or finished meanwhile.
        if fail:
            receipt = run.get('receipt') or {'status': 'failed', 'runId': run['id'], 'applied': [], 'rejected': {},
                                             'ignored': [], 'created': {}, 'error': fail}
            changes.update(state='failed', error=error_code(run.get('error') or fail), receipt=receipt,
                           failedAt=run.get('failedAt') or now, retryAt=now + FAILURE_BACKOFF)
            attention = f'规划失败（{error_code(fail)}），请手动重新规划'
        marked = _mark_targets(session, run, owner_id, attention) if attention else []
        new = {**run, **changes}
        if new == run and not marked:
            return True  # Nothing observed changed: no write.
        row.planner_run = new
        session.add(row)
        session.commit()
        return True


def reconcile_planner(owner_id: int, *, db_engine=engine, lock_root=None, now: float | None = None, get_job=None,
                      is_alive=process_alive, stop_actors=None, cancel_job=None) -> dict:
    """One supervision step of the owner's planner run; returns ``{status, runId, reason}``.

    ``status``: ``idle`` (no active run) | ``running`` (job active or in
    launch grace) | ``blocked`` (actor alive/unproven, job unreadable or not
    this run's: the run stays active and blocks a replacement;
    ``attentionReason`` is set when a person must look) | ``applied`` /
    ``stale`` / ``deferred`` / ``failed`` (``plan_apply`` receipt; a failed
    receipt also puts still-current targets in attention) | ``failed`` (run
    finalized with a sanitized error code) | ``fenced`` (run changed meanwhile).
    """
    from . import plan_apply, supervisor
    now = time.time() if now is None else now
    if get_job is None:
        from backend.core.jobs.local_runtime import get_local_job_run
        get_job = lambda job_id: get_local_job_run(job_id, db_engine=db_engine)  # noqa: E731
    stop_actors = stop_actors or supervisor.default_stop
    cancel_job = cancel_job or (lambda job_id: supervisor.default_cancel_job(job_id, db_engine))
    run = _read_run(db_engine, owner_id)
    out = {'status': 'idle', 'runId': run.get('id', ''), 'reason': ''}
    if run.get('state') not in WATCHED:
        return out

    def finish(reason: str, seen=None) -> dict:
        ok = _write(db_engine, lock_root, owner_id, seen or run, now, fail=reason)
        return {**out, 'status': 'failed' if ok else 'fenced', 'reason': reason}

    def block(reason: str, attention: str = '') -> dict:
        extra = {'attentionReason': attention, 'attention': attention} if attention else {}
        _write(db_engine, lock_root, owner_id, run, now, **extra)
        return {**out, 'status': 'blocked', 'reason': reason}

    job_id = run.get('jobId') or ''
    try:
        job = get_job(job_id) if job_id else None
    except Exception:
        job = _UNKNOWN
    if job is _UNKNOWN:
        return block('job_unreadable')
    if job is not None and not _job_ok(job, run, owner_id):
        return block('job_mismatch', UNPROVEN)
    result = _result(job, run) if job is not None else {}
    activity = _observe(run, job, result or {})
    if activity != (run.get('activity') or {}):
        _write(db_engine, lock_root, owner_id, run, now, activity=activity)
        run = {**run, 'activity': activity}
    proof = _proof(activity, is_alive, _backend(run))
    if job is None:
        created = run.get('createdAt')
        if now - float(now if created is None else created) < LAUNCH_GRACE:
            return {**out, 'status': 'running', 'reason': 'launch_grace'}
        if proof:  # A missing job record with recorded actors is unknown ownership.
            return block('job_missing', UNPROVEN)
        return finish('job_missing' if job_id else 'launch_failed')
    terminal = getattr(job, 'status', '') not in ACTIVE_JOB
    if now >= float(run.get('deadline') or float('inf')) and (not terminal or proof):
        return _stop_at_deadline(db_engine, lock_root, owner_id, run, out, is_alive, stop_actors, cancel_job, finish)
    if not terminal:
        return {**out, 'status': 'running'}
    if proof:
        return block(proof, UNPROVEN if proof == UNPROVEN else '')
    if job.status != 'succeeded' or result is None:
        return finish(f'job_{job.status}' if result is not None else 'result_mismatch')
    receipt = plan_apply.apply_plan_result(owner_id, run['id'], result, db_engine=db_engine, lock_root=lock_root,
                                           now=now, is_alive=is_alive)
    if receipt.get('status') == 'failed':  # Unusable result: targets need a person, not another paid run.
        seen = _read_run(db_engine, owner_id)
        if seen.get('id') == run['id'] and seen.get('state') == 'failed':
            _write(db_engine, lock_root, owner_id, seen, now, fail=receipt.get('error') or 'failed')
    return {**out, 'status': receipt.get('status', 'failed'), 'reason': receipt.get('error', '')}


def _stop_at_deadline(db_engine, lock_root, owner_id, run, out, is_alive, stop_actors, cancel_job, finish) -> dict:
    """Cancel the job and stop exact actors outside the guard; finalize only after re-read stop proof."""
    activity = run.get('activity') or {}
    try:
        cancel_job(run['jobId'])
    except Exception:
        pass  # The exact stop below does not depend on the job provider; proof is re-checked after.
    exact = [a for a in (activity.get(k) for k in ('worker', 'child', 'lastChild')) if a and a.get('created') is not None]
    try:
        stop_actors(list({(a['pid'], a['created']): a for a in exact}.values()))
    except Exception:
        pass  # Proof below stays conservative: a survivor keeps the run blocked.
    current = _read_run(db_engine, owner_id)
    if any(current.get(k) != run.get(k) for k in ('id', 'state', 'jobId')):
        return {**out, 'status': 'fenced'}
    proof = _proof(current.get('activity') or {}, is_alive, _backend(current))
    if proof:
        reason = '规划超时：' + proof
        _write(db_engine, lock_root, owner_id, current, time.time(), attentionReason=reason, attention=reason)
        return {**out, 'status': 'blocked', 'reason': 'deadline_' + ('alive' if proof == ALIVE else 'unproven')}
    return finish('deadline_exceeded', current)
