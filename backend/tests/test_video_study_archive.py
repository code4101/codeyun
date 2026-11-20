import json
from types import SimpleNamespace
import pytest
from backend.core.video import study as video_study
from backend.core.video.archive import plan_video_archive


def test_archive_rejects_system_disk():
    with pytest.raises(ValueError, match='非 C'):
        plan_video_archive('unused', 'C:/should-not-create-video-archive')


def test_trusted_external_media_root_keeps_containment(tmp_path, monkeypatch):
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path / 'data'))
    vid = 'BV17C4P6CE5f'
    directory = video_study.study_directory(vid); directory.mkdir(parents=True)
    archive = tmp_path / 'archive'; archive.mkdir()
    video = archive / 'video.mp4'; video.write_bytes(b'media')
    meta = {'video_path': str(video), 'media_root': str(archive)}
    (directory / 'media.json').write_text(json.dumps(meta))
    assert video_study.study_media_path(vid) == video
    outside = tmp_path / 'outside.mp4'; outside.write_bytes(b'media')
    meta['video_path'] = str(outside)
    (directory / 'media.json').write_text(json.dumps(meta))
    with pytest.raises(FileNotFoundError):
        video_study.study_media_path(vid)


def test_preview_is_replaced_by_full_download_before_counting(tmp_path, monkeypatch):
    from backend.core.video import archive
    from backend.core.devices import dp_browser
    from backend.core import media_download
    from backend.core.video import imports as video_study_import
    monkeypatch.setattr(video_study,'get_settings',lambda:SimpleNamespace(data_dir=tmp_path/'data'))
    vid='BV17C4P6CE5f';directory=video_study.study_directory(vid);directory.mkdir(parents=True)
    (directory/'media.json').write_text(json.dumps({'title':'Video','duration':100}))
    root=tmp_path/'archive';root.mkdir()
    monkeypatch.setattr(archive,'plan_video_archive',lambda *a:(root,[{'id':vid,'title':'Video','duration':100}]))
    monkeypatch.setattr(dp_browser,'connect_codeyun_dp_browser',lambda:SimpleNamespace(new_tab=lambda *a,**k:SimpleNamespace(close=lambda:None)))
    calls=[]
    def download(url,*,root_dir,**kwargs):
        calls.append(root_dir);root_dir.mkdir(exist_ok=True);p=root_dir/'video.mp4';p.write_bytes(b'media')
        return SimpleNamespace(video_path=str(p))
    monkeypatch.setattr(media_download,'download_bilibili_media',download)
    monkeypatch.setattr(video_study_import,'probe_video',lambda p:{'has_audio':True,'duration':100 if p.parent==root/'full' else 10})
    result=archive.archive_video_collection('folder',str(root))
    assert calls==[root,root/'full']
    assert len(result['done'])==1 and not result['failed']
    assert video_study.study_media_path(vid)==root/'full'/'video.mp4'
