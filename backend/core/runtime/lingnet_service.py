"""CodeYun 只代理 HTTP；运行服务拥有 harness、审批、队列和事件，生命周期独立于宿主。"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from starlette.background import BackgroundTask
from starlette.requests import ClientDisconnect
from starlette.responses import Response, StreamingResponse

from backend.core.settings import ROOT_DIR, get_settings

PORT = 8792
BASE = f'http://127.0.0.1:{PORT}'
_lock = threading.Lock()
_HOP = {'host', 'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
        'te', 'trailer', 'transfer-encoding', 'upgrade', 'content-length'}


def runtime_identity() -> str:
    """校验端口属于同一数据目录，不能把 CodeHub 或别的实例当成本机核心。"""
    return hashlib.sha256(os.path.normcase(str(get_settings().data_dir.resolve())).encode()).hexdigest()


def runtime_health(*, require_identity: bool = False) -> dict | None:
    """Read health; startup rejects an occupied port with a foreign identity.

    Observation callers retain None for unavailable/foreign services. Startup
    must distinguish connection refusal from an existing but incompatible
    service, otherwise different data-directory locks can spawn rival daemons.
    """
    try:
        # Windows can take two seconds to report a refused loopback connection.
        # Admission must wait long enough to distinguish refusal from a timeout.
        timeout = httpx.Timeout(5, connect=3) if require_identity else httpx.Timeout(1)
        with httpx.Client(trust_env=False, timeout=timeout) as client:
            response = client.get(BASE + '/_runtime/health')
            response.raise_for_status()
            data = response.json()
        if isinstance(data, dict) and data.get('identity') == runtime_identity():
            return data
        if require_identity:
            raise RuntimeError(f'灵网端口 {PORT} 已由身份不同的实例占用，拒绝启动竞争进程')
        return None
    except httpx.ConnectError:
        return None
    except (httpx.HTTPError, ValueError) as exc:
        if require_identity:
            raise RuntimeError(f'灵网端口 {PORT} 健康接口不可确认，拒绝启动竞争进程') from exc
        return None


def ensure_runtime() -> dict:
    """复用独立进程；并发启动由运行服务的跨进程锁兜底，绝不回退到嵌入模式。"""
    # TestClient can reach this through an ordinary proxy GET. A test must
    # inject its runtime, never connect to or spawn the fixed production port.
    if os.environ.get('PYTEST_CURRENT_TEST') or get_settings().is_test:
        raise RuntimeError('测试必须注入隔离的灵网运行服务，禁止连接或启动本机生产实例')
    from backend.core.services.launcher import background_popen_kwargs
    with _lock:
        health = runtime_health(require_identity=True)
        if health:
            return health
        log = get_settings().data_dir / 'logs' / 'lingnet-runtime.log'
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open('ab') as output:
            options = background_popen_kwargs(independent=True)
            if os.name == 'nt':
                options['creationflags'] |= subprocess.CREATE_NO_WINDOW
            proc = subprocess.Popen([sys.executable, '-m', 'backend.services.lingnet_daemon'],
                cwd=ROOT_DIR, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, **options)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            health = runtime_health(require_identity=True)
            if health:
                return health
            if proc.poll() is not None:
                # 另一个启动者可能已抢到单例锁，继续等它的健康检查。
                time.sleep(.25)
            else:
                time.sleep(.25)
        raise RuntimeError(f'灵网运行服务未就绪，请查看 {log}')


async def proxy_request(request: Request, path: str = ''):
    """断开 SSE 只关闭观察者，不取消运行，也不重放 POST。事件游标沿用原 API。"""
    from backend.core.runtime.lingnet2_service import MOUNT, native_peer_origin, transition_share_read

    # Match the effective path httpx will send, including its dot-segment normalization.
    effective_path = httpx.URL(BASE + request.url.path).path
    native = await asyncio.to_thread(native_peer_origin, request.method, effective_path)
    share_read = native and transition_share_read(request.method, effective_path)
    if native:
        if not share_read:
            return await forward_lingnet_request(request, native, mount=MOUNT)
        response = await forward_lingnet_request(request, native, mount=MOUNT, without_body=True)
        # Only the authenticated native owner can delegate the exact legacy reads, until an administrator chooses roots.
        if response.status_code != 409 or response.headers.get('X-LingNet-File-Share-Owner') != 'legacy':
            return response
        if response.background:
            await response.background()
    try:
        await asyncio.to_thread(ensure_runtime)
    except (RuntimeError, OSError) as exc:
        raise HTTPException(503, detail='灵网运行服务暂时不可用，请稍后重连') from exc
    return await forward_lingnet_request(request, BASE)


async def forward_lingnet_request(request: Request, base: str, *, mount: str = '', without_body: bool = False):
    """Forward the original method, mount path and stream to a fixed local runtime."""
    client = httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(None, connect=5))
    url = base + mount + request.url.path + ('?' + request.url.query if request.url.query else '')
    headers = {k: v for k, v in request.headers.items() if k.lower() not in _HOP}
    try:
        upstream = await client.send(client.build_request(request.method, url, headers=headers,
                                    content=None if without_body else request.stream()), stream=True)
    except ClientDisconnect:
        await client.aclose()
        return Response(status_code=499)
    except asyncio.CancelledError:
        await client.aclose()
        raise
    except httpx.HTTPError as exc:
        await client.aclose()
        raise HTTPException(503, detail='灵网连接暂时断开，请重新连接原运行') from exc

    async def close():
        await upstream.aclose()
        await client.aclose()
    response = StreamingResponse(upstream.aiter_raw(), status_code=upstream.status_code,
                                 background=BackgroundTask(close))
    response.raw_headers = [(key.lower(), value) for key, value in upstream.headers.raw
                            if key.decode('ascii').lower() not in _HOP]
    return response


def register_runtime_proxy(app: FastAPI) -> None:
    """宿主不创建 Node，也不 reconcile/stop 运行核心；迁移只在旧宿主退出后进行。"""
    from backend.core.runtime.lingnet2_service import PEER_PREFIXES

    async def start_runtime():
        try:
            await asyncio.to_thread(ensure_runtime)
        except (RuntimeError, OSError):
            logging.getLogger(__name__).exception('灵网运行核心启动失败；请求到达时重新检查')
    app.add_event_handler('startup', start_runtime)
    for prefix in PEER_PREFIXES:
        app.add_api_route(prefix + '/{path:path}', proxy_request,
            methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'HEAD'], include_in_schema=False)
