"""Local cutover controls. A hold survives service restarts and is released by its owner."""
from __future__ import annotations

import json
from hashlib import sha256
from math import ceil
import os
import re
from secrets import token_hex
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import time
from urllib.parse import quote, urlsplit
from uuid import uuid4

import httpx
from filelock import FileLock

from backend.core.runtime.lingnet2_supplier_profiles import FILENAME as SUPPLIER_PROFILES, MAX_BYTES as SUPPLIER_LIMIT
from backend.core.runtime.lingnet2_supplier_profiles import supplier_profile_settings, supplier_profiles
from backend.core.runtime.lingnet_cutover_node import PEER_DIRECTORY_FILE, node_launch_settings, stage_node_handoff, stage_node_task_archive
from backend.core.settings import get_settings


def _recovery(*args, env: dict[str, str] | None = None, timeout: float | None = None) -> dict:
    from backend.core.services.launcher import node_script_command, run_quiet, run_quiet_tree_safe
    from backend.core.settings import ROOT_DIR

    repository = Path(ROOT_DIR).parent / 'lingnet2'
    command = node_script_command(repository / 'server' / 'recovery-cli.ts')
    options = {'cwd': repository, 'env': env, 'capture_output': True, 'text': True, 'encoding': 'utf-8'}
    argv = [*command, *map(str, args)]
    result = run_quiet(argv, **options) if timeout is None else run_quiet_tree_safe(argv, timeout=timeout, **options)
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


LEGACY_DISPATCH_RESOURCE = 'lingnet:cutover:legacy-dispatch'
FOLDER_DEFAULTS_REPAIR = 'folder-defaults-repair.json'
LIVE_WEB_SEAL = 'live-web.json'
LIVE_WEB_DIR = 'live-web'
LIVE_WEB_MIN_INTERVAL_SECONDS = 60
NODE_TRANSPORT_DIR = 'live-node-transport'
NODE_TRANSPORT_SEAL = 'transport.json'
NODE_TRANSPORT_ENTRY = 'entry.json'


def hold_marker(target: str, data: Path | None = None) -> Path:
    if target not in ('legacy', 'native', 'candidate'):
        raise ValueError('未知灵网工作区')
    return (data if data is not None else get_settings().data_dir) / f'lingnet-cutover-{target}.hold'


def hold_status(target: str, token: str | None = None) -> dict:
    if target == 'legacy':
        from backend.core.runtime.lingnet_service import BASE, runtime_health
        # Busy dispatch can delay a valid health response beyond the quick UI probe.
        try:
            health = runtime_health(require_identity=True)
        except RuntimeError as exc:
            if isinstance(exc.__cause__, httpx.TransportError):
                raise httpx.ConnectError('一代健康接口暂时不可读') from exc
            raise
        if not health:
            raise httpx.ConnectError('一代运行实例暂时未就绪')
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


def require_cutover_gateway() -> bool:
    """Confirm the running CodeYun host understands the candidate slot."""
    from backend.core.runtime.lingnet2_service import (
        PRODUCTION_BINDING, TAKEOVER_PROTOCOL, TAKEOVER_PROTOCOL_HEADER,
    )

    verifier = urlsplit(PRODUCTION_BINDING['verifier'])
    origin = f'{verifier.scheme}://{verifier.netloc}'
    with httpx.Client(timeout=5, trust_env=False) as client:
        response = client.get(origin + '/api/lingnet-host/release').raise_for_status()
    if response.headers.get(TAKEOVER_PROTOCOL_HEADER) != TAKEOVER_PROTOCOL:
        raise RuntimeError('现网 CodeYun 宿主尚未加载灵网候选路由，请先完成宿主 staged 发布')
    if response.json().get('mode') != 'primary':
        raise RuntimeError('现网 CodeYun 宿主尚未使用灵网主入口模式')
    return True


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


def _verified_terminal_outbox(report: dict, copy_id: str) -> dict:
    census = report.get('terminalOutbox')
    if (report.get('stoppedTerminalOutboxMatches') is not True or not isinstance(census, dict) or
            census.get('copyId') != copy_id or census.get('node') != report.get('sourceNode') or
            not isinstance(census.get('node'), str) or not _digest(census.get('sha256'), 64) or
            type(census.get('items')) is not int or type(census.get('waitingReview')) is not int or
            not 0 <= census['waitingReview'] <= census['items'] <= 10_000):
        raise ValueError('交接候选缺少同一停写副本的终端队列核对')
    return census


_WEB_ASSET = re.compile(r'assets/[A-Za-z0-9_-]+\.(?:js|css)')


def _web_bundle_hashes(directory: Path) -> dict[str, str]:
    """Verify the CodeYun host bridge and the relative assets served at the original mount."""
    assets = directory / 'assets'
    if directory.resolve(strict=True) != directory or assets.resolve(strict=True) != assets:
        raise ValueError('交接前端目录不能使用链接')
    files = {p.relative_to(directory).as_posix(): p for p in assets.iterdir()}
    if not files or any(not _WEB_ASSET.fullmatch(name) for name in files):
        raise ValueError('交接前端资源路径无效')
    files.update({name: directory / name for name in ('index.html', 'host-preview.js')})
    manifest = {}
    for name, file in sorted(files.items()):
        if not file.is_file() or file.resolve(strict=True) != file:
            raise ValueError('交接前端缺少普通资源文件')
        body = _read_bounded(file, 16 * 1024**2)
        if not body:
            raise ValueError('交接前端资源为空')
        if name == 'index.html':
            references = re.findall(r'''(?:src|href)=["']\./(assets/[^"']+)["']''', body.decode('utf-8'))
            if not any(name.endswith('.js') for name in references) or any(name not in files for name in references):
                raise ValueError('交接前端入口缺少构建资源')
        manifest[name] = sha256(body).hexdigest()
    return manifest


def _web_bundle_digest(directory: Path) -> str:
    return sha256(json.dumps(_web_bundle_hashes(directory), separators=(',', ':')).encode('ascii')).hexdigest()


def _stage_web_bundle(directory: Path) -> str:
    from backend.core.services.launcher import node_script_command, run_quiet_tree_safe
    from backend.core.settings import ROOT_DIR

    repository = Path(ROOT_DIR).parent / 'lingnet2'
    vite = repository / 'node_modules' / 'vite' / 'bin' / 'vite.js'
    if os.path.lexists(directory):
        raise FileExistsError('交接前端须写入新的候选目录')
    run_quiet_tree_safe([*node_script_command(vite), 'build', '--outDir', str(directory)], cwd=repository,
                        timeout=120, check=True, capture_output=True)
    return _web_bundle_digest(directory)


def _prepared_candidate(directory: Path) -> tuple[dict, bytes, bytes | None]:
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
    web = directory / 'web'
    web_digest = prepared.get('webSha256')
    if web_digest is not None or os.path.lexists(web):
        if not _digest(web_digest, 64) or _web_bundle_digest(web) != web_digest:
            raise ValueError('交接前端与验封摘要不符')
    combination = directory / 'combinations.json'
    digest = prepared.get('combinationSha256')
    if digest is not None or os.path.lexists(combination):
        if not _digest(digest, 64) or combination.is_symlink() or sha256(_read_bounded(combination, 4 * 1024**2)).hexdigest() != digest:
            raise ValueError('组合候选与已验封的运行配置不符')
    profile_file = directory / SUPPLIER_PROFILES
    profile_digest = prepared.get('supplierProfilesSha256')
    profile_bytes = None
    if profile_digest is not None or os.path.lexists(profile_file):
        if not _digest(profile_digest, 64) or digest is None or profile_file.is_symlink():
            raise ValueError('供应候选与已验封的运行配置不符')
        profile_bytes = _read_bounded(profile_file, SUPPLIER_LIMIT)
        if sha256(profile_bytes).hexdigest() != profile_digest:
            raise ValueError('供应候选与已验封的运行配置不符')
    node_launch_settings(directory, prepared, verify_roster=False)
    return prepared, seal, profile_bytes


def _selected_candidate(selection: dict) -> tuple[Path, dict, bytes | None]:
    directory = Path(selection['prepared']).resolve(strict=True)
    prepared, sealed, profiles = _prepared_candidate(directory)
    if sha256(sealed).hexdigest() != selection['preparedSha256']:
        raise ValueError('登记后的交接凭据已变化')
    if selection['state'] != 'live':
        node_launch_settings(directory, prepared, verify_roster=True)
    return directory / 'workspace', prepared, profiles


def _registered_candidate(data: Path, *, selection: dict | None = None) -> tuple[Path, dict, bytes | None]:
    if selection is None:
        selection = read_takeover_selection(data)
    if not selection:
        raise RuntimeError('尚未登记灵网接管候选')
    marker = hold_marker('candidate', data)
    if selection['state'] != 'live' and _read_bounded(marker, 64).decode('ascii') != selection['candidateHoldId']:
        raise RuntimeError('候选启动前须确认自己的停派编号')
    return _selected_candidate(selection)


def candidate_workspace(data: Path) -> Path:
    """Resolve the operator-registered workspace for the separate production launcher slot."""
    return _registered_candidate(data)[0]


def audit_candidate_folder_defaults(destination: Path | None = None, *, stage: bool = False) -> dict:
    """Read folder defaults from the original, still-held source of the selected takeover."""
    from backend.core.access.auth import create_local_owner_session
    from backend.core.runtime.lingnet_service import BASE
    from backend.core.temp_paths import codeyun_temp_root

    data = get_settings().data_dir
    with _takeover_locks(data):
        selection = read_takeover_selection(data)
        if not selection or selection['state'] != 'live':
            raise RuntimeError('分组补迁要求已启用的接管工作区')
        workspace, prepared, _profiles = _registered_candidate(data)
        hold_id, instance = prepared['holds']['legacy'], prepared['instances']['legacy']
        require_same_drained_runtime('legacy', hold_id, instance)
        token = create_local_owner_session(username='code4101', expires_minutes=5)['access_token']
        env = {**os.environ, 'LINGNET2_LEGACY_URL': BASE, 'LINGNET2_LEGACY_TOKEN': token}
        target = workspace.parent / FOLDER_DEFAULTS_REPAIR if stage else destination
        if target is None:
            result = _recovery('audit-legacy-folder-repair', workspace.parent / 'batch', env=env, timeout=120)
            require_same_drained_runtime('legacy', hold_id, instance)
            return result
        with TemporaryDirectory(dir=codeyun_temp_root('lingnet2'), prefix='folder-repair-') as temporary:
            proof = Path(temporary) / FOLDER_DEFAULTS_REPAIR
            result = _recovery('audit-legacy-folder-repair', workspace.parent / 'batch', proof, env=env, timeout=120)
            require_same_drained_runtime('legacy', hold_id, instance)
            content = _read_bounded(proof, 512 * 1024)
            if target.exists():
                if _read_bounded(target, 512 * 1024) != content:
                    raise FileExistsError('分组补迁凭据已存在且内容不同')
            else:
                _publish(target, content)
            return {**result, 'staged': True}


def candidate_launch_settings(data: Path, settings: dict[str, str]) -> tuple[Path, dict]:
    """Use the candidate's sealed frontend, supplier and node settings."""
    selection = read_takeover_selection(data)
    workspace, prepared, profiles = _registered_candidate(data, selection=selection)
    additions = {}
    if profiles is not None:
        additions, _ = supplier_profile_settings(json.loads(profiles), settings, workspace.parent)
        if any(key.endswith('_LEGACY_RESOURCE') for key in additions):
            additions['LINGNET2_MANAGED_SUPPLIERS'] = '1'
            additions['LINGNET2_MANAGED_SUPPLIER_HOME'] = str(workspace.parent / 'supplier-home')
    if 'combinationSha256' in prepared:
        additions['LINGNET2_COMBINATION_FILE'] = str(workspace.parent / 'combinations.json')
    web = candidate_web_directory(workspace.parent, selection)
    if web is not None:
        additions['LINGNET2_WEB_DIST'] = str(web)
    folder_repair = workspace.parent / FOLDER_DEFAULTS_REPAIR
    if folder_repair.exists():
        if not folder_repair.is_file() or folder_repair.is_symlink():
            raise ValueError('分组补迁凭据不是普通文件')
        additions['LINGNET2_LEGACY_FOLDER_DEFAULTS'] = str(folder_repair)
    additions.update(node_launch_settings(workspace.parent, prepared, verify_roster=False))
    return workspace, additions


def candidate_web_directory(directory: Path, selection: dict | None) -> Path | None:
    """Resolve a web-only release bound to the registered candidate, or its original bundle."""
    seal = directory / LIVE_WEB_SEAL
    if selection and selection['state'] == 'live' and os.path.lexists(seal):
        if not seal.is_file() or seal.resolve(strict=True) != seal:
            raise ValueError('在线前端发布凭据不是普通文件')
        evidence = _read_object(seal, 2048)
        digest = evidence.get('webSha256')
        if (evidence != {'preparedSha256': selection['preparedSha256'], 'webSha256': digest} or not _digest(digest, 64)):
            raise ValueError('在线前端发布凭据与当前工作区不符')
        bundle = directory / LIVE_WEB_DIR / digest
        if _web_bundle_digest(bundle) != digest:
            raise ValueError('在线前端与发布凭据摘要不符')
        return bundle
    return (directory / 'web') if (directory / 'web').is_dir() else None


def stage_live_web() -> dict:
    """Publish a verified browser bundle for live requests; leave the launcher and takeover seal in place."""
    from backend.core.runtime.lingnet2_service import CANDIDATE_ORIGIN, MOUNT
    from backend.core.settings import ROOT_DIR

    data = get_settings().data_dir
    build = Path(ROOT_DIR).parent / 'lingnet2' / 'dist'
    digest = _web_bundle_digest(build)
    with _takeover_locks(data):
        selection = read_takeover_selection(data)
        if not selection or selection['state'] != 'live':
            raise RuntimeError('在线前端发布要求已启用的接管工作区')
        workspace, _, _ = _selected_candidate(selection)
        directory = workspace.parent
        current = candidate_web_directory(directory, selection)
        if current is not None and _web_bundle_digest(current) == digest:
            return {'staged': False, 'webSha256': digest}
        live_seal = directory / LIVE_WEB_SEAL
        if live_seal.exists():
            retry_after = ceil(live_seal.stat().st_mtime + LIVE_WEB_MIN_INTERVAL_SECONDS - time())
            if retry_after > 0:
                return {'staged': False, 'retryAfterSeconds': retry_after}
        if current is not None:
            # Leave the serving bundle in place until its replacement has loaded.
            with httpx.Client(base_url=CANDIDATE_ORIGIN + MOUNT, trust_env=False, timeout=8) as client:
                for name, endpoint in (('index.html', './'), ('host-preview.js', 'host-preview.js')):
                    result = client.get(endpoint).raise_for_status()
                    if result.content != _read_bounded(current / name, 16 * 1024**2):
                        raise RuntimeError('在线入口尚未加载上次发布的前端')
        releases = directory / LIVE_WEB_DIR
        releases.mkdir(mode=0o700, exist_ok=True)
        if releases.resolve(strict=True) != releases:
            raise ValueError('在线前端发布目录不能使用链接')
        target = releases / digest
        if not os.path.lexists(target):
            with TemporaryDirectory(prefix='stage-', dir=releases) as scratch:
                bundle = Path(scratch) / 'bundle'
                (bundle / 'assets').mkdir(parents=True)
                for name in _web_bundle_hashes(build):
                    (bundle / name).write_bytes(_read_bounded(build / name, 16 * 1024**2))
                if _web_bundle_digest(bundle) != digest:
                    raise ValueError('前端构建在发布期间发生变化')
                bundle.rename(target)
        if _web_bundle_digest(target) != digest:
            raise ValueError('已保存的前端与构建摘要不符')
        # Only retain the staged and serving releases. The original sealed bundle lives outside this directory.
        for path in releases.iterdir():
            if path in (current, target) or not _digest(path.name, 64) or not path.is_dir() or path.resolve(strict=True) != path:
                continue
            if _web_bundle_digest(path) != path.name:
                continue
            for name in _web_bundle_hashes(path):
                (path / name).unlink()
            (path / 'assets').rmdir()
            path.rmdir()
        evidence = {'preparedSha256': selection['preparedSha256'], 'webSha256': digest}
        _publish(live_seal, json.dumps(evidence).encode('ascii'))
        return {'staged': True, 'webSha256': digest}


def _verify_node_transport(directory: Path, selection: dict, prepared: dict) -> tuple[dict, dict[str, str]]:
    if directory.resolve(strict=True) != directory:
        raise ValueError('在线节点交接目录不能使用链接')
    seal = directory / NODE_TRANSPORT_SEAL
    if seal.is_symlink() or not seal.is_file():
        raise ValueError('在线节点交接凭据不是普通文件')
    proof = _read_object(seal, 8192)
    source_node = prepared['verification']['sourceNode']
    binding = {'format': 'codeyun-lingnet-live-node-transport-v1', 'sourceNode': source_node,
               'workspace': selection['workspace'], 'preparedSha256': selection['preparedSha256']}
    if (set(proof) != {*binding, 'nodeHandoff', 'nodeTaskArchive'} or
            any(proof[key] != value for key, value in binding.items()) or
            not isinstance(proof['nodeHandoff'], dict) or not isinstance(proof['nodeTaskArchive'], dict)):
        raise ValueError('在线节点交接凭据与当前工作区不符')
    settings = node_launch_settings(directory, {**proof, 'verification': {'sourceNode': source_node}}, verify_roster=True)
    return proof, settings


def live_node_transport_settings(data: Path) -> dict[str, str]:
    """Load only acknowledged staged data from the same live workspace."""
    selection = read_takeover_selection(data)
    if not selection or selection['state'] != 'live':
        return {}
    directory = Path(selection['prepared']).resolve(strict=True) / NODE_TRANSPORT_DIR
    if not os.path.lexists(directory):
        return {}
    _workspace, prepared, _profiles = _selected_candidate(selection)
    _proof, settings = _verify_node_transport(directory, selection, prepared)
    return {**settings, 'LINGNET2_PEER_ROSTER_SEED': str(directory / 'workspace' / PEER_DIRECTORY_FILE),
            'LINGNET2_PEER_INBOX': '1', 'LINGNET2_PEER_FILES': '1', 'LINGNET2_PEER_SPLIT_TRANSPORT': '1'}


def stage_live_node_transport() -> dict:
    """Seal a stopped node's credentials and read-only tasks for the already selected web workspace."""
    from backend.core.access.auth import create_local_owner_session
    from backend.core.runtime.lingnet_service import BASE

    data = get_settings().data_dir
    with _takeover_locks(data):
        selection = read_takeover_selection(data)
        if not selection or selection['state'] != 'live':
            raise RuntimeError('在线节点交接要求已启用的工作区')
        workspace, prepared, _profiles = _selected_candidate(selection)
        runtime = _runtime_settings()
        source_node = prepared['verification'].get('sourceNode')
        if (not source_node or 'nodeHandoff' in prepared or
                any(runtime.get(key) for key in ('LINGNET2_NODE_ID', 'LINGNET2_NODE_TOKEN'))):
            raise RuntimeError('现有节点身份或通讯录须先核对')
        directory = workspace.parent / NODE_TRANSPORT_DIR
        if not os.path.lexists(directory):
            if os.path.lexists(workspace / PEER_DIRECTORY_FILE):
                raise RuntimeError('现有节点身份或通讯录须先核对')
            token = create_local_owner_session(username='code4101', expires_minutes=10)['access_token']
            env = {**os.environ, 'LINGNET2_LEGACY_URL': BASE, 'LINGNET2_LEGACY_TOKEN': token}

            def check_source():
                require_same_drained_runtime('legacy', prepared['holds']['legacy'], prepared['instances']['legacy'], token)

            def recovery(*args):
                result = _recovery(*args, env=env, timeout=180)
                check_source()
                return result

            with TemporaryDirectory(dir=workspace.parent, prefix='live-node-proof-') as temporary:
                stage = Path(temporary) / NODE_TRANSPORT_DIR
                (stage / 'workspace').mkdir(parents=True, mode=0o700)
                check_source()
                handoff = stage_node_handoff(stage, BASE, token, source_node, recovery=recovery, check_holds=check_source)
                archive = stage_node_task_archive(stage, source_node, recovery=recovery)
                proof = {'format': 'codeyun-lingnet-live-node-transport-v1', 'sourceNode': source_node,
                         'workspace': selection['workspace'], 'preparedSha256': selection['preparedSha256'],
                         'nodeHandoff': handoff, 'nodeTaskArchive': archive}
                _publish(stage / NODE_TRANSPORT_SEAL, json.dumps(proof).encode('utf-8'))
                _verify_node_transport(stage, selection, prepared)
                check_source()
                stage.rename(directory)
        proof, _settings = _verify_node_transport(directory, selection, prepared)
        return {'staged': True, 'revision': selection['preparedSha256'][:16],
                'peerCount': proof['nodeHandoff']['peers'], 'identifiedPeerCount': proof['nodeHandoff']['withIdentity'],
                'taskSessions': proof['nodeTaskArchive']['sessions'], 'taskTurns': proof['nodeTaskArchive']['turns']}


def _node_transport_entry(selection: dict) -> dict[str, str]:
    return {'workspace': selection['workspace'], 'preparedSha256': selection['preparedSha256']}


def live_node_transport_open(data: Path) -> bool:
    """Read the short ingress admission marker on each matched old-protocol request."""
    selection = read_takeover_selection(data)
    if not selection or selection['state'] != 'live':
        return False
    directory = Path(selection['prepared']) / NODE_TRANSPORT_DIR
    entry = directory / NODE_TRANSPORT_ENTRY
    try:
        if entry.is_symlink() or directory.is_symlink():
            raise ValueError('在线节点入口凭据不能使用链接')
        binding = _read_object(entry, 4096)
    except FileNotFoundError:
        return False
    if binding != _node_transport_entry(selection):
        raise ValueError('在线节点入口已离开原工作区')
    return True


def open_live_node_transport() -> dict:
    """Admit only the staged, started receiver, while the old sender and receiver stay stopped."""
    from backend.core.runtime.lingnet2_service import CANDIDATE_ORIGIN, MOUNT, release_mode

    data = get_settings().data_dir
    with _takeover_locks(data):
        selection = read_takeover_selection(data)
        if release_mode() != 'primary' or not selection or selection['state'] != 'live' or hold_marker('candidate', data).exists():
            raise RuntimeError('在线节点入口要求已放行的主工作区')
        workspace, prepared, _profiles = _selected_candidate(selection)
        directory = workspace.parent / NODE_TRANSPORT_DIR
        proof, settings = _verify_node_transport(directory, selection, prepared)

        def check_source():
            require_same_drained_runtime('legacy', prepared['holds']['legacy'], prepared['instances']['legacy'])

        check_source()
        with httpx.Client(base_url=CANDIDATE_ORIGIN + MOUNT, trust_env=False, timeout=8,
                          headers={'Authorization': 'Bearer ' + settings['LINGNET2_NODE_TOKEN']}) as client:
            for prefix in ('api/lingnet', 'api/device-agent'):
                response = client.get(prefix + '/manifest')
                response.raise_for_status()
                manifest = response.json()
                if (manifest.get('device_id') != proof['sourceNode'] or
                        (manifest.get('agent') or {}).get('implementation') != 'lingnet2' or
                        not {'messages', 'files', 'turn_history', 'speedtest'}.issubset(manifest.get('capabilities') or [])):
                    raise RuntimeError('候选节点身份或原协议收件能力未就绪')
        check_source()
        _publish(directory / NODE_TRANSPORT_ENTRY, json.dumps(_node_transport_entry(selection)).encode('utf-8'))
        return {'open': True, 'revision': selection['preparedSha256'][:16]}


def request_live_node_launcher_reload(*, expected_pid: int | None = None) -> dict:
    """Ask the selected child to drain and release its launcher after a node settings change."""
    from backend.core.access.auth import create_local_owner_session
    from backend.core.runtime.lingnet2_service import CANDIDATE_ORIGIN, MOUNT

    data = get_settings().data_dir
    with _takeover_locks(data):
        selection = read_takeover_selection(data)
        if not selection or selection['state'] != 'live' or hold_marker('candidate', data).exists():
            raise RuntimeError('在线启动器重载要求已放行的工作区')
        workspace, prepared, _profiles = _selected_candidate(selection)
        _verify_node_transport(workspace.parent / NODE_TRANSPORT_DIR, selection, prepared)
        token = create_local_owner_session(username='code4101', expires_minutes=5)['access_token']
        path = workspace / '.launcher-reload-token'
        capability = token_hex(32)
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w', encoding='ascii') as file:
            file.write(capability)
        try:
            with httpx.Client(base_url=CANDIDATE_ORIGIN + MOUNT, trust_env=False, timeout=8,
                              headers={'Authorization': 'Bearer ' + token}) as client:
                status = client.get('api/runtime/service')
                status.raise_for_status()
                current = status.json()
                if expected_pid is not None and current.get('pid') != expected_pid:
                    raise RuntimeError('在线进程已变化，取消本次启动器接管')
                if current.get('restartRequestedAt') is not None:
                    raise RuntimeError('已有灵网进程重启，请等待后重试')
                requested = client.post('api/runtime/service/reload-launcher', json={'expectedPid': current['pid']},
                                        headers={'X-LingNet-Launcher-Control': capability})
                requested.raise_for_status()
                if requested.status_code != 202:
                    raise RuntimeError('灵网进程已变更，请重新核对')
                return requested.json()
        finally:
            path.unlink(missing_ok=True)


@contextmanager
def _takeover_locks(data: Path):
    with ExitStack() as stack:
        for path in (*[hold_marker(scope, data) for scope in ('legacy', 'native', 'candidate')], _selection_path(data)):
            stack.enter_context(FileLock(str(path) + '.lock', timeout=5))
        yield


def _write_selection(data: Path, selection: dict) -> None:
    _publish(_selection_path(data), json.dumps(selection).encode('utf-8'))


def allow_shared_lingnet_write(path: str, hold_id: str) -> bool:
    """Keep the original shared configuration writable after the conversation handover."""
    from backend.core.runtime.lingnet2_service import release_mode

    suffix = path.removeprefix('/api/lingnet/admin/')
    if suffix == path or any(part in ('.', '..') for part in suffix.split('/')):
        return False
    shared_configuration = (suffix.startswith('combos/') or re.fullmatch(
        r'(?:skills|memories)/[^/]+/(?:enabled|file)|memories/switches/[^/]+', suffix))
    if not shared_configuration:
        return False
    data = get_settings().data_dir
    try:
        selection = read_takeover_selection(data)
        if not selection or selection['state'] != 'live' or release_mode() != 'primary':
            return False
        try:
            hold_marker('candidate', data).lstat()
        except FileNotFoundError:
            pass
        else:
            return False
        seal = _read_bounded(Path(selection['prepared']) / 'prepared.json', 64 * 1024)
        if sha256(seal).hexdigest() != selection['preparedSha256']:
            return False
        return json.loads(seal)['holds']['legacy'] == hold_id
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _require_original_holds(prepared: dict) -> None:
    from backend.core.access.auth import create_local_owner_session

    token = create_local_owner_session(username='code4101', expires_minutes=5)['access_token']
    for scope in ('legacy', 'native'):
        require_same_drained_runtime(scope, prepared['holds'][scope], prepared['instances'][scope], token)


def _require_terminal_dispatch_ready(prepared: dict) -> None:
    terminal_items = _verified_terminal_outbox(prepared['verification'], prepared['legacyCopyId'])['items']
    if terminal_items:
        raise RuntimeError(f'一代停写副本的 {terminal_items} 条终端队列已保存，仍须核对接管后的终端派发')


def arm_takeover(directory: Path, *, timeout: float | None = None) -> dict:
    """Admit a verified candidate to the second launcher slot while both origins stay held."""
    from backend.core.runtime.lingnet2_service import PRODUCTION_BINDING

    data = get_settings().data_dir
    directory = directory.resolve(strict=True)
    prepared, sealed, _ = _prepared_candidate(directory)
    node_launch_settings(directory, prepared, verify_roster=True)
    _require_terminal_dispatch_ready(prepared)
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
        verify_options = {} if timeout is None else {'timeout': timeout}
        report = _recovery('verify-legacy-hosted-takeover', workspace, '--workspace-scope', **verify_options)
        scope = report.pop('workspace', None)
        if not _digest(scope, 64) or not all(prepared['verification'].get(key) == value for key, value in report.items()):
            raise RuntimeError('候选工作区复核结果与完整验封不符')
        _require_original_holds(prepared)
        if _prepared_candidate(directory)[1] != sealed:
            raise RuntimeError('候选凭据在登记期间变化')
        node_launch_settings(directory, prepared, verify_roster=True)
        hold_id = uuid4().hex
        selection = {'format': 'codeyun-lingnet-cutover-selection-v1', 'state': 'standby', 'prepared': str(directory),
                     'preparedSha256': sha256(sealed).hexdigest(), 'workspace': scope, 'candidateHoldId': hold_id}
        _publish(hold_marker('candidate', data), hold_id.encode('ascii'))
        _write_selection(data, selection)
        return {'state': 'standby', 'candidateHoldId': hold_id}


def candidate_service_lock(data: Path) -> Path:
    return data / 'lingnet2' / 'candidate-service.lock'


def hold_live_candidate(expected_instance: str) -> str:
    """Fence new work on the selected live candidate before maintenance."""
    from backend.core.runtime.lingnet2_service import release_mode

    if not _digest(expected_instance, 32):
        raise ValueError('候选运行实例无效')
    data = get_settings().data_dir
    marker = hold_marker('candidate', data)
    with _takeover_locks(data):
        selection = read_takeover_selection(data)
        current = hold_status('candidate')
        if (not selection or selection['state'] != 'live' or release_mode() != 'primary'
                or current['state'] != 'open' or current['instance'] != expected_instance
                or current.get('workspace') != selection['workspace'] or marker.exists()):
            raise RuntimeError('生产候选工作区或运行实例已变化')
        hold_id = selection['candidateHoldId']
        _publish(marker, hold_id.encode('ascii'))
        try:
            installed = hold_status('candidate')
            if (installed['instance'] != expected_instance or installed.get('holdId') != hold_id
                    or installed.get('workspace') != selection['workspace'] or installed['state'] not in ('draining', 'held')):
                raise RuntimeError('候选进程没有接收维护停派编号')
        except Exception:
            marker.unlink(missing_ok=True)
            raise
        return hold_id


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
        _, prepared, _ = _selected_candidate(selection)
        if 'nodeHandoff' in prepared and state != 'live':
            raise RuntimeError('节点候选仅供停派预演，节点协议路由及在途任务仍需完成核对')
        if state != 'live':
            _require_terminal_dispatch_ready(prepared)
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


def _codeyun_account(value: str) -> bool:
    return isinstance(value, str) and re.fullmatch(r'[1-9]\d{0,18}', value, re.ASCII) is not None and int(value) < 2**63


def _legacy_account_inputs(client: httpx.Client, identity_url: str) -> tuple[dict, list, dict]:
    identity = client.get(identity_url).raise_for_status().json()
    catalog = client.get('/api/lingnet/admin/sessions').raise_for_status().json()
    viewer = catalog.get('viewer') or {}
    if (identity.get('issuer') != 'codeyun' or identity.get('superuser') is not True or
            viewer.get('id') != identity.get('id') or viewer.get('superuser') is not True):
        raise RuntimeError('新旧入口须识别为同一个 CodeYun 管理账号')
    users = {row['id']: row.get('superuser') for row in catalog['users']}
    if len(users) != len(catalog['users']) or not all(_codeyun_account(key) and type(value) is bool for key, value in users.items()):
        raise RuntimeError('旧版会话目录账号名单无效')
    acls = {}
    for row in catalog['folders']:
        folder = row['id']
        acl = client.get('/api/lingnet/admin/sessions/folders/' + quote(folder, safe='') + '/permissions').raise_for_status().json()
        if (acl.get('id') != folder or type(acl.get('configured')) is not bool or folder in acls or
                (not acl['configured'] and acl.get('default_audience') != 'codeyun')):
            raise RuntimeError('分组访问范围无法从一代取得完整证据')
        permissions = acl.get('permissions')
        if not isinstance(permissions, dict) or not all(isinstance(permissions.get(role), list) for role in ('manage', 'edit', 'read')):
            raise RuntimeError('一代分组权限名单无效')
        acls[folder] = {key: acl.get(key) for key in ('owner', 'permissions', 'configured', 'default_audience')}
    return identity, [{'id': key, 'superuser': users[key]} for key in sorted(users)], acls


def prepare_cutover_accounts(destination: Path) -> dict:
    """Export same-host identity mappings and the mirror roster without storing session tokens."""
    from lingnet.personal_cards_export import export_private_scope
    from backend.core.access.auth import create_local_owner_session
    from backend.core.runtime.lingnet2_service import PRODUCTION_BINDING
    from backend.plugins.modules.lingnet import CodeYunHost

    target = destination.parent.resolve(strict=True) / destination.name
    if target.exists():
        raise FileExistsError('迁移账号输入目录已存在')
    identity_url = PRODUCTION_BINDING['verifier']
    source = CodeYunHost().lingnet_dir()
    verifier = urlsplit(identity_url)
    token = create_local_owner_session(username='code4101', expires_minutes=10)['access_token']
    with httpx.Client(base_url=f'{verifier.scheme}://{verifier.netloc}', trust_env=False, timeout=15,
                      headers={'Authorization': f'Bearer {token}'}) as client:
        identity, roster, folders = _legacy_account_inputs(client, identity_url)
        private = export_private_scope(source)
        ids = {acl['owner'] for acl in folders.values() if acl['owner']}
        for acl in folders.values():
            for role in ('manage', 'edit', 'read'):
                ids.update(acl['permissions'][role])
        cards, documents = {}, []
        counts = dict.fromkeys(('memos', 'excerpts', 'documents'), 0)
        for scope in private['scopes']:
            actor = scope['owner']
            ids.add(actor)
            session = {'ai': scope['ai'], 'id': scope['id']}
            if scope['memos'] or scope['excerpts']:
                cards.setdefault(actor, []).append(session)
            if scope['documents']:
                if actor != identity['id']:
                    raise RuntimeError('其他账号的私人文件引用需要该账号的已核验迁移映射')
                documents.append(session)
            for key in counts:
                counts[key] += scope[key]
        known = {row['id'] for row in roster}
        for account in sorted(ids):
            if account not in known or not _codeyun_account(account):
                raise RuntimeError('原权限或私人记录指定了不能映射的账号')
            access = client.get(identity_url + '/accounts/' + account).raise_for_status().json()
            if (access.get('issuer') != 'codeyun' or access.get('id') != account or
                    not all(access.get(key) is True for key in ('exists', 'active', 'canonical'))):
                raise RuntimeError('旧权限账号未通过原入口准入核验')
        if _legacy_account_inputs(client, identity_url) != (identity, roster, folders) or export_private_scope(source) != private:
            raise RuntimeError('账号、分组权限或私人范围在采集期间变化，请重新采集')
    mapping = {'target': PRODUCTION_BINDING, 'accounts': [{'source': key, 'target': key} for key in sorted(ids)],
               'superuserOnly': [], 'privateCards': [{'source': key, 'sessions': cards[key]} for key in sorted(cards)]}
    if documents:
        mapping['privateDocuments'] = [{'source': identity['id'], 'tokenEnv': 'LINGNET2_LEGACY_DOCUMENT_TOKEN_OWNER', 'sessions': documents}]
    with TemporaryDirectory(dir=target.parent, prefix='lingnet-inputs-') as temporary:
        bundle = Path(temporary) / 'inputs'
        bundle.mkdir()
        for name, result in (('accounts.json', roster), ('mapping.json', mapping)):
            (bundle / name).write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
        bundle.rename(target)
    return {'folderCount': len(folders), 'rosterCount': len(roster), 'mappedAccounts': len(ids), **counts}


def cutover_mirror_command(capture: Path, roster: Path, port: int) -> tuple[list[str], dict]:
    """Use the captured private runner home and the original host identity."""
    from lingnet.migration_copy import read_migration_copy
    from backend.core.runtime.lingnet2_service import PRODUCTION_BINDING

    root = capture.resolve(strict=True)
    expected = _read_object(root / 'capture.json', 64 * 1024)
    source = root / 'legacy'
    copied = read_migration_copy(source)
    if (expected.get('format') != 'codeyun-lingnet-cutover-capture-v1' or copied.get('mode') != 'stopped-copy' or
            copied.get('copy_id') != expected.get('legacyCopyId') or
            not _digest(copied.get('sourceRuntimeInstance'), 32) or
            copied['sourceRuntimeInstance'] != (expected.get('instances') or {}).get('legacy')):
        raise RuntimeError('停写镜像与交接捕获清单不符')
    home = source / 'runner-home'
    env = {**os.environ, 'HOME': str(home), 'USERPROFILE': str(home), 'CODEX_HOME': str(home / '.codex'),
           'CLAUDE_CONFIG_DIR': str(home / '.claude'), 'DSH_HOME': str(home / '.dsh')}
    return ([sys.executable, '-m', 'lingnet', '--data-dir', str(source), 'serve-migration-mirror', '--port', str(port),
             '--host-identity', PRODUCTION_BINDING['verifier'], '--host-issuer', PRODUCTION_BINDING['issuer'],
             '--host-accounts', str(roster.resolve(strict=True))], env)


def serve_cutover_mirror(capture: Path, roster: Path, port: int) -> None:
    from backend.core.services.launcher import run_quiet

    command, env = cutover_mirror_command(capture, roster, port)
    run_quiet(command, env=env, check=True)


def _capture_sources(destination: Path) -> tuple[Path, Path, dict[str, Path]]:
    from backend.plugins.modules.lingnet import CodeYunHost

    native = get_settings().data_dir / 'lingnet2' / 'workspace'
    legacy = CodeYunHost().lingnet_dir()
    for source in (legacy.resolve(), native.resolve()):
        if destination.is_relative_to(source) or source.is_relative_to(destination):
            raise ValueError('交接快照须写入两个来源工作区之外的新目录')
    runner_paths = {'runner_home': Path.home()}
    if dsh_home := os.environ.get('DSH_HOME'):
        runner_paths['dsh_home'] = Path(dsh_home)
    return legacy, native, runner_paths


def _estimate_capture(legacy: Path, native: Path, destination: Path, paths: dict[str, Path], reuse_from: Path | None) -> dict:
    from lingnet.migration_copy import stage_migration_copy

    estimate = stage_migration_copy(legacy, destination, mode='stopped-copy', dry_run=True, reuse_from=reuse_from, **paths)
    native_bytes = sum(path.stat().st_size for path in native.glob('native.sqlite*') if path.is_file())
    copy_bytes = estimate['estimated_copy_bytes']
    free = estimate['destination_free_bytes']
    return {'legacyBytes': estimate['estimated_payload_bytes'], 'legacyCopyBytes': copy_bytes,
            'legacyReusedBytes': estimate['estimated_reused_bytes'], 'legacyReusedFiles': estimate['estimated_reused_files'],
            'nativeBytes': native_bytes, 'freeBytes': free, 'fits': copy_bytes + native_bytes <= free,
            'precopyVerified': reuse_from is not None}


def estimate_cutover(destination: Path, reuse_from: Path | None = None) -> dict:
    """Validate the capture scope, seed index and capacity while both sources can still write."""
    target = destination.parent.resolve(strict=True) / destination.name
    legacy, native, paths = _capture_sources(target)
    return _estimate_capture(legacy, native, target, paths, reuse_from)


def _live_operator_thread(token: str) -> str | None:
    """Only a standalone desktop chat may keep appending while the two LingNet runtimes are held."""
    from backend.core.runtime.lingnet_service import BASE

    thread = os.environ.get('CODEYUN_LINGNET_CUTOVER_OPERATOR_THREAD')
    if not thread:
        return None
    if thread != os.environ.get('CODEX_THREAD_ID') or not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', thread):
        raise ValueError('交接操作员线程与当前 Codex 桌面聊天不符')
    with httpx.Client(base_url=BASE + '/api/lingnet/admin', timeout=12, trust_env=False,
                      headers={'Authorization': f'Bearer {token}'}) as client:
        directory = client.get('/sessions').raise_for_status().text
        outbox = client.get(f'/outbox/codex/{thread}').raise_for_status().json()
        goal = client.get(f'/chat/codex/sessions/{thread}/goal').raise_for_status().json()
    if thread in directory or outbox.get('items') != [] or goal.get('goal') is not None:
        raise ValueError('交接操作员线程属于正在迁移的灵网工作区')
    return thread


def capture_cutover(destination: Path, legacy_id: str, native_id: str, reuse_from: Path | None = None) -> dict:
    """Capture both independently sealed inputs under the same live holds."""
    from lingnet.migration_copy import stage_migration_copy
    from backend.core.runtime.lingnet2_service import MOUNT, ORIGIN
    from backend.core.runtime.lingnet_service import PORT
    from backend.core.access.auth import create_local_owner_session

    token = create_local_owner_session(username='code4101', expires_minutes=30)['access_token']
    target = destination.parent.resolve(strict=True) / destination.name
    legacy, native, runner_paths = _capture_sources(target)
    holds = {'legacy': legacy_id, 'native': native_id}
    with ExitStack() as stack:
        for scope in holds:
            stack.enter_context(FileLock(str(hold_marker(scope)) + '.lock', timeout=5))
        instances = {scope: hold_status(scope, token)['instance'] for scope in holds}

        def check_holds():
            for scope, hold_id in holds.items():
                require_same_drained_runtime(scope, hold_id, instances[scope], token)

        check_holds()
        if not _estimate_capture(legacy, native, target, runner_paths, reuse_from)['fits']:
            raise RuntimeError('迁移快照预计占用超过可用空间')
        target.mkdir(mode=0o700)
        original = target / 'legacy'
        operator = _live_operator_thread(token)
        copied = stage_migration_copy(legacy, original, mode='stopped-copy', reuse_from=reuse_from,
                                      source_hold=(PORT, legacy_id),
                                      **({'operator_thread': operator} if operator else {}), **runner_paths)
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


def _runtime_settings() -> dict[str, str]:
    runtime = _read_object(get_settings().data_dir / 'lingnet2' / 'runtime.json', 1024 * 1024)
    if any(not key.startswith('LINGNET2_') or not isinstance(value, str) for key, value in runtime.items()):
        raise ValueError('灵网二代运行配置无效')
    return runtime


def _stage_supplier_profiles(directory: Path, runtime: dict, legacy_env: dict) -> tuple[dict, dict]:
    from lingnet import Lingnet
    from lingnet.model_identity import canonical_model
    from backend.core.runtime.lingnet2_supplier_feed import shared_legacy_suppliers, verify_legacy_supplier_pairs
    from backend.plugins.modules.lingnet import CodeYunHost

    evidence = _recovery('audit-legacy-combinations', env=legacy_env)
    lingnet = Lingnet(CodeYunHost())
    resources, error = lingnet.node.combos.resources()
    if error:
        raise RuntimeError('无法读取一代实际供应配置')
    capabilities = {ai: {canonical_model(row['id']): row['efforts'] for row in chat.models()
                        if row.get('efforts_known', True) and isinstance(row.get('efforts'), list)}
                    for ai, chat in lingnet.chats.items()}
    profile = supplier_profiles(evidence, runtime, resources, capabilities)
    additions, mapping = supplier_profile_settings(profile, runtime, directory, create=True)
    pairs = verify_legacy_supplier_pairs(additions, lingnet.node.combos.runtime_channel)
    _publish(directory / SUPPLIER_PROFILES, json.dumps(profile, ensure_ascii=False).encode('utf-8'))
    mapped = directory / 'supplier-mapping.json'
    _publish(mapped, json.dumps(mapping, ensure_ascii=False).encode('utf-8'))
    combinations = directory / 'combinations.json'
    candidate_env = {**legacy_env, **additions}
    staged = _recovery('stage-legacy-combinations', mapped, combinations, env=candidate_env)
    expected = {ai: {'model': policy['model'],
                     'routes': {model: [mapping[ai][resource] for resource in ids] for model, ids in policy['routes'].items()}}
                for ai, policy in evidence['source'].items()}
    actual = _read_object(combinations, 4 * 1024**2)['payload']['policies']
    if (staged.get('sourceDigest') != profile['sourceDigest'] or actual != expected or
            any(staged.get(field) != evidence.get(field) for field in ('sharedCombosHarnesses', 'blockedModels',
                                                                       'emptyHarnesses', 'unsupportedHarnesses'))):
        raise RuntimeError('一代搭配在绑定运行器期间发生变化')
    managed = {'LINGNET2_MANAGED_SUPPLIERS': '1', 'LINGNET2_MANAGED_SUPPLIER_HOME': str(directory / 'supplier-home')} if pairs else {}
    with shared_legacy_suppliers({**runtime, **additions, **managed}, lingnet.node.combos.runtime_channel,
                                 lingnet.node.combos.runtime_combination_policies) as feed:
        loaded = _recovery('verify-legacy-combinations', combinations, '--runtime', env={**candidate_env, **managed, **feed})
    if loaded != staged:
        raise RuntimeError('二代运行器未能加载已核对的供应顺序')
    return additions, {**staged, 'profileCount': sum(len(rows) for rows in mapping.values()), 'supplierModelPairs': pairs}


def verify_cutover_suppliers() -> dict:
    """Rehearse the managed supplier binding against the active origin without changing either runtime."""
    from backend.core.access.auth import create_local_owner_session
    from backend.core.runtime.lingnet_service import BASE, runtime_health
    from backend.core.temp_paths import codeyun_temp_root

    if not runtime_health():
        raise RuntimeError('无法核验一代生产服务身份')
    runtime = _runtime_settings()
    env = {**os.environ, **runtime, 'LINGNET2_LEGACY_URL': BASE,
           'LINGNET2_LEGACY_TOKEN': create_local_owner_session(username='code4101', expires_minutes=5)['access_token']}
    with TemporaryDirectory(dir=codeyun_temp_root('lingnet2'), prefix='shared-supplier-proof-') as temporary:
        _, report = _stage_supplier_profiles(Path(temporary).resolve(), runtime, env)
        return report


def prepare_cutover(capture: Path, destination: Path, legacy_python: Path, mirror: str, mapping: Path, *,
                    supplier_mapping: Path | None = None, combinations: Path | None = None,
                    checkpoints: Path | None = None, reuse_suppliers: bool = False,
                    include_node: bool = False) -> dict:
    """Build and verify a production candidate while the exact captured sources remain held."""
    from lingnet.migration_copy import read_migration_copy
    from backend.core.access.auth import create_local_owner_session
    from backend.core.runtime.lingnet2_service import PRODUCTION_BINDING
    from backend.core.runtime.lingnet_service import BASE as legacy_origin
    from backend.plugins.modules.lingnet import CodeYunHost

    address = urlsplit(mirror)
    if (address.scheme != 'http' or not address.port or address.netloc != f'127.0.0.1:{address.port}' or
            address.path or address.query or address.fragment or mirror != f'http://{address.netloc}'):
        raise ValueError('一代停写镜像须使用带端口的回环 HTTP 源站')
    if bool(supplier_mapping) != bool(combinations):
        raise ValueError('供应映射和组合候选须同时提供')
    if reuse_suppliers and supplier_mapping:
        raise ValueError('直接复用原供应与手动供应映射只能选一项')
    if reuse_suppliers:
        require_cutover_gateway()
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
    runtime = _runtime_settings()
    if include_node and any(runtime.get(key) for key in ('LINGNET2_NODE_ID', 'LINGNET2_NODE_TOKEN')):
        raise ValueError('原二代已有节点配置，需先核对两代的通讯录和收件记录')
    python = legacy_python.resolve(strict=True)
    combination_bytes = _read_bounded(combinations.resolve(strict=True), 4 * 1024**2) if combinations else None
    supplier_bytes = _read_bounded(supplier_mapping.resolve(strict=True), 256 * 1024) if supplier_mapping else None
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
        web_digest = _stage_web_bundle(target / 'web')
        check_holds()
        batch, acl, native = target / 'batch', target / 'acl', target / 'workspace'
        staged_combinations = target / 'combinations.json'
        mapped_suppliers = target / 'supplier-mapping.json'
        suppliers = []
        profile_bytes = None
        if reuse_suppliers:
            additions, _ = _stage_supplier_profiles(target, runtime, {**env, 'LINGNET2_LEGACY_URL': legacy_origin})
            env.update(additions)
            combination_bytes = _read_bounded(staged_combinations, 4 * 1024**2)
            supplier_bytes = _read_bounded(mapped_suppliers, 256 * 1024)
            profile_bytes = _read_bounded(target / SUPPLIER_PROFILES, SUPPLIER_LIMIT)
            check_holds()
        elif combination_bytes is not None and supplier_bytes is not None:
            staged_combinations.write_bytes(combination_bytes)
            mapped_suppliers.write_bytes(supplier_bytes)
        if combination_bytes is not None:
            suppliers = ['--supplier-mapping', mapped_suppliers, '--combinations', staged_combinations,
                         '--combination-source', legacy_origin]
            env['LINGNET2_COMBINATION_FILE'] = str(staged_combinations)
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
        peer_history_args = ['--peer-history-origin', legacy_origin] if include_node else []
        native_stage = recovery('stage-legacy-hosted-takeover', acl, native, '--source-stopped', '--same-host-native-backup', native_backup,
                                '--goal-source', batch, python, legacy_copy, *checkpoint_args, *peer_history_args)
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
        _verified_terminal_outbox(verified, expected['legacyCopyId'])
        if suppliers:
            with TemporaryDirectory(dir=target, prefix='combination-check-') as temporary:
                checked = Path(temporary) / 'combinations.json'
                _recovery('stage-legacy-combinations', mapped_suppliers, checked, env={**env, 'LINGNET2_LEGACY_URL': legacy_origin})
                if (_read_bounded(staged_combinations, 4 * 1024**2) != combination_bytes or
                        _read_bounded(checked, 4 * 1024**2) != combination_bytes or
                        _read_bounded(mapped_suppliers, 256 * 1024) != supplier_bytes):
                    raise RuntimeError('旧版有效组合路由或映射在停写验封期间变化')
        with manifest.open('rb') as file:
            if file.read(len(candidate_manifest) + 1) != candidate_manifest:
                raise RuntimeError('原生接管清单在验封期间变化')
        result = {'format': 'codeyun-lingnet-cutover-prepared-v1', 'holds': holds, 'instances': instances,
                  'legacyCopyId': expected['legacyCopyId'], 'nativeBackupSha256': expected['nativeBackupSha256'],
                  'candidateManifestSha256': sha256(candidate_manifest).hexdigest(), 'verification': verified,
                  'webSha256': web_digest}
        if include_node:
            source_node = copied.get('node_id')
            if not source_node or verified.get('sourceNode') != source_node:
                raise RuntimeError('一代接管清单中的节点身份不一致')
            history = verified.get('peerHistory')
            if (not isinstance(history, dict) or history != native_stage.get('peerHistory') or
                    history.get('nodeId') != source_node or not _digest(history.get('sourceSha256'), 64)):
                raise RuntimeError('原生接管工作区缺少已复核的节点聊天记录')
            result['nodeHandoff'] = stage_node_handoff(target, legacy_origin, token, source_node,
                                                        recovery=recovery, check_holds=check_holds)

            def recover_node_archive(*args):
                report = _recovery(*args, env={**env, 'LINGNET2_LEGACY_URL': legacy_origin})
                check_holds()
                return report

            result['nodeTaskArchive'] = stage_node_task_archive(target, source_node, recovery=recover_node_archive)
            node_launch_settings(target, result, verify_roster=True)
        if _web_bundle_digest(target / 'web') != web_digest:
            raise RuntimeError('交接前端资源在数据验封期间变化')
        if combination_bytes is not None:
            result['combinationSha256'] = sha256(combination_bytes).hexdigest()
        if profile_bytes is not None:
            if _read_bounded(target / SUPPLIER_PROFILES, SUPPLIER_LIMIT) != profile_bytes:
                raise RuntimeError('供应候选在历史线程验封期间变化')
            result['supplierProfilesSha256'] = sha256(profile_bytes).hexdigest()
        check_holds()
        _publish(target / 'prepared.json', json.dumps(result).encode('utf-8'))
        return result
