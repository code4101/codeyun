import json
from pathlib import Path
import shutil

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend.api.routes.mystia.mystia import PROJECTION_HEADER, router
from backend.core.mystia import catalog
from backend.core.runtime import mystia_catalog_projection as projection
from backend.core.services.launcher import run_quiet


def test_mystia_catalog_parity_with_hot_reload_and_fallback(tmp_path, monkeypatch):
    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js 22.18+ is required')
    version = run_quiet([node, '--version'], capture_output=True, text=True, check=True).stdout.strip()
    if tuple(map(int, version.removeprefix('v').split('.')[:2])) < (22, 18):
        pytest.skip('Node.js 22.18+ is required')

    rows = [
        {'id': 1, 'name': '赤 𐐀', 'cost': 2, 'note': 'Σίσυφος', 'rate': 1.0, 'details': ['a']},
        {'id': 2, 'name': '赤 \ue000', 'cost': 2, 'note': 'σ', 'rate': 1, 'details': ['b']},
        {'id': 3, 'name': 'β', 'cost': None, 'note': 'β', 'rate': 0.000001, 'details': ['c']},
        {'id': 4, 'name': 'β', 'cost': '', 'note': 'β', 'rate': -0.0},
    ]
    data_path = tmp_path / 'catalog.json'
    snapshot = {'schema_version': catalog.CATALOG_VERSION, 'foods': rows, 'source': {'tag': 'fixture'}, 'stats': {'foods': 4}}
    snapshot['locations'] = [{'name': 'safe', 'label': 'literal Infinity'}, {'name': 'legacy', 'value': float('inf')}]

    def write_snapshot():
        data_path.write_text(json.dumps(snapshot, ensure_ascii=False), encoding='utf-8')

    write_snapshot()
    monkeypatch.setattr(catalog, 'CATALOG_PATH', data_path)
    monkeypatch.setattr(catalog, 'DEFAULT_ANALYSIS_ROOT', tmp_path)
    (tmp_path / 'asset.txt').write_bytes(b'static asset')
    original = Path(__file__).parents[1] / 'services/mystia/catalog.mts'
    source = tmp_path / 'worker.mts'
    source.write_bytes(original.read_bytes())
    worker = projection.MystiaCatalogProjectionService(source)
    monkeypatch.setattr(projection, '_managed', worker)
    monkeypatch.delenv('CODEYUN_MYSTIA_CATALOG_NODE_ENABLED', raising=False)
    app = FastAPI()
    app.include_router(router, prefix='/api/mystia')
    cases = [
        ('/catalog', {}), ('/catalog/foods', {}), ('/catalog/images', {'page': 9}),
        ('/catalog/locations', {'q': 'safe'}), ('/catalog/locations', {}),
        ('/catalog/foods', {'sort_by': 'name', 'sort_order': 'asc'}),
        ('/catalog/foods', {'sort_by': ' cost ', 'sort_order': 'desc'}),
        ('/catalog/foods', {'sort_by': 'unknown', 'sort_order': 'desc'}),
        ('/catalog/foods', {'q': ' 赤 ', 'page': 99, 'page_size': 1}),
        ('/catalog/foods', {'q': 'σίΣ'}), ('/catalog/foods', {'q': 'not found', 'page': 25}),
        ('/catalog/foods', {'q': '"RATE": 1.0'}), ('/catalog/foods', {'q': '"rate": 1e-06'}),
        ('/catalog/foods', {'q': '-0.0'}), ('/catalog/foods', {'q': '"note": "β", "rate":'}),
        ('/catalog/foods', {'sort_by': 'details', 'sort_order': 'asc'}),
        ('/catalog/foods', {'page': 9007199254740993}), ('/catalog/foods', {'page_size': 201}),
        ('/catalog/foods', {'sort_order': 'invalid'}), ('/catalog/missing', {}),
    ]

    with TestClient(app, raise_server_exceptions=False) as client:
        def get(path, params=None):
            return client.get('/api/mystia' + path, params=params)

        baseline = [get(path, params) for path, params in cases]
        assert get('/catalog/locations').json()['items'][-1]['value'] is None
        try:
            initial = projection.ensure_mystia_catalog_projection()
            assert initial['status'] == 'started', initial
            assert worker.port is not None and worker.healthy(worker.port)
            for (path, params), before in zip(cases, baseline):
                current = get(path, params)
                assert current.status_code == before.status_code, (path, params)
                assert current.json() == before.json(), (path, params)
                if current.status_code == 200:
                    expected = 'python' if params.get('page') == 9007199254740993 else 'typescript'
                    assert current.headers[PROJECTION_HEADER] == expected, params

            asset = get('/asset/asset.txt')
            assert asset.content == b'static asset' and PROJECTION_HEADER not in asset.headers
            assert get('/asset/not-found.txt').status_code == 404

            rows[0]['name'] = '已更新'
            write_snapshot()
            assert projection.ensure_mystia_catalog_projection()['pid'] == initial['pid']
            assert get('/catalog/foods', {'q': '已更新'}).json()['total'] == 1

            snapshot['schema_version'] = 0
            write_snapshot()
            assert get('/catalog').status_code == 500
            snapshot['schema_version'] = catalog.CATALOG_VERSION
            write_snapshot()
            assert get('/catalog').headers[PROJECTION_HEADER] == 'typescript'

            source.write_text(source.read_text(encoding='utf-8').replace('return text.includes(query.needle)', 'return false'), encoding='utf-8')
            rejected = projection.ensure_mystia_catalog_projection()
            assert rejected['status'] == 'error' and rejected['retained_revision'] == initial['revision']
            assert get('/catalog/foods', {'q': '已更新'}).json()['total'] == 1

            source.write_bytes(original.read_bytes() + b'\n// candidate revision\n')
            replacement = projection.ensure_mystia_catalog_projection()
            assert replacement['status'] == 'started' and replacement['pid'] != initial['pid']
            worker.shutdown()
            fallback = get('/catalog/foods', {'q': '已更新'})
            assert fallback.headers[PROJECTION_HEADER] == 'python' and fallback.json()['total'] == 1
        finally:
            worker.shutdown()
