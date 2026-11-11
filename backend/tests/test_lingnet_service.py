"""宿主只持有观察连接；同一运行核心跨宿主实例保留请求、ID 和事件游标。"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.core.runtime import lingnet_service as runtime


def test_two_host_instances_reconnect_same_core_without_replay(monkeypatch):
    calls = []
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
            self.reply(b'data: {"seq":2,"run_id":"original-run"}\n\n', 'text/event-stream')
        def reply(self, body, kind):
            self.send_response(200); self.send_header('Content-Type', kind)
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
        assert len([row for row in calls if row[1] is not None]) == 1
        assert json.loads(calls[0][1]) == {'prompt':'原问题'}
        assert calls[-1][0].endswith('?after=2')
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
