"""Confirm and retire a settled LingNet worker without pausing its session queue."""
from __future__ import annotations

import re
from pathlib import Path
from time import monotonic, sleep, time
from urllib.parse import urlsplit

import httpx
import psutil


def _settled_reply(snapshot: dict) -> tuple[str, str, int, int] | None:
    state, events = snapshot.get('state'), snapshot.get('events')
    if (not isinstance(state, dict) or not isinstance(events, list) or snapshot.get('pending') != []
            or state.get('settled') is not True or state.get('light') != 'green' or state.get('done') is not False
            or state.get('delivered') is not True):
        return None
    session = state.get('rollback_session_id') or state.get('session_id')
    if not isinstance(session, str) or not re.fullmatch(r'[\w-]{1,100}', session):
        return None
    result = next((event for event in reversed(events) if event.get('type') == 'result'), {})
    settled = next((event for event in reversed(events) if event.get('type') == 'settled'), {})
    started, stamp = state.get('started_at'), settled.get('ts')
    if (result.get('is_error') is not False or type(started) is not int or type(stamp) is not int
            or not 0 < started <= stamp or time() - stamp / 1000 < 60):
        return None
    for event in reversed(events):
        if event.get('type') in ('items', 'message_meta'):
            for item in reversed(event.get('items', [])):
                if item.get('kind') == 'text' and isinstance(item.get('text'), str) and item['text'].strip():
                    return session, item['text'].strip(), started, stamp
    return None


def _durable_reply(client: httpx.Client, origin: str, token: str, session: str, reply: str, started: int, settled: int) -> bool:
    endpoint = origin + f'/api/lingnet/admin/chat/codex/sessions/{session}/messages'
    cursor = None
    for _ in range(200):
        params = {'limit': 2000}
        if cursor is not None:
            params['before'] = cursor
        page = client.get(endpoint, headers={'Authorization': 'Bearer ' + token}, params=params).raise_for_status().json()
        for item in page['items']:
            stamp = item.get('ts')
            if item.get('kind') != 'text' or not isinstance(item.get('text'), str) or type(stamp) not in (int, float):
                continue
            if stamp < 10**11:
                stamp *= 1000
            if started - 10_000 <= stamp <= settled + 10_000 and item['text'].strip() == reply:
                return True
        start = page['start']
        if type(start) is not int or start <= 0 or (cursor is not None and start >= cursor):
            break
        cursor = start
    return False


def retire_settled_codex_worker(run_id: str, *, apply: bool = False) -> dict:
    """Use the existing worker control protocol for a retired reply with no native child process."""
    from backend.core.access.auth import create_local_owner_session
    from backend.core.runtime.lingnet_service import BASE, runtime_health
    from backend.plugins.modules.lingnet import CodeYunHost
    from lingnet.chat.execution import PROTOCOL, read_json

    if not re.fullmatch(r'[a-f0-9]{32}', run_id):
        raise ValueError('一代执行编号无效')
    if not runtime_health():
        raise RuntimeError('无法确认一代运行实例')
    directory = CodeYunHost().lingnet_dir().resolve(strict=True) / 'execution'
    request = directory / f'{run_id}.request.json'
    ready_file = directory / f'{run_id}.ready.json'
    if ready_file.resolve(strict=True) != ready_file:
        raise RuntimeError('一代执行登记路径异常')
    ready = read_json(ready_file)
    url = ready.get('url')
    credential = ready.get('token')
    pid = ready.get('pid')
    address = urlsplit(url) if isinstance(url, str) else None
    if (ready.get('protocol') != PROTOCOL or type(pid) is not int or not address or not address.port
            or url != f'http://127.0.0.1:{address.port}' or not isinstance(credential, str) or not credential):
        raise RuntimeError('无法核对回环执行协议及进程')
    process = psutil.Process(pid)
    worker_started = process.create_time()

    def require_no_native_child():
        args = process.cmdline()
        if (not process.is_running() or process.create_time() != worker_started or 'lingnet.chat.execution' not in args
                or Path(args[-1]).resolve(strict=True) != request or process.children(recursive=True)):
            raise RuntimeError('执行进程身份已变更，或仍有原生子进程')

    require_no_native_child()
    owner = create_local_owner_session(username='code4101', expires_minutes=5)['access_token']
    headers = {'Authorization': 'Bearer ' + credential}
    with httpx.Client(timeout=45, trust_env=False, follow_redirects=False) as client:
        snapshot = client.get(url + '/snapshot', headers=headers).raise_for_status().json()
        evidence = _settled_reply(snapshot) if snapshot.get('protocol') == PROTOCOL and snapshot.get('after') == 0 else None
        if not evidence or not _durable_reply(client, BASE, owner, *evidence):
            raise RuntimeError('无法确认该轮已结算、无审批待办且最终答复已写入原历史')
        if not apply:
            return {'verified': True, 'retired': False}
        require_no_native_child()
        cursor = len(snapshot['events'])
        recheck = client.get(url + '/snapshot', headers=headers, params={'after': cursor}).raise_for_status().json()
        if (recheck.get('protocol') != PROTOCOL or recheck.get('after') != cursor or recheck.get('events') != []
                or recheck.get('state') != snapshot['state'] or recheck.get('pending') != []):
            raise RuntimeError('执行状态在核对后发生变化')
        try:
            # The worker's control endpoint leaves the owning conversation and its queue settings alone.
            client.post(url + '/interrupt', headers=headers, json={'steered_off': False}, timeout=12).raise_for_status()
        except httpx.TransportError:
            pass  # Observe the completion record. An interrupted HTTP response must not replay the control.
    deadline = monotonic() + 20
    while monotonic() < deadline:
        record = read_json(directory / f'{run_id}.completed.json')
        state = record.get('state') or {}
        if (record.get('protocol') == PROTOCOL and state.get('done') is True and state.get('settled') is True
                and state.get('light') == 'green'):
            return {'verified': True, 'retired': True}
        sleep(.2)
    raise RuntimeError('旧执行仍未写出完成回放，已保留原记录')
