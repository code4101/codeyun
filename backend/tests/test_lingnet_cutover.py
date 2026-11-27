import json
from hashlib import sha256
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


def test_prepare_binds_both_captured_sources_and_publishes_only_after_all_checks(tmp_path, monkeypatch):
    import sys

    from lingnet import migration_copy
    from backend.core.access import auth
    from backend.plugins.modules.lingnet import CodeYunHost, PRODUCTION_IDENTITY_PATH

    monkeypatch.setattr(cutover, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(CodeYunHost, 'lingnet_dir', lambda _: tmp_path / 'old')
    monkeypatch.setattr(auth, 'create_local_owner_session', lambda **_: {'access_token': 'fixture'})
    captured = tmp_path / 'captured'
    captured.mkdir()
    runtime = tmp_path / 'lingnet2'
    runtime.mkdir()
    (runtime / 'runtime.json').write_text(json.dumps({'LINGNET2_CODEX_HOME': 'runner-home'}), encoding='utf-8')
    target = {'issuer': 'codeyun', 'verifier': 'http://127.0.0.1:8000' + PRODUCTION_IDENTITY_PATH,
              'origin': 'https://code4101.com'}
    mapping = tmp_path / 'input.json'
    plan = {'target': target, 'privateCards': [{'source': '1', 'sessions': []}]}
    mapping.write_text(json.dumps(plan), encoding='utf-8')
    holds = {'legacy': 'a' * 32, 'native': 'b' * 32}
    instances = {'legacy': '1' * 32, 'native': '2' * 32}
    expected = {'format': 'codeyun-lingnet-cutover-capture-v1', 'holds': holds, 'instances': instances,
                'legacyCopyId': '3' * 32, 'nativeBackupSha256': '4' * 64}
    (captured / 'capture.json').write_text(json.dumps(expected), encoding='utf-8')
    monkeypatch.setattr(migration_copy, 'read_migration_copy', lambda source: {
        'mode': 'stopped-copy', 'copy_id': expected['legacyCopyId'], 'sourceRuntimeInstance': instances['legacy'],
    } if source == captured / 'legacy' else pytest.fail('wrong captured mirror'))
    observed = dict(instances)
    monkeypatch.setattr(cutover, 'hold_status', lambda scope, token: {
        'state': 'held', 'holdId': holds[scope], 'instance': observed[scope],
    })
    verified = dict.fromkeys(('verified', 'completeDirectory', 'stoppedDeliveryMatches', 'stoppedSourceMatches',
                              'stoppedPrivateScopeComplete', 'stoppedPrivateMatches'), True)
    verified.update(issuer='codeyun', existingNativeBackupSha256=expected['nativeBackupSha256'],
                    goals={'count': 0, 'maintenanceBindings': 0})
    saved = {'mode': 'native', 'sha256': expected['nativeBackupSha256'], 'sourceRuntimeInstance': instances['native']}
    operations = []
    restart_on_verify = False
    change_manifest_on_verify = False
    archive_audience = 'codeyun'
    fixture_manifest = b'{"mode":"native-takeover"}'

    def recover(command, *args, env):
        assert env['LINGNET2_LEGACY_URL'] == 'http://127.0.0.1:19377'
        assert env['LINGNET2_LEGACY_TOKEN'] == env['LINGNET2_TARGET_ADMIN_TOKEN'] == 'fixture'
        assert env['LINGNET2_LEGACY_DOCUMENT_TOKEN_OWNER'] == env['LINGNET2_LEGACY_CARD_TOKEN_OWNER'] == 'fixture'
        assert env['LINGNET2_CODEX_HOME'] == 'runner-home'
        operations.append(command)
        if command == 'verify':
            assert args == (captured / 'native',)
            return saved
        if command == 'stage-legacy-directory':
            assert args[1] == '--stopped-source' and args[5] == captured / 'legacy'
            return {'archivedSessions': 12}
        if command == 'stage-legacy-acl':
            assert json.loads(args[1].read_text(encoding='utf-8')) == plan
            return {'accountAudit': {'canonicalReady': True}, 'archiveAudience': archive_audience}
        if command == 'stage-legacy-hosted-takeover':
            assert args[4] == captured / 'native'
            assert args[5] == '--goal-source'
            args[1].mkdir()
            (args[1] / 'legacy-hosted-takeover.json').write_bytes(fixture_manifest)
        if command == 'verify-legacy-hosted-takeover':
            assert args[-2:] == ('--private-mapping', args[0].parent / 'mapping.json')
            if change_manifest_on_verify:
                (args[0] / 'legacy-hosted-takeover.json').write_bytes(b'{}')
            if restart_on_verify:
                observed['native'] = '5' * 32
            return verified
        return {}

    monkeypatch.setattr(cutover, '_recovery', recover)

    def prepare(name, mirror='http://127.0.0.1:19377'):
        return cutover.prepare_cutover(captured, tmp_path / name, Path(sys.executable), mirror, mapping)

    with pytest.raises(ValueError, match='回环'):
        prepare('remote', 'https://example.com')
    assert operations == []
    result = prepare('admitted')
    assert result['candidateManifestSha256'] == sha256(fixture_manifest).hexdigest()
    assert json.loads((tmp_path / 'admitted' / 'prepared.json').read_text(encoding='utf-8')) == result
    assert operations == ['verify', 'stage-legacy-directory', 'stage-legacy-acl',
                          'stage-legacy-hosted-takeover', 'verify-legacy-hosted-takeover']
    operations.clear()
    saved['sha256'] = '9' * 64
    with pytest.raises(RuntimeError, match='二代备份与捕获清单不匹配'):
        prepare('wrong-backup')
    assert operations == ['verify']
    assert not (tmp_path / 'wrong-backup').exists()
    saved['sha256'] = expected['nativeBackupSha256']
    archive_audience = None
    with pytest.raises(RuntimeError, match='候选归档缺少一代的 CodeYun 入口访问权限'):
        prepare('restricted-archive')
    assert not (tmp_path / 'restricted-archive' / 'prepared.json').exists()
    archive_audience = 'codeyun'
    verified['stoppedPrivateScopeComplete'] = False
    with pytest.raises(RuntimeError, match='全量接管验封缺少'):
        prepare('incomplete')
    assert not (tmp_path / 'incomplete' / 'prepared.json').exists()
    verified['stoppedPrivateScopeComplete'] = True
    change_manifest_on_verify = True
    with pytest.raises(RuntimeError, match='原生接管清单在验封期间变化'):
        prepare('changed-manifest')
    assert not (tmp_path / 'changed-manifest' / 'prepared.json').exists()
    change_manifest_on_verify = False
    restart_on_verify = True
    with pytest.raises(RuntimeError, match='运行实例已变化'):
        prepare('restarted')
    assert not (tmp_path / 'restarted' / 'prepared.json').exists()


def test_candidate_launcher_and_proxy_switch_reads_before_writes(tmp_path, monkeypatch):
    import sys
    from contextlib import nullcontext

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from starlette.responses import JSONResponse, StreamingResponse

    from backend.core.access import auth
    from backend.core.runtime import lingnet2_service as gateway
    from scripts.runtime import run_lingnet2 as launcher

    settings = SimpleNamespace(data_dir=tmp_path)
    for module in (cutover, gateway, launcher):
        monkeypatch.setattr(module, 'get_settings', lambda: settings)
    monkeypatch.setattr(auth, 'create_local_owner_session', lambda **_: {'access_token': 'fixture'})
    production = tmp_path / 'lingnet2'
    production.mkdir()
    (production / 'runtime.json').write_text('{}', encoding='utf-8')
    (tmp_path / 'lingnet2-release').write_text('primary', encoding='ascii')
    directory = tmp_path / 'prepared'
    workspace = directory / 'workspace'
    workspace.mkdir(parents=True)
    manifest = workspace / 'legacy-hosted-takeover.json'
    manifest.write_text(json.dumps({'target': gateway.PRODUCTION_BINDING}), encoding='utf-8')
    holds = {'legacy': 'a' * 32, 'native': 'b' * 32}
    instances = {'legacy': '1' * 32, 'native': '2' * 32}
    backup = '3' * 64
    report = {'verified': True, 'issuer': 'codeyun', 'existingNativeBackupSha256': backup, 'goals': {'count': 0}}
    prepared = {'format': 'codeyun-lingnet-cutover-prepared-v1', 'holds': holds, 'instances': instances,
                'legacyCopyId': '4' * 32, 'nativeBackupSha256': backup,
                'candidateManifestSha256': sha256(manifest.read_bytes()).hexdigest(),
                'verification': {**report, **dict.fromkeys(('completeDirectory', 'stoppedDeliveryMatches',
                                                           'stoppedSourceMatches', 'stoppedPrivateScopeComplete'), True)}}
    seal = directory / 'prepared.json'
    seal.write_text(json.dumps(prepared), encoding='utf-8')
    for side, hold_id in holds.items():
        cutover.hold_marker(side).write_text(hold_id, encoding='ascii')
    marker = cutover.hold_marker('candidate')
    scope = '5' * 64
    observed_workspace = scope
    running = False
    routed = False

    def held_status(side, _token=None):
        if side == 'entry':
            side = 'candidate' if routed else 'native'
        if side != 'candidate':
            return {'state': 'held', 'instance': instances[side], 'holdId': holds[side]}
        if not running:
            raise RuntimeError('候选尚未启动')
        return {'state': 'held' if marker.exists() else 'open', 'holdId': marker.read_text() if marker.exists() else None,
                'workspace': observed_workspace, 'writes': 0, 'instance': '8' * 32}

    def verify(command, location, flag):
        assert (command, location, flag) == ('verify-legacy-hosted-takeover', workspace, '--workspace-scope')
        return {**report, 'workspace': scope}

    monkeypatch.setattr(cutover, 'hold_status', held_status)
    monkeypatch.setattr(cutover, '_recovery', verify)
    monkeypatch.setattr(launcher, 'apply_background_node_env', lambda *_args, **_kwargs: None)
    monkeypatch.setattr(launcher, 'shared_codex_quota', lambda *_args: nullcontext({}))
    monkeypatch.setattr(launcher, 'shared_trigger_observations', lambda *_args: nullcontext({}))
    launched = []
    monkeypatch.setattr(launcher, 'node_script_command', lambda *_: ['node', 'fixture'])

    def run(*_args, env, **_kwargs):
        launched.append(env)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(launcher, 'run_quiet', run)
    monkeypatch.setattr(sys, 'argv', ['run_lingnet2'])
    with pytest.raises(SystemExit, match='0'):
        launcher.main()
    base = launched.pop()
    assert base['LINGNET2_DATA_DIR'] == str(production / 'workspace')
    assert base['LINGNET2_PORT'] == '8793'
    assert base['LINGNET2_LEGACY_HOSTED_TAKEOVER'] == '0'

    switch_on_stream = False
    first_owner = cutover.arm_takeover(directory)['candidateHoldId']

    async def proxy(request, origin):
        if request.url.path.endswith('/events'):
            async def events():
                yield b'data: current\n\n'
                if switch_on_stream:
                    cutover.change_takeover('promote', first_owner)
                yield b'data: stale\n\n'

            return StreamingResponse(events(), media_type='text/event-stream')
        held = origin == gateway.ORIGIN or marker.exists()
        return JSONResponse({'slot': origin}, status_code=503 if request.method == 'POST' and held else 200)

    monkeypatch.setattr(gateway, 'forward_lingnet_request', proxy)
    app = FastAPI()
    gateway.register(app)
    with TestClient(app) as browser:
        endpoint = '/api/lingnet2/api/sessions/codex/original'
        assert browser.get(endpoint).json() == {'slot': gateway.ORIGIN}
        with pytest.raises(RuntimeError, match='尚未启动'):
            cutover.change_takeover('promote', first_owner)
        with pytest.raises(RuntimeError, match='须先登记'):
            cutover.change_takeover('open', first_owner)
        with pytest.raises(RuntimeError, match='请使用交接指令'):
            cutover.release_hold('legacy', holds['legacy'])
        monkeypatch.setattr(sys, 'argv', ['run_lingnet2', '--candidate'])
        with pytest.raises(SystemExit, match='0'):
            launcher.main()
        candidate = launched.pop()
        assert candidate['LINGNET2_DATA_DIR'] == str(workspace)
        assert candidate['LINGNET2_PORT'] == '8795'
        assert candidate['LINGNET2_MIGRATION_HOLD_FILE'] == str(marker)
        assert candidate['LINGNET2_LEGACY_HOSTED_TAKEOVER'] == '1'
        assert candidate['LINGNET2_ACL_REHEARSAL_ISSUER'] == 'codeyun'

        running = True
        observed_workspace = '6' * 64
        with pytest.raises(RuntimeError, match='已验封工作区不符'):
            cutover.change_takeover('promote', first_owner)
        assert browser.get(endpoint).json() == {'slot': gateway.ORIGIN}
        observed_workspace = scope
        switch_on_stream = True
        assert browser.get('/api/lingnet2/api/events').text == 'data: current\n\n'
        assert browser.get(endpoint).json() == {'slot': gateway.CANDIDATE_ORIGIN}
        assert browser.post(endpoint).status_code == 503
        assert browser.get('/api/lingnet-host/release').json()['revision'] == sha256(seal.read_bytes()).hexdigest()[:16]
        assert cutover.change_takeover('abort', first_owner) == {'state': 'aborted'}
        assert marker.read_text() == first_owner
        assert browser.get(endpoint).json() == {'slot': gateway.ORIGIN}

        second_owner = cutover.arm_takeover(directory)['candidateHoldId']
        with pytest.raises(RuntimeError, match='编号已变化'):
            cutover.change_takeover('promote', first_owner)
        selected = seal.read_bytes()
        seal.write_bytes(selected + b'\n')
        with pytest.raises(ValueError, match='登记后的交接凭据已变化'):
            cutover.candidate_workspace(tmp_path)
        seal.write_bytes(selected)
        assert cutover.change_takeover('promote', second_owner) == {'state': 'serving'}
        with pytest.raises(RuntimeError, match='原入口尚未连接'):
            cutover.change_takeover('open', second_owner)
        assert marker.read_text() == second_owner
        routed = True
        assert cutover.change_takeover('open', second_owner) == {'state': 'live'}
        assert cutover.change_takeover('open', second_owner) == {'state': 'live'}
        assert browser.post(endpoint).json() == {'slot': gateway.CANDIDATE_ORIGIN}
        assert all(cutover.hold_marker(side).read_text() == hold_id for side, hold_id in holds.items())
        assert cutover.candidate_workspace(tmp_path) == workspace
        with pytest.raises(RuntimeError, match='需按回切流程'):
            cutover.change_takeover('abort', second_owner)
