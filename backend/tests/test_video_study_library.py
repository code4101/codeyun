import json
from datetime import datetime
from types import SimpleNamespace
import pytest
from backend.core.video.chan_dates import chan_filename_timestamp, chan_timeline_date
from backend.core.video import library
from backend.core.video import study as video_study
from backend.core.video import bilibili_import as importer


def test_group_tree_persistence_cycles_and_group_boundaries(tmp_path, monkeypatch):
    monkeypatch.setattr(library, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(library, 'chan_resource_tree', lambda: {'folders': [], 'items': []})
    monkeypatch.setattr(library, 'list_studies', lambda: [
        {'id': 'BV17C4P6CE5f', 'title': 'B', 'duration': 1},
        {'id': 'local-' + 'a'*24, 'title': 'C', 'duration': 1}])
    a = library.library_group('bilibili', action='create', name='数学')['folders'][0]['id']
    b = library.library_group('bilibili', action='create', name='课程', parent=a)['folders'][1]['id']
    with pytest.raises(ValueError):
        library.library_group('bilibili', action='move', item_id=a, parent=b)
    with pytest.raises(ValueError):
        library.library_group('bilibili', action='create', name='数学')
    with pytest.raises(ValueError):
        library.library_group('chan', action='move', item_id='BV17C4P6CE5f')
    result = library.library_group('bilibili', action='move', item_id='BV17C4P6CE5f', parent=b)
    assert result['items'][0]['parent'] == b
    with pytest.raises(ValueError):
        library.library_group('bilibili', action='delete', item_id=b)
    library.library_group('bilibili', action='move', item_id='BV17C4P6CE5f')
    library.library_group('bilibili', action='delete', item_id=b)
    assert len(library.library_group('bilibili')['folders']) == 1


def test_chan_tree_reuses_catalog_operations_without_moving_files(tmp_path, monkeypatch):
    import os
    from backend.core.video import chan_transcription as chan
    root = tmp_path / '真实目录'; (root / '2024' / '空目录').mkdir(parents=True)
    video = root / '2024' / '原文件名.mp4'; video.write_bytes(b'video')
    os.utime(video, (1, 1))
    monkeypatch.setattr(chan, 'CHAN_ROOT', root)
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path/'data'))
    monkeypatch.setattr(library, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path/'data'))
    monkeypatch.setattr(chan, 'probe_video', lambda p: {'has_audio':True,'duration':10})
    tree = library.library_group('chan')
    assert {f['name'] for f in tree['folders']} == {'2024','空目录'}
    item = tree['items'][0]; assert item['title'] == video.name
    assert item['parent'] == next(f['id'] for f in tree['folders'] if f['name']=='2024')
    directory = video_study.study_directory(item['id'])
    (directory/'my-subtitles-1.json').write_text('keep corrections')
    renamed=root/'2024'/'改名后.mp4';video.rename(renamed)
    tree=library.library_group('chan')
    assert tree['items'][0]['id'] == item['id']
    assert tree['items'][0]['title'] == renamed.name
    assert video_study.study_media_path(item['id']) == renamed
    assert (directory/'my-subtitles-1.json').read_text() == 'keep corrections'
    renamed.rename(video)
    assert library.library_group('chan')['items'][0]['id'] == item['id']
    assert video_study.study_media_path(item['id']) == video
    virtual = library.library_group('chan', action='create', name='专题')
    target = next(folder['id'] for folder in virtual['folders'] if folder['name'] == '专题')
    empty = next(folder['id'] for folder in virtual['folders'] if folder['name'] == '空目录')
    library.library_group('chan', action='rename', item_id=empty, name='新显示名')
    library.library_group('chan', action='move', item_id=empty, parent=target)
    library.library_group('chan', action='move', item_id=item['id'], parent=target)
    library.library_group('chan', action='set-series', item_id=item['id'], name='大乘')
    tree = library.library_group('chan')
    assert tree['items'][0]['parent'] == target
    assert tree['items'][0]['series'] == [{'id': 'manual:大乘', 'name': '大乘'}]
    assert next(folder for folder in tree['folders'] if folder['id'] == empty)['name'] == '新显示名'
    assert next(folder for folder in tree['folders'] if folder['id'] == empty)['parent'] == target
    assert video_study.study_media_path(item['id']) == video
    library.library_group('chan', action='delete', item_id=empty)
    assert (root/'2024'/'空目录').is_dir()
    assert empty not in {folder['id'] for folder in library.library_group('chan')['folders']}
    video.unlink()
    assert library.library_group('chan')['items'] == []


@pytest.mark.parametrize(('filename', 'date'), [
    ('v_6597536ee4b0d3a962a74229_20231207杨婉老师：大乘自性定', '2023-12-07T00:00:00+08:00'),
    ('20210904_190918_20210820惟海', '2021-08-20T00:00:00+08:00'),
    ('20210904_190918_惟海', '2021-09-04T19:09:18+08:00'),
    ('2023-02-30补录_2024年2月29日禅课', '2024-02-29T00:00:00+08:00'),
    ('v_120231207abcd12345678901_5.5号第七天第三堂课', None),
])
def test_chan_dates_use_first_valid_full_date(filename, date):
    assert chan_filename_timestamp(filename) == (int(datetime.fromisoformat(date).timestamp()) if date else None)


def test_chan_date_falls_back_to_creation_not_modification():
    path = SimpleNamespace(stem='5.5号第七天第三堂课', stat=lambda: SimpleNamespace(st_birthtime=1690000000, st_mtime=1700000000))
    assert chan_timeline_date(path) == (1690000000, 'file_creation')


def test_collection_sync_classifies_existing_members_without_moving_them(tmp_path, monkeypatch):
    monkeypatch.setattr(library, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    videos = [{'id': 'BV1C64y1N7pZ', 'title': '首集'}, {'id': 'BV1ST4y1q7WS', 'title': '另一个成员'}]
    monkeypatch.setattr(library, 'list_studies', lambda: videos)
    season = {'id': 161922, 'title': '党史', 'ep_count': 3, 'sections': [{'episodes': [
        {'bvid': video['id']} for video in videos] + [{'bvid': 'BV1D5411f7ch'}]}]}
    importer.sync_bilibili_collection(videos[0]['id'], {'ugc_season': season})
    folder = library.library_group('bilibili', action='create', name='原目录')['folders'][0]['id']
    library.library_group('bilibili', action='move', item_id=videos[1]['id'], parent=folder)
    library.library_group('bilibili', action='set-series', item_id=videos[0]['id'], name='个人专题')
    first, second = library.library_group('bilibili')['items']
    source = {'id': 'bilibili:161922', 'name': '党史'}
    assert first['series'] == [source, {'id': 'manual:个人专题', 'name': '个人专题'}]
    assert second['series'] == [source] and second['parent'] == folder
    assert first['parent'] is None
    importer.sync_bilibili_collection(videos[0]['id'], {'ugc_season': {**season, 'title': '新合集名', 'sections': []}})
    videos.append({'id': 'BV1D5411f7ch', 'title': '后来导入'})
    for item in library.library_group('bilibili')['items']:
        assert item['series'][0] == {'id': 'bilibili:161922', 'name': '新合集名'}
    cleared = library.library_group('bilibili', action='set-series', item_id=videos[0]['id'])['items'][0]
    assert len(cleared['series']) == 1 and cleared['manual_series'] == ''


@pytest.mark.parametrize('platform_subtitle', [True, False])
def test_bilibili_import_uses_subtitle_or_asr_and_reuses_result(tmp_path, monkeypatch, platform_subtitle):
    from backend.core.video import tools as video_study_tools
    from backend.core.devices import dp_browser
    from backend.core.video import imports as video_study_import
    from backend.core import media_download
    from backend.core import settings
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(library, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(settings, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(importer, 'library_group', lambda *a, **kw: {})
    def read(path, params):
        if 'web-interface' in path:
            return {'title':'Example','duration':10,'aid':1,'cid':2,'pages':[{}],'pubdate':1700000000,
                    'ugc_season': {'id': 1, 'title': 'Series'}}
        return {'subtitle':{'subtitles':[{'lan':'ai-zh','subtitle_url':'https://example.com/sub'}] if platform_subtitle else []}}
    monkeypatch.setattr(video_study_tools, 'read_bilibili_api', read)
    class Tab:
        def run_js(self, *args, **kwargs):
            return {'body':[{'from':1,'to':2,'content':'字幕'}]}
        def close(self): pass
    monkeypatch.setattr(dp_browser, 'connect_codeyun_dp_browser', lambda: SimpleNamespace(new_tab=lambda *a, **kw: Tab()))
    calls=[]
    monkeypatch.setattr(media_download, 'download_bilibili_media', lambda *a, **kw: calls.append('download') or SimpleNamespace(video_path=str(tmp_path/'video.mp4')))
    monkeypatch.setattr(video_study_import, 'transcribe_local_video', lambda *a: calls.append('asr') or {
        'source':'local-test','segments':[{'start':1,'end':2,'text':'语音'}]})
    from backend.core.jobs import local_runtime
    queued=[]
    monkeypatch.setattr(local_runtime, 'submit_local_job_once', lambda **kw: queued.append(kw))
    result=importer.import_bilibili_study('BV17C4P6CE5f')
    assert calls == []
    assert video_study.load_study(result['id'])['segments'] == []
    listed = video_study.list_studies()[0]
    assert listed['id'] == result['id']
    assert listed['published_at'] == 1700000000
    assert library.library_group('bilibili')['items'][0]['series'] == [{'id': 'bilibili:1', 'name': 'Series'}]
    assert queued[0]['job_type'] == 'video_study_subtitles'
    importer.prepare_bilibili_subtitles(result['id'])
    assert result['title']=='Example'
    assert calls == ([] if platform_subtitle else ['download','asr'])
    assert video_study.load_study(result['id'])['segments'][0]['start']==1
    importer.import_bilibili_study(result['id'])
    importer.prepare_bilibili_subtitles(result['id'])
    assert calls == ([] if platform_subtitle else ['download','asr'])


def test_backfill_uses_verified_collection_dates_and_preserves_existing_assets(tmp_path, monkeypatch):
    from backend.core.video import tools as video_study_tools
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    first, sibling, existing, other = ('BV1aaaaaaaaa', 'BV1bbbbbbbbb', 'BV1ccccccccc', 'BV1ddddddddd')
    for video_id in (first, sibling, existing, other):
        directory = video_study.study_directory(video_id)
        directory.mkdir(parents=True)
        importer.write_asset(directory, 'media', {'title': video_id, 'duration': 10, 'owner': {'mid': 17},
                                                   'published_at': 1690000000 if video_id == existing else None})
        importer.write_asset(directory, 'subtitles', {'source': 'platform', 'segments': []})
    timestamps = {first: 1700000000, sibling: 1710000000, existing: 1730000000}
    calls = []

    def read(path, params):
        assert path == '/x/web-interface/view'
        calls.append(params['bvid'])
        if params['bvid'] == other:
            return {'ctime': 1800000000}
        return {'pubdate': timestamps[first], 'ugc_season': {'sections': [{'episodes': [
            {'bvid': video_id, 'arc': {'pubdate': stamp}} for video_id, stamp in timestamps.items()
        ]}]}}

    monkeypatch.setattr(video_study_tools, 'read_bilibili_api', read)
    monkeypatch.setattr(importer.time, 'sleep', lambda _: None)
    assert importer.backfill_bilibili_publication_dates() == {'covered': 2, 'missing': [other], 'errors': []}
    assert calls == [first, other]
    assert {row['id']: row['published_at'] for row in video_study.list_studies()} == {
        first: timestamps[first], sibling: timestamps[sibling], existing: 1690000000, other: None,
    }
    assert video_study.load_study(sibling)['subtitle_source'] == 'platform'
    assert importer.backfill_bilibili_publication_dates([first, sibling])['covered'] == 0


def test_group_api_requires_auth_and_remote_only_study_is_playable(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.api.routes.video.video_study import router
    from backend.core.access.auth import get_current_user_from_token
    monkeypatch.setattr(video_study,'get_settings',lambda: SimpleNamespace(data_dir=tmp_path))
    directory=video_study.study_directory('BV17C4P6CE5f');directory.mkdir(parents=True)
    (directory/'media.json').write_text(json.dumps({'title':'Remote','duration':10}))
    app=FastAPI();app.include_router(router,prefix='/api/video-study');client=TestClient(app)
    assert client.get('/api/video-study/groups/bilibili').status_code==401
    assert client.post('/api/video-study/imports',json={'url':'BV17C4P6CE5f'}).status_code==401
    assert client.post('/api/video-study/BV17C4P6CE5f/collection/refresh').status_code==401
    app.dependency_overrides[get_current_user_from_token]=lambda: SimpleNamespace(id=1)
    result=client.get('/api/video-study/BV17C4P6CE5f')
    assert result.status_code==200 and result.json()['media_url']==''
    assert result.json()['segments'] == [] and result.json()['subtitle_status'] == 'pending'
    assert client.post('/api/video-study/imports',json={'url':'invalid'}).status_code==422


def test_subtitle_failure_does_not_remove_imported_video(tmp_path, monkeypatch):
    from backend.core.video import tools as video_study_tools
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    directory=video_study.study_directory('BV17C4P6CE5f');directory.mkdir(parents=True)
    (directory/'media.json').write_text(json.dumps({'title':'Keep','duration':10,'aid':1,'cid':2}))
    def fail(*a, **kw): raise RuntimeError('platform unavailable')
    monkeypatch.setattr(video_study_tools, 'read_bilibili_api', fail)
    with pytest.raises(RuntimeError): importer.prepare_bilibili_subtitles('BV17C4P6CE5f')
    assert video_study.list_studies()[0]['title'] == 'Keep'
    assert video_study.load_study('BV17C4P6CE5f')['subtitle_status'] == 'failed'
def test_local_series_tree_reuses_registered_episodes(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from backend.core.video import library, local_series, study

    data = tmp_path / 'data'
    root = tmp_path / 'series'
    folder = root / '进击的巨人 S04 part1'
    folder.mkdir(parents=True)
    (folder / '01.mkv').write_bytes(b'matroska')
    (folder / 'notes.txt').write_text('not a video')
    (root / 'other').mkdir()
    (root / 'other' / '02.mp4').write_bytes(b'unrelated')
    monkeypatch.setattr(local_series, 'SERIES_ROOT', root)
    monkeypatch.setattr(library, 'get_settings', lambda: SimpleNamespace(data_dir=data))
    monkeypatch.setattr(study, 'get_settings', lambda: SimpleNamespace(data_dir=data))
    calls = []
    def probe(path):
        calls.append(path)
        return {'duration': 100, 'has_audio': True}
    monkeypatch.setattr(local_series, 'probe_video', probe)
    first = library.library_group('titan')
    assert len(first['items']) == 1
    item, = first['items']
    assert item['parent'] == first['folders'][0]['id'] and item['title'] == '第 01 集'
    assert study.study_media_path(item['id']) == folder / '01.mkv'
    assert study.load_study(item['id'])['subtitle_status'] == 'unavailable'
    assert library.library_group('titan')['items'] == first['items']
    assert calls == [folder / '01.mkv']
