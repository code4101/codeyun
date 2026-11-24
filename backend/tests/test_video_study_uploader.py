from types import SimpleNamespace
from datetime import datetime, timezone

import pytest

from backend.core.video import study as video_study
from backend.core.video import library as video_study_library
from backend.core.video import bilibili_import as importer
from backend.core.video import bilibili_catalog as batch


def stamp(when):
    return int(datetime.fromisoformat(when).replace(tzinfo=timezone.utc).timestamp())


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
        set=SimpleNamespace(load_mode=SimpleNamespace(none=lambda: None))
        def __init__(self):
            self.listen = SimpleNamespace(start=lambda target: None, wait=self.packet)
        def get(self, url, **kwargs):
            assert '/1/upload/video' in url
        def packet(self, **kwargs):
            body = {'code': 0, 'data': {'page': {'pn': self.page, 'ps': 1, 'count': 2},
                'list': {'vlist': [{'bvid': ids[self.page-1], 'title': 'Title', 'length': '01:00',
                                    'mid': 1, 'created': stamp('2026-01-01T00:00:00')}]}}}
            return SimpleNamespace(response=SimpleNamespace(body=body))
        def ele(self, selector, **kwargs):
            assert '下一页' in selector
            return SimpleNamespace(click=self.advance)
        def advance(self, **kwargs):
            self.page += 1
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
    assert next(row for row in video_study.list_studies() if row['id'] == ids[1])['published_at'] == stamp('2026-01-01T00:00:00')
    assert {v['parent'] for v in video_study_library.library_group('bilibili')['items']}=={folder}
    tree=video_study_library.library_group('bilibili',action='create',name='Curated',parent=folder)
    child=next(f['id'] for f in tree['folders'] if f['name']=='Curated')
    video_study_library.library_group('bilibili',action='move',item_id=ids[0],parent=child)
    tab.page=1
    assert importer.sync_bilibili_uploader(1,parent=folder)['created']==0
    assert next(v['parent'] for v in video_study_library.library_group('bilibili')['items'] if v['id']==ids[0])==child
    tab.page=2
    with pytest.raises(ValueError, match='分页'):
        batch.list_bilibili_uploader_videos(1)


def test_batch_import_matches_shanghai_month_and_skips_existing_in_any_folder(tmp_path, monkeypatch):
    from backend.core.video import tools

    settings = lambda: SimpleNamespace(data_dir=tmp_path)
    monkeypatch.setattr(video_study, 'get_settings', settings)
    monkeypatch.setattr(video_study_library, 'get_settings', settings)
    target = video_study_library.library_group('bilibili', action='create', name='目标')['folders'][0]['id']
    existing, fresh, older, newer = ['BV17C4P6CE5f', 'BV1x2WT6tEfY', 'BV157Wd6kEwB', 'BV1kZWX62ENY']
    owner = {'mid': 123, 'name': '作者'}
    assert batch.register_bilibili_catalog_entry({'id': existing, 'title': '保留', 'duration': 60},
                                                owner=owner, parent=None)
    rows = [dict(id=id, title=id, duration=60, published_at=stamp(time)) for id, time in [
        (older, '2025-12-31T15:59:59'), (fresh, '2025-12-31T16:00:00'),
        (existing, '2026-01-15T00:00:00'), (newer, '2026-01-31T16:00:00'),
    ]]
    reads = []
    monkeypatch.setattr(batch, 'list_bilibili_uploader_videos', lambda *a, **kw: rows)
    def read(path, params):
        reads.append(params['bvid'])
        return {'owner': owner}
    monkeypatch.setattr(tools, 'read_bilibili_api', read)
    scope = batch.BilibiliImportScope(parent=target, mid=123, year=2026, month=1)
    assert batch.import_bilibili_scope(scope) == {'total': 2, 'created': 1, 'existing': 1}
    library = {item['id']: item for item in video_study_library.library_group('bilibili')['items']}
    assert set(library) == {fresh, existing}
    assert library[existing]['title'] == '保留' and library[existing]['parent'] is None
    assert library[fresh]['parent'] == target and video_study.load_study(fresh)['subtitle_status'] == 'catalog'
    assert batch.import_bilibili_scope(scope) == {'total': 2, 'created': 0, 'existing': 2}
    assert reads == [fresh]


def test_collection_batch_requires_complete_source_and_preserves_series_membership(tmp_path, monkeypatch):
    from backend.core.video import tools

    settings = lambda: SimpleNamespace(data_dir=tmp_path)
    monkeypatch.setattr(video_study, 'get_settings', settings)
    monkeypatch.setattr(video_study_library, 'get_settings', settings)
    ids = ['BV17C4P6CE5f', 'BV1x2WT6tEfY']
    episodes = [{'bvid': id, 'title': id, 'arc': {'duration': 60, 'pubdate': stamp('2026-01-01T00:00:00')}} for id in ids]
    season = {'id': 44, 'title': '官方合集', 'ep_count': 3, 'sections': [{'episodes': episodes}]}
    monkeypatch.setattr(tools, 'read_bilibili_api', lambda *a, **kw: {'owner': {'mid': 123}, 'ugc_season': season})
    scope = batch.BilibiliImportScope(collection_id='44', collection_seed=ids[0])
    with pytest.raises(ValueError, match='完整'):
        batch.import_bilibili_scope(scope)
    assert not video_study.list_studies()
    season['ep_count'] = 2
    assert batch.import_bilibili_scope(scope)['created'] == 2
    assert all(v['series'] == [{'id': 'bilibili:44', 'name': '官方合集'}]
               for v in video_study_library.library_group('bilibili')['items'])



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
