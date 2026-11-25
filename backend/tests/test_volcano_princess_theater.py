from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
from queue import Queue
from subprocess import PIPE
from threading import Thread

from fastapi import FastAPI, Header, HTTPException
from fastapi.testclient import TestClient
import pytest
import requests

from backend.api.routes.volcano_princess.volcano_princess import router
from backend.core.access import feature_access_guard
from backend.core.access.auth import get_optional_current_user_from_token
from backend.core.services.launcher import node_script_command, popen_service, run_quiet
from backend.core.volcano_princess.catalog import _read_theater_catalog, get_theater_catalog_path, get_volcano_princess_reverse_root
from backend.db import get_session


def _write_catalog(root: Path) -> None:
    catalog_dir = root / "parsed_configs" / "theater_catalog"
    catalog_dir.mkdir(parents=True)
    payload = {
        "schema_version": 1,
        "generated_at": "2026-07-18T00:00:00+00:00",
        "source": {
            "build_id": "17778916",
            "engine": "Unity 6000.0.26f1",
            "game_root": r"D:\SteamLibrary\steamapps\common\VolcanoPrincess",
            "data_sha256": "a" * 64,
        },
        "summary": {
            "drama_count": 1,
            "question_count": 2,
            "line_type_count": 2,
            "drama_category_count": 1,
            "image_count": 1,
        },
        "images": [
            {
                "id": "theater-list-background",
                "title": "剧院大厅",
                "description": "剧目选择界面的观众席背景",
                "width": 1222,
                "height": 657,
                "sprite_name": "workingUI_21",
                "sprite_path_id": 9125,
                "scene_path": "18 剧团演出/theatre/bg",
                "media_path": "media/images/theater/9125_theater-list-background.png",
                "media_sha256": "b" * 64,
            }
        ],
        "mechanics": {
            "rounds": 3,
            "options_per_round": 3,
            "correct_rule": "选择与题目要求情绪相同的台词",
            "performance_bgm_index": 22,
        },
        "line_types": [
            {"index": 0, "name": "愤怒", "game_color": "red"},
            {"index": 1, "name": "希望", "game_color": "yellow"},
        ],
        "drama_categories": ["英雄"],
        "nature_names": ["体魄"],
        "questions": [
            {"index": 0, "line_type_index": 0, "line_type": "愤怒", "line_index": 0, "content": "滚开！"},
            {"index": 1, "line_type_index": 1, "line_type": "希望", "line_index": 0, "content": "太阳正在升起。"},
        ],
        "dramas": [
            {
                "index": 0,
                "name": "光荣王妃",
                "description": "剧目描述",
                "role": "龙套",
                "theater_level": 0,
                "category_index": 0,
                "category": "英雄",
                "requirements": [{"nature_index": 0, "nature": "体魄", "value": 200}],
                "charm": 15,
                "base_salary": 120,
                "fame": 50,
            }
        ],
    }
    (catalog_dir / "catalog.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    image_dir = root / "media" / "images" / "theater"
    image_dir.mkdir(parents=True)
    (image_dir / "9125_theater-list-background.png").write_bytes(b"png-test")


def test_theater_catalog(tmp_path: Path, monkeypatch) -> None:
    _write_catalog(tmp_path)
    monkeypatch.setenv("VOLCANO_PRINCESS_REVERSE_ROOT", str(tmp_path))
    _read_theater_catalog.cache_clear()
    app = FastAPI()
    monkeypatch.setattr(feature_access_guard, 'is_feature_access_allowed', lambda *args, **kwargs: True)
    app.dependency_overrides[get_session] = lambda: None
    app.include_router(router, prefix="/api/volcano-princess")
    client = TestClient(app)

    response = client.get("/api/volcano-princess/theater")

    assert response.status_code == 200
    payload = response.json()
    assert payload["summary"]["question_count"] == 2
    assert payload["questions"][0]["line_type"] == "愤怒"
    assert payload["dramas"][0]["name"] == "光荣王妃"
    assert payload["mechanics"]["performance_bgm_index"] == 22
    assert payload["images"][0]["media_url"].endswith("/theater-list-background")
    assert "game_root" not in payload["source"]

    image_response = client.get(payload["images"][0]["media_url"])
    assert image_response.status_code == 200
    assert image_response.content == b"png-test"


def test_node_theater_checks_live_policy_before_reading_catalog(tmp_path: Path, monkeypatch) -> None:
    entry = Path(__file__).resolve().parents[1] / 'services/web/server.mts'
    command = node_script_command(entry)
    try:
        result = run_quiet([command[0], '--version'], capture_output=True, text=True, check=True)
    except FileNotFoundError:
        pytest.skip('Node.js 22.18+ is required')
    if tuple(map(int, result.stdout.strip().removeprefix('v').split('.')[:2])) < (22, 18):
        pytest.skip('Node.js 22.18+ is required')

    _write_catalog(tmp_path)
    monkeypatch.setenv('VOLCANO_PRINCESS_REVERSE_ROOT', str(tmp_path))
    _read_theater_catalog.cache_clear()
    app = FastAPI()
    app.include_router(router, prefix='/api/volcano-princess')
    original = TestClient(app)
    grants = {'allowed'}
    decisions = []

    def test_subject(authorization: str | None = Header(None)):
        if authorization == 'Bearer fixture-invalid':
            raise HTTPException(401, 'Invalid session', headers={'WWW-Authenticate': 'Bearer'})
        return 'allowed' if authorization == 'Bearer fixture-member' else 'anonymous'

    def policy(_session, *, feature_key, current_user):
        assert feature_key in {'volcano-princess.theater', 'volcano-princess.audio'}
        if 'unavailable' in grants:
            raise HTTPException(503, 'Policy temporarily unavailable')
        if feature_key == 'volcano-princess.audio':
            return 'audio' in grants and current_user == 'allowed'
        return current_user in grants

    app.dependency_overrides[get_optional_current_user_from_token] = test_subject
    app.dependency_overrides[get_session] = lambda: None
    monkeypatch.setattr(feature_access_guard, 'is_feature_access_allowed', policy)

    class DecisionServer(BaseHTTPRequestHandler):
        def do_GET(self):
            decisions.append(self.path)
            result = original.get(self.path, headers={'Authorization': self.headers.get('Authorization', '')})
            self.send_response(result.status_code)
            for name in ('content-type', 'www-authenticate'):
                if name in result.headers:
                    self.send_header(name, result.headers[name])
            self.end_headers()
            self.wfile.write(result.content)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), DecisionServer) as decision_server:
        thread = Thread(target=decision_server.serve_forever, daemon=True)
        thread.start()
        try:
            run_node_theater_checks(command, decision_server, decisions, original, grants)
        finally:
            decision_server.shutdown()
            original.close()
            thread.join(timeout=3)


def run_node_theater_checks(command, decision_server, decisions, original, grants):
    route = '/api/volcano-princess/theater'
    audio_route = '/api/volcano-princess/audio'
    member = {'Authorization': 'Bearer fixture-member'}
    invalid = {'Authorization': 'Bearer fixture-invalid'}
    catalog_path = get_theater_catalog_path()
    env = {**os.environ, 'CODEYUN_WEB_THEATER': json.dumps({
        'path': str(catalog_path), 'decisionPort': decision_server.server_port,
        'mediaRoot': str(get_volcano_princess_reverse_root()),
    }), 'CODEYUN_WEB_AUDIO': json.dumps({
        'path': str(catalog_path.parent / 'missing-audio.json'), 'decisionPort': decision_server.server_port,
    }), 'CODEYUN_WEB_CORS': json.dumps({'origins': ['http://example.test']})}
    with popen_service([*command, '0', '--owned'], env=env, stdin=PIPE, stdout=PIPE,
                       text=True, encoding='utf-8') as process:
        assert process.stdin is not None and process.stdout is not None
        ready = Queue(maxsize=1)
        Thread(target=lambda: ready.put(process.stdout.readline()), daemon=True).start()
        try:
            port = json.loads(ready.get(timeout=5))['port']
            url = f'http://127.0.0.1:{port}{route}'
            with requests.Session() as client:
                client.trust_env = False
                preflight = client.options(url, headers={'Origin': 'http://example.test',
                                                          'Access-Control-Request-Method': 'GET'}, timeout=4)
                assert preflight.status_code == 200 and not decisions
                assert client.head(url, timeout=4).status_code == 405 and not decisions

                for headers, status in (({}, 403), (invalid, 401), (member, 200)):
                    expected = original.get(route, headers=headers)
                    actual = client.get(url, headers={**headers, 'Origin': 'http://example.test'}, timeout=4)
                    assert actual.status_code == expected.status_code == status
                    assert actual.json() == expected.json()
                    assert actual.headers['X-CodeYun-Web-Runtime'] == 'nodejs'
                    assert actual.headers['Vary'] == 'Authorization, Origin'
                    assert actual.headers.get('WWW-Authenticate') == expected.headers.get('WWW-Authenticate')
                assert actual.headers['Cache-Control'] == 'private, no-cache'
                assert len(decisions) == 3 and set(decisions) == {route + '/access'}

                image = route + '/images/theater-list-background'
                image_url = f'http://127.0.0.1:{port}{image}'
                for headers, status in (({}, 403), (invalid, 401), (member, 200), ({**member, 'Range': 'bytes=0-2'}, 206)):
                    expected = original.get(image, headers=headers)
                    actual = client.get(image_url, headers=headers, timeout=4)
                    assert actual.status_code == expected.status_code == status
                    assert actual.content == expected.content
                    assert actual.headers['Vary'] == 'Authorization'
                    assert decisions[-1] == route + '/access'
                    for name in ('ETag', 'Last-Modified', 'Content-Range', 'Content-Type'):
                        assert actual.headers.get(name) == expected.headers.get(name)
                missing = client.get(url + '/images/not-in-catalog', headers=member, timeout=4)
                assert missing.status_code == 404 and missing.json()['detail'] == '剧院场景图不存在'

                path = audio_route + '/invalid-id'
                audio = f'http://127.0.0.1:{port}{path}'
                for auth, status in ((member, 403), (invalid, 401)):
                    denied = client.get(audio, headers=auth, timeout=4)
                    assert denied.status_code == original.get(path, headers=auth).status_code == status
                    assert decisions[-1] == '/api/volcano-princess/access/audio'
                grants.add('audio')
                checked = client.get(audio, headers=member, timeout=4)
                expected = original.get(path, headers=member)
                assert checked.status_code == expected.status_code == 422
                assert checked.json() == expected.json()
                assert client.get(f'http://127.0.0.1:{port}{audio_route}/meta', headers=member, timeout=4).status_code == 503

                grants.clear()
                assert client.get(url, headers=member, timeout=4).status_code == 403
                assert client.get(image_url, headers={**member, 'Range': 'bytes=0-2'}, timeout=4).status_code == 403
                grants.add('unavailable')
                assert client.get(url, headers=member, timeout=4).status_code == 503
                grants.clear()
                catalog_path.write_text('invalid JSON', encoding='utf-8')
                assert client.get(url, headers=member, timeout=4).status_code == 403
                assert client.get(image_url, headers=member, timeout=4).status_code == 403
                grants.add('allowed')
                assert client.get(url, headers=member, timeout=4).status_code == 503
                assert client.get(image_url, headers=member, timeout=4).status_code == 503
        finally:
            process.stdin.close()
            process.wait(timeout=5)
