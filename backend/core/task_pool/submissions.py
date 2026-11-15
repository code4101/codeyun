"""Explicit conversation submissions on note documents, and answer writeback.

A submission is the only way user text becomes task-pool work: the editor
sends the full blocks of one saved conversation DRAFT. Nothing scans text,
and no ``@``/number/``+`` marker delimits questions; the draft is one whole
question with all its rich blocks.

``submit`` verifies execution authority (real active superuser) and document
editor ACL, checks the stored draft equals the submitted blocks exactly, then
in ONE note-docs provider transaction (field CAS on ``content``) turns the
draft into a submitted QUESTION turn plus a fresh draft and stages the root
task and its ``submitted`` event. Any failure rolls back body, task and event.

The task references the independent document only (public note ID,
conversation ID, round ID). Graph IDs are provenance; detaching or moving a
graph node never touches the task. Prior rounds are context, not
dependencies: their snapshot and durable task IDs are stored so a dispatcher
can resolve still-running predecessors later, and a failed earlier round never
blocks a follow-up.

Session continuity: every written ANSWER records the native ``sessionId`` that
produced it. A follow-up by default resumes the conversation's latest recorded
session (``context.session = {mode: 'resume', sessionId, roundId}``); the
document's history text is then NOT sent again, since user edits of earlier
questions/answers are personal notes and the original session is the
authority. ``session_mode='new'`` (or no resumable session for this executor)
starts a fresh session whose context names the old session ID and carries the
block's current question/answer text as background
(``context.session = {mode: 'new', previousSessionId, reason}`` + ``history``).
"""
from __future__ import annotations

import copy
import json
from typing import Any, Callable

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from backend.core.project_graph import conversations as conv
from backend.models import NoteNode, TaskPoolItem, User

from . import store

SCHEMA = 'codeyun.task-pool.submission/1'
SESSION_MODES = ('resume', 'new')
MAX_ID = 128
MAX_BLOCKS = 2000
MAX_BYTES = 8_000_000
MEDIA_KEYS = ('url', 'src', 'href', 'fileId', 'attachmentId')


def _text(node: Any) -> str:
    if isinstance(node, dict):
        if isinstance(node.get('text'), str):
            return node['text']
        return ''.join(_text(child) for child in node.get('children') or [])
    return ''


def full_text(blocks: list[dict]) -> str:
    """Whole question text, one line per top-level block; never split further."""
    return '\n'.join(_text(block) for block in blocks)


def media_refs(blocks: Any) -> list[dict]:
    """Referenced media/link targets of the question blocks, in document order."""
    found: list[dict] = []

    def walk(node):
        if isinstance(node, dict):
            refs = {key: node[key] for key in MEDIA_KEYS if isinstance(node.get(key), str) and node[key]}
            if refs:
                # Inline data URLs stay in the blocks; only a marker is listed.
                refs = {k: (v if not v.startswith('data:') else v[:v.find(',')] + ',…') for k, v in refs.items()}
                found.append({'type': node.get('type', ''), **refs})
            for child in node.get('children') or []:
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    walk(blocks)
    return found


def _locate(value: list, conversation_id: str) -> list[tuple[list, int]]:
    """``(container, index)`` of every CONVERSATION with ``conversation_id``."""
    hits: list[tuple[list, int]] = []

    def walk(children):
        for index, node in enumerate(children):
            if not isinstance(node, dict):
                continue
            if node.get('type') == conv.CONVERSATION and node.get('conversationId') == conversation_id:
                hits.append((children, index))
            elif isinstance(node.get('children'), list):
                walk(node['children'])

    walk(value)
    return hits


def _check_blocks(blocks: Any) -> list[dict]:
    if not isinstance(blocks, list) or not blocks or len(blocks) > MAX_BLOCKS \
            or not all(isinstance(block, dict) for block in blocks):
        raise HTTPException(422, '提交内容必须是 1–2000 个 Plate 块')
    if len(json.dumps(blocks, ensure_ascii=False)) > MAX_BYTES:
        raise HTTPException(413, '提交内容过大')
    if not full_text(blocks).strip() and not media_refs(blocks):
        raise HTTPException(422, '草稿为空，不能提交')
    return copy.deepcopy(blocks)


def submission_key(document_id: str, conversation_id: str, key: str) -> str:
    """Owner-unique dedup key; scoped so a copied conversation never aliases another."""
    return f'note:{document_id}:{conversation_id}:{key}'


def fingerprint(*, document_id: str, conversation_id: str, draft_id: str, executor: str, blocks: list,
                session_mode: str = 'resume') -> str:
    body = {'documentId': document_id, 'conversationId': conversation_id, 'draftId': draft_id,
            'executor': executor, 'blocks': blocks}
    if session_mode != 'resume':  # Default requests keep their pre-existing fingerprint.
        body['sessionMode'] = session_mode
    return store.digest(body)


def _canonical_document_id(value: Any) -> str:
    text = str(value or '').strip()
    if not text.isdigit() or len(text) > 18:
        raise HTTPException(422, 'documentId 必须是文档公开编号')
    return str(int(text))


def _identifier(value: Any, name: str) -> str:
    text = str(value or '').strip()
    if not text or len(text) > MAX_ID:
        raise HTTPException(422, f'{name} 无效')
    return text


def require_execution_authority(user: User | None) -> User:
    """Local CLI execution belongs to an active real superuser only."""
    if user is None or not user.is_active or not user.is_superuser:
        raise HTTPException(403, '仅本机管理员可以提交执行任务')
    return user


def _replay(session: Session, task: TaskPoolItem, digest: str, user: User) -> dict:
    if (task.input_json or {}).get('fingerprint') != digest:
        raise HTTPException(409, '同一提交键的请求内容、执行者或文档引用不一致')
    from backend.core.notes.documents import get_note_doc, note_doc_access
    note = None
    try:
        candidate = get_note_doc(session, task.document_id or '')
        if note_doc_access(session, candidate, user).role in {'viewer', 'editor', 'manager'}:
            note = candidate
    except HTTPException:
        pass
    return {'status': 'duplicate', 'task': task, 'note': note}


def _prior_context(session: Session, owner_id: int, document_id: str, conversation: dict, *,
                   executor: str, session_mode: str) -> dict:
    rounds = []
    for turn in conv.turns(conversation):
        answers = [child.get('aiTaskId') for child in turn.get('children') or []
                   if child.get('type') == conv.ANSWER and child.get('aiTaskId')]
        rounds.append({'roundId': turn.get('roundId', ''), 'answerTaskIds': answers})
    prior_ids = session.exec(select(TaskPoolItem.id).where(
        TaskPoolItem.owner_id == owner_id, TaskPoolItem.kind == 'submission',
        TaskPoolItem.document_id == document_id,
        TaskPoolItem.conversation_id == conversation.get('conversationId')).order_by(TaskPoolItem.created_at)).all()
    # Context only: dispatch resolves these durable IDs; none is a success dependency.
    context = {'rounds': rounds, 'priorTaskIds': list(prior_ids)}
    if not rounds:
        return {'history': [], **context}
    prior = conv.latest_session(conversation)
    if session_mode == 'resume' and prior and prior['application'] == store.EXECUTORS[executor]:
        return {**context, 'session': {'mode': 'resume', 'sessionId': prior['sessionId'], 'roundId': prior['roundId']}}
    reason = ('requested' if session_mode == 'new' else 'no_session' if not prior else 'executor_changed')
    return {'history': conv.history_blocks(conversation), **context,
            'session': {'mode': 'new', 'previousSessionId': prior['sessionId'] if prior else '', 'reason': reason}}


def submit(session: Session, user: User | None, *, document_id: Any, conversation_id: Any, draft_id: Any,
           key: Any, executor: Any, blocks: Any, graph_id: int | None = None, node_id: str | None = None,
           workspace: str | None = None, session_mode: Any = 'resume') -> dict:
    """Submit one saved draft; returns ``{'status': 'created'|'duplicate', 'task', 'note'}``.

    ``session_mode`` is ``'resume'`` (default: continue the conversation's last
    recorded agent session) or ``'new'`` (fresh session with the old session
    ID and the block's current history as background); see module docstring.

    ``task`` is the root ``TaskPoolItem``; ``note`` the document after the
    submission (``None`` on a replay whose document is gone or unreadable).
    A replay of the same key returns the original task even after its draft
    was removed; the same key with another request, executor or reference is
    409. Commits (through the note-docs provider) or raises HTTPException.
    """
    from backend.core.notes.documents import (
        NoteDocUpdateRequest, apply_note_doc_update, plate_envelope, plate_value, require_note_doc,
    )

    user = require_execution_authority(user)
    document_id = _canonical_document_id(document_id)
    conversation_id = _identifier(conversation_id, 'conversationId')
    draft_id = _identifier(draft_id, 'draftId')
    raw_key = _identifier(key, 'submissionKey')
    try:
        executor = store.normalize_executor(executor)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    blocks = _check_blocks(blocks)
    session_mode = str(session_mode or 'resume')
    if session_mode not in SESSION_MODES:
        raise HTTPException(422, 'sessionMode 无效')
    dedup = submission_key(document_id, conversation_id, raw_key)
    digest = fingerprint(document_id=document_id, conversation_id=conversation_id, draft_id=draft_id,
                         executor=executor, blocks=blocks, session_mode=session_mode)
    existing = store.find_submission(session, user.id, dedup)
    if existing is not None:
        return _replay(session, existing, digest, user)

    note, _ = require_note_doc(session, document_id, user, 'editor')
    value = plate_value(note)
    if value is None:
        raise HTTPException(422, '只有 Plate 文档支持对话提交')
    value = copy.deepcopy(value)
    hits = _locate(value, conversation_id)
    if len(hits) != 1:
        raise HTTPException(409, '对话不存在' if not hits else '文档中存在重复的对话 ID')
    container, index = hits[0]
    conversation = container[index]
    children = conversation.get('children') or []
    draft = children[-1] if children and isinstance(children[-1], dict) else {}
    if draft.get('type') != conv.DRAFT or draft.get('id') != draft_id:
        raise HTTPException(409, '草稿已变化，请刷新后重试')
    if draft.get('children') != blocks:
        raise HTTPException(409, '已保存的草稿与提交内容不一致，请先保存后重试')

    round_id = conv.stable_id(dedup, 'round')
    if any(turn.get('roundId') == round_id for turn in conv.turns(conversation)):
        raise HTTPException(409, '该轮次已存在，但没有对应任务')
    request = {
        'schema': SCHEMA, 'fingerprint': digest,
        'document': {'id': document_id, 'title': note.title or ''},
        'conversationId': conversation_id, 'draftId': draft_id, 'roundId': round_id,
        'turnId': conv.stable_id(dedup, 'turn'), 'executor': executor,
        'blocks': blocks, 'text': full_text(blocks), 'media': media_refs(blocks),
        'context': _prior_context(session, user.id, document_id, conversation, executor=executor,
                                  session_mode=session_mode),
        'provenance': {k: v for k, v in (('graphId', graph_id), ('nodeId', node_id)) if v not in (None, '')},
        'submittedBy': user.id,
    }
    container[index] = conv.append_turn(conversation, blocks, dedup)
    # Explicit rounds are frozen by the editor; old regex-promoted questions
    # carry no marker and stay ordinary editable notes.
    turn = next(t for t in conv.turns(container[index]) if t.get('roundId') == round_id)
    turn.update(submitted=True, submissionKey=raw_key)
    conv.question_of(turn)['submitted'] = True
    if workspace is None:
        from backend.core.settings import ROOT_DIR
        workspace = str(ROOT_DIR)
    staged: list[TaskPoolItem] = []

    def stage(tx: Session) -> None:
        staged[:] = [store.stage_submission(
            tx, owner_id=user.id, submission_key=dedup, executor=executor, title=conv.default_title(blocks),
            request=request, workspace=workspace, document_id=document_id, conversation_id=conversation_id,
            round_id=round_id)]

    update = NoteDocUpdateRequest(base_version=int(note.version or 1), expected_fields={'content': note.content},
                                  content=plate_envelope(value))
    try:
        note = apply_note_doc_update(session, note, update, user, source_kind='task_submission', stage=stage)
    except (HTTPException, IntegrityError) as exc:
        if isinstance(exc, HTTPException) and exc.status_code != 409:
            raise
        session.rollback()
        existing = store.find_submission(session, user.id, dedup)
        if existing is None:
            raise HTTPException(409, '文档已被修改，请刷新后重试') from exc
        return _replay(session, existing, digest, user)
    return {'status': 'created', 'task': staged[0], 'note': note}


# ---------------------------------------------------------------- writeback

ANSWER_ATTEMPTS = 3


def answer_blocks(summary: str, details: str) -> list[dict]:
    """Plain Plate paragraphs for an accepted answer (summary first, then details)."""
    lines = [str(summary or '').strip()] + [line for line in str(details or '').splitlines() if line.strip()]
    return [{'type': 'p', 'children': [{'text': line}]} for line in lines if line]


def _has_answer(node: Any, task_id: str) -> bool:
    if isinstance(node, dict):
        return node.get('aiTaskId') == task_id or any(_has_answer(c, task_id) for c in node.get('children') or [])
    return False


def answer_session_id(session: Session, task: TaskPoolItem) -> str:
    """Native session that produced ``task``'s answer: the root's own, else its latest-updated descendant's."""
    own = str((task.session_json or {}).get('sessionId') or '')
    if own:
        return own
    rows = session.exec(select(TaskPoolItem).where(
        TaskPoolItem.root_id == task.id, TaskPoolItem.id != task.id, TaskPoolItem.owner_id == task.owner_id,
        TaskPoolItem.executor == task.executor).order_by(TaskPoolItem.updated_at.desc())).all()
    return next((str(row.session_json['sessionId']) for row in rows
                 if (row.session_json or {}).get('sessionId')), '')


def _receipt(status: str, reason: str = '', version: int | None = None, retryable: bool = False) -> dict:
    return {'status': status, 'reason': reason, 'documentVersion': version, 'retryable': retryable}


def write_answer(session: Session, task: TaskPoolItem, summary: str, details: str = '', *,
                 stage: Callable[[Session], None] | None = None) -> dict:
    """Append ``task``'s accepted answer to its own round; exactly once per task ID.

    Addresses the round only by the task's independent document, conversation
    and round IDs (no graph lookup). Uses the note-docs provider field CAS as
    the task owner; a concurrent edit is re-read and retried, and later turns
    and the trailing draft are preserved. ``stage`` (e.g. the caller's task
    receipt transition) commits atomically with the body change; on any
    non-applied outcome nothing is committed.

    Returns ``{'status', 'reason', 'documentVersion', 'retryable'}``:

    - ``applied``: the answer was written (``documentVersion`` is the new version).
    - ``duplicate``: an answer with this task ID already exists; nothing written.
    - ``unavailable``: cannot be written; ``reason`` is one of ``owner_inactive``,
      ``document_missing``, ``no_access``, ``not_plate``, ``conversation_missing``,
      ``conversation_ambiguous``, ``round_missing``, ``empty_answer``, ``conflict``
      (only ``conflict`` is ``retryable``).
    """
    from backend.core.notes.documents import (
        NoteDocUpdateRequest, apply_note_doc_update, get_note_doc, note_doc_access, plate_envelope, plate_value,
    )

    blocks = answer_blocks(summary, details)
    if not blocks:
        return _receipt('unavailable', 'empty_answer')
    user = session.get(User, task.owner_id)
    if user is None or not user.is_active:
        return _receipt('unavailable', 'owner_inactive')
    session_id = answer_session_id(session, task)
    for _ in range(ANSWER_ATTEMPTS):
        try:
            note = get_note_doc(session, task.document_id or '')
        except HTTPException:
            return _receipt('unavailable', 'document_missing')
        if note_doc_access(session, note, user).role not in {'editor', 'manager'}:
            return _receipt('unavailable', 'no_access')
        value = plate_value(note)
        if value is None:
            return _receipt('unavailable', 'not_plate')
        value = copy.deepcopy(value)
        hits = _locate(value, task.conversation_id or '')
        if len(hits) != 1:
            return _receipt('unavailable', 'conversation_ambiguous' if hits else 'conversation_missing')
        container, index = hits[0]
        if _has_answer(container[index], task.id):
            return _receipt('duplicate', version=int(note.version or 1))
        try:
            container[index] = conv.append_answer(container[index], task.round_id or '', task.id,
                                                  store.EXECUTORS.get(task.executor, task.executor), blocks,
                                                  session_id)
        except ValueError:
            return _receipt('unavailable', 'round_missing')
        update = NoteDocUpdateRequest(base_version=int(note.version or 1),
                                      expected_fields={'content': note.content}, content=plate_envelope(value))
        try:
            note = apply_note_doc_update(session, note, update, user, source_kind='task_answer', stage=stage)
        except HTTPException as exc:
            session.rollback()
            if exc.status_code != 409:
                return _receipt('unavailable', 'no_access' if exc.status_code == 403 else 'document_missing')
            session.expire_all()
            continue
        return _receipt('applied', version=int(note.version or 1))
    return _receipt('unavailable', 'conflict', retryable=True)
