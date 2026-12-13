import json
from pathlib import Path
import shutil

import httpx
import pytest

from scripts.runtime.site_health import ACCESS_FAILURE_COUNTS, PUBLIC, PUBLIC_CHECKS, external_recheck_targets, live_binding, probe


def test_access_log_failures_cover_completed_http_responses_across_rotation():
    from backend.core.services.launcher import run_quiet

    awk = shutil.which('awk')
    if not awk and (git := shutil.which('git')):
        bundled = Path(git).parents[1] / 'usr/bin/awk.exe'
        if bundled.is_file():
            awk = str(bundled)
    if not awk:
        pytest.skip('Nginx access log counter requires awk')

    def line(date, method, path, status):
        return f'127.0.0.1 - - [{date} +0800] "{method} {path} HTTP/1.1" {status} 10 "-" "-"'

    newest_first = [
        line('01/Jan/2027:00:02:01', 'GET', '/lingnet/api/overview', 503),
        line('01/Jan/2027:00:02:00', 'GET', '/lingnet/api/overview', 503),
        line('01/Jan/2027:00:01:59', 'POST', '/lingnet/api/sessions/codex/other/stop', 200),
        line('01/Jan/2027:00:01:58', 'POST', '/lingnet/api/sessions/codex/target/stop', 409),
        line('01/Jan/2027:00:01:57', 'POST', '/lingnet/api/sessions/codex/target/stop', 200),
        line('01/Jan/2027:00:01:52', 'GET', '/lingnet/api/events', 499),
        line('01/Jan/2027:00:01:50', 'GET', '/lingnet-other/', 502),
        line('01/Jan/2027:00:01:43', 'POST', '/lingnet/api/host-session?renew=1', 502),
        line('01/Jan/2027:00:01:42', 'POST', '/lingnet/api/submissions-extra', 502),
        line('01/Jan/2027:00:01:41', 'PUT', '/lingnet/api/submissions', 502),
        line('01/Jan/2027:00:00:00', 'POST', '/lingnet/api/submissions', 504),
        line('31/Dec/2026:23:58:02', 'HEAD', '/lingnet?view=1', 502),
        line('31/Dec/2026:23:58:01', 'GET', '/lingnet/api/overview', 503),
    ]
    result = run_quiet([awk, '-v', 'mount=/lingnet', '-v', 'since=2026-12-31T23:58:02',
                        '-v', 'until=2027-01-01T00:02:00', ACCESS_FAILURE_COUNTS],
                       input='\n'.join(newest_first), text=True, capture_output=True, check=True)
    assert result.stdout.split() == ['2', '4', '1', '2026-12-31T23:58:02', '2027-01-01T00:02:00', '1', '1']
    stopped = run_quiet([awk, '-v', 'mount=/lingnet', '-v', 'stop_path=/lingnet/api/sessions/codex/target/stop',
                         '-v', 'since=2026-12-31T23:58:02', '-v', 'until=2027-01-01T00:02:00', ACCESS_FAILURE_COUNTS],
                        input='\n'.join(newest_first), text=True, capture_output=True, check=True)
    assert stopped.stdout.splitlines()[-1] == 'stop 2027-01-01T00:01:57+0800'

    shell_reads = [
        line('01/Jan/2027:00:01:58', 'GET', '/api/access/context/revision', 200),
        line('01/Jan/2027:00:01:57', 'GET', '/api/access/context/revision?poll=1', 504),
        line('01/Jan/2027:00:01:56', 'GET', '/api/access/context/revision-extra', 502),
        line('01/Jan/2027:00:01:55', 'PUT', '/api/access/context/revision', 503),
        line('31/Dec/2026:23:58:03', 'HEAD', '/api/access/context/revision', 502),
    ]
    result = run_quiet([awk, '-v', 'mount=/lingnet', '-v', 'context_path=/api/access/context',
                        '-v', 'release_path=/api/lingnet-host/release', '-v', 'since=2026-12-31T23:58:02',
                        '-v', 'until=2027-01-01T00:02:00', ACCESS_FAILURE_COUNTS],
                       input='\n'.join(shell_reads), text=True, capture_output=True, check=True)
    assert result.stdout.splitlines() == [
        '0 0 0 - - 0 0', 'shell /api/access/context/revision 2 2026-12-31T23:58:03 2027-01-01T00:01:57']


def test_staged_release_probes_the_last_observed_queue(tmp_path):
    log = tmp_path / 'log'
    previous = {'origin': 'http://127.0.0.1:8901', 'mount': '/serving'}
    log.write_text(json.dumps({'lingnet_binding': previous, 'queue_health': {'sessions': {}}}) + '\n'
                   + json.dumps({'lingnet_binding': {}, 'queue_health': {'error': 'ConnectError'}}))
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(404))) as client:
        assert live_binding(client, log, 'http://127.0.0.1:8793', '/lingnet') == tuple(previous.values())
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={'ok': True}))) as client:
        assert live_binding(client, log, 'http://127.0.0.1:8793', '/lingnet') == ('http://127.0.0.1:8793', '/lingnet')


def test_shell_bootstrap_follows_the_serving_bridge_and_rejects_html():
    def route(request):
        if request.url.path == '/new':
            return httpx.Response(307, headers={'location': '/serving'})
        if request.url.path == '/serving':
            return httpx.Response(200, headers={'content-type': 'text/javascript'}, text='export function createHostPreview() {}')
        return httpx.Response(200, headers={'content-type': 'text/html'}, text='<html></html>')

    with httpx.Client(transport=httpx.MockTransport(route)) as client:
        assert probe(client, PUBLIC + '/new', 'bridge')[0]['ok']
        assert not probe(client, PUBLIC + '/missing', 'bridge')[0]['ok']


def test_public_lingnet_checks_follow_the_native_mount():
    assert external_recheck_targets(['public_lingnet_api'], {}, '/lingnet')['public_lingnet_api'] == (
        PUBLIC + '/lingnet/api/health')
    assert PUBLIC_CHECKS['lingnet_html'][0] == PUBLIC + '/lingnet/'


def test_recheck_keeps_the_host_bridge_when_another_native_route_is_selected():
    abnormal = ['public_lingnet_api', 'website_lingnet_bridge']
    targets = external_recheck_targets(abnormal, {}, '/serving')
    assert targets['public_lingnet_api'] == PUBLIC + '/serving/api/health'
    assert targets['website_lingnet_bridge'] == PUBLIC + '/lingnet/host-preview.js'


def test_bridge_rechecks_repeat_head_and_get_at_the_same_mount(monkeypatch):
    from subprocess import CompletedProcess
    from backend.core.services import launcher
    from scripts.runtime.site_health import external_connection, recheck_method

    def curl(command, **kwargs):
        assert command[-1] == PUBLIC + '/lingnet/host-preview.js'
        size = 0 if '--head' in command else 903
        return CompletedProcess(command, 0, stdout=f'200 {size} 0 0 0 0.1 0.2')

    monkeypatch.setattr(launcher, 'run_quiet', curl)
    targets = external_recheck_targets(['lingnet_bridge', 'website_lingnet_bridge'], {})
    for name, size in [('lingnet_bridge', 0), ('website_lingnet_bridge', 903)]:
        result = external_connection(targets[name], method=recheck_method(name))
        assert result['download_bytes'] == size


def test_simultaneous_slow_host_routes_keep_both_measurements():
    targets = external_recheck_targets(['website_api', 'public_host_api', 'lingnet_html', 'public_lingnet_api'], {})
    for name in ('website_api', 'public_host_api', 'lingnet_html', 'public_lingnet_api'):
        assert targets[name] == PUBLIC_CHECKS[name][0]


def script_body(truncated):
    yield b'export '
    if truncated:
        raise httpx.RemoteProtocolError('incomplete body')
    yield b'default 1'


@pytest.mark.parametrize('body, expected_ok, wire_bytes', [
    (lambda: script_body(False), True, len(b'export default 1')),
    (lambda: script_body(True), False, len(b'export ')),
    (lambda: iter(()), False, 0),
])
def test_javascript_get_checks_whole_body(body, expected_ok, wire_bytes):
    def respond(request):
        return httpx.Response(200, headers={'content-type': 'text/javascript'}, content=body())

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        result, _ = probe(client, 'https://example.test/entry.js', 'javascript')
    assert result['status'] == 200
    assert result['asset_path'] == '/entry.js'
    assert result['ok'] is expected_ok
    assert result['download_bytes'] == wire_bytes
    assert result['content_encoding'] == 'identity'


def test_compressed_script_timeout_rechecks_the_same_representation(monkeypatch):
    import gzip
    from subprocess import CompletedProcess
    from backend.core.services import launcher
    from scripts.runtime.site_health import external_connection

    compressed = gzip.compress(b'export default 1')
    def interrupted():
        yield compressed[:12]
        raise httpx.ReadTimeout('stalled script')

    def serve(request):
        return httpx.Response(200, headers={'content-type': 'text/javascript', 'content-encoding': 'gzip'},
                              content=interrupted())

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        negotiated = client.headers['accept-encoding']
        result, _ = probe(client, 'https://example.test/entry.js', 'javascript')
    assert (result['error'], result['content_encoding'], result['download_bytes']) == ('ReadTimeout', 'gzip', 12)

    def curl(command, **kwargs):
        assert command[command.index('--header') + 1] == 'Accept-Encoding: ' + negotiated
        return CompletedProcess(command, 0, stdout=f'200 {len(compressed)} 0 0 0 0.1 0.2')

    monkeypatch.setattr(launcher, 'run_quiet', curl)
    assert external_connection('https://example.test/entry.js', negotiated)['download_bytes'] == len(compressed)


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


@pytest.mark.parametrize('slow', [False, True])
def test_dns_comparison_only_runs_while_system_lookup_is_outstanding(monkeypatch, slow):
    import socket
    from threading import Event
    from scripts.runtime import site_health

    compared = Event()
    observation = {'configured': [{'server': '192.0.2.53', 'ipv6': {'addresses': 0, 'ms': 25}}]}

    def lookup(family):
        if slow and family == socket.AF_UNSPEC:
            assert compared.wait(4)
        return {'addresses': int(family != socket.AF_INET6), 'ms': 10}

    def compare():
        compared.set()
        return observation

    monkeypatch.setattr(site_health, 'resolve_public', lookup)
    monkeypatch.setattr(site_health, 'compare_dns_resolvers', compare)
    monkeypatch.setattr(site_health, 'probe', lambda *_: ({'ok': True, 'first_byte_ms': 1}, None))
    report = site_health.run_probe('http://127.0.0.1:8793')
    assert compared.is_set() == slow
    assert report.get('dns_during_delay') == (observation if slow else None)
    assert report['failed'] == []
