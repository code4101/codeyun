"""Catalog behavior against synthetic files and an isolated SQLite database."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys

import pytest
from fastapi import HTTPException
from sqlmodel import Session, create_engine, select

from backend.core.devices import file_catalog as core
from backend.core.resources.filesystem_contracts import (
    DeviceFileScanRequest, DeviceFileSyncRequest, DeviceFileSyncItemRequest,
    DeviceFileWeightUpdateRequest,
)
from backend.models import DeviceFile, ResourceIdentity


@pytest.fixture
def session(monkeypatch):
    from backend.plugins import extensions
    monkeypatch.setattr(extensions, 'plugin_values', lambda *a, **k: [])
    engine = create_engine('sqlite://')
    DeviceFile.__table__.create(engine)
    ResourceIdentity.__table__.create(engine)
    try:
        with Session(engine) as value:
            yield value
    finally:
        engine.dispose()


@pytest.fixture
def sample(tmp_path):
    target = tmp_path / 'input'
    target.mkdir()
    path = target / 'sample.txt'
    path.write_bytes(b'synthetic catalog bytes')
    return path


def scan(session, path, mode='always', **kwargs):
    return core.scan_device_file_records(
        DeviceFileScanRequest(absolute_path=str(path), hash_mode=mode, **kwargs),
        session, device_id='synthetic-device',
    )


def test_scan_real_hash_and_identity_survive_auto_and_never_modes(session, sample, monkeypatch):
    first = scan(session, sample)
    item = first['items'][0]
    assert item['content_hash'] == hashlib.sha256(sample.read_bytes()).hexdigest()
    assert first['created_count'] == first['hashed_count'] == 1
    monkeypatch.setattr(core, '_compute_file_sha256', lambda p: pytest.fail('unchanged file rehashed'))
    for mode in ('auto', 'never'):
        result = scan(session, sample, mode)
        assert result['hashed_count'] == 0
        assert result['items'][0]['id'] == item['id']
        assert result['items'][0]['content_hash'] == item['content_hash']
    assert len(session.exec(select(DeviceFile)).all()) == 1


def test_changed_file_auto_rehashes_but_never_does_not(session, sample, monkeypatch):
    scan(session, sample)
    sample.write_bytes(b'changed synthetic bytes with a different length')
    changed = scan(session, sample, 'auto')
    assert changed['hashed_count'] == 1
    assert changed['items'][0]['content_hash'] == hashlib.sha256(sample.read_bytes()).hexdigest()
    sample.write_bytes(b'changed again')
    monkeypatch.setattr(core, '_compute_file_sha256', lambda p: pytest.fail('never mode hashed'))
    assert scan(session, sample, 'never')['hashed_count'] == 0


def test_sync_scopes_devices_and_rebinds_dangling_content(session, sample):
    first = scan(session, sample)['items'][0]
    other_path = str(sample.parent.parent / 'outside.txt')
    core.sync_device_file_records(DeviceFileSyncRequest(items=[
        DeviceFileSyncItemRequest(absolute_path=other_path),
    ]), session, device_id='synthetic-device')
    core.sync_device_file_records(DeviceFileSyncRequest(items=[
        DeviceFileSyncItemRequest(absolute_path=str(sample)),
    ]), session, device_id='other-device')
    result = core.sync_device_file_records(DeviceFileSyncRequest(
        items=[], mark_missing_as_dangling=True, scope_prefixes=[str(sample.parent)],
    ), session, device_id='synthetic-device')
    assert result['dangling_count'] == 1
    records = session.exec(select(DeviceFile)).all()
    assert next(x for x in records if x.device_id == 'other-device').absolute_path == str(sample)
    assert next(x for x in records if x.absolute_path == other_path).match_status == 'matched'
    renamed = sample.parent / 'renamed.txt'
    renamed.write_bytes(sample.read_bytes())
    rebound = scan(session, renamed)
    assert rebound['rebound_count'] == 1
    assert rebound['items'][0]['id'] == first['id']


def test_hash_failure_does_not_reconcile_and_next_scan_recovers(session, sample, monkeypatch):
    real = core._compute_file_sha256
    def fail(path):
        raise OSError('synthetic unreadable input')
    monkeypatch.setattr(core, '_compute_file_sha256', fail)
    with pytest.raises(HTTPException) as exc:
        scan(session, sample)
    assert exc.value.status_code == 500
    assert session.exec(select(DeviceFile)).all() == []
    monkeypatch.setattr(core, '_compute_file_sha256', real)
    assert scan(session, sample)['created_count'] == 1


def test_sync_projects_metadata_and_retains_validation_error(session, sample):
    result = core.sync_device_file_records(DeviceFileSyncRequest(items=[DeviceFileSyncItemRequest(
        absolute_path=str(sample), file_size=23, duration_ms=1000, width_px=20,
        height_px=30, media_kind='image', mime_type='image/png', visual_hash='ff', weight=4,
    )]), session, device_id='synthetic-device')
    record = result['records'][0]
    assert (record['width_px'], record['height_px'], record['duration_ms'], record['weight']) == (20, 30, 1000, 4)
    assert record['visual_hash'] == 'ff'
    with pytest.raises(HTTPException) as exc:
        core.sync_device_file_records(DeviceFileSyncRequest(
            items=[], mark_missing_as_dangling=True, scope_prefixes=[],
        ), session, device_id='synthetic-device')
    assert exc.value.status_code == 400
    assert len(session.exec(select(DeviceFile)).all()) == 1


def test_rating_hook_failure_preserves_committed_weight_then_recovers(session, sample, monkeypatch):
    from backend.plugins import extensions
    def fail(*args, **kwargs):
        assert kwargs['new_weight'] == 3 and kwargs['previous_weight'] == 0
        raise OSError('synthetic hook failure')
    monkeypatch.setattr(extensions, 'plugin_values', fail)
    request = DeviceFileWeightUpdateRequest(absolute_path=str(sample), weight=3)
    response = core.update_device_file_weight_for_request(request, session, device_id='synthetic-device')
    assert response['weight'] == 3
    session.expire_all()
    record = session.exec(select(DeviceFile)).one()
    assert record.weight == 3
    calls = []
    def success(*args, **kwargs):
        calls.append(kwargs)
        return [{'synthetic_hook': True}]
    monkeypatch.setattr(extensions, 'plugin_values', success)
    request.weight = 5
    response = core.update_device_file_weight_for_request(request, session, device_id='synthetic-device')
    assert response['weight'] == 5 and response['synthetic_hook']
    assert calls[0]['previous_weight'] == 3
    assert len(session.exec(select(DeviceFile)).all()) == 1


def test_missing_path_and_directory_rating_errors(session, sample):
    with pytest.raises(HTTPException) as exc:
        scan(session, sample.parent / 'missing')
    assert exc.value.status_code == 404
    with pytest.raises(HTTPException) as exc:
        core.update_device_file_weight_for_request(
            DeviceFileWeightUpdateRequest(absolute_path=str(sample.parent), weight=1),
            session, device_id='synthetic-device',
        )
    assert exc.value.status_code == 400


def test_legacy_exports_are_same_owner():
    from backend.api.routes.resources import filesystem as api
    for name in ('_iter_scan_files', '_guess_scan_file_metadata', '_should_hash_scanned_file',
                 '_collect_device_file_scan_items', '_load_device_file_scan_context',
                 'sync_device_file_records', 'scan_device_file_records', 'update_device_file_weight_for_request'):
        assert getattr(api, name) is getattr(core, name)


def test_import_has_no_http_dependency_or_background_start(tmp_path):
    script = '''
import importlib.abc, subprocess, sys, threading
from unittest.mock import patch
class DenyApi(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'backend.api' or fullname.startswith('backend.api.'):
            raise AssertionError(fullname)
sys.meta_path.insert(0, DenyApi())
with patch.object(threading.Thread, 'start', side_effect=AssertionError('thread started')), patch.object(subprocess, 'Popen', side_effect=AssertionError('process started')):
    from backend.core.devices import file_catalog
    assert callable(file_catalog.scan_device_file_records)
'''
    result = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, 'CODEYUN_ENV': 'test', 'CODEYUN_LOAD_DOTENV': '0',
             'CODEYUN_DATA_DIR': str(tmp_path / 'data'), 'CODEYUN_MACHINE_STATE_DIR': str(tmp_path / 'machine')},
        capture_output=True, text=True, timeout=40,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert result.returncode == 0, result.stdout + result.stderr
