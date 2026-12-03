"""Render an offline CodeYun Nginx candidate for the independent LingNet2 mount."""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


MOUNT = '/cluster/lingnet-preview'
BEGIN = '    # BEGIN codeyun-lingnet2'
END = '    # END codeyun-lingnet2'
ANCHOR = re.compile(r'^    location /api \{[ \t]*\r?$', re.MULTILINE)
MANAGED = re.compile(rf'^{re.escape(BEGIN)}\r?\n.*?^{re.escape(END)}\r?\n\r?\n', re.MULTILINE | re.DOTALL)
MOUNT_LOCATION = re.compile(r'''(?m)^\s*location\s+(?:(?:=|\^~|~\*?)\s+)?["']?\^?'''
                            + re.escape(MOUNT) + r'''(?:[/\s"'{?$]|$)''')
PRODUCTION_MOUNT = '/api/lingnet2'
PRODUCTION_RELEASE = '/api/lingnet-host/release'
PRODUCTION_BEGIN = '    # BEGIN codeyun-lingnet2-origin'
PRODUCTION_END = '    # END codeyun-lingnet2-origin'
PRODUCTION_BLOCK = re.compile(rf'^{re.escape(PRODUCTION_BEGIN)}\n.*?^{re.escape(PRODUCTION_END)}\n\n', re.M | re.S)
PRODUCTION_CONFLICT = re.compile(
    rf'^\s*location\s+(?:=\s+)?(?:{PRODUCTION_MOUNT}|{PRODUCTION_RELEASE})\s*\{{|'
    rf'^\s*location\s+(?:\^~\s+)?{PRODUCTION_MOUNT}/(?:api/?)?\s*\{{', re.M)


def production_route_config(config: str, enabled: bool, *, port: int = 8000) -> str:
    """Route the hosted LingNet mount to its existing Python owner over the dedicated tunnel.

    An ordinary prefix leaves the independent web release's exact index and asset regex in control.
    Writes travel once to the same upstream, including when the response stream closes early.
    """
    matches = PRODUCTION_BLOCK.findall(config)
    if len(matches) > 1 or config.count(PRODUCTION_BEGIN) != len(matches) or config.count(PRODUCTION_END) != len(matches):
        raise ValueError('Unexpected LingNet2 production ingress markers')
    clean = PRODUCTION_BLOCK.sub('', config)
    if not enabled:
        return clean
    anchors = list(ANCHOR.finditer(clean))
    if len(anchors) != 1 or PRODUCTION_CONFLICT.search(clean) or not 1 <= port <= 65535:
        raise ValueError('Expected the standard API entry and no conflicting LingNet2 origin')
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


def _block(port: int, newline: str) -> str:
    locations = ''.join(f'''    location {match} {{
        proxy_pass http://127.0.0.1:{port};
        proxy_http_version 1.1;
        proxy_set_header Host $proxy_host;
        proxy_set_header Connection "";
        proxy_redirect off;
        proxy_intercept_errors off;
        proxy_next_upstream off;
        proxy_cache off;
        proxy_buffering off;
        proxy_request_buffering off;
        gzip off;
        proxy_connect_timeout 5s;
        proxy_read_timeout 120s;
        client_max_body_size 32m;
    }}
''' for match in (f'= {MOUNT}', f'^~ {MOUNT}/'))
    return f'{BEGIN}\n{locations}{END}\n\n'.replace('\n', newline)


def route_config(config: str, port: int | None) -> str:
    """Replace only the managed mount. The port belongs to a loopback visitor on yun."""
    blocks = list(MANAGED.finditer(config))
    if len(blocks) > 1 or config.count(BEGIN) != len(blocks) or config.count(END) != len(blocks):
        raise ValueError('Unexpected LingNet2 ingress markers')
    if blocks:
        current = blocks[0][0]
        match = re.search(r'proxy_pass http://127\.0\.0\.1:(\d+);', current)
        if not match or current != _block(int(match[1]), '\r\n' if '\r\n' in current else '\n'):
            raise ValueError('Unexpected changes in the managed LingNet2 ingress')
        config = MANAGED.sub('', config)
    if port is None:
        return config
    if not 1024 <= port <= 65535 or port in {8000, 18081, 18082}:
        raise ValueError('LingNet2 requires a dedicated loopback visitor port')
    anchors = list(ANCHOR.finditer(config))
    if len(anchors) != 1 or MOUNT_LOCATION.search(config):
        raise ValueError('Expected one CodeYun API location and no conflicting LingNet2 locations')
    anchor = anchors[0]
    newline = '\r\n' if anchor[0].endswith('\r') else '\n'
    return config[:anchor.start()] + _block(port, newline) + config[anchor.start():]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('site', type=Path, help='input copy of the CodeYun site configuration')
    parser.add_argument('--port', type=int, help='loopback visitor port on yun. Omit to render rollback')
    args = parser.parse_args()
    try:
        candidate = route_config(args.site.read_bytes().decode(), args.port)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    sys.stdout.buffer.write(candidate.encode())


if __name__ == '__main__':
    main()
