"""One engineering tick of the task pool: supervise, reconcile, claim, launch, plan.

``tick`` finds owners from structured rows only (open tasks, pending answer
writebacks, held locks, an unfinished planner run, pending events) - never by
scanning documents - and runs per owner, in order:

    reconcile_planner -> reconcile_attempts -> flush_answers -> reconcile_readiness
    -> relaunch committed claims without a job -> claim_next/start_attempt_job up to
    capacity -> start_plan

Each provider owns its transactions and the scheduler mutex; the coordinator
holds neither while calling them, so launches happen outside any task
transaction. Owners are isolated: one failure is logged (exception type only)
and the others continue. Inactive or non-superuser owners only get the
conservative monitors (stop/cleanup), never execution or planning. Events
pending at the start are marked processed only for owners whose pass
succeeded; events created during the pass stay pending for the next tick.
Durable rows, not events, carry the work, so a missed wake loses nothing.
"""
from __future__ import annotations

import importlib
import logging
import time

from sqlmodel import Session, select

from backend.db import engine
from backend.models import TaskPlannerSetting, TaskPoolEvent, TaskPoolItem, TaskPoolLock, User

from . import store

logger = logging.getLogger(__name__)

MIN_PARALLEL, MAX_PARALLEL = 1, 8
ACTIVE_RUN_STATES = frozenset({'preparing', 'queued', 'running', 'deferred'})
PROVIDERS = {
    'reconcile_planner': ('backend.core.task_pool.planner_monitor', 'reconcile_planner'),
    'reconcile_attempts': ('backend.core.task_pool.attempt_monitor', 'reconcile_attempts'),
    'flush_answers': ('backend.core.task_pool.writeback', 'flush_answers'),
    'reconcile_readiness': ('backend.core.task_pool.scheduling', 'reconcile_readiness'),
    'claim_next': ('backend.core.task_pool.scheduling', 'claim_next'),
    'start_attempt_job': ('backend.core.task_pool.launch', 'start_attempt_job'),
    'start_plan': ('backend.core.task_pool.launch', 'start_plan'),
}


class _Providers:
    """Injected callables first; defaults imported lazily on first use."""

    def __init__(self, injected):
        self.injected = dict(injected or {})

    def __getattr__(self, name):
        if name not in self.injected:
            module, attr = PROVIDERS[name]
            self.injected[name] = getattr(importlib.import_module(module), attr)
        return self.injected[name]


def candidate_owners(session: Session) -> set[int]:
    owners = set(session.exec(select(TaskPoolItem.owner_id).where(TaskPoolItem.state.in_(list(store.OPEN)))))
    owners |= set(session.exec(select(TaskPoolItem.owner_id).where(
        TaskPoolItem.state == 'completed', TaskPoolItem.answer_state == 'pending')))
    owners |= set(session.exec(select(TaskPoolItem.owner_id).join(
        TaskPoolLock, TaskPoolLock.task_id == TaskPoolItem.id)))  # Even if the owner only has terminal tasks.
    for row in session.exec(select(TaskPlannerSetting)):
        if (row.planner_run or {}).get('state') in ACTIVE_RUN_STATES:
            owners.add(row.owner_id)
    return owners


def _pending_events(session: Session) -> dict[int, list[int]]:
    found: dict[int, list[int]] = {}
    for event_id, owner_id in session.exec(select(TaskPoolEvent.id, TaskPoolEvent.owner_id)
                                           .where(TaskPoolEvent.processed_at == None)):  # noqa: E711
        found.setdefault(owner_id, []).append(event_id)
    return found


def _owner_state(db_engine, owner_id: int) -> tuple[bool, int, list[dict]]:
    """``(may_execute, max_parallel, unlaunched running claims)`` read in one short session."""
    with Session(db_engine) as session:
        user = session.get(User, owner_id)
        authorized = bool(user is not None and user.is_active and user.is_superuser)
        setting = session.get(TaskPlannerSetting, owner_id)
        capacity = int(setting.max_parallel) if setting and setting.max_parallel else 2
        claims = []
        for task in store.list_tasks(session, owner_id, states=('running',), limit=None):
            state = task.session_json or {}
            if state.get('nonce') and not state.get('jobId') and not state.get('cancelRequestedAt'):
                claims.append({'taskId': task.id, 'attempt': task.attempt_count, 'nonce': state['nonce'],
                               'mode': state.get('mode') or 'fresh'})
    return authorized, min(MAX_PARALLEL, max(MIN_PARALLEL, capacity)), claims


def _tick_owner(owner_id: int, p: _Providers, counts: dict, *, db_engine, artifact_root, lock_root, now) -> None:
    p.reconcile_planner(owner_id, db_engine=db_engine, lock_root=lock_root, now=now)
    p.reconcile_attempts(owner_id, db_engine=db_engine, lock_root=lock_root, now=now)
    authorized, capacity, unlaunched = _owner_state(db_engine, owner_id)
    if not authorized:
        return
    p.flush_answers(owner_id, db_engine=db_engine, now=now)
    p.reconcile_readiness(db_engine, owner_id, now=now, lock_root=lock_root)
    for claim in unlaunched:  # Crash between claim commit and launch: the durable fence decides.
        receipt = p.start_attempt_job(claim, owner_id, db_engine=db_engine, lock_root=lock_root, now=now)
        counts['relaunched'] += (receipt or {}).get('status') == 'launched'
    for _ in range(capacity):
        claim = p.claim_next(db_engine, owner_id, max_parallel=capacity, now=now, lock_root=lock_root)
        if not claim:
            break
        counts['claimed'] += 1
        receipt = p.start_attempt_job(claim, owner_id, db_engine=db_engine, lock_root=lock_root, now=now)
        counts['launched'] += (receipt or {}).get('status') == 'launched'
    plan = p.start_plan(owner_id, db_engine=db_engine, artifact_root=artifact_root, lock_root=lock_root, now=now)
    counts['plans'] += bool(plan and plan.get('status') == 'launched')


def tick(*, db_engine=engine, artifact_root=None, lock_root=None, now: float | None = None,
         providers: dict | None = None) -> dict:
    """One pass over every owner with structured work; returns compact counts
    ``{owners, errors, claimed, launched, relaunched, plans, events}``."""
    p = _Providers(providers)
    counts = {'owners': 0, 'errors': 0, 'claimed': 0, 'launched': 0, 'relaunched': 0, 'plans': 0, 'events': 0}
    with Session(db_engine) as session:
        events = _pending_events(session)
        owners = sorted(candidate_owners(session) | set(events))
    done = []
    for owner_id in owners:
        counts['owners'] += 1
        try:
            _tick_owner(owner_id, p, counts, db_engine=db_engine, artifact_root=artifact_root, lock_root=lock_root,
                        now=time.time() if now is None else now)
        except Exception as exc:
            counts['errors'] += 1
            logger.error('task pool tick failed for owner %s (%s)', owner_id, type(exc).__name__)
            continue
        done.extend(events.get(owner_id, []))
    if done:
        with Session(db_engine) as session:
            rows = session.exec(select(TaskPoolEvent).where(TaskPoolEvent.id.in_(done))).all()
            store.mark_processed(session, list(rows))
            session.commit()
        counts['events'] = len(done)
    return counts
