"""Apply one finished planner run to the task pool (program side; no model calls).

``apply_plan_result`` runs under ``scheduling.scheduler_guard`` in one
transaction and is idempotent per planner run: the run's receipt is stored in
``TaskPlannerSetting.planner_run`` and a repeat returns it unchanged. A run is
discarded (``stale``) when the structural queue watermark recorded at its
start no longer matches, so a newer submission, cancellation or acceptance is
never overwritten by an outdated plan. Non-target and stale targets are never
touched. Run fields read (captured at launch, sole authority)::

    id, state, watermark, targets {taskId: phase}, versions {taskId: version}, config.backend

Run fields added here::

    state      'applied' | 'stale' | 'failed'   (absent/'running' before)
    appliedAt  float
    receipt    {status, runId, applied:[ids], rejected:{id: reason},
                ignored:[{taskId, reason}], created:{parentId: {ref: childId}}, error}

A ``deferred`` result (an accepted task's actor still alive) stores nothing:
the same result may be applied again later.
"""
from __future__ import annotations

import re
import time

from sqlmodel import Session

from backend.db import engine
from backend.models import TaskPlannerSetting, User

from . import store
from .proposals import validate_proposal
from .scheduling import MAX_REVISIONS, default_is_alive, scheduler_guard, stop_proof
from .worker import unresolved_operations

MAX_DEPTH = 3            # subtask nesting below a root
MAX_TASKS_PER_ROOT = 60  # whole tree, all revisions
FINAL = ('applied', 'stale', 'failed')
_CODE = re.compile(r'[a-z][a-z0-9_]{0,47}')


def error_code(value, default: str = 'failed') -> str:
    """Stable public error code: the leading ``snake_case`` token of ``value`` (``'invalid_proposal: …'``
    -> ``invalid_proposal``); anything else (free text, secrets) becomes ``default``. Raw diagnostics
    belong in artifacts, never in receipts or task fields."""
    match = _CODE.match(str(value or '').strip())
    token = match.group(0) if match else ''
    rest = str(value or '').strip()[len(token):]
    return token if token and (not rest or rest[0] == ':') else default
WRITERS = ('execute', 'split', 'revise', 'accept')


def queue_watermark(session: Session, owner_id: int) -> str:
    """Digest of the owner's queue structure.

    Includes every task ID, state, dependencies, current subtask IDs and
    accepted outputs, plus the version of tasks awaiting the planner.
    Heartbeats, progress and ``updated_at`` of running work don't change it.
    """
    rows = []
    for task in store.list_tasks(session, owner_id, limit=None):
        plan, outputs = task.plan_json or {}, task.outputs_json or {}
        rows.append([task.id, task.state, list(task.depends_on or []), list(plan.get('subtaskIds') or []),
                     store.digest(outputs) if outputs.get('accepted') is True else '',
                     task.version if task.state in ('planning', 'verifying') else 0])
    return store.digest(sorted(rows))


def _pool(session, owner_id: int) -> dict:
    """Validation metadata; a parent implicitly depends on its current subtaskIds (aggregation)."""
    pool = {}
    for task in store.list_tasks(session, owner_id, limit=None):
        depends = list(task.depends_on or [])
        if task.state not in store.TERMINAL:
            depends += [c for c in (task.plan_json or {}).get('subtaskIds') or [] if c not in depends]
        pool[task.id] = {'state': task.state, 'dependsOn': depends, 'workspace': task.workspace,
                         'parentId': task.parent_id, 'version': task.version}
    return pool


def _depth(session, task) -> int:
    depth = 0
    while task.parent_id:
        task, depth = store.require(session, task.parent_id), depth + 1
    return depth


def _attention(session, task, reason: str, is_alive) -> None:
    store.transition(session, task, from_states=(task.state,), event='attention', event_payload={'reason': reason},
                     state='needs_attention', attention_reason=reason, wait_reason='')
    if not stop_proof(task, is_alive):
        store.release(session, task.id)


def _gate(session, decision: dict, task, is_alive) -> str:
    """'' when the decision may apply; 'defer' (live actor) or a rejection reason."""
    action = decision['action']
    if action in WRITERS:  # Any decision that can start a writer needs the old actors proven gone.
        proof = stop_proof(task, is_alive)
        if proof == 'actor_alive':
            return 'defer'
        if proof:
            return proof
    if action == 'accept':
        if unresolved_operations(task):
            return '存在结果未知的外部操作，不能验收'
    if action in ('execute', 'split', 'revise'):
        if (task.plan_json or {}).get('revision', 0) + 1 > MAX_REVISIONS:
            return f'规划修订次数已达上限（{MAX_REVISIONS}）'
    if action in ('split', 'revise'):
        if _depth(session, task) + 1 > MAX_DEPTH:
            return f'子任务层级超过上限（{MAX_DEPTH}）'
        size = len(store.list_tasks(session, task.owner_id, root_id=task.root_id or task.id, limit=None))
        if size + len(decision['subtasks']) > MAX_TASKS_PER_ROOT:
            return f'任务树规模超过上限（{MAX_TASKS_PER_ROOT}）'
    return ''


def _plan(task, decision: dict, backend: str, **extra) -> dict:
    old = task.plan_json or {}
    history = [*old.get('previousPlans', [])]
    if old.get('action'):
        history.append({k: v for k, v in old.items() if k != 'previousPlans'})
    return {'action': decision['action'], 'revision': old.get('revision', 0) + 1, 'reason': decision.get('reason', ''),
            'backend': backend, 'previousPlans': history, **extra}


def _apply(session, task, decision: dict, backend: str, now: float) -> dict:
    """Write one validated decision; returns ``{ref: childId}`` for split/revise."""
    action, phase = decision['action'], task.state
    if action == 'execute':
        plan = _plan(task, decision, backend, instructions=decision['instructions'],
                     acceptance=decision['acceptance'], recoveryPolicy=decision.get('recoveryPolicy', 'manual'))
        store.transition(session, task, from_states=(phase,), event='planned', state='waiting',
                         wait_reason='dependencies', depends_on=list(decision['dependsOn']),
                         resources=list(decision['resources']), plan_json=plan)
        return {}
    if action == 'accept':
        outputs = {**(task.outputs_json or {}), 'accepted': True, 'summary': decision['summary'],
                   'details': decision.get('details', ''), 'acceptedAt': now}
        root = task.kind == 'submission' and not task.parent_id
        store.transition(session, task, from_states=('verifying',), event='accepted', state='completed',
                         outputs_json=outputs, finished_at=now, wait_reason='document' if root else '',
                         answer_state='pending' if root else task.answer_state)
        store.release(session, task.id)
        return {}
    revision = (task.plan_json or {}).get('revision', 0) + 1
    created = {}
    for item in decision['subtasks']:
        child = store.stage_subtask(session, task, title=item['title'], instructions=item['instructions'],
                                    acceptance=item['acceptance'], depends_on=[], resources=item['resources'],
                                    plan_revision=revision)
        child.plan_json = {**child.plan_json, 'action': 'execute', 'recoveryPolicy': item['recoveryPolicy']}
        created[item['ref']] = child
    for item in decision['subtasks']:
        created[item['ref']].depends_on = [created[d].id if d in created else d for d in item['dependsOn']]
    ids = [created[item['ref']].id for item in decision['subtasks']]
    store.transition(session, task, from_states=(phase,), event='planned', state='waiting', wait_reason='subtasks',
                     depends_on=list(decision['dependsOn']), plan_json=_plan(task, decision, backend, subtaskIds=ids))
    return {ref: child.id for ref, child in created.items()}


def _checked(result, run: dict) -> tuple[dict, str]:
    """``(result dict, '')`` or ``({}, error)``; the run captured at launch is the only authority.

    The result's ``targets``/``versions`` must equal the run's exactly and its
    backend must equal ``run.config.backend`` when recorded, so a malformed
    or late worker result can neither enlarge nor swap the targets.
    """
    try:
        result = result.to_dict() if hasattr(result, 'to_dict') else dict(result)
    except (TypeError, ValueError):
        return {}, 'malformed_result'
    if not isinstance(run.get('targets'), dict) or not isinstance(run.get('versions'), dict):
        return {}, 'run_metadata_missing'
    if result.get('targets') != run['targets'] or result.get('versions') != run['versions']:
        return {}, 'metadata_mismatch'
    backend = (run.get('config') or {}).get('backend')
    if backend and result.get('backend') != backend:
        return {}, 'backend_mismatch'
    if not result.get('ok'):
        return {}, error_code(result.get('error'), 'planner_failed')
    if result.get('permission_denials'):
        return {}, 'permission_denied'
    if not isinstance(result.get('proposal'), dict):
        return {}, 'malformed_result'
    return result, ''


def apply_plan_result(owner_id: int, plan_run_id: str, result, *, db_engine=engine, lock_root=None,
                      now: float | None = None, is_alive=None) -> dict:
    """Validate and apply a planner result (``PlannerResult`` or its dict); returns the receipt.

    ``status``: ``applied`` | ``stale`` (queue/run changed: nothing touched,
    plan again) | ``failed`` (owner/result unusable, sanitized ``error``) |
    ``deferred`` (an actor of a writer decision is alive: nothing applied or
    stored) | ``unknown_run``. Targets and snapshot versions come only from
    the persisted ``planner_run`` (``targets``, ``versions``, ``config.backend``).
    """
    now, is_alive = time.time() if now is None else now, is_alive or default_is_alive
    with scheduler_guard(db_engine, lock_root=lock_root), Session(db_engine) as session:
        setting = session.get(TaskPlannerSetting, owner_id)
        run = dict((setting.planner_run if setting else None) or {})
        if run.get('id') != plan_run_id:
            return {'status': 'unknown_run', 'runId': plan_run_id}
        receipt = {'status': 'applied', 'runId': plan_run_id, 'applied': [], 'rejected': {}, 'ignored': [],
                   'created': {}, 'error': ''}
        if run.get('state') in FINAL:  # Launch failures store no receipt; never apply after a final state.
            return run.get('receipt') or {**receipt, 'status': run['state'], 'error': error_code(run.get('error'), 'run_failed')}
        result, problem = _checked(result, run)
        user = session.get(User, owner_id)
        if user is None or not user.is_active or not user.is_superuser:
            receipt.update(status='failed', error='owner_inactive')
        elif problem:
            receipt.update(status='failed', error=problem)
        elif not run.get('watermark') or run['watermark'] != queue_watermark(session, owner_id):
            receipt.update(status='stale', error='queue_changed')
        else:
            targets = {}
            for tid, phase in run['targets'].items():  # The captured run, never the returned metadata.
                task = store.get(session, tid)
                if task is not None and task.owner_id == owner_id and task.state == phase:
                    targets[tid] = phase
            accepted, rejected, ignored = validate_proposal(result['proposal'], pool=_pool(session, owner_id),
                                                            targets=targets, snapshot=run['versions'])
            gates = {d['taskId']: _gate(session, d, store.require(session, d['taskId']), is_alive) for d in accepted}
            if 'defer' in gates.values():
                return {**receipt, 'status': 'deferred'}
            for decision in accepted:
                task = store.require(session, decision['taskId'])
                if gates[task.id] or decision['action'] == 'attention':
                    rejected[task.id] = gates[task.id] or decision['reason']
                    continue
                mapping = _apply(session, task, decision, str(result.get('backend') or ''), now)
                receipt['applied'].append(task.id)
                if mapping:
                    receipt['created'][task.id] = mapping
            for tid, reason in rejected.items():
                _attention(session, store.require(session, tid), reason, is_alive)
            receipt.update(rejected=rejected, ignored=ignored)
        setting.planner_run = {**run, 'state': receipt['status'], 'appliedAt': now, 'receipt': receipt}
        session.add(setting)
        session.commit()
        return receipt
