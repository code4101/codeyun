import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from types import SimpleNamespace

import pytest

from backend.core.runtime import lingnet_cutover as cutover


def test_hold_requires_live_support_and_the_original_owner(tmp_path, monkeypatch):
    monkeypatch.setattr(cutover, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    marker = cutover.hold_marker('legacy')

    def unavailable(_):
        raise RuntimeError('尚未装载')

    monkeypatch.setattr(cutover, 'hold_status', unavailable)
    with pytest.raises(RuntimeError, match='尚未装载'):
        cutover.request_hold('legacy')
    assert not marker.exists()
    monkeypatch.setattr(cutover, 'hold_status', lambda _: {'state': 'open'})
    with pytest.raises(RuntimeError, match='没有接收停派编号'):
        cutover.request_hold('legacy')
    assert not marker.exists()
    monkeypatch.setattr(cutover, 'hold_status', lambda _: {'state': 'held', 'holdId': marker.read_text()}
                        if marker.exists() else {'state': 'open'})
    owner = cutover.request_hold('legacy')
    with pytest.raises(RuntimeError, match='已处于停派'):
        cutover.request_hold('legacy')
    with pytest.raises(RuntimeError, match='编号已变更'):
        cutover.release_hold('legacy', 'f' * 32)
    assert marker.read_text() == owner
    cutover.release_hold('legacy', owner)
    assert not marker.exists()


def test_capture_verifies_both_real_snapshots_and_rejects_a_restarted_writer(tmp_path, monkeypatch, request):
    from lingnet import Lingnet, ServiceHost
    from lingnet import migration_copy
    from backend.core.access import auth
    from backend.core.runtime import lingnet2_service
    from backend.core.services.launcher import node_script_command, run_quiet
    from backend.core.settings import ROOT_DIR
    from backend.plugins.modules.lingnet import CodeYunHost

    legacy = tmp_path / 'old'
    legacy.mkdir()
    Lingnet(ServiceHost(legacy)).node.config()
    home = tmp_path / 'home'
    home.mkdir()
    native = tmp_path / 'lingnet2' / 'workspace'
    native.mkdir(parents=True)
    repository = Path(ROOT_DIR).parent / 'lingnet2'
    setup = tmp_path / 'create-fixture.ts'
    spec = (repository / 'server' / 'repository.ts').as_uri()
    hold_spec = (repository / 'server' / 'migration-hold.ts').as_uri()
    setup.write_text(f'import {{ Repository }} from {json.dumps(spec)};\n'
                     f'import {{ backupWorkspaceScope }} from {json.dumps(hold_spec)};\n'
                     'const file = process.argv[2]; const db = new Repository(file); db.close();\n'
                     'console.log(backupWorkspaceScope(file));\n', encoding='utf-8')
    prepared = run_quiet([*node_script_command(setup), str(native / 'native.sqlite')], check=True, cwd=repository,
                         capture_output=True, text=True, encoding='utf-8')

    monkeypatch.setattr(cutover, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(CodeYunHost, 'lingnet_dir', lambda _: legacy)
    monkeypatch.setattr(Path, 'home', classmethod(lambda _: home))
    monkeypatch.delenv('DSH_HOME', raising=False)
    monkeypatch.setattr(auth, 'create_local_owner_session', lambda **_: {'access_token': 'fixture'})
    legacy_id, native_id = 'a' * 32, 'b' * 32
    runtimes = {'legacy': {'instance': '1' * 32, 'state': 'held', 'holdId': legacy_id},
                'native': {'instance': '2' * 32, 'state': 'held', 'holdId': native_id}}
    monkeypatch.setattr(cutover, 'hold_status', lambda target, _=None: runtimes[target])
    from backend.core.runtime.lingnet_service import PORT

    def source_instance(path, port, hold_id):
        assert (path, port, hold_id) == (legacy.resolve(), PORT, legacy_id)
        return runtimes['legacy']['instance']

    monkeypatch.setattr(migration_copy, 'source_runtime_instance', source_instance)

    class HoldStatus(BaseHTTPRequestHandler):
        def do_GET(self):
            assert self.path == lingnet2_service.MOUNT + '/api/runtime/migration-hold'
            assert self.headers.get('Authorization') == 'Bearer fixture'
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({**runtimes['native'], 'workspace': prepared.stdout.strip(), 'writes': 0}).encode())

    server = ThreadingHTTPServer(('127.0.0.1', 0), HoldStatus)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def close():
        server.shutdown()
        server.server_close()
        thread.join()

    request.addfinalizer(close)
    monkeypatch.setattr(lingnet2_service, 'ORIGIN', f'http://127.0.0.1:{server.server_port}')

    uploads = legacy / 'uploads'
    uploads.mkdir()
    (uploads / 'history.txt').write_text('fixture')
    seed = tmp_path / 'seed'
    migration_copy.stage_migration_copy(legacy, seed, mode='online-preview', runner_home=home, prepare_payload=True)
    sealed = tmp_path / 'capture'
    report = cutover.capture_cutover(sealed, legacy_id, native_id, seed)
    assert json.loads((sealed / 'capture.json').read_text()) == report
    assert report['reusedFiles'] == 1
    assert migration_copy.read_migration_copy(sealed / 'legacy')['copy_id'] == report['legacyCopyId']
    assert migration_copy.read_migration_copy(sealed / 'legacy')['sourceRuntimeInstance'] == report['instances']['legacy']
    assert json.loads((sealed / 'native' / 'manifest.json').read_text())['sha256'] == report['nativeBackupSha256']
    assert json.loads((sealed / 'native' / 'manifest.json').read_text())['sourceRuntimeInstance'] == report['instances']['native']

    stages = migration_copy.stage_migration_copy

    def restarted(*args, **kwargs):
        result = stages(*args, **kwargs)
        if not kwargs.get('dry_run'):
            runtimes['native']['instance'] = '3' * 32
        return result

    monkeypatch.setattr(migration_copy, 'stage_migration_copy', restarted)
    stale = tmp_path / 'restarted'
    with pytest.raises(RuntimeError, match='运行实例已变化'):
        cutover.capture_cutover(stale, legacy_id, native_id)
    assert not (stale / 'capture.json').exists()
