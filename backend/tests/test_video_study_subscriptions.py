from types import SimpleNamespace

import pytest

from backend.core.video import subscriptions as service


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(service, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr('backend.core.video.study.list_studies', lambda: [])
    return tmp_path


def video(bvid='BV1Jos36cEPy', stamp=100):
    return {'id': bvid, 'title': '新视频', 'published_at': stamp, 'owner_name': '所长林超'}


def test_initial_only_latest_and_repeated_check_idempotent(store, monkeypatch):
    calls, queries = [], []
    def uploads(mid, **kwargs):
        queries.append(kwargs)
        return [video()]
    monkeypatch.setattr(service, 'uploader_uploads', uploads)
    monkeypatch.setattr(service, 'import_bilibili_study', lambda bvid, **kw: calls.append(bvid))
    service.subscriptions(mid=520155988)
    service.check_subscriptions()
    monkeypatch.setattr('backend.core.video.study.list_studies', lambda: [{'id': 'BV1Jos36cEPy'}])
    service.check_subscriptions()
    assert calls == ['BV1Jos36cEPy']
    assert queries[0]['latest_only'] is True
    assert queries[1]['latest_only'] is False
    assert service.subscriptions()[0]['pending'] == {}


def test_pending_survives_failure_and_retries_even_if_no_longer_in_feed(store, monkeypatch):
    monkeypatch.setattr(service, 'uploader_uploads', lambda *a, **kw: [video()])
    def fail(*a, **kw):
        raise RuntimeError('offline')
    monkeypatch.setattr(service, 'import_bilibili_study', fail)
    service.subscriptions(mid=1)
    with pytest.raises(RuntimeError, match='offline'):
        service.check_subscriptions()
    assert 'BV1Jos36cEPy' in service.subscriptions()[0]['pending']
    monkeypatch.setattr(service, 'uploader_uploads', lambda *a, **kw: [])
    imported = []
    monkeypatch.setattr(service, 'import_bilibili_study', lambda bvid, **kw: imported.append(bvid))
    service.check_subscriptions()
    assert imported == ['BV1Jos36cEPy']
    assert service.subscriptions()[0]['error'] == ''


def dynamic(bvid, stamp, *, pinned=False, kind='DYNAMIC_TYPE_AV', mid=1):
    return {'type': kind, 'modules': {
        'module_author': {'mid': mid, 'pub_ts': stamp, 'is_top': pinned, 'name': 'UP'},
        'module_dynamic': {'major': {'archive': {'bvid': bvid, 'title': bvid}}}}}


def test_pinned_old_post_does_not_stop_pagination_and_reposts_ignored(monkeypatch):
    pages = iter([
        {'items': [dynamic('BV17C4P6CE5f', 1, pinned=True),
                   dynamic('BV1Jos36cEPy', 200, kind='DYNAMIC_TYPE_FORWARD')],
         'has_more': True, 'offset': 'next'},
        {'items': [dynamic('BV1x2WT6tEfY', 150), dynamic('BV17C4P6CE5f', 2)],
         'has_more': True, 'offset': 'older'},
    ])
    monkeypatch.setattr(service, 'read_bilibili_api', lambda *a: next(pages))
    assert [v['id'] for v in service.uploader_uploads(1, since=100)] == ['BV1x2WT6tEfY']


def test_latest_uses_date_not_pin_order(monkeypatch):
    monkeypatch.setattr(service, 'read_bilibili_api', lambda *a: {
        'items': [dynamic('BV17C4P6CE5f', 1, pinned=True), dynamic('BV1Jos36cEPy', 200)],
        'has_more': True})
    assert service.uploader_uploads(1, since=100, latest_only=True)[0]['id'] == 'BV1Jos36cEPy'


def test_failure_isolated_and_disable_preserves_checkpoint(store, monkeypatch):
    service.subscriptions(mid=1)
    service.subscriptions(mid=2)
    def uploads(mid, **kwargs):
        if mid == 1:
            raise ValueError('feed failed')
        return [video()]
    monkeypatch.setattr(service, 'uploader_uploads', uploads)
    monkeypatch.setattr(service, 'import_bilibili_study', lambda *a, **kw: None)
    with pytest.raises(RuntimeError, match='feed failed'):
        service.check_subscriptions()
    rows = service.subscriptions()
    assert not rows[0]['initialized']
    assert rows[1]['initialized'] and rows[1]['completed_at']
    service.subscriptions(mid=2, enabled=False)
    assert service.subscriptions()[1]['checked_at'] == rows[1]['checked_at']
    service.subscriptions(mid=2, remove=True)
    assert len(service.subscriptions()) == 1


def test_repeated_cursor_is_failure_not_partial_success(monkeypatch):
    monkeypatch.setattr(service, 'read_bilibili_api', lambda *a: {
        'items': [], 'has_more': True, 'offset': 'stuck'})
    with pytest.raises(ValueError, match='未前进'):
        service.uploader_uploads(1, since=0)


def test_subscription_api_requires_auth_and_queues_without_waiting(store, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.api.routes.video.video_study import router
    from backend.core.access.auth import get_current_user_from_token
    app = FastAPI()
    app.include_router(router, prefix='/api/video-study')
    client = TestClient(app)
    assert client.get('/api/video-study/subscriptions').status_code == 401
    app.dependency_overrides[get_current_user_from_token] = lambda: object()
    queued = []
    monkeypatch.setattr(service, 'enqueue_subscription_check', lambda: queued.append(1) or 'job-id')
    result = client.put('/api/video-study/subscriptions/520155988', json={})
    assert result.status_code == 200 and result.json()['run_id'] == 'job-id'
    assert client.get('/api/video-study/subscriptions').json()['items'][0]['enabled']
    client.put('/api/video-study/subscriptions/520155988', json={'enabled': False})
    assert queued == [1]
    assert client.put('/api/video-study/subscriptions/0', json={}).status_code == 422
    assert client.delete('/api/video-study/subscriptions/520155988').json() == {'items': []}
