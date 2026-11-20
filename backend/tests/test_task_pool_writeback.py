import inspect
import json
import shutil

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from backend.core.task_pool import store
from backend.core.task_pool.writeback import flush_answers
from backend.models import TaskPoolEvent, TaskPoolItem, User

NOW = 50_000.0
OUTPUTS = {'accepted': True, 'summary': '结论', 'details': '第一行\n第二行', 'report': {'status': 'completed'}}


@pytest.fixture(scope='module')
def template(tmp_path_factory):
    path = tmp_path_factory.mktemp('wb') / 'template.db'
    engine = create_engine(f'sqlite:///{path}')
    SQLModel.metadata.create_all(engine)  # full schema once; each test gets its own copy
    with Session(engine) as session:
        session.add(User(id=1, username='admin', hashed_password='x', is_superuser=True, is_active=True))
        session.commit()
    engine.dispose()
    return path


@pytest.fixture
def engine(tmp_path, template):
    shutil.copy(template, tmp_path / 'wb.db')
    engine = create_engine(f"sqlite:///{tmp_path / 'wb.db'}", connect_args={'check_same_thread': False})
    yield engine
    engine.dispose()


def add_root(engine, **fields):
    values = dict(id='t1', owner_id=1, root_id='t1', kind='submission', state='completed', answer_state='pending',
                  outputs_json=dict(OUTPUTS), attempt_count=1, document_id='1', conversation_id='c', round_id='r',
                  session_json={'attempt': 1, 'nonce': 'n1'})
    values.update(fields)
    with Session(engine) as session:
        session.add(TaskPoolItem(**values))
        session.commit()


def read(engine):
    with Session(engine) as session:
        row = session.get(TaskPoolItem, 't1')
        session.expunge(row)
        events = [e.kind for e in session.exec(select(TaskPoolEvent).where(TaskPoolEvent.task_id == 't1'))]
        return row, events


def provider(status, reason='', retryable=False, calls=None):
    def write_answer(session, task, summary, details, *, stage=None):
        if calls is not None:
            calls.append((task.id, summary, details))
        return {'status': status, 'reason': reason, 'documentVersion': 3, 'retryable': retryable}
    return write_answer


def assert_output_kept(row):
    assert row.state == 'completed' and row.outputs_json == OUTPUTS and row.attempt_count == 1


# ---------------------------------------------------------------- injected provider

def test_applied_receipt_commits_inside_provider_stage(engine):
    add_root(engine)

    def write_answer(session, task, summary, details, *, stage=None):
        stage(session)
        session.commit()
        return {'status': 'applied', 'reason': '', 'documentVersion': 2, 'retryable': False}
    assert flush_answers(1, db_engine=engine, now=NOW, write_answer=write_answer)['written'] == 1
    row, events = read(engine)
    assert row.answer_state == 'written' and events == ['answer_written'] and row.retry_at is None
    assert_output_kept(row)
    calls = []
    assert flush_answers(1, db_engine=engine, now=NOW, write_answer=provider('applied', calls=calls))['written'] == 0
    assert calls == []


def test_conflict_keeps_pending_with_bounded_backoff_and_no_rerun(engine):
    add_root(engine)
    calls = []
    conflict = provider('unavailable', 'conflict', retryable=True, calls=calls)
    assert flush_answers(1, db_engine=engine, now=NOW, write_answer=conflict)['retry'] == 1
    row, _ = read(engine)
    assert row.answer_state == 'pending' and row.retry_at == NOW + 15
    assert row.session_json['writeback'] == {'attempts': 1, 'reason': 'conflict'} and row.session_json['nonce'] == 'n1'
    assert flush_answers(1, db_engine=engine, now=NOW + 5, write_answer=conflict)['retry'] == 0 and len(calls) == 1
    flush_answers(1, db_engine=engine, now=NOW + 20, write_answer=conflict)
    row, _ = read(engine)
    assert row.retry_at == NOW + 20 + 30 and row.session_json['writeback']['attempts'] == 2
    assert_output_kept(row)


def test_unknown_error_is_sanitized_retry_not_failure(engine):
    add_root(engine)

    def broken(*a, **k):
        raise KeyError('SECRET_TOKEN')
    assert flush_answers(1, db_engine=engine, now=NOW, write_answer=broken)['error'] == 1
    row, _ = read(engine)
    assert row.answer_state == 'pending' and row.session_json['writeback']['reason'] == 'writeback_error'
    assert 'SECRET' not in json.dumps(row.session_json) + row.wait_reason + row.error
    assert_output_kept(row)


def test_stage_fence_rolls_back_and_defers(engine):
    add_root(engine)

    def racing(session, task, summary, details, *, stage=None):
        with Session(engine) as other:  # another supervisor/user changes the task first
            row = other.get(TaskPoolItem, 't1')
            store.transition(other, row, answer_state='written')
            other.commit()
        session.add(TaskPoolEvent(owner_id=1, task_id='t1', kind='doc_body_marker'))
        try:
            stage(session)
            session.commit()
        except Exception:
            session.rollback()
            raise
    assert flush_answers(1, db_engine=engine, now=NOW, write_answer=racing)['stale'] == 1
    row, events = read(engine)
    assert 'doc_body_marker' not in events and 'answer_written' not in events


# ---------------------------------------------------------------- real provider (rich Plate document)

def _real_provider():
    submissions = pytest.importorskip('backend.core.task_pool.submissions')
    from backend.core.notes import documents as note_docs
    if 'stage' not in inspect.signature(note_docs.apply_note_doc_update).parameters:
        pytest.skip('note-docs stage hook not present in this checkout')
    return submissions, note_docs


@pytest.fixture
def doc(engine):
    submissions, note_docs = _real_provider()
    from backend.api.routes.notes.notes import build_note_node
    from backend.core.project_graph import conversations as conv
    from backend.schemas import NoteCreate
    conversation = conv.make_conversation([{'type': 'p', 'children': [{'text': '问题', 'bold': True}]}], 'seed')
    value = [{'type': 'h1', 'children': [{'text': '标题'}]}, conversation]
    with Session(engine) as session:
        note = build_note_node(NoteCreate(title='文档', format_type='plate', content=note_docs.plate_envelope(value)),
                               1, session)
        session.add(note)
        session.commit()
        doc_id = str(note.numeric_id)
    add_root(engine, document_id=doc_id, conversation_id=conversation['conversationId'],
             round_id=conv.stable_id('seed', 'round'))
    return doc_id, note_docs, conv


def body(engine, note_docs, doc_id):
    with Session(engine) as session:
        return note_docs.plate_value(note_docs.get_note_doc(session, doc_id))


def answers(value, task_id='t1'):
    text = json.dumps(value, ensure_ascii=False)
    return text.count(f'"aiTaskId": "{task_id}"')


def test_real_double_flush_and_racing_supervisor_write_one_answer(engine, doc):
    doc_id, note_docs, _ = doc
    from backend.core.task_pool.submissions import write_answer
    nested = []

    def racing(session, task, summary, details, *, stage=None):
        if not nested:  # a second supervisor completes the whole flush first
            nested.append(flush_answers(1, db_engine=engine, now=NOW))
        return write_answer(session, task, summary, details, stage=stage)
    counts = flush_answers(1, db_engine=engine, now=NOW, write_answer=racing)
    assert nested[0]['written'] == 1 and counts['written'] == 0
    assert flush_answers(1, db_engine=engine, now=NOW) == dict.fromkeys(counts, 0)
    value = body(engine, note_docs, doc_id)
    assert answers(value) == 1 and '结论' in json.dumps(value, ensure_ascii=False)
    row, events = read(engine)
    assert row.answer_state == 'written' and events.count('answer_written') == 1
    assert_output_kept(row)


def test_real_concurrent_edit_is_preserved_through_provider_cas(engine, doc, monkeypatch):
    doc_id, note_docs, _ = doc
    original, edited = note_docs.apply_note_doc_update, []

    def edit_first(session, note, update, user, **kw):
        if not edited:
            edited.append(True)
            with Session(engine) as other:
                current = note_docs.get_note_doc(other, doc_id)
                value = note_docs.plate_value(current) + [{'type': 'p', 'children': [{'text': '并发编辑'}]}]
                original(other, current, note_docs.NoteDocUpdateRequest(
                    base_version=current.version, expected_fields={'content': current.content},
                    content=note_docs.plate_envelope(value)), other.get(User, 1))
        return original(session, note, update, user, **kw)
    monkeypatch.setattr(note_docs, 'apply_note_doc_update', edit_first)
    assert flush_answers(1, db_engine=engine, now=NOW)['written'] == 1
    text = json.dumps(body(engine, note_docs, doc_id), ensure_ascii=False)
    assert '并发编辑' in text and answers(body(engine, note_docs, doc_id)) == 1


def test_real_existing_answer_commits_duplicate_receipt(engine, doc):
    doc_id, note_docs, conv = doc
    with Session(engine) as session:
        note = note_docs.get_note_doc(session, doc_id)
        value = note_docs.plate_value(note)
        value[1] = conv.append_answer(value[1], conv.stable_id('seed', 'round'), 't1', 'claude',
                                      [{'type': 'p', 'children': [{'text': '已有'}]}])
        note_docs.apply_note_doc_update(session, note, note_docs.NoteDocUpdateRequest(
            base_version=note.version, content=note_docs.plate_envelope(value)), session.get(User, 1))
    before = body(engine, note_docs, doc_id)
    assert flush_answers(1, db_engine=engine, now=NOW)['duplicate'] == 1
    row, events = read(engine)
    assert row.answer_state == 'written' and events == ['answer_written'] and body(engine, note_docs, doc_id) == before


def test_real_missing_document_is_unavailable_and_output_kept(engine, doc):
    with Session(engine) as session:
        row = session.get(TaskPoolItem, 't1')
        row.document_id = '987654321'
        session.add(row)
        session.commit()
    assert flush_answers(1, db_engine=engine, now=NOW)['unavailable'] == 1
    row, events = read(engine)
    assert row.answer_state == 'unavailable' and row.wait_reason == 'answer_unavailable:document_missing'
    assert events == ['answer_unavailable']
    assert_output_kept(row)
