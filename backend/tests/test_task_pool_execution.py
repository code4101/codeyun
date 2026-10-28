import inspect
import json
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from backend.core.jobs.local_runtime import LocalJobCancelledError, get_local_job_spec
from backend.core.task_pool import store
from backend.core.task_pool.execution import run_attempt_job
from backend.core.task_pool.worker import recovery_decision
from backend.models import TaskPoolItem, User

GONE = {'pid': 4_000_001, 'created': 1.0}
REPORT = {'status': 'completed', 'summary': 'ok', 'details': 'd', 'artifacts': [], 'receipts': []}


class Ctx:
    def __init__(self, engine, cancelled=False):
        self.run_id, self.db_engine, self.cancelled = 'job-1', engine, cancelled

    def raise_if_cancelled(self):
        if self.cancelled:
            raise LocalJobCancelledError('cancel')

    def heartbeat(self, **kw):
        pass


@pytest.fixture
def engine(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'pool.db'}", connect_args={'check_same_thread': False})
    SQLModel.metadata.create_all(engine, tables=[User.__table__, *(m.__table__ for m in store.TABLES)])
    with Session(engine) as session:
        session.add(User(id=1, username='admin', hashed_password='x', is_superuser=True))
        session.add(TaskPoolItem(id='p0', owner_id=1, root_id='p0', state='failed', title='prior',
                                 input_json={'text': '先前的问题'}, error='PRIOR_FAILURE_X'))
        request = {'text': '完整的根问题全文', 'context': {'priorTaskIds': ['p0']}}
        session.add(TaskPoolItem(id='r1', owner_id=1, root_id='r1', state='waiting', input_json=request,
                                 input_hash=store.digest(request)))
        sub = {'text': '子任务输入', 'instructions': '做事'}
        session.add(TaskPoolItem(id='t1', owner_id=1, root_id='r1', state='running', attempt_count=1, executor='cc',
                                 input_json=sub, input_hash=store.digest(sub), deadline_at=9e12,
                                 session_json={'attempt': 1, 'nonce': 'n1', 'mode': 'fresh', 'jobId': 'job-1',
                                               'sessionId': ''},
                                 attempts_json=[{'n': 1, 'mode': 'fresh', 'sessionId': ''}]))
        session.commit()
    yield engine
    engine.dispose()


def read(engine, task='t1'):
    with Session(engine) as session:
        row = session.get(TaskPoolItem, task)
        session.expunge(row)
        return row


def patch(engine, **values):
    with Session(engine) as session:
        row = session.get(TaskPoolItem, 't1')
        for key, value in values.items():
            setattr(row, key, value)
        session.add(row)
        session.commit()


class FakeNative:
    def __init__(self, engine, reply=None):
        self.engine, self.calls, self.phases = engine, [], []
        self.reply = reply or {'ok': True, 'text': json.dumps(REPORT), 'permission_denials': []}

    def __call__(self, application, prompt, **kw):
        self.calls.append({'application': application, 'prompt': prompt, **kw})
        self.phases.append(read(self.engine).session_json.get('phase'))
        kw['on_event']({'type': 'session', 'session_id': 'sess-new', 'confirmed': True})
        kw['on_event']({'type': 'process', 'identity': GONE})
        self.phases.append(read(self.engine).session_json.get('phase'))
        kw['on_event']({'type': 'progress', 'text': 'working'})
        kw['on_event']({'type': 'process', 'identity': {}})
        return self.reply


def run(engine, tmp_path, native, payload=None, **kw):
    payload = payload or {'taskId': 't1', 'attempt': 1, 'nonce': 'n1', 'mode': 'fresh'}
    return run_attempt_job(kw.pop('ctx', Ctx(engine)), payload, native_runner=native,
                           artifact_root=tmp_path / 'art', lock_root=tmp_path / 'locks')


def test_full_flow_binds_job_passes_context_and_ends_verifying_only(engine, tmp_path):
    native = FakeNative(engine)
    receipt = run(engine, tmp_path, native)
    row = read(engine)
    assert receipt['state'] == 'verifying' == row.state and row.outputs_json['accepted'] is False
    assert row.session_json['jobId'] == 'job-1' and row.session_json['worker']['pid']
    assert native.phases == ['launching', 'executing'] and row.session_json['phase'] == 'native_stopped'
    assert row.session_json['progress'] == 'working' and row.session_json['sessionId'] == 'sess-new'
    call = native.calls[0]
    assert call['application'] == 'claude' and call['session_id'] == '' and call['resume'] is False
    assert 0 < call['timeout'] <= 3600 and 'n1' not in call['prompt'] and 'checkpoint --manifest' in call['prompt']
    art = tmp_path / 'art' / '1' / 't1' / 'attempt-1'
    assert json.loads((art / 'authority.json').read_text('utf-8')) == {'taskId': 't1', 'attempt': 1, 'nonce': 'n1'}
    ctx = (art / 'context.json').read_text('utf-8')
    assert '完整的根问题全文' in ctx and 'PRIOR_FAILURE_X' in ctx and '子任务输入' in (art / 'question.md').read_text('utf-8')


@pytest.mark.parametrize('mode', ['resume', 'handoff'])
def test_resume_and_handoff_pass_real_session_args(engine, tmp_path, mode):
    patch(engine, session_json={'attempt': 1, 'nonce': 'n1', 'mode': mode, 'jobId': 'job-1', 'sessionId': 's-old',
                                'sessionConfirmed': True})
    native = FakeNative(engine)
    run(engine, tmp_path, native, {'taskId': 't1', 'attempt': 1, 'nonce': 'n1', 'mode': mode})
    call = native.calls[0]
    assert (call['session_id'], call['resume']) == (('s-old', True) if mode == 'resume' else ('', False))
    assert mode == 'resume' or '接手者' in call['prompt']


def test_stale_nonce_or_cancel_never_spawns_or_overwrites(engine, tmp_path):
    before = read(engine)
    native = FakeNative(engine)
    assert run(engine, tmp_path, native, {'taskId': 't1', 'attempt': 1, 'nonce': 'old'})['outcome'] == 'fenced'
    with pytest.raises(LocalJobCancelledError):
        run(engine, tmp_path, native, ctx=Ctx(engine, cancelled=True))
    after = read(engine)
    assert native.calls == [] and (after.state, after.version, after.session_json) == (
        before.state, before.version, before.session_json)


def test_changed_input_is_permanent_invalid_input_without_spawn(engine, tmp_path):
    patch(engine, input_json={'text': '被篡改'})
    native = FakeNative(engine)
    receipt = run(engine, tmp_path, native)
    assert native.calls == [] and receipt['state'] == 'retry_wait' and receipt['error'] == 'invalid_input'


def test_launching_without_child_needs_attention_even_with_dead_worker(engine):
    patch(engine, state='retry_wait', plan_json={'recoveryPolicy': 'local_reversible'},
          session_json={'attempt': 1, 'nonce': 'n1', 'worker': GONE, 'workerStartedAt': 1.0, 'phase': 'launching'})
    decision = recovery_decision(read(engine), is_alive=lambda i: False)
    assert decision['action'] == 'attention' and decision['reason'] == 'stop_unproven'


def test_runner_arguments_satisfy_real_native_signature_and_command_builder(engine, tmp_path, monkeypatch):
    from backend.core.agents import native
    monkeypatch.setattr(native, 'cli_command', lambda application, args, env: ([application, *args], env))
    argv = []

    def runner(application, prompt, **kw):
        bound = inspect.signature(native.run_native_agent).bind(application, prompt, **kw)
        bound.apply_defaults()
        a = bound.arguments
        argv.extend(native.native_command(a['application'], session_id=a['session_id'] or 'sess', resume=a['resume'],
                                          prompt_path=tmp_path / 'p.md', directory=Path(a['directory']),
                                          tool_profile=a['tool_profile'], read_dirs=tuple(a['read_dirs']))[0])
        return {'ok': True, 'text': json.dumps(REPORT), 'permission_denials': []}
    assert run(engine, tmp_path, runner)['state'] == 'verifying'
    assert {'Edit', 'Write', 'Bash'} <= set(argv) and '--tools' not in argv and '--add-dir' not in argv


def test_registry_exposes_internal_attempt_job():
    spec = get_local_job_spec('task-pool.attempt')
    assert spec.user_submittable is False
    assert spec.resource_key({'taskId': 't1', 'attempt': 2}) == 'resource:task-pool:t1:2'


@pytest.mark.parametrize('chat, expected', [({'mode': 'resume', 'sessionId': 'sess-chat'}, ('sess-chat', True)),
                                            ({'mode': 'new', 'previousSessionId': 'sess-chat'}, ('', False))])
def test_conversation_followup_resumes_only_in_resume_mode(engine, tmp_path, chat, expected):
    request = {'text': '追问', 'context': {'session': chat, 'priorTaskIds': ['p0']}}
    patch(engine, kind='submission', root_id='t1', input_json=request, input_hash=store.digest(request))
    native = FakeNative(engine)
    run(engine, tmp_path, native)
    call = native.calls[0]
    assert (call['session_id'], call['resume']) == expected
    # A resumed session already holds earlier rounds; prior task summaries are not resent.
    ctx = (tmp_path / 'art' / '1' / 't1' / 'attempt-1' / 'context.json').read_text('utf-8')
    assert ('PRIOR_FAILURE_X' in ctx) is (chat['mode'] == 'new')
