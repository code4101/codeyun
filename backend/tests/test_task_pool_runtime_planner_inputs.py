import json
import os
import subprocess
import time

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from backend.core.task_pool import planner, store
from backend.models import TaskPoolItem

TAIL = '最后约束：绝对不要部署到生产环境'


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
    root.mkdir()
    (root / 'ok.txt').write_bytes(b'fine')
    return root


def submit(db, workspace, key, text, **kwargs):
    task = store.stage_submission(db, owner_id=1, submission_key=key, executor='cc', title=key,
                                  request={'text': text}, workspace=str(workspace), **kwargs)
    db.commit()
    return task


def test_new_targets_and_old_prerequisite_receipts_survive_large_history(db, workspace):
    base = time.time() - 10_000
    old = TaskPoolItem(owner_id=1, kind='submission', title='old', state='completed', workspace=str(workspace),
                       outputs_json={'summary': 'old done', 'receipts': [{'kind': 'diff', 'path': 'a.py'}]},
                       created_at=base - 1)
    old.root_id = old.id
    db.add(old)
    for n in range(5001):
        row = TaskPoolItem(owner_id=1, kind='submission', title=f'h{n}', state='completed', created_at=base + n)
        row.root_id = row.id
        db.add(row)
    db.commit()
    task = submit(db, workspace, 'new', 'q')
    store.transition(db, task, depends_on=[old.id])
    db.commit()
    snapshot = planner.build_snapshot(db, 1)
    assert snapshot['targets'] == {task.id: 'planning'} and not snapshot['moreTargets']
    assert snapshot['tasks'][old.id]['outputs']['receipts'] == [{'kind': 'diff', 'path': 'a.py'}]
    assert old.id in snapshot['pool'] and len(snapshot['pool']) == 2


def test_target_caps_are_explicit(db, workspace, monkeypatch):
    monkeypatch.setattr(planner, 'MAX_TARGETS', 2)
    tasks = [submit(db, workspace, f'k{n}', 'q') for n in range(3)]
    snapshot = planner.build_snapshot(db, 1)
    assert list(snapshot['targets']) == [tasks[0].id, tasks[1].id] and snapshot['moreTargets']
    with pytest.raises(planner.SnapshotLimitExceeded):
        planner.build_snapshot(db, 1, [t.id for t in tasks])
    monkeypatch.setattr(planner, 'MAX_OPEN', 2)
    with pytest.raises(planner.SnapshotLimitExceeded):
        planner.build_snapshot(db, 1)


def test_long_request_tail_constraint_stays_in_full_record(db, workspace, tmp_path):
    task = submit(db, workspace, 'long', 'x' * 25_000 + TAIL)
    snapshot = planner.build_snapshot(db, 1)
    planner.write_artifacts(snapshot, tmp_path / 'art')
    full = json.loads((tmp_path / 'art' / 'tasks' / f'{task.id}.json').read_text(encoding='utf-8'))
    assert full['input']['text'].endswith(TAIL)
    overview = json.loads((tmp_path / 'art' / 'snapshot.json').read_text(encoding='utf-8'))['tasks'][task.id]
    assert TAIL not in overview['input']['text'] and 'read fullRecord' in overview['input']['text']
    assert overview['fullRecord'] == f'tasks/{task.id}.json'
    prompt = planner.build_prompt(snapshot, tmp_path / 'art', tool_hint='')
    assert json.dumps(str(tmp_path / 'art' / 'tasks' / f'{task.id}.json')) in prompt and '完整记录' in prompt


def test_paged_reads_report_truncation_until_complete(db, workspace, tmp_path):
    task = submit(db, workspace, 'long', 'x' * 25_000 + TAIL)
    snapshot = planner.build_snapshot(db, 1)
    config = planner.PlannerConfig(backend='ollama', ollama_model='m', max_file_bytes=10_000)
    tools = planner.ReadTools(snapshot, planner.authorized_roots(snapshot, tmp_path), config)
    pages, offset = [], 0
    while offset is not None:
        page = tools.run({'tool': 'read_task', 'taskId': task.id, 'offset': offset})
        pages.append(page)
        offset = page['nextOffset']
    assert [p['truncated'] for p in pages] == [True, True, False]
    assert TAIL in ''.join(p['content'] for p in pages) and pages[0]['total'] == pages[-1]['total']
    file_page = tools.run({'tool': 'read_file', 'path': 'ok.txt'})
    assert (file_page['total'], file_page['truncated'], file_page['nextOffset']) == (4, False, None)


def test_ollama_gets_whole_target_record_or_refuses_as_uncertain(db, workspace, tmp_path):
    submit(db, workspace, 'long', 'x' * 25_000 + TAIL)
    snapshot = planner.build_snapshot(db, 1)
    seen = []

    def chat(**kwargs):
        seen.append(kwargs)
        return {'content': '{"tool":"final","proposal":{"decisions":[],"confidence":"low"}}'}

    result = planner.run_planner(snapshot, planner.PlannerConfig(backend='ollama', ollama_model='m'),
                                 artifact_dir=tmp_path / 'a', chat=chat)
    assert TAIL in seen[0]['messages'][0]['content'] and result.ok
    small = planner.PlannerConfig(backend='ollama', ollama_model='m', max_read_bytes=10_000)
    result = planner.run_planner(snapshot, small, artifact_dir=tmp_path / 'b', chat=lambda **k: pytest.fail('no call'))
    assert (result.ok, result.error, result.uncertain, result.proposal) == (False, 'input_exceeds_read_budget', True, None)


def test_empty_ollama_model_uses_configured_local_default(db, workspace, tmp_path):
    submit(db, workspace, 'k', 'q')
    snapshot = planner.build_snapshot(db, 1)
    calls = []

    def chat(**kwargs):
        calls.append(kwargs)
        return {'content': '{"decisions":[],"confidence":"low"}'}

    result = planner.run_planner(snapshot, planner.PlannerConfig(backend='ollama'), artifact_dir=tmp_path / 'a',
                                 chat=chat, ollama_default=lambda: 'local-default',
                                 native_runner=lambda *a, **k: pytest.fail('no paid fallback'))
    assert calls[0]['model'] == 'local-default' and calls[0]['provider_id'] == 'ollama'
    assert result.model == 'local-default'


@pytest.mark.parametrize('name', ['.env', '.env.local', 'prod.env', 'id_rsa', 'id_ed25519.pub', 'server.pem',
                                  'tls.key', '.git-credentials', '.git/config'])
def test_credential_files_are_refused(db, workspace, tmp_path, name):
    target = workspace / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b'SECRET=1')
    submit(db, workspace, 'k', 'q')
    snapshot = planner.build_snapshot(db, 1)
    tools = planner.ReadTools(snapshot, planner.authorized_roots(snapshot, tmp_path / 'art'),
                              planner.PlannerConfig(backend='ollama', ollama_model='m'))
    assert tools.run({'tool': 'read_file', 'path': name}) == {'ok': False, 'error': '拒绝读取凭据或 .git 内部文件'}
    assert tools.run({'tool': 'read_file', 'path': 'ok.txt'})['content'] == 'fine'


@pytest.mark.skipif(os.name != 'nt', reason='directory junctions are Windows-only')
def test_junction_escape_is_rejected(db, workspace, tmp_path):
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'data.txt').write_bytes(b'outside')
    made = subprocess.run(['cmd', '/c', 'mklink', '/J', str(workspace / 'jump'), str(outside)], capture_output=True)
    if made.returncode:
        pytest.skip('junction unavailable')
    submit(db, workspace, 'k', 'q')
    snapshot = planner.build_snapshot(db, 1)
    tools = planner.ReadTools(snapshot, planner.authorized_roots(snapshot, tmp_path / 'art'),
                              planner.PlannerConfig(backend='ollama', ollama_model='m'))
    assert tools.run({'tool': 'read_file', 'path': 'jump/data.txt'}) == {'ok': False, 'error': '路径不在授权目录内'}
