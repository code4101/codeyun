import httpx
import pytest

from scripts.runtime.site_health import PUBLIC, PUBLIC_CHECKS, external_recheck_targets, probe


def test_public_lingnet_checks_follow_the_native_mount():
    assert external_recheck_targets(['public_lingnet_api'], {}, '/lingnet')['public_lingnet_api'] == (
        PUBLIC + '/lingnet/api/health')
    assert PUBLIC_CHECKS['lingnet_html'][0] == PUBLIC + '/lingnet/'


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
    checks = {'lingnet_entry_js': {'asset_path': '/lingnet/assets/index-first.js'},
              'website_entry_js': {'asset_path': '/assets/index-second.js'}}
    targets = external_recheck_targets(['website_entry_js', 'public_lingnet_api', 'lingnet_entry_js'], checks)
    assert targets == {
        'website_html': PUBLIC_CHECKS['website_html'][0],
        'public_lingnet_api': PUBLIC_CHECKS['public_lingnet_api'][0],
        'lingnet_entry_js': PUBLIC + '/lingnet/assets/index-first.js',
        'website_entry_js': PUBLIC + '/assets/index-second.js',
    }


def test_access_context_rechecks_the_shell_request_and_rejects_a_generic_health_response():
    url = PUBLIC_CHECKS['public_access_context'][0]
    targets = external_recheck_targets(['public_host_api', 'public_access_context'], {})
    assert targets['public_access_context'] == url
    for body, expected in (({'status': 'ok'}, False),
                           ({'subject': {}, 'effective_keys': [], 'navigation_revision': 'r'}, True)):
        with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body))) as client:
            result, _ = probe(client, url, 'access_context')
        assert result['ok'] is expected
        assert 'subject' not in result
