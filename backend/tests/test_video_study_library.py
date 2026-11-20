import json
from types import SimpleNamespace
import pytest
from backend.core.video import library
from backend.core.video import study as video_study
from backend.core.video import bilibili_import as importer


def test_group_tree_persistence_cycles_and_group_boundaries(tmp_path, monkeypatch):
    monkeypatch.setattr(library, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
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


def test_chan_tree_follows_real_folders_and_retains_study_on_move(tmp_path, monkeypatch):
    import os
    from backend.core.video import chan_transcription as chan
    root = tmp_path / '真实目录'; (root / '2024' / '空目录').mkdir(parents=True)
    video = root / '2024' / '原文件名.mp4'; video.write_bytes(b'video')
    os.utime(video, (1, 1))
    monkeypatch.setattr(chan, 'CHAN_ROOT', root)
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path/'data'))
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
    video.unlink()
    assert library.library_group('chan')['items'] == []
    with pytest.raises(ValueError,match='真实文件系统'):
        library.library_group('chan',action='create',name='虚拟目录')


@pytest.mark.parametrize('platform_subtitle', [True, False])
def test_bilibili_import_uses_subtitle_or_asr_and_reuses_result(tmp_path, monkeypatch, platform_subtitle):
    from backend.core.video import tools as video_study_tools
    from backend.core.devices import dp_browser
    from backend.core.video import imports as video_study_import
    from backend.core import media_download
    from backend.core import settings
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(settings, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(importer, 'library_group', lambda *a, **kw: {})
    def read(path, params):
        if 'web-interface' in path:
            return {'title':'Example','duration':10,'aid':1,'cid':2,'pages':[{}],'pubdate':1700000000}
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
    assert queued[0]['job_type'] == 'video_study_subtitles'
    importer.prepare_bilibili_subtitles(result['id'])
    assert result['title']=='Example'
    assert calls == ([] if platform_subtitle else ['download','asr'])
    assert video_study.load_study(result['id'])['segments'][0]['start']==1
    importer.import_bilibili_study(result['id'])
    importer.prepare_bilibili_subtitles(result['id'])
    assert calls == ([] if platform_subtitle else ['download','asr'])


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
