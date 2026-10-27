import os

import psutil
import pytest
from sqlalchemy import create_engine
from sqlmodel import Session

from backend.core.task_pool import store, supervisor
from backend.core.task_pool.scheduling import DEFAULT_TASK_SECONDS, claim_next, scheduler_guard
from backend.models import TaskPoolItem, TaskPoolLock, User

ME = {'pid': os.getpid(), 'created': psutil.Process().create_time()}
ACCEPTED = {'accepted': True, 'summary': 'ok'}


@pytest.fixture
def env(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'pool.db'}")
    store.ensure_schema(engine)
    User.__table__.create(engine)
    with Session(engine) as s:
        s.add(User(id=1, username='owner', hashed_password='x', is_superuser=True))
        s.add(User(id=2, username='plain', hashed_password='x'))
        s.commit()
    return engine, {'db_engine': engine, 'lock_root': tmp_path / 'locks'}


def _add(engine, id, state, lock=False, **kw):
    kw.setdefault('kind', 'subtask')
    with Session(engine) as s:
        s.add(TaskPoolItem(id=id, owner_id=kw.pop('owner_id', 1), state=state, root_id=kw.pop('root_id', id),
                           workspace='C:/ws', **kw))
        if lock:
            s.add(TaskPoolLock(resource_key=f'file:c:/ws:{id}', task_id=id, attempt=1))
        s.commit()


def _row(engine, id):
    with Session(engine) as s:
        return store.require(s, id)


def _locks(engine, id):
    with Session(engine) as s:
        return len(store.task_locks(s, id))


def test_owner_version_and_accepted_gates(env):
    engine, kw = env
    _add(engine, 't', 'failed')
    _add(engine, 'done', 'completed', outputs_json=ACCEPTED)
    with pytest.raises(KeyError):
        supervisor.retry_task('t', 3, **kw)
    _add(engine, 'plain', 'failed', owner_id=2)
    with pytest.raises(ValueError):
        supervisor.retry_task('plain', 2, **kw)  # Owner is not a superuser.
    with pytest.raises(store.StaleTask):
        supervisor.retry_task('t', 1, 99, **kw)
    for control in (supervisor.cancel_task, supervisor.retry_task, supervisor.replan_task):
        with pytest.raises(ValueError):
            control('done', 1, **kw)
    assert _row(engine, 't').version == 1 and _row(engine, 'done').state == 'completed'


def test_cancel_releases_locks_only_after_stop_proof_and_outside_guard(env):
    engine, kw = env
    session_json = {'attempt': 1, 'nonce': 'n', 'worker': {'pid': 4242, 'created': 7.0}, 'jobId': 'job-1'}
    _add(engine, 'run', 'running', lock=True, attempt_count=1, session_json=session_json)
    alive, seen = {'run': True}, []

    def stop(identities):  # The guard must be free while stopping (no callback deadlock).
        with scheduler_guard(engine, lock_root=kw['lock_root'], timeout=0.5):
            seen.append(identities)

    calls = dict(stop=stop, cancel_job=lambda job, _: seen.append(job), is_alive=lambda i: alive['run'], **kw)
    row = supervisor.cancel_task('run', 1, 1, **calls)
    assert (row.state, _locks(engine, 'run')) == ('needs_attention', 1)  # Still alive: locks kept.
    assert seen == ['job-1', [{'pid': 4242, 'created': 7.0}]]
    alive['run'] = False
    _add(engine, 'run2', 'running', lock=True, attempt_count=1, session_json=session_json)
    row = supervisor.cancel_task('run2', 1, **calls)
    assert (row.state, _locks(engine, 'run2')) == ('cancelled', 0) and row.session_json['stopConfirmedAt']
    _add(engine, 'claimed', 'running', lock=True, attempt_count=1, session_json={'attempt': 1, 'nonce': 'n'})
    row = supervisor.cancel_task('claimed', 1, **calls)  # Unstarted claim: safe to cancel at once.
    assert (row.state, _locks(engine, 'claimed'), row.attempt_count) == ('cancelled', 0, 1)


def test_cancel_unknown_identity_and_reused_pid_with_real_checks(env):
    engine, kw = env
    _add(engine, 'unknown', 'running', lock=True, attempt_count=1, session_json={'worker': {'pid': 999999}})
    stopped = []
    row = supervisor.cancel_task('unknown', 1, stop=stopped.extend, **kw)
    assert (row.state, _locks(engine, 'unknown'), stopped) == ('needs_attention', 1, [])
    assert '归属未知' in row.attention_reason
    reused = {'pid': ME['pid'], 'created': ME['created'] - 3600}  # Our PID, a different process.
    _add(engine, 'reused', 'running', lock=True, attempt_count=1, session_json={'worker': reused})
    row = supervisor.cancel_task('reused', 1, **kw)  # Real stop + process_alive: never kills us.
    assert (row.state, _locks(engine, 'reused')) == ('cancelled', 0) and psutil.pid_exists(ME['pid'])
    _add(engine, 'self', 'running', lock=True, attempt_count=1, session_json={'worker': ME})
    row = supervisor.cancel_task('self', 1, **kw)  # Exact self identity: refused, stays visible.
    assert (row.state, _locks(engine, 'self')) == ('needs_attention', 1)


def test_cancel_parent_stops_descendants_and_keeps_receipts(env):
    engine, kw = env
    _add(engine, 'p', 'waiting', kind='submission', plan_json={'action': 'split', 'subtaskIds': ['a', 'b', 'c']})
    _add(engine, 'a', 'completed', parent_id='p', root_id='p', outputs_json=ACCEPTED)
    _add(engine, 'b', 'running', lock=True, parent_id='p', root_id='p', attempt_count=1,
         session_json={'worker': {'pid': 1, 'created': 1.0}})
    _add(engine, 'c', 'ready', parent_id='p', root_id='p')
    stopped = []
    row = supervisor.cancel_task('p', 1, stop=stopped.extend, is_alive=lambda i: False, **kw)
    assert row.state == 'cancelled' and stopped == [{'pid': 1, 'created': 1.0}]
    assert [_row(engine, i).state for i in 'abc'] == ['completed', 'cancelled', 'cancelled']
    assert _row(engine, 'a').outputs_json == ACCEPTED and _locks(engine, 'b') == 0


def test_retry_failed_resumes_same_session_and_counts_at_claim(env):
    engine, kw = env
    session_json = {'attempt': 1, 'nonce': 'n', 'sessionId': 's1', 'sessionConfirmed': True,
                    'worker': {'pid': 5, 'created': 5.0}, 'lastChild': {'pid': 6, 'created': 6.0}}
    _add(engine, 't', 'failed', lock=True, attempt_count=1, session_json=session_json, error='boom', deadline_at=1.0,
         plan_json={'action': 'execute'}, attempts_json=[{'n': 1, 'mode': 'fresh', 'error': 'boom'}],
         input_json={'text': 'original'})
    with pytest.raises(RuntimeError):
        supervisor.retry_task('t', 1, **kw, is_alive=lambda i: i['pid'] == 6)  # lastChild still alive.
    row = supervisor.retry_task('t', 1, **kw, is_alive=lambda i: False, now=100.0)
    assert (row.state, row.error, row.session_json['nextMode'], row.resume_count) == ('ready', '', 'resume', 0)
    assert row.deadline_at == 100.0 + DEFAULT_TASK_SECONDS and _locks(engine, 't') == 0
    claim = claim_next(engine, 1, now=101.0, is_alive=lambda i: False, lock_root=kw['lock_root'])
    row = _row(engine, 't')
    assert (claim['mode'], claim['attempt'], row.session_json['sessionId'], row.resume_count) == ('resume', 2, 's1', 1)
    assert len(row.attempts_json) == 2 and row.input_json == {'text': 'original'}


def test_replan_refuses_live_children_and_keeps_history(env):
    engine, kw = env
    plan = {'action': 'split', 'revision': 1, 'subtaskIds': ['a', 'b', 'c']}
    _add(engine, 'p', 'needs_attention', kind='submission', plan_json=plan, input_json={'text': 'original'})
    _add(engine, 'a', 'completed', parent_id='p', root_id='p', outputs_json=ACCEPTED)
    _add(engine, 'b', 'running', parent_id='p', root_id='p', attempt_count=1,
         session_json={'worker': {'pid': 1, 'created': 1.0}})
    _add(engine, 'c', 'waiting', parent_id='p', root_id='p')
    with pytest.raises(RuntimeError):
        supervisor.replan_task('p', 1, **kw, is_alive=lambda i: False)
    assert _row(engine, 'c').state == 'waiting'
    with Session(engine) as s:
        store.transition(s, store.require(s, 'b'), state='failed')
        s.commit()
    row = supervisor.replan_task('p', 1, **kw, is_alive=lambda i: False)
    assert row.state == 'planning' and row.input_json == {'text': 'original'}
    assert row.plan_json['previousPlans'] == [plan] and 'subtaskIds' not in row.plan_json
    assert [_row(engine, i).state for i in 'abc'] == ['completed', 'failed', 'cancelled']


DEAD = {'is_alive': lambda i: False}


def test_started_worker_without_actor_proof_is_refused_and_keeps_locks(env):
    engine, kw = env
    _add(engine, 'lost', 'running', lock=True, attempt_count=1, session_json={'nonce': 'n', 'workerStartedAt': 5.0})
    row = supervisor.cancel_task('lost', 1, stop=lambda ids: None, **DEAD, **kw)
    assert (row.state, _locks(engine, 'lost')) == ('needs_attention', 1) and '归属未知' in row.attention_reason
    for control in (supervisor.retry_task, supervisor.replan_task):
        with pytest.raises(RuntimeError):
            control('lost', 1, **DEAD, **kw)
    launching = {'nonce': 'n', 'workerStartedAt': 5.0, 'phase': 'launching', 'worker': {'pid': 5, 'created': 5.0}}
    _add(engine, 'launch', 'failed', lock=True, attempt_count=1, session_json=launching)
    with pytest.raises(RuntimeError):  # Worker dead, but an unregistered child may exist.
        supervisor.retry_task('launch', 1, **DEAD, **kw)
    assert (_row(engine, 'launch').state, _locks(engine, 'launch')) == ('failed', 1)


def test_retry_never_resumes_mismatched_session(env):
    engine, kw = env
    stopped = {'nonce': 'n', 'sessionId': 's1', 'sessionConfirmed': True, 'stopConfirmedAt': 9.0}
    _add(engine, 'err', 'failed', attempt_count=1, session_json=stopped, plan_json={'action': 'execute'},
         attempts_json=[{'n': 1, 'error': 'session_identity_mismatch'}])
    _add(engine, 'obs', 'failed', attempt_count=1, session_json={**stopped, 'observedSessionId': 's2'},
         plan_json={'action': 'execute'})
    _add(engine, 'ok', 'failed', attempt_count=1, session_json=stopped, plan_json={'action': 'execute'})
    modes = [supervisor.retry_task(i, 1, **DEAD, **kw).session_json['nextMode'] for i in ('err', 'obs', 'ok')]
    assert modes == ['handoff', 'handoff', 'resume']


def test_retry_split_parent_returns_to_planner_and_keeps_history(env):
    engine, kw = env
    plan = {'action': 'split', 'revision': 2, 'subtaskIds': ['a', 'b', 'c']}
    _add(engine, 'p', 'needs_attention', kind='submission', plan_json=plan, input_json={'text': 'original'},
         attempt_count=1, handoff_count=1, attempts_json=[{'n': 1}], session_json={'stopConfirmedAt': 1.0})
    _add(engine, 'a', 'completed', parent_id='p', root_id='p', outputs_json=ACCEPTED)
    _add(engine, 'b', 'running', parent_id='p', root_id='p', attempt_count=1,
         session_json={'worker': {'pid': 1, 'created': 1.0}})
    _add(engine, 'c', 'ready', parent_id='p', root_id='p')
    with pytest.raises(RuntimeError):
        supervisor.retry_task('p', 1, **DEAD, **kw)  # Live child: refused, nothing retired.
    assert _row(engine, 'c').state == 'ready'
    with Session(engine) as s:
        store.transition(s, store.require(s, 'b'), state='failed')
        s.commit()
    row = supervisor.retry_task('p', 1, **DEAD, **kw)
    assert row.state == 'planning' and row.plan_json == {'revision': 2, 'previousPlans': [plan]}
    assert (row.input_json, row.attempts_json, row.attempt_count, row.handoff_count) == ({'text': 'original'}, [{'n': 1}], 1, 1)
    assert [_row(engine, i).state for i in 'abc'] == ['completed', 'failed', 'cancelled']
    assert _row(engine, 'a').outputs_json == ACCEPTED
