import json
import subprocess
import sys

import pytest
from backend.core.runtime.frontend_asset_retention import retain_frontend_assets, asset_retention_program


def test_only_previous_release_assets_survive_and_current_entry_is_preserved(tmp_path):
    releases = tmp_path / 'releases'
    for name in ('001', '002', '003'):
        (releases / name / 'assets').mkdir(parents=True)
        (releases / name / 'index.html').write_text(name)
    (releases / '001/assets/pdf-old.js').write_text('old PDF module')
    (releases / '002/assets/book-old.js').write_text('old book module')
    (releases / '002/assets/common.js').write_text('old common')
    (releases / '003/assets/common.js').write_text('current common')
    target = releases / '003'
    program = asset_retention_program(str(tmp_path), str(target))
    result = subprocess.run([sys.executable, '-c', program], check=True, capture_output=True, text=True)
    assert json.loads(result.stdout)['retained_assets'] == 1
    assert not (target / 'assets/pdf-old.js').exists()
    assert (target / 'assets/book-old.js').read_text() == 'old book module'
    assert (target / 'assets/common.js').read_text() == 'current common'
    assert (target / 'index.html').read_text() == '003'
    assert retain_frontend_assets(str(tmp_path), str(target))['retained_assets'] == 0


def test_nested_viewer_assets_and_path_boundary(tmp_path):
    old = tmp_path / 'releases/001/plugins/project-graph/assets'
    old.mkdir(parents=True)
    (old / 'module.js').write_text('module')
    target = tmp_path / 'releases/002'
    target.mkdir()
    retain_frontend_assets(str(tmp_path), str(target))
    assert (target / 'plugins/project-graph/assets/module.js').read_text() == 'module'
    with pytest.raises(ValueError):
        retain_frontend_assets(str(tmp_path), str(tmp_path))


def test_vite_manifests_bound_retention_and_prune_copied_stale_assets(tmp_path):
    releases = tmp_path / 'releases'
    old = releases / '001'
    current = releases / '002'
    for release in (old, current):
        (release / '.vite').mkdir(parents=True)
        (release / 'assets').mkdir()
    (old / 'assets/known.js').write_text('old')
    (old / 'assets/known.js.gz').write_text('old gz')
    (old / 'assets/not-referenced.js').write_text('stale')
    (old / '.vite/manifest.json').write_text(json.dumps({'entry': {'file': 'known.js'}}), encoding='utf-8')
    (current / 'assets/current.js').write_text('current')
    (current / 'assets/copied-stale.js').write_text('stale copy')
    (current / '.vite/manifest.json').write_text(json.dumps({'entry': {'file': 'current.js'}}), encoding='utf-8')

    result = retain_frontend_assets(str(tmp_path), str(current))

    assert (current / 'assets/known.js').read_text() == 'old'
    assert (current / 'assets/known.js.gz').read_text() == 'old gz'
    assert (current / 'assets/current.js').read_text() == 'current'
    assert not (current / 'assets/not-referenced.js').exists()
    assert not (current / 'assets/copied-stale.js').exists()
    assert result['retained_assets'] == 2
    assert result['pruned_assets'] == 1


def test_deployment_manifest_keeps_workers_missing_from_vite_manifest(tmp_path):
    current = tmp_path / 'releases/current'
    (current / 'assets').mkdir(parents=True)
    (current / '.vite').mkdir()
    (current / '.vite/manifest.json').write_text(json.dumps({'entry': {'file': 'assets/main.js'}}))
    files = ['assets/main.js', 'assets/map.worker.js', 'assets/map.worker.js.gz']
    for name in [*files, 'assets/stale.js']:
        (current / name).write_text(name)
    (current / '.deploy-manifest.json').write_text(json.dumps({name: 'hash' for name in files}))
    retain_frontend_assets(str(tmp_path), str(current))
    assert all((current / name).exists() for name in files)
    assert not (current / 'assets/stale.js').exists()
