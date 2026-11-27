"""CodeYun's production mount for the independent LingNet2 process."""
from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request, Response

from backend.core.runtime.lingnet_service import forward_lingnet_request
from backend.core.settings import get_settings

MOUNT = '/api/lingnet2'
ORIGIN = 'http://127.0.0.1:8793'


def release_mode() -> str:
    """Read the operator's switch live, so rollback needs no build or restart."""
    switch = get_settings().data_dir / 'lingnet2-release'
    try:
        with switch.open(encoding='utf-8') as file:
            value = file.read(32).strip()
    except (OSError, UnicodeError):
        return 'off'
    return value if value in ('staging', 'enabled', 'primary') else 'off'


def require_identity() -> None:
    if release_mode() == 'off':
        raise HTTPException(404, '灵网二代未启用')


def require_release() -> None:
    if release_mode() not in ('enabled', 'primary'):
        raise HTTPException(404, '灵网二代未启用')


def status(response: Response) -> dict[str, str]:
    response.headers['Cache-Control'] = 'no-store'
    mode = release_mode()
    return {'mode': mode if mode != 'staging' else 'off'}


async def proxy(request: Request):
    require_release()
    response = await forward_lingnet_request(request, ORIGIN)
    if response.headers.get('content-type', '').startswith('text/event-stream'):
        response.headers['X-Accel-Buffering'] = 'no'
    return response


def register(app: FastAPI) -> None:
    app.add_api_route('/api/lingnet-host/release', status, methods=['GET'], include_in_schema=False)
    for path in (MOUNT, MOUNT + '/{path:path}'):
        app.add_api_route(path, proxy, methods=['GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'],
                          include_in_schema=False)
