import json
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.core.video import study as video_study
from backend.core.video import imports as importer
from backend.api.routes.video.video_study import router
from backend.core.access.auth import get_current_user_from_token


def test_speech_ranges_preserve_silence_and_bound_long_speech():
    sr = 16000
    samples = np.r_[np.zeros(sr), np.ones(sr) * .1, np.zeros(sr), np.ones(20 * sr) * .1]
    ranges = importer.speech_ranges(samples)
    assert len(ranges) == 3
    assert .8 < ranges[0][0] <= 1
    assert 2 <= ranges[0][1] < 2.3
    assert ranges[1][0] > ranges[0][1]
    assert all(0 < end - start <= 15.02 for start, end in ranges)
    assert importer.speech_ranges(np.zeros(sr)) == []


def test_bounded_plan_deduplicates_titles_and_does_not_transcribe(tmp_path, monkeypatch):
    for name, size in [('2024_0101_lesson.mp4', 1), ('2026_0101_lesson.mp4', 2),
                       ('2024_0101_long.mp4', 3), ('2024_0101_other.mp4', 4)]:
        (tmp_path / name).write_bytes(b'x' * size)
    monkeypatch.setattr(importer, 'probe_video', lambda p: {
        'duration': 200 if 'long' in p.name else 40, 'has_audio': True, 'has_subtitles': False})
    plan = importer.plan_local_import(tmp_path, max_videos=3, max_total_seconds=90)
    assert [x['title'] for x in plan['selected']] == ['lesson', 'other']
    assert plan['selected_seconds'] == 80
    assert not (tmp_path / 'video-study').exists()
    with pytest.raises(ValueError):
        importer.plan_local_import(tmp_path, max_videos=100)


def test_local_reference_cache_scoped_stream_and_source_change(tmp_path, monkeypatch):
    data = tmp_path / 'data'
    source = tmp_path / 'originals'
    source.mkdir()
    path = source / '2024_0101_lesson.mp4'
    path.write_bytes(b'0123456789')
    settings = lambda: SimpleNamespace(data_dir=data)
    monkeypatch.setattr(video_study, 'get_settings', settings)
    monkeypatch.setattr(importer, 'get_settings', settings)
    model = data / 'models' / 'wechat-sensevoice-int8-20240717'
    model.mkdir(parents=True)
    (model / 'manifest.json').write_text(json.dumps({'files': {'model.int8.onnx': 'model-hash'}}))
    monkeypatch.setattr(importer, 'probe_video', lambda p: {
        'duration': 10, 'has_audio': True, 'has_subtitles': False})
    calls = []
    def transcribe(p, m):
        calls.append(p)
        return {'source': 'local-test', 'processing_seconds': 1,
                'segments': [{'start': 1, 'end': 3, 'text': '示例'}]}
    monkeypatch.setattr(importer, 'transcribe_local_video', transcribe)
    result = importer.import_local_video(path, root=source)
    assert not result['cached']
    video_id = result['id']
    assert video_study.study_media_path(video_id) == path
    assert importer.import_local_video(path, root=source)['cached']
    assert len(calls) == 1
    assert len(video_study.list_studies()) == 1
    assert video_study.load_study(video_id)['source_type'] == 'local'
    assert not list((data / 'video-study').rglob('*.mp4'))
    app = FastAPI()
    app.include_router(router, prefix='/api/video-study')
    client = TestClient(app)
    assert client.get(f'/api/video-study/{video_id}').status_code == 401
    app.dependency_overrides[get_current_user_from_token] = lambda: object()
    study = client.get(f'/api/video-study/{video_id}').json()
    assert 'video_path' not in study and 'source_root' not in study
    response = client.get(study['media_url'], headers={'Range': 'bytes=4-6'})
    assert response.status_code == 206 and response.content == b'456'
    assert client.get(f'/api/video-study/{video_id}/online').status_code == 422
    assert client.get(f'/api/video-study/{video_id}/danmaku').json()['items'] == []
    assert client.get(f'/api/video-study/{video_id}/comments').json()['items'] == []
    with pytest.raises(ValueError):
        importer.import_local_video(path, root=model)
    path.write_bytes(b'changed')
    with pytest.raises(FileNotFoundError):
        video_study.study_media_path(video_id)
    with pytest.raises(ValueError, match='显式迁移'):
        importer.import_local_video(path, root=source)


def test_over_budget_does_not_run_recognition(tmp_path, monkeypatch):
    path = tmp_path / 'long.mp4'
    path.write_bytes(b'x')
    monkeypatch.setattr(importer, 'probe_video', lambda p: {
        'duration': 121, 'has_audio': True, 'has_subtitles': False})
    with pytest.raises(ValueError, match='预算'):
        importer.import_local_video(path, root=tmp_path, max_seconds=120)
