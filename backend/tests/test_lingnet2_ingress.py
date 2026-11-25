from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import tempfile
from threading import Event, Thread
import time

import httpx
import pytest

from backend.core.temp_paths import codeyun_temp_root
from scripts.deploy.lingnet2_ingress import MOUNT, route_config
from scripts.deploy.node_web_ingress import route_config as node_web_config


SITE = '''server {
    listen 127.0.0.1:{frontend};
    location /api {
        proxy_pass http://127.0.0.1:{legacy};
    }
    location / {
        return 200 "CodeYun SPA";
    }
}
'''


@pytest.mark.parametrize('newline', ['\n', '\r\n'])
def test_lingnet2_route_round_trips_and_leaves_node_web_alone(newline):
    site = node_web_config(SITE, 18081).replace('\n', newline)
    candidate = route_config(site, 18879)
    assert route_config(candidate, 18879) == candidate
    assert route_config(candidate, 18880) == route_config(site, 18880)
    assert route_config(candidate, None) == site
    assert route_config(site, None) == site
    assert candidate.count('proxy_pass http://127.0.0.1:18879;') == 2
    assert candidate.count(newline) == candidate.count('\n')
    assert node_web_config(route_config(candidate, None).replace(newline, '\n'), None) == SITE


@pytest.mark.parametrize('port', [1, 8000, 18081, 18082, 65536])
def test_lingnet2_route_rejects_invalid_or_existing_service_ports(port):
    with pytest.raises(ValueError, match='dedicated loopback'):
        route_config(SITE, port)


def test_lingnet2_route_refuses_unowned_and_changed_blocks():
    for location in (MOUNT, f'= "{MOUNT}"', f'^~ {MOUNT}/api/', f'~ ^{MOUNT}/'):
        with pytest.raises(ValueError, match='conflicting'):
            route_config(SITE.replace('    location /api', f'    location {location} {{}}\n    location /api'), 18879)
    candidate = route_config(SITE, 18879)
    with pytest.raises(ValueError, match='Unexpected changes'):
        route_config(candidate.replace('proxy_read_timeout 120s;', 'proxy_read_timeout 30s;'), None)
    with pytest.raises(ValueError, match='markers'):
        route_config(candidate.replace('# END codeyun-lingnet2', ''), None)


@contextmanager
def _upstream(name):
    release = Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            if self.path == MOUNT:
                self.send_response(308)
                self.send_header('Location', MOUNT + '/')
                self.end_headers()
                return
            if self.path == MOUNT + '/events':
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                self.wfile.write(b'data: first\n\n')
                self.wfile.flush()
                if release.wait(5):
                    self.wfile.write(b'data: second\n\n')
                return
            headers = self.headers
            length = int(headers.get('Content-Length', '0'))
            body = self.rfile.read(length)
            self.send_response(503 if self.path == MOUNT + '/unavailable' else 200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({'upstream': name, 'path': self.path, 'host': headers.get('Host'),
                                         'origin': headers.get('Origin'), 'cookie': headers.get('Cookie'),
                                         'body_ok': body == b'X' * length, 'length': len(body)}).encode())

        do_POST = do_GET

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server.server_port, release
        finally:
            release.set()
            server.shutdown()
            worker.join()


def _loopback_ports(count):
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket()) for _ in range(count)]
        for listener in sockets:
            listener.bind(('127.0.0.1', 0))
        return tuple(listener.getsockname()[1] for listener in sockets)


def _wait_for_status(client, path, status, *, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if client.get(path).status_code == status:
                return
        except (httpx.ConnectError, httpx.ReadError, httpx.RemoteProtocolError, httpx.TimeoutException):
            pass
        time.sleep(.05)
    pytest.fail(f'{path} did not return {status}')


@contextmanager
def _frp_tunnel(root, target, flags):
    bin_dir = os.environ.get('CODEYUN_TEST_FRP_BIN')
    suffix = '.exe' if os.name == 'nt' else ''
    frpc, frps = (shutil.which(binary + suffix, path=bin_dir) for binary in ('frpc', 'frps'))
    if not (frpc and frps):
        pytest.skip('Set CODEYUN_TEST_FRP_BIN to test the real FRP tunnel')
    control, visitor = _loopback_ports(2)
    token, key = secrets.token_urlsafe(24), secrets.token_urlsafe(32)
    env = dict(os.environ, FRP_SERVER_ADDR='127.0.0.1', FRP_SERVER_PORT=str(control), FRP_AUTH_TOKEN=token,
               CODEYUN_LINGNET2_STCP_KEY=key, CODEYUN_LINGNET2_LOCAL_PORT=str(target),
               CODEYUN_LINGNET2_VISITOR_PORT=str(visitor))
    config = root / 'frps.toml'
    config.write_text(f'bindAddr = "127.0.0.1"\nbindPort = {control}\nproxyBindAddr = "127.0.0.1"\n'
                      f'auth.method = "token"\nauth.token = "{token}"\n', encoding='utf-8')
    templates = Path(__file__).resolve().parents[2] / 'scripts' / 'deploy' / 'lingnet2-tunnel'
    options = dict(cwd=root, env=env, **flags)

    def stop(process):
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)

    def start(stack, command, name):
        output = stack.enter_context((root / (name + '.log')).open('wb'))
        process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT, **options)
        stack.callback(stop, process)
        return process

    with ExitStack() as stack:
        start(stack, [frps, '-c', str(config)], 'frps')
        for side in ('mf', 'yun'):
            path = str(templates / (side + '.toml'))
            verify_command = [frpc, 'verify', '-c', path]
            verify = subprocess.run(verify_command, capture_output=True, text=True, timeout=10, **options)
            assert verify.returncode == 0, verify.stderr
            for variable in ('FRP_AUTH_TOKEN', 'CODEYUN_LINGNET2_STCP_KEY'):
                empty = dict(options, env=dict(env, **{variable: ''}))
                reject = subprocess.run(verify_command, capture_output=True, text=True, timeout=10, **empty)
                assert reject.returncode != 0, f'{side} accepted empty {variable}'
            process = start(stack, [frpc, '-c', path], side)
        with httpx.Client(base_url=f'http://127.0.0.1:{visitor}', timeout=2, trust_env=False) as client:
            _wait_for_status(client, MOUNT, 308)
        yield visitor, lambda: stop(process)


@pytest.mark.parametrize('via_frp', [False, True], ids=['direct', 'stcp'])
def test_isolated_nginx_mount_streams_and_rolls_back(via_frp):
    nginx = os.environ.get('CODEYUN_TEST_NGINX') or shutil.which('nginx')
    if not nginx:
        pytest.skip('Set CODEYUN_TEST_NGINX to test the real Nginx ingress')
    flags = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    frontend, = _loopback_ports(1)

    with (_upstream('legacy') as (legacy, _), _upstream('lingnet2') as (target, release),
          tempfile.TemporaryDirectory(prefix='test-lingnet2-ingress-', dir=codeyun_temp_root()) as tmp,
          ExitStack() as stack,
          httpx.Client(base_url=f'http://127.0.0.1:{frontend}', timeout=3, trust_env=False) as client):
        root = Path(tmp)
        if via_frp:
            target, stop_visitor = stack.enter_context(_frp_tunnel(root, target, flags))
        (root / 'logs').mkdir()
        (root / 'temp').mkdir()
        command = [nginx, '-p', root.as_posix() + '/', '-c', 'nginx.conf']
        options = dict(cwd=root, capture_output=True, text=True, timeout=10, **flags)
        site = SITE.replace('{frontend}', str(frontend)).replace('{legacy}', str(legacy))

        def stage(content):
            config = 'daemon off;\nerror_log logs/error.log;\nevents {}\nhttp {\n' + content + '\n}\n'
            (root / 'nginx.conf.next').write_text(config, encoding='utf-8')
            (root / 'nginx.conf.next').replace(root / 'nginx.conf')
            result = subprocess.run(command + ['-t'], **options)
            assert result.returncode == 0, result.stderr

        stage(site)
        with (root / 'nginx-output.log').open('wb') as output:
            proc = subprocess.Popen(command, cwd=root, stdout=output, stderr=output, **flags)
        try:
            _wait_for_status(client, MOUNT, 200)
            candidate = route_config(site, target)
            stage(candidate)
            reload_result = subprocess.run(command + ['-s', 'reload'], **options)
            assert reload_result.returncode == 0, reload_result.stderr
            _wait_for_status(client, MOUNT, 308)
            assert client.get(MOUNT).headers['location'] == MOUNT + '/'
            assert client.get(MOUNT + '-other').text == 'CodeYun SPA'
            for prefix in ('lingnet', 'device-agent'):
                assert client.get(f'/api/{prefix}/manifest').json()['upstream'] == 'legacy'
            path = MOUNT + '/api/session?proof=a%2Fb'
            body = b'X' * (1024 * 1024 + 1)
            response = client.post(path, content=body, headers={'Origin': 'https://fixture.invalid', 'Cookie': 'session=demo'})
            assert response.json() == {'upstream': 'lingnet2', 'path': path, 'host': f'127.0.0.1:{target}',
                                       'origin': 'https://fixture.invalid', 'cookie': 'session=demo',
                                       'body_ok': True, 'length': len(body)}
            assert client.get(MOUNT + '/unavailable').status_code == 503
            with client.stream('GET', MOUNT + '/events') as response:
                assert response.headers['content-type'] == 'text/event-stream'
                lines = (line for line in response.iter_lines() if line)
                assert next(lines) == 'data: first'
                release.set()
                assert list(lines) == ['data: second']

            if via_frp:
                stop_visitor()
                assert client.post(path, content=b'X').status_code == 502
                assert client.get('/api/device-agent/manifest').json()['upstream'] == 'legacy'

            rolled_back = route_config(candidate, None)
            assert rolled_back == site
            stage(rolled_back)
            reload_result = subprocess.run(command + ['-s', 'reload'], **options)
            assert reload_result.returncode == 0, reload_result.stderr
            _wait_for_status(client, MOUNT, 200)
            assert client.get(path).text == 'CodeYun SPA'
            assert client.get('/api/lingnet/manifest').json()['upstream'] == 'legacy'
        finally:
            if proc.poll() is None:
                subprocess.run(command + ['-s', 'stop'], **options)
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
