import httpx
import pytest

from scripts.runtime.site_health import PUBLIC, PUBLIC_CHECKS, external_recheck_targets, probe


def script_body(truncated):
    yield b'export '
    if truncated:
        raise httpx.RemoteProtocolError('incomplete body')
    yield b'default 1'


@pytest.mark.parametrize('body, expected_ok', [
    (lambda: script_body(False), True),
    (lambda: script_body(True), False),
    (lambda: iter(()), False),
])
def test_javascript_get_checks_whole_body(body, expected_ok):
    def respond(request):
        return httpx.Response(200, headers={'content-type': 'text/javascript'}, content=body())

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result, _ = probe(client, 'https://example.test/entry.js', 'javascript')
    assert result['status'] == 200
    assert result['asset_path'] == '/entry.js'
    assert result['ok'] is expected_ok
    if expected_ok:
        assert result['download_bytes'] == len(b'export default 1')


def test_recheck_uses_the_versioned_assets_even_when_api_is_also_slow():
    checks = {'lingnet_entry_js': {'asset_path': '/api/lingnet2/assets/index-first.js'},
              'website_entry_js': {'asset_path': '/assets/index-second.js'}}
    targets = external_recheck_targets(['website_entry_js', 'public_lingnet_api', 'lingnet_entry_js'], checks)
    assert targets == {
        'website_html': PUBLIC_CHECKS['website_html'][0],
        'public_lingnet_api': PUBLIC_CHECKS['public_lingnet_api'][0],
        'lingnet_entry_js': PUBLIC + '/api/lingnet2/assets/index-first.js',
        'website_entry_js': PUBLIC + '/assets/index-second.js',
    }
