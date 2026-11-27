"""Local cutover controls. A hold survives service restarts and is released by its owner."""
from __future__ import annotations

import json
from hashlib import sha256
import os
import re
import shutil
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from filelock import FileLock

from backend.core.settings import get_settings


def _recovery(*args, env: dict[str, str] | None = None) -> dict:
    from backend.core.services.launcher import node_script_command, run_quiet
    from backend.core.settings import ROOT_DIR

    repository = Path(ROOT_DIR).parent / 'lingnet2'
    command = node_script_command(repository / 'server' / 'recovery-cli.ts')
    result = run_quiet([*command, *map(str, args)], cwd=repository, env=env,
                       capture_output=True, text=True, encoding='utf-8')
    if result.returncode:
        raise RuntimeError(f'灵网二代 {args[0]} 失败\n{result.stderr.strip()}')
    return json.loads(result.stdout)


def _read_object(path: Path, limit: int) -> dict:
    data = _read_bounded(path, limit)
    value = json.loads(data.decode('utf-8-sig'))
    if not isinstance(value, dict):
        raise ValueError(f'交接输入无效：{path.name}')
    return value


def _read_bounded(path: Path, limit: int) -> bytes:
    with path.open('rb') as source:
        data = source.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f'交接输入超出大小限制：{path.name}')
    return data


def _publish(path: Path, data: bytes) -> None:
    temporary = NamedTemporaryFile(dir=path.parent, prefix=path.name + '.', delete=False)
    staging = Path(temporary.name)
    try:
        with temporary:
            temporary.write(data)
        os.replace(staging, path)
    finally:
        staging.unlink(missing_ok=True)


def _digest(value, length: int) -> bool:
    return isinstance(value, str) and re.fullmatch(rf'[a-f0-9]{{{length}}}', value) is not None


def hold_marker(target: str, data: Path | None = None) -> Path:
    if target not in ('legacy', 'native', 'candidate'):
        raise ValueError('未知灵网工作区')
    return (data if data is not None else get_settings().data_dir) / f'lingnet-cutover-{target}.hold'


def hold_status(target: str, token: str | None = None) -> dict:
    if target == 'legacy':
        from backend.core.runtime.lingnet_service import BASE, runtime_health
        if not runtime_health():
            raise RuntimeError('不能确认当前一代进程属于本机工作区')
        url = BASE + '/_runtime/migration-hold'
        headers = {}
    elif target in ('native', 'candidate', 'entry'):
        from backend.core.runtime.lingnet2_service import CANDIDATE_ORIGIN, MOUNT, ORIGIN, PRODUCTION_BINDING
        if token is None:
            from backend.core.access.auth import create_local_owner_session
            token = create_local_owner_session(username='code4101', expires_minutes=5)['access_token']
        verifier = urlsplit(PRODUCTION_BINDING['verifier'])
        origins = {'native': ORIGIN, 'candidate': CANDIDATE_ORIGIN, 'entry': f'{verifier.scheme}://{verifier.netloc}'}
        url = origins[target] + MOUNT + '/api/runtime/migration-hold'
        headers = {'Authorization': f'Bearer {token}'}
    else:
        raise ValueError('未知灵网工作区')
    with httpx.Client(timeout=5, trust_env=False) as client:
        response = client.get(url, headers=headers)
        if response.status_code == 404:
            raise RuntimeError(f'{target} 当前进程尚未装载交接停派接口')
        response.raise_for_status()
        status = response.json()
    if not isinstance(status, dict) or not re.fullmatch(r'[a-f0-9]{32}', str(status.get('instance', ''))) or status.get('state') not in (
        'open', 'invalid', 'draining', 'held',
    ):
        raise RuntimeError(f'{target} 停派状态无效')
    return status


def request_hold(target: str) -> str:
    path = hold_marker(target)
    with FileLock(str(path) + '.lock', timeout=5):
        if hold_status(target)['state'] != 'open' or path.exists():
            raise RuntimeError(f'{target} 已处于停派，请核对现有交接状态')
        hold_id = uuid4().hex
        _publish(path, hold_id.encode('ascii'))
        try:
            observed = hold_status(target)
            if observed.get('holdId') != hold_id or observed['state'] not in ('draining', 'held'):
                raise RuntimeError(f'{target} 进程没有接收停派编号')
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return hold_id


def release_hold(target: str, hold_id: str) -> None:
    if not re.fullmatch(r'[a-f0-9]{32}', hold_id):
        raise ValueError('停派编号无效')
    path = hold_marker(target)
    with FileLock(str(path) + '.lock', timeout=5):
        if read_takeover_selection(path.parent):
            raise RuntimeError('候选交接已登记，请使用交接指令放行或撤销')
        if not path.is_file() or path.read_text(encoding='ascii').strip() != hold_id:
            raise RuntimeError(f'{target} 停派编号已变更或不存在')
        path.unlink()


def require_same_drained_runtime(target: str, hold_id: str, instance: str, token: str | None = None) -> None:
    """Call around a snapshot to reject resumed writes or a different process."""
    status = hold_status(target, token)
    if status['state'] != 'held' or status.get('holdId') != hold_id or status['instance'] != instance:
        raise RuntimeError(f'{target} 仍在运行，或停派编号、运行实例已变化')


def _selection_path(data: Path) -> Path:
    return data / 'lingnet2' / 'takeover.json'


def read_takeover_selection(data: Path) -> dict | None:
    """Only the local operator can select the fixed candidate slot."""
    try:
        value = _read_object(_selection_path(data), 64 * 1024)
    except FileNotFoundError:
        return None
    if (value.get('format') != 'codeyun-lingnet-cutover-selection-v1' or
            value.get('state') not in ('standby', 'serving', 'live') or
            not isinstance(value.get('prepared'), str) or not Path(value['prepared']).is_absolute() or
            not _digest(value.get('preparedSha256'), 64) or not _digest(value.get('workspace'), 64) or
            not _digest(value.get('candidateHoldId'), 32)):
        raise ValueError('灵网接管选择文件无效')
    return value


def _prepared_candidate(directory: Path) -> tuple[dict, bytes]:
    seal = _read_bounded(directory / 'prepared.json', 64 * 1024)
    prepared = json.loads(seal)
    if not isinstance(prepared, dict):
        raise ValueError('交接候选未通过完整验封')
    holds, instances = prepared.get('holds'), prepared.get('instances')
    report = prepared.get('verification')
    required = ('verified', 'completeDirectory', 'stoppedDeliveryMatches', 'stoppedSourceMatches', 'stoppedPrivateScopeComplete')
    if (prepared.get('format') != 'codeyun-lingnet-cutover-prepared-v1' or
            not all(isinstance(value, dict) and set(value) == {'legacy', 'native'} and
                    all(_digest(entry, 32) for entry in value.values()) for value in (holds, instances)) or
            not _digest(prepared.get('legacyCopyId'), 32) or not _digest(prepared.get('nativeBackupSha256'), 64) or
            not isinstance(report, dict) or not all(report.get(key) is True for key in required) or report.get('issuer') != 'codeyun' or
            report.get('existingNativeBackupSha256') != prepared['nativeBackupSha256'] or not report.get('goals')):
        raise ValueError('交接候选未通过完整验封')
    manifest = _read_bounded(directory / 'workspace' / 'legacy-hosted-takeover.json', 64 * 1024)
    if sha256(manifest).hexdigest() != prepared.get('candidateManifestSha256'):
        raise ValueError('交接候选清单与验封摘要不符')
    return prepared, seal


def _selected_candidate(selection: dict) -> tuple[Path, dict]:
    directory = Path(selection['prepared']).resolve(strict=True)
    prepared, sealed = _prepared_candidate(directory)
    if sha256(sealed).hexdigest() != selection['preparedSha256']:
        raise ValueError('登记后的交接凭据已变化')
    return directory / 'workspace', prepared


def candidate_workspace(data: Path) -> Path:
    """Resolve the operator-registered workspace for the separate production launcher slot."""
    selection = read_takeover_selection(data)
    if not selection:
        raise RuntimeError('尚未登记灵网接管候选')
    marker = hold_marker('candidate', data)
    if selection['state'] != 'live' and _read_bounded(marker, 64).decode('ascii') != selection['candidateHoldId']:
        raise RuntimeError('候选启动前须确认自己的停派编号')
    workspace, _ = _selected_candidate(selection)
    return workspace


@contextmanager
def _takeover_locks(data: Path):
    with ExitStack() as stack:
        for path in (*[hold_marker(scope, data) for scope in ('legacy', 'native', 'candidate')], _selection_path(data)):
            stack.enter_context(FileLock(str(path) + '.lock', timeout=5))
        yield


def _write_selection(data: Path, selection: dict) -> None:
    _publish(_selection_path(data), json.dumps(selection).encode('utf-8'))


def _require_original_holds(prepared: dict) -> None:
    from backend.core.access.auth import create_local_owner_session

    token = create_local_owner_session(username='code4101', expires_minutes=5)['access_token']
    for scope in ('legacy', 'native'):
        require_same_drained_runtime(scope, prepared['holds'][scope], prepared['instances'][scope], token)


def arm_takeover(directory: Path) -> dict:
    """Admit a verified candidate to the second launcher slot while both origins stay held."""
    from backend.core.runtime.lingnet2_service import PRODUCTION_BINDING

    data = get_settings().data_dir
    directory = directory.resolve(strict=True)
    prepared, sealed = _prepared_candidate(directory)
    workspace = directory / 'workspace'
    if workspace.resolve(strict=True) != workspace:
        raise ValueError('候选工作区路径已被重定向')
    manifest = _read_object(workspace / 'legacy-hosted-takeover.json', 64 * 1024)
    if manifest.get('target') != PRODUCTION_BINDING:
        raise ValueError('候选工作区须绑定 CodeYun 的生产身份')
    with _takeover_locks(data), FileLock(str(candidate_service_lock(data)), timeout=0):
        if read_takeover_selection(data):
            raise RuntimeError('已登记灵网接管候选')
        _require_original_holds(prepared)
        report = _recovery('verify-legacy-hosted-takeover', workspace, '--workspace-scope')
        scope = report.pop('workspace', None)
        if not _digest(scope, 64) or not all(prepared['verification'].get(key) == value for key, value in report.items()):
            raise RuntimeError('候选工作区复核结果与完整验封不符')
        _require_original_holds(prepared)
        if _prepared_candidate(directory)[1] != sealed:
            raise RuntimeError('候选凭据在登记期间变化')
        hold_id = uuid4().hex
        selection = {'format': 'codeyun-lingnet-cutover-selection-v1', 'state': 'standby', 'prepared': str(directory),
                     'preparedSha256': sha256(sealed).hexdigest(), 'workspace': scope, 'candidateHoldId': hold_id}
        _publish(hold_marker('candidate', data), hold_id.encode('ascii'))
        _write_selection(data, selection)
        return {'state': 'standby', 'candidateHoldId': hold_id}


def candidate_service_lock(data: Path) -> Path:
    return data / 'lingnet2' / 'candidate-service.lock'


def change_takeover(action: str, hold_id: str) -> dict:
    """Route to a verified read-only candidate, then explicitly open its writer."""
    from backend.core.runtime.lingnet2_service import release_mode

    if action not in ('promote', 'open', 'abort') or not _digest(hold_id, 32):
        raise ValueError('交接动作或候选停派编号无效')
    data = get_settings().data_dir
    with _takeover_locks(data):
        selection = read_takeover_selection(data)
        if not selection or selection['candidateHoldId'] != hold_id:
            raise RuntimeError('交接候选停派编号已变化或不存在')
        state = selection['state']
        marker = hold_marker('candidate', data)
        if action == 'abort':
            if state == 'live' or _read_bounded(marker, 64).decode('ascii') != hold_id:
                raise RuntimeError('候选已放行或停派异常，需按回切流程核对已写入数据')
            # The standby process can keep running, but its writer stays fenced.
            _selection_path(data).unlink()
            return {'state': 'aborted'}
        if (action == 'promote' and state != 'standby') or (action == 'open' and state == 'standby'):
            raise RuntimeError('候选须先登记、再切换读取、最后放行写入')
        if release_mode() != 'primary':
            raise RuntimeError('原会话入口尚未指向灵网二代')
        _, prepared = _selected_candidate(selection)
        _require_original_holds(prepared)
        observed = hold_status('candidate')
        if observed.get('workspace') != selection['workspace']:
            raise RuntimeError('候选运行实例与已验封工作区不符')
        if action == 'open':
            through_entry = hold_status('entry')
            if any(through_entry.get(key) != observed.get(key) for key in ('instance', 'workspace', 'state', 'holdId')):
                raise RuntimeError('原入口尚未连接已验封的候选运行实例')
        if action == 'open' and state == 'live' and observed['state'] == 'open':
            return {'state': 'live'}
        if (observed['state'] != 'held' or observed.get('holdId') != hold_id or observed.get('writes') != 0 or
                _read_bounded(marker, 64).decode('ascii') != hold_id):
            raise RuntimeError('候选尚未停派，或停派编号已变化')
        state = 'serving' if action == 'promote' else 'live'
        _write_selection(data, {**selection, 'state': state})
        if action == 'open':
            marker.unlink()
        return {'state': state}


def capture_cutover(destination: Path, legacy_id: str, native_id: str, reuse_from: Path | None = None) -> dict:
    """Capture both independently sealed inputs under the same live holds."""
    from lingnet.migration_copy import stage_migration_copy
    from backend.core.runtime.lingnet2_service import MOUNT, ORIGIN
    from backend.core.runtime.lingnet_service import PORT
    from backend.plugins.modules.lingnet import CodeYunHost
    from backend.core.access.auth import create_local_owner_session

    token = create_local_owner_session(username='code4101', expires_minutes=30)['access_token']
    data = get_settings().data_dir
    native = data / 'lingnet2' / 'workspace'
    legacy = CodeYunHost().lingnet_dir()
    target = destination.parent.resolve(strict=True) / destination.name
    if target.is_relative_to(legacy.resolve()) or target.is_relative_to(native.resolve()):
        raise ValueError('交接快照须写入两个来源工作区之外的新目录')
    holds = {'legacy': legacy_id, 'native': native_id}
    runner_paths = {'runner_home': Path.home()}
    if dsh_home := os.environ.get('DSH_HOME'):
        runner_paths['dsh_home'] = Path(dsh_home)
    with ExitStack() as stack:
        for scope in holds:
            stack.enter_context(FileLock(str(hold_marker(scope)) + '.lock', timeout=5))
        instances = {scope: hold_status(scope, token)['instance'] for scope in holds}

        def check_holds():
            for scope, hold_id in holds.items():
                require_same_drained_runtime(scope, hold_id, instances[scope], token)

        check_holds()
        target.mkdir(mode=0o700)
        original = target / 'legacy'
        estimate = stage_migration_copy(legacy, original, mode='stopped-copy', dry_run=True, **runner_paths)
        native_bytes = sum(path.stat().st_size for path in native.glob('native.sqlite*') if path.is_file())
        if estimate['estimated_payload_bytes'] + native_bytes > shutil.disk_usage(target).free:
            raise RuntimeError('迁移快照预计占用超过可用空间')
        copied = stage_migration_copy(legacy, original, mode='stopped-copy', reuse_from=reuse_from,
                                      source_hold=(PORT, legacy_id), **runner_paths)
        if copied.get('sourceRuntimeInstance') != instances['legacy']:
            raise RuntimeError('一代停写运行实例已变化')
        check_holds()
        saved = _recovery('backup', 'native', native, target / 'native',
                          '--runtime-hold-url', ORIGIN + MOUNT + '/api/runtime/migration-hold',
                          '--runtime-hold-id', native_id, env={**os.environ, 'LINGNET2_RUNTIME_HOLD_TOKEN': token})
        verified = _recovery('verify', target / 'native')
        if saved['sha256'] != verified['sha256'] or verified.get('sourceRuntimeInstance') != instances['native']:
            raise RuntimeError('二代备份验封不一致')
        check_holds()
        result = {'format': 'codeyun-lingnet-cutover-capture-v1', 'holds': holds, 'instances': instances,
                  'legacyCopyId': copied['copy_id'], 'nativeBackupSha256': verified['sha256']}
        if 'codex_goals' in copied:
            result['legacyGoalSnapshot'] = copied['codex_goals']
        if reuse_from is not None:
            result['reusedFiles'] = copied['reusedFiles']
            result['reusedBytes'] = copied['reusedBytes']
        with (target / 'capture.json').open('x', encoding='utf-8') as seal:
            json.dump(result, seal)
        return result


def prepare_cutover(capture: Path, destination: Path, legacy_python: Path, mirror: str, mapping: Path, *,
                    supplier_mapping: Path | None = None, combinations: Path | None = None,
                    checkpoints: Path | None = None) -> dict:
    """Build and verify a production candidate while the exact captured sources remain held."""
    from lingnet.migration_copy import read_migration_copy
    from backend.core.access.auth import create_local_owner_session
    from backend.core.runtime.lingnet2_service import PRODUCTION_BINDING
    from backend.plugins.modules.lingnet import CodeYunHost

    address = urlsplit(mirror)
    if (address.scheme != 'http' or not address.port or address.netloc != f'127.0.0.1:{address.port}' or
            address.path or address.query or address.fragment or mirror != f'http://{address.netloc}'):
        raise ValueError('一代停写镜像须使用带端口的回环 HTTP 源站')
    if bool(supplier_mapping) != bool(combinations):
        raise ValueError('供应映射和组合候选须同时提供')
    mapping = mapping.resolve(strict=True)
    permissions = _read_object(mapping, 1024 * 1024)
    if permissions.get('target') != PRODUCTION_BINDING:
        raise ValueError('权限映射须绑定 CodeYun 生产身份和公网入口')
    root = capture.resolve(strict=True)
    target = destination.resolve()
    service_data = get_settings().data_dir / 'lingnet2'
    for protected in (root, CodeYunHost().lingnet_dir().resolve(), (service_data / 'workspace').resolve()):
        if target.is_relative_to(protected) or protected.is_relative_to(target):
            raise ValueError('交接候选须写入两个来源工作区及捕获目录之外的新目录')
    expected = _read_object(root / 'capture.json', 64 * 1024)
    holds = expected.get('holds')
    instances = expected.get('instances')
    scopes = ('legacy', 'native')
    if (expected.get('format') != 'codeyun-lingnet-cutover-capture-v1' or
            not all(isinstance(values, dict) and set(values) == set(scopes) and
                    all(isinstance(value, str) and re.fullmatch(r'[a-f0-9]{32}', value) for value in values.values())
                    for values in (holds, instances)) or
            not re.fullmatch(r'[a-f0-9]{32}', str(expected.get('legacyCopyId'))) or
            not re.fullmatch(r'[a-f0-9]{64}', str(expected.get('nativeBackupSha256')))):
        raise ValueError('交接捕获清单无效')
    legacy_copy, native_backup = root / 'legacy', root / 'native'
    runtime = _read_object(service_data / 'runtime.json', 1024 * 1024)
    if any(not key.startswith('LINGNET2_') or not isinstance(value, str) for key, value in runtime.items()):
        raise ValueError('灵网二代运行配置无效')
    python = legacy_python.resolve(strict=True)
    suppliers = ['--supplier-mapping', supplier_mapping.resolve(strict=True),
                 '--combinations', combinations.resolve(strict=True)] if supplier_mapping and combinations else []
    checkpoint_args = ['--native-checkpoints', checkpoints.resolve(strict=True)] if checkpoints else []
    token = create_local_owner_session(username='code4101', expires_minutes=120)['access_token']
    env = {**os.environ, **runtime, 'LINGNET2_LEGACY_URL': mirror, 'LINGNET2_LEGACY_TOKEN': token,
           'LINGNET2_TARGET_ADMIN_TOKEN': token, 'LINGNET2_LEGACY_DOCUMENT_TOKEN_OWNER': token,
           'LINGNET2_LEGACY_CARD_TOKEN_OWNER': token}

    with ExitStack() as stack:
        for scope in scopes:
            stack.enter_context(FileLock(str(hold_marker(scope)) + '.lock', timeout=5))

        def check_holds():
            for scope in scopes:
                require_same_drained_runtime(scope, holds[scope], instances[scope], token)

        def recovery(*args):
            result = _recovery(*args, env=env)
            check_holds()
            return result

        check_holds()
        copied = read_migration_copy(legacy_copy)
        if (copied.get('mode') != 'stopped-copy' or copied.get('copy_id') != expected['legacyCopyId'] or
                copied.get('sourceRuntimeInstance') != instances['legacy']):
            raise RuntimeError('一代副本与捕获清单不匹配')
        saved = recovery('verify', native_backup)
        if (saved.get('mode') != 'native' or saved.get('sha256') != expected['nativeBackupSha256'] or
                saved.get('sourceRuntimeInstance') != instances['native']):
            raise RuntimeError('二代备份与捕获清单不匹配')
        target.mkdir(mode=0o700)
        batch, acl, native = target / 'batch', target / 'acl', target / 'workspace'
        mapped_accounts = target / 'mapping.json'
        with mapped_accounts.open('x', encoding='utf-8') as file:
            json.dump(permissions, file, ensure_ascii=False)
        directory = recovery('stage-legacy-directory', batch, '--stopped-source', '--delivery-python', python,
                             '--delivery-data', legacy_copy, *suppliers)
        archived = directory.get('archivedSessions')
        if type(archived) is not int or archived < 0:
            raise RuntimeError('停写目录缺少旧版归档清点')
        acl_report = recovery('stage-legacy-acl', batch, mapped_accounts, acl, '--verify-target-accounts',
                              '--cards-python', python, '--cards-data', legacy_copy)
        if (acl_report.get('accountAudit') or {}).get('canonicalReady') is not True:
            raise RuntimeError('映射账号尚未通过原入口权限核对')
        if archived and acl_report.get('archiveAudience') != 'codeyun':
            raise RuntimeError('候选归档缺少一代的 CodeYun 入口访问权限')
        recovery('stage-legacy-hosted-takeover', acl, native, '--source-stopped', '--same-host-native-backup', native_backup,
                 '--goal-source', batch, python, legacy_copy, *checkpoint_args)
        manifest = native / 'legacy-hosted-takeover.json'
        candidate_manifest = _read_bounded(manifest, 64 * 1024)
        private = ['--private-mapping', mapped_accounts] if permissions.get('privateCards') or permissions.get('privateDocuments') else []
        verified = recovery('verify-legacy-hosted-takeover', native, '--complete-baseline', acl, batch,
                            '--stopped-delivery', python, legacy_copy, '--stopped-source', mirror, *private)
        required = ('verified', 'completeDirectory', 'stoppedDeliveryMatches', 'stoppedSourceMatches',
                    'stoppedPrivateScopeComplete', *(['stoppedPrivateMatches'] if private else []))
        if (not all(verified.get(key) is True for key in required) or verified.get('issuer') != 'codeyun' or
                verified.get('existingNativeBackupSha256') != expected['nativeBackupSha256'] or not verified.get('goals')):
            raise RuntimeError('全量接管验封缺少一代、权限、目标或现有二代的核对证据')
        with manifest.open('rb') as file:
            if file.read(len(candidate_manifest) + 1) != candidate_manifest:
                raise RuntimeError('原生接管清单在验封期间变化')
        result = {'format': 'codeyun-lingnet-cutover-prepared-v1', 'holds': holds, 'instances': instances,
                  'legacyCopyId': expected['legacyCopyId'], 'nativeBackupSha256': expected['nativeBackupSha256'],
                  'candidateManifestSha256': sha256(candidate_manifest).hexdigest(), 'verification': verified}
        check_holds()
        _publish(target / 'prepared.json', json.dumps(result).encode('utf-8'))
        return result
