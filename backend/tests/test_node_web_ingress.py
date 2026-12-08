import re

import pytest

from scripts.deploy import node_web_ingress as ingress
from scripts.deploy.node_web_ingress import active_default_api, active_port, active_routes, route_config
from scripts.deploy.node_web_release import (
    ACCESS_EVENTS_URL, ACCESS_ROUTES, AUDIO_ENTRY_PATTERN, AUDIO_URL, EXCHANGE_URL, MUSIC_INSTRUMENTS_URL,
    MYSTIA_ASSET_PREFIX, MYSTIA_URL,
    HttpProbe, MULTITRACK_LIBRARY_URL, OPEN_SCORES_URL, ROUTES, THEATER_URL,
)


SITE = '''server {
    location /api {
        proxy_pass http://127.0.0.1:8000;
    }
}
'''


@pytest.mark.parametrize('challenge_headers, expected_match', [
    (b'WWW-Authenticate: Bearer\r\nwww-authenticate: Basic realm="test"\r\n', True),
    (b'www-authenticate: Bearer\r\n', False),
    (b'', False),
])
def test_tunneled_probe_checks_authenticate_challenges(monkeypatch, challenge_headers, expected_match):
    path = '/api/auth/me'
    revision = '7' * 64
    reply = (b'HTTP/1.1 401 Unauthorized\r\nX-CodeYun-Web-Runtime: nodejs\r\n'
             b'Content-Type: application/json\r\nX-CodeYun-Web-Revision: ' + revision.encode() + b'\r\n' +
             challenge_headers + b'\r\n{"detail":"Unauthorized"}')
    monkeypatch.setattr(ingress, 'remote', lambda *_: reply)
    probes = {path: HttpProbe({'detail': 'Unauthorized'}, 401, www_authenticate='Bearer, Basic realm="test"')}
    if expected_match:
        ingress.probe_slot(None, 18081, revision, probes)
    else:
        with pytest.raises(RuntimeError, match=f'authentication challenge differs from Python for {path}'):
            ingress.probe_slot(None, 18081, revision, probes)


def test_node_slot_is_exact_and_round_trips_to_the_original_site():
    candidate = route_config(SITE, 18081)
    assert active_port(candidate) == 18081
    assert route_config(candidate, 18081) == candidate
    assert 'location = /api/guigubahuang/guide {' in candidate
    assert active_routes(candidate) == ROUTES
    assert f'location = {MYSTIA_URL}/foods {{' in candidate
    assert 'location /api/mystia' not in candidate
    assert f'location ~ ^{MYSTIA_ASSET_PREFIX} {{' in candidate
    assert f'location = {THEATER_URL} {{' in candidate
    assert f'location = {THEATER_URL}/access {{' not in candidate
    assert f'location = {AUDIO_URL}/meta {{' in candidate
    assert f'location = {EXCHANGE_URL} {{' in candidate
    for route in ACCESS_ROUTES:
        access = candidate.split(f'location = {route} {{', 1)[1].split('}', 1)[0]
        assert 'proxy_next_upstream off;' in access
        assert 'error_page' not in access
        assert ('proxy_set_header Upgrade $http_upgrade;' in access) == (route == ACCESS_EVENTS_URL)
    music_locations = [line.strip() for line in candidate.splitlines() if line.strip().startswith('location') and '/api/music-tools' in line]
    assert music_locations == [f'location = {path} {{' for path in
                               (MUSIC_INSTRUMENTS_URL, OPEN_SCORES_URL, MULTITRACK_LIBRARY_URL)]
    assert f'location ~ {AUDIO_ENTRY_PATTERN} {{' in candidate
    assert re.fullmatch(AUDIO_ENTRY_PATTERN, f'{AUDIO_URL}/4027')
    for sibling in (f'{AUDIO_URL}/4027/more', '/api/volcano-princess/access/audio',
                    '/api/volcano-princess/media/audio/4027'):
        assert not re.fullmatch(AUDIO_ENTRY_PATTERN, sibling)
    assert 'location @codeyun_node_python {' in candidate
    assert candidate.count('proxy_pass http://127.0.0.1:8000;') == 2
    swapped = route_config(candidate, 18082)
    assert active_port(swapped) == 18082
    assert ':18081;' not in swapped
    assert route_config(swapped, None) == SITE
    assert active_port(SITE) is None


def test_conflicting_or_corrupt_sites_are_rejected():
    with pytest.raises(ValueError):
        route_config(SITE + 'location = /api/guigubahuang/guide {}\n', 18081)
    with pytest.raises(ValueError):
        route_config(SITE + f'location = {MYSTIA_URL}/foods {{}}\n', 18081)
    with pytest.raises(ValueError):
        route_config(SITE + f'location ^~ {MYSTIA_ASSET_PREFIX} {{}}\n', 18081)
    with pytest.raises(ValueError):
        route_config(SITE.replace('location /api {', 'location / {'), 18081)
    with pytest.raises(ValueError):
        route_config(SITE, 80)
    with pytest.raises(ValueError):
        route_config(route_config(SITE, 18081).replace('# END codeyun-node-web', '# incomplete'), None)


def test_default_api_switch_preserves_the_original_location_options_and_can_roll_back():
    base = SITE.replace('    location /api {', '''    location /api {
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header Upgrade $http_upgrade;
        proxy_read_timeout 300s;''')
    selected = route_config(base, 18081, default_api=True)
    assert active_default_api(selected)
    assert active_routes(selected) == ROUTES
    assert route_config(selected, 18081, default_api=True) == selected
    assert route_config(selected, 18082) == route_config(base, 18082)
    assert route_config(selected, None) == base
    assert 'proxy_read_timeout 300s;' in selected
    default_location = selected.rsplit('location /api {', 1)[1]
    assert 'proxy_next_upstream off;' in default_location
    assert 'error_page' not in default_location
    with pytest.raises(ValueError, match='trusted forwarding headers'):
        route_config(SITE, 18081, default_api=True)


@pytest.mark.parametrize(('direct', 'outcomes', 'target', 'changed'), [
    (True, (False, False, True, True), 'default', True),
    (False, (False, False, True, True), 'python-tunnel', True),
    (True, (False, True), 'python-tunnel', False),
    (False, (False, False, True, False), 'default', False),
])
def test_lingnet_recovery_requires_a_failed_origin_and_healthy_alternate(monkeypatch, direct, outcomes, target, changed):
    base = SITE.replace('    location /api {', '''    location /api {
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;''')
    node = route_config(base, 18082, default_api=True)
    original = ingress.production_route_config(node, direct).encode()
    visits, switched = [], []
    results = iter(outcomes)

    def ready(_, port, mount='/lingnet'):
        assert mount == '/lingnet'
        visits.append(port)
        return next(results)

    monkeypatch.setattr(ingress, 'read_site', lambda _: original)
    monkeypatch.setattr(ingress, 'lingnet_origin_ready', ready)
    monkeypatch.setattr(ingress, 'switch_site', lambda *args, **kwargs: switched.append(args[2:5]))
    result = ingress.deploy(None, 'fixture', 'recover-lingnet-origin')
    serving, alternate = (8000, 18082) if direct else (18082, 8000)
    assert visits == [serving, serving] + [alternate] * (len(outcomes) - 2)
    assert result['lingnet_origin'] == target and result['changed'] == changed
    if changed:
        before, after, probes = switched[0]
        assert before == original
        assert after == ingress.production_route_config(node, not direct).encode()
        assert probes['/lingnet/api/overview'] == (401,)
    else:
        assert switched == []


def test_recovery_checks_the_mount_used_by_the_published_bridge(monkeypatch):
    bridge = SITE.replace('    location /api {', '''    # BEGIN codeyun-lingnet-origin
    location = /lingnet/host-preview.js { return 307 /api/lingnet2/host-preview.js$is_args$args; }
    # END codeyun-lingnet-origin

    location /api {''')
    checked, switched = [], []

    def ready(_, port, mount='/lingnet'):
        checked.append((port, mount))
        return mount == '/lingnet'

    monkeypatch.setattr(ingress, 'read_site', lambda _: bridge.encode())
    monkeypatch.setattr(ingress, 'lingnet_origin_ready', ready)
    monkeypatch.setattr(ingress, 'switch_site', lambda *args, **kwargs: switched.append(args[3]))
    assert ingress.deploy(None, 'fixture', 'recover-lingnet-origin')['changed']
    assert checked == [(8000, '/api/lingnet2')] * 2 + [(8000, '/lingnet')] * 2
    assert switched == [ingress.production_route_config(bridge, True).encode()]
