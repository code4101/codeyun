import base64
import copy
import json
from pathlib import Path

import pytest

from backend.core.task_pool import store, worker
from backend.models import TaskPoolItem

PNG = 'data:image/png;base64,' + base64.b64encode(b'\x89PNG-bytes').decode()
WORKER = {'pid': 11, 'created': 100.0}
CHILD = {'pid': 22, 'created': 200.0}


def make_task(text='q', **kw):
    request = {'text': text, 'image': PNG}
    task = TaskPoolItem(owner_id=1, executor='cc', title='t', state='running', input_json=request,
                        input_hash=store.digest(request), workspace='C:/ws', attempt_count=1, **kw)
    task.root_id = task.id
    return task


def stopped(task, *, policy='local_reversible', error='timeout', session_id='s1', confirmed=True, **session):
    task.plan_json = {'instructions': '修复 bug', 'acceptance': '测试通过', 'recoveryPolicy': policy}
    task.attempts_json = [{'n': 1, 'mode': 'fresh', 'provider': 'claude', 'sessionId': session_id,
                           'sessionConfirmed': confirmed, 'error': error, 'outcome': 'failed'}]
    task.session_json = {'attempt': 1, 'mode': 'fresh', 'worker': WORKER, 'child': {}, 'lastChild': CHILD,
                         'sessionId': session_id, 'sessionConfirmed': confirmed, 'progress': '改了 a.py，测试一半',
                         **session}
    return task


def dead(identity):
    return False


def test_full_tail_and_context_go_to_artifacts_and_input_object_is_untouched(tmp_path):
    text = 'x' * 25_000 + '\n最后约束：不要修改 api.py'
    task = make_task(text, input_artifacts=[{'taskId': 'up', 'version': 3, 'inputHash': 'h',
                                             'outputs': {'summary': 'upstream done', 'accepted': True}}])
    before = copy.deepcopy(task.input_json)
    bundle = worker.prepare_attempt(task, artifact_dir=tmp_path, root_input={'text': 'root request'},
                                    context={'priorTaskIds': ['p1'], 'prior': [{'taskId': 'p1', 'summary': 'earlier'}]})
    assert task.input_json == before
    assert Path(bundle['files']['question']).read_text(encoding='utf-8').rstrip().endswith('不要修改 api.py')
    stored = json.loads(Path(bundle['files']['input']).read_text(encoding='utf-8'))
    assert stored['input']['text'] == text and stored['taskId'] == task.id and stored['executor'] == 'cc'
    attachment = Path(stored['input']['image']['attachment'])
    assert attachment.read_bytes() == b'\x89PNG-bytes'
    context = json.loads(Path(bundle['files']['context']).read_text(encoding='utf-8'))
    assert context['rootInput'] == {'text': 'root request'} and context['context']['prior'][0]['summary'] == 'earlier'
    assert context['inputArtifacts'][0]['outputs']['summary'] == 'upstream done'
    assert text not in bundle['prompt'] and len(bundle['prompt']) < 5000
    assert all(path in bundle['prompt'] for path in bundle['files'].values())
    assert '不得启动其他 agent' in bundle['prompt'] and '"receipts"' in bundle['prompt']
    assert bundle['application'] == 'claude' and bundle['mode'] == 'fresh'


def test_changed_input_is_refused(tmp_path):
    task = make_task()
    task.input_json = {**task.input_json, 'text': 'edited'}
    with pytest.raises(ValueError):
        worker.prepare_attempt(task, artifact_dir=tmp_path)


def test_handoff_recap_carries_actual_previous_work(tmp_path):
    task = stopped(make_task(), error='api_error')
    task.checkpoints_json = [{'operationId': 'op1', 'phase': 'receipt', 'kind': 'local', 'status': 'succeeded',
                              'evidence': 'a.py 已写入'}]
    task.outputs_json = {'partial': '半成品 diff'}
    bundle = worker.prepare_attempt(task, artifact_dir=tmp_path, mode='handoff')
    for fact in ('修复 bug', '测试通过', 's1', 'api_error', 'a.py 已写入', '改了 a.py，测试一半', '半成品 diff'):
        assert fact in bundle['prompt']
    assert bundle['resumeSessionId'] == '' and bundle['previousSessionIds'] == ['s1']
    assert json.loads(Path(bundle['files']['recap']).read_text(encoding='utf-8'))['mode'] == 'handoff'


def test_resume_uses_only_the_confirmed_matching_session(tmp_path):
    task = stopped(make_task())
    assert worker.prepare_attempt(task, artifact_dir=tmp_path, mode='resume')['resumeSessionId'] == 's1'
    mismatch = stopped(make_task(), error=worker.MISMATCH, observedSessionId='other')
    with pytest.raises(ValueError):
        worker.prepare_attempt(mismatch, artifact_dir=tmp_path / 'm', mode='resume')
    decision = worker.recovery_decision(mismatch, is_alive=dead)
    assert decision['action'] == 'handoff' and decision['sessionId'] == ''


def test_any_live_recorded_actor_waits_and_reused_pid_is_not_alive():
    task = stopped(make_task(), error='')
    task.session_json['progress'] = ''  # silence of a live actor is not failure
    decision = worker.recovery_decision(task, is_alive=lambda identity: identity == CHILD)
    assert decision['action'] == 'wait' and decision['alive'] == ['lastChild']
    import os
    import psutil
    me = {'pid': os.getpid(), 'created': psutil.Process().create_time()}
    assert worker.process_alive(me) and not worker.process_alive({**me, 'created': me['created'] - 3600})
    assert not worker.process_alive({})


def test_unproven_stop_permanent_errors_and_deadline_need_attention():
    unproven = stopped(make_task())
    unproven.session_json.update(worker={}, lastChild={})
    assert worker.recovery_decision(unproven, is_alive=dead)['reason'] == 'stop_unproven'
    assert worker.recovery_decision(stopped(make_task(), error='authentication_error'),
                                    is_alive=dead)['reason'] == 'authentication_error'
    late = stopped(make_task(deadline_at=50.0))
    assert worker.recovery_decision(late, now=60.0, is_alive=dead)['reason'] == 'deadline'


def test_manual_default_and_unknown_external_outcome_never_replay():
    task = stopped(make_task())
    task.plan_json.pop('recoveryPolicy')
    assert worker.recovery_decision(task, is_alive=dead)['reason'] == 'manual_recovery'
    external = stopped(make_task())
    external.checkpoints_json = [{'operationId': 'pay', 'phase': 'intent', 'kind': 'external'},
                                 {'operationId': 'pay', 'phase': 'unknown', 'kind': 'external'},
                                 {'operationId': 'mail', 'phase': 'intent', 'kind': 'external'},
                                 {'operationId': 'mail', 'phase': 'receipt', 'kind': 'external', 'status': 'failed'}]
    decision = worker.recovery_decision(external, is_alive=dead)
    assert decision['action'] == 'attention' and decision['reason'] == 'external_outcome_unknown'
    assert [op['operationId'] for op in decision['operations']] == ['pay']


def test_resume_then_handoff_then_exhausted_without_mutating_counters():
    task = stopped(make_task())
    snapshot = (task.resume_count, task.handoff_count, copy.deepcopy(task.session_json))
    assert worker.recovery_decision(task, is_alive=dead)['action'] == 'resume'
    assert worker.recovery_decision(task, is_alive=dead)['sessionId'] == 's1'
    assert (task.resume_count, task.handoff_count, task.session_json) == snapshot
    task.resume_count = task.resume_limit  # scheduler claimed two resumes
    assert worker.recovery_decision(task, is_alive=dead)['action'] == 'handoff'
    task.handoff_count = task.handoff_limit
    assert worker.recovery_decision(task, is_alive=dead)['reason'] == 'recovery_exhausted'


def submission(session):
    request = {'text': 'q', 'context': {'session': session}}
    task = TaskPoolItem(owner_id=1, executor='cc', kind='submission', title='t', state='running', input_json=request,
                        input_hash=store.digest(request), workspace='C:/ws', attempt_count=1)
    task.root_id = task.id
    return task


def test_conversation_followup_resumes_recorded_session(tmp_path):
    bundle = worker.prepare_attempt(submission({'mode': 'resume', 'sessionId': 'sess-1'}), artifact_dir=tmp_path)
    assert bundle['mode'] == 'fresh' and bundle['resumeSessionId'] == 'sess-1' and 'sess-1' in bundle['prompt']


def test_conversation_new_session_never_resumes(tmp_path):
    task = submission({'mode': 'new', 'previousSessionId': 'sess-1', 'reason': 'requested'})
    bundle = worker.prepare_attempt(task, artifact_dir=tmp_path)
    assert bundle['resumeSessionId'] == '' and 'sess-1' in bundle['prompt']
