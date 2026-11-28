from __future__ import annotations

import json
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import httpx

from backend.core.access import auth
from backend.plugins.modules import lingnet as plugin
from backend.core.runtime import lingnet_service as runtime
from backend.core.runtime.lingnet2_peer_auth import shared_peer_verifier


def test_lingnet_host_preserves_codeyun_identity_and_peer_auth(monkeypatch) -> None:
    def validate(token):
        if token != "device-token":
            raise HTTPException(status_code=401, detail="Invalid authentication token")

    monkeypatch.setattr('backend.core.devices.device.get_device_id', lambda: 'codeyun-device')
    monkeypatch.setattr(plugin, "_legacy_device_agent_config", lambda: {"enabled": True, "display_name": "旧节点名"})
    monkeypatch.setattr(auth, "validate_api_token_value", validate)

    host = plugin.CodeYunHost()
    assert host.node_id() == 'codeyun-device'
    assert host.node_defaults()['display_name'] == '旧节点名'
    assert host.verify_peer_token('device-token') is True
    assert host.verify_peer_token('wrong') is False


def test_lingnet2_peer_verifier_uses_live_codeyun_device_auth(monkeypatch) -> None:
    current = 'first-device-token'
    calls = []

    def validate(token):
        calls.append(token)
        if token == 'unavailable':
            raise RuntimeError()
        if token != current:
            raise HTTPException(401, 'Invalid authentication token')

    monkeypatch.setattr(auth, 'validate_api_token_value', validate)
    with shared_peer_verifier(plugin.CodeYunHost().verify_peer_token) as settings, httpx.Client(trust_env=False) as client:
        url = settings['LINGNET2_HOST_PEER_VERIFY_URL']
        headers = {'Authorization': 'Bearer ' + settings['LINGNET2_HOST_PEER_VERIFY_TOKEN']}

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
    monkeypatch.setattr(runtime, 'ensure_runtime', lambda: {'pid': 123, 'mode': 'isolated-test'})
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
        '/api/device-agent/manifest', '/api/lingnet/manifest', '/api/lingnet/admin/node']
