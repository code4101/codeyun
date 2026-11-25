from __future__ import annotations

import json
import os
from pathlib import Path
from queue import Queue
import shutil
from subprocess import PIPE
from threading import Thread

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
import pytest
import requests

from backend.api.routes.guigubahuang.guigubahuang import router
from backend.core.services.launcher import popen_service, run_quiet


def test_node_web_serves_the_existing_guide_over_http():
    node = shutil.which('node')
    if node is None:
        pytest.skip('Node.js 22.18+ is required')
    version = run_quiet([node, '--version'], capture_output=True, text=True, check=True).stdout.strip()
    if tuple(map(int, version.removeprefix('v').split('.')[:2])) < (22, 18):
        pytest.skip('Node.js 22.18+ is required')

    entry = Path(__file__).resolve().parents[1] / 'services/web/server.mts'
    from scripts.deploy.node_web_release import release_content

    revision, _ = release_content(entry.parents[3])
    path = '/api/guigubahuang/guide'
    app = FastAPI()
    allow = 'http://127.0.0.1:5173'
    app.add_middleware(CORSMiddleware, allow_origins=[allow], allow_credentials=True, allow_methods=['*'], allow_headers=['*'])
    app.include_router(router, prefix='/api/guigubahuang')

    env = {**os.environ, 'CODEYUN_WEB_CORS': json.dumps({'origins': [allow]})}
    with popen_service([node, str(entry), '0', '--owned'], stdin=PIPE, stdout=PIPE, env=env,
                       text=True, encoding='utf-8') as process:
        try:
            ready: Queue[str] = Queue(maxsize=1)
            assert process.stdout is not None
            Thread(target=lambda: ready.put(process.stdout.readline()), daemon=True).start()
            port = json.loads(ready.get(timeout=5))['port']
            origin = f'http://127.0.0.1:{port}'

            with TestClient(app) as baseline, requests.Session() as client:
                client.trust_env = False
                health = client.get(origin + '/health', timeout=3)
                assert health.status_code == 200
                assert health.json() == {'service': 'codeyun-web', 'status': 'ok'}
                assert health.headers['X-CodeYun-Web-Runtime'] == 'nodejs'
                assert health.headers['X-CodeYun-Web-Revision'] == revision

                cases = [
                    ('GET', path),
                    ('GET', path + '?unused=1'),
                    ('GET', '/api/guigubahuang%2Fguide'),
                    ('POST', path),
                    ('OPTIONS', path),
                    ('HEAD', path),
                    ('GET', path + '/missing'),
                ]
                for method, route in cases:
                    expected = baseline.request(method, route)
                    actual = client.request(method, origin + route, timeout=3)
                    assert actual.status_code == expected.status_code, (method, route)
                    assert actual.headers['Content-Type'] == expected.headers['Content-Type']
                    assert actual.headers.get('Allow') == expected.headers.get('Allow')
                    assert actual.headers.get('X-CodeYun-Web-Revision') == revision
                    if method == 'HEAD':
                        assert actual.content == expected.content == b''
                    else:
                        assert actual.json() == expected.json()

                redirect = client.get(origin + path + '/?unused=1', timeout=3, allow_redirects=False)
                assert redirect.status_code == 307
                assert redirect.headers['Location'] == path + '?unused=1'
                for method, headers in [
                    ('GET', {'Origin': allow}),
                    ('GET', {'Origin': 'https://denied.invalid'}),
                    ('OPTIONS', {'Origin': allow, 'Access-Control-Request-Method': 'GET', 'Access-Control-Request-Headers': 'x-example'}),
                    ('OPTIONS', {'Origin': 'https://denied.invalid', 'Access-Control-Request-Method': 'TRACE'}),
                    ('OPTIONS', {'Origin': allow, 'Access-Control-Request-Method': 'GET', 'Access-Control-Request-Private-Network': 'true'}),
                ]:
                    expected = baseline.request(method, path, headers=headers)
                    actual = client.request(method, origin + path, headers=headers, timeout=3)
                    assert actual.status_code == expected.status_code
                    assert actual.content == expected.content
                    for header in ('Access-Control-Allow-Origin', 'Access-Control-Allow-Credentials', 'Access-Control-Allow-Methods',
                                   'Access-Control-Max-Age', 'Access-Control-Allow-Headers', 'Vary'):
                        assert actual.headers.get(header) == expected.headers.get(header)
            assert process.stdin is not None
            process.stdin.close()
            assert process.wait(timeout=5) == 0
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
