"""Deletion service regression with temporary records and non-destructive substitutes."""
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.core.resources import filesystem_delete as service


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    state = tmp_path / 'state.json'
    target = tmp_path / 'input.txt'
    target.write_text('retained input', encoding='utf-8')
    monkeypatch.setattr(service, '_delete_tasks_state_path', lambda: state)
    monkeypatch.setattr(service, '_filesystem_delete_processes', {})
    monkeypatch.setattr(service, '_process_create_time', lambda pid: 10.0)
    monkeypatch.setattr(service, '_delete_process_is_alive', lambda *args: False)
    monkeypatch.setattr(service, '_find_permanent_media_library_root', lambda path: None)
    monkeypatch.setattr(service, '_delete_path_with_permission_retry', lambda path: pytest.fail('unexpected deletion'))
    monkeypatch.setattr(service, 'popen_service', lambda *a, **k: pytest.fail('unexpected process'))
    return target, state


def resolve(monkeypatch, target, *, absolute=True):
    value = {'root': 'synthetic', 'path': target.name, 'absolute_path': str(target), 'is_absolute': absolute}
    monkeypatch.setattr(service, 'resolve_request_path', lambda *a, **k: (target, value))
    return value


@pytest.mark.parametrize('case,code,detail', [
    ('missing', 404, 'Path not found'),
    ('filesystem-root', 400, 'Filesystem root'),
    ('configured-root', 400, 'Root path'),
    ('directory', 400, 'recursive=true'),
    ('repository', 400, 'Git repository'),
    ('repository-parent', 400, 'Git repository'),
    ('git-file', 400, 'Git repository'),
    ('git-child', 400, 'Git repository'),
    ('permanent', 409, '永久收藏区'),
])
def test_target_protection_precedes_records_and_execution(isolated, tmp_path, monkeypatch, case, code, detail):
    target, state = isolated
    recursive = False
    if case == 'missing':
        target = tmp_path / 'absent'
    elif case == 'filesystem-root':
        target = Path(tmp_path.anchor)
    elif case == 'configured-root':
        target = tmp_path
        monkeypatch.setattr(service, 'resolve_root_path', lambda key: target)
    elif case in {'directory', 'repository', 'repository-parent', 'git-file', 'git-child'}:
        target = tmp_path / 'container'
        target.mkdir()
        if case != 'directory':
            recursive = True
            repo = target / 'nested' if case == 'repository-parent' else target
            repo.mkdir(exist_ok=True)
            if case == 'git-file':
                (repo / '.git').write_text('gitdir: placeholder', encoding='utf-8')
            else:
                (repo / '.git').mkdir()
            if case == 'git-child':
                target = repo / '.git' / 'config'
                target.write_text('placeholder', encoding='utf-8')
    elif case == 'permanent':
        monkeypatch.setattr(service, '_find_permanent_media_library_root', lambda path: tmp_path)
    resolve(monkeypatch, target, absolute=case != 'configured-root')
    for entry in (service.delete_scoped_entry, service.enqueue_delete_scoped_entry):
        with pytest.raises(HTTPException) as error:
            entry(absolute_path=str(target), recursive=recursive)
        assert error.value.status_code == code and detail in error.value.detail
    assert not state.exists()


@pytest.mark.parametrize('error,status', [(PermissionError('held'), 403), (OSError('io'), 500), (RuntimeError('plugin'), None)])
def test_inline_failure_is_recorded_and_following_call_recovers(isolated, monkeypatch, error, status):
    target, state = isolated
    resolve(monkeypatch, target)
    def fail(path):
        raise error
    monkeypatch.setattr(service, '_delete_path_with_permission_retry', fail)
    with pytest.raises(HTTPException if status else RuntimeError) as caught:
        service.delete_scoped_entry(absolute_path=str(target), metadata={'entry_id': 'a'})
    if status:
        assert caught.value.status_code == status
    failed = service.list_delete_task_snapshots(entry_id='a')['tasks'][0]
    assert failed['status'] == 'failed' and failed['return_code'] == 1
    monkeypatch.setattr(service, '_delete_path_with_permission_retry', lambda path: None)
    result = service.delete_scoped_entry(absolute_path=str(target), metadata={'entry_id': 'a'})
    assert service.get_delete_task_snapshot(result['delete_record_id'])['status'] == 'completed'
    assert service.get_delete_task_snapshot(failed['id'])['status'] == 'failed'
    assert target.read_text(encoding='utf-8') == 'retained input'


def test_spawn_failure_then_running_task_uses_shared_process_map(isolated, monkeypatch):
    target, state = isolated
    resolve(monkeypatch, target)
    def fail(*a, **k):
        raise OSError('synthetic launch error')
    monkeypatch.setattr(service, 'popen_service', fail)
    with pytest.raises(HTTPException, match='Failed to start delete process'):
        service.enqueue_delete_scoped_entry(absolute_path=str(target))
    failed = service.list_delete_task_snapshots()['tasks'][0]
    assert failed['status'] == 'failed'
    calls = []
    process = SimpleNamespace(pid=43210, poll=lambda: None)
    def launch(command, **kwargs):
        calls.append((command, kwargs))
        return process
    monkeypatch.setattr(service, 'popen_service', launch)
    monkeypatch.setattr(service, '_delete_process_is_alive', lambda *args: True)
    result = service.enqueue_delete_scoped_entry(absolute_path=str(target), metadata={'entry_id': 'a'})
    assert result['task']['status'] == 'running'
    assert service._filesystem_delete_processes[result['task_id']] is process
    command, kwargs = calls[0]
    assert service._DELETE_SCOPED_ENTRY_PROCESS_CODE in command
    assert str(target) in command and str(state) in command
    assert kwargs['cwd'] == str(service.ROOT_DIR)
    assert service.get_delete_task_snapshot(failed['id'])['status'] == 'failed'
    assert target.exists()


def test_worker_terminal_result_wins_over_parent_startup_update(isolated, monkeypatch):
    target, state = isolated
    resolve(monkeypatch, target)
    def launch(command, **kwargs):
        task_id = command[command.index(service._DELETE_SCOPED_ENTRY_PROCESS_CODE) + 1]
        service._update_delete_task_record(task_id, {'status': 'partial_failed', 'skipped_count': 1, 'return_code': 2})
        return SimpleNamespace(pid=43210, poll=lambda: 0)
    monkeypatch.setattr(service, 'popen_service', launch)
    result = service.enqueue_delete_scoped_entry(absolute_path=str(target))
    assert result['task']['status'] == 'partial_failed'
    assert result['task']['return_code'] == 2 and result['task']['skipped_count'] == 1


def test_entry_filter_keeps_legacy_unscoped_records(isolated):
    for task_id, entry_id in [('a', 'a'), ('b', 'b'), ('legacy', None)]:
        service._update_delete_task_record(task_id, {'id': task_id, 'name': service.FILESYSTEM_DELETE_TASK_NAME,
            'status': 'completed', 'metadata': {'entry_id': entry_id}, 'error_message': 'first\ntrace'})
    visible = service.list_delete_task_snapshots(entry_id='a')['tasks']
    assert {item['id'] for item in visible} == {'a', 'legacy'}
    assert all(item['error_message'] == 'first' for item in visible)
    with pytest.raises(HTTPException) as error:
        service.get_delete_task_snapshot('b', entry_id='a')
    assert error.value.status_code == 404


@pytest.mark.parametrize('exists,skipped,expected', [(True, 0, 'failed'), (True, 2, 'partial_failed'), (False, 0, 'completed')])
def test_exited_process_reconciles_existing_task_without_deletion(isolated, monkeypatch, exists, skipped, expected):
    target, state = isolated
    service._update_delete_task_record('t', {'id': 't', 'status': 'running', 'name': service.FILESYSTEM_DELETE_TASK_NAME,
        'metadata': {'target_path': str(target)}, 'skipped_count': skipped, 'updated_at': 0})
    monkeypatch.setattr(service, '_target_path_exists', lambda record: exists)
    now = service.time.time()
    monkeypatch.setattr(service.time, 'time', lambda: now + 5)
    task = service.get_delete_task_snapshot('t')
    assert task['status'] == expected
    assert target.exists()


def test_pid_reuse_is_not_treated_as_inflight(monkeypatch):
    process = SimpleNamespace(is_running=lambda: True, status=lambda: 'running', create_time=lambda: 50)
    monkeypatch.setattr(service.psutil, 'Process', lambda pid: process)
    assert service._delete_process_is_alive(123, 50)
    assert not service._delete_process_is_alive(123, 10)
    assert not service._delete_process_is_alive('not-pid', 50)


def test_permanent_media_policy_uses_existing_extension_provider(tmp_path, monkeypatch):
    from backend.plugins import extensions
    monkeypatch.setattr(extensions, 'plugin_values', lambda name: [['permanent']])
    root = tmp_path / 'permanent'
    root.mkdir()
    nested = root / 'child'
    nested.mkdir()
    assert service._find_permanent_media_library_root(nested) == root
    assert service._find_permanent_media_library_root(tmp_path) == root
