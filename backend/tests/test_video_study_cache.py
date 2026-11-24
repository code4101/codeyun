import json
from types import SimpleNamespace

import pytest

from backend.core.video import cache, study


@pytest.fixture
def video(tmp_path, monkeypatch):
    monkeypatch.setattr(study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path / 'metadata'))
    root = tmp_path / 'cache'
    monkeypatch.setattr(cache, 'video_cache_root', lambda: root)
    video_id = 'BV17C4P6CE5f'
    directory = study.study_directory(video_id)
    directory.mkdir(parents=True)
    (directory / 'media.json').write_text(json.dumps({'title': 'Video', 'duration': 100,
        'owner': {'mid': 17}, 'published_at': 1767196800}), encoding='utf-8')
    return video_id, directory, root


@pytest.mark.parametrize('complete', [True, False])
def test_cache_publishes_verified_copy_and_cleans_staging(video, monkeypatch, complete):
    from backend.core import media_download
    from backend.core.devices import dp_browser
    from backend.core.video import imports

    video_id, directory, root = video
    calls = []

    def download(url, *, root_dir, work_dir, **kwargs):
        assert root_dir.is_relative_to(root) and work_dir.is_relative_to(root_dir)
        calls.append(url)
        target = root_dir / 'download.mp4'
        target.write_bytes(b'video')
        return SimpleNamespace(video_path=str(target))

    monkeypatch.setattr(dp_browser, 'connect_codeyun_dp_browser', lambda: object())
    monkeypatch.setattr(media_download, 'download_bilibili_media', download)
    monkeypatch.setattr(imports, 'probe_video', lambda path: {'has_audio': True, 'duration': 100 if complete else 20})
    monkeypatch.setattr(cache.shutil, 'disk_usage', lambda path: SimpleNamespace(free=20 * 1024**3))
    if complete:
        assert cache.cache_bilibili_video(video_id)['cached'] is True
        assert study.study_media_path(video_id) == root / '17' / '2026' / f'{video_id}.mp4'
        assert cache.cache_bilibili_video(video_id)['cached'] is True
        assert 'video_path' not in json.loads((directory / 'media.json').read_text(encoding='utf-8'))
    else:
        with pytest.raises(ValueError, match='未取得完整视频'):
            cache.cache_bilibili_video(video_id)
        with pytest.raises(FileNotFoundError):
            study.study_media_path(video_id)
    assert len(calls) == 1 and not list(root.glob('.download-*'))


def test_cache_never_replaces_primary_media(video, monkeypatch):
    video_id, directory, root = video
    primary = directory / 'primary.mp4'
    primary.write_bytes(b'existing archive')
    metadata_path = directory / 'media.json'
    metadata = json.loads(metadata_path.read_text(encoding='utf-8'))
    metadata.update(video_path=str(primary))
    metadata_path.write_text(json.dumps(metadata), encoding='utf-8')
    assert cache.cache_bilibili_video(video_id)['cached'] is True
    assert study.study_media_path(video_id) == primary and not root.exists()


def test_cache_requests_require_owner_and_submit_only_one_video(video, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.api.routes.video.video_study import router
    from backend.core.access.auth import get_current_user_from_token
    from backend.core.jobs import local_runtime

    video_id, _, _ = video
    app = FastAPI()
    app.include_router(router, prefix='/api/video-study')
    client = TestClient(app)
    url = f'/api/video-study/{video_id}/cache'
    assert client.post(url).status_code == 401
    app.dependency_overrides[get_current_user_from_token] = lambda: SimpleNamespace(id=17)
    calls = []
    monkeypatch.setattr(local_runtime, 'submit_local_job_once', lambda **args: (calls.append(args) or SimpleNamespace(id='run'), True))
    monkeypatch.setattr(local_runtime, 'get_local_job_run', lambda run_id: SimpleNamespace(user_id=18, job_type='video_study_cache', status='succeeded'))
    assert client.post(url).json() == {'run_id': 'run'}
    assert calls[0]['payload'] == {'video_id': video_id, 'owner_id': 17}
    assert client.get('/api/video-study/cache-runs/run').status_code == 404
