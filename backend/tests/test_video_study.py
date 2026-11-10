import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.video_study import router
from backend.core.access.auth import get_current_user_from_token
from backend.core import video_study


def test_study_stream_ranges_and_scoped_ticket(tmp_path, monkeypatch):
    directory = tmp_path / 'BV17C4P6CE5f'
    directory.mkdir()
    media = tmp_path / 'video.mp4'
    media.write_bytes(b'0123456789')
    (directory / 'media.json').write_text(json.dumps({
        'title': 'Sample', 'duration': 10, 'video_path': str(media),
    }))
    (directory / 'subtitles.json').write_text(json.dumps({
        'source': 'test', 'segments': [{'start': 1.25, 'end': 2.5, 'text': 'Hello'}],
    }))
    monkeypatch.setattr(video_study, 'study_directory', lambda _: directory)
    app = FastAPI()
    app.include_router(router, prefix='/api/video-study')
    client = TestClient(app)
    assert client.get('/api/video-study/BV17C4P6CE5f').status_code == 401
    app.dependency_overrides[get_current_user_from_token] = lambda: object()
    study = client.get('/api/video-study/BV17C4P6CE5f').json()
    assert 'video_path' not in study
    response = client.get(study['media_url'], headers={'Range': 'bytes=4-6'})
    assert response.status_code == 206
    assert response.content == b'456'
    assert response.headers['content-range'] == 'bytes 4-6/10'
    assert client.get(study['media_url'].replace('BV17C4P6CE5f', 'BV1234567890')).status_code == 401
    assert client.get('/api/video-study/BV17C4P6CE5f/media?ticket=invalid').status_code == 401
    assert '00:00:01.250 --> 00:00:02.500' in client.get('/api/video-study/BV17C4P6CE5f/subtitles.vtt').text


def test_id_rejects_path_traversal():
    import pytest
    with pytest.raises(ValueError):
        video_study.study_directory('../outside')


def test_direct_stream_validation():
    import time
    import pytest
    from backend.core.bilibili_stream import validate_stream
    def payload(url):
        return {'code': 0, 'data': {'quality': 64, 'timelength': 123000, 'durl': [{'url': url}]}}
    result = validate_stream(payload(f'https://upos.example.bilivideo.com/video.mp4?deadline={int(time.time()) + 3600}'))
    assert result['quality'] == 64
    assert result['duration'] == 123
    for url in ['https://evil.example/video', 'http://upos.bilivideo.com/video',
                'https://bilivideo.com.evil.example/video', 'https://upos.bilivideo.com/video?deadline=1']:
        with pytest.raises(ValueError):
            validate_stream(payload(url))
    with pytest.raises(ValueError):
        validate_stream({'code': -403})


def test_online_api_auth_and_safe_failure(monkeypatch):
    from backend.core import bilibili_stream
    app = FastAPI()
    app.include_router(router, prefix='/api/video-study')
    client = TestClient(app)
    assert client.get('/api/video-study/BV17C4P6CE5f/online').status_code == 401
    app.dependency_overrides[get_current_user_from_token] = lambda: object()
    monkeypatch.setattr(bilibili_stream, 'resolve_bilibili_stream', lambda *a, **kw: {'url': 'https://cdn.bilivideo.com/test'})
    assert client.get('/api/video-study/BV17C4P6CE5f/online').status_code == 200
    def fail(*a, **kw):
        raise RuntimeError('secret signed URL')
    monkeypatch.setattr(bilibili_stream, 'resolve_bilibili_stream', fail)
    response = client.get('/api/video-study/BV17C4P6CE5f/online')
    assert response.status_code == 503
    assert 'secret' not in response.text
