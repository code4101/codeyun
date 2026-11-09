import hashlib
import json
from pathlib import Path
import zipfile

import pytest

from backend.core.skilldep_materials import delivery_export as d


def file_entry(path, data):
    return {'path': path, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def test_export_removes_data_layer_preserves_contents_and_resumes(tmp_path):
    source = tmp_path/'source'; source.mkdir()
    f = source/'lesson.txt'; f.write_bytes(b'accepted data')
    original = f.stat().st_mtime_ns
    entry = {**file_entry('data/lesson.txt', f.read_bytes()), 'source': str(f), 'relative_path': 'lesson.txt'}
    target = tmp_path/'out'/'material.zip'; receipt = tmp_path/'state'/'receipt.json'
    result = d.build_archive(target, [entry], 'description', receipt_path=receipt)
    with zipfile.ZipFile(target) as z:
        assert 'lesson.txt' in z.namelist() and not any(n.startswith('data/') for n in z.namelist())
        assert z.read('lesson.txt') == b'accepted data'
    assert f.stat().st_mtime_ns == original
    assert d.build_archive(target, [entry], 'description', receipt_path=receipt) == result


def test_independent_batches_do_not_share_remote_operation_or_worker_lock(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from backend.core.baidu_netdisk import automation, automation_config
    from backend.core.jobs.local_runtime import get_local_job_spec
    calls = []
    service = SimpleNamespace(ensure_directory=lambda op, *a, **kw:
                              calls.append(op) or {'status': 'completed'})
    monkeypatch.setattr(automation, 'NetdiskAutomation', lambda cfg: service)
    monkeypatch.setattr(automation_config, 'load_automation_config', lambda: None)
    keys = []
    for name in ('baseline', 'supplement'):
        state = tmp_path/name
        d.write_json(state/'plan.json', {'output': str(tmp_path/'out'/name), 'items': [],
                                        'remote_parent': '/delivery/'+name, 'held': []})
        context = SimpleNamespace(heartbeat=lambda **kw: None)
        d.run_delivery(context, {'state': str(state)})
        keys.append(get_local_job_spec('skilldep.delivery-export').resource_key({'state': str(state)}))
    assert len(set(calls)) == 2
    assert len(set(keys)) == 2


def test_export_refuses_changed_accepted_payload(tmp_path):
    f = tmp_path/'data.txt'; f.write_bytes(b'changed')
    entry = {**file_entry('data/data.txt', b'accepted'), 'source': str(f), 'relative_path': 'data.txt'}
    target = tmp_path/'out'/'material.zip'
    with pytest.raises(ValueError, match='Source differs'):
        d.build_archive(target, [entry], 'description')
    assert not target.exists()


def test_partition_keeps_shapefile_siblings_together_and_rejects_single_oversize():
    files = [{'relative_path': 'map/a.shp', 'bytes': 6}, {'relative_path': 'map/a.dbf', 'bytes': 3},
             {'relative_path': 'other/b.csv', 'bytes': 8}]
    parts = d.partition(files, 10)
    assert sorted(sum(f['bytes'] for f in p) for p in parts) == [8, 9]
    with pytest.raises(ValueError): d.partition([{'relative_path': 'x', 'bytes': 11}], 10)
    with pytest.raises(ValueError): d.business_path('data/../outside')


def test_plan_excludes_unregistered_files_and_holds_changed_manifest(tmp_path, monkeypatch):
    official = tmp_path/'official'; root = official/'domain'/'sub'/'material_sd-0123456789ab'
    (root/'data').mkdir(parents=True)
    (root/'data'/'known.txt').write_bytes(b'known')
    (root/'data'/'not-accepted.txt').write_bytes(b'not accepted')
    entries = [file_entry('data/known.txt', b'known')]
    raw = json.dumps({'files': entries}).encode()
    (root/'manifest.json').write_bytes(raw)
    mid = 'sd-0123456789ab'
    snapshot = tmp_path/'snapshot.json'; inventory = tmp_path/'inventory.json'
    d.write_json(snapshot, {'accepted': {'data': [mid]}, 'finalizations': {'data': {'items': [
        {'root': 'local', 'material_id': mid, 'manifest_sha256': hashlib.sha256(raw).hexdigest()}]}}})
    d.write_json(inventory, [{'id': mid, 'name': 'material', 'path': str(root), 'visible_files': entries}])
    monkeypatch.setattr(d, 'FINAL_LOCAL_ROOT', official)
    plan = d.prepare_plan(inventory, snapshot, tmp_path/'output', tmp_path/'state')
    item = d.read_json(tmp_path/'state'/'items'/f'{mid}.json')
    assert [f['relative_path'] for f in item['archives'][0]['files']] == ['known.txt']
    assert len(plan['items']) == 1 and not plan['held']
    (root/'manifest.json').write_text(json.dumps({'files': [file_entry('data/known.txt', b'new')]}))
    changed = d.prepare_plan(inventory, snapshot, tmp_path/'out2', tmp_path/'state2')
    assert not changed['items'] and changed['held'][0]['id'] == mid
