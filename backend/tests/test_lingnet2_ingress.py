from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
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
import tomllib

import httpx
import pytest

from scripts.deploy.lingnet2_ingress import MOUNT, production_route_config, route_config
from scripts.deploy import lingnet2_web
from scripts.deploy.lingnet2_web import route_config as web_routes
from scripts.deploy.node_web_ingress import route_config as node_web_config


ROOT = Path(__file__).resolve().parents[2]
FRP_TEMPLATES = ROOT / 'scripts' / 'deploy' / 'lingnet2-tunnel'
PROCESS_FLAGS = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
CANONICAL = '/cluster/lingnet'
BRIDGE = MOUNT + '/host-preview.js'
EVENTS = MOUNT + '/api/events'
SPA = 'return 200 "CodeYun SPA";'

SITE = '''server {
    listen 127.0.0.1:{frontend};
    location /api {
        proxy_pass http://127.0.0.1:{legacy};
    }
    location / {
        {spa}
    }
}
'''.replace('{spa}', SPA)


def test_lingnet2_web_publish_changes_only_static_routes_and_can_be_reversed():
    original = SITE.replace('{frontend}', '8080').replace('{legacy}', '8000')
    first = web_routes(original, 'a' * 64)
    second = web_routes(first, 'b' * 64)
    assert web_routes(second, None) == original
    assert first != second
    assert 'location = /api/lingnet2/ {' in second
    assert '"/api/lingnet2/api/' not in second
    assert 'try_files $uri @codeyun_lingnet2_sealed_asset;' in second
    assert first.count('location /api {') == 1


def test_production_origin_keeps_node_slots_and_the_independent_web_release():
    original = SITE.replace('{frontend}', '8080').replace('{legacy}', '8000')
    node_gateway = node_web_config(original, 18082)
    direct = production_route_config(node_gateway, True)
    assert production_route_config(direct, True) == direct
    assert production_route_config(direct, False) == node_gateway
    assert production_route_config(node_web_config(direct, 18081), False) == node_web_config(original, 18081)
    for location in ('= /api/lingnet2', '/api/lingnet2/', '= /api/lingnet-host/release'):
        target = direct.split(f'location {location} {{', 1)[1].split('}', 1)[0]
        assert 'proxy_pass http://127.0.0.1:8000;' in target
        assert 'proxy_next_upstream off;' in target
        assert 'proxy_buffering off;' in target
    assert 'location ^~ /api/lingnet2/' not in direct
    web = web_routes(direct, 'a' * 64)
    assert web_routes(production_route_config(web_routes(node_gateway, 'a' * 64), True), None) == direct
    assert web_routes(web, None) == direct
    with pytest.raises(ValueError, match='conflicting LingNet2 origin'):
        production_route_config(node_gateway + '\nlocation ^~ /api/lingnet2/ {}\n', True)


def test_web_public_verification_retries_connection_failures_but_not_auth_denials(monkeypatch):
    outcomes = iter([httpx.ReadTimeout('temporary'), httpx.Response(503), httpx.Response(200), httpx.Response(401)])
    delays = []

    def respond(_):
        result = next(outcomes)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(lingnet2_web, 'sleep', delays.append)
    with httpx.Client(base_url='https://fixture.test', transport=httpx.MockTransport(respond)) as client:
        assert lingnet2_web.read_public(client, '/page').status_code == 200
        assert lingnet2_web.read_public(client, '/overview').status_code == 401
    assert delays == [1, 2]


def _process_env(root):
    env = {key: os.environ[key] for key in ('PATH', 'PATHEXT', 'SYSTEMROOT', 'WINDIR') if key in os.environ}
    return dict(env, TEMP=str(root), TMP=str(root), TMPDIR=str(root))


@dataclass(frozen=True)
class HostPackage:
    root: Path
    index: bytes
    assets: tuple[str, str]


def _host_package(root, route):
    manifest = json.loads((root / '.vite' / 'manifest.json').read_bytes())
    entry = manifest['index.html']['file']
    index = (root / 'index.html').read_bytes()
    assert f'src="/{entry}"'.encode() in index
    assert b'/@vite/client' not in index
    reachable = {'index.html'}
    pending = ['index.html']
    while pending:
        chunk = manifest[pending.pop()]
        for dependency in chunk.get('imports', []) + chunk.get('dynamicImports', []):
            if dependency not in reachable:
                reachable.add(dependency)
                pending.append(dependency)
    routes = {name: f'src/plugins/modules/lingnet/{name}.tsx' for name in ('route', 'preview')}
    assert reachable.intersection(routes.values()) == {routes[route]}
    route_asset = manifest[routes[route]]['file']
    assert (BRIDGE.encode() in (root / route_asset).read_bytes()) == (route == 'preview')
    return HostPackage(root, index, (entry, route_asset))


@pytest.fixture(scope='module')
def host_packages(tmp_path_factory):
    frontend = os.environ.get('CODEYUN_TEST_HOST_FRONTEND')
    if not frontend:
        pytest.skip('Set CODEYUN_TEST_HOST_FRONTEND to build both CodeYun packages offline')
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is required to build both CodeYun packages offline')
    with tempfile.TemporaryDirectory(prefix='host-packages-', dir=tmp_path_factory.getbasetemp()) as tmp:
        root = Path(tmp)
        builder = ROOT / 'scripts' / 'deploy' / 'build_lingnet2_ingress_fixture.mjs'
        source = str(Path(frontend).resolve(strict=True))
        for mode in ('production', 'lingnet2-release'):
            subprocess.run([node, str(builder), source, mode], cwd=root, env=_process_env(root),
                           timeout=600, check=True, **PROCESS_FLAGS)
        yield _host_package(root / 'production', 'route'), _host_package(root / 'lingnet2-release', 'preview')


def _package_site(site, package):
    return site.replace('    location / {', f'''    root "{package.root.as_posix()}";
    index index.html;
    location ^~ /assets/ {{
        try_files $uri =404;
    }}
    location / {{''').replace(SPA, 'try_files $uri /index.html;')


def _ingress_sites(site, target, packages):
    installed, release = (_package_site(site, package) for package in packages) if packages else (site, site)
    cutover = route_config(release, target)
    rollback = route_config(cutover, None)
    if packages:
        rollback = rollback.replace(f'root "{packages[1].root.as_posix()}";', f'root "{packages[0].root.as_posix()}";')
    assert rollback == installed
    return installed, cutover, rollback


def test_packaged_ingress_config_switches_entry_and_rolls_back(host_packages):
    original, release = host_packages
    assert original.index != release.index
    assert original.assets[0] != release.assets[0]
    site = SITE.replace('{frontend}', '18878').replace('{legacy}', '18879')
    installed, cutover, rollback = _ingress_sites(site, 18880, host_packages)
    assert f'root "{original.root.as_posix()}";' in installed
    assert rollback == installed
    assert f'root "{release.root.as_posix()}";' in cutover
    assert cutover.count('proxy_pass http://127.0.0.1:18880;') == 2
    assert f'location = {MOUNT} {{' in cutover
    assert f'location ^~ {MOUNT}/ {{' in cutover
    assert 'proxy_buffering off;' in cutover
    assert 'try_files $uri /index.html;' in cutover
    assert 'proxy_pass http://127.0.0.1:18879;' in cutover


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
            if self.path == BRIDGE:
                self.send_response(200)
                self.send_header('Content-Type', 'application/javascript')
                self.end_headers()
                self.wfile.write(b'export const fixture = "lingnet2";')
                return
            if self.path == EVENTS:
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


def _frp_binaries():
    bin_dir = os.environ.get('CODEYUN_TEST_FRP_BIN')
    suffix = '.exe' if os.name == 'nt' else ''
    return tuple(shutil.which(binary + suffix, path=bin_dir) for binary in ('frpc', 'frps'))


def _frp_env(control, visitor, target, token, key):
    return {'FRP_SERVER_ADDR': '127.0.0.1', 'FRP_SERVER_PORT': str(control), 'FRP_AUTH_TOKEN': token,
            'CODEYUN_LINGNET2_STCP_KEY': key, 'CODEYUN_LINGNET2_LOCAL_PORT': str(target),
            'CODEYUN_LINGNET2_VISITOR_PORT': str(visitor)}


def test_frp_templates_route_stcp_over_loopback():
    control, visitor, target = 18882, 18880, 18881
    env = _frp_env(control, visitor, target, 'fixture-token', 'fixture-key')

    def read(side):
        # Substitute this fixture's nonempty values into the checked-in template.
        # Real frpc verify still checks template evaluation and empty-value rejection.
        text = (FRP_TEMPLATES / f'{side}.toml').read_text(encoding='utf-8')
        for key, value in env.items():
            plain = '{{ .Envs.' + key + ' }}'
            quoted = '{{ printf "%q" .Envs.' + key + ' }}'
            required = '{{ if .Envs.' + key + ' }}' + quoted + '{{ else }}missing_required_' + key + '{{ end }}'
            text = text.replace(required, json.dumps(value)).replace(quoted, json.dumps(value)).replace(plain, value)
        return tomllib.loads(text)

    mf, yun = read('mf'), read('yun')
    for side in (mf, yun):
        assert (side['serverAddr'], side['serverPort']) == ('127.0.0.1', control)
        assert side['auth'] == {'method': 'token', 'token': env['FRP_AUTH_TOKEN']}
    proxy, = mf['proxies']
    endpoint, = yun['visitors']
    assert proxy['type'] == endpoint['type'] == 'stcp'
    assert proxy['name'] == endpoint['serverName']
    assert proxy['secretKey'] == endpoint['secretKey'] == env['CODEYUN_LINGNET2_STCP_KEY']
    assert (proxy['localIP'], proxy['localPort']) == ('127.0.0.1', target)
    assert (endpoint['bindAddr'], endpoint['bindPort']) == ('127.0.0.1', visitor)


@contextmanager
def _frp_tunnel(root, target, binaries):
    frpc, frps = binaries
    control, visitor = _loopback_ports(2)
    token, key = secrets.token_urlsafe(24), secrets.token_urlsafe(32)
    env = _process_env(root) | _frp_env(control, visitor, target, token, key)
    config = root / 'frps.toml'
    config.write_text(f'bindAddr = "127.0.0.1"\nbindPort = {control}\nproxyBindAddr = "127.0.0.1"\n'
                      f'auth.method = "token"\nauth.token = "{token}"\n', encoding='utf-8')
    options = dict(cwd=root, env=env, **PROCESS_FLAGS)

    def stop(process):
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

    def start(stack, command, name):
        output = stack.enter_context((root / (name + '.log')).open('wb'))
        process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT, **options)
        stack.callback(stop, process)
        return process

    with ExitStack() as stack:
        start(stack, [frps, '-c', str(config)], 'frps')
        for side in ('mf', 'yun'):
            path = str(FRP_TEMPLATES / (side + '.toml'))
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


def _assert_entry(client, package):
    response = client.get(CANONICAL)
    assert response.status_code == 200
    assert response.headers['content-type'].startswith('text/html')
    assert response.content == package.index
    for asset in package.assets:
        response = client.get('/' + asset)
        assert response.status_code == 200
        assert response.headers['content-type'].startswith('application/javascript')
        assert response.content == (package.root / asset).read_bytes()


@pytest.mark.parametrize(('via_frp', 'packaged'),
                         [(False, False), (True, False), (False, True), (True, True)],
                         ids=['direct', 'stcp', 'packaged-direct', 'packaged-stcp'])
def test_isolated_nginx_mount_streams_and_rolls_back(via_frp, packaged, tmp_path, request):
    nginx = shutil.which(os.environ.get('CODEYUN_TEST_NGINX') or 'nginx')
    frp = _frp_binaries() if via_frp else ()
    missing = []
    if not nginx:
        missing.append('Nginx (CODEYUN_TEST_NGINX)')
    if via_frp and not all(frp):
        missing.append('frpc/frps (CODEYUN_TEST_FRP_BIN)')
    if missing:
        pytest.skip('Missing ' + ' and '.join(missing))
    packages = request.getfixturevalue('host_packages') if packaged else None
    frontend, = _loopback_ports(1)

    with (_upstream('legacy') as (legacy, _), _upstream('lingnet2') as (target, release),
          ExitStack() as stack,
          httpx.Client(base_url=f'http://127.0.0.1:{frontend}', timeout=3, trust_env=False,
                       limits=httpx.Limits(max_keepalive_connections=0)) as client):
        root = tmp_path
        if via_frp:
            target, stop_visitor = stack.enter_context(_frp_tunnel(root, target, frp))
        (root / 'logs').mkdir()
        (root / 'temp').mkdir()
        command = [nginx, '-p', root.as_posix() + '/', '-c', 'nginx.conf', '-e', 'stderr']
        process_options = dict(cwd=root, env=_process_env(root), **PROCESS_FLAGS)
        options = dict(**process_options, capture_output=True, text=True, timeout=10)
        site = SITE.replace('{frontend}', str(frontend)).replace('{legacy}', str(legacy))
        installed, candidate, rolled_back = _ingress_sites(site, target, packages)
        temp_paths = ''.join(f'{kind}_temp_path temp/{kind};\n'
                             for kind in ('client_body', 'proxy', 'fastcgi', 'uwsgi', 'scgi'))
        prefix = ('daemon off;\npid logs/nginx.pid;\nerror_log logs/error.log;\nevents {}\nhttp {\n'
                  'access_log off;\ntypes { text/html html; application/javascript js; }\n' + temp_paths)

        def stage(content):
            config = prefix + content + '\n}\n'
            (root / 'nginx.conf.next').write_text(config, encoding='utf-8')
            (root / 'nginx.conf.next').replace(root / 'nginx.conf')
            result = subprocess.run(command + ['-t'], **options)
            assert result.returncode == 0, result.stderr

        def reload(content):
            stage(content)
            result = subprocess.run(command + ['-s', 'reload'], **options)
            assert result.returncode == 0, result.stderr

        def check_fallback(path, package=None):
            response = client.get(path)
            assert response.status_code == 200
            assert response.content == (package.index if package else b'CodeYun SPA')

        stage(installed)
        with (root / 'nginx-output.log').open('wb') as output:
            proc = subprocess.Popen(command, stdout=output, stderr=output, **process_options)
        try:
            _wait_for_status(client, MOUNT, 200)
            if packages:
                _assert_entry(client, packages[0])
                check_fallback(BRIDGE, packages[0])
            reload(candidate)
            _wait_for_status(client, MOUNT, 308)
            assert client.get(MOUNT).headers['location'] == MOUNT + '/'
            check_fallback(MOUNT + '-other', packages[1] if packages else None)
            if packages:
                _assert_entry(client, packages[1])
                bridge = client.get(BRIDGE)
                assert bridge.status_code == 200
                assert bridge.headers['content-type'] == 'application/javascript'
                assert bridge.text == 'export const fixture = "lingnet2";'
            for namespace in ('lingnet', 'device-agent'):
                assert client.get(f'/api/{namespace}/manifest').json()['upstream'] == 'legacy'
            path = MOUNT + '/api/session?proof=a%2Fb'
            body = b'X' * (1024 * 1024 + 1)
            response = client.post(path, content=body, headers={'Origin': 'https://fixture.invalid', 'Cookie': 'session=demo'})
            assert response.json() == {'upstream': 'lingnet2', 'path': path, 'host': f'127.0.0.1:{target}',
                                       'origin': 'https://fixture.invalid', 'cookie': 'session=demo',
                                       'body_ok': True, 'length': len(body)}
            assert client.get(MOUNT + '/unavailable').status_code == 503
            with client.stream('GET', EVENTS) as response:
                assert response.status_code == 200
                assert response.headers['content-type'] == 'text/event-stream'
                lines = response.iter_lines()
                assert next(lines) == 'data: first'
                assert next(lines) == ''
                release.set()
                assert list(lines) == ['data: second', '']

            if via_frp:
                stop_visitor()
                assert client.post(path, content=b'X').status_code == 502
                assert client.get('/api/device-agent/manifest').json()['upstream'] == 'legacy'
                if packages:
                    assert client.get(EVENTS).status_code == 502
                    _assert_entry(client, packages[1])

            reload(rolled_back)
            _wait_for_status(client, MOUNT, 200)
            check_fallback(path, packages[0] if packages else None)
            if packages:
                _assert_entry(client, packages[0])
                check_fallback(EVENTS, packages[0])
                assert client.get('/' + packages[1].assets[1]).status_code == 404
            assert client.get('/api/lingnet/manifest').json()['upstream'] == 'legacy'
        finally:
            if proc.poll() is None:
                try:
                    subprocess.run(command + ['-s', 'stop'], **options)
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
