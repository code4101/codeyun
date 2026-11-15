"""Task-pool SQL store: immutable submissions, dedup key, CAS transitions, locks.

File SQLite with only the task-pool tables (the stage-hook test builds the full
schema because it writes a document body too).
"""
import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, create_engine, func, select

from backend.core.task_pool import store
from backend.core.task_pool.resources import canonical_claim
from backend.models import TaskPlannerSetting, TaskPoolEvent, TaskPoolItem, TaskPoolLock

TABLES = [model.__table__ for model in (TaskPoolItem, TaskPoolEvent, TaskPoolLock, TaskPlannerSetting)]
WS = '/repo'


def make_engine(path, tables=TABLES):
    engine = create_engine(f"sqlite:///{path.as_posix()}", connect_args={"check_same_thread": False, "timeout": 30})
    SQLModel.metadata.create_all(engine, tables=tables)
    return engine


@pytest.fixture
def engine(tmp_path):
    engine = make_engine(tmp_path / 'pool.db')
    yield engine
    engine.dispose()


def submit(session, key='k1', request=None, owner_id=1):
    return store.stage_submission(session, owner_id=owner_id, submission_key=key, executor='claude', title='t',
                                  request=request if request is not None else {'text': 'hello', 'blocks': [1]},
                                  workspace=WS, document_id='doc', round_id='r1')


def count(engine, model):
    with Session(engine) as session:
        return session.exec(select(func.count()).select_from(model)).one()


def test_submission_snapshot_is_immutable_and_hashed(engine):
    request = {'text': 'hello', 'blocks': [{'id': 1}]}
    with Session(engine) as session:
        task = submit(session, request=request)
        request['text'] = 'mutated after staging'
        request['blocks'].append({'id': 2})
        session.commit()
        task_id = task.id
    with Session(engine) as session:
        task = session.get(TaskPoolItem, task_id)
        assert task.input_json == {'text': 'hello', 'blocks': [{'id': 1}]}
        assert task.input_hash == store.digest(task.input_json)
        assert (task.executor, task.state, task.root_id, task.version) == ('cc', 'planning', task_id, 1)
        store.transition(session, task, state='ready', plan_json={'instructions': 'x'})
        session.commit()
    with Session(engine) as session:
        assert session.get(TaskPoolItem, task_id).input_json == {'text': 'hello', 'blocks': [{'id': 1}]}
    assert count(engine, TaskPoolEvent) == 1


def test_double_submit_rolls_back_second_task_and_event(engine):
    with Session(engine) as first, Session(engine) as second:
        submit(first)
        submit(second)  # Both staged before either commits.
        first.commit()
        with pytest.raises(IntegrityError):
            second.commit()
        second.rollback()
    assert count(engine, TaskPoolItem) == 1 and count(engine, TaskPoolEvent) == 1
    with Session(engine) as session:
        submit(session, key='k1', owner_id=2)  # Key is per owner.
        session.commit()
        assert store.find_submission(session, 1, 'k1').owner_id == 1
    assert count(engine, TaskPoolItem) == 2


def test_rollback_discards_staged_task_and_event(engine):
    with Session(engine) as session:
        submit(session)
        session.flush()
        session.rollback()
    assert count(engine, TaskPoolItem) == 0 and count(engine, TaskPoolEvent) == 0


def test_executor_validated():
    with pytest.raises(ValueError):
        store.normalize_executor('gpt')
    assert store.normalize_executor(' CX ') == 'codex'


def test_cas_transition_bumps_version_and_rejects_stale_reader(engine):
    with Session(engine) as session:
        task_id = submit(session).id
        session.commit()
    with Session(engine) as a, Session(engine) as b:
        task_a, task_b = a.get(TaskPoolItem, task_id), b.get(TaskPoolItem, task_id)
        store.transition(a, task_a, state='ready', event='planned', from_states=['planning'])
        a.commit()
        assert task_a.version == 2
        store.add_event(b, 1, task_id, 'should_vanish')
        with pytest.raises(store.StaleTask):
            store.transition(b, task_b, state='cancelled', event='cancelled')
        b.rollback()
    with Session(engine) as session:
        task = session.get(TaskPoolItem, task_id)
        assert (task.state, task.version) == ('ready', 2)
        kinds = [event.kind for event in session.exec(select(TaskPoolEvent).order_by(TaskPoolEvent.id))]
        assert kinds == ['submitted', 'planned']


def test_cas_from_states_guard_and_unknown_state(engine):
    with Session(engine) as session:
        task = submit(session)
        session.commit()
        with pytest.raises(store.StaleTask):
            store.transition(session, task, state='running', from_states=['ready'])
        session.rollback()
        task = session.get(TaskPoolItem, task.id)
        assert (task.state, task.version) == ('planning', 1)
        with pytest.raises(ValueError):
            store.transition(session, task, state='bogus')


def test_failed_transaction_rolls_back_transition_and_its_event(engine):
    with Session(engine) as session:
        task_id = submit(session).id
        session.commit()
    with Session(engine) as session:
        task = session.get(TaskPoolItem, task_id)
        store.transition(session, task, state='ready', event='planned')
        session.rollback()
    with Session(engine) as session:
        task = session.get(TaskPoolItem, task_id)
        assert (task.state, task.version) == ('planning', 1)
        assert len(store.pending_events(session)) == 1


def test_subtask_queries_and_events(engine):
    with Session(engine) as session:
        parent = submit(session)
        session.flush()
        child = store.stage_subtask(session, parent, title='c', instructions='i', acceptance='a',
                                    depends_on=[], resources=[], plan_revision=1)
        session.commit()
        assert child.root_id == parent.id and child.state == 'waiting'
        assert [t.id for t in store.children(session, parent)] == [child.id]
        assert len(store.list_tasks(session, 1, root_id=parent.id)) == 2
        assert store.open_owners(session) == [1]
        events = store.pending_events(session)
        store.mark_processed(session, events)
        session.commit()
        assert not store.has_pending_events(session)


def test_locks_all_or_none_and_release(engine):
    write_src = canonical_claim('dir:src', WS)
    read_a = canonical_claim({'key': 'file:src/a.py', 'mode': 'read'}, WS)
    other = canonical_claim('file:docs/x.md', WS)
    with Session(engine) as session:
        one, two, three = submit(session, 'a'), submit(session, 'b'), submit(session, 'c')
        session.flush()
        assert store.try_acquire(session, one, [write_src], 1) is None
        session.commit()
        conflict = store.try_acquire(session, two, [other, read_a], 1)
        assert conflict[0] == one.id
        assert store.task_locks(session, two.id) == []  # Nothing partial.
        assert store.try_acquire(session, three, [{**read_a, 'key': other['key']}], 1) is None
        assert store.try_acquire(session, one, [write_src], 2) is None  # Re-acquire is idempotent.
        session.commit()
        assert len(store.task_locks(session, one.id)) == 1
        store.release(session, one.id)
        session.commit()
        assert store.try_acquire(session, two, [read_a], 1) is None


def test_stage_hook_failure_rolls_back_document_body(tmp_path):
    from backend.core.notes.documents import NoteDocUpdateRequest, apply_note_doc_update
    from backend.models import NoteNode, User

    engine = make_engine(tmp_path / 'docs.db', tables=None)
    with Session(engine) as session:
        session.add(User(id=1, username='owner', hashed_password='x', is_active=True))
        session.add(NoteNode(id='doc-1', numeric_id=1, user_id=1, title='T', content='<p>base</p>', version=1))
        submit(session, key='dup')
        session.commit()

    def stage(key):
        return lambda session: submit(session, key=key)

    with Session(engine) as session:
        with pytest.raises(IntegrityError):
            apply_note_doc_update(session, session.get(NoteNode, 'doc-1'),
                                  NoteDocUpdateRequest(base_version=1, content='<p>first</p>'),
                                  session.get(User, 1), stage=stage('dup'))
    with Session(engine) as session:
        note = session.get(NoteNode, 'doc-1')
        assert (note.content, note.version) == ('<p>base</p>', 1)
        assert count(engine, TaskPoolItem) == 1 and count(engine, TaskPoolEvent) == 1
        apply_note_doc_update(session, note, NoteDocUpdateRequest(base_version=1, content='<p>second</p>'),
                              session.get(User, 1), stage=stage('fresh'))
    with Session(engine) as session:
        assert session.get(NoteNode, 'doc-1').version == 2
        assert store.find_submission(session, 1, 'fresh') is not None
    engine.dispose()
