from types import SimpleNamespace
from backend.core.video import study as video_study
from backend.core.video import library as video_study_library
from backend.core.video import bilibili_import as importer


def test_sync_all_pages_preserves_existing_assets(tmp_path, monkeypatch):
    settings = lambda: SimpleNamespace(data_dir=tmp_path)
    monkeypatch.setattr(video_study, 'get_settings', settings)
    monkeypatch.setattr(video_study_library, 'get_settings', settings)
    folder = video_study_library.library_group('bilibili', action='create', name='UP')['folders'][0]['id']
    ids = ['BV17C4P6CE5f', 'BV1x2WT6tEfY']
    d = video_study.study_directory(ids[0]); d.mkdir()
    importer.write_asset(d, 'media', {'title':'Keep', 'duration':60, 'video_path':'original.mp4'})
    importer.write_asset(d, 'subtitles', {'source':'original', 'segments':[]})
    class Tab:
        page=1
        closed=False
        def run_js(self, script):
            if '下一页' in script:
                self.page+=1; return
            return {'text':'共 2 页 / 2 个','active':str(self.page),'items':[{'url':'https://www.bilibili.com/video/'+ids[self.page-1], 'title':'Title', 'duration':'01:00','exclusive':False}]}
        def close(self):self.closed=True
    tab=Tab()
    from backend.core.devices import dp_browser
    from backend.core.video import tools as video_study_tools
    monkeypatch.setattr(dp_browser, 'connect_codeyun_dp_browser', lambda:SimpleNamespace(new_tab=lambda *a,**k:tab))
    monkeypatch.setattr(video_study_tools, 'read_bilibili_api', lambda *a,**k:{'owner':{'mid':1,'name':'UP'}})
    result=importer.sync_bilibili_uploader(1,parent=folder)
    assert result['total']==2 and result['created']==1 and tab.closed
    assert video_study.load_study(ids[0])['subtitle_source']=='original'
    assert video_study.load_study(ids[1])['subtitle_status']=='catalog'
    assert {v['parent'] for v in video_study_library.library_group('bilibili')['items']}=={folder}
    tree=video_study_library.library_group('bilibili',action='create',name='Curated',parent=folder)
    child=next(f['id'] for f in tree['folders'] if f['name']=='Curated')
    video_study_library.library_group('bilibili',action='move',item_id=ids[0],parent=child)
    tab.page=1
    assert importer.sync_bilibili_uploader(1,parent=folder)['created']==0
    assert next(v['parent'] for v in video_study_library.library_group('bilibili')['items'] if v['id']==ids[0])==child



def test_subtitle_queue_failure_keeps_video_playable(tmp_path, monkeypatch):
    settings=lambda:SimpleNamespace(data_dir=tmp_path)
    monkeypatch.setattr(video_study,'get_settings',settings)
    monkeypatch.setattr(video_study_library,'get_settings',settings)
    video_id='BV17C4P6CE5f';directory=video_study.study_directory(video_id);directory.mkdir(parents=True)
    importer.write_asset(directory,'media',{'title':'Playable','duration':60})
    from backend.core.jobs import local_runtime
    def unavailable(**kwargs):raise RuntimeError('scheduler unavailable')
    monkeypatch.setattr(local_runtime,'submit_local_job_once',unavailable)
    assert importer.import_bilibili_study(video_id)['title']=='Playable'
    assert video_study.load_study(video_id)['subtitle_status']=='failed'
