"""``task-pool.plan`` Local Job: one fenced, read-only planner invocation.

Payload ``{ownerId, planRunId, snapshotPath, artifactDir, config}`` (``config``
= ``PlannerConfig`` fields, captured once; later settings edits never change
this run). Authority: the owner's ``TaskPlannerSetting.planner_run`` must
have ``id == planRunId`` and ``jobId == context.run_id``, the owner must be an
active superuser and the snapshot must belong to that owner; it is checked
before the model is called and again at every planner event (with the cancel
check), so a stale run raises ``PlanRunFenced`` and the native runner stops
its child tree. Ownership is projected through ``context.heartbeat(stage=
'planning', metadata=...)``: worker (recorded before the planner starts),
child, lastChild (kept when child clears), session and sanitized activity;
never tool arguments or content. Returns ``PlannerResult.to_dict()``; job
success is not business acceptance and nothing is applied here.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from sqlmodel import Session

from backend.models import User

from . import store
from .planner import PlannerConfig
from .worker import MISMATCH

MAX_SNAPSHOT_BYTES = 50_000_000


class PlanRunFenced(RuntimeError):
    """The planner run no longer owns this job (stale run/job, owner changed or unauthorized)."""


def _authorize(db_engine, owner_id: int, plan_run_id: str, job_id: str) -> None:
    with Session(db_engine) as session:
        run = store.get_settings_row(session, owner_id).planner_run or {}
        owner = session.get(User, owner_id)
    if (not plan_run_id or run.get('id') != plan_run_id or not job_id or run.get('jobId') != job_id
            or owner is None or not owner.is_active or not owner.is_superuser):
        raise PlanRunFenced('plan_run_fenced')


def _identity(value) -> dict:
    return {'pid': int(value['pid']), 'created': value.get('created')} if isinstance(value, dict) and value.get('pid') else {}


def _apply(state: dict, event: dict, now: float) -> None:
    kind = event.get('type')
    if kind == 'session' and event.get('session_id'):
        observed = str(event['session_id'])[:200]
        if state['sessionConfirmed'] and state['sessionId'] and observed != state['sessionId']:
            kind, event = 'session_mismatch', {'observed': observed}
        else:
            state['sessionId'], state['sessionConfirmed'] = observed, bool(event.get('confirmed'))
    if kind == 'session_mismatch':
        state['observedSessionId'], state['error'] = str(event.get('observed', ''))[:200], MISMATCH
    elif kind == 'process':
        identity = _identity(event.get('identity'))
        state['child'] = identity
        if identity:
            state['lastChild'], state['phase'] = identity, 'executing'
        elif state['lastChild']:
            state['phase'] = 'native_exited'  # supervisor verifies lastChild death itself
    elif kind == 'progress':
        state['progressAt'] = now
    elif kind == 'activity':
        state['activity'] = {'phase': str(event.get('phase', ''))[:20], 'tool': str(event.get('tool', ''))[:80],
                             'id': str(event.get('id', ''))[:120], 'error': bool(event.get('error')), 'at': now}
    elif kind == 'provider_retry':
        state['providerRetries'] += 1
    state['heartbeatAt'] = now


def run_plan_job(context, payload: dict, *, planner=None, worker_identity: dict | None = None) -> dict:
    """Run planner run ``payload['planRunId']`` under ``context``; returns ``PlannerResult.to_dict()``."""
    try:
        owner_id, plan_run_id = int(payload['ownerId']), str(payload['planRunId'])
        config = PlannerConfig(**payload['config'])
        snapshot_path, artifact_dir = Path(payload['snapshotPath']), Path(payload['artifactDir'])
    except (KeyError, TypeError, ValueError):
        raise ValueError('invalid_plan_payload') from None
    context.raise_if_cancelled()
    _authorize(context.db_engine, owner_id, plan_run_id, context.run_id)
    try:
        if snapshot_path.stat().st_size > MAX_SNAPSHOT_BYTES:
            raise ValueError
        snapshot = json.loads(snapshot_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise ValueError('snapshot_unreadable') from None
    if not isinstance(snapshot, dict) or snapshot.get('ownerId') != owner_id:
        raise PlanRunFenced('plan_run_fenced')
    if worker_identity is None:
        from backend.core.agents.background import process_identity
        worker_identity = process_identity(os.getpid())
    state = {'planRunId': plan_run_id, 'worker': _identity(worker_identity), 'child': {}, 'lastChild': {},
             'sessionId': '', 'sessionConfirmed': False, 'phase': 'launching', 'providerRetries': 0,
             'budget': config.budget(), 'heartbeatAt': time.time()}
    context.heartbeat(stage='planning', message='规划器启动', metadata=state)

    def on_event(event):
        context.raise_if_cancelled()
        _authorize(context.db_engine, owner_id, plan_run_id, context.run_id)
        _apply(state, event if isinstance(event, dict) else {}, time.time())
        context.heartbeat(stage='planning', metadata=state)

    if planner is None:
        from .planner import run_planner as planner
    from backend.core.jobs.local_runtime import LocalJobCancelledError
    try:
        result = planner(snapshot, config, artifact_dir=artifact_dir, on_event=on_event)
    except (PlanRunFenced, LocalJobCancelledError):
        raise
    except Exception:
        raise RuntimeError('planner_error') from None
    state.update(phase='finished', child={}, heartbeatAt=time.time())
    context.heartbeat(stage='planning', message='规划器结束', metadata=state)
    return result.to_dict()
