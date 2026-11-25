from __future__ import annotations

from email.parser import BytesParser
from email.policy import default as email_policy
import json
import os
from pathlib import Path
from queue import Queue
import shutil
from subprocess import PIPE
from threading import Thread
from typing import get_args

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
import requests

from backend.api.routes.mystia.mystia import PROJECTION_HEADER, router
from backend.core.mystia import catalog
from backend.core.services.launcher import popen_service, run_quiet


def test_node_web_serves_mystia_catalog_with_fastapi_contract(tmp_path, monkeypatch):
    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js 22.18+ is required')
    version = run_quiet([node, '--version'], capture_output=True, text=True, check=True).stdout.strip()
    if tuple(map(int, version.removeprefix('v').split('.')[:2])) < (22, 18):
        pytest.skip('Node.js 22.18+ is required')

    snapshot_path = tmp_path / '东方夜雀食堂图鉴.json'
    snapshot = {
        'schema_version': catalog.CATALOG_VERSION,
        'stats': {'foods': 3},
        'source': {'tag': 'fixture'},
        'foods': [
            {'id': 1, 'name': '赤', 'rate': 1.0},
            {'id': 2, 'name': '赤', 'rate': 1},
            {'id': 3, 'name': '蓝', 'rate': 2.0},
        ],
    }

    def write_snapshot():
        snapshot_path.write_text(json.dumps(snapshot, ensure_ascii=False), encoding='utf-8')

    write_snapshot()
    monkeypatch.setattr(catalog, 'CATALOG_PATH', snapshot_path)
    monkeypatch.setattr(catalog, 'DEFAULT_ANALYSIS_ROOT', tmp_path)
    monkeypatch.setenv('CODEYUN_MYSTIA_CATALOG_NODE_ENABLED', '0')
    (tmp_path / 'image.txt').write_bytes(b'asset')
    image = tmp_path / '图片.png'
    image.write_bytes(b'\x89PNG\r\n\x1a\n' + bytes(range(64)))
    stamp = 1795593669123456700
    os.utime(image, ns=(stamp, stamp))
    app = FastAPI()
    app.include_router(router, prefix='/api/mystia')
    path = '/api/mystia/catalog'
    entry = Path(__file__).resolve().parents[1] / 'services/web/server.mts'
    env = {**os.environ, 'CODEYUN_WEB_MYSTIA': json.dumps({
        'path': str(snapshot_path), 'version': catalog.CATALOG_VERSION,
        'assets': {'root': str(tmp_path), 'mediaTypes': {'.png': 'image/png'}},
    })}
    with popen_service([node, str(entry), '0', '--owned'], stdin=PIPE, stdout=PIPE, env=env,
                       text=True, encoding='utf-8') as process:
        try:
            ready: Queue[str] = Queue(maxsize=1)
            assert process.stdout is not None
            Thread(target=lambda: ready.put(process.stdout.readline()), daemon=True).start()
            origin = f'http://127.0.0.1:{json.loads(ready.get(timeout=5))["port"]}'

            with TestClient(app) as baseline, requests.Session() as client:
                client.trust_env = False
                routes = [
                    ('GET', path), ('GET', path + '?page=invalid'),
                    *(('GET', f'{path}/{kind}') for kind in get_args(catalog.MystiaKind)),
                    ('GET', path + '/foods?q=%1C%E8%B5%A4%1F&page=9&page_size=1'),
                    ('GET', path + '/foods?q=%22rate%22%3A+1.0'),
                    ('GET', path + '/foods?q=missing&q=%E8%B5%A4&sort_by=+id+&sort_order=desc'),
                    ('GET', path + '/foods?sort_order=desc'),
                    ('GET', path + '/foods??q=missing'),
                    ('GET', path + '/foods?page=bad&page=9007199254740993&page_size=%2B1.00'),
                    ('GET', path + '/foods?page=0_2&page_size=+1'),
                    ('GET', path + '/foods?page=-0.0&page_size=201&sort_order=asc%0A'),
                    ('GET', path + '/foods?page=1e2&page_size=1_'),
                    ('GET', path + '/unknown?page=abc&page_size=0&sort_order=DESC'),
                    ('GET', path + '/%E9%94%99'),
                    ('POST', path), ('HEAD', path), ('OPTIONS', path + '/foods'),
                    ('HEAD', path + '/unknown?page=abc'),
                ]
                for method, route in routes:
                    expected = baseline.request(method, route)
                    actual = client.request(method, origin + route, timeout=3)
                    assert actual.status_code == expected.status_code, (method, route)
                    assert actual.headers['Content-Type'] == expected.headers['Content-Type']
                    assert actual.headers.get('Allow') == expected.headers.get('Allow')
                    assert actual.headers.get(PROJECTION_HEADER) == ('typescript' if actual.status_code == 200 else None)
                    if method == 'HEAD':
                        assert actual.content == expected.content == b''
                    else:
                        assert actual.json() == expected.json(), (method, route)

                snapshot['foods'][0]['name'] = '已更新'
                write_snapshot()
                actual = client.get(origin + path + '/foods', params={'q': '已更新'}, timeout=3)
                assert actual.json()['total'] == 1

                asset_path = '/api/mystia/asset/image.txt'
                assert baseline.get(asset_path).content == b'asset'
                assert client.get(origin + asset_path, timeout=3).status_code == 503

                png = '/api/mystia/asset/图片.png'
                validators = baseline.get(png).headers
                for headers in ({}, {'Range': 'bytes=0-19'}, {'Range': 'bytes=32-'},
                                {'Range': 'bytes=-12'}, {'Range': 'bytes=9999-'},
                                {'Range': 'bytes=0-1', 'If-Range': validators['etag']},
                                {'Range': 'bytes=0-1', 'If-Range': 'old-validator'}):
                    expected = baseline.get(png, headers=headers)
                    actual = client.get(origin + png, headers=headers, timeout=3)
                    assert actual.status_code == expected.status_code, headers
                    assert actual.content == expected.content, headers
                    for name in ('content-type', 'content-length', 'content-range', 'accept-ranges', 'etag', 'last-modified'):
                        assert actual.headers.get(name) == expected.headers.get(name), (headers, name)
                    assert actual.headers.get('x-codeyun-web-runtime') == 'nodejs'

                multiple = {'Range': 'bytes=0-1,5-6'}
                response = client.get(origin + png, headers=multiple, timeout=3)
                assert response.status_code == 206
                assert int(response.headers['Content-Length']) == len(response.content)
                header = f"Content-Type: {response.headers['Content-Type']}\r\n\r\n".encode()
                message = BytesParser(policy=email_policy).parsebytes(header + response.content)
                assert message.get_content_type() == 'multipart/byteranges'
                assert 'Content-Range' not in response.headers
                assert [(part['Content-Range'], part.get_payload(decode=True)) for part in message.iter_parts()] == [
                    ('bytes 0-1/72', image.read_bytes()[:2]),
                    ('bytes 5-6/72', image.read_bytes()[5:7]),
                ]
                invalid = {'Range': 'suffix=0-1'}
                assert baseline.get(png, headers=invalid).status_code == 400
                assert client.get(origin + png, headers=invalid, timeout=3).status_code == 503
                assert client.head(origin + png, timeout=3).status_code == baseline.head(png).status_code == 405
                missing = '/api/mystia/asset/missing.png'
                assert client.get(origin + missing, timeout=3).json() == baseline.get(missing).json()
                outside = '/api/mystia/asset/%2e%2e%2foutside.png'
                assert client.get(origin + outside, timeout=3).status_code == baseline.get(outside).status_code == 400

                unusual_page = path + '/foods?page=0__2'
                assert baseline.get(unusual_page).status_code == 200
                assert client.get(origin + unusual_page, timeout=3).status_code == 503

                snapshot['foods'][0]['raw'] = {'2': 'red', '1': 'blue'}
                write_snapshot()
                params = {'q': '"raw":'}
                assert baseline.get(path + '/foods', params=params).json()['total'] == 1
                assert client.get(origin + path + '/foods', params=params, timeout=3).status_code == 503

                snapshot_path.write_text('{broken', encoding='utf-8')
                assert baseline.get(path).status_code == 500
                assert client.get(origin + path, timeout=3).status_code == 503
                snapshot['schema_version'] = 0
                write_snapshot()
                assert baseline.get(path).status_code == 500
                assert client.get(origin + path, timeout=3).status_code == 503
                snapshot_path.unlink()
                assert baseline.get(path).status_code == 404
                assert client.get(origin + path, timeout=3).status_code == 503
                snapshot['schema_version'] = catalog.CATALOG_VERSION
                write_snapshot()
                assert client.get(origin + path, timeout=3).json() == baseline.get(path).json()

            assert process.stdin is not None
            process.stdin.close()
            assert process.wait(timeout=5) == 0
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
