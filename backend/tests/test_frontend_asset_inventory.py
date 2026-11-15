from backend.core.runtime.frontend_asset_inventory import frontend_asset_closure
from backend.core.runtime.frontend_asset_retention import retain_frontend_assets, prune_frontend_releases


def test_sync_removes_old_artifacts_and_keeps_current_source_download(tmp_path, monkeypatch):
    import json
    from pathlib import Path
    from backend.core.runtime.frontend_asset_inventory import synchronize_frontend_plugin
    build, output = tmp_path / 'build', tmp_path / 'output'
    for path in (build, output):
        (path / 'assets').mkdir(parents=True)
    for name in ('embed.html', 'plate.html', 'assets/current.js'):
        (build / name).write_text(name)
    (output / 'assets/old.js').write_text('obsolete')
    (output / 'source.zip').write_bytes(b'corresponding source')
    plans = []
    def cleanup(command, **kwargs):
        plan = json.loads(Path(command[command.index('-Plan') + 1]).read_text())
        plans.append(plan)
        for name in plan['files']:
            Path(name).unlink()
    monkeypatch.setattr('backend.core.services.launcher.run_quiet', cleanup)
    result = synchronize_frontend_plugin(build, output)
    assert result['removed_files'] == 1
    assert not (output / 'assets/old.js').exists()
    assert (output / 'source.zip').read_bytes() == b'corresponding source'
    assert set(json.loads((output / '.build-manifest.json').read_text())) == {'embed.html', 'plate.html', 'assets/current.js'}


def test_inventory_includes_lazy_preloads_workers_fonts_and_ignores_old_builds(tmp_path):
    (tmp_path / 'assets').mkdir()
    files = {
        'embed.html': '<script src="./assets/main-123.js"></script>',
        'plate.html': '<script src="./assets/plate-456.js"></script>',
        'assets/main-123.js': 'import("./lazy-abc.js"); new URL("worker-xyz.js",import.meta.url)',
        'assets/plate-456.js': 'const deps=["assets/body-123.css"]',
        'assets/lazy-abc.js': 'export const x=1',
        'assets/worker-xyz.js': 'onmessage=()=>{}',
        'assets/body-123.css': 'src:url(./font-abc.woff2)',
        'assets/font-abc.woff2': 'font',
        'assets/main-old.js': 'obsolete',
    }
    for name, content in files.items():
        (tmp_path / name).write_text(content)
    assert frontend_asset_closure(str(tmp_path), ['embed.html', 'plate.html']) == {
        name for name in files if name.startswith('assets/') and name != 'assets/main-old.js'}


def test_plugin_retention_does_not_inherit_history_from_previous_release(tmp_path):
    releases = tmp_path / 'releases'
    for name in ('001', '002', '003'):
        plugin = releases / name / 'plugins/project-graph'
        (plugin / 'assets').mkdir(parents=True)
        (plugin / 'embed.html').write_text(f'<script src="./assets/main-{name}.js"></script>')
        (plugin / 'assets' / f'main-{name}.js').write_text(name)
        (plugin / 'assets' / 'inherited-obsolete.js').write_text('stale')
    current = releases / '003'
    preview = retain_frontend_assets(str(tmp_path), str(current), dry_run=True)
    assert preview['pruned_assets'] == 1
    assert (current / 'plugins/project-graph/assets/inherited-obsolete.js').exists()
    retain_frontend_assets(str(tmp_path), str(current))
    assert sorted(p.name for p in (current / 'plugins/project-graph/assets').iterdir()) == ['main-002.js', 'main-003.js']
    # The next release must not recursively inherit 002 through 003.
    next_plugin = releases / '004/plugins/project-graph'
    (next_plugin / 'assets').mkdir(parents=True)
    (next_plugin / 'embed.html').write_text('<script src="./assets/main-004.js"></script>')
    (next_plugin / 'assets/main-004.js').write_text('004')
    retain_frontend_assets(str(tmp_path), str(releases / '004'))
    assert sorted(p.name for p in (next_plugin / 'assets').iterdir()) == ['main-003.js', 'main-004.js']


def test_release_cleanup_keeps_current_and_one_previous_and_rejects_git(tmp_path):
    import pytest
    for name in ('001', '002', '003'):
        (tmp_path / 'releases' / name).mkdir(parents=True)
        (tmp_path / 'releases' / name / 'index.html').write_text(name)
    result = prune_frontend_releases(str(tmp_path), str(tmp_path / 'releases/003'), dry_run=True)
    assert len(result['removed_releases']) == 1
    assert (tmp_path / 'releases/001').exists()
    (tmp_path / 'releases/001/.git').mkdir()
    with pytest.raises(ValueError, match='Unsafe'):
        prune_frontend_releases(str(tmp_path), str(tmp_path / 'releases/003'))
    (tmp_path / 'releases/001/.git').rmdir()
    prune_frontend_releases(str(tmp_path), str(tmp_path / 'releases/003'))
    assert sorted(p.name for p in (tmp_path / 'releases').iterdir()) == ['002', '003']
