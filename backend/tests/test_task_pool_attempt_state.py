import threading

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.core.task_pool import attempt_state, store
from backend.core.task_pool.attempt_state import AttemptFenced, record_attempt_event
from backend.models import TaskPoolItem, User

CHILD = {'pid': 22, 'created': 200.0}


@pytest.fixture
def env(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'pool.db'}", connect_args={'check_same_thread': False})
    SQLModel.metadata.create_all(engine, tables=[User.__table__, *(m.__table__ for m in store.TABLES)])
    with Session(engine) as session:
        session.add(User(id=1, username='admin', hashed_password='x', is_superuser=True))
        session.add(User(id=2, username='plain', hashed_password='x'))
        for tid, owner in (('t1', 1), ('t2', 2)):
            session.add(TaskPoolItem(id=tid, owner_id=owner, root_id=tid, state='running', attempt_count=1,
                                     session_json={'attempt': 1, 'nonce': 'n1', 'mode': 'fresh', 'sessionId': ''},
                                     attempts_json=[{'n': 1, 'mode': 'fresh', 'sessionId': ''}]))
        session.commit()
    yield engine, tmp_path / 'locks'
    engine.dispose()


def record(env, event, *, task='t1', attempt=1, nonce='n1', **kw):
    engine, locks = env
    return record_attempt_event(task, attempt, nonce, event, db_engine=engine, lock_root=locks, **kw)


def read(env, task='t1'):
    with Session(env[0]) as session:
        row = session.get(TaskPoolItem, task)
        session.expunge(row)
        return row


def test_events_persist_without_version_bump_and_progress_is_separate_from_heartbeat(env):
    before = read(env).version
    record(env, {'type': 'session', 'session_id': 's1', 'confirmed': True}, now=10.0)
    record(env, {'type': 'progress', 'text': 'x' * 9000 + 'tail'}, now=11.0)
    view = record(env, {'type': 'activity', 'phase': 'tool-start', 'tool': 'Bash', 'id': 'u1',
                        'input': {'command': 'secret'}}, now=12.0)
    record(env, {'type': 'provider_retry', 'attempt': 2, 'status': 529}, now=13.0)
    row = read(env)
    s = row.session_json
    assert row.version == before and 'nonce' not in view
    assert s['sessionId'] == 's1' and s['sessionConfirmed'] and row.attempts_json[-1]['sessionId'] == 's1'
    assert len(s['progress']) == attempt_state.MAX_PROGRESS and s['progress'].endswith('tail')
    assert s['progressAt'] == 11.0 and s['heartbeatAt'] == 13.0 and s['activityAt'] == 12.0
    assert 'secret' not in str(s) and s['providerRetries'] == 1 and s['lastProviderRetry']['status'] == 529


def test_process_exit_keeps_last_child_and_confirms_stop_only_when_dead(env):
    record(env, {'type': 'process', 'identity': CHILD})
    record(env, {'type': 'process', 'identity': {}}, is_alive=lambda identity: True)
    s = read(env).session_json
    assert s['child'] == {} and s['lastChild'] == CHILD and 'stopConfirmedAt' not in s
    record(env, {'type': 'process', 'identity': {}}, now=50.0, is_alive=lambda identity: False)
    assert read(env).session_json['stopConfirmedAt'] == 50.0


def test_mismatch_keeps_expected_session_and_records_observed(env):
    record(env, {'type': 'session', 'session_id': 's1', 'confirmed': True})
    record(env, {'type': 'session', 'session_id': 'other', 'confirmed': True})
    row = read(env)
    assert row.session_json['sessionId'] == 's1' and row.session_json['observedSessionId'] == 'other'
    assert row.session_json['error'] == row.attempts_json[-1]['error'] == 'session_identity_mismatch'


@pytest.mark.parametrize('change', ['nonce', 'attempt', 'cancel', 'state', 'missing'])
def test_stale_or_cancelled_attempt_is_fenced_and_nothing_written(env, change):
    with Session(env[0]) as session:
        row = session.get(TaskPoolItem, 't1')
        if change == 'cancel':
            row.session_json = {**row.session_json, 'cancelRequestedAt': 1.0}
        elif change == 'state':
            row.state = 'cancelled'
        elif change == 'attempt':
            row.attempt_count = 2
        session.add(row)
        session.commit()
    before = read(env).session_json
    kwargs = {'nonce': 'old'} if change == 'nonce' else {'task': 'nope'} if change == 'missing' else {}
    with pytest.raises(AttemptFenced):
        record(env, {'type': 'progress', 'text': 'late'}, **kwargs)
    assert read(env).session_json == before


def test_inactive_or_non_superuser_owner_is_fenced(env):
    with pytest.raises(AttemptFenced):
        record(env, {'type': 'progress', 'text': 'x'}, task='t2')
    with Session(env[0]) as session:
        user = session.get(User, 1)
        user.is_active = False
        session.add(user)
        session.commit()
    with pytest.raises(AttemptFenced):
        record(env, {'type': 'progress', 'text': 'x'})


def test_concurrent_observers_never_lose_each_others_fields(env):
    def run(event):
        for _ in range(15):
            record(env, event)
    threads = [threading.Thread(target=run, args=(e,)) for e in (
        {'type': 'progress', 'text': 'p'}, {'type': 'provider_retry', 'attempt': 1, 'status': 500},
        {'type': 'activity', 'phase': 'tool-finish', 'id': 'u'})]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    s = read(env).session_json
    assert s['providerRetries'] == 15 and s['progress'] == 'p' and s['activity']['id'] == 'u'


# ---------------------------------------------------------------- finish_attempt

import json as _json

from backend.core.task_pool.attempt_state import finish_attempt, parse_report


def report(status='completed', **extra):
    return {'status': status, 'summary': 'done', 'details': 'how', 'artifacts': [{'kind': 'diff', 'ref': 'a.py'}],
            'receipts': [], **extra}


def reply(value, **extra):
    text = value if isinstance(value, str) else 'notes\n```json\n' + _json.dumps(value, ensure_ascii=False) + '\n```'
    return {'ok': True, 'text': text, 'error': '', 'permission_denials': [], 'session_id': 's1', **extra}


def finish(env, native, **kw):
    engine, locks = env
    kw.setdefault('nonce', 'n1')
    return finish_attempt('t1', 1, kw.pop('nonce'), native, db_engine=engine, lock_root=locks, now=100.0, **kw)


def test_parse_report_is_strict_and_never_truncates():
    assert parse_report('```json\n' + _json.dumps(report()) + '\n```')['artifacts'][0]['ref'] == 'a.py'
    for bad in ('任务已完成', _json.dumps(report(status='done')), _json.dumps(report(summary=' ')),
                _json.dumps(report(extra=1)), _json.dumps(report(details='x' * 60_001)),
                _json.dumps(report(receipts=[{'operationId': 'o', 'kind': 'external', 'status': 'maybe'}]))):
        with pytest.raises(ValueError):
            parse_report(bad)


@pytest.mark.parametrize('status', ['completed', 'blocked', 'failed'])
def test_valid_report_goes_to_verifying_unaccepted_and_keeps_input_and_history(env, status):
    with Session(env[0]) as session:
        row = session.get(TaskPoolItem, 't1')
        row.input_json, row.error, row.retry_at = {'text': 'q' * 30_000 + '尾部约束'}, 'old', 5.0
        session.add(row)
        session.commit()
    record(env, {'type': 'session', 'session_id': 's1', 'confirmed': True})
    record(env, {'type': 'process', 'identity': CHILD})
    before = read(env)
    receipt = finish(env, reply(report(status)))
    row = read(env)
    assert receipt['state'] == row.state == 'verifying' and receipt['reportStatus'] == status
    assert row.version == before.version + 1 and row.error == '' and row.retry_at is None
    assert row.outputs_json['accepted'] is False and row.outputs_json['report']['status'] == status
    assert row.input_json == before.input_json and row.input_json['text'].endswith('尾部约束')
    assert row.session_json['lastChild'] == CHILD and row.session_json['sessionId'] == 's1'
    assert row.attempts_json[-1]['outcome'] == 'reported' and row.attempts_json[-1]['endedAt'] == 100.0


@pytest.mark.parametrize('native,error', [
    ({'ok': False, 'text': '', 'error': 'timeout'}, 'timeout'),
    (reply('我已经完成了任务。'), 'invalid_report'),
    (reply(report(), permission_denials=['Bash']), 'permission_denied')])
def test_failure_denials_or_invalid_report_go_to_retry_wait(env, native, error):
    receipt = finish(env, native)
    row = read(env)
    assert receipt['state'] == row.state == 'retry_wait' and row.error == error
    assert row.retry_at == 100.0 + attempt_state.retry_backoff(1) and row.outputs_json == {}
    assert row.attempts_json[-1]['error'] == error and row.attempts_json[-1]['outcome'] == 'failed'


def test_unknown_external_receipt_is_journaled_and_gated(env):
    receipts = [{'operationId': 'pay', 'kind': 'external', 'status': 'unknown', 'evidence': 'timeout'},
                {'operationId': 'edit', 'kind': 'local', 'status': 'succeeded', 'evidence': 'diff'}]
    receipt = finish(env, reply(report(receipts=receipts)))
    row = read(env)
    assert row.state == 'retry_wait' and row.error == 'external_outcome_unknown'
    assert [op['operationId'] for op in receipt['unresolved']] == ['pay']
    assert [(c['operationId'], c['phase']) for c in row.checkpoints_json] == [('pay', 'unknown'), ('edit', 'receipt')]
    from backend.core.task_pool.worker import recovery_decision
    assert recovery_decision(row, is_alive=lambda i: False)['action'] == 'attention'


@pytest.mark.parametrize('change', ['nonce', 'cancel'])
def test_late_or_cancelled_result_is_refused_and_writes_nothing(env, change):
    if change == 'cancel':
        with Session(env[0]) as session:
            row = session.get(TaskPoolItem, 't1')
            row.state = 'cancelled'
            session.add(row)
            session.commit()
    before = read(env)
    with pytest.raises(AttemptFenced):
        finish(env, reply(report()), nonce='old' if change == 'nonce' else 'n1')
    after = read(env)
    assert (after.version, after.state, after.outputs_json, after.attempts_json) == \
        (before.version, before.state, before.outputs_json, before.attempts_json)


# ---------------------------------------------------------------- start / checkpoints

from backend.core.task_pool.attempt_state import record_checkpoint, start_attempt
from backend.core.task_pool.worker import recovery_decision

WORKER_ID = {'pid': 4321, 'created': 77.0}


def attach_job(env, job='job-1', **extra):
    with Session(env[0]) as session:
        row = session.get(TaskPoolItem, 't1')
        row.session_json = {**row.session_json, 'jobId': job, 'sessionId': 'old', 'previousSessionIds': ['p0'], **extra}
        session.add(row)
        session.commit()


def start(env, job='job-1', worker=WORKER_ID, nonce='n1'):
    return start_attempt('t1', 1, nonce, job, db_engine=env[0], lock_root=env[1], worker_identity=worker, now=5.0)


def cp(env, op, **kw):
    kw.setdefault('kind', 'external')
    return record_checkpoint('t1', 1, kw.pop('nonce', 'n1'), op, db_engine=env[0], lock_root=env[1], now=9.0, **kw)


def test_start_binds_job_and_worker_identity_idempotently_without_version_bump(env):
    attach_job(env)
    version = read(env).version
    task = start(env)
    s = task.session_json
    assert s['worker'] == WORKER_ID and s['workerStartedAt'] == 5.0 and s['phase'] == 'preparing'
    assert s['sessionId'] == 'old' and s['previousSessionIds'] == ['p0'] and task.version == version
    assert task.attempts_json[-1]['jobId'] == 'job-1'
    assert start(env).session_json == s  # same worker again: no change
    with pytest.raises(AttemptFenced):
        start(env, worker={'pid': 999, 'created': 1.0})


@pytest.mark.parametrize('case', ['wrong_job', 'no_job', 'old_nonce', 'cancel'])
def test_start_refuses_wrong_job_old_nonce_or_cancel(env, case):
    attach_job(env, **({'cancelRequestedAt': 1.0} if case == 'cancel' else {}))
    if case == 'no_job':
        attach_job(env, job='')
    before = read(env).session_json
    with pytest.raises(AttemptFenced):
        start(env, job='job-2' if case == 'wrong_job' else '' if case == 'no_job' else 'job-1',
              nonce='old' if case == 'old_nonce' else 'n1')
    assert read(env).session_json == before


def test_intent_then_receipt_and_duplicates_are_idempotent_with_stable_version(env):
    version = read(env).version
    assert cp(env, 'deploy', phase='intent') == {'operationId': 'deploy', 'kind': 'external', 'state': 'intent',
                                                 'allowed': True, 'appended': True, 'pending': True}
    second = cp(env, 'deploy', phase='intent')
    assert second['allowed'] is False and second['appended'] is False  # no second external write
    assert cp(env, 'deploy', phase='receipt', status='succeeded', evidence='HTTP 200 id=7')['state'] == 'succeeded'
    assert cp(env, 'deploy', phase='receipt', status='succeeded')['appended'] is False
    assert cp(env, 'deploy', phase='intent')['allowed'] is False
    assert cp(env, 'edit', kind='local', phase='intent')['allowed'] is True
    assert cp(env, 'edit', kind='local', phase='intent') | {} == {'operationId': 'edit', 'kind': 'local',
        'state': 'intent', 'allowed': True, 'appended': False, 'pending': True}
    row = read(env)
    assert row.version == version and len(row.checkpoints_json) == 3
    assert 'nonce' not in str(cp(env, 'edit', kind='local', phase='receipt', status='failed'))


def test_unknown_external_outcome_stays_blocked_for_recovery(env):
    cp(env, 'pay', phase='intent')
    cp(env, 'pay', phase='unknown', evidence='timeout')
    assert cp(env, 'pay', phase='unknown')['appended'] is False
    row = read(env)
    row.session_json = {**row.session_json, 'stopConfirmedAt': 1.0}
    row.plan_json = {'recoveryPolicy': 'local_reversible'}
    decision = recovery_decision(row, is_alive=lambda i: False)
    assert decision['reason'] == 'external_outcome_unknown' and decision['operations'][0]['operationId'] == 'pay'


def test_no_downgrade_and_no_kind_laundering(env):
    cp(env, 'mail', phase='receipt', status='succeeded')
    for kw in ({'phase': 'receipt', 'status': 'failed'}, {'phase': 'unknown'}):
        with pytest.raises(ValueError):
            cp(env, 'mail', **kw)
    with pytest.raises(ValueError):
        cp(env, 'mail', kind='local', phase='receipt', status='succeeded')


def test_bounds_and_fence(env, monkeypatch):
    for kw in ({'phase': 'receipt'}, {'phase': 'done'}, {'kind': 'remote', 'phase': 'intent'},
               {'phase': 'intent', 'evidence': 'x' * 4001}):
        with pytest.raises(ValueError):
            cp(env, 'op', **kw)
    with pytest.raises(ValueError):
        cp(env, 'bad id!', phase='intent')
    monkeypatch.setattr(attempt_state, 'MAX_CHECKPOINTS', 2)
    cp(env, 'a', phase='intent')
    cp(env, 'b', phase='intent')
    with pytest.raises(ValueError):
        cp(env, 'c', phase='intent')
    assert [c['operationId'] for c in read(env).checkpoints_json] == ['a', 'b']
    with pytest.raises(AttemptFenced):
        cp(env, 'a', phase='receipt', status='failed', nonce='old')


# ---------------------------------------------------------------- shared journal rule / phases

def test_final_report_cannot_launder_kind_or_downgrade_receipt(env):
    cp(env, 'pay', phase='intent')
    cp(env, 'mail', kind='local', phase='receipt', status='succeeded')
    before = read(env).checkpoints_json
    for receipts in ([{'operationId': 'pay', 'kind': 'local', 'status': 'succeeded'}],
                     [{'operationId': 'mail', 'kind': 'local', 'status': 'failed'}],
                     [{'operationId': 'mail', 'kind': 'local', 'status': 'unknown'}]):
        with Session(env[0]) as session:  # reset to running for each reply
            row = session.get(TaskPoolItem, 't1')
            row.state = 'running'
            session.add(row)
            session.commit()
        result = finish(env, reply(report(receipts=receipts)))
        row = read(env)
        assert result['state'] == 'retry_wait' and result['error'] == 'invalid_report'
        assert row.checkpoints_json == before and not (row.outputs_json or {}).get('report')
        assert '回执冲突' in row.attempts_json[-1]['reportError']


def test_report_receipt_resolves_intent_through_shared_rule(env):
    cp(env, 'pay', phase='intent')
    result = finish(env, reply(report(receipts=[{'operationId': 'pay', 'kind': 'external', 'status': 'succeeded'}])))
    assert result['state'] == 'verifying' and result['unresolved'] == []
    assert read(env).checkpoints_json[-1] | {'at': 0} == {
        'operationId': 'pay', 'kind': 'external', 'phase': 'receipt', 'status': 'succeeded', 'evidence': '',
        'attempt': 1, 'at': 0, 'source': 'report'}


def test_launch_phase_events_persist_without_version_bump(env):
    version = read(env).version
    record(env, {'type': 'phase', 'phase': 'launching'}, now=1.0)
    assert read(env).session_json['phase'] == 'launching' and read(env).session_json['launchingAt'] == 1.0
    record(env, {'type': 'phase', 'phase': 'bogus'}, now=1.5)
    assert read(env).session_json['phase'] == 'launching'
    record(env, {'type': 'process', 'identity': CHILD}, now=2.0)
    assert read(env).session_json['phase'] == 'executing'
    record(env, {'type': 'process', 'identity': {}}, now=3.0, is_alive=lambda i: True)
    assert read(env).session_json['phase'] == 'executing'
    record(env, {'type': 'process', 'identity': {}}, now=4.0, is_alive=lambda i: False)
    row = read(env)
    assert row.session_json['phase'] == 'native_stopped' and row.session_json['stopConfirmedAt'] == 4.0
    assert row.version == version
