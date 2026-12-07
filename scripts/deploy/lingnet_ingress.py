"""Render an offline CodeYun Nginx candidate for the hosted LingNet mount."""
from __future__ import annotations

import re


ANCHOR = re.compile(r'^    location /api \{[ \t]*\r?$', re.MULTILINE)
PRODUCTION_MOUNT = '/lingnet'
PRODUCTION_RELEASE = '/api/lingnet-host/release'
PRODUCTION_BEGIN = '    # BEGIN codeyun-lingnet-origin'
PRODUCTION_END = '    # END codeyun-lingnet-origin'
PRODUCTION_BLOCK = re.compile(rf'^{re.escape(PRODUCTION_BEGIN)}\n.*?^{re.escape(PRODUCTION_END)}\n\n', re.M | re.S)
PRODUCTION_CONFLICT = re.compile(
    rf'^\s*location\s+(?:=\s+)?(?:{PRODUCTION_MOUNT}|{PRODUCTION_RELEASE})\s*\{{|'
    rf'^\s*location\s+(?:\^~\s+)?{PRODUCTION_MOUNT}/(?:api/?)?\s*\{{', re.M)


def production_route_config(config: str, enabled: bool, *, port: int = 8000) -> str:
    """Route the hosted LingNet mount to the CodeYun backend.

    The backend owns the native LingNet proxy, so Nginx only forwards the mount
    and the release probe. Writes travel once to the same upstream, including
    when the response stream closes early.
    """
    matches = PRODUCTION_BLOCK.findall(config)
    if len(matches) > 1 or config.count(PRODUCTION_BEGIN) != len(matches) or config.count(PRODUCTION_END) != len(matches):
        raise ValueError('Unexpected LingNet production ingress markers')
    clean = PRODUCTION_BLOCK.sub('', config)
    if not enabled:
        return clean
    anchors = list(ANCHOR.finditer(clean))
    if len(anchors) != 1 or PRODUCTION_CONFLICT.search(clean) or not 1 <= port <= 65535:
        raise ValueError('Expected the standard API entry and no conflicting LingNet origin')
    routes = (f'= {PRODUCTION_MOUNT}', f'{PRODUCTION_MOUNT}/', f'= {PRODUCTION_RELEASE}')
    locations = ''.join(f'''    location {path} {{
        proxy_pass http://127.0.0.1:{port};
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_connect_timeout 5s;
        proxy_read_timeout 300s;
        proxy_buffering off;
        proxy_next_upstream off;
    }}
''' for path in routes)
    block = f'{PRODUCTION_BEGIN}\n{locations}{PRODUCTION_END}\n\n'
    return clean[:anchors[0].start()] + block + clean[anchors[0].start():]
