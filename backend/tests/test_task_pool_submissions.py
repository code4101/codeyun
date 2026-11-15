"""Explicit conversation submission into the task pool, and accepted-answer writeback.

File SQLite (real locking) with users: 1 superuser owner, 2 plain editor, 3 viewer.
"""
import json
import threading

import pytest
from fastapi import HTTPException
from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine, func, select

from backend.core.notes.documents import NoteDocUpdateRequest, apply_note_doc_update, plate_value
from backend.core.project_graph import conversations as conv
from backend.core.task_pool import store, submissions
from backend.models import NoteNode, ResourceAccessGrant, TaskPoolEvent, TaskPoolItem, User

RICH = [{'type': 'p', 'id': 'a', 'children': [{'text': '1、先看 '}, {'text': '@cc', 'bold': True}, {'text': ' 这里'}]},
        {'type': 'p', 'id': 'b', 'children': [{'text': '2、第二点仍属同一问题'}]},
        {'type': 'p', 'id': 'c', 'children': [{'text': '+、补充 @cx'}]},
        {'type': 'img', 'id': 'i', 'url': 'https://example.com/a.png', 'children': [{'text': ''}]}]


@pytest.fixture
def engine(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'pool.db').as_posix()}",
                           connect_args={'check_same_thread': False, 'timeout': 30})

    @event.listens_for(engine, 'connect')
    def _wal(dbapi_connection, _record):
        dbapi_connection.execute('PRAGMA journal_mode=WAL')

    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(User(id=1, username='owner', hashed_password='x', is_active=True, is_superuser=True))
        session.add(User(id=2, username='editor', hashed_password='x', is_active=True))
        session.add(User(id=3, username='viewer', hashed_password='x', is_active=True))
        session.commit()
    yield engine
    engine.dispose()


def conversation(draft_blocks, cid='c1', draft_id='d1'):
    return {'type': conv.CONVERSATION, 'id': cid, 'conversationId': cid, 'title': '对话', 'collapsed': False,
            'children': [{'type': conv.DRAFT, 'id': draft_id, 'children': draft_blocks}]}


def add_doc(engine, value, numeric_id=7):
    with Session(engine) as session:
        session.add(NoteNode(id=f'doc-{numeric_id}', numeric_id=numeric_id, user_id=1, title='T', format_type='plate',
                             content=json.dumps({'schema': 'codeyun.plate', 'version': 1, 'value': value}), version=1))
        for user_id, role in ((2, 'editor'), (3, 'viewer')):
            session.add(ResourceAccessGrant(resource_type='note', resource_id=str(numeric_id),
                                            subject_key=f'user:{user_id}', subject_type='user',
                                            subject_user_id=user_id, role=role))
        session.commit()
    return str(numeric_id)


def submit(engine, blocks, *, user_id=1, doc='7', cid='c1', draft='d1', key='d1', executor='cc', **extra):
    with Session(engine) as session:
        receipt = submissions.submit(session, session.get(User, user_id), document_id=doc, conversation_id=cid,
                                     draft_id=draft, key=key, executor=executor, blocks=blocks, **extra)
        return receipt['status'], receipt['task'].id


def doc_value(engine, doc='7'):
    with Session(engine) as session:
        return plate_value(session.exec(select(NoteNode).where(NoteNode.numeric_id == int(doc))).one())


def save_value(engine, value, user_id=1, doc='7'):
    with Session(engine) as session:
        note = session.exec(select(NoteNode).where(NoteNode.numeric_id == int(doc))).one()
        body = NoteDocUpdateRequest(base_version=note.version, expected_fields={'content': note.content},
                                    content=json.dumps({'schema': 'codeyun.plate', 'version': 1, 'value': value}))
        apply_note_doc_update(session, note, body, session.get(User, user_id))


def task(engine, task_id):
    with Session(engine) as session:
        return session.get(TaskPoolItem, task_id)


def count(engine, model):
    with Session(engine) as session:
        return session.exec(select(func.count()).select_from(model)).one()


def test_rich_numbered_question_is_one_whole_submission(engine):
    add_doc(engine, [{'type': 'p', 'children': [{'text': 'intro'}]}, conversation(RICH)])
    status, task_id = submit(engine, RICH, graph_id=5, node_id='n1')
    assert status == 'created' and count(engine, TaskPoolItem) == 1 and count(engine, TaskPoolEvent) == 1
    row = task(engine, task_id)
    data = row.input_json
    assert data['blocks'] == RICH and data['text'] == '1、先看 @cc 这里\n2、第二点仍属同一问题\n+、补充 @cx\n'
    assert data['media'] == [{'type': 'img', 'url': 'https://example.com/a.png'}]
    assert data['provenance'] == {'graphId': 5, 'nodeId': 'n1'} and data['document']['id'] == '7'
    assert (row.state, row.executor, row.document_id, row.conversation_id) == ('planning', 'cc', '7', 'c1')
    assert row.depends_on == [] and row.round_id == data['roundId']
    value = doc_value(engine)
    assert value[0] == {'type': 'p', 'children': [{'text': 'intro'}]}
    [turn] = conv.turns(value[1])
    assert turn['roundId'] == row.round_id and conv.question_of(turn)['children'] == RICH
    draft = value[1]['children'][-1]
    assert draft['type'] == conv.DRAFT and draft['id'] != 'd1' and draft['children'] == [{'type': 'p', 'children': [{'text': ''}]}]


def test_saving_conversations_or_drafts_never_queues(engine):
    add_doc(engine, [conversation([{'type': 'p', 'children': [{'text': ''}]}])])
    save_value(engine, [conversation([{'type': 'p', 'children': [{'text': '@cc 做点事'}]}]),
                        conversation(RICH, cid='c2', draft_id='d2')])
    assert count(engine, TaskPoolItem) == 0 and count(engine, TaskPoolEvent) == 0
    empty = [{'type': 'p', 'children': [{'text': '  '}]}]
    save_value(engine, [conversation(empty)])
    with pytest.raises(HTTPException) as exc:
        submit(engine, empty)
    assert exc.value.status_code == 422 and count(engine, TaskPoolItem) == 0


def test_draft_must_match_saved_structure(engine):
    add_doc(engine, [conversation(RICH)])
    for kwargs, code in (({'blocks': RICH[:2]}, 409), ({'blocks': RICH, 'draft': 'other'}, 409),
                         ({'blocks': RICH, 'cid': 'missing'}, 409), ({'blocks': RICH, 'doc': 'abc'}, 422),
                         ({'blocks': RICH, 'executor': 'gpt'}, 422)):
        with pytest.raises(HTTPException) as exc:
            submit(engine, **kwargs)
        assert exc.value.status_code == code, kwargs
    assert count(engine, TaskPoolItem) == 0 and doc_value(engine) == [conversation(RICH)]


def test_replay_returns_original_even_after_draft_removed_and_mismatch_conflicts(engine):
    add_doc(engine, [conversation(RICH)])
    created = submit(engine, RICH)
    save_value(engine, [{'type': 'p', 'children': [{'text': 'conversation deleted'}]}])
    assert submit(engine, RICH) == ('duplicate', created[1])
    for kwargs in ({'blocks': RICH[:1]}, {'blocks': RICH, 'executor': 'codex'}, {'blocks': RICH, 'draft': 'd9'}):
        with pytest.raises(HTTPException) as exc:
            submit(engine, **kwargs)
        assert exc.value.status_code == 409, kwargs
    assert count(engine, TaskPoolItem) == 1 and count(engine, TaskPoolEvent) == 1


def test_concurrent_double_submit_creates_one_task_and_one_turn(engine):
    add_doc(engine, [conversation(RICH)])
    barrier = threading.Barrier(2, timeout=10)
    local = threading.local()

    def hold(conn, cursor, statement, *args):
        if statement.lstrip().upper().startswith('UPDATE NOTENODE ') and not getattr(local, 'held', False):
            local.held = True
            try:
                barrier.wait()
            except threading.BrokenBarrierError:
                pass

    event.listen(engine, 'before_cursor_execute', hold)
    results = [None, None]

    def run(index):
        try:
            results[index] = submit(engine, RICH)
        except HTTPException as exc:
            results[index] = exc.status_code

    threads = [threading.Thread(target=run, args=(i,)) for i in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    event.remove(engine, 'before_cursor_execute', hold)
    assert sorted(r[0] for r in results) == ['created', 'duplicate'], results
    assert results[0][1] == results[1][1]
    assert count(engine, TaskPoolItem) == 1 and count(engine, TaskPoolEvent) == 1
    assert len(conv.turns(doc_value(engine)[0])) == 1


def test_execution_authority_required(engine):
    add_doc(engine, [conversation(RICH)])
    for user_id in (2, 3):
        with pytest.raises(HTTPException) as exc:
            submit(engine, RICH, user_id=user_id)
        assert exc.value.status_code == 403
    with Session(engine) as session:
        owner = session.get(User, 1)
        owner.is_active = False
        session.add(owner)
        session.commit()
    with pytest.raises(HTTPException) as exc:
        submit(engine, RICH)
    assert exc.value.status_code == 403
    assert count(engine, TaskPoolItem) == 0 and doc_value(engine) == [conversation(RICH)]


def test_stage_failure_rolls_back_body_task_and_event(engine, monkeypatch):
    add_doc(engine, [conversation(RICH)])
    original = store.stage_submission

    def broken(session, **kwargs):
        original(session, **kwargs)
        session.flush()
        raise RuntimeError('crash after staging')

    monkeypatch.setattr(store, 'stage_submission', broken)
    with pytest.raises(RuntimeError):
        submit(engine, RICH)
    assert count(engine, TaskPoolItem) == 0 and count(engine, TaskPoolEvent) == 0
    assert doc_value(engine) == [conversation(RICH)]
    monkeypatch.setattr(store, 'stage_submission', original)
    assert submit(engine, RICH)[0] == 'created'


def test_input_is_immutable_after_later_document_edits(engine):
    add_doc(engine, [conversation(RICH)])
    _, task_id = submit(engine, RICH)
    before = task(engine, task_id)
    value = doc_value(engine)
    conv.question_of(conv.turns(value[0])[0])['children'][0]['children'] = [{'text': '改写后的问题'}]
    value[0]['children'][-1]['children'] = [{'type': 'p', 'children': [{'text': '新草稿'}]}]
    save_value(engine, value)
    after = task(engine, task_id)
    assert after.input_json == before.input_json and after.input_json['blocks'] == RICH
    assert after.input_hash == store.digest(after.input_json) and after.version == before.version


def test_followup_keeps_context_without_depending_on_failed_prior_round(engine):
    add_doc(engine, [conversation(RICH)])
    _, first_id = submit(engine, RICH)
    with Session(engine) as session:
        store.transition(session, session.get(TaskPoolItem, first_id), state='failed', error='boom')
        session.commit()
    value = doc_value(engine)
    draft = value[0]['children'][-1]
    followup = [{'type': 'p', 'children': [{'text': '上一轮失败了，换个思路'}]}]
    draft['children'] = followup
    save_value(engine, value)
    status, second_id = submit(engine, followup, draft=draft['id'], key=draft['id'], executor='codex')
    second = task(engine, second_id)
    assert status == 'created' and second.depends_on == [] and second.executor == 'codex'
    context = second.input_json['context']
    assert context['priorTaskIds'] == [first_id]
    assert [r['roundId'] for r in context['rounds']] == [task(engine, first_id).round_id]
    assert context['history'][0]['children'] == RICH
    assert second.round_id != task(engine, first_id).round_id
    assert len(conv.turns(doc_value(engine)[0])) == 2


def test_write_answer_appends_once_and_preserves_later_draft(engine):
    add_doc(engine, [conversation(RICH)])
    _, task_id = submit(engine, RICH)
    value = doc_value(engine)
    value[0]['children'][-1]['children'] = [{'type': 'p', 'children': [{'text': '后续草稿'}]}]
    save_value(engine, value)
    staged = []
    with Session(engine) as session:
        row = session.get(TaskPoolItem, task_id)
        receipt = submissions.write_answer(session, row, '完成了', '细节一\n\n细节二',
                                           stage=lambda tx: staged.append(store.add_event(tx, 1, task_id, 'answered')))
        assert receipt['status'] == 'applied' and not receipt['retryable']
        again = submissions.write_answer(session, session.get(TaskPoolItem, task_id), '完成了', '')
        assert again['status'] == 'duplicate'
    conversation_value = doc_value(engine)[0]
    [turn] = conv.turns(conversation_value)
    [answer] = [c for c in turn['children'] if c['type'] == conv.ANSWER]
    assert answer['aiTaskId'] == task_id and answer['application'] == 'claude'
    assert [b['children'][0]['text'] for b in answer['children']] == ['完成了', '细节一', '细节二']
    assert conversation_value['children'][-1]['children'] == [{'type': 'p', 'children': [{'text': '后续草稿'}]}]
    with Session(engine) as session:
        assert [e.kind for e in session.exec(select(TaskPoolEvent).order_by(TaskPoolEvent.id))] == ['submitted', 'answered']


def test_write_answer_unavailable_when_round_is_gone(engine):
    add_doc(engine, [conversation(RICH)])
    _, task_id = submit(engine, RICH)
    before = doc_value(engine)
    save_value(engine, [conversation([{'type': 'p', 'children': [{'text': ''}]}])])
    with Session(engine) as session:
        receipt = submissions.write_answer(session, session.get(TaskPoolItem, task_id), 'x', '')
    assert receipt == {'status': 'unavailable', 'reason': 'round_missing', 'documentVersion': None, 'retryable': False}
    save_value(engine, [{'type': 'p', 'children': [{'text': '对话已删除'}]}])
    with Session(engine) as session:
        assert submissions.write_answer(session, session.get(TaskPoolItem, task_id), 'x')['reason'] == 'conversation_missing'
    assert before != doc_value(engine)


def test_explicit_round_is_marked_submitted_and_legacy_rounds_are_not(engine):
    legacy = conv.make_conversation([{'type': 'p', 'children': [{'text': '1、旧会议记录 @cc'}]}], 'legacy-seed')
    legacy['children'][-1]['children'] = RICH
    draft_id = legacy['children'][-1]['id']
    add_doc(engine, [legacy])
    submit(engine, RICH, cid=legacy['conversationId'], draft=draft_id, key=draft_id)
    with Session(engine) as session:  # Task status lookup unavailable: the marker lives in the body.
        for model in (TaskPoolEvent, TaskPoolItem):
            for row in session.exec(select(model)):
                session.delete(row)
        session.commit()
    old, new = conv.turns(doc_value(engine)[0])
    assert 'submitted' not in old and 'submitted' not in conv.question_of(old)
    assert new['submitted'] is True and new['submissionKey'] == draft_id
    assert conv.question_of(new)['submitted'] is True and conv.question_of(new)['children'] == RICH


def answered_round(engine, blocks, *, session_id, executor='cc', key='d1', draft='d1'):
    """Submit ``blocks`` and write its answer as if the native agent ran in ``session_id``."""
    _, task_id = submit(engine, blocks, draft=draft, key=key, executor=executor)
    with Session(engine) as session:
        row = session.get(TaskPoolItem, task_id)
        row.session_json = {**(row.session_json or {}), 'sessionId': session_id}
        session.add(row)
        session.commit()
        assert submissions.write_answer(session, session.get(TaskPoolItem, task_id), '答', '')['status'] == 'applied'
    return task_id


def followup(engine, text='追问', **extra):
    value = doc_value(engine)
    draft = value[0]['children'][-1]
    blocks = [{'type': 'p', 'children': [{'text': text}]}]
    draft['children'] = blocks
    save_value(engine, value)
    _, task_id = submit(engine, blocks, draft=draft['id'], key=draft['id'], **extra)
    return task(engine, task_id)


def test_answer_records_native_session_id(engine):
    add_doc(engine, [conversation(RICH)])
    answered_round(engine, RICH, session_id='sess-1')
    [turn] = conv.turns(doc_value(engine)[0])
    [answer] = [c for c in turn['children'] if c['type'] == conv.ANSWER]
    assert answer['sessionId'] == 'sess-1'
    assert conv.latest_session(doc_value(engine)[0]) == {'sessionId': 'sess-1', 'application': 'claude',
                                                         'roundId': turn['roundId']}


def test_followup_resumes_last_session_by_default_without_resending_history(engine):
    add_doc(engine, [conversation(RICH)])
    answered_round(engine, RICH, session_id='sess-1')
    context = followup(engine).input_json['context']
    assert context['session']['mode'] == 'resume' and context['session']['sessionId'] == 'sess-1'
    assert 'history' not in context


def test_followup_new_session_carries_history_and_old_session_id(engine):
    add_doc(engine, [conversation(RICH)])
    answered_round(engine, RICH, session_id='sess-1')
    context = followup(engine, session_mode='new').input_json['context']
    assert context['session'] == {'mode': 'new', 'previousSessionId': 'sess-1', 'reason': 'requested'}
    assert context['history'][0]['children'] == RICH


def test_followup_with_other_executor_cannot_resume(engine):
    add_doc(engine, [conversation(RICH)])
    answered_round(engine, RICH, session_id='sess-1')
    context = followup(engine, executor='codex').input_json['context']
    assert context['session']['mode'] == 'new' and context['session']['reason'] == 'executor_changed'


def test_invalid_session_mode_is_rejected(engine):
    add_doc(engine, [conversation(RICH)])
    with pytest.raises(HTTPException) as exc:
        submit(engine, RICH, session_mode='fork')
    assert exc.value.status_code == 422
