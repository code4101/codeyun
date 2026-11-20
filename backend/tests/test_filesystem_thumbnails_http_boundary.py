"""Thumbnail HTTP/cache contracts; image generation, persistence and peers are substitutes."""
from pathlib import Path
from types import SimpleNamespace
import os
import subprocess
import sys

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, Response
from fastapi.testclient import TestClient
from backend.api.routes.resources import filesystem as fs
from backend.api.routes.devices import device_entries as devices
from backend.core.resources import filesystem_thumbnails as core
from backend.models import UserDevice


@pytest.fixture
def boundary(monkeypatch):
    entry = UserDevice(entry_id='entry', device_id='device', user_id=7, mode='local', token='synthetic', is_active=True)
    session = SimpleNamespace(get=lambda *a: entry)
    app = FastAPI()
    app.include_router(fs.router, prefix='/fs')
    app.include_router(devices.router, prefix='/devices')
    app.dependency_overrides[devices.get_session] = lambda: session
    app.dependency_overrides[devices.get_current_user_from_token] = lambda: SimpleNamespace(id=7)
    generated, saved, cached = [], [], []
    def generate(*args, **kwargs):
        generated.append((args, kwargs))
        return core.ThumbnailResult(content=b'synthetic-image', media_type='image/png')
    monkeypatch.setattr(fs, 'generate_thumbnail', generate)
    monkeypatch.setattr(devices, 'generate_thumbnail', generate)
    monkeypatch.setattr(devices, '_resolve_device_file_identity', lambda *a: 'synthetic-identity')
    def cache(*args):
        cached.append(args)
        return None
    def save(*args, **kwargs):
        saved.append((args, kwargs))
        return None
    monkeypatch.setattr(devices, '_get_cached_cover_response', cache)
    monkeypatch.setattr(devices, 'save_device_cover', save)
    monkeypatch.setattr(devices, '_fetch_remote_thumbnail', lambda *a, **k: pytest.fail('unexpected network'))
    with TestClient(app) as client:
        yield client, entry, session, generated, saved, cached, app


URLS = ['/fs/thumbnail', '/devices/entry/files/thumbnail']
PARAMS = {'root': 'synthetic', 'path': 'image.png', 'absolute_path': '', 'max_edge': 320, 'quality': 75}


def test_local_parameters_and_legacy_response_headers(boundary):
    client, _, session, generated, saved, cached, _ = boundary
    for url, policy in [(URLS[0], 'private, max-age=300'), (URLS[1], 'private, no-store')]:
        response = client.get(url, params=PARAMS)
        assert response.status_code == 200 and response.content == b'synthetic-image'
        assert response.headers['content-type'] == 'image/png'
        assert response.headers['cache-control'] == policy
    assert generated == [(('synthetic', 'image.png'), {'absolute_path': '', 'max_edge': 320, 'quality': 75})] * 2
    assert saved == [((session, 'device', 'synthetic-identity', b'synthetic-image'), {'source': 'auto'})]
    assert cached == [(session, 'device', 'synthetic-identity')]
    legacy = fs.build_thumbnail_response('synthetic', 'image.png', max_edge=320, quality=75)
    assert legacy.body == b'synthetic-image' and legacy.headers['cache-control'] == 'private, max-age=300'


def test_small_cover_cache_hit_skips_generation_and_save(boundary, monkeypatch):
    client, _, _, generated, saved, _, _ = boundary
    monkeypatch.setattr(devices, '_get_cached_cover_response', lambda *a: Response(b'cached-cover', media_type='image/jpeg'))
    response = client.get(URLS[1], params=PARAMS)
    assert response.status_code == 200 and response.content == b'cached-cover'
    assert not generated and not saved


def test_large_preview_bypasses_cover_cache_and_save(boundary, monkeypatch):
    client, _, _, generated, saved, cached, _ = boundary
    monkeypatch.setattr(devices, '_get_cached_cover_response', lambda *a: pytest.fail('large preview used cover cache'))
    monkeypatch.setattr(devices, 'save_device_cover', lambda *a, **k: pytest.fail('large preview saved as cover'))
    response = client.get(URLS[1], params={**PARAMS, 'max_edge': 1024})
    assert response.status_code == 200 and response.content == b'synthetic-image'
    assert generated[0][1]['max_edge'] == 1024
    assert not saved and not cached


@pytest.mark.parametrize('error', [OSError('synthetic write failure'), ValueError('synthetic invalid cover')])
def test_cover_save_failure_keeps_generated_response_and_next_request_works(boundary, monkeypatch, error):
    client, _, _, generated, _, _, _ = boundary
    def fail(*a, **k):
        raise error
    monkeypatch.setattr(devices, 'save_device_cover', fail)
    response = client.get(URLS[1], params=PARAMS)
    assert response.status_code == 200 and response.content == b'synthetic-image'
    monkeypatch.setattr(devices, 'save_device_cover', lambda *a, **k: None)
    assert client.get(URLS[1], params=PARAMS).status_code == 200
    assert len(generated) == 2


def test_successful_cover_provider_returns_its_persisted_file(boundary, monkeypatch, tmp_path):
    client, _, _, generated, _, _, _ = boundary
    cover = tmp_path / 'cover.jpg'
    cover.write_bytes(b'provider-cover')
    record = SimpleNamespace(cover_path='provider-owned-key', cover_mime_type='image/jpeg')
    saved = []
    def save(*args, **kwargs):
        saved.append((args, kwargs))
        return record
    monkeypatch.setattr(devices, 'save_device_cover', save)
    def resolve(key):
        assert key == 'provider-owned-key'
        return cover
    monkeypatch.setattr(devices, 'resolve_device_cover_path', resolve)
    response = client.get(URLS[1], params=PARAMS)
    assert response.status_code == 200 and response.content == b'provider-cover'
    assert response.headers['content-type'] == 'image/jpeg'
    assert response.headers['cache-control'] == 'private, no-store'
    assert saved[0][0][-1] == b'synthetic-image' and len(generated) == 1


def test_remote_thumbnail_query_and_provider_save(boundary, monkeypatch):
    client, entry, session, generated, saved, _, _ = boundary
    entry.mode = 'remote'
    seen = []
    def fetch(got_entry, params):
        seen.append((got_entry, params))
        return SimpleNamespace(status_code=200, content=b'remote-image', headers={'content-type': 'image/webp'})
    monkeypatch.setattr(devices, '_fetch_remote_thumbnail', fetch)
    response = client.get(URLS[1], params={**PARAMS, 'absolute_path': 'C:/synthetic/image.png'})
    assert response.status_code == 200 and response.content == b'remote-image'
    assert response.headers['content-type'] == 'image/webp'
    assert seen == [(entry, {'path': 'image.png', 'max_edge': 320, 'quality': 75, 'root': 'synthetic', 'absolute_path': 'C:/synthetic/image.png'})]
    assert saved == [((session, 'device', 'synthetic-identity', b'remote-image'), {'source': 'auto'})]
    assert not generated


def test_remote_error_passes_through_without_saving(boundary, monkeypatch):
    client, entry, _, generated, saved, _, _ = boundary
    entry.mode = 'remote'
    remote = SimpleNamespace(status_code=503)
    monkeypatch.setattr(devices, '_fetch_remote_thumbnail', lambda *a: remote)
    def proxy(response):
        assert response is remote
        return JSONResponse({'detail': 'remote thumbnail unavailable'}, status_code=503)
    monkeypatch.setattr(devices, '_proxy_response', proxy)
    response = client.get(URLS[1], params=PARAMS)
    assert response.status_code == 503 and response.json()['detail'] == 'remote thumbnail unavailable'
    assert not generated and not saved


@pytest.mark.parametrize('owner,active,status', [(8, True, 404), (7, False, 400)])
def test_device_permissions_precede_generation(boundary, owner, active, status):
    client, entry, _, generated, saved, cached, _ = boundary
    entry.user_id, entry.is_active = owner, active
    for mode in ('local', 'remote'):
        entry.mode = mode
        assert client.get(URLS[1], params=PARAMS).status_code == status
    assert not generated and not saved and not cached


def test_auth_and_query_validation(boundary):
    client, _, _, generated, saved, cached, app = boundary
    for url in URLS:
        for invalid in ({'max_edge': 63}, {'max_edge': 2049}, {'quality': 39}, {'quality': 96}):
            assert client.get(url, params=invalid).status_code == 422
    def denied():
        raise HTTPException(401, 'synthetic')
    app.dependency_overrides[devices.get_current_user_from_token] = denied
    assert client.get(URLS[1], params=PARAMS).status_code == 401
    assert not generated and not saved and not cached


@pytest.mark.parametrize('status', [400, 404, 500, 501, 504])
def test_generation_error_contract_is_preserved(boundary, monkeypatch, status):
    client, _, _, _, saved, _, _ = boundary
    def fail(*a, **k):
        raise HTTPException(status, 'retained generation detail')
    monkeypatch.setattr(fs, 'generate_thumbnail', fail)
    monkeypatch.setattr(devices, 'generate_thumbnail', fail)
    for url in URLS:
        response = client.get(url, params=PARAMS)
        assert response.status_code == status and response.json() == {'detail': 'retained generation detail'}
    assert not saved


def test_fresh_generator_import_has_no_http_or_background(tmp_path):
    script = '''
import importlib.abc,sys,threading,subprocess
from unittest.mock import patch
class Guard(importlib.abc.MetaPathFinder):
 def find_spec(self,fullname,path=None,target=None):
  if fullname=='backend.api' or fullname.startswith('backend.api.'):raise AssertionError(fullname)
sys.meta_path.insert(0,Guard())
with patch.object(threading.Thread,'start',side_effect=AssertionError('thread')),patch.object(subprocess,'Popen',side_effect=AssertionError('process')):
 from backend.core.resources.filesystem_thumbnails import generate_thumbnail,ThumbnailResult
 result=ThumbnailResult(content=b'x',media_type='image/png')
 assert result.content==b'x' and callable(generate_thumbnail)
 assert not hasattr(result,'headers') and not hasattr(result,'status_code')
'''
    result = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, 'CODEYUN_DATA_DIR': str(tmp_path/'data'), 'CODEYUN_MACHINE_STATE_DIR': str(tmp_path/'machine'), 'CODEYUN_ENV': 'test', 'CODEYUN_LOAD_DOTENV': '0'},
        capture_output=True, text=True, timeout=40, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert result.returncode == 0, result.stdout + result.stderr
