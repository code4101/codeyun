import json
from types import SimpleNamespace
import pytest
from backend.core import video_study_library as library, video_study, video_study_bilibili_import as importer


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
    assert library.library_group('chan')['items'][0]['title'] == 'C'
    library.library_group('bilibili', action='move', item_id='BV17C4P6CE5f')
    library.library_group('bilibili', action='delete', item_id=b)
    assert len(library.library_group('bilibili')['folders']) == 1


@pytest.mark.parametrize('platform_subtitle', [True, False])
def test_bilibili_import_uses_subtitle_or_asr_and_reuses_result(tmp_path, monkeypatch, platform_subtitle):
    from backend.core import video_study_tools, dp_browser, video_study_import, media_download, settings
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(settings, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(importer, 'library_group', lambda *a, **kw: {})
    def read(path, params):
        if 'web-interface' in path:
            return {'title':'Example','duration':10,'aid':1,'cid':2,'pages':[{}]}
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
    result=importer.import_bilibili_study('BV17C4P6CE5f')
    assert result['title']=='Example'
    assert calls == ([] if platform_subtitle else ['download','asr'])
    assert video_study.load_study(result['id'])['segments'][0]['start']==1
    importer.import_bilibili_study(result['id'])
    assert calls == ([] if platform_subtitle else ['download','asr'])


def test_group_api_requires_auth_and_remote_only_study_is_playable(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.api.video_study import router
    from backend.core.access.auth import get_current_user_from_token
    monkeypatch.setattr(video_study,'get_settings',lambda: SimpleNamespace(data_dir=tmp_path))
    directory=video_study.study_directory('BV17C4P6CE5f');directory.mkdir(parents=True)
    (directory/'media.json').write_text(json.dumps({'title':'Remote','duration':10}))
    (directory/'subtitles.json').write_text(json.dumps({'source':'bilibili:ai-zh','segments':[]}))
    app=FastAPI();app.include_router(router,prefix='/api/video-study');client=TestClient(app)
    assert client.get('/api/video-study/groups/bilibili').status_code==401
    assert client.post('/api/video-study/imports',json={'url':'BV17C4P6CE5f'}).status_code==401
    app.dependency_overrides[get_current_user_from_token]=lambda: SimpleNamespace(id=1)
    result=client.get('/api/video-study/BV17C4P6CE5f')
    assert result.status_code==200 and result.json()['media_url']==''
    assert client.post('/api/video-study/imports',json={'url':'invalid'}).status_code==422
