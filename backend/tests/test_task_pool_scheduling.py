import threading
import time

import pytest
from filelock import Timeout
from sqlalchemy import create_engine

from backend.core.task_pool.scheduling import guard_path, scheduler_guard


def _engine(path):
    return create_engine(f'sqlite:///{path}')


def test_same_database_threads_are_mutually_exclusive(tmp_path):
    db = tmp_path / 'pool.db'
    engines = [_engine(db), _engine(tmp_path / '.' / 'pool.db')]  # Two spellings, one database.
    assert guard_path(engines[0], tmp_path / 'locks') == guard_path(engines[1], tmp_path / 'locks')
    inside, overlaps, entered = [0], [], []
    gate = threading.Lock()

    def work(engine, index):
        with scheduler_guard(engine, lock_root=tmp_path / 'locks'):
            with gate:
                inside[0] += 1
                overlaps.append(inside[0])
            time.sleep(0.05)
            with gate:
                inside[0] -= 1
                entered.append(index)

    threads = [threading.Thread(target=work, args=(engines[i % 2], i)) for i in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(entered) == list(range(6))
    assert max(overlaps) == 1


def test_different_databases_are_independent(tmp_path):
    first, second = _engine(tmp_path / 'a.db'), _engine(tmp_path / 'b.db')
    root = tmp_path / 'locks'
    assert guard_path(first, root) != guard_path(second, root)
    with scheduler_guard(first, lock_root=root):
        with scheduler_guard(second, lock_root=root, timeout=0.5):
            pass
        with pytest.raises(Timeout):
            with scheduler_guard(_engine(tmp_path / 'a.db'), lock_root=root, timeout=0.2):
                pass


def test_exception_releases_guard(tmp_path):
    engine, root = _engine(tmp_path / 'pool.db'), tmp_path / 'locks'
    with pytest.raises(RuntimeError):
        with scheduler_guard(engine, lock_root=root):
            raise RuntimeError('boom')
    acquired = []
    thread = threading.Thread(target=lambda: _acquire(engine, root, acquired))
    thread.start()
    thread.join()
    assert acquired == [True]


def _acquire(engine, root, acquired):
    with scheduler_guard(engine, lock_root=root, timeout=0.5):
        acquired.append(True)


# ---------------------------------------------------------------- readiness

from sqlmodel import Session  # noqa: E402

from backend.core.task_pool import store  # noqa: E402
from backend.core.task_pool.scheduling import reconcile_readiness  # noqa: E402
from backend.models import TaskPoolItem  # noqa: E402


@pytest.fixture
def pool(tmp_path):
    engine = _engine(tmp_path / 'pool.db')
    store.ensure_schema(engine)
    tick = lambda **kw: reconcile_readiness(engine, 1, lock_root=tmp_path / 'locks', **kw)  # noqa: E731
    return engine, tick


def _add(engine, id, state='waiting', **kw):
    kw.setdefault('kind', 'subtask')
    with Session(engine) as s:
        s.add(TaskPoolItem(id=id, owner_id=kw.pop('owner_id', 1), state=state, root_id=id, input_hash='h-' + id, **kw))
        s.commit()


def _set(engine, id, **kw):
    with Session(engine) as s:
        store.transition(s, store.require(s, id), **kw)
        s.commit()


def _row(engine, id):
    with Session(engine) as s:
        return store.require(s, id)


ACCEPTED = {'accepted': True, 'summary': 'ok'}


def test_dag_failed_prerequisite_waits_then_recovers(pool):
    engine, tick = pool
    _add(engine, 'a', 'failed')
    _add(engine, 'b', depends_on=['a'])
    _add(engine, 'c', depends_on=['b'])
    tick()
    assert (_row(engine, 'b').state, _row(engine, 'b').wait_reason) == ('waiting', '前置任务未成功（failed）：a')
    assert _row(engine, 'c').wait_reason == 'dependencies'
    _set(engine, 'a', state='completed', outputs_json=ACCEPTED)  # Retried and accepted.
    assert tick() == ['b']
    assert (_row(engine, 'b').state, _row(engine, 'c').state) == ('ready', 'waiting')
    _add(engine, 'x', depends_on=['missing'])
    tick()
    assert _row(engine, 'x').state == 'needs_attention'


def test_completed_but_unaccepted_prerequisite_blocks(pool):
    engine, tick = pool
    _add(engine, 'a', 'completed', outputs_json={'summary': 'unchecked'})
    _add(engine, 'b', 'ready', depends_on=['a'])
    tick()
    assert (_row(engine, 'b').state, _row(engine, 'b').wait_reason) == ('waiting', 'dependencies')


def test_artifacts_are_exact_immutable_receipts(pool):
    engine, tick = pool
    _add(engine, 'a', 'completed', outputs_json={**ACCEPTED, 'files': ['x.py']})
    _add(engine, 'b', depends_on=['a'])
    tick()
    upstream = _row(engine, 'a')
    assert _row(engine, 'b').input_artifacts == [{'taskId': 'a', 'version': upstream.version, 'inputHash': 'h-a',
                                                 'outputs': {**ACCEPTED, 'files': ['x.py']}}]
    _set(engine, 'a', outputs_json={**ACCEPTED, 'files': ['changed.py']})
    tick()  # 'b' is ready; refresh only if its receipt changed, never by shared reference.
    assert _row(engine, 'b').input_artifacts[0]['outputs']['files'] == ['changed.py']
    assert _row(engine, 'b').input_artifacts[0]['version'] == _row(engine, 'a').version


def test_split_parent_aggregates_children_and_never_executes(pool):
    engine, tick = pool
    _add(engine, 'p', kind='submission', plan_json={'action': 'split', 'subtaskIds': ['c1', 'c2']},
         outputs_json={'evidence': 'kept'})
    _add(engine, 'old', 'failed', parent_id='p')  # Historical child of an earlier revision.
    _add(engine, 'c1', 'completed', parent_id='p', outputs_json=ACCEPTED)
    _add(engine, 'c2', 'running', parent_id='p')
    tick()
    assert (_row(engine, 'p').state, _row(engine, 'p').wait_reason) == ('waiting', 'subtasks')
    _set(engine, 'c2', state='completed', outputs_json=ACCEPTED)
    tick()
    parent = _row(engine, 'p')
    assert parent.state == 'verifying' and parent.outputs_json['evidence'] == 'kept'
    assert [r['taskId'] for r in parent.outputs_json['children']] == ['c1', 'c2'] == [r['taskId'] for r in parent.input_artifacts]
    _add(engine, 'q', plan_json={'subtaskIds': ['k']})
    _add(engine, 'k', 'needs_attention', parent_id='q')
    tick()
    assert (_row(engine, 'q').state, _row(engine, 'q').attention_reason) == ('needs_attention', '子任务未成功（needs_attention）：k')


def test_conversation_context_orders_roots_without_success(pool):
    engine, tick = pool
    _add(engine, 'r1', 'running', kind='submission')
    _add(engine, 'r2', kind='submission', input_json={'context': {'priorTaskIds': ['r1']}})
    _add(engine, 's', parent_id='r2', input_json={'context': {'priorTaskIds': ['r1']}})  # Subtasks don't inherit.
    tick()
    assert _row(engine, 'r2').wait_reason == '等待同一对话的前序任务：r1'
    assert _row(engine, 's').state == 'ready'
    _set(engine, 'r1', state='failed')  # Stopped predecessor is context, not a prerequisite.
    tick()
    assert _row(engine, 'r2').state == 'ready'


def test_tick_is_idempotent_and_deadline_needs_attention(pool):
    engine, tick = pool
    _add(engine, 'a', 'running')
    _add(engine, 'b', depends_on=['a'], deadline_at=1000.0)
    _add(engine, 'c', 'ready')
    assert tick(now=10.0) == ['b'] and _row(engine, 'b').wait_reason == 'dependencies'
    versions = {id: _row(engine, id).version for id in 'abc'}
    assert tick(now=20.0) == [] and {id: _row(engine, id).version for id in 'abc'} == versions
    assert tick(now=1000.0) == ['b']
    assert (_row(engine, 'b').state, _row(engine, 'b').attention_reason) == ('needs_attention', '已超过截止时间')
    assert _row(engine, 'a').version == versions['a']


# ---------------------------------------------------------------- claim

import os  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402

import psutil  # noqa: E402

from backend.core.task_pool.scheduling import DEFAULT_TASK_SECONDS, claim_next  # noqa: E402
from backend.models import TaskPoolLock, User  # noqa: E402

DEAD = lambda identity: False  # noqa: E731


@pytest.fixture
def claimer(pool, tmp_path):
    engine, _ = pool
    User.__table__.create(engine)
    with Session(engine) as s:
        s.add(User(id=1, username='owner', hashed_password='x', is_superuser=True))
        s.add(User(id=2, username='other', hashed_password='x', is_superuser=True))
        s.commit()
    claim = lambda owner=1, **kw: claim_next(engine, owner, lock_root=tmp_path / 'locks',  # noqa: E731
                                              **{'is_alive': DEAD, 'now': 100.0, **kw})
    return engine, claim


def _ready(engine, id, resources=None, ws='C:/ws', **kw):
    _add(engine, id, 'ready', resources=resources or [], workspace=ws, **kw)


def test_independent_claims_fill_capacity_and_record_attempt(claimer, tmp_path):
    engine, claim = claimer
    for id in 'abc':
        _ready(engine, id, [{'key': f'file:{id}.py', 'mode': 'write'}])
    first, second = claim(), claim()
    assert [first['taskId'], second['taskId']] == ['a', 'b'] and first['attempt'] == 1 and first['mode'] == 'fresh'
    assert claim() is None and _row(engine, 'c').wait_reason == 'capacity'
    version = _row(engine, 'c').version
    assert claim() is None and _row(engine, 'c').version == version  # Blocked: no churn.
    row = _row(engine, 'a')
    assert (row.state, row.attempt_count, row.deadline_at) == ('running', 1, 100.0 + DEFAULT_TASK_SECONDS)
    assert row.session_json['nonce'] == first['nonce'] and row.attempts_json[0]['n'] == 1
    with Session(engine) as s:
        assert [(lk.resource_key, lk.attempt) for lk in store.task_locks(s, 'a')] == [('file:c:/ws:a.py', 1)]
    reconcile_readiness(engine, 1, lock_root=tmp_path / 'locks', is_alive=DEAD)
    assert _row(engine, 'c').wait_reason == 'capacity'  # Readiness keeps the claim reason.


def test_overlapping_writers_serialize_readers_share_across_owners(claimer):
    engine, claim = claimer
    _ready(engine, 'w', [{'key': 'dir:src', 'mode': 'write'}])
    _ready(engine, 'x', [{'key': 'file:src/a.py', 'mode': 'write'}], owner_id=2)
    _ready(engine, 'r1', [{'key': 'file:docs/a.md', 'mode': 'read'}])
    _ready(engine, 'r2', [{'key': 'dir:docs', 'mode': 'read'}], owner_id=2)
    _ready(engine, 'all', [])  # No claim: writes the whole workspace.
    assert claim(max_parallel=5)['taskId'] == 'w'
    assert claim(2, max_parallel=5)['taskId'] == 'r2'
    assert _row(engine, 'x').wait_reason == 'resource:dir:c:/ws:src'
    assert claim(max_parallel=5)['taskId'] == 'r1'
    assert claim(max_parallel=5) is None and _row(engine, 'all').state == 'ready'
    with Session(engine) as s:
        store.release(s, 'w')
        s.commit()
    assert claim(2, max_parallel=5)['taskId'] == 'x'


def test_competing_threads_and_processes_claim_once(claimer, tmp_path):
    engine, claim = claimer
    _ready(engine, 'only', [{'key': 'file:only.py', 'mode': 'write'}])
    results = []
    threads = [threading.Thread(target=lambda: results.append(claim(max_parallel=9))) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(r['taskId'] for r in results if r) == ['only']
    _ready(engine, 'proc', [{'key': 'file:proc.py', 'mode': 'write'}])
    code = ('import sys; from sqlalchemy import create_engine; from backend.core.task_pool.scheduling import claim_next;'
            "r = claim_next(create_engine('sqlite:///' + sys.argv[1]), 1, max_parallel=9, lock_root=sys.argv[2],"
            " is_alive=lambda i: False); print(r['taskId'] if r else '-')")
    procs = [subprocess.Popen([sys.executable, '-c', code, str(tmp_path / 'pool.db'), str(tmp_path / 'locks')],
                              cwd=os.getcwd(), stdout=subprocess.PIPE, text=True) for _ in range(3)]
    outs = sorted(p.communicate(timeout=60)[0].strip() for p in procs)
    assert outs == ['-', '-', 'proc'] and _row(engine, 'proc').attempt_count == 1


def _retry(engine, id, prev):
    _ready(engine, id, [{'key': f'file:{id}.py', 'mode': 'write'}], attempt_count=1, session_json=prev, attempts_json=[{'n': 1, 'mode': 'fresh'}])


def test_old_actor_alive_unknown_and_reused_pid(claimer):
    engine, _ = claimer
    me = {'pid': os.getpid(), 'created': psutil.Process().create_time()}
    real = lambda: claim_next(engine, 1, lock_root=os.path.dirname(engine.url.database) + '/locks', now=100.0)  # noqa: E731
    _retry(engine, 'alive', {'worker': me, 'lastChild': {'pid': 999999, 'created': 1.0}})
    assert real() is None and _row(engine, 'alive').wait_reason == 'actor_alive'
    version = _row(engine, 'alive').version
    assert real() is None and _row(engine, 'alive').version == version  # Still alive: no churn.
    _set(engine, 'alive', state='cancelled')
    _retry(engine, 'unknown', {'worker': {'pid': 999999}})  # No creation time and no stop proof.
    assert real() is None
    assert (_row(engine, 'unknown').state, _row(engine, 'unknown').attempt_count) == ('needs_attention', 1)
    _retry(engine, 'reused', {'worker': {**me, 'created': me['created'] - 3600}})  # Same PID, other process.
    assert real()['taskId'] == 'reused' and _row(engine, 'reused').attempt_count == 2


def test_modes_keep_session_lineage_and_count_only_on_claim(claimer):
    engine, claim = claimer
    stopped = {'stopConfirmedAt': 50.0, 'sessionId': 's1', 'sessionConfirmed': True, 'previousSessionIds': ['s0']}
    _retry(engine, 'res', {**stopped, 'nextMode': 'resume'})
    _retry(engine, 'hand', {**stopped, 'nextMode': 'handoff'})
    _retry(engine, 'bad', {'stopConfirmedAt': 50.0, 'sessionId': 's9', 'nextMode': 'resume'})  # Unconfirmed.
    first, second = claim(max_parallel=9), claim(max_parallel=9)
    assert (first['mode'], second['mode'], first['attempt']) == ('resume', 'handoff', 2)
    res, hand = _row(engine, 'res'), _row(engine, 'hand')
    assert (res.session_json['sessionId'], res.resume_count, res.handoff_count) == ('s1', 1, 0)
    assert (hand.session_json['sessionId'], hand.handoff_count, hand.resume_count) == ('', 1, 0)
    assert hand.session_json['previousSessionIds'] == ['s0', 's1'] == hand.attempts_json[-1]['previousSessionIds']
    assert first['nonce'] != second['nonce'] and len(res.attempts_json) == 2
    assert claim(max_parallel=9) is None and _row(engine, 'bad').state == 'needs_attention'
    assert _row(engine, 'bad').resume_count == 0


def test_followup_waits_for_failed_prior_with_live_child_and_parent_never_runs(claimer):
    engine, claim = claimer
    _add(engine, 'r1', 'failed', kind='submission')
    _add(engine, 'k', 'running', parent_id='r1')
    with Session(engine) as s:  # Child of r1's tree.
        store.transition(s, store.require(s, 'k'), root_id='r1')
        s.commit()
    _ready(engine, 'r2', kind='submission', input_json={'context': {'priorTaskIds': ['r1']}})
    _ready(engine, 'p', kind='submission', plan_json={'action': 'split', 'subtaskIds': ['c']})
    _add(engine, 'c', 'running', parent_id='p')
    assert claim(max_parallel=9) is None
    assert (_row(engine, 'r2').state, _row(engine, 'p').state) == ('waiting', 'waiting')
    _set(engine, 'k', state='cancelled')
    reconcile_readiness(engine, 1, lock_root=os.path.dirname(engine.url.database) + '/locks', is_alive=DEAD)
    assert claim(max_parallel=9)['taskId'] == 'r2'


def test_claim_requires_proof_for_started_or_launching_attempts(claimer):
    engine, claim = claimer
    _retry(engine, 'started', {'nonce': 'n', 'workerStartedAt': 5.0})  # Worker started, no identity recorded.
    _retry(engine, 'launching', {'nonce': 'n', 'workerStartedAt': 5.0, 'phase': 'launching',
                                 'worker': {'pid': 5, 'created': 5.0}})
    _retry(engine, 'unstarted', {'nonce': 'n'})  # Claimed, never started.
    assert claim(max_parallel=9)['taskId'] == 'unstarted'
    assert claim(max_parallel=9) is None
    assert [_row(engine, i).state for i in ('started', 'launching')] == ['needs_attention', 'needs_attention']
    with Session(engine) as s:
        assert store.task_locks(s, 'started') == [] and store.task_locks(s, 'launching') == []
