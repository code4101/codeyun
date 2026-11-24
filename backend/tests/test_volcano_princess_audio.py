from __future__ import annotations

import json
from pathlib import Path
import shutil

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend.api.routes.volcano_princess.volcano_princess import router
from backend.core.access import feature_access_guard
from backend.core.runtime import volcano_catalog_projection as projection
from backend.core.services.launcher import run_quiet
from backend.core.volcano_princess.catalog import _read_catalog
from backend.db import get_session


def _write_catalog(root: Path, *, unsafe_media_path: bool = False) -> None:
    catalog_dir = root / "parsed_configs" / "audio_catalog"
    media_dir = root / "media" / "audio"
    catalog_dir.mkdir(parents=True)
    media_dir.mkdir(parents=True)
    entries = [
        {
            "id": "resources.assets:4027",
            "path_id": 4027,
            "name": "0480",
            "category": "voice_or_effect",
            "duration_seconds": 7.889,
            "channels": 1,
            "frequency_hz": 44100,
            "source_asset": "VolcanoPrincess_Data/resources.assets",
            "media_path": "../outside.mp3" if unsafe_media_path else "media/audio/4027_0480.mp3",
            "media_bytes": 7,
            "media_sha256": "a" * 64,
        },
        {
            "id": "resources.assets:4073",
            "path_id": 4073,
            "name": "019 砂漠の熱風",
            "category": "music_or_ambience",
            "duration_seconds": 217.57,
            "channels": 2,
            "frequency_hz": 44100,
            "source_asset": "VolcanoPrincess_Data/resources.assets",
            "media_path": "media/audio/4073_music.mp3",
            "media_bytes": 8,
            "media_sha256": "b" * 64,
        },
        {
            "id": "resources.assets:4230",
            "path_id": 4230,
            "name": "071鼠标挪上按钮",
            "category": "short_clip",
            "duration_seconds": 0.072,
            "channels": 2,
            "frequency_hz": 48000,
            "source_asset": "VolcanoPrincess_Data/resources.assets",
            "media_path": "media/audio/4230_hover.mp3",
            "media_bytes": 9,
            "media_sha256": "c" * 64,
        },
    ]
    payload = {
        "schema_version": 1,
        "app_id": "volcano_princess",
        "app_name": "火山的女儿",
        "generated_at": "2026-07-17T00:00:00+00:00",
        "source": {
            "build_id": "17778916",
            "engine": "Unity 6000.0.26f1",
            "game_root": r"D:\SteamLibrary\steamapps\common\VolcanoPrincess",
            "asset_path": r"D:\SteamLibrary\steamapps\common\VolcanoPrincess\resources.assets",
        },
        "summary": {"entry_count": 3, "exported_count": 3, "failed_count": 0},
        "entries": entries,
    }
    (catalog_dir / "catalog.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    if not unsafe_media_path:
        (media_dir / "4027_0480.mp3").write_bytes(b"ID3test")
        (media_dir / "4073_music.mp3").write_bytes(b"ID3music")
        (media_dir / "4230_hover.mp3").write_bytes(b"ID3hover!")


def _client(root: Path, monkeypatch) -> TestClient:
    monkeypatch.setenv("VOLCANO_PRINCESS_REVERSE_ROOT", str(root))
    _read_catalog.cache_clear()
    app = FastAPI()
    monkeypatch.setattr(feature_access_guard, 'is_feature_access_allowed', lambda *args, **kwargs: True)
    app.dependency_overrides[get_session] = lambda: None
    app.include_router(router, prefix="/api/volcano-princess")
    return TestClient(app)


def test_audio_catalog_meta_list_detail_and_media(tmp_path: Path, monkeypatch) -> None:
    _write_catalog(tmp_path)
    client = _client(tmp_path, monkeypatch)

    meta = client.get("/api/volcano-princess/audio/meta")
    assert meta.status_code == 200
    assert meta.json()["source"] == {"build_id": "17778916", "engine": "Unity 6000.0.26f1"}

    page = client.get(
        "/api/volcano-princess/audio",
        params={"category": "music_or_ambience", "sort_by": "duration", "sort_order": "desc"},
    )
    assert page.status_code == 200
    assert page.json()["total"] == 1
    assert page.json()["items"][0]["path_id"] == 4073
    assert page.json()["items"][0]["media_url"] == "/api/volcano-princess/media/audio/4073"

    search = client.get("/api/volcano-princess/audio", params={"q": "鼠标", "page_size": 1})
    assert search.status_code == 200
    assert search.json()["items"][0]["path_id"] == 4230

    detail = client.get("/api/volcano-princess/audio/4027")
    assert detail.status_code == 200
    assert detail.json()["name"] == "0480"

    media = client.get("/api/volcano-princess/media/audio/4027")
    assert media.status_code == 200
    assert media.headers["content-type"] == "audio/mpeg"
    assert media.headers["etag"] == f'"{"a" * 64}"'
    assert media.headers['cache-control'] == 'private, no-cache'
    assert media.content == b"ID3test"


def test_audio_media_cannot_escape_media_root(tmp_path: Path, monkeypatch) -> None:
    _write_catalog(tmp_path, unsafe_media_path=True)
    client = _client(tmp_path, monkeypatch)

    response = client.get("/api/volcano-princess/media/audio/4027")
    assert response.status_code == 404
    assert response.json()["detail"] == "音频文件不存在"


def test_typescript_catalog_parity_and_candidate_switch(tmp_path: Path, monkeypatch) -> None:
    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js 22.18+ is required')
    version = run_quiet([node, '--version'], capture_output=True, text=True, check=True).stdout.strip()
    if tuple(map(int, version.removeprefix('v').split('.')[:2])) < (22, 18):
        pytest.skip('Node.js 22.18+ is required')

    _write_catalog(tmp_path)
    client = _client(tmp_path, monkeypatch)
    audio_path = tmp_path / 'parsed_configs/audio_catalog/catalog.json'
    theater_path = tmp_path / 'parsed_configs/theater_catalog/catalog.json'
    theater_path.parent.mkdir(parents=True)
    theater_path.write_text(json.dumps({'schema_version': 1, 'questions': [], 'dramas': [],
        'images': [{'id': 'stage', 'title': '演出舞台'}], 'source': {'game_root': 'private', 'build_id': 'test'}}), encoding='utf-8-sig')
    catalog = json.loads(audio_path.read_text(encoding='utf-8'))
    catalog['entries'].extend({'path_id': index + 5000, 'name': name, 'category': 'short_clip', 'duration_seconds': 10}
                              for index, name in enumerate(['Straße', 'STRAẞE', 'Σίσυφος', 'Iı', 'Ꭰꭰ', '\ue000甲', '𐐀乙']))
    audio_path.write_text(json.dumps(catalog), encoding='utf-8')

    original = Path(__file__).parents[1] / 'services/volcano_princess/catalog.mts'
    source = tmp_path / 'catalog.mts'
    source.write_bytes(original.read_bytes())
    worker = projection.VolcanoCatalogProjectionService(source)
    monkeypatch.setattr(projection, '_managed', worker)
    monkeypatch.delenv('CODEYUN_VOLCANO_CATALOG_NODE_ENABLED', raising=False)
    header = 'X-CodeYun-Volcano-Catalog'
    prefix = '/api/volcano-princess'
    paths = ['/audio/meta', '/theater', '/audio/4027', '/audio/10', '/audio/-1', '/audio?page_size=201',
             '/audio?sort_by=name&sort_order=asc', '/audio?sort_by=name&sort_order=desc',
             '/audio?sort_by=duration&sort_order=desc&page_size=2&page=2', '/audio?page_size=20&page=9007199254740993',
             '/audio?category=short_clip&q=STRASSE', '/audio?q=鼠标', '/audio?q=σ', '/audio?q=ı', '/audio?q=ꭰ', '/audio?q=4027']
    try:
        baseline = [client.get(prefix + path) for path in paths]
        initial = projection.ensure_volcano_catalog_projection()
        assert initial['status'] == 'started', initial
        first_port = worker.port
        for path, expected in zip(paths, baseline):
            current = client.get(prefix + path)
            assert (current.status_code, current.json()) == (expected.status_code, expected.json()), path
            if '9007199254740993' in path:
                assert current.headers[header] == 'python'
            elif current.status_code != 422:
                assert current.headers[header] == 'typescript', path

        catalog['entries'][0]['name'] = '已更新'
        audio_path.write_text(json.dumps(catalog), encoding='utf-8')
        assert projection.ensure_volcano_catalog_projection()['pid'] == initial['pid']
        assert client.get(prefix + '/audio/4027').json()['name'] == '已更新'

        source.write_text(source.read_text(encoding='utf-8').replace("row.key.includes(needle)", 'false'), encoding='utf-8')
        failed = projection.ensure_volcano_catalog_projection()
        assert failed['status'] == 'error' and failed['retained_revision'] == initial['revision']
        assert worker.port == first_port
        assert client.get(prefix + '/audio?q=STRASSE').headers[header] == 'typescript'
        assert client.get(prefix + '/audio?q=STRASSE').json()['total'] == 2

        source.write_bytes(original.read_bytes() + b'\n// new candidate\n')
        replacement = projection.ensure_volcano_catalog_projection()
        assert replacement['status'] == 'started' and replacement['pid'] != initial['pid']
        assert client.get(prefix + '/theater').headers[header] == 'typescript'
        worker.shutdown()
        assert worker.port is None
        fallback = client.get(prefix + '/audio/4027')
        assert fallback.headers[header] == 'python' and fallback.json()['name'] == '已更新'
    finally:
        worker.shutdown()
        client.close()

