"""Where a node's @-tasks come from, and whether they may run a local CLI.

A node body is either inline graph details or a referenced independent document
(document_refs.py). Inline sources keep their node-scoped claims. A document
source is claimed by document identity (``claim_subject``), so one mention in a
document referenced by several nodes or graphs yields exactly one task.

Execution authority extends the graph policy to the document input: mentions run
automatically only from a document owned by the graph owner with no editor or
manager grant to anybody else. Other readable documents are context only; their
mentions become explicit ``blocked`` tasks. Unreadable documents disclose nothing.
Authority is re-verified at scan, at context read (worker launch) and at finish.
"""
from __future__ import annotations

from typing import Callable

from fastapi import HTTPException
from sqlmodel import Session

from backend.api import note_docs
from backend.core.project_graph.document_refs import document_ref
from backend.models import User

ATTEMPTS = 4


def claim_subject(node_id: str, document_id: str | None) -> str:
    return f'document:{document_id}' if document_id else node_id


def task_subject(task: dict) -> str:
    """Claim subject of a task; legacy tasks are node-scoped."""
    return task.get('claimSubject') or task['nodeId']


def resolve_source(session: Session, owner: User, node_id: str, node: dict) -> dict:
    """Effective body for the graph owner plus execution authority.

    Returns ``{kind, subject, details, revision, documentId, executable, reason}``; kind is
    ``inline`` or ``document``. ``details`` is empty for unreadable documents.
    """
    ref = document_ref(node) if isinstance(node, dict) else None
    if ref is None:
        return {'kind': 'inline', 'subject': node_id, 'details': (node or {}).get('details') or [],
                'revision': (node or {}).get('updatedAt'), 'documentId': None, 'executable': True, 'reason': ''}
    source = {'kind': 'document', 'subject': claim_subject(node_id, ref), 'details': [],
              'documentId': ref, 'executable': False}
    try:
        note, access = note_docs.require_note_doc(session, ref, owner, 'viewer')
    except HTTPException:
        return {**source, 'reason': '关联文档不存在或图所有者无读取权限'}
    value = note_docs.plate_value(note)
    if value is None:
        return {**source, 'reason': '关联文档不是 Plate 正文'}
    source['details'] = value
    source['revision'] = note.version
    if note.user_id != owner.id:
        return {**source, 'reason': '关联文档不属于图所有者，其中的 @ 不会自动执行'}
    if any(role in {'editor', 'manager'} and key != f'user:{owner.id}'
           for key, role in note_docs.note_doc_grants(session, note).items()):
        return {**source, 'reason': '关联文档有其他可编辑成员，请先收回编辑权限再自动执行'}
    return {**source, 'executable': True, 'reason': ''}


def require_task_source(session: Session, owner: User, task: dict, node: dict | None) -> dict:
    """Source of a running task, failing if its node no longer has that source.

    403: the node was deleted, now references another (or no) document, or the
    document lost execution authority. A task never writes to another document.
    """
    if node is None:
        raise HTTPException(403, '原节点已删除')
    source = resolve_source(session, owner, task['nodeId'], node)
    if source['documentId'] != task.get('documentId'):
        raise HTTPException(403, '节点引用的文档已改变，任务不会写入其他文档')
    if not source['executable']:
        raise HTTPException(403, source['reason'])
    return source


def write_document_reply(session: Session, owner: User, document_id: str,
                         transform: Callable[[list], list], mutation_id: str) -> bool:
    """Read-transform-write a document body through the provider's CAS update.

    Concurrent user edits are re-read and re-merged by ``transform`` instead of
    being overwritten; an idempotent transform makes retries safe. Returns
    whether the body changed.
    """
    for attempt in range(ATTEMPTS):
        session.expire_all()
        note, _ = note_docs.require_note_doc(session, document_id, owner, 'editor')
        value = note_docs.plate_value(note)
        if value is None:
            raise HTTPException(403, '关联文档不是 Plate 正文')
        after = transform(value)
        if after == value:
            return False
        request = note_docs.NoteDocUpdateRequest(content=note_docs.plate_envelope(after),
            base_version=int(note.version or 1), expected_fields={'content': note.content}, mutation_id=mutation_id)
        try:
            note_docs.apply_note_doc_update(session, note, request, owner, source_kind='agent')
            return True
        except HTTPException as exc:
            session.rollback()
            if exc.status_code != 409 or attempt == ATTEMPTS - 1:
                raise
    return False
