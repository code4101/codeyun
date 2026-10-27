"""Engineering auto-recovery of PG agent tasks: bounded, same-session, cooled down."""
import json
from types import SimpleNamespace

import pytest

from backend.core.agents import native
from backend.core.project_graph import agent_tasks as tasks
from backend.tests.test_project_graph_files import library  # noqa: F401 (fixture)
from backend.tests.test_project_graph_agents import agent_library, create_question  # noqa: F401

COMPLETED = '{"outcome":"completed","summary":"done"}'


@pytest.mark.parametrize('error', ['invalid_reply', 'missing_final', 'incomplete'])
def test_report_and_incomplete_resume_same_session_and_never_replace_it(error):
    task = {'sessionId': 'original', 'retryCount': 0, 'generation': 0}
    for attempt in range(tasks.SAME_SESSION_LIMIT):
        task['retryCount'] = attempt
        assert tasks.recovery_action(task, error) == 'resume'
    task['retryCount'] = tasks.SAME_SESSION_LIMIT
    assert tasks.recovery_action(task, error) == 'block'
    # No confirmed session at all: one fresh handoff is the only option.
    assert tasks.recovery_action({'sessionId': '', 'retryCount': 0, 'generation': 0}, error) == 'replace'


@pytest.mark.parametrize('error', ['blocked', 'permission_denied', 'authentication_error', 'missing_cli',
                                   'configuration_error', 'something_unknown', '回写未完成：403'])
def test_real_obstacles_and_unknown_errors_block_without_cooldown(error):
    task = {'sessionId': 'original', 'retryCount': 0, 'generation': 0}
    assert tasks.recovery_action(task, error) == 'block'
    assert tasks.cooldown_changes(task, error, 100) == {'recoverAt': None}


def test_transient_error_variants_are_normalized():
    assert tasks.error_kind('transport_error:ConnectionResetError') == 'transport_error'
    assert tasks.error_kind('worker_error:KeyError') == 'worker_error'
    assert tasks.error_kind('回写未完成：503') == 'writeback'
    assert tasks.recovery_action({'sessionId': 's', 'retryCount': 0}, 'transport_error:OSError') == 'resume'


def test_cooldown_rounds_are_bounded_and_grow():
    rounds = [tasks.cooldown_changes({'cooldownCount': n}, 'api_error', 0)['recoverAt']
              for n in range(len(tasks.COOLDOWN_SECONDS))]
    assert rounds == sorted(rounds) and rounds[0] >= 600
    assert tasks.cooldown_changes({'cooldownCount': len(tasks.COOLDOWN_SECONDS)}, 'api_error', 0) == {'recoverAt': None}


def legacy(error, **extra):
    return {'state': 'blocked', 'error': error, 'updatedAt': 1000.0, 'sessionId': 's', **extra}


def test_legacy_blocked_transient_task_cools_down_from_updated_at():
    plan = tasks.blocked_task_recovery(legacy('invalid_reply'), now=1000.0 + 60)
    assert plan == {'recoverable': True, 'due': False, 'at': 1000.0 + tasks.COOLDOWN_SECONDS[0],
                    'mode': 'report', 'reason': 'invalid_reply'}
    assert tasks.blocked_task_recovery(legacy('invalid_reply'), now=1e9)['due']
    assert tasks.blocked_task_recovery(legacy('worker_error:KeyError'), now=1e9)['mode'] == 'continue'
    assert tasks.blocked_task_recovery(legacy('回写未完成：502', replyBlocks=[{}]), now=1e9)['mode'] == 'writeback'


@pytest.mark.parametrize('task,kwargs,reason', [
    (legacy('blocked'), {}, 'hard_block'),
    (legacy('permission_denied'), {}, 'hard_block'),
    (legacy('原提问已改变'), {}, 'not_transient'),
    (legacy('api_error', recoverAt=None), {}, 'not_transient'),
    (legacy('api_error', supersededBy='b' * 32), {}, 'superseded'),
    (legacy('api_error'), {'question_current': False}, 'question_changed'),
    (legacy('api_error', cooldownCount=len(tasks.COOLDOWN_SECONDS)), {}, 'cooldown_exhausted'),
    ({**legacy('api_error'), 'state': 'conflict'}, {}, 'not_blocked'),
])
def test_superseded_changed_and_real_obstacles_are_never_rerun(task, kwargs, reason):
    plan = tasks.blocked_task_recovery(task, now=1e9, **kwargs)
    assert plan['reason'] == reason and not plan['recoverable'] and not plan['due']


def test_worker_crash_returns_to_bounded_recovery_then_cools_down():
    task = {'state': 'running', 'workerFaults': 0}
    for fault in range(1, tasks.WORKER_FAULT_LIMIT + 1):
        changes = tasks.worker_fault_changes(task, 'worker_error:KeyError', 0)
        assert changes['state'] == 'retry_wait' and changes['workerFaults'] == fault
        task['workerFaults'] = fault
    changes = tasks.worker_fault_changes(task, 'worker_error:KeyError', 0)
    assert changes['state'] == 'blocked' and changes['recoverAt'] == tasks.COOLDOWN_SECONDS[0]
    assert tasks.worker_fault_changes({'state': 'completed'}, 'worker_error:KeyError', 0) == {}


def result(text='', ok=True, error='', denials=()):
    return {'ok': ok, 'text': text, 'error': error, 'session_id': 's', 'permission_denials': list(denials)}


def test_assess_distinguishes_blocked_incomplete_and_incidental_denials():
    from backend.core.project_graph.agent_worker import assess_result
    assert assess_result(result(COMPLETED))[0] == ''
    assert assess_result(result('{"outcome":"blocked","summary":"needs login"}'))[0] == 'blocked'
    assert assess_result(result('{"outcome":"incomplete","summary":"half"}'))[0] == 'incomplete'
    assert assess_result(result('plan only, no JSON'))[0] == 'invalid_reply'
    assert assess_result(result(ok=False, error='missing_final'))[0] == 'missing_final'
    # Completed despite an earlier, worked-around denial: accepted and recorded.
    assert assess_result(result(COMPLETED, denials=['Bash']))[::2] == ('', ['Bash'])
    # Anything short of completion with a denial is a real permission obstacle.
    assert assess_result(result('{"outcome":"incomplete","summary":"x"}', denials=['Edit']))[0] == 'permission_denied'
    assert assess_result(result('no JSON', denials=['Edit']))[0] == 'permission_denied'


def fake_claude(monkeypatch, result_event):
    monkeypatch.setattr(native, 'native_command', lambda *args, **kwargs: (['fake'], {}))
    monkeypatch.setattr(native, 'process_identity', lambda pid: {'pid': pid, 'created': 1})
    class Process:
        pid, returncode = 42, 0
        def poll(self):
            return 0
    def launch(*args, **kwargs):
        kwargs['stdout'].write(json.dumps({'type': 'result', 'session_id': 'sid', **result_event}).encode() + b'\n')
        kwargs['stdout'].flush()
        return Process()
    monkeypatch.setattr(native, 'popen_service', launch)


def test_native_successful_turn_reports_denials_without_failing(tmp_path, monkeypatch):
    fake_claude(monkeypatch, {'result': COMPLETED, 'is_error': False,
                              'permission_denials': [{'tool_name': 'Bash', 'tool_input': {'command': 'secret'}}]})
    out = native.run_native_agent('claude', 'x', directory=tmp_path, log_directory=tmp_path / 'logs')
    assert out['ok'] and out['error'] == '' and out['permission_denials'] == ['Bash']
    assert 'secret' not in json.dumps(out)


def test_native_failed_turn_with_denials_stays_permission_denied(tmp_path, monkeypatch):
    fake_claude(monkeypatch, {'result': 'stopped', 'is_error': True, 'permission_denials': [{'tool_name': 'Edit'}]})
    out = native.run_native_agent('claude', 'x', directory=tmp_path, log_directory=tmp_path / 'logs')
    assert not out['ok'] and out['error'] == 'permission_denied'


@pytest.fixture
def worker_task(agent_library, monkeypatch):
    from backend.core.project_graph import agent_worker as worker
    (client, _, _), _ = agent_library
    doc, _ = create_question(client)
    client.put(f'/files/{doc}/ai-agent', json={'enabled': True})
    task_id = client.post(f'/files/{doc}/ai-agent/scan', json={}).json()['created'][0]
    clock = [1000.]
    monkeypatch.setattr(worker, 'time', SimpleNamespace(time=lambda: clock[0], sleep=lambda d: clock.__setitem__(0, clock[0] + d)))
    monkeypatch.setattr(worker, 'task_api', lambda *args, **kwargs: {})
    monkeypatch.setattr(worker, 'apply_saved_reply', lambda task: tasks.update_task(doc, task_id, state='completed'))
    return worker, doc, task_id, clock


def scripted(worker, monkeypatch, replies):
    calls = []
    def run(application, prompt, **kwargs):
        calls.append({'session': kwargs['session_id'], 'resume': kwargs['resume'], 'prompt': prompt})
        session = kwargs['session_id'] or 'original'
        kwargs['on_event']({'type': 'session', 'session_id': session, 'confirmed': True})
        reply = replies[min(len(calls), len(replies)) - 1]
        return {'ok': reply is not None, 'error': '' if reply else 'missing_final', 'text': reply or '',
                'session_id': session, 'permission_denials': []}
    monkeypatch.setattr(worker, 'run_native_agent', run)
    return calls


def test_invalid_report_is_repaired_in_the_same_session_from_saved_text(worker_task, monkeypatch):
    worker, doc, task_id, _ = worker_task
    calls = scripted(worker, monkeypatch, ['Edited the file; tests pass.', COMPLETED])
    worker.run_task(doc, task_id)
    assert len(calls) == 2
    assert calls[1]['session'] == 'original' and calls[1]['resume']
    assert '不要重做已完成的工作' in calls[1]['prompt'] and 'Edited the file; tests pass.' in calls[1]['prompt']
    assert tasks.get_task(doc, task_id)['state'] == 'completed'


def test_incomplete_keeps_structured_progress_and_continues_same_session(worker_task, monkeypatch):
    worker, doc, task_id, _ = worker_task
    calls = scripted(worker, monkeypatch, ['{"outcome":"incomplete","summary":"step 1 done","details":"step 2 left"}',
                                           COMPLETED])
    worker.run_task(doc, task_id)
    assert calls[1]['session'] == 'original' and calls[1]['resume']
    assert 'step 2 left' in calls[1]['prompt'] and 'incomplete' in calls[1]['prompt']
    assert tasks.get_task(doc, task_id)['state'] == 'completed'


def test_declared_blocker_stops_once_and_is_kept(worker_task, monkeypatch):
    worker, doc, task_id, _ = worker_task
    calls = scripted(worker, monkeypatch, ['{"outcome":"blocked","summary":"needs owner login"}'])
    worker.run_task(doc, task_id)
    task = tasks.get_task(doc, task_id)
    assert len(calls) == 1 and task['state'] == 'blocked' and task['error'] == 'blocked'
    assert task['lastReport']['summary'] == 'needs owner login' and task['recoverAt'] is None
    assert not tasks.blocked_task_recovery(task, now=1e12)['recoverable']


def test_exhausted_recovery_cools_down_then_requeues_same_session_once(worker_task, monkeypatch):
    worker, doc, task_id, clock = worker_task
    calls = scripted(worker, monkeypatch, [None])
    worker.run_task(doc, task_id)
    task = tasks.get_task(doc, task_id)
    assert len(calls) == 1 + tasks.SAME_SESSION_LIMIT
    assert {c['session'] for c in calls[1:]} == {'original'}
    assert task['state'] == 'blocked' and task['error'] == 'missing_final'
    assert task['recoverAt'] == pytest.approx(clock[0] + tasks.COOLDOWN_SECONDS[0])
    # Not before the cooldown, and never when the original @ has changed.
    assert tasks.requeue_blocked_task(doc, task_id, now=clock[0] + 1) is None
    later = task['recoverAt'] + 1
    assert tasks.requeue_blocked_task(doc, task_id, now=later, question_current=False) is None
    queued = tasks.requeue_blocked_task(doc, task_id, now=later)
    assert queued['state'] == 'queued' and queued['sessionId'] == 'original'
    assert queued['retryCount'] == 0 and queued['cooldownCount'] == 1 and queued['recoveryMode'] == 'report'
    assert tasks.requeue_blocked_task(doc, task_id, now=later) is None  # not blocked any more
    calls = scripted(worker, monkeypatch, [COMPLETED])
    worker.run_task(doc, task_id)
    assert calls[0]['session'] == 'original' and calls[0]['resume'] and '补齐最终 JSON 报告' in calls[0]['prompt']
    assert tasks.get_task(doc, task_id)['state'] == 'completed'


def test_worker_crash_is_recorded_as_bounded_retry_not_block(worker_task):
    worker, doc, task_id, _ = worker_task
    tasks.update_task(doc, task_id, state='running', sessionId='original')
    task = worker.record_worker_fault(doc, task_id, 'worker_error:RuntimeError')
    assert task['state'] == 'retry_wait' and task['state'] in tasks.ACTIVE and task['workerFaults'] == 1
    assert task['sessionId'] == 'original' and task['sessions'][-1]['error'] == 'worker_error:RuntimeError'
