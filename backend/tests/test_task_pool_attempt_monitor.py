from types import SimpleNamespace

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.core.task_pool import store
from backend.core.task_pool.attempt_monitor import reconcile_attempts
from backend.models import TaskPoolItem, TaskPoolLock, User

NOW = 10_000.0
WORKER = {'pid': 101, 'created': 1.0}
CHILD = {'pid': 202, 'created': 2.0}
JOB_WORKER = SimpleNamespace(status='running', worker_pid=101, worker_started_at=1.0)


@pytest.fixture
def env(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'pool.db'}", connect_args={'check_same_thread': False})
    SQLModel.metadata.create_all(engine, tables=[User.__table__, *(m.__table__ for m in store.TABLES)])
    with Session(engine) as session:
        session.add(User(id=1, username='admin', hashed_password='x', is_superuser=True))
        session.commit()
    yield engine, tmp_path / 'locks'
    engine.dispose()


def add(env, state='running', session=None, *, started=True, locks=True, **fields):
    data = {'attempt': 1, 'nonce': 'n1', 'mode': 'fresh', 'jobId': 'job-1', 'sessionId': 's1',
            'sessionConfirmed': True, 'worker': WORKER, 'child': {}, 'lastChild': CHILD, 'phase': 'executing',
            **({'workerStartedAt': NOW - 50} if started else {}), **(session or {})}
    with Session(env[0]) as s:
        s.add(TaskPoolItem(id='t1', owner_id=1, root_id='t1', state=state, attempt_count=1, session_json=data,
                           attempts_json=[{'n': 1, 'mode': 'fresh', 'startedAt': NOW - 60, 'error': '', 'outcome': ''}],
                           **fields))
        if locks:
            s.add(TaskPoolLock(resource_key='repo:/w', task_id='t1', mode='write', attempt=1))
        s.commit()


def read(env):
    with Session(env[0]) as s:
        row = s.get(TaskPoolItem, 't1')
        s.expunge(row)
        return row, len(store.task_locks(s, 't1'))


def patch(env, **values):
    with Session(env[0]) as s:
        row = s.get(TaskPoolItem, 't1')
        for key, value in values.items():
            setattr(row, key, value)
        s.add(row)
        s.commit()


def run(env, *, now=NOW, alive=(), job=None, **kw):
    live = [dict(i) for i in alive]
    kw.setdefault('stop_actors', lambda ids: pytest.fail('unexpected stop'))
    kw.setdefault('cancel_job', lambda job_id, engine: pytest.fail('unexpected cancel'))
    return reconcile_attempts(1, db_engine=env[0], lock_root=env[1], now=now, is_alive=lambda i: i in live,
                              get_job=kw.pop('get_job', lambda job_id: job), **kw)


def test_abrupt_stop_becomes_interrupted_then_manual_attention_releases(env):
    add(env)
    counts = run(env, job=SimpleNamespace(status='interrupted', worker_pid=101, worker_started_at=1.0))
    row, locks = read(env)
    assert counts['interrupted'] == 1 and row.state == 'retry_wait' and row.error == 'interrupted'
    assert row.retry_at == NOW + 15 and row.attempts_json[-1]['outcome'] == 'interrupted' and locks == 1
    assert row.attempt_count == 1 and row.session_json['stopConfirmedAt'] == NOW
    assert run(env, now=NOW + 5)['attention'] == 0  # before retry_at
    counts = run(env, now=NOW + 20)
    row, locks = read(env)
    assert counts['attention'] == 1 and row.state == 'needs_attention' and row.attention_reason == 'manual_recovery'
    assert locks == 0


def test_live_worker_or_job_is_untouched_without_version_churn(env):
    add(env)
    version = read(env)[0].version
    assert run(env, alive=[CHILD], job=JOB_WORKER)['live'] == 1
    assert run(env, alive=[WORKER], job=JOB_WORKER)['live'] == 1
    row, locks = read(env)
    assert (row.state, row.version, locks) == ('running', version, 1)


@pytest.mark.parametrize('stops', [True, False])
def test_deadline_cancels_job_stops_exact_actors_outside_and_rechecks(env, stops):
    add(env, deadline_at=NOW - 1)
    live, stopped, cancelled = [dict(CHILD)], [], []

    def stop(ids):
        stopped.extend(ids)
        if stops:
            live.clear()
    counts = reconcile_attempts(1, db_engine=env[0], lock_root=env[1], now=NOW, is_alive=lambda i: i in live,
                                get_job=lambda j: SimpleNamespace(status='running', worker_pid=101,
                                                                  worker_started_at=1.0),
                                stop_actors=stop, cancel_job=lambda j, e: cancelled.append(j))
    row, locks = read(env)
    assert stopped == [CHILD] and cancelled == ['job-1'] and counts['deadline'] == 1
    assert row.state == 'needs_attention' and row.attention_reason == 'deadline'
    assert row.attempts_json[-1]['outcome'] == 'deadline' and locks == (0 if stops else 1)


def test_local_reversible_resumes_then_hands_off_then_exhausts(env):
    add(env, 'retry_wait', plan_json={'recoveryPolicy': 'local_reversible'}, resume_limit=1, handoff_limit=1,
        retry_at=NOW - 1, error='native_error')
    for counter, expected in ((None, 'resume'), ('resume_count', 'handoff'), ('handoff_count', None)):
        if counter:
            patch(env, state='retry_wait', retry_at=NOW - 1, **{counter: 1})
        run(env)
        row, locks = read(env)
        if expected:
            assert row.state == 'ready' and row.session_json['nextMode'] == expected and row.retry_at is None
            assert row.error == '' and row.attempt_count == 1 and locks == 0
        else:
            assert row.state == 'needs_attention' and row.attention_reason == 'recovery_exhausted'


def test_launching_without_child_is_attention_keeping_locks_forever(env):
    add(env, session={'phase': 'launching', 'lastChild': {}})
    assert run(env, job=SimpleNamespace(status='failed', worker_pid=101, worker_started_at=1.0))['launchUnknown'] == 1
    row, locks = read(env)
    assert row.state == 'needs_attention' and locks == 1
    assert run(env, now=NOW + 999)['released'] == 0 and read(env)[1] == 1


def test_unstarted_claim_gets_grace_then_fenced_retry_without_spawn(env):
    add(env, started=False, session={'worker': {}, 'lastChild': {}})
    queued = SimpleNamespace(status='queued', worker_pid=None, worker_started_at=None)
    assert run(env, now=NOW - 30, job=queued)['grace'] == 1 and read(env)[0].state == 'running'
    counts = run(env, job=queued)
    row, locks = read(env)
    assert counts['notStarted'] == 1 and row.state == 'retry_wait' and row.attempts_json[-1]['outcome'] == 'not_started'


@pytest.mark.parametrize('race', ['version', 'cancel'])
def test_stale_snapshot_or_cancel_race_is_not_overwritten(env, race):
    add(env)

    def get_job(job_id):  # owner action lands between the snapshot and the guarded write
        if race == 'version':
            patch(env, version=99)
        else:
            row = read(env)[0]
            patch(env, session_json={**row.session_json, 'cancelRequestedAt': NOW})
        return SimpleNamespace(status='interrupted', worker_pid=101, worker_started_at=1.0)
    counts = run(env, get_job=get_job)
    row, _ = read(env)
    assert counts['stale'] == 1 and row.state == 'running' and row.error == ''


def test_verifying_and_terminal_locks_released_only_after_proven_stop(env):
    add(env, 'verifying', outputs_json={'report': {'status': 'completed'}, 'accepted': False})
    version = read(env)[0].version
    assert run(env, alive=[WORKER])['released'] == 0 and read(env)[1] == 1
    assert run(env)['released'] == 1
    row, locks = read(env)
    assert locks == 0 and row.version == version and row.outputs_json['accepted'] is False
    with Session(env[0]) as s:
        s.add(TaskPoolLock(resource_key='repo:/w', task_id='t1', mode='write', attempt=1))
        s.commit()
    patch(env, state='completed')  # owner now has no open task at all
    assert run(env)['released'] == 1 and read(env)[1] == 0


@pytest.mark.parametrize('session', [{'phase': 'launching', 'lastChild': {}},
                                     {'worker': {'pid': 101, 'created': None}, 'lastChild': {}}])
def test_retry_wait_with_unprovable_stop_becomes_attention_keeping_locks(env, session):
    add(env, 'retry_wait', session=session, plan_json={'recoveryPolicy': 'local_reversible'}, retry_at=NOW - 1)
    counts = run(env)
    row, locks = read(env)
    assert counts['launchUnknown'] == 1 and row.state == 'needs_attention' and locks == 1
    assert row.attempt_count == 1 and 'nextMode' not in row.session_json


def test_cancelled_attention_locks_clean_up_once_actors_exit(env):
    add(env, 'needs_attention', session={'cancelRequestedAt': NOW - 100}, attention_reason='cancel_unproven')
    version = read(env)[0].version
    assert run(env, alive=[CHILD])['released'] == 0 and read(env)[1] == 1
    counts = run(env)
    row, locks = read(env)
    assert counts['released'] == 1 and locks == 0 and row.state == 'needs_attention' and row.version == version


# ---------------------------------------------------------------- whole-task deadline bound

def add_root(env, state, **fields):
    with Session(env[0]) as s:
        s.add(TaskPoolItem(id='t1', owner_id=1, root_id='t1', state=state, attempt_count=0, input_json={'text': 'q'},
                           session_json={}, attempts_json=[], **fields))
        s.commit()


@pytest.mark.parametrize('state', ['planning', 'waiting', 'ready'])
def test_queued_phases_expire_at_deadline_without_kill_or_fake_history(env, state):
    add_root(env, state, deadline_at=NOW + 1, wait_reason='等待依赖')
    assert run(env)['examined'] == 0 and read(env)[0].state == state  # not yet due: not even selected
    assert run(env, now=NOW + 2)['deadline'] == 1  # default stop/cancel fail the test if called
    row, _ = read(env)
    assert row.state == 'needs_attention' and row.attention_reason == 'deadline' and row.attempts_json == []
    assert row.deadline_at == NOW + 1 and row.input_json == {'text': 'q'} and row.wait_reason == ''


def test_retry_wait_with_unknown_owner_expires_keeping_locks(env):
    add(env, 'retry_wait', session={'phase': 'launching', 'lastChild': {}}, deadline_at=NOW - 1, retry_at=NOW + 900)
    counts = run(env)
    row, locks = read(env)
    assert counts['deadline'] == 1 and row.state == 'needs_attention' and row.attention_reason == 'deadline'
    assert locks == 1 and row.attempt_count == 1 and 'nextMode' not in row.session_json


@pytest.mark.parametrize('dies', [True, False])
def test_verifying_survivor_is_stopped_outside_guard_and_report_kept(env, dies):
    from filelock import Timeout
    from backend.core.task_pool.scheduling import scheduler_guard
    report = {'report': {'status': 'completed'}, 'summary': 's', 'accepted': False}
    add(env, 'verifying', outputs_json=report, deadline_at=NOW - 1)
    patch(env, attempts_json=[{'n': 1, 'mode': 'fresh', 'startedAt': 1.0, 'endedAt': 2.0, 'outcome': 'reported'}])
    live, stopped = [dict(CHILD)], []

    def stop(ids):
        try:
            with scheduler_guard(env[0], lock_root=env[1], timeout=0.5):
                stopped.extend(ids)
        except Timeout:
            pytest.fail('stopper ran while the scheduler guard was held')
        if dies:
            live.clear()
    counts = reconcile_attempts(1, db_engine=env[0], lock_root=env[1], now=NOW, is_alive=lambda i: i in live,
                                get_job=lambda j: SimpleNamespace(status='succeeded', worker_pid=101,
                                                                  worker_started_at=1.0),
                                stop_actors=stop, cancel_job=lambda j, e: pytest.fail('terminal job cancelled'))
    row, locks = read(env)
    assert stopped == [CHILD] and counts['deadline'] == 1 and row.state == 'needs_attention'
    assert row.outputs_json == report and row.attempts_json[-1]['outcome'] == 'reported'
    assert locks == (0 if dies else 1)
    if not dies:
        live.clear()
        assert run(env, now=NOW + 60)['released'] == 1 and read(env)[1] == 0


def test_completed_with_pending_writeback_never_expires(env):
    add(env, 'completed', locks=False, deadline_at=NOW - 1000, answer_state='pending',
        outputs_json={'accepted': True, 'summary': 's'})
    version = read(env)[0].version
    assert run(env)['deadline'] == 0
    row, _ = read(env)
    assert (row.state, row.version, row.answer_state) == ('completed', version, 'pending')
