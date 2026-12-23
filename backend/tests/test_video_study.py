import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.routes.video.video_study import router
from backend.core.access.auth import get_current_user_from_token
from backend.core.video import study as video_study


def test_resource_catalog_lists_multiple_imports_and_requires_auth(tmp_path, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    root = tmp_path / 'video-study'
    for video_id, title in [('BV17C4P6CE5f', 'First'), ('BV1234567890', 'Second')]:
        directory = root / video_id
        directory.mkdir(parents=True)
        media = {'title': title, 'duration': 10}
        if title == 'First':
            media['owner'] = {'mid': 1, 'name': 'Uploader', 'face': 'https://i0.hdslb.com/bfs/face/avatar.jpg'}
        (directory / 'media.json').write_text(json.dumps(media))
        # Catalog must not parse or return large transcripts or local media paths.
        (directory / 'subtitles.json').write_text('')
    (root / 'BV0000000000').mkdir()  # unfinished import
    (root / 'not-a-video').mkdir()
    app = FastAPI()
    app.include_router(router, prefix='/api/video-study')
    client = TestClient(app)
    assert client.get('/api/video-study').status_code == 401
    app.dependency_overrides[get_current_user_from_token] = lambda: object()
    items = client.get('/api/video-study').json()['items']
    assert {item['title'] for item in items} == {'First', 'Second'}
    assert all(set(item) == {'id', 'title', 'duration', 'owner', 'published_at', 'created_at'} for item in items)
    assert all(item['published_at'] is None and isinstance(item['created_at'], int) for item in items)
    assert next(item for item in items if item['title'] == 'First')['owner']['name'] == 'Uploader'
    assert next(item for item in items if item['title'] == 'Second')['owner'] is None


def test_study_stream_ranges_and_scoped_ticket(tmp_path, monkeypatch):
    directory = tmp_path / 'BV17C4P6CE5f'
    directory.mkdir()
    media = tmp_path / 'video.mp4'
    media.write_bytes(b'0123456789')
    (directory / 'media.json').write_text(json.dumps({
        'title': 'Sample', 'duration': 10, 'video_path': str(media),
    }))
    (directory / 'subtitles.json').write_text(json.dumps({
        'source': 'test', 'segments': [{'start': 1.25, 'end': 2.5, 'text': 'Hello'}],
    }))
    monkeypatch.setattr(video_study, 'study_directory', lambda _: directory)
    app = FastAPI()
    app.include_router(router, prefix='/api/video-study')
    client = TestClient(app)
    assert client.get('/api/video-study/BV17C4P6CE5f').status_code == 401
    app.dependency_overrides[get_current_user_from_token] = lambda: object()
    study = client.get('/api/video-study/BV17C4P6CE5f').json()
    assert 'video_path' not in study
    response = client.get(study['media_url'], headers={'Range': 'bytes=4-6'})
    assert response.status_code == 206
    assert response.content == b'456'
    assert response.headers['content-range'] == 'bytes 4-6/10'
    assert client.get(study['media_url'].replace('BV17C4P6CE5f', 'BV1234567890')).status_code == 401
    assert client.get('/api/video-study/BV17C4P6CE5f/media?ticket=invalid').status_code == 401
    assert '00:00:01.250 --> 00:00:02.500' in client.get('/api/video-study/BV17C4P6CE5f/subtitles.vtt').text


def test_study_get_records_viewer_activity(tmp_path, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    video_id = 'BV17C4P6CE5f'
    directory = video_study.study_directory(video_id)
    directory.mkdir(parents=True)
    (directory / 'media.json').write_text(json.dumps({'title': 'Sample', 'duration': 10}), encoding='utf-8')
    (directory / 'subtitles.json').write_text(json.dumps({
        'source': 'test', 'segments': [{'start': 1, 'end': 2, 'text': 'Hello'}],
    }), encoding='utf-8')
    app = FastAPI()
    app.include_router(router, prefix='/api/video-study')
    app.dependency_overrides[get_current_user_from_token] = lambda: object()
    client = TestClient(app)
    response = client.get(f'/api/video-study/{video_id}?playing=true&position=12.5')
    assert response.status_code == 200
    items = json.loads((tmp_path / 'video-study' / 'activity.json').read_text(encoding='utf-8'))['items']
    assert items[video_id]['playing'] is True and items[video_id]['position'] == 12.5


def test_study_subtitle_revision_changes_with_incremental_correction(tmp_path, monkeypatch):
    import hashlib
    from types import SimpleNamespace

    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    video_id = 'BV17C4P6CE5f'
    directory = video_study.study_directory(video_id)
    directory.mkdir(parents=True)
    (directory / 'media.json').write_text(json.dumps({'title': 'Sample', 'duration': 10}), encoding='utf-8')
    (directory / 'subtitles.json').write_text(json.dumps({
        'source': 'test', 'segments': [{'start': 1, 'end': 2, 'text': '精行'}],
    }, ensure_ascii=False), encoding='utf-8')
    first = video_study.load_study(video_id)['subtitle_revision']
    (directory / 'ocr-corrected-subtitles.json').write_text(json.dumps({
        'source': 'ocr-corrected+asr',
        'base_sha256': hashlib.sha256((directory / 'subtitles.json').read_bytes()).hexdigest(),
        'incremental': True,
        'segments': [{'start': 1, 'end': 2, 'text': '经行'}],
    }, ensure_ascii=False), encoding='utf-8')
    loaded = video_study.load_study(video_id)
    assert loaded['subtitle_revision'] != first
    assert loaded['segments'][0]['text'] == '经行'


def test_id_rejects_path_traversal():
    import pytest
    with pytest.raises(ValueError):
        video_study.study_directory('../outside')


def test_direct_stream_validation():
    import time
    import pytest
    from backend.core.video.bilibili_stream import validate_stream
    def payload(url):
        return {'code': 0, 'data': {'quality': 64, 'timelength': 123000, 'durl': [{'url': url}]}}
    result = validate_stream(payload(f'https://upos.example.bilivideo.com/video.mp4?deadline={int(time.time()) + 3600}'))
    assert result['quality'] == 64
    assert result['duration'] == 123
    for url in ['https://evil.example/video', 'http://upos.bilivideo.com/video',
                'https://bilivideo.com.evil.example/video', 'https://upos.bilivideo.com/video?deadline=1']:
        with pytest.raises(ValueError):
            validate_stream(payload(url))
    with pytest.raises(ValueError):
        validate_stream({'code': -403})


def test_online_api_auth_and_safe_failure(monkeypatch):
    from backend.core.video import bilibili_stream
    app = FastAPI()
    app.include_router(router, prefix='/api/video-study')
    client = TestClient(app)
    assert client.get('/api/video-study/BV17C4P6CE5f/online').status_code == 401
    app.dependency_overrides[get_current_user_from_token] = lambda: object()
    monkeypatch.setattr(bilibili_stream, 'resolve_bilibili_stream', lambda *a, **kw: {'url': 'https://cdn.bilivideo.com/test'})
    assert client.get('/api/video-study/BV17C4P6CE5f/online').status_code == 200
    def fail(*a, **kw):
        raise RuntimeError('secret signed URL')
    monkeypatch.setattr(bilibili_stream, 'resolve_bilibili_stream', fail)
    response = client.get('/api/video-study/BV17C4P6CE5f/online')
    assert response.status_code == 503
    assert 'secret' not in response.text


def test_dash_manifest_preserves_ranges_and_only_lists_playable_codecs():
    import time
    from xml.etree.ElementTree import fromstring
    from backend.core.video.bilibili_stream import validate_dash
    stream = {'baseUrl': f'https://cdn.bilivideo.com/a.m4s?deadline={int(time.time()) + 3600}&x=1',
              'bandwidth': 1000, 'codecs': 'avc1.640033', 'id': 80, 'width': 1920, 'height': 1080,
              'SegmentBase': {'Initialization': '0-999', 'indexRange': '1000-2000'}}
    result = validate_dash({'code': 0, 'data': {'quality': 80, 'timelength': 10000,
        'accept_quality': [80, 64], 'accept_description': ['1080P', '720P'],
        'dash': {'video': [stream, {**stream, 'id': 64, 'codecs': 'hvc1'}],
                 'audio': [{**stream, 'codecs': 'mp4a.40.2'}]}}})
    assert result['qualities'] == [{'id': 80, 'label': '1080P'}]
    root = fromstring(result['manifest'])
    ns = {'d': 'urn:mpeg:dash:schema:mpd:2011'}
    assert len(root.findall('.//d:AdaptationSet', ns)) == 2
    assert all(s.attrib['indexRange'] == '1000-2000' for s in root.findall('.//d:SegmentBase', ns))
    assert root.find('.//d:BaseURL', ns).text == stream['baseUrl']


def test_dash_relay_is_track_scoped_and_forwards_only_explicit_ranges(monkeypatch):
    import time
    from xml.etree.ElementTree import fromstring

    import requests

    from backend.core.video import bilibili_stream

    video_id = 'BV17C4P6CE5f'
    cdn = 'https://cdn.bilivideo.com/media.m4s'
    stream = {'baseUrl': cdn, 'bandwidth': 1000, 'codecs': 'avc1.640028', 'id': 64,
              'width': 1280, 'height': 720, 'SegmentBase': {'Initialization': '0-3', 'indexRange': '4-6'}}
    result = bilibili_stream.validate_dash({'code': 0, 'direct': False, 'data': {
        'quality': 64, 'timelength': 10000,
        'dash': {'video': [stream], 'audio': [{**stream, 'codecs': 'mp4a.40.2'}]},
    }})
    result['expires_at'] = time.time() + 300
    monkeypatch.setattr(bilibili_stream, 'resolve_bilibili_stream', lambda *args, **kwargs: result)
    upstream_status = 206

    def get(url, *, headers, stream, allow_redirects, timeout):
        assert url == cdn and headers['Range'] == 'bytes=4-6'
        assert stream and not allow_redirects
        response = requests.Response()
        response.status_code = upstream_status
        response.headers.update({'Content-Range': 'bytes 4-6/10', 'Content-Length': '3'})
        response._content = b'456'
        response._content_consumed = True
        return response

    monkeypatch.setattr(bilibili_stream.requests, 'get', get)
    app = FastAPI()
    app.include_router(router, prefix='/api/video-study')
    app.dependency_overrides[get_current_user_from_token] = lambda: object()
    client = TestClient(app)
    manifest = client.get(f'/api/video-study/{video_id}/online').json()['manifest']
    assert cdn not in manifest
    track = fromstring(manifest).find('.//{*}BaseURL').text
    assert client.get(track.replace('/video?', '/audio?'), headers={'Range': 'bytes=4-6'}).status_code == 401
    assert client.get(track).status_code == 416
    response = client.get(track, headers={'Range': 'bytes=4-6'})
    assert response.status_code == 206 and response.content == b'456'
    assert response.headers['content-range'] == 'bytes 4-6/10'
    upstream_status = 200
    assert client.get(track, headers={'Range': 'bytes=4-6'}).status_code == 502


def test_dash_accepts_solseed_media_and_validates_each_backup():
    import time
    from xml.etree.ElementTree import fromstring

    from backend.core.video.bilibili_stream import validate_dash

    deadline = int(time.time()) + 3600
    host = 'https://upos-lcdn-cqgl01.solseed.cn'
    video_url = f'{host}/video.m4s?deadline={deadline}'
    audio_url = f'{host}/audio.m4s?deadline={deadline - 300}'
    video = {'baseUrl': video_url, 'bandwidth': 1000, 'codecs': 'avc1.640028',
             'id': 64, 'width': 1280, 'height': 720,
             'SegmentBase': {'Initialization': '0-999', 'indexRange': '1000-2000'}}
    audio = {**video, 'baseUrl': audio_url, 'codecs': 'mp4a.40.2'}
    payload = {'code': 0, 'data': {'quality': 64, 'timelength': 10000,
                                  'dash': {'video': [video], 'audio': [audio]}}}
    for primary in [video_url, f'{host}/video.m4s?deadline=1', 'http://cdn.bilivideo.com/video.m4s']:
        video['baseUrl'] = primary
        video['backupUrl'] = [] if primary == video_url else [
            'https://cdn.bilivideo.com/video.m4s?deadline=invalid',
            f'https://account@upos-lcdn-cqgl01.solseed.cn/video.m4s?deadline={deadline}',
            video_url,
        ]
        result = validate_dash(payload)
        root = fromstring(result['manifest'])
        assert [node.text for node in root.findall('.//{*}BaseURL')] == [video_url, audio_url]
        assert result['expires_at'] == deadline - 300
    video['baseUrl'] = video_url
    default_audio = f'https://xy116x196x140x58xy.mcdn.bilivideo.cn/audio.m4s?deadline={deadline}'
    audio.update(baseUrl=default_audio, backupUrl=[audio_url])
    result = validate_dash(payload)
    root = fromstring(result['manifest'])
    assert [node.text for node in root.findall('.//{*}BaseURL')] == [video_url, default_audio]


def test_personal_subtitles_owner_revision_and_timestamps(tmp_path, monkeypatch):
    import pytest
    from backend.core.video import tools
    monkeypatch.setattr(tools, 'study_directory', lambda _: tmp_path)
    original = [{'start': 1.2, 'end': 3.4, 'text': 'original'}]
    monkeypatch.setattr(tools, 'load_study', lambda _: {'segments': original})
    assert tools.personal_subtitles('id', 1)['revision'] == 0
    result = tools.personal_subtitles('id', 1, texts=['corrected'], revision=0)
    assert result['segments'] == [{'start': 1.2, 'end': 3.4, 'text': 'corrected'}]
    assert tools.personal_subtitles('id', 2)['segments'] == original
    with pytest.raises(ValueError, match='另一个窗口'):
        tools.personal_subtitles('id', 1, texts=['stale'], revision=0)
    with pytest.raises(ValueError):
        tools.personal_subtitles('id', 1, texts=[], revision=1)


def test_comment_thread_normalization():
    from backend.core.video.tools import comment_row
    row = comment_row({'rpid': 1, 'rpid_str': '9007199254740999', 'member': {'uname': 'Author'},
                       'content': {'message': 'At 20:00'}, 'rcount': 1,
                       'replies': [{'rpid': 2, 'content': {'message': 'Reply'}}]})
    assert row['id'] == '9007199254740999'
    assert row['replies'][0]['text'] == 'Reply'

def test_bilibili_danmaku_mapping():
    from backend.core.video.tools import parse_danmaku
    rows = parse_danmaku('<i><d p="2,4,25,16777215">底部 &amp; 文本</d><d p="1,1,25,255">滚动</d><d p="3,5,25,1">顶部</d><d p="4,7,25,1">特殊</d></i>')
    assert [(r['time'], r['type']) for r in rows] == [(1, 0), (2, 2), (3, 1)]
    assert rows[1]['text'] == '底部 & 文本'


def _structured_source():
    return [
        {'start': 0, 'end': 2, 'text': '甲乙', 'fragments': [
            {'from': 0, 'to': 2, 'start': 0, 'end': 2},
        ]},
        {'start': 2, 'end': 4, 'text': '丙丁'},
        {'start': 4, 'end': 6, 'text': '戊己'},
    ]


def test_structured_subtitle_commands_preserve_cue_timestamps_and_links():
    from backend.core.video.subtitle_document import (
        apply_command, new_document, public_payload,
    )
    document = new_document(_structured_source())
    block_id = document['blocks'][0]['id']
    document = apply_command(document, {
        'action': 'set_block_text', 'block_id': block_id, 'text': '甲乙改丙丁戊己',
    })
    assert [cue['text'] for cue in document['cues']] == ['甲乙', '改丙丁', '戊己']
    assert [cue['fragments'] for cue in document['cues']][0] == [
        {'from': 0, 'to': 2, 'start': 0, 'end': 2},
    ]

    document = apply_command(document, {
        'action': 'split_block', 'block_id': block_id, 'cue_id': 'cue-0002', 'text': None,
    })
    assert [block['cueIds'] for block in document['blocks']] == [['cue-0001'], ['cue-0002', 'cue-0003']]
    second_id = document['blocks'][1]['id']
    document = apply_command(document, {
        'action': 'move_block', 'block_id': second_id, 'before_block_id': block_id,
    })
    assert [block['cueIds'][0] for block in document['blocks']] == ['cue-0002', 'cue-0001']

    document = apply_command(document, {
        'action': 'set_cue_text', 'cue_id': 'cue-0002', 'text': '重新编辑',
    })
    payload = public_payload(document, 4)
    assert [(row['start'], row['end']) for row in payload['segments']] == [(0, 2), (2, 4), (4, 6)]
    assert payload['segments'][0]['fragments'][0]['end'] == 2
    assert payload['segments'][1]['text'] == '重新编辑'
    assert 'fragments' not in payload['segments'][1]


def test_structured_subtitle_arbitrary_block_edits_preserve_cue_timeline():
    from backend.core.video.subtitle_document import apply_command, new_document
    document = new_document(_structured_source())
    block_id = document['blocks'][0]['id']
    document = apply_command(document, {
        'action': 'insert_markdown', 'before_block_id': block_id, 'text': '保持不变的笔记',
    })
    outline = [(cue['id'], cue['start'], cue['end']) for cue in document['cues']]

    for text in [
        '甲乙改写丁戊己',
        '完全重写：new text with spaces  123',
        '甲\n乙丙丁戊己',
        '第一行\n第二行\n第三行',
        '短',
        '',
        '甲乙丙丁戊己新增到整段末尾的更长内容',
    ]:
        document = apply_command(document, {
            'action': 'set_block_text', 'block_id': block_id, 'text': text,
        })
        assert [(cue['id'], cue['start'], cue['end']) for cue in document['cues']] == outline
        assert ''.join(cue['text'] for cue in document['cues']) == text
        for cue in document['cues']:
            expected = cue['sourceFragments'] if cue['text'] == cue['sourceText'] else []
            assert cue['fragments'] == expected
        assert document['blocks'][0]['text'] == '保持不变的笔记'

    document = apply_command(document, {
        'action': 'set_block_text', 'block_id': block_id, 'text': '甲乙丙丁戊己',
    })
    document = apply_command(document, {
        'action': 'split_block', 'block_id': block_id, 'cue_id': 'cue-0003', 'text': '甲乙丙丁戊己',
    })
    assert [block['cueIds'] for block in document['blocks'][1:]] == [
        ['cue-0001', 'cue-0002'], ['cue-0003'],
    ]
    assert [(cue['id'], cue['start'], cue['end']) for cue in document['cues']] == outline


def test_structured_subtitle_line_breaks_stay_in_one_block_until_split():
    from backend.core.video.subtitle_document import apply_command, new_document
    document = new_document(_structured_source())
    block_id = document['blocks'][0]['id']
    outline = [(cue['id'], cue['start'], cue['end']) for cue in document['cues']]
    text = '甲\n乙丙丁戊己'

    document = apply_command(document, {
        'action': 'set_block_text', 'block_id': block_id, 'text': text,
    })
    assert [block['cueIds'] for block in document['blocks']] == [['cue-0001', 'cue-0002', 'cue-0003']]
    assert ''.join(cue['text'] for cue in document['cues']) == text
    assert [(cue['id'], cue['start'], cue['end']) for cue in document['cues']] == outline

    document = apply_command(document, {
        'action': 'split_block', 'block_id': block_id, 'cue_id': 'cue-0003', 'text': text,
    })
    assert [block['cueIds'] for block in document['blocks']] == [
        ['cue-0001', 'cue-0002'], ['cue-0003'],
    ]
    assert ''.join(cue['text'] for cue in document['cues']) == text
    assert [(cue['id'], cue['start'], cue['end']) for cue in document['cues']] == outline


def test_structured_subtitle_split_at_position_snaps_to_sentence_boundary_api(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from backend.core.video import tools
    monkeypatch.setattr(tools, 'study_directory', lambda _: tmp_path)
    monkeypatch.setattr(tools, 'load_study', lambda _: {'segments': _structured_source()})
    app = FastAPI()
    app.include_router(router, prefix='/api/video-study')
    app.dependency_overrides[get_current_user_from_token] = lambda: SimpleNamespace(id=1)
    client = TestClient(app)
    initial = client.get('/api/video-study/id/my-subtitles').json()
    assert initial['revision'] == 0 and len(initial['document']['blocks']) == 1
    block_id = initial['document']['blocks'][0]['id']
    response = client.post('/api/video-study/id/my-subtitles/commands', json={
        'revision': 0,
        'command': {'action': 'split_block', 'block_id': block_id,
                    'cue_id': 'cue-0002', 'text': '甲乙丙丁戊己'},
    })
    assert response.status_code == 200
    edited = response.json()
    assert edited['revision'] == 1
    assert [block['cueIds'] for block in edited['document']['blocks']] == [
        ['cue-0001'], ['cue-0002', 'cue-0003'],
    ]
    conflict = client.post('/api/video-study/id/my-subtitles/commands', json={
        'revision': 0,
        'command': {'action': 'reset_blocks'},
    })
    assert conflict.status_code == 409


def test_legacy_personal_subtitle_revision_migrates_to_structured_document(tmp_path, monkeypatch):
    from backend.core.video import tools
    monkeypatch.setattr(tools, 'study_directory', lambda _: tmp_path)
    monkeypatch.setattr(tools, 'load_study', lambda _: {'segments': _structured_source()})
    (tmp_path / 'my-subtitles-1.json').write_text(json.dumps({
        'revision': 3,
        'segments': [
            {'start': 0, 'end': 2, 'text': '旧一'},
            {'start': 2, 'end': 4, 'text': '旧二'},
            {'start': 4, 'end': 6, 'text': '旧三'},
        ],
    }, ensure_ascii=False), encoding='utf-8')
    migrated = tools.personal_subtitles('id', 1)
    assert migrated['revision'] == 3
    assert [row['text'] for row in migrated['segments']] == ['旧一', '旧二', '旧三']
    assert len(migrated['document']['cues']) == 3
    assert sum(len(block['cueIds']) for block in migrated['document']['blocks']) == 3


def test_markdown_cells_are_ordered_persisted_and_untimed(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from backend.core.video import tools
    monkeypatch.setattr(tools, 'study_directory', lambda _: tmp_path)
    monkeypatch.setattr(tools, 'load_study', lambda _: {'segments': _structured_source()})
    app = FastAPI()
    app.include_router(router, prefix='/api/video-study')
    app.dependency_overrides[get_current_user_from_token] = lambda: SimpleNamespace(id=1)
    client = TestClient(app)
    url = '/api/video-study/id/my-subtitles'
    initial = client.get(url).json()
    speech = initial['document']['blocks'][0]['id']

    def command(revision, action, **fields):
        return client.post(f'{url}/commands', json={'revision': revision, 'command': {'action': action, **fields}})

    response = command(0, 'insert_markdown', before_block_id=speech, text='## 标题\n\n- 自己的笔记')
    assert response.status_code == 200
    saved = response.json()
    note, paragraph = saved['document']['blocks']
    assert note['kind'] == 'markdown' and note['cueIds'] == [] and paragraph['id'] == speech
    assert saved['segments'] == initial['segments']
    assert saved['document']['cues'] == initial['document']['cues']
    assert command(1, 'delete_markdown', block_id=speech).json()['detail'] == '此操作不适用于该单元类型'
    assert command(1, 'set_block_text', block_id=note['id'], text='不能改成字幕').json()['detail'] == '此操作不适用于该单元类型'
    assert command(1, 'set_markdown', block_id=note['id'], text='## 修订标题').status_code == 200
    assert command(2, 'insert_markdown', text='文末笔记').status_code == 200
    reloaded = client.get(url).json()
    assert [cell['kind'] for cell in reloaded['document']['blocks']] == ['markdown', 'paragraph', 'markdown']
    assert reloaded['document']['blocks'][0]['text'] == '## 修订标题'
    assert command(3, 'reset_blocks').json()['document']['blocks'] == reloaded['document']['blocks']
    deleted = command(4, 'delete_markdown', block_id=note['id']).json()
    assert deleted['document']['blocks'] == reloaded['document']['blocks'][1:]
    assert deleted['segments'] == initial['segments']


def test_markdown_survives_source_cue_count_change():
    from backend.core.video.subtitle_document import apply_command, load_saved, new_document
    segments = _structured_source()
    document = new_document(segments)
    document = apply_command(document, {'action': 'insert_markdown', 'text': '开场提示',
                                      'before_block_id': document['blocks'][0]['id']})
    document = apply_command(document, {'action': 'insert_markdown', 'text': '结尾笔记'})
    _, rebased = load_saved(document, segments[:1])
    assert rebased['blocks'][0] == document['blocks'][0]
    assert rebased['blocks'][-1] == document['blocks'][-1]
    assert len(rebased['cues']) == 1
