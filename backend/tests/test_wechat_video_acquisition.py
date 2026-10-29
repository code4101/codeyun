"""Type-43 video acquisition: XML identity, unique thumbnail, md5/length/duration verification."""
import hashlib

import pytest

from backend.core.messaging import wechat_resource_acquisition as acquisition

XML = ('wxid_x:\n<?xml version="1.0"?>\n<msg>\n\t<videomsg aeskey="k" length="5" playlength="16" '
       'cdnthumblength="7" md5="{md5}" rawmd5="ffffffffffffffffffffffffffffffff" />\n</msg>')


def message(md5=hashlib.md5(b'video').hexdigest(), local_type=43):
    return {'local_type': local_type, 'local_type_normalized': local_type, 'message_content': XML.format(md5=md5)}


def test_video_identity_comes_from_message_xml():
    video = acquisition.video_message(message())
    assert video == {'md5': hashlib.md5(b'video').hexdigest(), 'length': 5, 'play_length': 16, 'thumb_size': 7}
    assert acquisition.video_message(message(local_type=3)) is None
    with pytest.raises(ValueError):
        acquisition.video_message(message(md5='not-a-md5'))


def test_thumbnail_must_be_unique_by_xml_size(tmp_path):
    folder = tmp_path / 'msg' / 'video' / '2026-10'
    folder.mkdir(parents=True)
    (folder / 'a_thumb.jpg').write_bytes(b'1234567')
    (folder / 'b_thumb.jpg').write_bytes(b'12345678')
    assert acquisition.video_thumbnail(tmp_path, '2026-10', 7).name == 'a_thumb.jpg'
    (folder / 'c_thumb.jpg').write_bytes(b'abcdefg')
    with pytest.raises(ValueError):
        acquisition.video_thumbnail(tmp_path, '2026-10', 7)
    with pytest.raises(ValueError):
        acquisition.video_thumbnail(tmp_path, '2026-10', 99)


def test_verify_video_checks_md5_length_and_duration(tmp_path, monkeypatch):
    path = tmp_path / 'a.mp4'
    path.write_bytes(b'video')
    entry = {'data_size': 5, 'full_md5': hashlib.md5(b'video').hexdigest(), 'play_length': 16}
    monkeypatch.setattr(acquisition, 'video_duration', lambda p: 16.07)
    assert acquisition.verify_video(path, entry) == {'size': 5, 'duration': 16.07}
    monkeypatch.setattr(acquisition, 'video_duration', lambda p: 3.0)
    with pytest.raises(ValueError):
        acquisition.verify_video(path, entry)
    monkeypatch.setattr(acquisition, 'video_duration', lambda p: None)  # no ffprobe: md5/length still decide
    assert acquisition.verify_video(path, entry)['duration'] is None
    with pytest.raises(ValueError):
        acquisition.verify_video(path, {**entry, 'full_md5': '0' * 32})


def test_video_pending_until_exported_original_matches():
    entry = {'data_index': '0', 'datatype': 4, 'data_size': 5, 'full_md5': 'm' * 32}
    thumb_only = {'items': [{'data_index': '0', 'export': {'readable': True, 'kind': 'image', 'variant': 'thumbnail'}}]}
    assert acquisition.pending_attachments([entry], thumb_only)[0]['kind'] == 'video'
    ready = {'items': [{'data_index': '0', 'export': {'readable': True, 'kind': 'video', 'variant': 'standard',
                                                      'md5': 'm' * 32, 'size': 5}}]}
    assert acquisition.pending_attachments([entry], ready) == []
