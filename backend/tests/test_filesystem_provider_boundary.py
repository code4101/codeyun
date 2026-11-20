"""Directory/media providers work without HTTP dispatch and preserve shared state."""
import ast
import json
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from PIL import Image

from backend.core.resources import filesystem_directory as directory
from backend.core.resources import filesystem_media as media
from backend.core.resources import filesystem_paths as paths
from backend.core.resources.filesystem_contracts import DirectorySortProgram, DirectorySortRule


def test_directory_scope_sort_and_recursive_stats(tmp_path, monkeypatch):
    tmp_path = tmp_path / 'listing'
    tmp_path.mkdir()
    (tmp_path / 'small').mkdir()
    (tmp_path / 'large').mkdir()
    (tmp_path / 'small' / 'one.txt').write_bytes(b'a')
    (tmp_path / 'large' / 'two.txt').write_bytes(b'abc')
    (tmp_path / 'root.txt').write_bytes(b'x')
    monkeypatch.setattr(paths, 'list_available_roots', lambda: [{'key': 'test', 'path': str(tmp_path)}])
    monkeypatch.setattr(directory, '_build_everything_directory_stats_by_name', lambda **_: {})
    result = directory.list_directory_items('test', sort_program=DirectorySortProgram(rules=[
        DirectorySortRule(field='recursive_total_bytes', direction='desc')]), recursive_stats_source='filesystem')
    assert [item['name'] for item in result['items']] == ['large', 'small', 'root.txt']
    assert result['items'][0]['recursive_total_bytes'] == 3
    assert result['items'][0]['recursive_file_count'] == 1
    with pytest.raises(HTTPException) as error:
        directory.list_directory_items('test', '..')
    assert error.value.status_code == 400


def test_legacy_http_imports_share_contracts_and_media_snapshot(tmp_path, monkeypatch):
    from backend.api.routes.resources import filesystem as api
    from backend.core.resources import filesystem_contracts as contracts
    monkeypatch.setattr(media, 'get_device_id', lambda: 'isolated-test')
    Image.new('RGB', (4, 3)).save(tmp_path / 'a.png')
    Image.new('RGB', (4, 3)).save(tmp_path / 'b.png')
    assert api.MediaListRequest is contracts.MediaListRequest
    assert api.list_media_entries is media.list_media_entries
    assert api.list_directory_items is directory.list_directory_items
    assert api._media_listing_snapshots is media._media_listing_snapshots
    assert api._filesystem_recursive_stats_cache is directory._filesystem_recursive_stats_cache
    assert api._visual_hash_prewarm_executor is media._visual_hash_prewarm_executor
    handle = object()
    monkeypatch.setattr(directory, '_everything3_dll', handle)
    monkeypatch.setattr(directory, '_everything3_dll_path', 'isolated.dll')
    assert api._everything3_dll is handle
    assert api._everything3_dll_path == 'isolated.dll'
    first = media.list_media_entries(absolute_path=str(tmp_path), limit=1)
    try:
        assert first['snapshot_id']
        second = api.list_media_entries(absolute_path=str(tmp_path), limit=1, offset=1,
                                        snapshot_id=first['snapshot_id'])
        assert first['media'][0]['name'] == 'a.png'
        assert second['media'][0]['name'] == 'b.png'
        assert second['snapshot_id'] == first['snapshot_id']
    finally:
        media._media_listing_snapshots.pop(first['snapshot_id'], None)


def test_local_job_uses_provider_and_external_result_store(tmp_path, monkeypatch):
    from backend.core.jobs import result_store
    from contextlib import nullcontext
    monkeypatch.setattr(result_store, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(media, 'Session', lambda _: nullcontext('isolated-session'))
    calls = []
    def listing(*args, **kwargs):
        calls.append((args, kwargs))
        kwargs['progress_callback']({'stage': 'scan', 'message': 'scanning', 'progress_current': 1, 'progress_total': 1})
        return {'media': [{'path': 'sample.png'}], 'snapshot_id': 'listing'}
    monkeypatch.setattr(media, 'list_media_entries', listing)
    heartbeats = []
    context = SimpleNamespace(run_id='abc123', heartbeat=lambda **kw: heartbeats.append(kw))
    result = media.run_filesystem_media_list_local_job(context, {'request': {'absolute_path': str(tmp_path), 'recursive': True}})
    assert calls[0][1]['session'] == 'isolated-session'
    assert calls[0][1]['recursive'] is True
    assert heartbeats[0]['stage'] == 'scan'
    assert result == {'result_snapshot_id': 'abc123', 'media_count': 1, 'snapshot_id': 'listing'}
    assert result_store.read_local_job_result_snapshot('abc123')['media'] == [{'path': 'sample.png'}]
    with pytest.raises(ValueError, match='缺少请求参数'):
        media.run_filesystem_media_list_local_job(context, {})


def test_core_filesystem_providers_never_import_http():
    root = Path(__file__).parents[1] / 'core' / 'resources'
    for name in ('filesystem_contracts', 'filesystem_paths', 'filesystem_directory', 'filesystem_media'):
        tree = ast.parse((root / (name + '.py')).read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or '').startswith('backend.api'), name
            elif isinstance(node, ast.Import):
                assert not any(alias.name.startswith('backend.api') for alias in node.names), name


def test_provider_import_has_no_transitive_http_dependency_or_worker_start():
    """A Local Job can load providers without importing the Web application."""
    result = subprocess.run(
        [sys.executable, '-c', '''
import json, sys, threading
before = {thread.ident for thread in threading.enumerate()}
from backend.core.resources import filesystem_directory, filesystem_media
print(json.dumps({
    'http_imports': [name for name in sys.modules if name.startswith('backend.api')],
    'new_threads': [thread.name for thread in threading.enumerate() if thread.ident not in before],
}))
'''], cwd=Path(__file__).parents[2], check=True, capture_output=True, text=True, timeout=30,
    )
    assert json.loads(result.stdout) == {'http_imports': [], 'new_threads': []}


def test_http_and_core_share_prewarm_deduplication_and_release_failed_submission(monkeypatch):
    from backend.api.routes.resources import filesystem as api
    calls = []
    active_keys = set()
    monkeypatch.setattr(media, '_visual_hash_prewarm_active_keys', active_keys)
    monkeypatch.setattr(media, '_visual_hash_prewarm_executor', SimpleNamespace(
        submit=lambda *args: calls.append(args)))
    candidate = object()
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda index: (
            api._schedule_visual_hash_prewarm if index % 2 else media._schedule_visual_hash_prewarm
        )('same-snapshot', 'isolated-device', [candidate]), range(32)))
    assert len(calls) == 1
    assert active_keys == {'same-snapshot'}

    def unavailable(*args):
        raise RuntimeError('executor closed')
    monkeypatch.setattr(media, '_visual_hash_prewarm_executor', SimpleNamespace(submit=unavailable))
    api._schedule_visual_hash_prewarm('failed-snapshot', 'isolated-device', [candidate])
    assert active_keys == {'same-snapshot'}


def test_http_adapters_use_core_listing_and_shared_snapshot(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.api.routes.resources import filesystem as api

    root = tmp_path / 'listing'
    root.mkdir()
    for name in ('a.png', 'b.png'):
        Image.new('RGB', (4, 3)).save(root / name)
    monkeypatch.setattr(paths, 'list_available_roots', lambda: [{'key': 'test', 'path': str(root)}])
    monkeypatch.setattr(media, 'get_device_id', lambda: 'isolated-test')
    app = FastAPI()
    app.include_router(api.router, prefix='/filesystem')
    app.dependency_overrides[api.get_session] = lambda: None
    client = TestClient(app)
    listing = client.post('/filesystem/scoped/list_dir', json={'root': 'test'})
    assert listing.status_code == 200
    assert [item['name'] for item in listing.json()['items']] == ['a.png', 'b.png']
    assert client.post('/filesystem/scoped/list_dir', json={'root': 'test', 'path': '..'}).status_code == 400
    first = client.post('/filesystem/media/list', json={'root': 'test', 'limit': 1})
    assert first.status_code == 200
    snapshot_id = first.json()['snapshot_id']
    try:
        second = media.list_media_entries('test', limit=1, offset=1, snapshot_id=snapshot_id)
        assert first.json()['media'][0]['name'] == 'a.png'
        assert second['media'][0]['name'] == 'b.png'
        assert second['snapshot_id'] == snapshot_id
    finally:
        with media._media_listing_snapshot_lock:
            media._media_listing_snapshots.pop(snapshot_id, None)
