import pytest

from scripts.deploy.lingnet_ingress import production_route_config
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
    with pytest.raises(ValueError, match='conflicting LingNet origin'):
        production_route_config(node_gateway + '\nlocation ^~ /lingnet/ {}\n', True)
