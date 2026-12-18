from __future__ import annotations

import json

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import httpcore
import httpx

from backend.core.access import auth
from backend.plugins.modules import lingnet as plugin
from backend.core.runtime import lingnet_service as runtime
from backend.core.runtime.lingnet_peer_auth import shared_peer_verifier


def test_lingnet_read_connects_after_listener_restarts_but_submission_is_single_shot(monkeypatch) -> None:
    attempts = []

    async def connect(_backend, host, port, **kwargs):
        attempts.append((host, port))
        if len(attempts) == 1:
            raise httpcore.ConnectError('listener restarting')
        return httpcore.AsyncMockStream([b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok'])

    monkeypatch.setattr(httpcore.AnyIOBackend, 'connect_tcp', connect)
    app = FastAPI()
    runtime.register(app)
    with TestClient(app) as client:
        assert client.get('/lingnet/api/sidebar-output').text == 'ok'
        assert attempts == [('127.0.0.1', 8793)] * 2
        attempts.clear()
        assert client.post('/lingnet/api/submissions', json={'text': 'hello'}).status_code == 503
        assert attempts == [('127.0.0.1', 8793)]


def test_lingnet_peer_verifier_uses_live_codeyun_device_auth(monkeypatch) -> None:
    current = 'first-device-token'
    calls = []

    def validate(token):
        calls.append(token)
        if token == 'unavailable':
            raise RuntimeError()
        if token != current:
            raise HTTPException(401, 'Invalid authentication token')

    monkeypatch.setattr(auth, 'validate_api_token_value', validate)
    with shared_peer_verifier(plugin.verify_peer_token) as settings, httpx.Client(trust_env=False) as client:
        url = settings['LINGNET_HOST_PEER_VERIFY_URL']
        headers = {'Authorization': 'Bearer ' + settings['LINGNET_HOST_PEER_VERIFY_TOKEN']}

        def status(value):
            reply = client.get(url, headers={**headers, 'X-Device-Token': value})
            assert reply.content == b'' and reply.headers.get('cache-control') == 'no-store'
            return reply.status_code

        assert client.get(url, headers={'X-Device-Token': current}).status_code == 403
        assert client.get(url + '?token=' + current, headers=headers).status_code == 404
        assert calls == []
        assert status(current) == 204
        current = 'second-device-token'
        assert status('first-device-token') == 401
        assert status(current) == 204
        assert status('unavailable') == 503
        assert status('x' * 513) == 401
        assert calls == ['first-device-token', 'first-device-token', 'second-device-token', 'unavailable']


def test_lingnet_plugin_registers_both_proxy_prefixes_without_real_runtime(monkeypatch) -> None:
    calls = []
    class Stream(httpx.AsyncByteStream):
        def __init__(self, payload):
            self.payload = json.dumps(payload).encode()
        async def __aiter__(self):
            yield self.payload
    def upstream(request):
        calls.append(request)
        if request.url.path.endswith('/admin/node') or request.headers.get('x-device-token') != 'device-token':
            return httpx.Response(401, stream=Stream({'detail': 'Unauthorized'}))
        return httpx.Response(200, stream=Stream({'device_id': 'codeyun-device', 'enabled': True, 'display_name': '旧节点名'}))
    client_type = httpx.AsyncClient
    monkeypatch.setattr(runtime.httpx, 'AsyncClient',
                        lambda **kwargs: client_type(transport=httpx.MockTransport(upstream)))
    app = FastAPI()
    plugin.register(app)
    client = TestClient(app)

    # 微信中转与其他设备沿用 /api/device-agent + CodeYun 设备 token。
    manifest = client.get("/api/device-agent/manifest", headers={"X-Device-Token": "device-token"}).json()
    assert manifest["device_id"] == "codeyun-device"
    assert manifest["enabled"] is True and manifest["display_name"] == "旧节点名"
    assert client.get("/api/lingnet/manifest", headers={"X-Device-Token": "wrong"}).status_code == 401
    # 管理接口走 CodeYun 管理员登录。
    assert client.get("/api/lingnet/admin/node").status_code == 401
    assert [request.url.path for request in calls] == [
        '/lingnet/api/device-agent/manifest', '/lingnet/api/lingnet/manifest', '/lingnet/api/lingnet/admin/node']


def test_lingnet_proxy_maps_loopback_dev_origin_to_host_binding(monkeypatch) -> None:
    calls = []

    class Stream(httpx.AsyncByteStream):
        def __init__(self, payload):
            self.payload = json.dumps(payload).encode()

        async def __aiter__(self):
            yield self.payload

    def upstream(request):
        calls.append(request)
        return httpx.Response(200, stream=Stream({'ok': True}))

    client_type = httpx.AsyncClient
    monkeypatch.setattr(runtime.httpx, 'AsyncClient',
                        lambda **kwargs: client_type(transport=httpx.MockTransport(upstream)))
    app = FastAPI()
    runtime.register(app)
    client = TestClient(app)

    assert client.get('/lingnet/host-preview.js',
                      headers={'Origin': 'http://localhost:5173'}).status_code == 200
    assert client.post('/lingnet/api/host-session',
                       headers={'Origin': 'http://127.0.0.1:5173'}).status_code == 200
    assert client.get('/lingnet/host-preview.js',
                      headers={'Origin': 'https://untrusted.example'}).status_code == 200
    assert client.get('/lingnet/api/health').status_code == 200

    production_origin = runtime.PRODUCTION_BINDING['origin']
    assert [request.headers.get('origin') for request in calls] == [
        production_origin, production_origin, 'https://untrusted.example', None,
    ]
