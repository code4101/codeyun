import gc
import json
import os
import sys
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from types import SimpleNamespace

import httpx
import pytest

from backend.core.runtime import lingnet_cutover as cutover


def test_supervised_workspace_replaces_a_drained_child_and_propagates_other_exits(tmp_path):
    from scripts.runtime.run_lingnet2 import MANAGED_RESTART_EXIT, supervise_workspace

    proof = tmp_path / 'children.txt'
    program = ('import os, pathlib, sys; '
               'proof = pathlib.Path(sys.argv[1]); existed = proof.exists(); '
               'with_proof = proof.open("a"); print(os.getpid(), file=with_proof); with_proof.close(); '
               'sys.exit(4 if existed else int(sys.argv[2]))')
    checks = []
    with (tmp_path / 'child.log').open('wb') as output:
        code = supervise_workspace([sys.executable, '-c', program, str(proof), str(MANAGED_RESTART_EXIT)],
                                   cwd=tmp_path, env=os.environ.copy(), output=output, before_restart=lambda: checks.append('verified'))
    children = proof.read_text().splitlines()
    assert code == 4
    assert checks == ['verified']
    assert len(children) == len(set(children)) == 2


def test_orphan_detection_requires_the_production_listener_and_a_missing_parent(monkeypatch):
    from scripts.runtime import run_lingnet2 as launcher

    entry = str(Path(launcher.ROOT_DIR).parent / 'lingnet2' / 'server' / 'main.ts')
    child = SimpleNamespace(pid=42, name=lambda: 'node.exe', parent=lambda: object(), cmdline=lambda: ['node', entry])
    listener = SimpleNamespace(pid=42, status=launcher.psutil.CONN_LISTEN, laddr=('127.0.0.1', 8795))
    monkeypatch.setattr(launcher.sys, 'platform', 'win32')
    monkeypatch.setattr(launcher.psutil, 'net_connections', lambda kind: [listener])
    monkeypatch.setattr(launcher.psutil, 'Process', lambda pid: child)
    assert launcher.orphaned_candidate() is None
    child.parent = lambda: None
    assert launcher.orphaned_candidate() is child
    listener.laddr = ('127.0.0.1', 8793)
    assert launcher.orphaned_candidate() is None
    listener.laddr = ('127.0.0.1', 8795)
    child.cmdline = lambda: ['node', 'other.ts']
    assert launcher.orphaned_candidate() is None


def test_scheduled_lingnet_launcher_reloads_until_the_live_workspace_exits(monkeypatch):
    from scripts.runtime import run_lingnet2

    results = iter([(0, True), (4, False)])
    launches = []
    delays = []

    def launch(*, explicit_candidate):
        launches.append(explicit_candidate)
        return next(results)

    monkeypatch.setattr(sys, 'argv', ['run_lingnet2'])
    monkeypatch.setattr(run_lingnet2, 'launch_workspace', launch)
    monkeypatch.setattr(run_lingnet2.time, 'sleep', delays.append)
    with pytest.raises(SystemExit) as closed:
        run_lingnet2.main()
    assert closed.value.code == 4
    assert launches == [False, False]
    assert delays == [1]


def test_lingnet_reload_helper_admits_one_restart_and_verifies_a_new_process(monkeypatch):
    from scripts.runtime import restart_lingnet2_when_idle as helper

    requests = []
    statuses = iter([{'pid': 120}, {'pid': 121, 'restartRequestedAt': None}])
    log = []

    def reload():
        requests.append(True)
        return {'pid': 120, 'restartRequestedAt': 1}

    monkeypatch.setattr(cutover, 'request_live_node_launcher_reload', reload)
    monkeypatch.setattr(helper, 'get_json', lambda path: next(statuses))
    monkeypatch.setattr(helper.time, 'sleep', lambda seconds: None)
    monkeypatch.setattr(helper, 'log', log.append)
    assert helper.restart() == 0
    assert len(requests) == 1
    assert 'pid=121' in log[-1]


def test_lingnet_reload_verification_retries_checks_without_requesting_a_restart(monkeypatch):
    from scripts.runtime import verify_lingnet2_reload as verifier

    waits = []
    publications = iter([False, True])
    monkeypatch.setattr(sys, 'argv', ['verify_lingnet2_reload', '--expected-pid', '120'])
    monkeypatch.setattr(verifier, 'wait_for_pid', lambda previous, _: waits.append(previous) or {'pid': 121})
    monkeypatch.setattr(verifier, 'page_ready', lambda _: True)
    monkeypatch.setattr(verifier, 'public_page_ready', lambda _: next(publications))
    monkeypatch.setattr(verifier, 'check_suppliers', lambda: True)
    monkeypatch.setattr(verifier.time, 'sleep', lambda _: None)
    monkeypatch.setattr(verifier, 'log', lambda _: None)
    monkeypatch.setattr(cutover, 'request_live_node_launcher_reload', lambda: pytest.fail('verification requested a restart'))
    assert verifier.main() == 0
    assert waits == [120]


def _web_fixture(directory):
    assets = directory / 'assets'
    assets.mkdir(parents=True)
    (assets / 'index-fixture.js').write_text('export {}', encoding='utf-8')
    (directory / 'host-preview.js').write_text('export {}', encoding='utf-8')
    (directory / 'index.html').write_text('<script type="module" src="./assets/index-fixture.js"></script>', encoding='utf-8')
    return cutover._web_bundle_digest(directory)


def test_web_release_keeps_the_takeover_seal_and_waits_for_the_running_bundle(tmp_path, monkeypatch):
    from backend.core import settings

    (tmp_path / 'lingnet2').mkdir()
    build = tmp_path / 'lingnet2' / 'dist'
    directory = tmp_path / 'prepared'
    original = directory / 'web'
    original_digest = _web_fixture(original)
    _web_fixture(build)
    draft = build / 'index.html'
    source = draft.read_text(encoding='utf-8')
    selection = {'state': 'live', 'preparedSha256': 'a' * 64}
    seal = directory / 'prepared.json'
    seal.write_bytes(b'original takeover')
    monkeypatch.setattr(cutover, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(settings, 'ROOT_DIR', tmp_path / 'codeyun')
    monkeypatch.setattr(cutover, 'read_takeover_selection', lambda _: selection)
    monkeypatch.setattr(cutover, '_selected_candidate', lambda _: (directory / 'workspace', {}, None))

    running = original

    def serve(request):
        prefix = '/api/lingnet2/'
        assert request.url.path.startswith(prefix)
        name = request.url.path.removeprefix(prefix) or 'index.html'
        assert name in ('index.html', 'host-preview.js')
        return httpx.Response(200, content=(running / name).read_bytes())

    client = httpx.Client
    monkeypatch.setattr(cutover.httpx, 'Client', lambda **kwargs: client(transport=httpx.MockTransport(serve), **kwargs))
    draft.write_text(source + '<!-- first -->', encoding='utf-8')
    assert cutover.stage_live_web()['staged']
    first = cutover.candidate_web_directory(directory, selection)
    assert first is not None and first != original
    assert not cutover.stage_live_web()['staged']
    assert cutover.candidate_web_directory(directory, {**selection, 'state': 'serving'}) == original
    with pytest.raises(ValueError, match='与当前工作区不符'):
        cutover.candidate_web_directory(directory, {**selection, 'preparedSha256': 'b' * 64})

    draft.write_text(source + '<!-- second -->', encoding='utf-8')
    live_seal = directory / cutover.LIVE_WEB_SEAL
    monkeypatch.setattr(cutover, 'time', lambda: live_seal.stat().st_mtime + 30)
    assert cutover.stage_live_web() == {'staged': False, 'retryAfterSeconds': 30}
    assert cutover.candidate_web_directory(directory, selection) == first
    monkeypatch.setattr(cutover, 'time', lambda: live_seal.stat().st_mtime + 60)
    with pytest.raises(RuntimeError, match='尚未加载上次发布的前端'):
        cutover.stage_live_web()
    assert cutover.candidate_web_directory(directory, selection) == first
    running = first
    assert cutover.stage_live_web()['staged']
    second = cutover.candidate_web_directory(directory, selection)
    assert second is not None and second not in (first, original)
    assert first.is_dir()
    running = second
    draft.write_text(source + '<!-- third -->', encoding='utf-8')
    assert cutover.stage_live_web()['staged']
    third = cutover.candidate_web_directory(directory, selection)
    assert third is not None and not first.exists() and second.exists()
    assert seal.read_bytes() == b'original takeover'
    assert cutover._web_bundle_digest(original) == original_digest
    (third / 'index.html').write_text(source, encoding='utf-8')
    with pytest.raises(ValueError, match='摘要不符'):
        cutover.candidate_web_directory(directory, selection)


def test_legacy_health_timeout_is_retryable_but_foreign_identity_is_not(monkeypatch):
    from backend.core.runtime import lingnet_service

    def timeout(*, require_identity):
        assert require_identity
        raise RuntimeError('健康接口不可确认') from httpx.ReadTimeout('fixture timeout')

    def foreign(*, require_identity):
        assert require_identity
        raise RuntimeError('身份不同的实例占用')

    monkeypatch.setattr(lingnet_service, 'runtime_health', timeout)
    with pytest.raises(httpx.ConnectError, match='暂时不可读'):
        cutover.hold_status('legacy')
    monkeypatch.setattr(lingnet_service, 'runtime_health', foreign)
    with pytest.raises(RuntimeError, match='身份不同'):
        cutover.hold_status('legacy')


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


@pytest.mark.parametrize('foreign', [False, True])
def test_legacy_hold_probe_allows_slow_health_and_still_rejects_foreign_runtime(tmp_path, monkeypatch, foreign):
    from backend.core.runtime import lingnet_service

    monkeypatch.setattr(lingnet_service, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    owner = lingnet_service.runtime_identity()
    queried = []
    client_type = httpx.Client

    def client(*, timeout, **kwargs):
        def respond(request):
            queried.append(request.url.path)
            if request.url.path == '/_runtime/health':
                if timeout.read <= 1:
                    raise httpx.ReadTimeout('slow health response', request=request)
                return httpx.Response(200, json={'identity': 'foreign' if foreign else owner})
            assert request.url.path == '/_runtime/migration-hold'
            return httpx.Response(200, json={'instance': '1' * 32, 'state': 'open'})
        return client_type(transport=httpx.MockTransport(respond), timeout=timeout, **kwargs)

    monkeypatch.setattr(lingnet_service.httpx, 'Client', client)
    if foreign:
        with pytest.raises(RuntimeError, match='身份不同'):
            cutover.hold_status('legacy')
        assert queried == ['/_runtime/health']
    else:
        assert cutover.hold_status('legacy')['state'] == 'open'
        assert queried == ['/_runtime/health', '/_runtime/migration-hold']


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
    # Close unreachable fixture connections so no WAL shrinks after the capacity baseline.
    gc.collect()
    sealed = tmp_path / 'capture'
    full = cutover.estimate_cutover(sealed)
    available = full['legacyBytes'] + full['nativeBytes'] - 1
    with monkeypatch.context() as limited:
        limited.setattr(migration_copy.shutil, 'disk_usage', lambda _: SimpleNamespace(free=available))
        assert not cutover.estimate_cutover(sealed)['fits']
        estimate = cutover.estimate_cutover(sealed, seed)
        assert estimate['fits'] and estimate['precopyVerified']
        assert estimate['legacyReusedFiles'] == 1 and estimate['legacyReusedBytes'] == len('fixture')
        assert estimate['legacyCopyBytes'] == full['legacyBytes'] - len('fixture')
        with pytest.raises(RuntimeError, match='迁移快照预计占用超过可用空间'):
            cutover.capture_cutover(sealed, legacy_id, native_id)
        assert not sealed.exists()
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
    from backend.core.runtime.lingnet_service import BASE as legacy_origin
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
        'node_id': 'fixture-node',
    } if source == captured / 'legacy' else pytest.fail('wrong captured mirror'))
    observed = dict(instances)
    monkeypatch.setattr(cutover, 'hold_status', lambda scope, token: {
        'state': 'held', 'holdId': holds[scope], 'instance': observed[scope],
    })
    verified = dict.fromkeys(('verified', 'completeDirectory', 'stoppedDeliveryMatches', 'stoppedSourceMatches',
                              'stoppedPrivateScopeComplete', 'stoppedPrivateMatches'), True)
    verified.update(issuer='codeyun', existingNativeBackupSha256=expected['nativeBackupSha256'],
                    goals={'count': 0, 'maintenanceBindings': 0}, sourceNode='fixture-node',
                    stoppedTerminalOutboxMatches=True, terminalOutbox={
                        'node': 'fixture-node', 'copyId': expected['legacyCopyId'], 'sha256': 'e' * 64,
                        'items': 0, 'waitingReview': 0,
                    })
    saved = {'mode': 'native', 'sha256': expected['nativeBackupSha256'], 'sourceRuntimeInstance': instances['native']}
    operations = []
    restart_on_verify = False
    change_manifest_on_verify = False
    change_web_on_verify = False
    archive_audience = 'codeyun'
    fixture_manifest = b'{"mode":"native-takeover"}'
    route_bytes = b'{"fixture":"combinations"}\n'
    source_route_bytes = route_bytes
    combos = tmp_path / 'observed-combo.json'
    combos.write_bytes(route_bytes)
    supplier_plan = tmp_path / 'observed-suppliers.json'
    supplier_plan.write_text('{}', encoding='utf-8')
    managed_env = {'LINGNET2_DSH_SUPPLIER_TEST_LEGACY_RESOURCE': 'original-dsh'}
    installed_profiles = b'{"fixture":"managed-suppliers"}'

    def stage_profiles(directory, settings, env):
        assert settings == {'LINGNET2_CODEX_HOME': 'runner-home'}
        assert env['LINGNET2_LEGACY_URL'] == legacy_origin
        (directory / cutover.SUPPLIER_PROFILES).write_bytes(installed_profiles)
        (directory / 'combinations.json').write_bytes(route_bytes)
        (directory / 'supplier-mapping.json').write_bytes(b'{}')
        return managed_env, {}

    monkeypatch.setattr(cutover, '_stage_supplier_profiles', stage_profiles)
    monkeypatch.setattr(cutover, '_stage_web_bundle', _web_fixture)
    monkeypatch.setattr(cutover, 'require_cutover_gateway', lambda: True)

    task_counts = {'sessions': 3, 'turns': 4, 'needsReview': 1, 'requestConflicts': 0}
    peer_history = {'nodeId': 'fixture-node', 'sourceSha256': 'f' * 64, 'messages': 2}

    def recover(command, *args, env):
        live_reads = ('stage-legacy-combinations', 'stage-legacy-peer-tasks', 'verify-legacy-peer-tasks')
        assert env['LINGNET2_LEGACY_URL'] == (legacy_origin if command in live_reads else 'http://127.0.0.1:19377')
        assert env['LINGNET2_LEGACY_TOKEN'] == env['LINGNET2_TARGET_ADMIN_TOKEN'] == 'fixture'
        assert env['LINGNET2_LEGACY_DOCUMENT_TOKEN_OWNER'] == env['LINGNET2_LEGACY_CARD_TOKEN_OWNER'] == 'fixture'
        assert env['LINGNET2_CODEX_HOME'] == 'runner-home'
        operations.append(command)
        if command == 'verify':
            assert args == (captured / 'native',)
            return saved
        if command == 'stage-legacy-directory':
            assert args[1] == '--stopped-source' and args[5] == captured / 'legacy'
            if len(args) > 6:
                assert args[6:] == ('--supplier-mapping', args[0].parent / 'supplier-mapping.json', '--combinations',
                                    args[0].parent / 'combinations.json', '--combination-source', legacy_origin)
                assert args[9].read_bytes() == route_bytes
            return {'archivedSessions': 12}
        if command == 'stage-legacy-acl':
            assert json.loads(args[1].read_text(encoding='utf-8')) == plan
            return {'accountAudit': {'canonicalReady': True}, 'archiveAudience': archive_audience}
        if command == 'stage-legacy-hosted-takeover':
            assert args[4] == captured / 'native'
            assert args[5] == '--goal-source'
            if args[1].parent.name == 'managed-suppliers':
                assert all(env.get(key) == value for key, value in managed_env.items())
            args[1].mkdir()
            (args[1] / 'legacy-hosted-takeover.json').write_bytes(fixture_manifest)
            if args[1].parent.name == 'with-node':
                assert args[-2:] == ('--peer-history-origin', legacy_origin)
                return {'peerHistory': peer_history}
            assert '--peer-history-origin' not in args
        if command == 'verify-legacy-hosted-takeover':
            assert args[-2:] == ('--private-mapping', args[0].parent / 'mapping.json')
            if change_manifest_on_verify:
                (args[0] / 'legacy-hosted-takeover.json').write_bytes(b'{}')
            if change_web_on_verify:
                (args[0].parent / 'web' / 'host-preview.js').write_text('changed', encoding='utf-8')
            if restart_on_verify:
                observed['native'] = '5' * 32
            return {**verified, **({'peerHistory': peer_history} if args[0].parent.name == 'with-node' else {})}
        if command == 'stage-legacy-combinations':
            args[1].write_bytes(source_route_bytes)
        if command == 'stage-legacy-peers':
            assert args[2] == 'fixture-node'
            assert json.loads(args[0].read_text(encoding='utf-8')) == []
            args[1].mkdir()
            (args[1] / 'node-peers.sqlite').write_bytes(b'fixture private directory')
            return {'peers': 0, 'withIdentity': 0}
        if command == 'stage-legacy-peer-tasks':
            assert args[0] == 'fixture-node'
            args[1].mkdir()
            (args[1] / 'legacy-peer-tasks.json').write_text(json.dumps({'nodeId': 'fixture-node', **task_counts}), encoding='utf-8')
            return task_counts
        if command == 'verify-legacy-peer-tasks':
            return {'nodeId': 'fixture-node', **task_counts}
        return {}

    monkeypatch.setattr(cutover, '_recovery', recover)

    def prepare(name, mirror='http://127.0.0.1:19377', **kwargs):
        return cutover.prepare_cutover(captured, tmp_path / name, Path(sys.executable), mirror, mapping, **kwargs)

    with pytest.raises(ValueError, match='回环'):
        prepare('remote', 'https://example.com')
    assert operations == []
    result = prepare('admitted')
    assert result['candidateManifestSha256'] == sha256(fixture_manifest).hexdigest()
    assert result['webSha256'] == cutover._web_bundle_digest(tmp_path / 'admitted' / 'web')
    assert json.loads((tmp_path / 'admitted' / 'prepared.json').read_text(encoding='utf-8')) == result
    assert operations == ['verify', 'stage-legacy-directory', 'stage-legacy-acl',
                          'stage-legacy-hosted-takeover', 'verify-legacy-hosted-takeover']
    with_suppliers = {'supplier_mapping': supplier_plan, 'combinations': combos}
    sealed = prepare('with-suppliers', **with_suppliers)
    assert sealed['combinationSha256'] == sha256(route_bytes).hexdigest()
    assert (tmp_path / 'with-suppliers' / 'combinations.json').read_bytes() == route_bytes
    managed = prepare('managed-suppliers', reuse_suppliers=True)
    assert managed['supplierProfilesSha256'] == sha256(installed_profiles).hexdigest()
    assert managed['combinationSha256'] == sha256(route_bytes).hexdigest()
    from backend.core.runtime import lingnet_cutover_node
    monkeypatch.setattr(lingnet_cutover_node, '_json_from_legacy', lambda _client, path, _limit: [] if path.endswith('/peers') else {
        'display_name': 'original device', 'config': {'node_id': 'fixture-node', 'enabled': True, 'token': 'a' * 40},
    })
    with_node = prepare('with-node', include_node=True)
    assert with_node['nodeHandoff']['peers'] == 0 and with_node['verification']['peerHistory'] == peer_history
    assert all(with_node['nodeTaskArchive'][key] == value for key, value in task_counts.items())
    assert operations[-3:] == ['stage-legacy-peers', 'stage-legacy-peer-tasks', 'verify-legacy-peer-tasks']
    assert lingnet_cutover_node.node_launch_settings(tmp_path / 'with-node', with_node, verify_roster=True)[
        'LINGNET2_PEER_TASK_ARCHIVE_V1'] == '1'
    source_route_bytes = b'{}'
    with pytest.raises(RuntimeError, match='组合路由或映射在停写验封期间变化'):
        prepare('routing-drift', **with_suppliers)
    assert not (tmp_path / 'routing-drift' / 'prepared.json').exists()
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
    change_web_on_verify = True
    with pytest.raises(RuntimeError, match='前端资源在数据验封期间变化'):
        prepare('changed-web')
    assert not (tmp_path / 'changed-web' / 'prepared.json').exists()
    change_web_on_verify = False
    restart_on_verify = True
    with pytest.raises(RuntimeError, match='运行实例已变化'):
        prepare('restarted')
    assert not (tmp_path / 'restarted' / 'prepared.json').exists()


def test_candidate_launcher_and_proxy_switch_reads_before_writes(tmp_path, monkeypatch):
    import sys
    from contextlib import nullcontext

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from lingnet.config import ConfigStore
    from lingnet.server import Service
    from lingnet import terminals
    from starlette.responses import JSONResponse, StreamingResponse

    from backend.core.access import auth
    from backend.core.runtime import lingnet2_service as gateway
    from backend.plugins.modules.lingnet import CodeYunHost
    from scripts.runtime import run_lingnet2 as launcher

    settings = SimpleNamespace(data_dir=tmp_path)
    for module in (cutover, gateway, launcher):
        monkeypatch.setattr(module, 'get_settings', lambda: settings)
    monkeypatch.setattr(auth, 'create_local_owner_session', lambda **_: {'access_token': 'fixture', 'user_id': 17})
    production = tmp_path / 'lingnet2'
    (production / 'work').mkdir(parents=True)
    claude_home = tmp_path / 'old-claude'
    monkeypatch.setattr(terminals, 'CLAUDE_DIR', claude_home)
    (production / 'runtime.json').write_text(json.dumps({'LINGNET2_WEB_DIST': 'unsealed'}), encoding='utf-8')
    (tmp_path / 'lingnet2-release').write_text('primary', encoding='ascii')
    directory = tmp_path / 'prepared'
    web_digest = _web_fixture(directory / 'web')
    workspace = directory / 'workspace'
    workspace.mkdir(parents=True)
    manifest = workspace / 'legacy-hosted-takeover.json'
    manifest.write_text(json.dumps({'target': gateway.PRODUCTION_BINDING}), encoding='utf-8')
    combination = directory / 'combinations.json'
    combination.write_bytes(b'{"fixture":"policy"}')
    holds = {'legacy': 'a' * 32, 'native': 'b' * 32}
    instances = {'legacy': '1' * 32, 'native': '2' * 32}
    backup = '3' * 64
    report = {'verified': True, 'issuer': 'codeyun', 'existingNativeBackupSha256': backup, 'goals': {'count': 0},
              'terminalOutbox': {'node': 'fixture-node', 'copyId': '4' * 32, 'sha256': 'e' * 64, 'items': 0, 'waitingReview': 0}}
    prepared = {'format': 'codeyun-lingnet-cutover-prepared-v1', 'holds': holds, 'instances': instances,
                'legacyCopyId': '4' * 32, 'nativeBackupSha256': backup,
                'candidateManifestSha256': sha256(manifest.read_bytes()).hexdigest(),
                'webSha256': web_digest,
                'combinationSha256': sha256(combination.read_bytes()).hexdigest(),
                'verification': {**report, 'sourceNode': 'fixture-node',
                                 **dict.fromkeys(('completeDirectory', 'stoppedDeliveryMatches', 'stoppedSourceMatches',
                                                  'stoppedPrivateScopeComplete', 'stoppedTerminalOutboxMatches'), True)}}
    seal = directory / 'prepared.json'
    verification = prepared['verification']
    terminal_census = verification['terminalOutbox']
    verification['terminalOutbox'] = {**terminal_census, 'items': 1, 'waitingReview': 1}
    seal.write_text(json.dumps(prepared), encoding='utf-8')
    with pytest.raises(RuntimeError, match='1 条终端队列已保存'):
        cutover.arm_takeover(directory)
    verification['terminalOutbox'] = terminal_census
    seal.write_text(json.dumps(prepared), encoding='utf-8')
    for side, hold_id in holds.items():
        cutover.hold_marker(side).write_text(hold_id, encoding='ascii')
    legacy_home = tmp_path / 'legacy'
    legacy_home.mkdir()
    legacy_project = tmp_path / 'legacy-project'
    legacy_project.mkdir()
    monkeypatch.setattr(CodeYunHost, 'lingnet_dir', lambda _: legacy_home)
    legacy = Service(legacy_home, detached_chats=False, migration_hold=cutover.hold_marker('legacy'),
                     allow_held_write=cutover.allow_shared_lingnet_write)
    ConfigStore(legacy_home).save_node({'cwd': str(legacy_project)})
    agent_home = tmp_path / 'agent-home'
    skill_file = agent_home / '.codex' / 'skills' / 'fixture-skill' / 'SKILL.md'
    skill_file.parent.mkdir(parents=True)
    skill_file.write_text('---\nname: fixture-skill\n---\nOriginal skill\n', encoding='utf-8')
    memory_file = agent_home / '.codex' / 'AGENTS.md'
    memory_file.write_text('Original instruction\n', encoding='utf-8')
    monkeypatch.setattr(legacy.lingnet.node.skills, 'home', agent_home)
    monkeypatch.setattr(legacy.lingnet.node.memories, 'home', agent_home)
    legacy_browser = TestClient(legacy.app)
    legacy_headers = {'Authorization': f'Bearer {ConfigStore(legacy_home).admin_token()}'}
    combos_path = '/api/lingnet/admin/combos'
    layout = combos_path + '/layout/harnesses'
    save_layout = {'order': ['api', 'opencode', 'codex']}
    skills_path = '/api/lingnet/admin/skills'
    memories_path = '/api/lingnet/admin/memories'
    skills = legacy_browser.get(skills_path, headers=legacy_headers).raise_for_status().json()
    skill = next(item for item in skills if item['name'] == 'fixture-skill')
    memories = legacy_browser.get(memories_path, headers=legacy_headers).raise_for_status().json()
    instruction = next(item for agent in memories['agents'] for group in agent['groups'] for item in group['items']
                       if Path(item['path']) == memory_file)
    edit_skill = f"{skills_path}/{skill['id']}/file"
    edit_memory = f"{memories_path}/{instruction['id']}/file"
    switch_memory = memories_path + '/switches/features.memories'
    skill_edit = {'name': 'SKILL.md', 'text': '---\nname: fixture-skill\n---\nEdited skill\n'}
    memory_edit = {'text': 'Edited instruction\n'}
    assert legacy_browser.put(edit_skill, headers=legacy_headers, json=skill_edit).status_code == 503
    assert legacy_browser.put(edit_memory, headers=legacy_headers, json=memory_edit).status_code == 503

    def verify_probe(model, harness, resource, *, force):
        return {'model': model, 'harness': harness, 'resource': resource, 'forced': force}

    monkeypatch.setattr(legacy.lingnet.node.combos, 'probe_combo', verify_probe)
    assert legacy_browser.put(layout, headers=legacy_headers, json=save_layout).status_code == 503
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
    monkeypatch.setattr(launcher, 'orphaned_candidate', lambda: None)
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
    assert base['LINGNET2_WORKDIR'] == str(production / 'work')
    assert base['LINGNET2_LEGACY_HOSTED_TAKEOVER'] == '0'
    assert base['LINGNET2_MANAGED_RESTART'] == '1'
    assert base['LINGNET2_LEGACY_AUTOMATIC_SESSIONS'] == '0'
    assert 'LINGNET2_TERMINAL_CLAUDE_HOME' not in base
    assert 'LINGNET2_COMBINATION_FILE' not in base
    assert 'LINGNET2_WEB_DIST' not in base

    switch_on_stream = False
    first_owner = cutover.arm_takeover(directory)['candidateHoldId']
    confirmed = combination.read_bytes()
    combination.write_bytes(b'{}')
    with pytest.raises(ValueError, match='组合候选与已验封'):
        cutover.candidate_workspace(tmp_path)
    combination.write_bytes(confirmed)
    bridge = directory / 'web' / 'host-preview.js'
    bridge_bytes = bridge.read_bytes()
    bridge.write_bytes(b'changed')
    with pytest.raises(ValueError, match='交接前端与验封摘要不符'):
        cutover.candidate_workspace(tmp_path)
    bridge.write_bytes(bridge_bytes)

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
        assert candidate['LINGNET2_WORKDIR'] == str(legacy_project)
        assert candidate['LINGNET2_LEGACY_WEB_OWNER'] == '17'
        assert json.loads(candidate['LINGNET2_WORKDIRS']) == [str(production / 'work')]
        assert candidate['LINGNET2_MIGRATION_HOLD_FILE'] == str(marker)
        assert candidate['LINGNET2_LEGACY_HOSTED_TAKEOVER'] == '1'
        assert candidate['LINGNET2_LEGACY_TERMINAL_HANDOFF'] == '1'
        assert candidate['LINGNET2_COMBINATION_FILE'] == str(combination)
        assert candidate['LINGNET2_WEB_DIST'] == str(directory / 'web')
        assert candidate['LINGNET2_ACL_REHEARSAL_ISSUER'] == 'codeyun'
        assert candidate['LINGNET2_SHARED_AGENT_HOME'] == str(Path.home())
        assert candidate['LINGNET2_TERMINAL_CLAUDE_HOME'] == str(claude_home)
        assert candidate['LINGNET2_LEGACY_AUTOMATIC_SESSIONS'] == '1'
        other_home = tmp_path / 'other-claude'
        runtime = production / 'runtime.json'
        runtime_settings = {'LINGNET2_TERMINAL_CLAUDE_HOME': str(other_home),
                            'LINGNET2_WORKDIR': str(tmp_path),
                            'LINGNET2_WORKDIRS': json.dumps([str(other_home)]),
                            'LINGNET2_HOST_TOOL_APPROVALS': '1'}
        runtime.write_text(json.dumps(runtime_settings), encoding='utf-8')
        with pytest.raises(SystemExit, match='0'):
            launcher.main()
        alternate = launched.pop()
        assert alternate['LINGNET2_TERMINAL_CLAUDE_HOME'] == str(other_home)
        assert alternate['LINGNET2_WORKDIR'] == str(tmp_path)
        assert json.loads(alternate['LINGNET2_WORKDIRS']) == [str(other_home), str(production / 'work')]
        assert alternate['LINGNET2_LEGACY_AUTOMATIC_SESSIONS'] == '0'
        assert alternate['LINGNET2_CLAUDE_APPROVALS'] == '1'
        runtime.write_text(json.dumps({**runtime_settings, 'LINGNET2_CLAUDE_APPROVALS': '0'}), encoding='utf-8')
        with pytest.raises(SystemExit, match='0'):
            launcher.main()
        assert launched.pop()['LINGNET2_CLAUDE_APPROVALS'] == '0'
        runtime.write_text('{}', encoding='utf-8')

        running = True
        observed_workspace = '6' * 64
        with pytest.raises(RuntimeError, match='已验封工作区不符'):
            cutover.change_takeover('promote', first_owner)
        assert browser.get(endpoint).json() == {'slot': gateway.ORIGIN}
        observed_workspace = scope
        switch_on_stream = True
        assert browser.get('/api/lingnet2/api/events').text == 'data: current\n\n'
        assert legacy_browser.put(layout, headers=legacy_headers, json=save_layout).status_code == 503
        assert browser.get(endpoint).json() == {'slot': gateway.CANDIDATE_ORIGIN}
        assert browser.post(endpoint).status_code == 503
        assert browser.get('/api/lingnet-host/release').json()['revision'] == sha256(seal.read_bytes()).hexdigest()[:16]
        assert browser.get('/api/lingnet-host/release').json()['acceptingHandoff'] is False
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
        assert browser.get('/api/lingnet-host/release').json()['acceptingHandoff'] is True
        with pytest.raises(RuntimeError, match='运行实例已变化'):
            cutover.hold_live_candidate('0' * 32)
        assert not marker.exists()
        live_instance = cutover.hold_status('candidate')['instance']
        assert cutover.hold_live_candidate(live_instance) == second_owner
        assert browser.post(endpoint).status_code == 503
        assert cutover.change_takeover('open', second_owner) == {'state': 'live'}
        handover = []
        orphan = SimpleNamespace(pid=42, wait=lambda timeout: handover.append('exited'))
        monkeypatch.setattr(launcher, 'orphaned_candidate', lambda: orphan)
        monkeypatch.setattr(launcher, 'request_live_node_launcher_reload',
                            lambda *, expected_pid: handover.append(expected_pid))
        def spawn_after_exit(*args, **kwargs):
            assert handover == [42, 'exited']
            return run(*args, **kwargs)

        monkeypatch.setattr(launcher, 'run_quiet', spawn_after_exit)
        assert launcher.launch_workspace(explicit_candidate=False) == (0, True)
        restarted = launched.pop()
        assert restarted['LINGNET2_DATA_DIR'] == str(workspace)
        assert restarted['LINGNET2_PORT'] == '8795'
        assert legacy_browser.put(edit_skill, json=skill_edit).status_code == 401
        assert legacy_browser.put(edit_memory, json=memory_edit).status_code == 401
        assert legacy_browser.put(edit_skill, headers=legacy_headers, json=skill_edit).status_code == 200
        assert legacy_browser.put(edit_memory, headers=legacy_headers, json=memory_edit).status_code == 200
        assert legacy_browser.put(switch_memory, headers=legacy_headers, json={'enabled': True}).status_code == 200
        assert legacy_browser.put(edit_skill.removesuffix('/file') + '/enabled', headers=legacy_headers,
                                  json={'enabled': False}).json()['enabled'] is False
        assert skill_file.read_text(encoding='utf-8') == skill_edit['text']
        assert memory_file.read_text(encoding='utf-8') == memory_edit['text']
        assert legacy_browser.put(layout, json=save_layout).status_code == 401
        assert legacy_browser.put(layout, headers=legacy_headers, json=save_layout).json() == {'ok': True}
        view = legacy_browser.get(combos_path, headers=legacy_headers).json()
        assert view['layout']['harnesses'] == save_layout['order']
        for harness in ('api', 'opencode'):
            probe = {'model': 'gpt-local-test', 'harness': harness, 'resource': 'isolated-test'}
            result = legacy_browser.post(combos_path + '/try', headers=legacy_headers, json={**probe, 'force': True})
            assert result.json() == {**probe, 'forced': True}
        assert legacy_browser.post('/api/lingnet/admin/chat/codex/runs', headers=legacy_headers, json={}).status_code == 503
        assert legacy_browser.put('/api/lingnet/admin/node', headers=legacy_headers, json={}).status_code == 503
        assert not cutover.allow_shared_lingnet_write(layout, '0' * 32)
        assert not cutover.allow_shared_lingnet_write(combos_path + '/../node', holds['legacy'])
        marker.write_text(second_owner, encoding='ascii')
        assert browser.get('/api/lingnet-host/release').json()['acceptingHandoff'] is False
        assert legacy_browser.put(layout, headers=legacy_headers, json=save_layout).status_code == 503
        assert legacy_browser.put(edit_memory, headers=legacy_headers, json=memory_edit).status_code == 503
        marker.unlink()
        seal.write_bytes(selected + b'\n')
        assert legacy_browser.put(layout, headers=legacy_headers, json=save_layout).status_code == 503
        assert legacy_browser.put(edit_skill, headers=legacy_headers, json=skill_edit).status_code == 503
        seal.write_bytes(selected)
        assert all(cutover.hold_marker(side).read_text() == hold_id for side, hold_id in holds.items())
        assert cutover.candidate_workspace(tmp_path) == workspace
        with pytest.raises(RuntimeError, match='需按回切流程'):
            cutover.change_takeover('abort', second_owner)


def test_account_input_preserves_roles_and_private_owner_and_refuses_drift(tmp_path, monkeypatch):
    import httpx
    from lingnet import personal_cards_export
    from backend.core.access import auth
    from backend.core.runtime.lingnet2_service import PRODUCTION_BINDING
    from backend.plugins.modules.lingnet import CodeYunHost

    monkeypatch.setattr(auth, 'create_local_owner_session', lambda **_: {'access_token': 'fixture'})
    monkeypatch.setattr(CodeYunHost, 'lingnet_dir', lambda _: tmp_path / 'legacy')
    private = {'scopes': [{'owner': '1', 'ai': 'codex', 'id': 'owned', 'memos': 1, 'excerpts': 2, 'documents': 1}]}
    monkeypatch.setattr(personal_cards_export, 'export_private_scope', lambda source: private)
    catalog_reads = 0
    drift = False

    def request(req):
        nonlocal catalog_reads
        assert req.headers.get('Authorization') == 'Bearer fixture'
        path = req.url.path
        if path.endswith('/production-identity'):
            data = {'id': '1', 'name': 'Owner', 'superuser': True, 'issuer': 'codeyun'}
        elif path.endswith('/sessions'):
            catalog_reads += 1
            data = {'viewer': {'id': '1', 'superuser': True}, 'folders': [{'id': 'shared'}],
                    'users': [{'id': '1', 'superuser': True, 'name': 'owner'}, {'id': '2', 'superuser': False},
                              {'id': '3', 'superuser': False}]}
        elif path.endswith('/shared/permissions'):
            data = {'id': 'shared', 'owner': '1', 'permissions': {'manage': ['1'], 'read': [],
                    'edit': ['3' if drift and catalog_reads % 2 == 0 else '2']}, 'configured': True}
        else:
            data = {'id': path.rsplit('/', 1)[1], 'issuer': 'codeyun', 'exists': True, 'active': True, 'canonical': True}
        return httpx.Response(200, json=data)

    client = httpx.Client
    monkeypatch.setattr(cutover.httpx, 'Client', lambda **options: client(transport=httpx.MockTransport(request), **options))
    target = tmp_path / 'inputs'
    assert cutover.prepare_cutover_accounts(target) == {'folderCount': 1, 'rosterCount': 3, 'mappedAccounts': 2,
                                                        'memos': 1, 'excerpts': 2, 'documents': 1}
    plan = json.loads((target / 'mapping.json').read_text(encoding='utf-8'))
    assert plan == {'target': PRODUCTION_BINDING, 'accounts': [{'source': '1', 'target': '1'}, {'source': '2', 'target': '2'}],
                    'superuserOnly': [], 'privateCards': [{'source': '1', 'sessions': [{'ai': 'codex', 'id': 'owned'}]}],
                    'privateDocuments': [{'source': '1', 'tokenEnv': 'LINGNET2_LEGACY_DOCUMENT_TOKEN_OWNER',
                                          'sessions': [{'ai': 'codex', 'id': 'owned'}]}]}
    assert json.loads((target / 'accounts.json').read_text(encoding='utf-8')) == [
        {'id': '1', 'superuser': True}, {'id': '2', 'superuser': False}, {'id': '3', 'superuser': False}]
    drift = True
    with pytest.raises(RuntimeError, match='采集期间变化'):
        cutover.prepare_cutover_accounts(tmp_path / 'drifted')
    assert not (tmp_path / 'drifted').exists()


def test_serve_mirror_isolated_home_is_tied_to_captured_source(tmp_path, monkeypatch):
    from lingnet import migration_copy
    from backend.core.runtime.lingnet2_service import PRODUCTION_BINDING
    from backend.core.services import launcher

    source = tmp_path / 'legacy'
    source.mkdir()
    roster = tmp_path / 'accounts.json'
    roster.write_text('[]', encoding='utf-8')
    copied = {'mode': 'stopped-copy', 'copy_id': 'a' * 32, 'sourceRuntimeInstance': 'b' * 32}
    seal = {'format': 'codeyun-lingnet-cutover-capture-v1', 'legacyCopyId': copied['copy_id'],
            'instances': {'legacy': copied['sourceRuntimeInstance']}}
    (tmp_path / 'capture.json').write_text(json.dumps(seal), encoding='utf-8')
    monkeypatch.setattr(migration_copy, 'read_migration_copy', lambda root: copied if root == source else pytest.fail('wrong copy'))
    calls = []
    monkeypatch.setattr(launcher, 'run_quiet', lambda command, **kwargs: calls.append((command, kwargs)))
    cutover.serve_cutover_mirror(tmp_path, roster, 8796)
    command, settings = calls.pop()
    assert command[1:] == ['-m', 'lingnet', '--data-dir', str(source), 'serve-migration-mirror', '--port', '8796',
                           '--host-identity', PRODUCTION_BINDING['verifier'], '--host-issuer', 'codeyun',
                           '--host-accounts', str(roster)]
    home = source / 'runner-home'
    assert settings['env']['HOME'] == settings['env']['USERPROFILE'] == str(home)
    for variable, runner in (('CODEX_HOME', '.codex'), ('CLAUDE_CONFIG_DIR', '.claude'), ('DSH_HOME', '.dsh')):
        assert settings['env'][variable] == str(home / runner)
    copied['copy_id'] = 'c' * 32
    with pytest.raises(RuntimeError, match='捕获清单不符'):
        cutover.serve_cutover_mirror(tmp_path, roster, 8796)
    assert not calls
