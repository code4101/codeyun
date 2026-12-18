"""CodeYun's production mount for the independent LingNet process."""
from __future__ import annotations

import asyncio
import re
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Request
from starlette.background import BackgroundTask
from starlette.requests import ClientDisconnect
from starlette.responses import Response, StreamingResponse

# The browser app lives at a host path instead of /api, so the admitted
# /api/lingnet peer operations keep their original addresses.
MOUNT = '/lingnet'
ORIGIN = 'http://127.0.0.1:8793'
PEER_PREFIXES = ('/api/lingnet', '/api/device-agent')
_PEER_ID = r'[A-Za-z0-9][A-Za-z0-9._-]{0,99}'
_TRANSFER_ID = r'[A-Za-z0-9]{8,64}'
_PEER_INGRESS = {
    'GET': re.compile(rf'(?:manifest|config|speedtest|sessions(?:/{_PEER_ID})?|turns/{_PEER_ID}|files/(?:stat|list|read))'),
    'POST': re.compile(rf'(?:messages|speedtest|transfers(?:/{_TRANSFER_ID}/complete)?|files/pack)'),
    'PUT': re.compile(rf'transfers/{_TRANSFER_ID}/chunks/[0-9]+'),
    'DELETE': re.compile(rf'transfers/{_TRANSFER_ID}'),
}
PRODUCTION_BINDING = {
    'issuer': 'codeyun',
    'verifier': 'http://127.0.0.1:8000/api/lingnet-host/production-identity',
    'origin': 'https://code4101.com',
}
_HOP = {'host', 'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
        'te', 'trailer', 'transfer-encoding', 'upgrade', 'content-length'}
_LOOPBACK_HOSTS = frozenset({'localhost', '127.0.0.1', '::1'})


def _forwarded_origin(origin: str) -> str:
    """Map loopback dev origins to the production host binding.

    LingNet enforces exact Origin equality for host login and module fetches.
    The public mount carries PRODUCTION_BINDING's origin; local development
    reaches the same mount from localhost, so normalize only loopback origins
    and leave every other origin untouched for LingNet to reject.
    """

    raw = str(origin or '').strip()
    if not raw:
        return ''
    try:
        parsed = urlsplit(raw)
        _ = parsed.port
    except ValueError:
        return ''
    if (parsed.scheme not in {'http', 'https'} or parsed.hostname not in _LOOPBACK_HOSTS
            or parsed.username or parsed.password or parsed.path not in {'', '/'}
            or parsed.query or parsed.fragment):
        return ''
    return str(PRODUCTION_BINDING['origin'])


def release_mode() -> str:
    """There is one LingNet; the mount is always the native workspace."""
    return 'primary'


def native_peer_origin(method: str, path: str) -> str | None:
    """Send admitted v1 node operations to their native owner."""
    pattern = _PEER_INGRESS.get(method)
    if not pattern or not any(path.startswith(prefix + '/') and pattern.fullmatch(path[len(prefix) + 1:])
                              for prefix in PEER_PREFIXES):
        return None
    return ORIGIN


def require_identity() -> None:
    return None


def require_release() -> None:
    return None


def status(response: Response) -> dict[str, str | bool]:
    response.headers['Cache-Control'] = 'no-store'
    return {'mode': 'primary', 'nativeNodeTransport': True}


async def forward_lingnet_request(request: Request, base: str, *, mount: str = '', without_body: bool = False):
    """Forward the original method, mount path and stream to a fixed local runtime."""
    # A managed Node replacement briefly releases its loopback listener. Retry the
    # TCP handshake for UI reads only. Once connected, each HTTP request is sent once.
    ui_read = request.method in ('GET', 'HEAD') and request.url.path.startswith(MOUNT + '/api/')
    transport = httpx.AsyncHTTPTransport(trust_env=False, retries=4) if ui_read else None
    client = httpx.AsyncClient(trust_env=False, transport=transport,
                               timeout=httpx.Timeout(None, connect=1 if ui_read else 5))
    url = base + mount + request.url.path + ('?' + request.url.query if request.url.query else '')
    headers = {k: v for k, v in request.headers.items() if k.lower() not in _HOP}
    origin_key = next((key for key in headers if key.lower() == 'origin'), None)
    if origin_key:
        normalized_origin = _forwarded_origin(headers[origin_key])
        if normalized_origin:
            headers[origin_key] = normalized_origin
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


async def proxy(request: Request):
    response = await forward_lingnet_request(request, ORIGIN)
    if response.headers.get('content-type', '').startswith('text/event-stream'):
        response.headers['X-Accel-Buffering'] = 'no'
    return response


async def peer_proxy(request: Request):
    """Authenticated v1 node operations keep their public path and owner."""
    response = await forward_lingnet_request(request, ORIGIN, mount=MOUNT)
    if response.headers.get('content-type', '').startswith('text/event-stream'):
        response.headers['X-Accel-Buffering'] = 'no'
    return response


def register(app: FastAPI) -> None:
    app.add_api_route('/api/lingnet-host/release', status, methods=['GET'], include_in_schema=False)
    for path in (MOUNT, MOUNT + '/{path:path}'):
        app.add_api_route(path, proxy, methods=['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'],
                          include_in_schema=False)
    for prefix in PEER_PREFIXES:
        app.add_api_route(prefix + '/{path:path}', peer_proxy,
                          methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'HEAD'],
                          include_in_schema=False)
