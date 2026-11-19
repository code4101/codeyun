"""Standalone deletion worker contracts; deletion is always substituted."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from backend.core.resources import filesystem_delete as core


@pytest.fixture
def worker(tmp_path, monkeypatch):
    state = tmp_path / 'state.json'
    target = tmp_path / 'input.txt'
    target.write_text('retained', encoding='utf-8')
    namespace = {'__name__': 'test_worker'}
    exec(compile(core._DELETE_SCOPED_ENTRY_PROCESS_CODE, '<delete-worker>', 'exec'), namespace)
    monkeypatch.setattr(core, '_find_permanent_media_library_root', lambda path: None)
    monkeypatch.setattr(sys, 'argv', ['worker', 'synthetic-task', str(target), '0', str(state)])
    namespace['delete_path_with_permission_retry'] = lambda path: []
    return namespace, state, target


def test_worker_success_updates_existing_record_without_touching_target(worker):
    namespace, state, target = worker
    state.write_text(json.dumps({'synthetic-task': {'id': 'synthetic-task', 'metadata': {'entry_id': 'synthetic'}}}), encoding='utf-8')
    namespace['main']()
    record = json.loads(state.read_text(encoding='utf-8'))['synthetic-task']
    assert record['status'] == 'completed' and record['return_code'] == 0
    assert record['metadata'] == {'entry_id': 'synthetic'}
    assert record['skipped_count'] == 0 and record['skipped_paths'] == []
    assert target.read_text(encoding='utf-8') == 'retained'


def test_worker_partial_failure_preserves_count_and_caps_details(worker):
    namespace, state, target = worker
    skipped = [{'path': f'synthetic-{i}', 'error': 'locked'} for i in range(55)]
    namespace['delete_path_with_permission_retry'] = lambda path: skipped
    namespace['main']()
    record = json.loads(state.read_text(encoding='utf-8'))['synthetic-task']
    assert record['status'] == 'partial_failed' and record['return_code'] == 2
    assert record['skipped_count'] == 55 and record['skipped_paths'] == skipped[:50]
    assert record['error_message'].startswith('Skipped 55 entries; first: synthetic-0: locked')
    assert target.exists()


def test_worker_failure_is_recorded_and_later_execution_recovers(worker):
    namespace, state, target = worker
    def fail(path):
        raise PermissionError('synthetic locked')
    namespace['delete_path_with_permission_retry'] = fail
    with pytest.raises(PermissionError):
        namespace['main']()
    record = json.loads(state.read_text(encoding='utf-8'))['synthetic-task']
    assert record['status'] == 'failed' and record['return_code'] == 1
    assert 'synthetic locked' in record['error_message']
    namespace['delete_path_with_permission_retry'] = lambda path: []
    namespace['main']()
    record = json.loads(state.read_text(encoding='utf-8'))['synthetic-task']
    assert record['status'] == 'completed' and record['error_message'] is None
    assert target.exists()


def test_worker_rechecks_permanent_library_before_execution(worker, monkeypatch):
    namespace, state, target = worker
    monkeypatch.setattr(core, '_find_permanent_media_library_root', lambda path: target.parent)
    namespace['delete_path_with_permission_retry'] = lambda path: pytest.fail('protected target reached deletion')
    with pytest.raises(RuntimeError, match='永久收藏区'):
        namespace['main']()
    record = json.loads(state.read_text(encoding='utf-8'))['synthetic-task']
    assert record['status'] == 'failed' and record['return_code'] == 1
    assert target.exists()


def test_worker_rejects_directory_without_recursive_flag(worker, monkeypatch):
    namespace, state, target = worker
    monkeypatch.setattr(sys, 'argv', ['worker', 'synthetic-task', str(target.parent), '0', str(state)])
    namespace['delete_path_with_permission_retry'] = lambda path: pytest.fail('nonrecursive directory reached deletion')
    with pytest.raises(RuntimeError, match='recursive=true'):
        namespace['main']()
    assert json.loads(state.read_text(encoding='utf-8'))['synthetic-task']['status'] == 'failed'
    assert target.exists()


def test_fresh_import_has_no_http_background_or_task_state_access(tmp_path):
    import os
    script = '''
import importlib.abc, os, subprocess, sys, threading
from unittest.mock import patch
class BlockApi(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'backend.api' or fullname.startswith('backend.api.'):
            raise AssertionError(fullname)
def audit(event, args):
    if event == 'open' and isinstance(args[0], (str, bytes, os.PathLike)):
        if 'filesystem-delete-tasks.json' in os.fsdecode(args[0]):
            raise AssertionError('task state accessed during import')
sys.addaudithook(audit)
sys.meta_path.insert(0, BlockApi())
with patch.object(threading.Thread, 'start', side_effect=AssertionError('thread started')), patch.object(subprocess, 'Popen', side_effect=AssertionError('process started')):
    from backend.core.resources import filesystem_delete as core
    assert not core._filesystem_delete_processes
    assert callable(core.enqueue_delete_scoped_entry)
    namespace = {'__name__': 'test_worker'}
    exec(compile(core._DELETE_SCOPED_ENTRY_PROCESS_CODE, '<delete-worker>', 'exec'), namespace)
    assert callable(namespace['main'])
'''
    result = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, 'CODEYUN_ENV': 'test', 'CODEYUN_LOAD_DOTENV': '0',
             'CODEYUN_DATA_DIR': str(tmp_path / 'data'), 'CODEYUN_MACHINE_STATE_DIR': str(tmp_path / 'machine')},
        capture_output=True, text=True, timeout=40,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert result.returncode == 0, result.stdout + result.stderr
