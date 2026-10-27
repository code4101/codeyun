"""Durable launch of planner and attempt LocalJobs.

Every launch is three steps, and no process is ever spawned while the task
transaction or the scheduler mutex is held:

1. under ``scheduler_guard``: verify authority and persist a fenced intent
   (planner run ``preparing`` / attempt ``launchId``), commit;
2. outside: create the LocalJob row (its own transaction);
3. under the guard again: re-verify the intent and attach ``jobId``, commit;
   then launch outside.

A job created but never attached cannot act: its handler requires the stored
run/attempt to name that job. A failed create can't have spawned anything and
becomes a persisted, recoverable failure. A failed launch is ambiguous (a
worker may exist), so its job ID is kept for reconciliation and nothing is
launched twice.

``create_job(job_type, payload, owner_id) -> job_id`` and ``launch_job(job_id)``
default to ``backend.core.jobs.local_runtime`` on ``db_engine``; tests inject
fakes.
"""
from __future__ import annotations

import logging
import time
import uuid
from dataclasses import asdict
from pathlib import Path

from sqlmodel import Session, select

from backend.models import TaskPoolItem, User

from . import store
from .scheduling import DEFAULT_TASK_SECONDS, scheduler_guard

PLAN_JOB = 'task-pool.plan'
ATTEMPT_JOB = 'task-pool.attempt'
ACTIVE_RUN_STATES = frozenset({'preparing', 'queued', 'running', 'deferred'})
FAILURE_BACKOFF = 60.0     # planner snapshot/create failure, attempt create failure
LAUNCH_STALE = 300.0       # an unattached attempt launch intent older than this may be retaken
logger = logging.getLogger(__name__)


def _job_api(db_engine, create_job, launch_job):
    if create_job is None or launch_job is None:
        from backend.core.jobs import local_runtime
        create_job = create_job or (lambda job_type, payload, owner_id: local_runtime.create_local_job_run(
            job_type=job_type, payload=payload, user_id=owner_id, db_engine=db_engine).id)
        launch_job = launch_job or (lambda job_id: local_runtime.launch_local_job_worker(job_id, db_engine=db_engine))
    return create_job, launch_job


def _authorized(session: Session, owner_id: int) -> bool:
    user = session.get(User, owner_id)
    return bool(user is not None and user.is_active and user.is_superuser)


def _error(code: str, exc: BaseException) -> str:
    """Stable public error code; exception text (paths, tokens, server bodies) is never stored."""
    logger.warning('task pool %s (%s)', code, type(exc).__name__)
    return f'{code}:{type(exc).__name__}'


def _failed_receipt(run_id: str, error: str) -> dict:
    """Same shape as ``plan_apply`` receipts so a final ``failed`` run is uniform."""
    return {'status': 'failed', 'runId': run_id, 'applied': [], 'rejected': {}, 'ignored': [], 'created': {},
            'error': error}


# ---------------------------------------------------------------- planner

def default_artifact_root() -> Path:
    from backend.core.settings import get_settings
    return get_settings().data_dir / 'task-pool'


def _plan_targets(session: Session, owner_id: int, now: float, limit: int) -> list[TaskPoolItem]:
    """Oldest planning/verifying tasks not in a backoff window."""
    rows = session.exec(select(TaskPoolItem).where(
        TaskPoolItem.owner_id == owner_id, TaskPoolItem.state.in_(['planning', 'verifying']))
        .order_by(TaskPoolItem.created_at)).all()
    ready = [row for row in rows if not (row.wait_reason or '').startswith('backoff')
             and not (row.retry_at and row.retry_at > now)]
    return ready[:limit]


def _set_run(session: Session, row, run: dict, now: float) -> None:
    row.planner_run = run  # A new object: JSON columns are never mutated in place.
    row.updated_at = now
    session.add(row)


def _fail_run(db_engine, lock_root, owner_id: int, run_id: str, expected: str, error: str, now: float) -> bool:
    """Persist a recoverable planner failure (retry after backoff) if the run is still ``expected``."""
    with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
        row = store.get_settings_row(session, owner_id)
        run = dict(row.planner_run or {})
        if run.get('id') != run_id or run.get('state') != expected:
            return False
        run.update(state='failed', error=error, failedAt=now, retryAt=now + FAILURE_BACKOFF,
                   receipt=_failed_receipt(run_id, error))
        _set_run(session, row, run, now)
        store.add_event(session, owner_id, '', 'planner_failed', {'planRunId': run_id, 'error': error})
        session.commit()
    return True


def start_plan(owner_id: int, *, db_engine, artifact_root=None, lock_root=None, create_job=None, launch_job=None,
               now: float | None = None, watermark=None) -> dict | None:
    """Start the owner's single planner run; ``None`` when nothing to plan or a run is active/backing off.

    Returns ``{'status', 'runId', 'jobId'}`` with status ``launched``, ``stale``
    (the run changed before the job was attached; job left unlinked),
    ``create_failed`` or ``snapshot_failed`` (persisted ``state='failed'`` with
    ``retryAt`` and a failed receipt), or ``launch_failed`` (ambiguous: run stays
    ``queued`` with ``launchError``; never replaced here).
    ``watermark(session, owner_id) -> str`` defaults to ``plan_apply.queue_watermark``.
    """
    from . import planner
    now = time.time() if now is None else now
    create_job, launch_job = _job_api(db_engine, create_job, launch_job)
    if watermark is None:
        from .plan_apply import queue_watermark as watermark
    root = Path(artifact_root) if artifact_root is not None else default_artifact_root()
    run_id = uuid.uuid4().hex
    artifact_dir = (root / str(owner_id) / 'plans' / run_id).resolve()
    with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
        if not _authorized(session, owner_id):
            return None
        row = store.get_settings_row(session, owner_id)
        previous = row.planner_run or {}
        if previous.get('state') in ACTIVE_RUN_STATES:
            return None
        if previous.get('state') == 'failed' and (previous.get('retryAt') or 0) > now:
            return None
        targets = _plan_targets(session, owner_id, now, planner.MAX_TARGETS)
        if not targets:
            return None
        config = planner.PlannerConfig.from_settings(row)
        for task in targets:  # The task deadline is set once, before versions are snapshotted.
            if task.deadline_at is None:
                store.transition(session, task, deadline_at=now + DEFAULT_TASK_SECONDS)
        run = {'id': run_id, 'state': 'preparing', 'config': asdict(config), 'targets': {}, 'versions': {},
               'watermark': '', 'deadline': now + config.budget()['hardDeadlineSeconds'], 'createdAt': now,
               'jobId': '', 'artifactDir': str(artifact_dir), 'snapshotPath': ''}
        try:
            snapshot = planner.build_snapshot(session, owner_id, [task.id for task in targets])
            snapshot_path = planner.write_artifacts(snapshot, artifact_dir)
        except (planner.SnapshotLimitExceeded, OSError) as exc:
            code = 'snapshot_limit' if isinstance(exc, planner.SnapshotLimitExceeded) else 'artifact_write_failed'
            error = _error(code, exc)
            run.update(state='failed', error=error, failedAt=now, retryAt=now + FAILURE_BACKOFF,
                       receipt=_failed_receipt(run_id, error))
            _set_run(session, row, run, now)
            session.commit()
            return {'status': 'snapshot_failed', 'runId': run_id, 'jobId': ''}
        run.update(targets=snapshot['targets'], versions=snapshot['versions'], watermark=watermark(session, owner_id),
                   snapshotPath=str(snapshot_path))
        _set_run(session, row, run, now)
        store.add_event(session, owner_id, '', 'planner_preparing', {'planRunId': run_id})
        session.commit()
    payload = {'ownerId': owner_id, 'planRunId': run_id, 'snapshotPath': run['snapshotPath'],
               'artifactDir': run['artifactDir'], 'config': run['config']}
    try:
        job_id = str(create_job(PLAN_JOB, payload, owner_id))
    except Exception as exc:
        _fail_run(db_engine, lock_root, owner_id, run_id, 'preparing', _error('job_create_failed', exc), now)
        return {'status': 'create_failed', 'runId': run_id, 'jobId': ''}
    with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
        row = store.get_settings_row(session, owner_id)
        current = dict(row.planner_run or {})
        if current.get('id') != run_id or current.get('state') != 'preparing' or not _authorized(session, owner_id):
            return {'status': 'stale', 'runId': run_id, 'jobId': job_id}
        _set_run(session, row, {**current, 'state': 'queued', 'jobId': job_id, 'queuedAt': now}, now)
        session.commit()
    try:
        launch_job(job_id)
    except Exception as exc:
        # Ambiguous: a worker may exist. The run stays active (queued, jobId,
        # deadline); the planner monitor reconciles or stops that job before
        # any replacement, so no second planner is ever started from here.
        error = _error('job_launch_failed', exc)
        with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
            row = store.get_settings_row(session, owner_id)
            current = dict(row.planner_run or {})
            if current.get('id') == run_id and current.get('jobId') == job_id:
                _set_run(session, row, {**current, 'launchError': error, 'launchFailedAt': now}, now)
                store.add_event(session, owner_id, '', 'planner_launch_failed',
                                {'planRunId': run_id, 'jobId': job_id, 'error': error, 'ambiguous': True})
                session.commit()
        return {'status': 'launch_failed', 'runId': run_id, 'jobId': job_id}
    return {'status': 'launched', 'runId': run_id, 'jobId': job_id}


# ---------------------------------------------------------------- attempts

def _owned_attempt(session: Session, claim: dict, owner_id: int) -> TaskPoolItem | None:
    """The claimed task if it still runs exactly this generation for this owner and is not being cancelled."""
    task = store.get(session, claim.get('taskId') or '')
    state = (task.session_json or {}) if task else {}
    if (task is None or task.owner_id != owner_id or task.state != 'running'
            or task.attempt_count != claim.get('attempt') or state.get('nonce') != claim.get('nonce')
            or state.get('cancelRequestedAt') or not _authorized(session, owner_id)):
        return None
    return task


def start_attempt_job(claim: dict, owner_id: int, *, db_engine, lock_root=None, create_job=None, launch_job=None,
                      now: float | None = None) -> dict:
    """Create, attach and launch the LocalJob of a committed ``claim_next`` claim.

    Returns ``{'status', 'taskId', 'jobId'}``; status is ``launched``,
    ``existing`` (a job is already attached; never launched again), ``busy``
    (another launcher holds a fresh intent), ``stale`` (claim no longer
    current/authorized; nothing launched), ``create_failed`` (no process can
    exist: task -> ``retry_wait`` with stop proof, locks kept) or
    ``launch_failed`` (ambiguous: jobId kept attached, a ``launch_failed``
    event recorded for reconciliation, task row not rewritten).
    """
    now = time.time() if now is None else now
    create_job, launch_job = _job_api(db_engine, create_job, launch_job)
    task_id = claim.get('taskId') or ''
    launch_id = uuid.uuid4().hex

    def result(status, job_id=''):
        return {'status': status, 'taskId': task_id, 'jobId': job_id}

    with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
        task = _owned_attempt(session, claim, owner_id)
        if task is None:
            return result('stale')
        state = task.session_json or {}
        if state.get('jobId'):
            return result('existing', state['jobId'])
        if state.get('launchId') and now - (state.get('launchAt') or 0) < LAUNCH_STALE:
            return result('busy')
        store.transition(session, task, from_states=('running',),
                         session_json={**state, 'launchId': launch_id, 'launchAt': now})
        session.commit()
    payload = {'taskId': task_id, 'attempt': claim['attempt'], 'nonce': claim['nonce'], 'mode': claim['mode']}
    try:
        job_id = str(create_job(ATTEMPT_JOB, payload, owner_id))
    except Exception as exc:
        error = _error('job_create_failed', exc)
        with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
            task = _owned_attempt(session, claim, owner_id)
            state = (task.session_json or {}) if task else {}
            if task is not None and state.get('launchId') == launch_id and not state.get('jobId'):
                rest = {k: v for k, v in state.items() if k not in ('launchId', 'launchAt')}
                store.transition(session, task, from_states=('running',), event='launch_failed',
                                 event_payload={'attempt': claim['attempt'], 'error': error}, state='retry_wait',
                                 error=error, retry_at=now + FAILURE_BACKOFF,
                                 session_json={**rest, 'stopConfirmedAt': now})
                session.commit()
        return result('create_failed')
    with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
        task = _owned_attempt(session, claim, owner_id)
        state = (task.session_json or {}) if task else {}
        if task is None or state.get('launchId') != launch_id or state.get('jobId'):
            return result('stale', job_id)  # Unattached: its handler refuses to act.
        store.transition(session, task, from_states=('running',), event='job_attached',
                         event_payload={'attempt': claim['attempt'], 'jobId': job_id},
                         session_json={**state, 'jobId': job_id})
        session.commit()
    try:
        launch_job(job_id)
    except Exception as exc:
        # A worker may already run: keep jobId, never rewrite worker fields here.
        with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
            store.add_event(session, owner_id, task_id, 'launch_failed',
                            {'attempt': claim['attempt'], 'jobId': job_id, 'error': _error('job_launch_failed', exc),
                             'ambiguous': True})
            session.commit()
        return result('launch_failed', job_id)
    return result('launched', job_id)
