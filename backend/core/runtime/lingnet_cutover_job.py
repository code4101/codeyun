"""Run the cutover outside the chat workers that the original services must drain."""
from __future__ import annotations

import json
from hashlib import sha256
from math import isfinite
import os
import re
import socket
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep

import httpx
from filelock import FileLock, Timeout

from backend.core.runtime import lingnet_cutover as cutover
from backend.core.runtime.lingnet2_service import CANDIDATE_ORIGIN, MOUNT, PRODUCTION_BINDING, release_mode
from backend.core.runtime.resource_leases import LEASE_SECONDS, LeaseError, ResourceLease, ResourceLeaseStore
from backend.core.services.launcher import popen_service, run_quiet_tree_safe
from backend.core.settings import ROOT_DIR, get_settings

_TRANSIENT_PROBE_STATUS = (502, 503, 504)
_PUBLIC_PROBE_TIMEOUT = 60


def _command(script: str, *args) -> list[str]:
    return [sys.executable, '-X', 'utf8', str(Path(ROOT_DIR) / 'scripts' / 'runtime' / script), *map(str, args)]


def _job_status(directory: Path, phase: str, **result) -> dict:
    report = {'phase': phase, **({'pid': os.getpid()} if phase != 'starting' else {}), **result}
    cutover._publish(directory / 'status.json', json.dumps(report, ensure_ascii=False).encode('utf-8'))
    return report


def start_cutover_job(directory: Path, *, publish: bool, reuse_from: Path | None,
                      drain_timeout: float, work_timeout: float, mirror_port: int, idle_timeout: float = 3600) -> dict:
    directory = directory.parent.resolve(strict=True) / directory.name
    if not (all(isfinite(value) and value > 0 for value in (idle_timeout, drain_timeout, work_timeout))
            and 1 <= mirror_port <= 65535):
        raise ValueError('交接等待时限或镜像端口无效')
    if reuse_from is not None:
        reuse_from = reuse_from.resolve(strict=True)
    cutover._capture_sources(directory)
    directory.mkdir(mode=0o700)
    _job_status(directory, 'starting')
    args = ['run-job', directory, '--idle-timeout', idle_timeout, '--drain-timeout', drain_timeout,
            '--work-timeout', work_timeout, '--mirror-port', mirror_port]
    if publish:
        args.append('--publish')
    if reuse_from is not None:
        args.extend(['--reuse-from', reuse_from])
    try:
        with (directory / 'job.log').open('ab') as output:
            child = popen_service(_command('lingnet_cutover.py', *args), cwd=ROOT_DIR, stdout=output, stderr=output)
    except OSError:
        _job_status(directory, 'failed', error='无法启动独立交接进程')
        raise
    return {'launcherPid': child.pid, 'status': str(directory / 'status.json')}


def _wait_until(label, timeout, check, *, child: subprocess.Popen | None = None):
    deadline = monotonic() + timeout
    while True:
        if child is not None and child.poll() is not None:
            raise RuntimeError(f'{label}进程已退出')
        try:
            value = check()
        except httpx.TransportError:
            value = None
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in _TRANSIENT_PROBE_STATUS:
                raise
            value = None
        if value:
            return value
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError(f'{label}等待超时')
        sleep(min(1, remaining))


def _stop(child: subprocess.Popen) -> None:
    if child.poll() is None:
        from pyxllib.prog import process_runtime

        process_runtime.terminate_process_tree(child.pid, timeout=5)
        child.wait(timeout=5)


def _owner_token() -> str:
    from backend.core.access.auth import create_local_owner_session

    return create_local_owner_session(username='code4101', expires_minutes=5)['access_token']


def _require_public_login(client: httpx.Client, path: str, error: str) -> None:
    response = client.get(path)
    if response.status_code in _TRANSIENT_PROBE_STATUS:
        response.raise_for_status()
    if response.status_code != 401:
        raise RuntimeError(error)


def _public_status(revision: str, expected: dict, state: str, web: dict[str, str] | None = None) -> bool:
    with httpx.Client(base_url=PRODUCTION_BINDING['origin'], timeout=15, trust_env=False) as client:
        release = client.get('/api/lingnet-host/release').raise_for_status().json()
        endpoint = MOUNT + '/api/runtime/migration-hold'
        catalog = MOUNT + '/api/overview'
        if release.get('mode') != 'primary' or release.get('revision') != revision:
            raise RuntimeError('公网入口尚未指向已验封的候选')
        for path in (endpoint, catalog):
            _require_public_login(client, path, '公网工作区未按宿主身份限制访问')
        headers = {'Authorization': f'Bearer {_owner_token()}'}
        actual = client.get(endpoint, headers=headers).raise_for_status().json()
        if actual.get('state') != state or any(actual.get(key) != expected.get(key) for key in ('workspace', 'instance')):
            raise RuntimeError('公网入口的工作区或停派状态与候选不一致')
        view = client.get(catalog, headers=headers).raise_for_status().json()
        archive = client.get(MOUNT + '/api/archive', headers=headers).raise_for_status().json()
        if (view.get('mode') != 'native' or view.get('legacyHostedTakeover') is not True or
                not isinstance(view.get('sessions'), list) or not isinstance(archive.get('sessions'), list)):
            raise RuntimeError('公网目录或归档未返回候选工作区数据')
        for name, expected_hash in (web or {}).items():
            path = MOUNT + '/' + ('' if name == 'index.html' else name)
            actual_hash = sha256()
            size = 0
            with client.stream('GET', path) as response:
                response.raise_for_status()
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > 16 * 1024**2:
                        raise RuntimeError(f'公网候选前端资源超出容量：{name}')
                    actual_hash.update(chunk)
            if actual_hash.hexdigest() != expected_hash:
                raise RuntimeError(f'公网前端资源与验封候选不一致：{name}')
    return True


def _verify_public_session_history(references: list[str], headers: dict[str, str]) -> list[dict]:
    timeout = httpx.Timeout(25, connect=5)
    with (httpx.Client(base_url=CANDIDATE_ORIGIN, timeout=timeout, trust_env=False) as local,
          httpx.Client(base_url=PRODUCTION_BINDING['origin'], timeout=timeout, trust_env=False) as public):
        results = []
        for reference in references:
            path = f'{MOUNT}/api/sessions/{reference}'
            for protected in (path, f'{path}/history'):
                _require_public_login(public, protected, f'公网会话未按宿主身份限制访问：{reference}')
            ai, session_id = reference.split('/')
            latest = []
            for client in (local, public):
                view = client.get(path, headers=headers).raise_for_status().json()
                session = view.get('session', {})
                if session.get('id') != session_id or session.get('ai') != ai:
                    raise RuntimeError(f'原会话地址没有读回同一会话：{reference}')
                latest.append((view.get('messages'), view.get('nextBefore')))
            if latest[0] != latest[1] or not isinstance(latest[0][0], list):
                raise RuntimeError(f'公网会话正文与候选不一致：{reference}')
            initial, before = latest[0]
            pages, messages = 1, len(initial)
            if before is not None:
                if type(before) is not int or before < 0:
                    raise RuntimeError(f'公网会话历史游标无效：{reference}')
                params = {'before': before}
                history = local.get(f'{path}/history', headers=headers, params=params).raise_for_status().json()
                actual = public.get(f'{path}/history', headers=headers, params=params).raise_for_status().json()
                if not isinstance(history.get('messages'), list) or history != actual:
                    raise RuntimeError(f'公网会话历史与候选不一致：{reference}')
                pages = 2
                messages += len(history['messages'])
            results.append({'session': reference, 'pages': pages, 'messages': messages})
        return results


def _session_references(values: object) -> list[str]:
    if not isinstance(values, list) or not values or any(
        not isinstance(ref, str) or not re.fullmatch(r'(codex|claude-code|dsh)/[a-zA-Z0-9][a-zA-Z0-9._-]{0,159}', ref)
        for ref in values
    ):
        raise ValueError('会话地址须使用 运行器/原会话编号')
    return list(dict.fromkeys(values))


def verify_published_entry(references: list[str]) -> dict:
    """Verify old deep links and private history through the selected public mount."""
    references = _session_references(references)
    data = get_settings().data_dir
    selection = cutover.read_takeover_selection(data)
    if not selection or selection['state'] != 'live':
        raise RuntimeError('尚未选择已开放写入的生产候选')
    token = _owner_token()
    standby = cutover.hold_status('candidate', token)
    if standby.get('state') != 'open' or standby.get('workspace') != selection['workspace']:
        raise RuntimeError('本机候选与生产选择不一致')
    revision = selection['preparedSha256'][:16]
    prepared_directory = Path(selection['prepared'])
    web_directory = cutover.candidate_web_directory(prepared_directory, selection)
    web = cutover._web_bundle_hashes(web_directory) if web_directory is not None else None
    _public_status(revision, standby, 'open', web)
    checked = _verify_public_session_history(references, {'Authorization': f'Bearer {token}'})
    if (cutover.read_takeover_selection(data) != selection or
            cutover.candidate_web_directory(prepared_directory, selection) != web_directory):
        raise RuntimeError('验证期间生产选择发生变化')
    return {'verified': True, 'revision': revision, 'sessions': checked}


def run_cutover_job(directory: Path, *, publish: bool, reuse_from: Path | None,
                    drain_timeout: float, work_timeout: float, mirror_port: int, idle_timeout: float = 3600) -> dict:
    """Own both holds until a supported cutover or a return to the original writers."""
    data = get_settings().data_dir
    with FileLock(str(directory / 'worker.lock'), timeout=0):
        if cutover._read_object(directory / 'status.json', 32 * 1024).get('phase') != 'starting':
            raise RuntimeError('交接任务目录已被使用')
        guard = FileLock(str(data / 'lingnet-cutover-job.lock'), timeout=0)
        try:
            with guard.acquire():
                return _run_job(directory, publish, reuse_from, idle_timeout, drain_timeout, work_timeout, mirror_port)
        except Timeout as exc:
            if exc.lock_file != guard.lock_file:
                raise
            _job_status(directory, 'failed', error='已有其他交接进程运行')
            raise RuntimeError('已有其他交接进程运行') from exc


def _run_job(directory: Path, publish: bool, reuse_from: Path | None, idle_timeout: float, drain_timeout: float,
             work_timeout: float, mirror_port: int) -> dict:
    data = get_settings().data_dir
    phase = 'preflight'
    owned = {}
    original = {}
    candidate_id = None
    candidate = mirror = None
    error = None
    outcome = 'failed'
    prepared = directory / 'prepared'
    observed_work = {}
    entry_sessions = []
    dispatch_lease = None
    dispatch_generation = None
    legacy_queue_drain = False
    poll_token = None
    poll_token_until = 0.0

    def source_status(name):
        nonlocal poll_token, poll_token_until
        if name == 'native' and monotonic() >= poll_token_until:
            poll_token = _owner_token()
            poll_token_until = monotonic() + 240
        return cutover.hold_status(name, poll_token if name == 'native' else None)

    def observe(statuses):
        nonlocal observed_work
        current = {}
        for name, status in statuses.items():
            writes, work = status.get('writes'), status.get('work')
            if (type(writes) is not int or writes < 0 or not isinstance(work, dict)
                    or not all(isinstance(value, int) and value >= 0 for value in work.values())):
                raise RuntimeError(f'{name} 交接工作计数无效')
            current[name] = {'writes': writes, 'work': work}
        if current != observed_work:
            observed_work = current
            _job_status(directory, phase, holds=owned, sourceWork=observed_work)
        return all(row['writes'] == 0 and not any(row['work'].values()) for row in current.values())

    try:
        _job_status(directory, phase)
        if release_mode() != 'primary' or cutover.read_takeover_selection(data):
            raise RuntimeError('原入口须处于二代主入口模式且没有其他接管候选')
        if publish:
            _wait_until('CodeYun 宿主候选路由', 20, cutover.require_cutover_gateway)
        for name in ('legacy', 'native'):
            status = _wait_until(f'{name} 运行状态', 20, lambda: source_status(name))
            if status['state'] != 'open':
                raise RuntimeError(f'{name} 已有交接停派')
            if name == 'legacy' and 'dispatchPause' in status:
                pause = status['dispatchPause']
                if not isinstance(pause, dict) or type(pause.get('generation')) is not int or pause.get('active') is not False:
                    raise RuntimeError('一代已有发件箱交接停派，或未能核对其状态')
                legacy_queue_drain = True
            original[name] = status['instance']
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', mirror_port))
        estimate = cutover.estimate_cutover(directory / 'capture', reuse_from)
        _job_status(directory, phase, estimate=estimate)
        if not estimate['fits']:
            raise RuntimeError('迁移快照预计占用超过可用空间')

        idle_deadline = monotonic() + idle_timeout

        def idle():
            statuses = {name: source_status(name) for name in original}
            if any(status['state'] != 'open' or status['instance'] != original[name]
                   for name, status in statuses.items()):
                raise RuntimeError('等待空闲期间原运行实例或停派状态已变化')
            if dispatch_lease and statuses['legacy'].get('dispatchPause') != {'active': True, 'generation': dispatch_generation}:
                try:
                    dispatch_lease.check()
                except LeaseError as exc:
                    if str(exc) == 'lease_expired':
                        raise TimeoutError('发件箱交接停派已到期') from exc
                    raise
                raise RuntimeError('一代发件箱未确认本次交接停派')
            return observe(statuses)

        if legacy_queue_drain:
            store = ResourceLeaseStore(data / 'runtime' / 'resource-leases')
            scope = cutover.LEGACY_DISPATCH_RESOURCE
            grant = store.acquire(scope, f'lingnet-cutover:{directory.name}', ttl_seconds=min(LEASE_SECONDS, max(1, int(idle_timeout))))
            dispatch_lease = ResourceLease(store, scope, grant['token'])
            dispatch_generation = grant['generation']
            phase = 'queue-drain'
            _job_status(directory, phase)
            try:
                _wait_until('一代发件箱交接停派', min(idle_timeout, grant['remaining_seconds']), idle)
            except TimeoutError:
                # Once the short pause expires, normal dispatch recovers while the job waits for a natural gap.
                store.release(scope, dispatch_lease.token)
                dispatch_lease = None
        if dispatch_lease is None:
            phase = 'waiting-idle'
            _job_status(directory, phase)
            _wait_until('原运行实例空闲', max(0, idle_deadline - monotonic()), idle)
        if publish:
            cutover.require_cutover_gateway()
        cutover.prepare_cutover_accounts(directory / 'accounts')

        phase = 'draining'
        if dispatch_lease:
            dispatch_lease.check()
        for name in original:
            owned[name] = cutover.request_hold(name)
            _job_status(directory, phase, holds=owned)
        if dispatch_lease:
            dispatch_lease.store.release(dispatch_lease.resource, dispatch_lease.token)
            dispatch_lease = None

        def drained():
            statuses = {name: source_status(name) for name in owned}
            for name, hold in owned.items():
                actual = statuses[name]
                if (actual['instance'] != original[name] or actual.get('holdId') != hold or
                        actual['state'] not in ('draining', 'held')):
                    raise RuntimeError(f'{name} 停派编号或运行实例已变化')
            quiet = observe(statuses)
            return quiet and all(status['state'] == 'held' for status in statuses.values())

        _wait_until('原运行实例停派', drain_timeout, drained)
        phase = 'capturing'
        _job_status(directory, phase, holds=owned)
        capture = directory / 'capture'
        args = ['capture', capture, '--legacy-hold-id', owned['legacy'], '--native-hold-id', owned['native']]
        if reuse_from is not None:
            args.extend(['--reuse-from', reuse_from])
        captured = run_quiet_tree_safe(_command('lingnet_cutover.py', *args), cwd=ROOT_DIR, timeout=work_timeout,
                                       check=True, stdout=subprocess.PIPE, encoding='utf-8')
        copy_id = json.loads(captured.stdout)['legacyCopyId']
        command, env = cutover.cutover_mirror_command(capture, directory / 'accounts' / 'accounts.json', mirror_port)
        with (directory / 'mirror.log').open('ab') as output:
            mirror = popen_service(command, env=env, cwd=ROOT_DIR, stdout=output, stderr=output)
        origin = f'http://127.0.0.1:{mirror_port}'
        mirror_headers = {'Authorization': f'Bearer {_owner_token()}'}

        def mirror_ready():
            with httpx.Client(timeout=5, trust_env=False) as client:
                marker = client.get(origin + '/api/lingnet/admin/migration-mirror',
                                    headers=mirror_headers).raise_for_status().json()
            if marker.get('copy_id') != copy_id or marker.get('dispatch') is not False:
                raise RuntimeError('停写镜像与本次捕获不符')
            return True

        _wait_until('停写镜像', 60, mirror_ready, child=mirror)
        phase = 'sealing'
        _job_status(directory, phase, holds=owned)
        sealed = run_quiet_tree_safe(
            _command('lingnet_cutover.py', 'prepare', capture, prepared, '--legacy-python', sys.executable,
                     '--mirror', origin, '--mapping', directory / 'accounts' / 'mapping.json', '--reuse-suppliers'),
            cwd=ROOT_DIR, timeout=work_timeout, check=True, stdout=subprocess.PIPE, encoding='utf-8',
        )
        if publish:
            references = _session_references(json.loads(sealed.stdout)['verification'].get('entrySamples'))
            if len(references) > 6:
                raise RuntimeError('接管验封的原会话抽查超出范围')
        _stop(mirror)
        mirror = None

        phase = 'arming'
        _job_status(directory, phase, holds=owned)
        candidate_id = cutover.arm_takeover(prepared, timeout=work_timeout)['candidateHoldId']
        phase = 'standby'
        selection = cutover.read_takeover_selection(data)
        _job_status(directory, phase, holds=owned, candidateHoldId=candidate_id)
        candidate = popen_service(_command('run_lingnet2.py', '--candidate'), cwd=ROOT_DIR)

        def ready():
            status = cutover.hold_status('candidate')
            if (status['state'] != 'held' or status.get('holdId') != candidate_id or
                    status.get('workspace') != selection['workspace'] or status.get('writes') != 0):
                raise RuntimeError('候选未按本次验封停派')
            return status

        standby = _wait_until('候选启动', 120, ready, child=candidate)
        if publish:
            web = cutover._web_bundle_hashes(prepared / 'web') if (prepared / 'web').is_dir() else None
            phase = 'serving'
            cutover.change_takeover('promote', candidate_id)
            _job_status(directory, phase, holds=owned, candidateHoldId=candidate_id)
            revision = selection['preparedSha256'][:16]
            _wait_until('公网候选停派状态', _PUBLIC_PROBE_TIMEOUT,
                        lambda: _public_status(revision, standby, 'held', web), child=candidate)
            phase = 'checking-entry'
            _job_status(directory, phase, holds=owned, candidateHoldId=candidate_id)
            entry_sessions = _wait_until('公网原会话历史', _PUBLIC_PROBE_TIMEOUT,
                                         lambda: _verify_public_session_history(
                                             references, {'Authorization': f'Bearer {_owner_token()}'}),
                                         child=candidate)
            phase = 'opening'
            _job_status(directory, phase, holds=owned, candidateHoldId=candidate_id, entrySessions=entry_sessions)
            cutover.change_takeover('open', candidate_id)
            phase = 'verifying'
            _job_status(directory, phase, holds=owned, candidateHoldId=candidate_id, entrySessions=entry_sessions)
            _wait_until('公网候选开放状态', _PUBLIC_PROBE_TIMEOUT,
                        lambda: _public_status(revision, standby, 'open', web), child=candidate)
            outcome = 'published'
        else:
            outcome = 'rehearsed'
    except Exception as exc:
        error = exc
    finally:
        cleanup_errors = []
        if dispatch_lease:
            try:
                dispatch_lease.store.release(dispatch_lease.resource, dispatch_lease.token)
            except Exception as exc:
                cleanup_errors.append(str(exc))
        # The durable selection is authoritative even if opening or the final probe throws.
        try:
            selection = cutover.read_takeover_selection(data) if candidate_id else None
            live = bool(selection and selection['candidateHoldId'] == candidate_id and selection['state'] == 'live')
            if selection and not live:
                cutover.change_takeover('abort', candidate_id)
        except Exception as exc:
            cleanup_errors.append(str(exc))
            live = True
        for child in (mirror, None if live else candidate):
            if child is not None:
                try:
                    _stop(child)
                except Exception as exc:
                    cleanup_errors.append(str(exc))
        if not live:
            for name, hold in reversed(list(owned.items())):
                try:
                    cutover.release_hold(name, hold)
                except Exception as exc:
                    cleanup_errors.append(str(exc))
        if cleanup_errors:
            outcome = 'needs-review'
        elif live and error:
            outcome = 'published-unverified'
        result = _job_status(directory, outcome, lastPhase=phase, holds=owned, candidateHoldId=candidate_id,
                             sourceWork=observed_work, entrySessions=entry_sessions,
                             error=str(error)[:2000] if error else None, cleanupErrors=cleanup_errors)
    if error:
        raise error
    if cleanup_errors:
        raise RuntimeError('交接结束时未能确认停派已恢复，见 status.json')
    return result
