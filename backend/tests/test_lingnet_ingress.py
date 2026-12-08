import re

import pytest

from scripts.deploy.lingnet_ingress import ASSET_SETTINGS, cache_versioned_assets, production_route_config
from scripts.deploy.node_web_ingress import route_config as node_web_config


SITE = '''server {
    listen 127.0.0.1:8080;
    location /api {
        proxy_pass http://127.0.0.1:8000;
    }
    location / {
        return 200 "CodeYun SPA";
    }
}
'''


def test_production_origin_keeps_node_slots_and_the_native_mount():
    node_gateway = node_web_config(SITE, 18082)
    direct = production_route_config(node_gateway, True)
    assert production_route_config(direct, True) == direct
    assert production_route_config(direct, False) == node_gateway
    assert production_route_config(node_web_config(direct, 18081), False) == node_web_config(SITE, 18081)
    for location in ('= /lingnet', '/lingnet/', '= /api/lingnet-host/release'):
        target = direct.split(f'location {location} {{', 1)[1].split('}', 1)[0]
        assert 'proxy_pass http://127.0.0.1:8000;' in target
        assert 'proxy_next_upstream off;' in target
        assert 'proxy_buffering off;' in target
    assert 'location ^~ /lingnet/' not in direct
    assert 'location = /lingnet/api/runtime/service/reload-launcher { return 404; }' in direct
    with pytest.raises(ValueError, match='conflicting LingNet origin'):
        production_route_config(node_gateway + '\nlocation ^~ /lingnet/ {}\n', True)


def test_edge_cache_tracks_the_mount_and_only_accepts_public_immutable_bundles():
    direct = production_route_config(SITE, True)
    pattern = re.search(r'location ~ "([^"]+)"', direct)[1]
    eligible = re.search(r'"~\*([^"]+)" 0;', ASSET_SETTINGS)[1]
    assert re.fullmatch(pattern, '/lingnet/assets/index-COFJyHYt.js')
    assert re.fullmatch(pattern, '/lingnet/assets/index-D123_aZ9.css')
    for path in ('/lingnet/api/sessions', '/lingnet/host-preview.js', '/lingnet/assets/nohash.js',
                 '/lingnet/assets/index-COFJyHYt.js.map', '/other/assets/index-COFJyHYt.js'):
        assert not re.fullmatch(pattern, path)
    assert re.fullmatch(eligible, '200:text/javascript; charset=utf-8:public, max-age=31536000, immutable', re.I)
    for meta in ('200:text/html:public, max-age=31536000, immutable', '200:text/javascript:private',
                 '404:text/javascript:public, max-age=31536000, immutable'):
        assert not re.fullmatch(eligible, meta, re.I)
    assert direct.count('proxy_cache codeyun_lingnet_assets;') == 1
    assert 'proxy_pass_request_headers off;' in direct and 'proxy_no_cache $is_args $codeyun_lingnet_skip_store;' in direct

    bridge = SITE.replace('    location /api {', '''    # BEGIN codeyun-lingnet-origin
    location = /lingnet/host-preview.js { return 307 /api/lingnet2/host-preview.js; }
    # END codeyun-lingnet-origin

    location /api {''')
    legacy = cache_versioned_assets(bridge, '/api/lingnet2', 8000)
    assert production_route_config(legacy, True) == direct
    assert production_route_config(legacy, False) == SITE
