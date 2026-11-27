"""Local cutover controls. A hold survives service restarts and is released by its owner."""
from __future__ import annotations

import json
import os
import re
import shutil
from contextlib import ExitStack
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

import httpx
from filelock import FileLock

from backend.core.settings import get_settings


def hold_marker(target: str, data: Path | None = None) -> Path:
    if target not in ('legacy', 'native'):
        raise ValueError('未知灵网工作区')
    return (data if data is not None else get_settings().data_dir) / f'lingnet-cutover-{target}.hold'


def hold_status(target: str, token: str | None = None) -> dict:
    if target == 'legacy':
        from backend.core.runtime.lingnet_service import BASE, runtime_health
        if not runtime_health():
            raise RuntimeError('不能确认当前一代进程属于本机工作区')
        url = BASE + '/_runtime/migration-hold'
        headers = {}
    elif target == 'native':
        from backend.core.runtime.lingnet2_service import MOUNT, ORIGIN
        if token is None:
            from backend.core.access.auth import create_local_owner_session
            token = create_local_owner_session(username='code4101', expires_minutes=5)['access_token']
        url = ORIGIN + MOUNT + '/api/runtime/migration-hold'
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
        with NamedTemporaryFile(dir=path.parent, prefix=path.name + '.', delete=False) as temporary:
            staging = Path(temporary.name)
            temporary.write(hold_id.encode('ascii'))
        try:
            os.replace(staging, path)
        finally:
            staging.unlink(missing_ok=True)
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
        if not path.is_file() or path.read_text(encoding='ascii').strip() != hold_id:
            raise RuntimeError(f'{target} 停派编号已变更或不存在')
        path.unlink()


def require_same_drained_runtime(target: str, hold_id: str, instance: str, token: str | None = None) -> None:
    """Call around a snapshot to reject resumed writes or a different process."""
    status = hold_status(target, token)
    if status['state'] != 'held' or status.get('holdId') != hold_id or status['instance'] != instance:
        raise RuntimeError(f'{target} 仍在运行，或停派编号、运行实例已变化')


def capture_cutover(destination: Path, legacy_id: str, native_id: str, reuse_from: Path | None = None) -> dict:
    """Capture both independently sealed inputs under the same live holds."""
    from lingnet.migration_copy import stage_migration_copy
    from backend.core.runtime.lingnet2_service import MOUNT, ORIGIN
    from backend.core.runtime.lingnet_service import PORT
    from backend.core.services.launcher import node_script_command, run_quiet
    from backend.core.settings import ROOT_DIR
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
    repository = Path(ROOT_DIR).parent / 'lingnet2'

    def recovery(*args, hold_token: str | None = None):
        command = node_script_command(repository / 'server' / 'recovery-cli.ts')
        env = {**os.environ, 'LINGNET2_RUNTIME_HOLD_TOKEN': hold_token} if hold_token is not None else None
        result = run_quiet([*command, *map(str, args)], cwd=repository, check=True, env=env,
                           capture_output=True, text=True, encoding='utf-8')
        return json.loads(result.stdout)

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
        saved = recovery('backup', 'native', native, target / 'native',
                         '--runtime-hold-url', ORIGIN + MOUNT + '/api/runtime/migration-hold',
                         '--runtime-hold-id', native_id, hold_token=token)
        verified = recovery('verify', target / 'native')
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
