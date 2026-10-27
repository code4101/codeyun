"""SQL authority of the owner-scoped global task pool.

Every state change is a compare-and-set on ``TaskPoolItem.version`` inside the
caller's transaction; callers commit. Events are a durable outbox written in
the same transaction as the change they announce. Queries are structured: the
pool never scans documents to discover work.

States::

    planning        waiting for the planner (new submission or replan request)
    waiting         dependencies / subtasks / resources not satisfied (wait_reason)
    ready           runnable; the scheduler acquires locks and launches
    running         one attempt owns the task (session_json identifies it)
    retry_wait      a bounded recovery attempt is scheduled at retry_at
    verifying       work reported done; acceptance is pending
    completed       accepted outputs are available to dependents
    failed          finished unsuccessfully without recovery
    needs_attention a person must decide (reason in attention_reason)
    cancelled       stopped by its owner
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import Iterable

from sqlalchemy import update
from sqlmodel import Session, select

from backend.models import TaskPlannerSetting, TaskPoolEvent, TaskPoolItem, TaskPoolLock

STATES = ('planning', 'waiting', 'ready', 'running', 'retry_wait', 'verifying',
          'completed', 'failed', 'needs_attention', 'cancelled')
TERMINAL = frozenset({'completed', 'failed', 'cancelled'})
OPEN = frozenset(STATES) - TERMINAL
EXECUTORS = {'cc': 'claude', 'codex': 'codex'}
EXECUTOR_ALIASES = {'cc': 'cc', 'claude': 'cc', 'cx': 'codex', 'codex': 'codex'}
PLANNER_BACKENDS = ('cc', 'codex', 'ollama')
DEFAULT_PLANNER = 'cc'


class StaleTask(RuntimeError):
    """The task changed since it was read; re-read and decide again."""


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def normalize_executor(value: str) -> str:
    executor = EXECUTOR_ALIASES.get(str(value or '').strip().casefold())
    if not executor:
        raise ValueError('执行者必须是 cc 或 codex')
    return executor


TABLES = (TaskPoolItem, TaskPoolEvent, TaskPoolLock, TaskPlannerSetting)


def ensure_schema(db_engine=None) -> None:
    """Create the task-pool tables if missing (idempotent; startup and tests)."""
    from sqlmodel import SQLModel
    if db_engine is None:
        from backend.db import engine as db_engine
    SQLModel.metadata.create_all(db_engine, tables=[model.__table__ for model in TABLES])


def get(session: Session, task_id: str) -> TaskPoolItem | None:
    return session.get(TaskPoolItem, task_id)


def require(session: Session, task_id: str, owner_id: int | None = None) -> TaskPoolItem:
    task = session.get(TaskPoolItem, task_id)
    if task is None or (owner_id is not None and task.owner_id != owner_id):
        raise KeyError(task_id)
    return task


def find_submission(session: Session, owner_id: int, submission_key: str) -> TaskPoolItem | None:
    return session.exec(select(TaskPoolItem).where(TaskPoolItem.owner_id == owner_id,
                                                   TaskPoolItem.submission_key == submission_key)).first()


def add_event(session: Session, owner_id: int, task_id: str, kind: str, payload: dict | None = None) -> TaskPoolEvent:
    event = TaskPoolEvent(owner_id=owner_id, task_id=task_id, kind=kind, payload=payload or {})
    session.add(event)
    return event


def stage_submission(session: Session, *, owner_id: int, submission_key: str, executor: str, title: str,
                     request: dict, workspace: str, document_id: str | None = None,
                     conversation_id: str | None = None, round_id: str | None = None,
                     deadline_seconds: float | None = None) -> TaskPoolItem:
    """Add (not commit) one root submission and its ``submitted`` event.

    ``request`` is the immutable input (blocks, text, history, provenance). The
    unique ``(owner_id, submission_key)`` constraint makes a concurrent double
    submit fail at commit, so the caller's whole transaction rolls back.
    """
    now = time.time()
    request = json.loads(json.dumps(request, ensure_ascii=False))  # Own snapshot; caller edits can't leak in.
    task = TaskPoolItem(owner_id=owner_id, submission_key=submission_key, kind='submission',
                        executor=normalize_executor(executor), title=title[:200], state='planning',
                        input_json=request, input_hash=digest(request), document_id=document_id,
                        conversation_id=conversation_id, round_id=round_id, workspace=workspace,
                        deadline_at=now + deadline_seconds if deadline_seconds else None,
                        created_at=now, updated_at=now)
    task.root_id = task.id
    session.add(task)
    add_event(session, owner_id, task.id, 'submitted', {'documentId': document_id, 'roundId': round_id})
    return task


def stage_subtask(session: Session, parent: TaskPoolItem, *, title: str, instructions: str, acceptance: str,
                  depends_on: list[str], resources: list[dict], plan_revision: int) -> TaskPoolItem:
    now = time.time()
    task = TaskPoolItem(owner_id=parent.owner_id, kind='subtask', root_id=parent.root_id or parent.id,
                        parent_id=parent.id, executor=parent.executor, title=title[:200], state='waiting',
                        wait_reason='dependencies', input_json={'instructions': instructions, 'acceptance': acceptance},
                        workspace=parent.workspace, depends_on=list(depends_on), resources=resources,
                        plan_json={'instructions': instructions, 'acceptance': acceptance, 'revision': plan_revision},
                        resume_limit=parent.resume_limit, handoff_limit=parent.handoff_limit,
                        deadline_at=parent.deadline_at, created_at=now, updated_at=now)
    task.input_hash = digest(task.input_json)
    session.add(task)
    add_event(session, parent.owner_id, task.id, 'planned', {'parentId': parent.id})
    return task


def transition(session: Session, task: TaskPoolItem, *, event: str | None = None, event_payload: dict | None = None,
               from_states: Iterable[str] | None = None, **changes) -> TaskPoolItem:
    """CAS-update ``task`` (as read) in the caller's transaction; raises StaleTask.

    The row must still have the version (and, with ``from_states``, one of
    those states) that the caller read. ``changes`` are column values; JSON
    columns must be new objects, never mutated ORM attributes. On StaleTask the
    caller rolls back and re-reads; it must not retry with the same instance.
    On success the instance is refreshed to the new row.
    """
    if 'state' in changes and changes['state'] not in STATES:
        raise ValueError('Unknown task state')
    expected = task.version
    changes = {**changes, 'version': expected + 1, 'updated_at': time.time()}
    query = update(TaskPoolItem).where(TaskPoolItem.id == task.id, TaskPoolItem.version == expected)
    if from_states is not None:
        query = query.where(TaskPoolItem.state.in_(list(from_states)))
    result = session.execute(query.values(**changes))
    if result.rowcount != 1:
        raise StaleTask(task.id)
    if event:
        add_event(session, task.owner_id, task.id, event, event_payload)
    session.flush()
    session.refresh(task)
    return task


def list_tasks(session: Session, owner_id: int, *, states: Iterable[str] | None = None,
               root_id: str | None = None, document_id: str | None = None, limit: int = 500) -> list[TaskPoolItem]:
    query = select(TaskPoolItem).where(TaskPoolItem.owner_id == owner_id)
    if states is not None:
        query = query.where(TaskPoolItem.state.in_(list(states)))
    if root_id is not None:
        query = query.where(TaskPoolItem.root_id == root_id)
    if document_id is not None:
        query = query.where(TaskPoolItem.document_id == document_id)
    return list(session.exec(query.order_by(TaskPoolItem.created_at).limit(limit)))


def queue_view(session: Session, owner_id: int, *, document_id: str | None = None,
               history_limit: int = 200) -> list[TaskPoolItem]:
    """Owner-visible queue: every open task (oldest first), then the most recent finished ones.

    Display only; scheduling keeps using ``list_tasks``/ID lookups. Open work is
    never hidden behind historical rows.
    """
    query = select(TaskPoolItem).where(TaskPoolItem.owner_id == owner_id)
    if document_id is not None:
        query = query.where(TaskPoolItem.document_id == document_id)
    active = list(session.exec(query.where(TaskPoolItem.state.in_(list(OPEN))).order_by(TaskPoolItem.created_at)))
    recent = list(session.exec(query.where(TaskPoolItem.state.in_(list(TERMINAL)))
                               .order_by(TaskPoolItem.updated_at.desc()).limit(history_limit)))
    return active + recent


def open_owners(session: Session) -> list[int]:
    rows = session.exec(select(TaskPoolItem.owner_id).where(TaskPoolItem.state.in_(list(OPEN))).distinct())
    return sorted(set(rows))


def children(session: Session, task: TaskPoolItem) -> list[TaskPoolItem]:
    return list(session.exec(select(TaskPoolItem).where(TaskPoolItem.parent_id == task.id)
                             .order_by(TaskPoolItem.created_at)))


def pending_events(session: Session, limit: int = 200) -> list[TaskPoolEvent]:
    return list(session.exec(select(TaskPoolEvent).where(TaskPoolEvent.processed_at == None)  # noqa: E711
                             .order_by(TaskPoolEvent.id).limit(limit)))


def has_pending_events(session: Session) -> bool:
    return session.exec(select(TaskPoolEvent.id).where(TaskPoolEvent.processed_at == None).limit(1)).first() is not None  # noqa: E711


def mark_processed(session: Session, events: list[TaskPoolEvent]) -> None:
    now = time.time()
    for event in events:
        event.processed_at = now
        session.add(event)


# ---------------------------------------------------------------- locks

def held_claims(session: Session, *, exclude_task: str | None = None) -> list[tuple[str, dict]]:
    rows = session.exec(select(TaskPoolLock)).all()
    return [(row.task_id, {'key': row.resource_key, 'mode': row.mode}) for row in rows if row.task_id != exclude_task]


def task_locks(session: Session, task_id: str) -> list[TaskPoolLock]:
    return list(session.exec(select(TaskPoolLock).where(TaskPoolLock.task_id == task_id)))


def try_acquire(session: Session, task: TaskPoolItem, claims: list[dict], attempt: int) -> tuple[str, dict] | None:
    """Add lock rows for all ``claims`` or none; returns the first conflicting holder.

    The caller holds the scheduler mutex and commits with the state change, so
    lock ownership and ``running`` become visible together.
    """
    from .resources import first_conflict
    conflict = first_conflict(claims, held_claims(session, exclude_task=task.id))
    if conflict:
        return conflict
    existing = {row.resource_key for row in task_locks(session, task.id)}
    for claim in claims:
        if claim['key'] not in existing:
            session.add(TaskPoolLock(resource_key=claim['key'], task_id=task.id, mode=claim['mode'], attempt=attempt))
    return None


def release(session: Session, task_id: str) -> None:
    for row in task_locks(session, task_id):
        session.delete(row)


# ---------------------------------------------------------------- settings

def get_settings_row(session: Session, owner_id: int) -> TaskPlannerSetting:
    row = session.get(TaskPlannerSetting, owner_id)
    if row is None:
        row = TaskPlannerSetting(owner_id=owner_id, backend=DEFAULT_PLANNER)
    return row


def public_settings(row: TaskPlannerSetting) -> dict:
    return {'backend': row.backend or DEFAULT_PLANNER, 'ollamaModel': row.ollama_model or '',
            'allowPaidFallback': bool(row.allow_paid_fallback), 'maxParallel': row.max_parallel,
            'plannerRun': {k: v for k, v in (row.planner_run or {}).items() if k in
                           {'id', 'state', 'backend', 'model', 'startedAt', 'finishedAt', 'error', 'taskIds'}}}


# ---------------------------------------------------------------- views

ATTEMPT_PUBLIC = ('n', 'mode', 'provider', 'sessionId', 'sessionConfirmed', 'startedAt', 'endedAt', 'error', 'outcome',
                  'previousSessionIds')


def public(task: TaskPoolItem, *, include_input: bool = False) -> dict:
    """Owner-visible task view; no prompts, recaps or raw provider output."""
    session = task.session_json or {}
    outputs = task.outputs_json or {}
    view = {
        'id': task.id, 'kind': task.kind, 'rootId': task.root_id, 'parentId': task.parent_id,
        'executor': task.executor, 'title': task.title, 'state': task.state, 'waitReason': task.wait_reason,
        'documentId': task.document_id, 'conversationId': task.conversation_id, 'roundId': task.round_id,
        'dependsOn': list(task.depends_on or []), 'resources': list(task.resources or []),
        'plan': {k: v for k, v in (task.plan_json or {}).items() if k in {'instructions', 'acceptance', 'reason', 'revision', 'backend'}},
        'summary': outputs.get('summary', ''), 'answerState': task.answer_state,
        'attemptCount': task.attempt_count, 'resumeCount': task.resume_count, 'handoffCount': task.handoff_count,
        'resumeLimit': task.resume_limit, 'handoffLimit': task.handoff_limit,
        'attempts': [{k: a.get(k) for k in ATTEMPT_PUBLIC if k in a} for a in (task.attempts_json or [])],
        'sessionId': session.get('sessionId', ''), 'progress': str(session.get('progress', ''))[-2000:],
        'progressAt': session.get('progressAt'), 'heartbeatAt': session.get('heartbeatAt'),
        'error': task.error, 'attentionReason': task.attention_reason, 'retryAt': task.retry_at,
        'deadlineAt': task.deadline_at, 'createdAt': task.created_at, 'updatedAt': task.updated_at,
        'startedAt': task.started_at, 'finishedAt': task.finished_at, 'version': task.version,
    }
    if include_input:
        view['input'] = {k: v for k, v in (task.input_json or {}).items() if k in {'text', 'instructions', 'acceptance'}}
        view['details'] = outputs.get('details', '')
    return view
