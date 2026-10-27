import pytest
from sqlalchemy import create_engine
from sqlmodel import Session

from backend.core.task_pool import store
from backend.core.task_pool.plan_apply import apply_plan_result, queue_watermark
from backend.models import TaskPlannerSetting, TaskPoolItem, TaskPoolLock, User

DEAD = lambda identity: False  # noqa: E731
EXACT = {'worker': {'pid': 5, 'created': 5.0}, 'lastChild': {'pid': 6, 'created': 6.0}}


@pytest.fixture
def env(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'pool.db'}")
    store.ensure_schema(engine)
    User.__table__.create(engine)
    with Session(engine) as s:
        s.add(User(id=1, username='owner', hashed_password='x', is_superuser=True))
        s.commit()

    def apply(result, run='run-1', **kw):
        return apply_plan_result(1, run, result, db_engine=engine, lock_root=tmp_path / 'locks',
                                 now=100.0, **{'is_alive': DEAD, **kw})
    return engine, apply


def _add(engine, id, state, lock=False, **kw):
    with Session(engine) as s:
        s.add(TaskPoolItem(id=id, owner_id=1, state=state, root_id=kw.pop('root_id', id),
                           kind=kw.pop('kind', 'submission'), workspace='C:/ws', **kw))
        if lock:
            s.add(TaskPoolLock(resource_key=f'file:c:/ws:{id}', task_id=id, attempt=1))
        s.commit()


def _row(engine, id):
    with Session(engine) as s:
        return store.require(s, id)


def _start(engine, targets: dict) -> dict:
    """Record a running planner run like the coordinator will; returns the result skeleton."""
    with Session(engine) as s:
        versions = {tid: store.require(s, tid).version for tid in targets}
        s.merge(TaskPlannerSetting(owner_id=1, planner_run={
            'id': 'run-1', 'state': 'running', 'watermark': queue_watermark(s, 1), 'targets': dict(targets),
            'versions': dict(versions), 'config': {'backend': 'cc'}, 'jobId': 'job-1', 'startedAt': 50.0}))
        s.commit()
    # What the worker echoes back from the snapshot it was launched with.
    return {'ok': True, 'backend': 'cc', 'targets': dict(targets), 'versions': dict(versions),
            'permission_denials': []}


def _run(engine):
    with Session(engine) as s:
        return s.get(TaskPlannerSetting, 1).planner_run


def _execute(tid, **kw):
    return {'taskId': tid, 'action': 'execute', 'reason': 'r', 'dependsOn': [], 'resources': [],
            'instructions': 'do', 'acceptance': 'ok', **kw}


def _proposal(*decisions, confidence='high'):
    return {'decisions': list(decisions), 'confidence': confidence}


def test_split_maps_refs_to_new_children_and_repeat_is_idempotent(env):
    engine, apply = env
    _add(engine, 'r', 'planning')
    result = _start(engine, {'r': 'planning'})
    split = {'taskId': 'r', 'action': 'split', 'reason': 'big', 'subtasks': [
        {'ref': 'a', 'title': 'A', 'instructions': 'do a', 'acceptance': 'a ok', 'dependsOn': [], 'resources': []},
        {'ref': 'b', 'title': 'B', 'instructions': 'do b', 'acceptance': 'b ok', 'dependsOn': ['a'], 'resources': [],
         'recoveryPolicy': 'local_reversible'}]}
    receipt = apply({**result, 'proposal': _proposal(split)})
    ids = receipt['created']['r']
    assert receipt['status'] == 'applied' and receipt['applied'] == ['r'] and set(ids) == {'a', 'b'}
    root, a, b = _row(engine, 'r'), _row(engine, ids['a']), _row(engine, ids['b'])
    assert (root.state, root.wait_reason, root.depends_on) == ('waiting', 'subtasks', [])
    assert root.plan_json['subtaskIds'] == [ids['a'], ids['b']] and root.plan_json['revision'] == 1
    assert b.depends_on == [ids['a']] and a.parent_id == 'r' and b.root_id == 'r'
    assert (b.plan_json['action'], b.plan_json['recoveryPolicy'], a.plan_json['recoveryPolicy']) == \
        ('execute', 'local_reversible', 'manual')
    assert apply({**result, 'proposal': _proposal(split)}) == receipt
    with Session(engine) as s:
        assert len(store.list_tasks(s, 1, limit=None)) == 3
    assert _run(engine)['state'] == 'applied' and _run(engine)['receipt'] == receipt


def test_cycle_through_implicit_aggregation_is_rejected(env):
    engine, apply = env
    _add(engine, 'p', 'waiting', plan_json={'action': 'split', 'revision': 1, 'subtaskIds': ['c']})
    _add(engine, 'c', 'waiting', kind='subtask', parent_id='p', root_id='p', depends_on=['x'])
    _add(engine, 'x', 'planning')
    result = _start(engine, {'x': 'planning'})
    receipt = apply({**result, 'proposal': _proposal(_execute('x', dependsOn=['p']))})  # x -> p -> c -> x
    assert receipt['applied'] == [] and receipt['rejected'] == {'x': '依赖存在环'}
    assert _row(engine, 'x').state == 'needs_attention' and _row(engine, 'p').depends_on == []


def test_stale_queue_and_stale_or_cancelled_targets_are_untouched(env):
    engine, apply = env
    _add(engine, 't1', 'planning')
    _add(engine, 't2', 'planning')
    _add(engine, 't3', 'planning')
    result = _start(engine, {'t1': 'planning', 't2': 'planning', 't3': 'planning'})
    _add(engine, 'new', 'planning')  # A new submission after the run started.
    proposal = _proposal(_execute('t1'), _execute('t2'), _execute('t3'))
    assert apply({**result, 'proposal': proposal})['status'] == 'stale'
    assert [_row(engine, t).version for t in ('t1', 't2', 't3', 'new')] == [1, 1, 1, 1]
    with Session(engine) as s:  # Next run: t2 changes after its snapshot, t3 is cancelled.
        s.get(TaskPlannerSetting, 1).planner_run = {}
        s.commit()
    result = _start(engine, {'t1': 'planning', 't2': 'planning', 't3': 'planning'})
    with Session(engine) as s:  # t2 edited after its snapshot; the run keeps the captured version.
        store.transition(s, store.require(s, 't2'), title='edited')
        store.transition(s, store.require(s, 't3'), state='cancelled')
        run = s.get(TaskPlannerSetting, 1)
        run.planner_run = {**run.planner_run, 'watermark': queue_watermark(s, 1)}
        s.commit()
    receipt = apply({**result, 'proposal': proposal})
    assert receipt['applied'] == ['t1'] and {i['taskId'] for i in receipt['ignored']} == {'t2', 't3'}
    assert (_row(engine, 't2').state, _row(engine, 't3').state) == ('planning', 'cancelled')


def test_accept_gates_live_unknown_and_external_outcomes(env):
    engine, apply = env
    report = {'summary': 'did it', 'artifacts': ['out.txt']}
    _add(engine, 'v', 'verifying', lock=True, attempt_count=1, session_json=EXACT, outputs_json=report)
    _add(engine, 'u', 'verifying', lock=True, attempt_count=1, session_json={'worker': {'pid': 9}})
    _add(engine, 'e', 'verifying', lock=True, attempt_count=1, session_json=EXACT,
         checkpoints_json=[{'operationId': 'push', 'kind': 'git_push', 'phase': 'intent'}])
    result = _start(engine, {t: 'verifying' for t in 'vue'})
    accept = [{'taskId': t, 'action': 'accept', 'reason': 'ok', 'summary': 'done', 'details': 'd'} for t in 'vue']
    full = {**result, 'proposal': _proposal(*accept)}
    deferred = apply(full, is_alive=lambda i: i['pid'] == 6)  # v's lastChild is alive.
    assert deferred['status'] == 'deferred' and _run(engine)['state'] == 'running'
    assert [_row(engine, t).state for t in 'vue'] == ['verifying'] * 3
    receipt = apply(full)
    v = _row(engine, 'v')
    assert receipt['applied'] == ['v'] and (v.state, v.answer_state, v.wait_reason) == ('completed', 'pending', 'document')
    assert v.outputs_json['artifacts'] == ['out.txt'] and v.outputs_json['accepted'] is True
    assert [_row(engine, t).state for t in 'ue'] == ['needs_attention'] * 2
    with Session(engine) as s:
        assert [len(store.task_locks(s, t)) for t in 'vue'] == [0, 1, 0]  # Unknown owner keeps its lock.


def test_revision_bound_and_unusable_results(env):
    engine, apply = env
    _add(engine, 'm', 'planning', plan_json={'revision': 3})
    _add(engine, 'q', 'planning')
    result = _start(engine, {'m': 'planning', 'q': 'planning'})
    assert apply({**result, 'proposal': _proposal(_execute('q'))}, run='other')['status'] == 'unknown_run'
    denied = apply({**result, 'proposal': _proposal(_execute('q')), 'permission_denials': [{'tool': 'Bash'}]})
    assert denied['status'] == 'failed' and _row(engine, 'q').state == 'planning'
    with Session(engine) as s:
        s.get(TaskPlannerSetting, 1).planner_run = {}
        s.commit()
    result = _start(engine, {'m': 'planning', 'q': 'planning'})
    receipt = apply({**result, 'proposal': _proposal(_execute('m'), _execute('q'))})
    assert receipt['applied'] == ['q'] and '上限' in receipt['rejected']['m']
    assert _row(engine, 'm').state == 'needs_attention' and _row(engine, 'q').plan_json['revision'] == 1


def test_watermark_ignores_heartbeats_but_tracks_structure(env):
    engine, _ = env
    _add(engine, 'w', 'running', session_json={'progress': ''})
    _add(engine, 'p', 'planning')
    with Session(engine) as s:
        before = queue_watermark(s, 1)
        store.transition(s, store.require(s, 'w'), session_json={'progress': 'x', 'heartbeatAt': 5.0})
        assert queue_watermark(s, 1) == before
        store.transition(s, store.require(s, 'p'), title='edited')  # Target version moved.
        assert queue_watermark(s, 1) != before


def test_returned_metadata_cannot_change_run_authority(env):
    engine, apply = env
    _add(engine, 'a', 'planning')
    _add(engine, 'b', 'planning')
    result = _start(engine, {'a': 'planning'})
    forged = {**result, 'targets': {'b': 'planning'}, 'versions': {'b': 1}, 'proposal': _proposal(_execute('b'))}
    receipt = apply(forged)
    assert (receipt['status'], receipt['error'], receipt['applied']) == ('failed', 'metadata_mismatch', [])
    assert (_row(engine, 'a').version, _row(engine, 'b').version) == (1, 1)
    with Session(engine) as s:
        s.get(TaskPlannerSetting, 1).planner_run = {}
        s.commit()
    result = _start(engine, {'a': 'planning'})
    receipt = apply({**result, 'proposal': _proposal(_execute('a'), _execute('b'))})  # b is not a target.
    assert receipt['applied'] == ['a'] and receipt['ignored'] == [{'taskId': 'b', 'reason': 'not_a_target'}]
    assert _row(engine, 'b').state == 'planning' and _row(engine, 'b').version == 1


def test_every_writer_decision_needs_stop_proof(env):
    engine, apply = env
    _add(engine, 'v', 'verifying', lock=True, attempt_count=1, session_json=EXACT)
    _add(engine, 'u', 'planning', lock=True, attempt_count=1, session_json={'worker': {'pid': 9}})
    result = _start(engine, {'v': 'verifying', 'u': 'planning'})
    revise = {'taskId': 'v', 'action': 'revise', 'reason': 'more', 'subtasks': [
        {'ref': 'x', 'title': 'X', 'instructions': 'fix', 'acceptance': 'ok', 'dependsOn': [], 'resources': []}]}
    full = {**result, 'proposal': _proposal(revise, _execute('u'))}
    assert apply(full, is_alive=lambda i: i['pid'] == 5)['status'] == 'deferred'  # v's old worker alive.
    assert (_row(engine, 'v').version, _row(engine, 'u').version, _run(engine)['state']) == (1, 1, 'running')
    receipt = apply(full)
    assert receipt['applied'] == ['v'] and '归属未知' in receipt['rejected']['u']
    assert _row(engine, 'u').state == 'needs_attention'
    with Session(engine) as s:
        assert len(store.task_locks(s, 'u')) == 1  # Unknown owner: lock kept.


def test_final_run_without_receipt_is_fenced(env):
    engine, apply = env
    _add(engine, 'a', 'planning')
    result = _start(engine, {'a': 'planning'})
    with Session(engine) as s:  # Launch failed before any result (no receipt stored).
        run = s.get(TaskPlannerSetting, 1)
        run.planner_run = {**run.planner_run, 'state': 'failed', 'error': 'snapshot_failed'}
        s.commit()
    first = apply({**result, 'proposal': _proposal(_execute('a'))})
    assert (first['status'], first['error'], first['applied']) == ('failed', 'snapshot_failed', [])
    assert apply({**result, 'proposal': _proposal(_execute('a'))}) == first and _row(engine, 'a').version == 1


@pytest.mark.parametrize('bad, error', [
    ('not a dict', 'malformed_result'),
    ({'targets': 1}, 'metadata_mismatch'),
    ('BACKEND', 'backend_mismatch'),
    ('PROPOSAL', 'malformed_result'),
])
def test_malformed_results_store_sanitized_failed_receipt(env, bad, error):
    engine, apply = env
    _add(engine, 'a', 'planning')
    result = _start(engine, {'a': 'planning'})
    if bad == 'BACKEND':
        bad = {**result, 'backend': 'ollama', 'proposal': _proposal(_execute('a'))}
    elif bad == 'PROPOSAL':
        bad = {**result, 'proposal': ['execute a']}
    receipt = apply(bad)
    assert (receipt['status'], receipt['error'], receipt['applied']) == ('failed', error, [])
    assert _run(engine)['receipt'] == receipt and _row(engine, 'a').version == 1
    assert apply({**result, 'proposal': _proposal(_execute('a'))}) == receipt  # No reapplication.
