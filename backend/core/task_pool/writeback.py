"""Write accepted root answers back to their source documents, exactly once.

``flush_answers`` takes the owner's accepted, completed ``submission`` roots
with ``answer_state='pending'`` (``retry_at`` not in the future) and calls the
public ``submissions.write_answer`` in its own session. The answer body and
the task receipt (``answer_state='written'``, ``event answer_written``) commit
in the same document transaction through ``stage``, which re-reads and fences
the task; a fence miss raises ``StaleTask`` so the provider rolls the body back
and the task is retried next tick. ``duplicate`` (provider wrote nothing)
commits the same fenced receipt separately. Unavailable documents mark
``answer_state='unavailable'`` (reason in ``wait_reason``); conflicts and
unexpected errors keep ``pending`` with a bounded ``retry_at``. Progress lives
in ``session_json.writeback = {attempts, reason, documentVersion}``. Accepted
outputs are never modified, the task is never failed and nothing reruns.
"""
from __future__ import annotations

import logging
import time

from sqlmodel import Session, select

from backend.db import engine
from backend.models import TaskPoolItem

from . import store
from .store import StaleTask

logger = logging.getLogger(__name__)
COUNTS = ('written', 'duplicate', 'unavailable', 'retry', 'error', 'stale')


def _backoff(attempts: int) -> float:
    return float(min(600, 15 * 2 ** max(0, attempts - 1)))


def _pending(task) -> bool:
    return (task.state == 'completed' and task.kind == 'submission' and task.answer_state == 'pending'
            and (task.outputs_json or {}).get('accepted') is True)


def _fenced(session, task_id: str, version: int) -> TaskPoolItem:
    task = session.get(TaskPoolItem, task_id, populate_existing=True)
    if task is None or task.version != version or not _pending(task):
        raise StaleTask(task_id)
    return task


def _progress(task, reason: str, version=None) -> dict:
    previous = (task.session_json or {}).get('writeback') or {}
    entry = {'attempts': int(previous.get('attempts') or 0) + 1, 'reason': reason}
    if version is not None:
        entry['documentVersion'] = version
    return {**(task.session_json or {}), 'writeback': entry}


def _receipt(session, task, receipt: dict, *, duplicate: bool) -> None:
    store.transition(session, task, from_states=('completed',), event='answer_written',
                     event_payload={'duplicate': duplicate, 'documentVersion': receipt.get('documentVersion')},
                     answer_state='written', wait_reason='', retry_at=None,
                     session_json=_progress(task, 'duplicate' if duplicate else 'applied',
                                            receipt.get('documentVersion')))


def _record(db_engine, task_id: str, version: int, now: float, outcome: str, reason: str) -> str:
    """Fenced follow-up commit for duplicate/unavailable/retry outcomes; ``stale`` if the task moved."""
    with Session(db_engine) as session:
        try:
            task = _fenced(session, task_id, version)
            if outcome == 'duplicate':
                _receipt(session, task, {'documentVersion': None}, duplicate=True)
            elif outcome == 'unavailable':
                store.transition(session, task, from_states=('completed',), event='answer_unavailable',
                                 event_payload={'reason': reason}, answer_state='unavailable',
                                 wait_reason=f'answer_unavailable:{reason}', retry_at=None,
                                 session_json=_progress(task, reason))
            else:
                progress = _progress(task, reason)
                store.transition(session, task, from_states=('completed',), retry_at=now + _backoff(
                    progress['writeback']['attempts']), wait_reason=f'answer_retry:{reason}', session_json=progress)
            session.commit()
        except StaleTask:
            session.rollback()
            return 'stale'
    return outcome


def flush_answers(owner_id: int, *, db_engine=engine, now: float | None = None, write_answer=None) -> dict:
    """Write pending accepted answers of ``owner_id``; returns counts
    ``{written, duplicate, unavailable, retry, error, stale}``."""
    now = time.time() if now is None else now
    if write_answer is None:
        from .submissions import write_answer
    counts = dict.fromkeys(COUNTS, 0)
    with Session(db_engine) as session:
        rows = session.exec(select(TaskPoolItem.id, TaskPoolItem.version).where(
            TaskPoolItem.owner_id == owner_id, TaskPoolItem.kind == 'submission', TaskPoolItem.state == 'completed',
            TaskPoolItem.answer_state == 'pending', TaskPoolItem.id == TaskPoolItem.root_id)).all()
    for task_id, version in rows:
        with Session(db_engine) as session:
            try:
                task = _fenced(session, task_id, version)
            except StaleTask:
                counts['stale'] += 1
                continue
            if task.retry_at and task.retry_at > now:
                continue
            outputs = task.outputs_json or {}

            def stage(tx, task_id=task_id, version=version):
                _receipt(tx, _fenced(tx, task_id, version), {'documentVersion': None}, duplicate=False)

            try:
                receipt = write_answer(session, task, outputs.get('summary') or '', outputs.get('details') or '',
                                       stage=stage)
            except StaleTask:
                session.rollback()  # provider already rolled the body back; retry next tick
                counts['stale'] += 1
                continue
            except Exception:
                session.rollback()
                logger.exception('task-pool answer writeback failed: %s', task_id)
                recorded = _record(db_engine, task_id, version, now, 'retry', 'writeback_error')
                counts['error' if recorded == 'retry' else recorded] += 1
                continue
        status, reason = receipt.get('status'), str(receipt.get('reason') or '')[:80]
        if status == 'applied':
            counts['written'] += 1
        elif status == 'duplicate':
            counts[_record(db_engine, task_id, version, now, 'duplicate', '')] += 1
        elif status == 'unavailable' and not receipt.get('retryable'):
            counts[_record(db_engine, task_id, version, now, 'unavailable', reason or 'unavailable')] += 1
        else:
            counts[_record(db_engine, task_id, version, now, 'retry', reason or 'conflict')] += 1
    return counts
