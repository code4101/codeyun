"""Owner-scoped global agent task pool: explicit submission, queue, planner settings.

Contract: planner-architecture ui-api-contract (``/api/agent-tasks``). Work is
only created by ``POST /submit`` of one saved conversation draft; nothing here
scans text. Retry/cancel/replan delegate to the supervisor's public controls,
which own their transactions, CAS and lock release.
"""
from __future__ import annotations

import importlib
import logging
import time
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session

from backend.core.notes.documents import get_note_doc, note_doc_access, public_note_doc_id, serialize_note_doc
from backend.core.access.auth import get_current_active_user
from backend.core.task_pool import store, submissions
from backend.db import get_session
from backend.models import User

router = APIRouter()
logger = logging.getLogger(__name__)


class SubmitRequest(BaseModel):
    documentId: str = Field(min_length=1, max_length=32)
    conversationId: str = Field(min_length=1, max_length=128)
    draftId: str = Field(min_length=1, max_length=128)
    submissionKey: str = Field(min_length=1, max_length=128)
    executor: Literal['cc', 'codex']
    blocks: list[dict[str, Any]] = Field(min_length=1, max_length=submissions.MAX_BLOCKS)
    graphId: Optional[int] = None
    nodeId: Optional[str] = Field(default=None, max_length=128)
    sessionMode: Literal['resume', 'new'] = 'resume'
    """``resume`` continues the conversation's last agent session; ``new`` starts one with history as background."""


class PlannerSettingsUpdate(BaseModel):
    backend: Literal['cc', 'codex', 'ollama']
    ollamaModel: str = Field(default='', max_length=200)
    maxParallel: int = Field(default=2, ge=1, le=8)


class ControlRequest(BaseModel):
    expectedVersion: Optional[int] = Field(default=None, ge=1)


def _can_execute(user: User) -> bool:
    return bool(user.is_active and user.is_superuser)


SUPERVISOR_MODULE = 'backend.core.task_pool.supervisor'


def _supervisor():
    """The supervisor's public controls, or None while it is not installed."""
    try:
        return importlib.import_module(SUPERVISOR_MODULE)
    except ModuleNotFoundError as exc:
        if exc.name != SUPERVISOR_MODULE:
            raise
        return None


def _wake() -> None:
    """Nudge the supervisor; the durable event is the source of truth."""
    supervisor = _supervisor()
    if supervisor is None:
        return
    try:
        supervisor.wake()
    except Exception:
        logger.exception('task pool wake failed')


@router.get('/')
def list_agent_tasks(documentId: Optional[str] = None, session: Session = Depends(get_session),
                     user: User = Depends(get_current_active_user)):
    can_execute = _can_execute(user)
    document_id = None
    if documentId:
        note = get_note_doc(session, documentId)
        access = note_doc_access(session, note, user)
        if access.role not in {'viewer', 'editor', 'manager'}:
            raise HTTPException(403, '没有该文档权限')
        document_id = public_note_doc_id(note)
        can_execute = can_execute and access.role in {'editor', 'manager'}
    tasks = store.queue_view(session, user.id, document_id=document_id)
    return {'tasks': [store.public(task) for task in tasks],
            'settings': store.public_settings(store.get_settings_row(session, user.id)), 'canExecute': can_execute}


@router.post('/submit')
def submit_agent_task(body: SubmitRequest, session: Session = Depends(get_session),
                      user: User = Depends(get_current_active_user)):
    receipt = submissions.submit(session, user, document_id=body.documentId, conversation_id=body.conversationId,
                                 draft_id=body.draftId, key=body.submissionKey, executor=body.executor,
                                 blocks=body.blocks, graph_id=body.graphId, node_id=body.nodeId,
                                 session_mode=body.sessionMode)
    if receipt['status'] == 'created':
        _wake()
    note = receipt['note']
    return {'status': receipt['status'], 'task': store.public(receipt['task'], include_input=True),
            'document': serialize_note_doc(session, note, user) if note is not None else None}


@router.get('/planner-settings')
def read_planner_settings(session: Session = Depends(get_session), user: User = Depends(get_current_active_user)):
    return store.public_settings(store.get_settings_row(session, user.id))


@router.put('/planner-settings')
def save_planner_settings(body: PlannerSettingsUpdate, session: Session = Depends(get_session),
                          user: User = Depends(get_current_active_user)):
    submissions.require_execution_authority(user)
    row = store.get_settings_row(session, user.id)
    row.backend, row.ollama_model, row.max_parallel = body.backend, body.ollamaModel.strip(), body.maxParallel
    row.updated_at = time.time()
    session.add(row)
    session.commit()
    session.refresh(row)
    _wake()
    return store.public_settings(row)


@router.get('/planner-models')
def list_planner_models(user: User = Depends(get_current_active_user)):
    """Installed Ollama models; an unreachable provider is an error, never a fallback."""
    from backend.core.ai.chat import OllamaClientError, get_ai_provider, list_ollama_models
    submissions.require_execution_authority(user)
    try:
        provider = get_ai_provider('ollama')
        models = list_ollama_models(provider)
    except (OllamaClientError, ValueError) as exc:
        raise HTTPException(503, f'无法读取 Ollama 模型：{exc}') from exc
    return {'models': models, 'defaultModel': provider.default_model or ''}


@router.get('/{task_id}')
def read_agent_task(task_id: str, session: Session = Depends(get_session),
                    user: User = Depends(get_current_active_user)):
    try:
        task = store.require(session, task_id, owner_id=user.id)
    except KeyError as exc:
        raise HTTPException(404, '任务不存在') from exc
    return {'task': store.public(task, include_input=True)}


def _control(action: str, task_id: str, body: ControlRequest, session: Session, user: User) -> dict:
    submissions.require_execution_authority(user)
    owner_id = user.id  # Captured before rollback expires a session-bound user.
    try:
        store.require(session, task_id, owner_id=owner_id)
    except KeyError as exc:
        raise HTTPException(404, '任务不存在') from exc
    db_engine = session.get_bind()
    # The control opens its own transaction; never hold this read across it.
    session.rollback()
    supervisor = _supervisor()
    if supervisor is None:
        raise HTTPException(503, '任务调度器尚未就绪')
    control = getattr(supervisor, f'{action}_task')
    try:
        task = control(task_id, owner_id, body.expectedVersion, db_engine=db_engine)
    except store.StaleTask as exc:
        raise HTTPException(409, '任务状态已变化，请刷新后重试') from exc
    except KeyError as exc:
        raise HTTPException(404, '任务不存在') from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc) or '当前状态不允许该操作') from exc
    except RuntimeError as exc:
        raise HTTPException(503, str(exc) or '任务调度器不可用') from exc
    return {'task': store.public(task)}


@router.post('/{task_id}/retry')
def retry_agent_task(task_id: str, body: ControlRequest, session: Session = Depends(get_session),
                     user: User = Depends(get_current_active_user)):
    return _control('retry', task_id, body, session, user)


@router.post('/{task_id}/cancel')
def cancel_agent_task(task_id: str, body: ControlRequest, session: Session = Depends(get_session),
                      user: User = Depends(get_current_active_user)):
    return _control('cancel', task_id, body, session, user)


@router.post('/{task_id}/replan')
def replan_agent_task(task_id: str, body: ControlRequest, session: Session = Depends(get_session),
                      user: User = Depends(get_current_active_user)):
    return _control('replan', task_id, body, session, user)
