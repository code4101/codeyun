"""Incremental frontend release: manifest delta, hard-link apply that never touches the live release, verification."""
import json
import subprocess
import sys
import zipfile

import pytest

from backend.core.runtime.frontend_delta import (MANIFEST, apply_frontend_delta, delta_program, dist_manifest,
                                                 manifest_delta, write_delta_zip, available_manifest_program)


def build(root, files):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding='utf-8')
    return dist_manifest(root)


def test_delta_lists_changed_new_and_removed_files(tmp_path):
    old = build(tmp_path / 'a', {'index.html': '1', 'assets/x.js': 'x', 'assets/gone.js': 'g'})
    new = build(tmp_path / 'b', {'index.html': '2', 'assets/x.js': 'x', 'assets/new.js': 'n'})
    assert manifest_delta(new, old) == (['assets/new.js', 'index.html'], ['assets/gone.js'])


def test_missing_unchanged_worker_is_repaired_by_delta(tmp_path):
    files = {'index.html': 'same', 'assets/map.worker.js': 'worker'}
    live, dist = tmp_path / 'live', tmp_path / 'dist'
    old = build(live, files)
    (live / MANIFEST).write_text(json.dumps(old), encoding='utf-8')
    (live / 'assets/map.worker.js').unlink()
    program = available_manifest_program(str(live))
    result = subprocess.run([sys.executable, '-c', program], check=True, capture_output=True, text=True)
    actual = json.loads(result.stdout)
    new = build(dist, files)
    changed, removed = manifest_delta(new, actual)
    assert changed == ['assets/map.worker.js']
    archive = write_delta_zip(dist, tmp_path / 'repair.zip', new, changed, removed)
    apply_frontend_delta(str(live), str(tmp_path / 'next'), str(archive))
    assert (tmp_path / 'next/assets/map.worker.js').read_text() == 'worker'


def test_apply_builds_the_new_release_without_touching_the_live_one(tmp_path):
    live = tmp_path / 'releases' / 'live'; live_files = {'index.html': 'old', 'assets/x.js': 'x', 'assets/gone.js': 'g'}
    manifest_old = build(live, live_files); (live / MANIFEST).write_text(json.dumps(manifest_old), encoding='utf-8')
    dist = tmp_path / 'dist'; manifest = build(dist, {'index.html': 'new', 'assets/x.js': 'x', 'assets/new.js': 'n'})
    changed, removed = manifest_delta(manifest, manifest_old)
    zip_path = write_delta_zip(dist, tmp_path / 'delta.zip', manifest, changed, removed)
    with zipfile.ZipFile(zip_path) as archive:
        assert 'assets/x.js' not in archive.namelist(), 'unchanged files do not travel'
    release = tmp_path / 'releases' / 'next'
    result = apply_frontend_delta(str(live), str(release), str(zip_path))
    assert result['files'] == 3 and result['removed'] == 1
    assert (release / 'index.html').read_text() == 'new' and (release / 'assets/new.js').exists() and not (release / 'assets/gone.js').exists()
    assert (live / 'index.html').read_text() == 'old' and (live / 'assets/gone.js').exists(), 'live release untouched (no shared-inode writes)'


def test_verification_failure_removes_the_partial_release(tmp_path):
    live = tmp_path / 'live'; build(live, {'index.html': 'old'})
    dist = tmp_path / 'dist'; build(dist, {'index.html': 'new'})
    lying = {'index.html': 'new', 'assets/missing.js': '0' * 64}  # the live release lacks a file the manifest expects
    zip_path = write_delta_zip(dist, tmp_path / 'delta.zip', lying, ['index.html'], [])
    with pytest.raises(SystemExit, match='verification failed'):
        apply_frontend_delta(str(live), str(tmp_path / 'next'), str(zip_path))
    assert not (tmp_path / 'next').exists()


def test_unmanaged_compressed_sidecars_cannot_override_current_release(tmp_path):
    live = tmp_path / 'live'
    old = build(live, {'index.html': 'old', 'unchanged.json': 'same'})
    build(live, {'index.html.br': 'stale index', 'unchanged.json.gz': 'stale sidecar',
                 'assets/retained.js': 'old asset', 'assets/retained.js.br': 'old asset compressed'})
    dist = tmp_path / 'dist'
    manifest = build(dist, {'index.html': 'new', 'index.html.gz': 'current compressed', 'unchanged.json': 'same'})
    changed, removed = manifest_delta(manifest, old)
    archive = write_delta_zip(dist, tmp_path / 'delta.zip', manifest, changed, removed)
    release = tmp_path / 'next'
    apply_frontend_delta(str(live), str(release), str(archive))
    assert not (release / 'index.html.br').exists()
    assert not (release / 'unchanged.json.gz').exists()
    assert (release / 'index.html.gz').read_text() == 'current compressed'
    assert (release / 'assets/retained.js.br').exists()
    assert (live / 'index.html.br').read_text() == 'stale index'


def test_remote_program_is_the_same_tested_function(tmp_path):
    live = tmp_path / 'live'; build(live, {'index.html': 'old'})
    dist = tmp_path / 'dist'; manifest = build(dist, {'index.html': 'new'})
    zip_path = write_delta_zip(dist, tmp_path / 'd.zip', manifest, ['index.html'], [])
    out = subprocess.run([sys.executable, '-c', delta_program(str(live), str(tmp_path / 'next'), str(zip_path))], capture_output=True, text=True, check=True)
    assert json.loads(out.stdout)['files'] == 1


def test_upload_falls_back_to_the_whole_archive_without_a_live_manifest(monkeypatch, tmp_path):
    from backend.core.runtime import public_frontend_deploy as deploy
    logs = []
    monkeypatch.setattr(deploy, '_append_log', lambda title, lines=None: logs.append(title))
    class NoManifest:
        def open(self, path): raise FileNotFoundError(path)
    assert deploy._upload_delta(object(), NoManifest(), {}, '/var/www/x', '/var/www/x/releases/1', '1', {}) is False
    assert logs == ['增量上传不可用，改为整包上传']


def test_failed_delta_apply_falls_back_and_cleans_the_local_zip(monkeypatch, tmp_path):
    from backend.core.runtime import public_frontend_deploy as deploy
    dist = tmp_path / 'dist'; build(dist, {'index.html': 'new'})
    monkeypatch.setattr(deploy, '_dist_dir', lambda: dist)
    monkeypatch.setattr(deploy, '_manifest_cache_path', lambda: tmp_path / 'manifest-cache.json')
    monkeypatch.setattr(deploy, '_append_log', lambda title, lines=None: None)
    monkeypatch.setattr(deploy, '_upload_file_chunked', lambda *args: None)
    monkeypatch.setattr(deploy.tempfile, 'gettempdir', lambda: str(tmp_path))
    commands = []
    def failing(client, command, **kwargs):
        if 'available_deployment_manifest' in command:
            return json.dumps({'index.html': 'old'}), ''
        commands.append(command); raise deploy.PublicFrontendDeployError('verification failed')
    monkeypatch.setattr(deploy, '_run_ssh', failing)
    class Sftp:
        def open(self, path):
            import io
            return io.BytesIO(json.dumps({'index.html': 'old'}).encode())
        def put(self, local, remote): self.sent = (local, remote)
    assert deploy._upload_delta(object(), Sftp(), {}, '/var/www/x', '/var/www/x/releases/2', '2', {}) is False
    assert 'apply_frontend_delta' in commands[0] and commands[0].rstrip().endswith('exit $code'), 'remote zip removed either way'
    assert not list(tmp_path.glob('codeyun-frontend-delta-*.zip'))


def test_small_delta_reuses_the_existing_sftp_connection(monkeypatch, tmp_path):
    from backend.core.runtime import public_frontend_deploy as deploy
    dist = tmp_path / 'dist'
    build(dist, {'index.html': 'new entry', 'assets/page.js': 'new page'})
    monkeypatch.setattr(deploy, '_dist_dir', lambda: dist)
    monkeypatch.setattr(deploy, '_manifest_cache_path', lambda: tmp_path / 'cache.json')
    monkeypatch.setattr(deploy.tempfile, 'gettempdir', lambda: str(tmp_path))
    monkeypatch.setattr(deploy, '_append_log', lambda *a, **k: None)
    monkeypatch.setattr(deploy, '_run_ssh', lambda *a, **k: ('{}', ''))
    def unexpected(*args):
        raise AssertionError('small delta must not open more SSH connections')
    monkeypatch.setattr(deploy, '_upload_file_chunked', unexpected)
    sent = []
    class Sftp:
        def put(self, local, remote):
            sent.append((remote, __import__('pathlib').Path(local).read_bytes()))
    timings = {}
    assert deploy._upload_delta(object(), Sftp(), {}, '/var/www/x', '/var/www/x/releases/2', '2', timings)
    assert len(sent) == 1 and sent[0][1].startswith(b'PK')
    assert timings['delta_files'] == 2


def test_a_connect_timeout_to_yun_is_retried(monkeypatch, tmp_path):
    import socket, types
    from backend.core.runtime import public_frontend_deploy as deploy
    attempts = []
    class Client:
        def set_missing_host_key_policy(self, policy): pass
        def connect(self, *args, **kwargs):
            attempts.append(1)
            if len(attempts) == 1: raise socket.timeout('timed out')
        def close(self): pass
    monkeypatch.setitem(__import__('sys').modules, 'paramiko', types.SimpleNamespace(SSHClient=Client, AutoAddPolicy=lambda: None))
    monkeypatch.setattr(deploy, '_ssh_config', lambda: {'host': 'h', 'port': 22, 'username': 'u', 'password': 'p'})
    monkeypatch.setattr(deploy, '_append_log', lambda *a, **k: None)
    monkeypatch.setattr(deploy, 'CONNECT_RETRY_SECONDS', 0)
    class Stop(Exception): pass
    def stop(*a, **k): raise Stop()
    monkeypatch.setattr(deploy, '_run_ssh', stop)
    with pytest.raises(Stop):
        deploy._deploy_zip_to_yun(None, '1')
    assert len(attempts) == 2


@pytest.mark.parametrize('upload_fails', [False, True])
def test_full_fallback_cleans_its_own_archive(monkeypatch, tmp_path, upload_fails):
    import types
    from backend.core.runtime import public_frontend_deploy as deploy
    archive = tmp_path / 'full.zip'
    def create(release):
        archive.write_bytes(b'build')
        return archive
    class Sftp:
        def close(self): pass
    class Client:
        def set_missing_host_key_policy(self, policy): pass
        def connect(self, *args, **kwargs): pass
        def open_sftp(self): return Sftp()
        def close(self): pass
    monkeypatch.setitem(sys.modules, 'paramiko', types.SimpleNamespace(SSHClient=Client, AutoAddPolicy=lambda: None))
    monkeypatch.setattr(deploy, '_ssh_config', lambda: {'host': 'h', 'port': 22, 'username': 'u', 'password': 'p'})
    monkeypatch.setattr(deploy, '_run_ssh', lambda *a, **k: ('', ''))
    monkeypatch.setattr(deploy, '_append_log', lambda *a, **k: None)
    monkeypatch.setattr(deploy, '_upload_delta', lambda *a, **k: False)
    monkeypatch.setattr(deploy, '_create_dist_zip', create)
    def upload(config, local, remote):
        assert local == archive and archive.is_file()
        if upload_fails:
            raise OSError('upload interrupted')
    monkeypatch.setattr(deploy, '_upload_file_chunked', upload)
    if upload_fails:
        with pytest.raises(OSError, match='interrupted'):
            deploy._deploy_zip_to_yun(None, '1')
    else:
        deploy._deploy_zip_to_yun(None, '1')
    assert not archive.exists()



def test_chunked_upload_retries_and_verifies_the_assembled_size(monkeypatch, tmp_path):
    import types
    from backend.core.runtime import public_frontend_deploy as deploy
    local = tmp_path / 'release.zip'
    local.write_bytes(b'abcdefghi')
    uploaded = []
    attempts = {'count': 0}
    commands = []
    timeouts = []
    class Sftp:
        def get_channel(self):
            return types.SimpleNamespace(settimeout=lambda seconds: timeouts.append(seconds))
        def remove(self, path): pass
        def putfo(self, payload, remote, *, file_size, confirm):
            attempts['count'] += 1
            if attempts['count'] == 2:
                raise OSError('gateway closed upload')
            data = payload.read()
            assert len(data) == file_size and confirm
            uploaded.append((remote, data))
        def close(self): pass
    class Client:
        def set_missing_host_key_policy(self, policy): pass
        def connect(self, *args, **kwargs): pass
        def get_transport(self):
            return types.SimpleNamespace(set_keepalive=lambda seconds: None)
        def open_sftp(self): return Sftp()
        def close(self): pass
    monkeypatch.setitem(sys.modules, 'paramiko', types.SimpleNamespace(SSHClient=Client, AutoAddPolicy=lambda: None))
    monkeypatch.setattr(deploy, 'UPLOAD_CHUNK_BYTES', 4)
    monkeypatch.setattr(deploy, 'CONNECT_RETRY_SECONDS', 0)
    monkeypatch.setattr(deploy, '_append_log', lambda *args, **kwargs: None)
    monkeypatch.setattr(deploy, '_run_ssh', lambda client, command, **kwargs: commands.append(command) or ('', ''))

    deploy._upload_file_chunked(
        {'host': 'h', 'port': 22, 'username': 'u', 'password': 'p'},
        local,
        '/tmp/release.zip',
    )

    assert [data for _remote, data in uploaded] == [b'abcd', b'efgh', b'i']
    assert timeouts and set(timeouts) == {30}, 'a stalled SFTP request must time out before retrying'
    assert '/tmp/release.zip.part0002' in commands[-1]
    assert 'stat -c%s' in commands[-1] and '-eq 9' in commands[-1]


def test_failed_full_packaging_removes_partial_archive(monkeypatch, tmp_path):
    from backend.core.runtime import public_frontend_deploy as deploy
    dist = tmp_path / 'dist'
    build(dist, {'index.html': 'entry', 'assets/app.js': 'app'})
    monkeypatch.setattr(deploy, '_dist_dir', lambda: dist)
    monkeypatch.setattr(deploy.tempfile, 'gettempdir', lambda: str(tmp_path))
    def fail(*args):
        raise OSError('manifest interrupted')
    monkeypatch.setattr(deploy, 'dist_manifest', fail)
    with pytest.raises(OSError, match='interrupted'):
        deploy._create_dist_zip('partial')
    assert not list(tmp_path.glob('codeyun-frontend-dist-*.zip'))


def test_manifest_cache_rehashes_only_touched_files(tmp_path, monkeypatch):
    import hashlib as real
    from backend.core.runtime import frontend_delta
    dist = tmp_path / 'dist'; build(dist, {'a.js': 'a', 'b.js': 'b'})
    cache = tmp_path / 'cache.json'
    first = dist_manifest(dist, cache)
    hashed = []
    class Spy:
        @staticmethod
        def sha256(data):
            hashed.append(data); return real.sha256(data)
    monkeypatch.setattr(frontend_delta, 'hashlib', Spy)
    import os, time
    (dist / 'b.js').write_text('b2', encoding='utf-8'); os.utime(dist / 'b.js', ns=(time.time_ns(), time.time_ns() + 10**9))
    second = dist_manifest(dist, cache)
    assert hashed == [b'b2'] and second['a.js'] == first['a.js'] and second['b.js'] != first['b.js']


def test_retention_scans_only_the_newest_earlier_releases(tmp_path):
    import os
    from backend.core.runtime.frontend_asset_retention import retain_frontend_assets
    releases = tmp_path / 'releases'
    for name in ('001', '002', '003', '004'):
        (releases / name / 'assets').mkdir(parents=True); (releases / name / 'assets' / f'{name}.js').write_text(name)
        os.utime(releases / name, ns=(int(name) * 10**9, int(name) * 10**9))
    result = retain_frontend_assets(str(tmp_path), str(releases / '004'))
    kept = sorted(p.name for p in (releases / '004' / 'assets').iterdir())
    assert kept == ['003.js', '004.js'] and result['retained_assets'] == 1


def test_plugin_only_changes_are_synced_without_a_vite_build(tmp_path, monkeypatch):
    from backend.core.runtime import public_frontend_deploy as deploy
    frontend = tmp_path / 'frontend'
    (frontend / 'src').mkdir(parents=True); (frontend / 'src' / 'main.ts').write_text('x')
    (frontend / 'public' / 'plugins' / 'pg').mkdir(parents=True); (frontend / 'public' / 'plugins' / 'pg' / 'a.js').write_text('1')
    (frontend / 'dist' / 'plugins' / 'pg').mkdir(parents=True); (frontend / 'dist' / 'plugins' / 'pg' / 'old.js').write_text('gone')
    monkeypatch.setattr(deploy, '_frontend_dir', lambda: frontend)
    monkeypatch.setattr(deploy, '_dist_dir', lambda: frontend / 'dist')
    monkeypatch.setattr(deploy, '_lingnet_web_dir', lambda: tmp_path / 'none')
    source = deploy.compute_frontend_fingerprint(exclude_plugins=True)['fingerprint']
    (frontend / 'public' / 'plugins' / 'pg' / 'a.js').write_text('2')
    assert deploy.compute_frontend_fingerprint(exclude_plugins=True)['fingerprint'] == source, 'plugin products do not count as site sources'
    assert deploy.compute_frontend_fingerprint()['fingerprint'] != source
    assert deploy._sync_plugin_products() == 1
    assert (frontend / 'dist' / 'plugins' / 'pg' / 'a.js').read_text() == '2' and not (frontend / 'dist' / 'plugins' / 'pg' / 'old.js').exists()


def test_precompress_is_deterministic_incremental_and_prunes_orphans(tmp_path):
    import gzip
    from backend.core.runtime.frontend_delta import precompress
    dist = tmp_path / 'dist'; build(dist, {'a.js': 'x' * 5000, 'tiny.js': 'x', 'img.png': 'p' * 5000})
    import brotli
    assert precompress(dist) == 2 and gzip.decompress((dist / 'a.js.gz').read_bytes()) == b'x' * 5000
    assert brotli.decompress((dist / 'a.js.br').read_bytes()) == b'x' * 5000
    assert not (dist / 'tiny.js.gz').exists() and not (dist / 'img.png.gz').exists()
    first = (dist / 'a.js.gz').read_bytes()
    assert precompress(dist) == 0, 'unchanged sources are not recompressed'
    (dist / 'a.js.gz').unlink(); precompress(dist)
    assert (dist / 'a.js.gz').read_bytes() == first, 'same bytes every time (no name or timestamp in the header)'
    (dist / 'a.js').unlink(); precompress(dist)
    assert not (dist / 'a.js.gz').exists() and not (dist / 'a.js.br').exists()


def test_compression_survives_dist_rebuild_only_for_identical_source(tmp_path, monkeypatch):
    import gzip
    import brotli
    from backend.core.runtime.frontend_delta import precompress, capture_frontend_compression
    dist = tmp_path / 'dist'
    build(dist, {'stable.js': 'stable' * 2000, 'changed.js': 'old' * 2000})
    precompress(dist)
    snapshot = capture_frontend_compression(dist)
    expected = (dist / 'stable.js.gz').read_bytes()
    for path in [*dist.glob('*.gz'), *dist.glob('*.br')]:
        path.unlink()
    (dist / 'changed.js').write_text('new' * 2000)
    real = brotli.compress
    compressed = []
    def compress(data, **kwargs):
        compressed.append(data)
        return real(data, **kwargs)
    monkeypatch.setattr(brotli, 'compress', compress)
    precompress(dist, previous=snapshot)
    assert compressed == [b'new' * 2000], 'unchanged bundles reuse bytes, changed bundles are recompressed'
    assert (dist / 'stable.js.gz').read_bytes() == expected
    assert gzip.decompress((dist / 'changed.js.gz').read_bytes()) == b'new' * 2000
