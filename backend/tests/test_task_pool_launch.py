"""Durable planner/attempt LocalJob launch: fenced intent -> create -> attach -> launch outside locks."""
import threading
import time
from pathlib import Path

import pytest
from filelock import FileLock, Timeout
from sqlalchemy import create_engine as sa_engine
from sqlmodel import Session, SQLModel, create_engine

from backend.core.task_pool import launch, scheduling, store
from backend.models import TaskPoolEvent, TaskPoolItem, User

NOW = 1_000_000.0


@pytest.fixture
def env(tmp_path):
    url = f"sqlite:///{(tmp_path / 'pool.db').as_posix()}"
    engine = create_engine(url, connect_args={'check_same_thread': False, 'timeout': 30})
    SQLModel.metadata.create_all(engine, tables=[User.__table__, *(m.__table__ for m in store.TABLES)])
    with Session(engine) as session:
        session.add(User(id=1, username='admin', hashed_password='x', is_active=True, is_superuser=True))
        session.add(User(id=2, username='plain', hashed_password='x', is_active=True))
        session.commit()
    yield {'engine': engine, 'url': url, 'locks': tmp_path / 'locks', 'artifacts': tmp_path / 'artifacts'}
    engine.dispose()


class Jobs:
    """Fake LocalJob API; ``launch`` checks it runs after attach, outside the guard and any write transaction."""

    def __init__(self, env, attached):
        self.env, self.attached = env, attached
        self.created, self.launched = [], []
        self.fail_create = self.fail_launch = None
        self.on_create = None

    def create(self, job_type, payload, owner_id):
        if self.fail_create:
            raise self.fail_create
        if self.on_create:
            self.on_create()
        job_id = f'job-{len(self.created) + 1}'
        self.created.append((job_type, payload, owner_id, job_id))
        return job_id

    def launch(self, job_id):
        guard = FileLock(str(scheduling.guard_path(self.env['engine'], self.env['locks'])), timeout=0)
        guard.acquire()  # Raises Timeout if a launcher still held the scheduler mutex.
        guard.release()
        probe = sa_engine(self.env['url'], connect_args={'timeout': 0.2})
        with probe.connect() as conn:  # Raises "database is locked" if a write transaction were open.
            conn.exec_driver_sql('BEGIN IMMEDIATE')
            conn.exec_driver_sql('ROLLBACK')
        probe.dispose()
        assert self.attached(job_id)
        if self.fail_launch:
            raise self.fail_launch
        self.launched.append(job_id)


def add_task(env, **fields):
    with Session(env['engine']) as session:
        task = TaskPoolItem(owner_id=1, kind='submission', title='t', workspace='/repo', created_at=NOW, **fields)
        task.root_id = task.root_id or task.id
        session.add(task)
        session.commit()
        return task.id


def row(env, task_id):
    with Session(env['engine']) as session:
        return session.get(TaskPoolItem, task_id)


def planner_run(env):
    with Session(env['engine']) as session:
        return store.get_settings_row(session, 1).planner_run or {}


def events(env, kind):
    with Session(env['engine']) as session:
        return [e for e in session.exec(TaskPoolEvent.__table__.select()) if e.kind == kind]


# ---------------------------------------------------------------- planner

def plan_jobs(env):
    return Jobs(env, lambda job_id: planner_run(env).get('jobId') == job_id and planner_run(env)['state'] == 'queued')


def plan(env, jobs, now=NOW, owner_id=1):
    return launch.start_plan(owner_id, db_engine=env['engine'], artifact_root=env['artifacts'], lock_root=env['locks'],
                             create_job=jobs.create, launch_job=jobs.launch, now=now,
                             watermark=lambda session, owner: 'wm-1')


def test_plan_persists_run_then_attaches_and_launches_once(env):
    target = add_task(env)
    kept = add_task(env, state='verifying', deadline_at=NOW + 5)
    add_task(env, state='planning', wait_reason='backoff:planner')
    jobs = plan_jobs(env)
    receipt = plan(env, jobs)
    run = planner_run(env)
    assert receipt == {'status': 'launched', 'runId': run['id'], 'jobId': 'job-1'} and jobs.launched == ['job-1']
    assert (run['state'], run['jobId'], run['watermark'], run['config']['backend']) == ('queued', 'job-1', 'wm-1', 'cc')
    assert run['targets'] == {target: 'planning', kept: 'verifying'}
    assert run['deadline'] == NOW + 960  # PlannerConfig.budget(): 900s + 60s grace
    # Deadline initialized once, before the versions were snapshotted.
    assert row(env, target).deadline_at == NOW + scheduling.DEFAULT_TASK_SECONDS and row(env, kept).deadline_at == NOW + 5
    assert run['versions'] == {target: row(env, target).version, kept: row(env, kept).version}
    [(job_type, payload, owner, _)] = jobs.created
    assert job_type == 'task-pool.plan' and owner == 1
    assert payload == {'ownerId': 1, 'planRunId': run['id'], 'snapshotPath': run['snapshotPath'],
                       'artifactDir': run['artifactDir'], 'config': run['config']}
    assert Path(run['artifactDir']) == (env['artifacts'] / '1' / 'plans' / run['id']).resolve()
    assert (env['artifacts'] / '1' / 'plans' / run['id'] / 'snapshot.json').is_file()
    assert plan(env, jobs) is None and len(jobs.created) == 1  # One active run per owner.


def test_plan_requires_superuser_and_targets(env):
    jobs = plan_jobs(env)
    assert plan(env, jobs) is None
    add_task(env, state='planning', wait_reason='backoff:x')
    add_task(env, state='planning', retry_at=NOW + 10)
    assert plan(env, jobs) is None
    add_task(env)
    with Session(env['engine']) as session:
        session.get(User, 1).is_superuser = False
        session.commit()
    assert plan(env, jobs) is None and jobs.created == [] and planner_run(env) == {}


def test_plan_create_failure_is_recoverable_backoff(env):
    add_task(env)
    jobs = plan_jobs(env)
    jobs.fail_create = RuntimeError('no spec')
    assert plan(env, jobs)['status'] == 'create_failed'
    run = planner_run(env)
    assert run['state'] == 'failed' and run['retryAt'] == NOW + launch.FAILURE_BACKOFF
    assert run['error'] == 'job_create_failed:RuntimeError'
    assert run['receipt'] == {'status': 'failed', 'runId': run['id'], 'applied': [], 'rejected': {}, 'ignored': [],
                              'created': {}, 'error': run['error']}
    jobs.fail_create = None
    assert plan(env, jobs, now=NOW + 1) is None
    receipt = plan(env, jobs, now=NOW + launch.FAILURE_BACKOFF + 1)
    assert receipt['status'] == 'launched' and receipt['runId'] != run['id']


def test_ambiguous_plan_launch_stays_active_and_never_starts_second_planner(env):
    add_task(env)
    jobs = plan_jobs(env)

    def spawned_then_failed(job_id):
        jobs.launched.append(job_id)  # A worker exists although launch reported an error.
        raise OSError('handle lost')

    jobs.launch = spawned_then_failed
    receipt = plan(env, jobs)
    run = planner_run(env)
    assert receipt == {'status': 'launch_failed', 'runId': run['id'], 'jobId': 'job-1'}
    assert run['state'] == 'queued' and run['jobId'] == 'job-1' and run['launchError'] == 'job_launch_failed:OSError'
    assert run['deadline'] == NOW + 960 and 'retryAt' not in run
    for later in (NOW + 61, NOW + 3600):
        assert plan(env, jobs, now=later) is None
    assert len(jobs.created) == 1 and jobs.launched == ['job-1']


def test_plan_changed_before_attach_is_never_launched(env):
    add_task(env)
    jobs = plan_jobs(env)

    def cancel_run():
        with Session(env['engine']) as session:
            setting = store.get_settings_row(session, 1)
            setting.planner_run = {**setting.planner_run, 'state': 'cancelled'}
            session.add(setting)
            session.commit()

    jobs.on_create = cancel_run
    receipt = plan(env, jobs)
    assert receipt['status'] == 'stale' and receipt['jobId'] == 'job-1' and jobs.launched == []
    assert planner_run(env)['jobId'] == ''


# ---------------------------------------------------------------- attempts

def claimed(env, resource='file:a.py'):
    task_id = add_task(env, state='ready', resources=[{'key': resource, 'mode': 'write'}])
    claim = scheduling.claim_next(env['engine'], 1, now=NOW, lock_root=env['locks'], is_alive=lambda identity: False)
    assert claim['taskId'] == task_id
    return claim


def attempt_jobs(env, task_id):
    return Jobs(env, lambda job_id: (row(env, task_id).session_json or {}).get('jobId') == job_id)


def attempt(env, claim, jobs, now=NOW):
    return launch.start_attempt_job(claim, 1, db_engine=env['engine'], lock_root=env['locks'],
                                    create_job=jobs.create, launch_job=jobs.launch, now=now)


def test_attempt_attaches_before_launch_and_never_relaunches(env):
    claim = claimed(env)
    jobs = attempt_jobs(env, claim['taskId'])
    assert attempt(env, claim, jobs) == {'status': 'launched', 'taskId': claim['taskId'], 'jobId': 'job-1'}
    [(job_type, payload, owner, _)] = jobs.created
    assert job_type == 'task-pool.attempt' and owner == 1
    assert payload == {'taskId': claim['taskId'], 'attempt': claim['attempt'], 'nonce': claim['nonce'], 'mode': 'fresh'}
    assert attempt(env, claim, jobs)['status'] == 'existing' and jobs.launched == ['job-1'] and len(jobs.created) == 1
    task = row(env, claim['taskId'])
    assert task.state == 'running' and task.session_json['nonce'] == claim['nonce']


def test_attempt_create_failure_retry_waits_with_stop_proof_and_keeps_locks(env):
    claim = claimed(env)
    jobs = attempt_jobs(env, claim['taskId'])
    jobs.fail_create = RuntimeError('db down')
    assert attempt(env, claim, jobs)['status'] == 'create_failed'
    task = row(env, claim['taskId'])
    assert task.state == 'retry_wait' and task.retry_at == NOW + launch.FAILURE_BACKOFF and task.error == 'job_create_failed:RuntimeError'
    assert task.session_json['stopConfirmedAt'] == NOW and 'launchId' not in task.session_json
    assert scheduling.stop_proof(task, lambda identity: False) == ''
    with Session(env['engine']) as session:
        assert [lock.resource_key for lock in store.task_locks(session, task.id)]  # Released only by the supervisor.


def test_attempt_ambiguous_launch_keeps_job_without_rewriting_task(env):
    claim = claimed(env)
    jobs = attempt_jobs(env, claim['taskId'])
    jobs.fail_launch = OSError('spawn unknown')
    assert attempt(env, claim, jobs) == {'status': 'launch_failed', 'taskId': claim['taskId'], 'jobId': 'job-1'}
    task = row(env, claim['taskId'])
    assert task.state == 'running' and task.session_json['jobId'] == 'job-1'
    assert [e.payload['jobId'] for e in events(env, 'launch_failed')] == ['job-1']
    jobs.fail_launch = None
    assert attempt(env, claim, jobs)['status'] == 'existing' and len(jobs.created) == 1 and jobs.launched == []


def test_attempt_stale_or_cancelled_claims_never_launch(env):
    claim = claimed(env)
    jobs = attempt_jobs(env, claim['taskId'])
    assert attempt(env, {**claim, 'nonce': 'other'}, jobs)['status'] == 'stale'
    assert launch.start_attempt_job(claim, 2, db_engine=env['engine'], lock_root=env['locks'], create_job=jobs.create,
                                    launch_job=jobs.launch, now=NOW)['status'] == 'stale'
    assert jobs.created == []

    def cancel():  # A cancel lands between job creation and attach.
        with Session(env['engine']) as session:
            task = session.get(TaskPoolItem, claim['taskId'])
            store.transition(session, task, session_json={**task.session_json, 'cancelRequestedAt': NOW})
            session.commit()

    jobs.on_create = cancel
    assert attempt(env, claim, jobs) == {'status': 'stale', 'taskId': claim['taskId'], 'jobId': 'job-1'}
    assert jobs.launched == [] and not row(env, claim['taskId']).session_json.get('jobId')


def test_attempt_cancelled_before_create_creates_nothing(env):
    claim = claimed(env)
    with Session(env['engine']) as session:
        task = session.get(TaskPoolItem, claim['taskId'])
        store.transition(session, task, session_json={**task.session_json, 'cancelRequestedAt': NOW})
        session.commit()
    jobs = attempt_jobs(env, claim['taskId'])
    assert attempt(env, claim, jobs)['status'] == 'stale' and jobs.created == [] and jobs.launched == []


def test_failure_text_never_reaches_settings_events_or_public_views(env):
    import json
    secret = 'token=sk-SECRET-123 C:/Users/private/key.pem'
    add_task(env)
    jobs = plan_jobs(env)
    jobs.fail_create = RuntimeError(secret)
    plan(env, jobs)
    first = claimed(env)
    failing = attempt_jobs(env, first['taskId'])
    failing.fail_create = RuntimeError(secret)
    assert attempt(env, first, failing)['status'] == 'create_failed'
    second = claimed(env, 'file:b.py')
    ambiguous = attempt_jobs(env, second['taskId'])
    ambiguous.fail_launch = OSError(secret)
    assert attempt(env, second, ambiguous)['status'] == 'launch_failed'
    with Session(env['engine']) as session:
        tasks = store.list_tasks(session, 1)
        stored = json.dumps([store.get_settings_row(session, 1).planner_run,
                             [e.payload for e in session.exec(TaskPoolEvent.__table__.select())],
                             [store.public(t, include_input=True) for t in tasks], [t.error for t in tasks]],
                            ensure_ascii=False, default=str)
    assert 'SECRET' not in stored and 'private' not in stored
    assert 'job_create_failed:RuntimeError' in stored and 'job_launch_failed:OSError' in stored


def test_concurrent_launchers_create_and_launch_one_job(env):
    claim = claimed(env)
    jobs = attempt_jobs(env, claim['taskId'])
    jobs.on_create = lambda: time.sleep(0.3)
    results = []
    threads = [threading.Thread(target=lambda: results.append(attempt(env, claim, jobs))) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sorted(r['status'] for r in results).count('launched') == 1
    assert {r['status'] for r in results} <= {'launched', 'busy', 'existing'}
    assert len(jobs.created) == 1 and jobs.launched == ['job-1']


def test_abandoned_launch_intent_is_retaken_after_timeout(env):
    claim = claimed(env)
    with Session(env['engine']) as session:
        task = session.get(TaskPoolItem, claim['taskId'])
        store.transition(session, task, session_json={**task.session_json, 'launchId': 'dead', 'launchAt': NOW})
        session.commit()
    jobs = attempt_jobs(env, claim['taskId'])
    assert attempt(env, claim, jobs, now=NOW + 1)['status'] == 'busy'
    assert attempt(env, claim, jobs, now=NOW + launch.LAUNCH_STALE + 1)['status'] == 'launched'
