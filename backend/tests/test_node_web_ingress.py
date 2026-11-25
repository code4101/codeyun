import re

import pytest

from scripts.deploy.node_web_ingress import active_port, active_routes, route_config
from scripts.deploy.node_web_release import (
    AUDIO_ENTRY_PATTERN, AUDIO_URL, EXCHANGE_URL, MUSIC_INSTRUMENTS_URL, MYSTIA_ASSET_PREFIX, MYSTIA_URL,
    OPEN_SCORES_URL, ROUTES, THEATER_URL,
)


SITE = '''server {
    location /api {
        proxy_pass http://127.0.0.1:8000;
    }
}
'''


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
    music_locations = [line.strip() for line in candidate.splitlines() if line.strip().startswith('location') and '/api/music-tools' in line]
    assert music_locations == [f'location = {MUSIC_INSTRUMENTS_URL} {{', f'location = {OPEN_SCORES_URL} {{']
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
