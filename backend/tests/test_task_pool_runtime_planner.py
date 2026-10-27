import json
import os
from pathlib import Path

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from backend.core.task_pool import planner, store
from backend.core.task_pool.proposals import validate_proposal
from backend.models import TaskPlannerSetting


@pytest.fixture
def db():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / 'ws'
    (root / 'src').mkdir(parents=True)
    (root / 'src' / 'app.py').write_bytes(b'print("hi")\n')
    (tmp_path / 'secret.txt').write_text('outside', encoding='utf-8')
    return root


def submit(db, workspace, key, text, **kwargs):
    request = {'text': text, 'image': 'data:image/png;base64,' + 'A' * 50}
    task = store.stage_submission(db, owner_id=1, submission_key=key, executor='cc', title=text[:20],
                                  request=request, workspace=str(workspace), **kwargs)
    db.commit()
    return task


def proposal(task_id, action='execute', confidence='high'):
    return {'confidence': confidence, 'decisions': [{
        'taskId': task_id, 'action': action, 'reason': 'r', 'dependsOn': [], 'resources': [],
        'instructions': 'do it', 'acceptance': 'tests pass', 'subtasks': [], 'summary': '', 'details': ''}]}


def fake_native(reply, calls):
    def run(application, prompt, **kwargs):
        calls.append({'application': application, 'prompt': prompt, **kwargs})
        kwargs['on_event']({'type': 'session', 'session_id': 'planner-session', 'confirmed': True})
        kwargs['on_event']({'type': 'process', 'identity': {'pid': 7, 'created': 1.0}})
        kwargs['on_event']({'type': 'process', 'identity': {}})
        base = {'ok': True, 'session_id': 'planner-session', 'error': '', 'permission_denials': []}
        return {**base, 'text': reply} if isinstance(reply, str) else {**base, **reply}
    return run


def test_default_cc_runs_read_only_native_planner_with_snapshot_artifacts(db, workspace, tmp_path):
    task = submit(db, workspace, 'k1', '完整的问题：请修复 src/app.py 的输出')
    snapshot = planner.build_snapshot(db, 1)
    calls = []
    reply = 'thinking...\n```json\n' + json.dumps(proposal(task.id)) + '\n```'
    result = planner.run_planner(snapshot, planner.PlannerConfig(), artifact_dir=tmp_path / 'art',
                                 native_runner=fake_native(reply, calls))
    call = calls[0]
    assert result.ok and result.proposal['decisions'][0]['taskId'] == task.id and not result.uncertain
    assert call['application'] == 'claude' and call['tool_profile'] == 'read_only'
    assert Path(call['directory']) == Path(os.path.realpath(workspace))
    assert Path(os.path.realpath(tmp_path / 'art')) in call['read_dirs']
    assert str(tmp_path / 'art' / 'snapshot.json') in call['prompt'] and task.id in call['prompt']
    saved = json.loads((tmp_path / 'art' / 'tasks' / f'{task.id}.json').read_text(encoding='utf-8'))
    assert saved['input']['text'] == '完整的问题：请修复 src/app.py 的输出'
    assert saved['input']['image'].startswith('[inline data omitted: image/png')
    assert result.session_id == 'planner-session' and result.process == {'pid': 7, 'created': 1.0}
    assert result.versions == {task.id: task.version} and result.budget['wallEnforcedBy'] == 'native_runner'


def test_codex_backend_maps_to_codex_read_only_without_add_dirs(db, workspace, tmp_path):
    task = submit(db, workspace, 'k1', 'q')
    calls = []
    result = planner.run_planner(planner.build_snapshot(db, 1), planner.PlannerConfig(backend='codex'),
                                 artifact_dir=tmp_path / 'art',
                                 native_runner=fake_native(json.dumps(proposal(task.id)), calls))
    assert result.ok and calls[0]['application'] == 'codex'
    assert calls[0]['tool_profile'] == 'read_only' and calls[0]['read_dirs'] == ()


def test_config_from_settings_and_unknown_backend():
    row = TaskPlannerSetting(owner_id=1, backend='ollama', ollama_model='qwen3:8b')
    config = planner.PlannerConfig.from_settings(row, max_steps=3)
    assert (config.backend, config.ollama_model, config.max_steps) == ('ollama', 'qwen3:8b', 3)
    assert config.budget()['wallEnforcedBy'] == 'supervisor'
    assert config.budget()['hardDeadlineSeconds'] > config.timeout_seconds
    with pytest.raises(ValueError):
        planner.PlannerConfig(backend='ds')


@pytest.mark.parametrize('text', ['no json here', '{"decisions": []}', '{"decisions": "x", "confidence": "high"}'])
def test_invalid_replies_raise(text):
    with pytest.raises(ValueError):
        planner.parse_proposal(text)


def test_native_failure_and_invalid_reply_are_errors_without_proposal(db, workspace, tmp_path):
    submit(db, workspace, 'k1', 'q')
    snapshot = planner.build_snapshot(db, 1)
    failed = planner.run_planner(snapshot, planner.PlannerConfig(), artifact_dir=tmp_path / 'a',
                                 native_runner=fake_native({'ok': False, 'text': '', 'error': 'timeout'}, []))
    assert not failed.ok and failed.error == 'native_error: timeout' and failed.proposal is None
    invalid = planner.run_planner(snapshot, planner.PlannerConfig(), artifact_dir=tmp_path / 'b',
                                  native_runner=fake_native('I am done.', []))
    assert not invalid.ok and invalid.error.startswith('invalid_proposal') and invalid.excerpt == 'I am done.'


def test_low_confidence_is_uncertain_and_validation_turns_it_into_attention(db, workspace, tmp_path):
    task = submit(db, workspace, 'k1', 'q')
    snapshot = planner.build_snapshot(db, 1)
    result = planner.run_planner(snapshot, planner.PlannerConfig(), artifact_dir=tmp_path / 'a',
                                 native_runner=fake_native(json.dumps(proposal(task.id, confidence='low')), []))
    assert result.ok and result.uncertain
    accepted, rejected, _ = validate_proposal(result.proposal, pool=snapshot['pool'], targets=result.targets,
                                              snapshot=result.versions)
    assert accepted == [] and task.id in rejected


def test_snapshot_versions_make_a_late_reply_stale(db, workspace):
    task = submit(db, workspace, 'k1', 'q')
    snapshot = planner.build_snapshot(db, 1)
    store.transition(db, task, event='edited', plan_json={'reason': 'owner edit'})
    db.commit()
    current = planner.build_snapshot(db, 1)
    accepted, rejected, ignored = validate_proposal(proposal(task.id), pool=current['pool'],
                                                    targets=current['targets'], snapshot=snapshot['versions'])
    assert accepted == [] and rejected == {} and ignored == [{'taskId': task.id, 'reason': 'stale'}]


def test_snapshot_keeps_accepted_receipts_and_conversation_context(db, workspace):
    prior = submit(db, workspace, 'k0', 'earlier question', conversation_id='conv')
    store.transition(db, prior, state='completed',
                     outputs_json={'summary': 'done', 'receipts': [{'kind': 'diff', 'path': 'x'}]})
    other = submit(db, workspace, 'k9', 'unrelated', conversation_id='other')
    task = submit(db, workspace, 'k1', 'follow up', conversation_id='conv')
    snapshot = planner.build_snapshot(db, 1, [task.id])
    assert snapshot['targets'] == {task.id: 'planning'}
    assert snapshot['tasks'][prior.id]['outputs']['receipts'] == [{'kind': 'diff', 'path': 'x'}]
    assert snapshot['tasks'][prior.id]['state'] == 'completed'
    assert other.id not in snapshot['tasks'] and [q['id'] for q in snapshot['queue']] == [other.id]
    assert set(snapshot['pool']) == {prior.id, other.id, task.id}


def ollama_snapshot(db, workspace, tmp_path):
    task = submit(db, workspace, 'k1', 'q')
    snapshot = planner.build_snapshot(db, 1)
    planner.write_artifacts(snapshot, tmp_path / 'art')
    return task, snapshot


def test_ollama_read_tools_stay_inside_authorized_roots(db, workspace, tmp_path):
    task, snapshot = ollama_snapshot(db, workspace, tmp_path)
    config = planner.PlannerConfig(backend='ollama', ollama_model='m')
    tools = planner.ReadTools(snapshot, planner.authorized_roots(snapshot, tmp_path / 'art'), config)
    assert tools.run({'tool': 'read_file', 'path': 'src/app.py'})['content'] == 'print("hi")\n'
    assert tools.run({'tool': 'read_file', 'path': str(tmp_path / 'art' / 'snapshot.json')})['ok']
    assert json.loads(tools.run({'tool': 'read_task', 'taskId': task.id})['content'])['id'] == task.id
    for path in ['../secret.txt', str(tmp_path / 'secret.txt'), 'src/../../secret.txt']:
        assert tools.run({'tool': 'read_file', 'path': path}) == {'ok': False, 'error': '路径不在授权目录内'}
    assert not tools.run({'tool': 'bash', 'command': 'rm -rf /'})['ok']
    try:
        (workspace / 'link.txt').symlink_to(tmp_path / 'secret.txt')
    except OSError:
        pytest.skip('symlinks unavailable')
    assert tools.run({'tool': 'read_file', 'path': 'link.txt'})['error'] == '路径不在授权目录内'


def test_ollama_read_byte_budget_is_capped(db, workspace, tmp_path):
    _, snapshot = ollama_snapshot(db, workspace, tmp_path)
    (workspace / 'big.txt').write_text('x' * 5000, encoding='utf-8')
    config = planner.PlannerConfig(backend='ollama', ollama_model='m', max_file_bytes=3000, max_read_bytes=4000)
    tools = planner.ReadTools(snapshot, planner.authorized_roots(snapshot, tmp_path / 'art'), config)
    assert len(tools.run({'tool': 'read_file', 'path': 'big.txt'})['content']) == 3000
    assert len(tools.run({'tool': 'read_file', 'path': 'big.txt', 'offset': 3000})['content']) == 1000
    assert not tools.run({'tool': 'read_file', 'path': 'big.txt'})['ok']


def test_ollama_loop_executes_tools_then_accepts_final_proposal(db, workspace, tmp_path):
    task, snapshot = ollama_snapshot(db, workspace, tmp_path)
    replies = [{'tool': 'read_file', 'path': 'src/app.py'}, {'tool': 'final', 'proposal': proposal(task.id)}]
    calls = []

    def chat(**kwargs):
        calls.append(kwargs)
        return {'content': json.dumps(replies[len(calls) - 1]), 'model': 'm'}

    result = planner.run_planner(snapshot, planner.PlannerConfig(backend='ollama', ollama_model='m'),
                                 artifact_dir=tmp_path / 'art', chat=chat,
                                 native_runner=lambda *a, **k: pytest.fail('no native call'))
    assert result.ok and result.proposal['decisions'][0]['taskId'] == task.id
    assert result.steps == [{'tool': 'read_file', 'arg': 'src/app.py', 'ok': True, 'chars': 12, 'truncated': False}]
    assert all(c['provider_id'] == 'ollama' and 'tools' not in c and 'tool_choice' not in c for c in calls)
    assert 'print(\\"hi\\")' in calls[1]['messages'][-1]['content']


def test_ollama_budgets_and_errors_never_fall_back(db, workspace, tmp_path):
    _, snapshot = ollama_snapshot(db, workspace, tmp_path)

    def no_native(*args, **kwargs):
        pytest.fail('no paid fallback')

    calls = []

    def looping(**kwargs):
        calls.append(kwargs)
        return {'content': json.dumps({'tool': 'read_task', 'taskId': 'nope'})}

    config = planner.PlannerConfig(backend='ollama', ollama_model='m', max_steps=3)
    result = planner.run_planner(snapshot, config, artifact_dir=tmp_path / 'a', chat=looping, native_runner=no_native)
    assert result.error == 'planner_step_budget_exhausted' and len(calls) == 3

    now = [0.0]

    def slow(**kwargs):
        assert kwargs['timeout_seconds'] <= 100 - now[0]
        now[0] += 60
        return {'content': json.dumps({'tool': 'read_task', 'taskId': 'nope'})}

    config = planner.PlannerConfig(backend='ollama', ollama_model='m', timeout_seconds=100, max_steps=10)
    result = planner.run_planner(snapshot, config, artifact_dir=tmp_path / 'b', chat=slow, clock=lambda: now[0])
    assert result.error == 'planner_deadline_exceeded' and not result.ok

    def broken(**kwargs):
        raise RuntimeError('connection refused')

    result = planner.run_planner(snapshot, planner.PlannerConfig(backend='ollama', ollama_model='m'),
                                 artifact_dir=tmp_path / 'c', chat=broken, native_runner=no_native)
    assert result.error.startswith('provider_error: RuntimeError') and result.proposal is None

    result = planner.run_planner(snapshot, planner.PlannerConfig(backend='ollama'), artifact_dir=tmp_path / 'd',
                                 chat=lambda **k: pytest.fail('no call'), native_runner=no_native,
                                 ollama_default=lambda: '')
    assert result.error == 'ollama_model_missing'
