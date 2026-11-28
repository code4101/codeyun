"""CodeYun's production mount for the independent LingNet2 process."""
from __future__ import annotations

import re

from fastapi import FastAPI, HTTPException, Request, Response

from backend.core.runtime.lingnet_cutover import hold_marker, live_node_transport_open, read_takeover_selection
from backend.core.runtime.lingnet_service import forward_lingnet_request
from backend.core.settings import get_settings

MOUNT = '/api/lingnet2'
ORIGIN = 'http://127.0.0.1:8793'
CANDIDATE_ORIGIN = 'http://127.0.0.1:8795'
TAKEOVER_PROTOCOL_HEADER = 'X-LingNet-Takeover'
TAKEOVER_PROTOCOL = '1'
PEER_PREFIXES = ('/api/lingnet', '/api/device-agent')
_PEER_ID = r'[A-Za-z0-9][A-Za-z0-9._-]{0,99}'
_TRANSFER_ID = r'[A-Za-z0-9]{8,64}'
_PEER_SHARE_READ = ('files/stat', 'files/list', 'files/read')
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


def release_mode() -> str:
    """Read the operator's switch live, so rollback needs no build or restart."""
    switch = get_settings().data_dir / 'lingnet2-release'
    try:
        with switch.open(encoding='utf-8') as file:
            value = file.read(32).strip()
    except (OSError, UnicodeError):
        return 'off'
    return value if value in ('staging', 'enabled', 'primary') else 'off'


def native_peer_origin(method: str, path: str) -> str | None:
    """Send admitted v1 node operations to their native owner. No retry against the old store."""
    pattern = _PEER_INGRESS.get(method)
    if not pattern or not any(path.startswith(prefix + '/') and pattern.fullmatch(path[len(prefix) + 1:])
                              for prefix in PEER_PREFIXES):
        return None
    try:
        if release_mode() == 'primary' and live_node_transport_open(get_settings().data_dir):
            return CANDIDATE_ORIGIN
    except (OSError, ValueError) as exc:
        raise HTTPException(503, '灵网节点入口暂不可核验') from exc
    return None


def transition_share_read(method: str, path: str) -> bool:
    return method == 'GET' and any(path == f'{prefix}/{action}' for prefix in PEER_PREFIXES for action in _PEER_SHARE_READ)


def require_identity() -> None:
    if release_mode() == 'off':
        raise HTTPException(404, '灵网二代未启用')


def require_release() -> None:
    if release_mode() not in ('enabled', 'primary'):
        raise HTTPException(404, '灵网二代未启用')


def status(response: Response) -> dict[str, str | bool]:
    response.headers['Cache-Control'] = 'no-store'
    response.headers[TAKEOVER_PROTOCOL_HEADER] = TAKEOVER_PROTOCOL
    mode = release_mode()
    result: dict[str, str | bool] = {'mode': mode if mode != 'staging' else 'off'}
    if mode in ('enabled', 'primary'):
        try:
            selection = read_takeover_selection(get_settings().data_dir)
        except (OSError, ValueError) as exc:
            raise HTTPException(503, '灵网接管入口暂不可核验') from exc
        if selection and selection['state'] != 'standby':
            result['revision'] = selection['preparedSha256'][:16]
            result['acceptingHandoff'] = selection['state'] == 'live' and not hold_marker('candidate').exists()
            if mode == 'primary':
                try:
                    if live_node_transport_open(get_settings().data_dir):
                        result['nativeNodeTransport'] = True
                except (OSError, ValueError):
                    # A node transport problem must not hide the web conversations.
                    pass
    return result


async def proxy(request: Request):
    require_release()
    if request.url.path == MOUNT + '/api/runtime/service/reload-launcher':
        raise HTTPException(404, '接口不存在')
    try:
        origin = serving_origin()
    except (OSError, ValueError) as exc:
        raise HTTPException(503, '灵网接管入口暂不可核验') from exc
    response = await forward_lingnet_request(request, origin)
    if response.headers.get('content-type', '').startswith('text/event-stream'):
        response.headers['X-Accel-Buffering'] = 'no'
        stream = response.body_iterator

        async def current_stream():
            # Let EventSource reconnect after a route change, including idle keepalives.
            async for chunk in stream:
                try:
                    if origin != serving_origin():
                        return
                except (OSError, ValueError):
                    return
                yield chunk

        response.body_iterator = current_stream()
    return response


def serving_origin() -> str:
    selection = read_takeover_selection(get_settings().data_dir)
    return CANDIDATE_ORIGIN if selection and selection['state'] in ('serving', 'live') else ORIGIN


def register(app: FastAPI) -> None:
    app.add_api_route('/api/lingnet-host/release', status, methods=['GET'], include_in_schema=False)
    for path in (MOUNT, MOUNT + '/{path:path}'):
        app.add_api_route(path, proxy, methods=['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'],
                          include_in_schema=False)
