"""Duplicate analysis tests read only synthetic files and use a controlled executor."""
import ast
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.core.resources import filesystem_duplicates as service

REAL_EXECUTOR = service._duplicate_analysis_executor


class PendingExecutor:
    def __init__(self):
        self.calls = []

    def submit(self, function, *args, **kwargs):
        self.calls.append((function, args, kwargs))

    def run_next(self):
        function, args, kwargs = self.calls.pop(0)
        function(*args, **kwargs)


@pytest.fixture(autouse=True)
def isolated_state(monkeypatch):
    states = [service._duplicate_listing_snapshots, service._duplicate_candidate_caches,
              service._duplicate_analysis_tasks]
    saved = [dict(state) for state in states]
    for state in states:
        state.clear()
    monkeypatch.setattr(service, 'run_quiet', lambda *a, **k: pytest.fail('Unexpected external tool'))
    executor = PendingExecutor()
    monkeypatch.setattr(service, '_duplicate_analysis_executor', executor)
    try:
        yield executor
    finally:
        for state, original in zip(states, saved):
            state.clear()
            state.update(original)


@pytest.fixture
def files(tmp_path):
    # Keep input separate from directories created by shared test configuration.
    target = tmp_path / 'input'
    target.mkdir()
    for name, data in [('a.bin', b'aaaa'), ('b.bin', b'aaaa'), ('c.bin', b'bbbb'),
                       ('d.bin', b'cccccc'), ('e.bin', b'cccccc'), ('small.bin', b'x')]:
        (target / name).write_bytes(data)
    return target


def options(path, **kwargs):
    return dict(absolute_path=str(path), source='filesystem', min_size=2, rules=['sha256']) | kwargs


def test_real_hash_grouping_and_snapshot_pagination_reuse(files, monkeypatch):
    before = {x.name: x.read_bytes() for x in files.iterdir()}
    first = service.list_duplicate_file_groups(**options(files), page_size=1)
    assert first['total_groups'] == 2
    assert first['hash_computed_count'] == 5
    assert first['duplicate_file_count'] == 4
    assert first['total_reclaimable_bytes'] == 10
    assert first['has_next'] and first['groups'][0]['file_size'] == 6
    monkeypatch.setattr(service, '_load_duplicate_candidates', lambda *a, **k: pytest.fail('Snapshot hit rescanned'))
    second = service.list_duplicate_file_groups(**options(files), page=2, page_size=1,
                                                 snapshot_id=first['snapshot_id'])
    assert second['snapshot_id'] == first['snapshot_id']
    assert second['groups'][0]['file_size'] == 4
    assert second['has_previous'] and not second['has_next']
    assert {x.name: x.read_bytes() for x in files.iterdir()} == before


def test_filter_and_rule_changes_do_not_reuse_wrong_snapshot(files):
    original = service.list_duplicate_file_groups(**options(files))
    filtered = service.list_duplicate_file_groups(**options(files), snapshot_id=original['snapshot_id'],
        filter_rules=[{'action': 'exclude', 'match': 'suffix', 'value': 'b.bin'}])
    assert filtered['snapshot_id'] != original['snapshot_id']
    assert filtered['total_groups'] == 1
    assert filtered['groups'][0]['file_size'] == 6
    by_size = service.list_duplicate_file_groups(**options(files, rules=['size']))
    assert by_size['duplicate_file_count'] == 5 and by_size['hash_computed_count'] == 0


def test_snapshot_ttl_and_bounded_retention(files, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(service, 'time', SimpleNamespace(time=lambda: clock[0]))
    first = service.list_duplicate_file_groups(**options(files))
    snapshot = service._duplicate_listing_snapshots[first['snapshot_id']]
    clock[0] += service.DUPLICATE_LISTING_SNAPSHOT_TTL_SECONDS
    assert service._get_duplicate_listing_snapshot(snapshot.snapshot_id, snapshot.query_signature) is snapshot
    clock[0] += .1
    assert service._get_duplicate_listing_snapshot(snapshot.snapshot_id, snapshot.query_signature) is None
    for index in range(service.DUPLICATE_LISTING_SNAPSHOT_LIMIT + 1):
        service.list_duplicate_file_groups(**options(files))
    assert len(service._duplicate_listing_snapshots) == service.DUPLICATE_LISTING_SNAPSHOT_LIMIT


def test_queued_and_running_requests_share_task_and_success_reuses_snapshot(files, isolated_state):
    first = service.start_duplicate_file_analysis(**options(files))
    again = service.start_duplicate_file_analysis(**options(files))
    assert first['status'] == 'queued' and again['task_id'] == first['task_id']
    assert len(isolated_state.calls) == 1
    service._update_duplicate_analysis_task(first['task_id'], status='running')
    running = service.start_duplicate_file_analysis(**options(files))
    assert running['task_id'] == first['task_id'] and len(isolated_state.calls) == 1
    isolated_state.run_next()
    finished = service.get_duplicate_analysis_task_snapshot(first['task_id'])
    assert finished['status'] == 'completed' and finished['total_groups'] == 2
    assert finished['complete'] and not finished['running']
    cached = service.start_duplicate_file_analysis(**options(files))
    assert cached['status'] == 'completed' and cached['stage'] == 'cached'
    assert cached['snapshot_id'] == finished['snapshot_id'] and not isolated_state.calls


def test_worker_failure_preserves_prior_success_and_next_request_recovers(files, isolated_state, monkeypatch):
    successful = service.list_duplicate_file_groups(**options(files))
    old_snapshot = service._duplicate_listing_snapshots[successful['snapshot_id']]
    request = options(files, rules=['name'])
    failed = service.start_duplicate_file_analysis(**request)
    original = service._iter_duplicate_candidate_paths
    def fail(*args, **kwargs):
        raise OSError('synthetic scan failure')
    monkeypatch.setattr(service, '_iter_duplicate_candidate_paths', fail)
    isolated_state.run_next()
    result = service.get_duplicate_analysis_task_snapshot(failed['task_id'])
    assert result['status'] == 'failed' and result['error'] == 'synthetic scan failure'
    assert not result['complete'] and not result['snapshot_id']
    assert service._duplicate_listing_snapshots[old_snapshot.snapshot_id] is old_snapshot
    monkeypatch.setattr(service, '_iter_duplicate_candidate_paths', original)
    retry = service.start_duplicate_file_analysis(**request)
    assert retry['task_id'] != failed['task_id']
    isolated_state.run_next()
    assert service.get_duplicate_analysis_task_snapshot(retry['task_id'])['status'] == 'completed'


def test_candidate_cache_reuses_scan_for_new_rules_and_expires(files, isolated_state, monkeypatch):
    initial = service.start_duplicate_file_analysis(**options(files))
    isolated_state.run_next()
    cached = next(iter(service._duplicate_candidate_caches.values()))
    original = service._iter_duplicate_candidate_paths
    monkeypatch.setattr(service, '_iter_duplicate_candidate_paths', lambda *a, **k: pytest.fail('Candidate hit rescanned'))
    different_rules = service.start_duplicate_file_analysis(**options(files, rules=['size']))
    isolated_state.run_next()
    result = service.get_duplicate_analysis_task_snapshot(different_rules['task_id'])
    assert result['status'] == 'completed' and result['source_detail'].startswith('cache:')
    assert result['duplicate_file_count'] == 5
    cached.created_at -= service.DUPLICATE_CANDIDATE_CACHE_TTL_SECONDS + 1
    monkeypatch.setattr(service, '_iter_duplicate_candidate_paths', original)
    assert service._find_duplicate_candidate_cache(files, source='filesystem', recursive=True,
        filter_rules=(), min_size=2) is None


def test_partial_result_on_scan_limit_is_not_marked_complete(files, isolated_state):
    started = service.start_duplicate_file_analysis(**options(files, scan_limit=2, rules=['size']))
    isolated_state.run_next()
    result = service.get_duplicate_analysis_task_snapshot(started['task_id'])
    assert result['status'] == 'completed'
    assert result['scanned_file_count'] == 2 and result['hit_scan_limit']
    assert not result['complete']


def test_missing_path_unknown_task_and_device_root_have_original_errors(tmp_path):
    with pytest.raises(HTTPException) as exc:
        service.list_duplicate_file_groups(**options(tmp_path / 'missing'))
    assert exc.value.status_code == 404
    with pytest.raises(HTTPException) as exc:
        service.start_duplicate_file_analysis(absolute_path=service.DEVICE_ROOT_SENTINEL)
    assert exc.value.status_code == 400
    with pytest.raises(HTTPException) as exc:
        service.get_duplicate_analysis_task_snapshot('missing-task')
    assert exc.value.status_code == 404


def test_everything_unavailable_auto_falls_back_but_explicit_source_keeps_501(files, monkeypatch):
    monkeypatch.setattr(service, '_load_duplicate_candidates_from_everything', lambda *a, **k: None)
    result = service.list_duplicate_file_groups(**options(files, source='auto'))
    assert result['source'] == 'filesystem' and result['total_groups'] == 2
    with pytest.raises(HTTPException) as exc:
        service.list_duplicate_file_groups(**options(files, source='everything'))
    assert exc.value.status_code == 501


def test_worker_uses_everything_candidates_without_second_filesystem_scan(files, isolated_state, monkeypatch):
    candidates = [service.DuplicateFileCandidate(
        name=path.name, path=str(path), absolute_path=str(path), size=path.stat().st_size,
        modified_at=123, file_path=path,
    ) for path in files.iterdir() if path.stat().st_size >= 2]
    calls = []
    def external_candidates(*args, **kwargs):
        calls.append(kwargs)
        return candidates, 'synthetic Everything'
    monkeypatch.setattr(service, '_load_duplicate_candidates_from_everything', external_candidates)
    monkeypatch.setattr(service, '_iter_duplicate_candidate_paths',
                        lambda *a, **k: pytest.fail('Everything success triggered another scan'))
    started = service.start_duplicate_file_analysis(**options(files, source='everything'))
    isolated_state.run_next()
    result = service.get_duplicate_analysis_task_snapshot(started['task_id'])
    assert result['status'] == 'completed' and result['source'] == 'everything'
    assert result['total_groups'] == 2 and len(calls) == 1


def test_legacy_exports_share_all_moved_functions_types_and_state(monkeypatch):
    # Import against the real owner, without submitting work or leaving a fake
    # executor captured in API compatibility exports for later tests.
    monkeypatch.setattr(service, '_duplicate_analysis_executor', REAL_EXECUTOR)
    from backend.api.routes.resources import filesystem as api
    tree = ast.parse(Path(service.__file__).read_text(encoding='utf-8'))
    names = [n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))]
    for node in tree.body:
        if isinstance(node, ast.Assign):
            names.extend(x.id for x in node.targets if isinstance(x, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.append(node.target.id)
    for name in names:
        assert getattr(api, name) is getattr(service, name), name
    api_tree = ast.parse(Path(api.__file__).read_text(encoding='utf-8'))
    imports = [n for n in api_tree.body if isinstance(n, ast.ImportFrom)
               and n.module == service.__name__]
    assert any(x.name == '_duplicate_analysis_executor' for n in imports for x in n.names)
    assert not any(isinstance(n, ast.Assign) and any(isinstance(x, ast.Name)
                   and x.id == '_duplicate_analysis_executor' for x in n.targets) for n in api_tree.body)


def test_fresh_import_does_not_load_http_or_start_threads_or_processes(tmp_path):
    script = '''
import importlib.abc, subprocess, sys, threading
from unittest.mock import patch
class BlockApi(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'backend.api' or fullname.startswith('backend.api.'):
            raise AssertionError(fullname)
sys.meta_path.insert(0, BlockApi())
with patch.object(threading.Thread, 'start', side_effect=AssertionError('thread started')), patch.object(subprocess, 'Popen', side_effect=AssertionError('process started')):
    from backend.core.resources import filesystem_duplicates as core
    assert not core._duplicate_analysis_tasks
    assert core._duplicate_analysis_executor._max_workers == 2
core._duplicate_analysis_executor.shutdown(wait=True)
'''
    result = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, 'CODEYUN_ENV': 'test', 'CODEYUN_LOAD_DOTENV': '0',
             'CODEYUN_DATA_DIR': str(tmp_path / 'data'), 'CODEYUN_MACHINE_STATE_DIR': str(tmp_path / 'machine')},
        capture_output=True, text=True, timeout=40,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert result.returncode == 0, result.stdout + result.stderr
