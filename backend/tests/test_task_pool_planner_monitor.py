from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlmodel import Session

from backend.core.task_pool import store
from backend.core.task_pool.plan_apply import queue_watermark
from backend.core.task_pool.planner_monitor import UNPROVEN, reconcile_planner
from backend.core.task_pool.scheduling import scheduler_guard
from backend.models import TaskPlannerSetting, TaskPoolItem, User

DEAD = lambda identity: False  # noqa: E731
WORKER, CHILD = {'pid': 6, 'created': 6.0}, {'pid': 7, 'created': 7.0}


@pytest.fixture
def env(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'pool.db'}")
    store.ensure_schema(engine)
    User.__table__.create(engine)
    with Session(engine) as s:
        s.add(User(id=1, username='owner', hashed_password='x', is_superuser=True))
        for tid in ('t1', 't2'):
            s.add(TaskPoolItem(id=tid, owner_id=1, root_id=tid, state='planning', workspace='C:/ws'))
        s.commit()
    return engine, tmp_path / 'locks'


def _launch(engine, *, state='queued', job_id='job-1', backend='cc', created=0.0, deadline=1000.0):
    """The run fields launch.start_plan persists."""
    with Session(engine) as s:
        targets = {'t1': 'planning', 't2': 'planning'}
        versions = {t: store.require(s, t).version for t in targets}
        run = {'id': 'run-1', 'state': state, 'config': {'backend': backend}, 'targets': targets,
               'versions': versions, 'watermark': queue_watermark(s, 1), 'deadline': deadline, 'createdAt': created,
               'jobId': job_id, 'artifactDir': 'C:/tmp/a', 'snapshotPath': 'C:/tmp/a/s.json'}
        s.merge(TaskPlannerSetting(owner_id=1, backend=backend, planner_run=run))
        s.commit()
        return run


def _job(status, *, run_id='run-1', result=None, meta=None, worker=WORKER):
    result_json = dict(result or {})
    if meta is not None:
        result_json['__progress__'] = {'metadata': meta}
    return SimpleNamespace(job_type='task-pool.plan', user_id=1, input_json={'planRunId': run_id}, status=status,
                           result_json=result_json, worker_pid=worker and worker['pid'],
                           worker_started_at=worker and worker['created'])


def _planner_result(run, decisions):
    return {'ok': True, 'backend': run['config']['backend'], 'targets': run['targets'], 'versions': run['versions'],
            'proposal': {'decisions': decisions, 'confidence': 'high'}, 'process': CHILD, 'permission_denials': []}


def _execute(tid):
    return {'taskId': tid, 'action': 'execute', 'reason': 'r', 'dependsOn': [], 'resources': [],
            'instructions': 'do', 'acceptance': 'ok'}


def _run(engine):
    with Session(engine) as s:
        return s.get(TaskPlannerSetting, 1).planner_run


def _task(engine, tid):
    with Session(engine) as s:
        return store.require(s, tid)


def _tick(engine, root, job, **kw):
    return reconcile_planner(1, db_engine=engine, lock_root=root, get_job=lambda job_id: job,
                             **{'now': 100.0, 'is_alive': DEAD, **kw})


def test_success_applies_only_after_every_actor_is_dead(env):
    engine, root = env
    run = _launch(engine)
    job = _job('succeeded', result=_planner_result(run, [_execute('t1'), _execute('t2')]))
    blocked = _tick(engine, root, job, is_alive=lambda i: i['pid'] == 7)  # Native child not yet exited.
    assert blocked['status'] == 'blocked' and _run(engine)['state'] == 'queued'
    assert _run(engine)['activity'] == {'worker': WORKER, 'lastChild': CHILD}
    assert [_task(engine, t).version for t in ('t1', 't2')] == [1, 1]
    assert _tick(engine, root, job)['status'] == 'applied'
    assert _run(engine)['state'] == 'applied' and _task(engine, 't1').state == 'waiting'
    assert _tick(engine, root, job)['status'] == 'idle'


def test_running_job_is_observed_without_churn(env):
    engine, root = env
    _launch(engine)
    job = _job('running', meta={'worker': WORKER, 'child': CHILD, 'sessionId': 's1', 'phase': 'native',
                                'prompt': 'secret text'})
    assert _tick(engine, root, job)['status'] == 'running'
    first = _run(engine)
    assert first['activity'] == {'worker': WORKER, 'child': CHILD, 'lastChild': CHILD, 'sessionId': 's1',
                                 'phase': 'native'}
    assert _tick(engine, root, job)['status'] == 'running' and _run(engine) == first
    assert [_task(engine, t).version for t in ('t1', 't2')] == [1, 1]


@pytest.mark.parametrize('meta', [{'phase': 'launching'}, {'child': {'pid': 9}}])
def test_unknown_child_ownership_blocks_replacement(env, meta):
    engine, root = env
    _launch(engine)
    out = _tick(engine, root, _job('failed', meta=meta))  # Worker exited; a child may still exist.
    assert out['status'] == 'blocked' and _run(engine)['state'] == 'queued'
    assert _run(engine)['attentionReason'] == UNPROVEN
    t1 = _task(engine, 't1')  # Surfaced on the captured target while the run keeps blocking.
    assert (t1.state, t1.attention_reason) == ('needs_attention', UNPROVEN)
    version = t1.version
    assert _tick(engine, root, _job('failed', meta=meta))['status'] == 'blocked'
    assert _task(engine, 't1').version == version  # Idempotent: no churn, never reactivated.


def test_deadline_stops_outside_guard_and_finalizes_only_with_proof(env):
    engine, root = env
    _launch(engine, deadline=50.0)
    alive, calls = {'on': True}, []

    def stop(identities):
        with scheduler_guard(engine, lock_root=root, timeout=0.5):  # Guard must be free while stopping.
            calls.append(sorted(i['pid'] for i in identities))

    job = _job('running', meta={'worker': WORKER, 'child': CHILD})
    kw = dict(stop_actors=stop, cancel_job=calls.append, is_alive=lambda i: alive['on'])
    out = _tick(engine, root, job, **kw)
    assert out == {'status': 'blocked', 'runId': 'run-1', 'reason': 'deadline_alive'}
    assert calls == ['job-1', [6, 7]] and _run(engine)['state'] == 'queued'
    alive['on'] = False
    assert _tick(engine, root, job, **kw)['reason'] == 'deadline_exceeded'
    assert _run(engine)['state'] == 'failed' and _task(engine, 't1').state == 'needs_attention'


def test_substituted_job_or_result_and_replaced_run_are_fenced(env):
    engine, root = env
    run = _launch(engine)
    other = _job('succeeded', run_id='run-0', result=_planner_result(run, [_execute('t1')]))
    assert _tick(engine, root, other)['reason'] == 'job_mismatch' and _run(engine)['state'] == 'queued'
    assert _task(engine, 't1').state == 'needs_attention'  # Unknown ownership surfaced; run still blocks.
    job = _job('succeeded', result={**_planner_result(run, [_execute('t1')]), 'planRunId': 'run-0'})
    assert _tick(engine, root, job)['reason'] == 'result_mismatch' and _run(engine)['state'] == 'failed'

    def replace(job_id):  # A newer run replaces this one while the job is being read.
        with Session(engine) as s:
            row = s.get(TaskPlannerSetting, 1)
            row.planner_run = {**row.planner_run, 'id': 'run-2', 'state': 'queued', 'jobId': 'job-2'}
            s.commit()
        return _job('failed', worker=None)

    _launch(engine)
    out = reconcile_planner(1, db_engine=engine, lock_root=root, get_job=replace, now=100.0, is_alive=DEAD)
    assert out['status'] == 'fenced' and _run(engine)['id'] == 'run-2' and _run(engine)['state'] == 'queued'


def test_preparing_without_job_and_missing_job_record(env):
    engine, root = env
    _launch(engine, state='preparing', job_id='', created=90.0)
    assert _tick(engine, root, None)['reason'] == 'launch_grace'
    out = _tick(engine, root, None, now=200.0)
    assert out['reason'] == 'launch_failed' and _run(engine)['retryAt'] == 260.0
    with Session(engine) as s:
        for tid in ('t1', 't2'):
            store.transition(s, store.require(s, tid), state='planning')
        s.commit()
    run = _launch(engine)
    with Session(engine) as s:
        s.get(TaskPlannerSetting, 1).planner_run = {**run, 'activity': {'worker': WORKER}}
        s.commit()
    out = _tick(engine, root, None, is_alive=lambda i: True)  # Record gone, worker still alive: unknown.
    assert out['status'] == 'blocked' and _run(engine)['attentionReason'] == UNPROVEN


def test_failed_ollama_run_marks_current_targets_once_without_fallback(env):
    engine, root = env
    _launch(engine, backend='ollama')
    with Session(engine) as s:  # t2 changed after the run captured it: preserved.
        store.transition(s, store.require(s, 't2'), title='edited')
        s.commit()
    out = _tick(engine, root, _job('failed', worker=None))
    assert out == {'status': 'failed', 'runId': 'run-1', 'reason': 'job_failed'}
    assert (_task(engine, 't1').state, _task(engine, 't2').state) == ('needs_attention', 'planning')
    assert '规划失败' in _task(engine, 't1').attention_reason
    run = _run(engine)
    assert (run['state'], run['receipt']['error'], run['config']['backend']) == ('failed', 'job_failed', 'ollama')
    assert _tick(engine, root, _job('failed', worker=None))['status'] == 'idle' and _run(engine) == run


def test_ollama_launching_phase_is_not_native_uncertainty(env):
    """Actual planning_job protocol: phase 'launching' for every backend; terminal success replaces progress."""
    engine, root = env
    run = _launch(engine, backend='ollama')
    meta = {'planRunId': 'run-1', 'worker': WORKER, 'child': {}, 'lastChild': {}, 'sessionId': '',
            'sessionConfirmed': False, 'phase': 'launching', 'providerRetries': 0}
    assert _tick(engine, root, _job('running', meta=meta), is_alive=lambda i: True)['status'] == 'running'
    assert _run(engine)['activity'] == {'worker': WORKER, 'phase': 'launching'}
    done = _job('succeeded', result={**_planner_result(run, [_execute('t1'), _execute('t2')]), 'process': {}})
    assert _tick(engine, root, done, is_alive=lambda i: True)['status'] == 'blocked'  # Worker not yet exited.
    assert _task(engine, 't1').state == 'planning'  # Ordinary brief liveness: no attention.
    assert _tick(engine, root, done)['status'] == 'applied' and _task(engine, 't1').state == 'waiting'


def test_native_launching_without_child_still_blocks(env):
    engine, root = env
    _launch(engine, backend='cc')
    meta = {'worker': WORKER, 'child': {}, 'lastChild': {}, 'phase': 'launching'}
    _tick(engine, root, _job('running', meta=meta))
    assert _tick(engine, root, _job('failed'))['reason'] == UNPROVEN and _run(engine)['state'] == 'queued'


def test_public_errors_are_stable_codes_without_secrets(env):
    engine, root = env
    run = _launch(engine)
    secret = 'Traceback: token=sk-SECRET-123 at C:/Users/me/.netrc'
    bad = {**_planner_result(run, []), 'ok': False, 'error': secret, 'process': {}}
    out = _tick(engine, root, _job('succeeded', result=bad))
    receipt = _run(engine)['receipt']
    assert (out['reason'], receipt['error'], _run(engine)['error']) == ('planner_failed',) * 3
    assert 'SECRET' not in repr(_run(engine)) and 'SECRET' not in _task(engine, 't1').attention_reason
    invalid = {**_planner_result(run, []), 'ok': False, 'error': 'invalid_proposal: Expecting value sk-SECRET'}
    from backend.core.task_pool.plan_apply import error_code
    assert error_code(invalid['error']) == 'invalid_proposal' and error_code('Boom sk-SECRET') == 'failed'
    with Session(engine) as s:  # A launch failure persisted with raw text and no receipt.
        row = s.get(TaskPlannerSetting, 1)
        row.planner_run = {**row.planner_run, 'id': 'run-9', 'state': 'failed', 'receipt': None, 'error': secret}
        s.commit()
    from backend.core.task_pool.plan_apply import apply_plan_result
    fenced = apply_plan_result(1, 'run-9', {}, db_engine=engine, lock_root=root, now=100.0)
    assert fenced['error'] == 'run_failed' and 'SECRET' not in repr(fenced)


def test_deadline_still_stops_when_job_cancel_raises(env):
    engine, root = env
    _launch(engine, deadline=50.0)
    alive, stopped = {'on': True}, []

    def cancel(job_id):
        raise RuntimeError('provider down sk-SECRET')

    def stop(identities):
        stopped.extend(identities)
        raise OSError('access denied')  # Partial stop failure: proof stays conservative.

    job = _job('running', meta={'worker': WORKER, 'child': CHILD})
    out = _tick(engine, root, job, cancel_job=cancel, stop_actors=stop, is_alive=lambda i: alive['on'])
    assert out['reason'] == 'deadline_alive' and stopped == [WORKER, CHILD]
    assert _run(engine)['state'] == 'queued' and _task(engine, 't1').state == 'needs_attention'
    assert 'SECRET' not in repr(_run(engine))
    alive['on'] = False
    out = _tick(engine, root, job, cancel_job=cancel, stop_actors=stop, is_alive=lambda i: alive['on'])
    assert out['reason'] == 'deadline_exceeded' and _run(engine)['state'] == 'failed'
