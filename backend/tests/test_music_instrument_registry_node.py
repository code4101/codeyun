from __future__ import annotations

import json
import os
from pathlib import Path
from queue import Queue
import shutil
from subprocess import PIPE
from threading import Thread

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
import requests

from backend.api.routes.music import music_tools
from backend.core.services.launcher import popen_service, run_quiet


ROUTE = '/api/music-tools/instrument-registry'
OPEN_SCORE_ROUTE = '/api/music-tools/open-scores'
MULTITRACK_ROUTE = '/api/music-tools/multitrack-library'
PROJECTION = 'X-CodeYun-Music-Instruments'


def test_node_music_catalogs_preserve_public_fastapi_reads(tmp_path, monkeypatch):
    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js 22.18+ is required')
    version = run_quiet([node, '--version'], capture_output=True, text=True, check=True).stdout.strip()
    if tuple(map(int, version.removeprefix('v').split('.')[:2])) < (22, 18):
        pytest.skip('Node.js 22.18+ is required')

    path = tmp_path / '乐器资料.json'
    payload = {
        'version': 1,
        'generated_at': '2026-06-12T10:48:30+0800',
        'sources': {'musescore_instruments': 'https://example.invalid/musescore'},
        'source_counts': {'musescore': 1},
        'total': 1,
        'instruments': [
            {'id': 'violin', 'name': 'Violin', 'zh_names': ['小提琴'], 'playback': {'gm_program': 40},
             'hornbostel_sachs': [{'code': '321.322', 'label': '弦鸣'}], 'custom_extension': {'flags': [True, None]}},
        ],
        'producer_metadata': 'FastAPI projects only the defined top-level fields',
    }

    def write(value):
        path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')

    write(payload)
    monkeypatch.setattr(music_tools.service, 'INSTRUMENT_REGISTRY_PATH', path)
    app = FastAPI()
    app.include_router(music_tools.router, prefix='/api/music-tools')

    entry = Path(__file__).resolve().parents[1] / 'services/web/server.mts'
    env = {**os.environ, 'CODEYUN_WEB_MUSIC_INSTRUMENTS': json.dumps({'path': str(path)})}
    with popen_service([node, str(entry), '0', '--owned'], stdin=PIPE, stdout=PIPE, env=env,
                       text=True, encoding='utf-8') as process:
        try:
            assert process.stdout is not None
            ready: Queue[str] = Queue(maxsize=1)
            Thread(target=lambda: ready.put(process.stdout.readline()), daemon=True).start()
            origin = f'http://127.0.0.1:{json.loads(ready.get(timeout=5))["port"]}'
            with TestClient(app, raise_server_exceptions=False) as baseline, requests.Session() as client:
                client.trust_env = False

                def compare(method='GET', route=ROUTE, headers=None):
                    expected = baseline.request(method, route, headers=headers)
                    actual = client.request(method, origin + route, headers=headers, timeout=3)
                    assert actual.status_code == expected.status_code
                    assert actual.headers['Content-Type'] == expected.headers['Content-Type']
                    assert actual.headers.get('Allow') == expected.headers.get('Allow')
                    projected = route.partition('?')[0] == ROUTE and actual.status_code == 200
                    assert actual.headers.get(PROJECTION) == ('typescript' if projected else None)
                    if method == 'HEAD':
                        assert actual.content == expected.content == b''
                    else:
                        assert actual.json() == expected.json()
                    return actual

                assert 'producer_metadata' not in compare().json()
                assert compare(headers={'Authorization': 'Bearer invalid-token'}).json()['instruments'] == payload['instruments']
                assert compare(route=ROUTE + '?unknown=1').json()['total'] == 1
                for method in ('HEAD', 'POST', 'OPTIONS'):
                    assert compare(method).status_code == 405
                    assert compare(method, OPEN_SCORE_ROUTE).status_code == 405
                    assert compare(method, MULTITRACK_ROUTE).status_code == 405

                works = compare(route=OPEN_SCORE_ROUTE, headers={'Authorization': 'Bearer invalid-token'}).json()['works']
                assert works and len({work['id'] for work in works}) == len(works)
                assert all(work['part_count'] > 0 and 'part_names' not in work and 'part_roles' not in work for work in works)
                assert client.get(origin + OPEN_SCORE_ROUTE + '/' + works[0]['id'], timeout=3).status_code == 404
                sources = compare(route=MULTITRACK_ROUTE, headers={'Authorization': 'Bearer invalid-token'}).json()['sources']
                assert sources and len({source['id'] for source in sources}) == len(sources)
                assert client.post(origin + '/api/music-tools/multitrack-import-url', timeout=3).status_code == 404

                payload['generated_at'] = 'updated'
                write(payload)
                assert compare().json()['generated_at'] == 'updated'

                path.write_text('{broken', encoding='utf-8')
                assert compare().json() == {'detail': '乐器资料表读取失败'}
                write({'instruments': {}})
                assert compare().json() == {'detail': '乐器资料表格式无效'}
                path.unlink()
                assert compare().json() == {'detail': '乐器资料表尚未生成'}

                # These are deliberately replayed by the gateway so FastAPI can validate or serialize them.
                write({**payload, 'total': '1'})
                assert baseline.get(ROUTE).json()['total'] == 1
                assert client.get(origin + ROUTE, timeout=3).status_code == 503
                write({**payload, 'instruments': [1]})
                assert baseline.get(ROUTE).status_code == 500
                assert client.get(origin + ROUTE, timeout=3).status_code == 503
                write({**payload, 'instruments': [{'size': 9007199254740993}]})
                assert baseline.get(ROUTE).json()['instruments'][0]['size'] == 9007199254740993
                assert client.get(origin + ROUTE, timeout=3).status_code == 503
                path.write_bytes(b'{"instruments":["\xff"]}')
                assert baseline.get(ROUTE).status_code == 500
                assert client.get(origin + ROUTE, timeout=3).status_code == 503

                other_route = origin + '/api/music-tools/info'
                assert client.get(other_route, timeout=3).status_code == 404

            assert process.stdin is not None
            process.stdin.close()
            assert process.wait(timeout=5) == 0
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
