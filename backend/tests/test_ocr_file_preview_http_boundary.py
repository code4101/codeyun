"""File OCR adapters use temporary files and substituted inference/remote transport."""
from types import SimpleNamespace

import pytest
import requests
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.api.routes.resources import filesystem as fs
from backend.api.routes.devices import device_entries as devices
from backend.models import UserDevice


URLS = ['/fs/ocr', '/devices/entry/files/ocr']
PAYLOAD = {
    'root': 'synthetic', 'path': 'image.png', 'absolute_path': '',
    'shape_type': 'rectangle', 'options': {'text_det_thresh': 0.2},
}


@pytest.fixture
def boundary(monkeypatch):
    entry = UserDevice(entry_id='entry', device_id='device', user_id=7,
                       mode='local', token='synthetic', is_active=True)
    session = SimpleNamespace(get=lambda *a: entry)
    app = FastAPI()
    app.include_router(fs.router, prefix='/fs')
    app.include_router(devices.router, prefix='/devices')
    app.dependency_overrides[devices.get_session] = lambda: session
    app.dependency_overrides[devices.get_current_user_from_token] = lambda: SimpleNamespace(id=7)
    calls = []

    def preview(*args, **kwargs):
        calls.append((args, kwargs))
        return {'ok': True, 'document': {'shapes': [{'label': 'synthetic'}]}}

    monkeypatch.setattr(fs, 'build_ocr_preview_response', preview)
    monkeypatch.setattr(devices, 'build_ocr_preview_response', preview)
    monkeypatch.setattr(devices, '_fetch_remote_json',
                        lambda *a, **k: pytest.fail('unexpected remote request'))
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, entry=entry, session=session, app=app, calls=calls)


def test_local_ocr_parameter_binding(boundary):
    for url in URLS:
        response = boundary.client.post(url, json=PAYLOAD)
        assert response.status_code == 200
        assert response.json() == {'ok': True, 'document': {'shapes': [{'label': 'synthetic'}]}}
    assert boundary.calls == [(('synthetic', 'image.png'), {
        'absolute_path': '', 'shape_type': 'rectangle', 'options': {'text_det_thresh': 0.2},
    })] * 2


def test_local_ocr_default_parameters(boundary):
    for url in URLS:
        assert boundary.client.post(url, json={}).status_code == 200
    assert boundary.calls == [((None, ''), {
        'absolute_path': '', 'shape_type': 'polygon', 'options': {},
    })] * 2


@pytest.mark.parametrize('url', URLS)
def test_real_application_failure_then_recovery(boundary, monkeypatch, tmp_path, url):
    from backend.core.ocr import file_preview as core

    source = tmp_path / 'input' / 'ocr.png'
    source.parent.mkdir()
    source.write_bytes(b'synthetic inference input')
    before = source.read_bytes()
    monkeypatch.setattr(fs, 'build_ocr_preview_response', core.preview_file_ocr)
    monkeypatch.setattr(devices, 'build_ocr_preview_response', core.preview_file_ocr)
    calls = []

    def failing(path, **kwargs):
        calls.append((path, kwargs))
        raise core.OcrPreviewError('synthetic inference unavailable')

    monkeypatch.setattr(core, 'run_paddle_ocr_preview', failing)
    request = {'absolute_path': str(source), 'shape_type': 'rectangle',
               'options': {'text_rec_score_thresh': 0.6}}
    response = boundary.client.post(url, json=request)
    assert response.status_code == 503
    assert response.json() == {'detail': 'synthetic inference unavailable'}
    document = {'shapes': [{'label': 'retained text', 'shape_type': 'rectangle'}],
                'imagePath': source.name, 'flags': {'provider': 'synthetic'}}

    def recovered(path, **kwargs):
        calls.append((path, kwargs))
        return {'engine': 'paddleocr', 'shape_type': 'rectangle',
                'shape_count': 1, 'document': document}

    monkeypatch.setattr(core, 'run_paddle_ocr_preview', recovered)
    response = boundary.client.post(url, json=request)
    assert response.status_code == 200
    payload = response.json()
    assert payload['ok'] is True and payload['engine'] == 'paddleocr'
    assert payload['shape_type'] == 'rectangle' and payload['shape_count'] == 1
    assert payload['document'] == document
    assert payload['absolute_path'] == str(source.resolve())
    assert payload['path'] == str(source)
    assert calls == [(source, {'shape_type': 'rectangle',
                              'options': {'text_rec_score_thresh': 0.6}})] * 2
    assert source.read_bytes() == before
    assert list(source.parent.iterdir()) == [source]


@pytest.mark.parametrize('body,expected', [
    (PAYLOAD, {'root': 'synthetic', 'path': 'image.png', 'shape_type': 'rectangle',
               'options': {'text_det_thresh': 0.2}}),
    ({'absolute_path': 'C:/synthetic/image.png'},
     {'path': '', 'absolute_path': 'C:/synthetic/image.png', 'shape_type': 'polygon', 'options': {}}),
])
def test_remote_ocr_transport_projection(boundary, monkeypatch, body, expected):
    boundary.entry.mode = 'remote'
    seen = []
    payload = {'ok': True, 'engine': 'peer-engine', 'document': {'shapes': []}}

    def fetch(entry, method, path, **kwargs):
        seen.append((entry, method, path, kwargs))
        return payload, None

    monkeypatch.setattr(devices, '_fetch_remote_json', fetch)
    response = boundary.client.post(URLS[1], json=body)
    assert response.status_code == 200 and response.json() == payload
    assert seen == [(boundary.entry, 'POST', '/fs/ocr', {'json_body': expected})]
    assert not boundary.calls


def test_remote_error_passes_through(boundary, monkeypatch):
    boundary.entry.mode = 'remote'
    remote = requests.Response()
    remote.status_code = 503
    remote.headers['content-type'] = 'application/json'
    remote._content = b'{"detail":"remote inference unavailable"}'
    monkeypatch.setattr(devices, '_fetch_remote_json', lambda *a, **k: (None, remote))
    response = boundary.client.post(URLS[1], json=PAYLOAD)
    assert response.status_code == 503
    assert response.json() == {'detail': 'remote inference unavailable'}
    assert not boundary.calls


@pytest.mark.parametrize('mode', ['local', 'remote'])
@pytest.mark.parametrize('state,status', [('missing', 404), ('other-owner', 404), ('inactive', 400)])
def test_device_permissions_precede_preview_and_transport(boundary, mode, state, status):
    boundary.entry.mode = mode
    if state == 'missing':
        boundary.session.get = lambda *a: None
    elif state == 'other-owner':
        boundary.entry.user_id = 8
    else:
        boundary.entry.is_active = False
    response = boundary.client.post(URLS[1], json=PAYLOAD)
    assert response.status_code == status
    assert not boundary.calls


def test_authentication_precedes_preview(boundary):
    def denied():
        raise HTTPException(401, 'synthetic unauthenticated')

    boundary.app.dependency_overrides[devices.get_current_user_from_token] = denied
    for mode in ('local', 'remote'):
        boundary.entry.mode = mode
        assert boundary.client.post(URLS[1], json=PAYLOAD).status_code == 401
    assert not boundary.calls


@pytest.mark.parametrize('invalid', [{'shape_type': 'circle'}, {'options': []}, {'path': {}}])
def test_request_validation_precedes_preview(boundary, invalid):
    for url in URLS:
        response = boundary.client.post(url, json=invalid)
        assert response.status_code == 422
    assert not boundary.calls


def test_legacy_exports_share_application_and_request_type():
    from backend.core.ocr.file_preview import preview_file_ocr
    from backend.core.resources.filesystem_contracts import OcrPreviewRequest

    assert fs.build_ocr_preview_response is preview_file_ocr
    assert devices.build_ocr_preview_response is preview_file_ocr
    assert fs.OcrPreviewRequest is devices.OcrPreviewRequest is OcrPreviewRequest
