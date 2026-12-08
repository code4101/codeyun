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

# This file is included at http scope. Only the hashed asset location uses the zone.
ASSET_SETTINGS = '''# BEGIN codeyun-lingnet-asset-cache
proxy_cache_path /var/lib/nginx/codeyun-lingnet-assets levels=1:2 keys_zone=codeyun_lingnet_assets:1m max_size=64m inactive=7d use_temp_path=off;
map "$upstream_status:$upstream_http_content_type:$upstream_http_cache_control" $codeyun_lingnet_skip_store {
    default 1;
    "~*^200:(application/javascript|text/javascript|text/css)(;[^:]*)?:public, *max-age=[0-9]+, *immutable$" 0;
}
# END codeyun-lingnet-asset-cache

'''


def cache_versioned_assets(config: str, mount: str, port: int) -> str:
    """Attach a bounded, credential-free bundle cache to the active managed LingNet origin."""
    if (not PRODUCTION_BLOCK.search(config) or config.count(PRODUCTION_END) != 1 or
            mount not in ('/api/lingnet2', PRODUCTION_MOUNT) or not 1 <= port <= 65535 or
            'codeyun_lingnet_assets' in config):
        raise ValueError('Expected one managed LingNet origin without an existing asset cache')
    location = rf'''    location ~ "^{mount}/assets/[A-Za-z0-9_.-]+-[A-Za-z0-9_-]{{8}}\.(js|css)$" {{
        if ($request_method !~ ^(GET|HEAD)$) {{ return 405; }}
        proxy_pass http://127.0.0.1:{port};
        proxy_pass_request_headers off;
        proxy_pass_request_body off;
        proxy_set_header Content-Length "";
        proxy_set_header Host $host;
        proxy_set_header Accept-Encoding $http_accept_encoding;
        proxy_connect_timeout 5s;
        proxy_next_upstream off;
        proxy_cache codeyun_lingnet_assets;
        proxy_cache_key "$scheme://$host$request_uri";
        proxy_cache_bypass $is_args;
        proxy_no_cache $is_args $codeyun_lingnet_skip_store;
        proxy_cache_lock on;
    }}
'''
    return ASSET_SETTINGS + config.replace(PRODUCTION_END, location + PRODUCTION_END, 1)


def production_route_config(config: str, enabled: bool, *, port: int = 8000) -> str:
    """Route the hosted LingNet mount to the CodeYun backend.

    The backend owns the native LingNet proxy, so Nginx only forwards the mount
    and the release probe. Writes travel once to the same upstream, including
    when the response stream closes early.
    """
    matches = PRODUCTION_BLOCK.findall(config)
    if len(matches) > 1 or config.count(PRODUCTION_BEGIN) != len(matches) or config.count(PRODUCTION_END) != len(matches):
        raise ValueError('Unexpected LingNet production ingress markers')
    clean = PRODUCTION_BLOCK.sub('', config).removeprefix(ASSET_SETTINGS)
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
    # The supervisor calls this capability on loopback. Keep the public mount's
    # established 404 even when a newer runtime authenticates before routing.
    local_only = f'    location = {PRODUCTION_MOUNT}/api/runtime/service/reload-launcher {{ return 404; }}\n'
    block = f'{PRODUCTION_BEGIN}\n{local_only}{locations}{PRODUCTION_END}\n\n'
    routed = clean[:anchors[0].start()] + block + clean[anchors[0].start():]
    return cache_versioned_assets(routed, PRODUCTION_MOUNT, port)
