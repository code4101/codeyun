"""宿主只持有观察连接；同一运行核心跨宿主实例保留请求、ID 和事件游标。"""
import asyncio
import json
import threading
import pytest
import httpx
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request

from backend.core.runtime import lingnet_service as runtime


def test_test_process_cannot_contact_or_start_production_runtime(monkeypatch):
    monkeypatch.setenv('PYTEST_CURRENT_TEST', 'isolated-test')
    monkeypatch.setattr(runtime, 'runtime_health', lambda: pytest.fail('must not probe production port'))
    monkeypatch.setattr(runtime.subprocess, 'Popen', lambda *a, **kw: pytest.fail('must not spawn daemon'))
    with pytest.raises(RuntimeError, match='测试必须注入'):
        runtime.ensure_runtime()


def test_daemon_rejects_test_environment_before_shared_configuration(monkeypatch):
    from backend.services import lingnet_daemon
    monkeypatch.setenv('PYTEST_CURRENT_TEST', 'isolated-test')
    with pytest.raises(RuntimeError, match='测试环境禁止'):
        lingnet_daemon.main()


def test_admission_waits_for_windows_loopback_connection_refusal(monkeypatch):
    client_type = httpx.Client

    def client(*, timeout, **kwargs):
        def connect(request):
            if timeout.connect <= 2:
                raise httpx.ConnectTimeout('timed out', request=request)
            raise httpx.ConnectError('connection refused', request=request)

        return client_type(transport=httpx.MockTransport(connect), timeout=timeout, **kwargs)

    monkeypatch.setattr(runtime.httpx, 'Client', client)
    assert runtime.runtime_health(require_identity=True) is None


@pytest.mark.parametrize('status,payload', [(200, {'identity': 'foreign-instance'}), (404, {})])
def test_foreign_or_unidentified_port_never_spawns_a_competing_daemon(tmp_path, monkeypatch, status, payload):
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    monkeypatch.setattr(runtime, 'get_settings', lambda: SimpleNamespace(is_test=False, data_dir=tmp_path))
    client_type = httpx.Client
    monkeypatch.setattr(runtime.httpx, 'Client', lambda **kwargs: client_type(
        transport=httpx.MockTransport(lambda request: httpx.Response(status, json=payload))))
    monkeypatch.setattr(runtime.subprocess, 'Popen', lambda *a, **kw: pytest.fail('must not spawn a rival daemon'))
    assert runtime.runtime_health() is None
    with pytest.raises(RuntimeError, match='拒绝启动竞争进程'):
        runtime.ensure_runtime()


def test_old_protocol_routes_switch_only_admitted_operations_and_never_replay(monkeypatch):
    from fastapi.responses import JSONResponse
    from backend.core.runtime import lingnet2_service as second

    calls = []
    opened = False
    monkeypatch.setattr(second, 'release_mode', lambda: 'primary')
    monkeypatch.setattr(second, 'live_node_transport_open', lambda data: opened)
    monkeypatch.setattr(runtime, 'ensure_runtime', lambda: None)

    async def forward(request, base, *, mount='', without_body=False):
        calls.append((request.method, base, mount + request.url.path, request.url.query, await request.body()))
        return JSONResponse({'base': base}, status_code=503 if mount else 200)

    monkeypatch.setattr(runtime, 'forward_lingnet_request', forward)
    app = FastAPI()
    runtime.register_runtime_proxy(app)
    with TestClient(app) as client:
        assert client.post('/api/lingnet/messages', content=b'old').json() == {'base': runtime.BASE}
        opened = True
        for prefix in second.PEER_PREFIXES:
            requests = [('GET', 'manifest'), ('POST', 'messages'), ('POST', 'transfers'),
                        ('PUT', 'transfers/book0001/chunks/960'), ('POST', 'transfers/book0001/complete'),
                        ('DELETE', 'transfers/book0001'), ('GET', 'turns/old-task')]
            for method, suffix in requests:
                path = f'{prefix}/{suffix}'
                response = client.request(method, path + '?cursor=keep%2Fvalue', content=b'fixture')
                assert response.status_code == 503
                assert calls[-1] == (method, second.CANDIDATE_ORIGIN, second.MOUNT + path, 'cursor=keep%2Fvalue', b'fixture')
            for method, suffix in [('POST', 'exec'), ('POST', 'sessions'), ('POST', 'transfers/short/complete'),
                                   ('GET', 'admin/chat/codex/sessions')]:
                assert client.request(method, f'{prefix}/{suffix}').json() == {'base': runtime.BASE}
    assert len(calls) == 23


def test_file_reads_delegate_to_legacy_only_when_native_explicitly_chooses_it(monkeypatch):
    from fastapi.responses import JSONResponse
    from starlette.background import BackgroundTask
    from backend.core.runtime import lingnet2_service as second

    calls = []
    status = 409
    owner = 'legacy'
    monkeypatch.setattr(second, 'release_mode', lambda: 'primary')
    monkeypatch.setattr(second, 'live_node_transport_open', lambda data: True)
    monkeypatch.setattr(runtime, 'ensure_runtime', lambda: None)

    async def forward(request, base, *, mount='', without_body=False):
        calls.append((request.method, base, request.url.query, without_body))
        if not mount:
            return JSONResponse({'legacy': True})
        return JSONResponse({'native': True}, status_code=status,
                            headers={'X-LingNet-File-Share-Owner': owner},
                            background=BackgroundTask(lambda: calls.append('closed')))

    monkeypatch.setattr(runtime, 'forward_lingnet_request', forward)
    app = FastAPI()
    runtime.register_runtime_proxy(app)
    with TestClient(app) as client:
        path = '/api/device-agent/files/read?path=x%2By'
        assert client.get(path).json() == {'legacy': True}
        assert calls == [('GET', second.CANDIDATE_ORIGIN, 'path=x%2By', True), 'closed',
                         ('GET', runtime.BASE, 'path=x%2By', False)]
        calls.clear()
        assert client.post('/api/lingnet/files/pack').json() == {'native': True}
        assert calls == [('POST', second.CANDIDATE_ORIGIN, '', False), 'closed']
        status = 403
        assert client.get(path).status_code == 403
        assert calls[-2:] == [('GET', second.CANDIDATE_ORIGIN, 'path=x%2By', True), 'closed']
        status, owner = 409, 'native'
        assert client.get(path).status_code == 409
        assert calls[-2:] == [('GET', second.CANDIDATE_ORIGIN, 'path=x%2By', True), 'closed']


def test_two_host_instances_reconnect_same_core_without_replay(monkeypatch):
    calls = []
    terminal_fence = 'a' * 64
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        def log_message(self, *_): pass
        def do_POST(self):
            # httpx forwards streamed bodies as chunked requests.
            body = b''
            if self.headers.get('Transfer-Encoding') == 'chunked':
                while True:
                    size = int(self.rfile.readline().strip(), 16)
                    if not size:
                        self.rfile.readline(); break
                    body += self.rfile.read(size); self.rfile.read(2)
            else:
                body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
            calls.append((self.path, body, self.headers.get('Authorization')))
            self.reply(b'{"run_id":"original-run"}', 'application/json')
        def do_GET(self):
            calls.append((self.path, None, self.headers.get('Authorization')))
            if '/terminal-handoff/' in self.path:
                return self.reply(b'{"state":"ready","paused":true}', 'application/json',
                                  {'X-LingNet-Terminal-Fence': terminal_fence, 'Cache-Control': 'no-store'})
            self.reply(b'data: {"seq":2,"run_id":"original-run"}\n\n', 'text/event-stream')
        def reply(self, body, kind, headers=None):
            self.send_response(200); self.send_header('Content-Type', kind)
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.send_header('Content-Length', str(len(body))); self.end_headers()
            self.wfile.write(body)
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    monkeypatch.setattr(runtime, 'BASE', f'http://127.0.0.1:{server.server_port}')
    monkeypatch.setattr(runtime, 'ensure_runtime', lambda: {'pid': 123, 'mode': 'independent'})
    try:
        first = FastAPI(); runtime.register_runtime_proxy(first)
        with TestClient(first) as client:
            assert client.post('/api/lingnet/admin/chat/codex/runs', json={'prompt':'原问题'}, headers={'Authorization':'Bearer test'}).json()['run_id'] == 'original-run'
        # 旧宿主已退出；新宿主只按游标接回，不再 POST 原问题。
        second = FastAPI(); runtime.register_runtime_proxy(second)
        with TestClient(second) as client:
            response = client.get('/api/lingnet/admin/chat/codex/runs/original-run/events?after=2', headers={'Authorization':'Bearer test'})
            assert response.status_code == 200 and 'original-run' in response.text
            assert response.headers['content-type'].startswith('text/event-stream')
            proof = client.get('/api/lingnet/admin/outbox/claude-code/original/terminal-handoff/pending-item?digest=' + 'b' * 64,
                               headers={'Authorization': 'Bearer test'})
            assert proof.json() == {'state': 'ready', 'paused': True}
            assert proof.headers['X-LingNet-Terminal-Fence'] == terminal_fence
            assert proof.headers['Cache-Control'] == 'no-store'
        assert len([row for row in calls if row[1] is not None]) == 1
        assert json.loads(calls[0][1]) == {'prompt':'原问题'}
        assert calls[-2][0].endswith('?after=2')
        assert all(row[2] == 'Bearer test' for row in calls)
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=2)


def test_unavailable_core_returns_connection_error_without_retrying_submit(monkeypatch):
    def unavailable(): raise RuntimeError('not ready')
    monkeypatch.setattr(runtime, 'ensure_runtime', unavailable)
    app = FastAPI(); runtime.register_runtime_proxy(app)
    with TestClient(app) as client:
        response = client.post('/api/lingnet/admin/chat/codex/runs', json={'prompt':'保留原文'})
        assert response.status_code == 503
        assert '重连' in response.json()['detail']


def test_client_disconnect_during_forwarding_closes_upstream_without_a_server_error(monkeypatch):
    async def receive():
        return {'type': 'http.disconnect'}

    def endpoint(request):
        pytest.fail('must not deliver an incomplete request')

    upstream = httpx.AsyncClient(transport=httpx.MockTransport(endpoint))
    monkeypatch.setattr(runtime.httpx, 'AsyncClient', lambda **_: upstream)
    request = Request({'type': 'http', 'method': 'POST', 'scheme': 'http', 'headers': [],
                       'path': '/api/lingnet/admin/chat/codex/runs', 'query_string': b''}, receive)
    response = asyncio.run(runtime.forward_lingnet_request(request, 'http://127.0.0.1:8792'))
    assert response.status_code == 499
    assert upstream.is_closed
