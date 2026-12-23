import json
from types import SimpleNamespace

import pytest

from backend.core.video import study as video_study
from backend.core.video import punctuation


def test_no_word_changes_allowed_and_timing_offsets_survive_emoji():
    segment = {'start': 1, 'end': 5, 'text': '你好😀谢谢', 'fragments': [
        {'from': 0, 'to': 4, 'start': 1, 'end': 3},
        {'from': 4, 'to': 6, 'start': 3, 'end': 5}]}
    result = punctuation.punctuated_segment(segment, '“你好😀，谢谢！”')
    assert result['start'] == 1 and result['end'] == 5
    assert result['fragments'] == [
        {'from': 0, 'to': 6, 'start': 1, 'end': 3},
        {'from': 6, 'to': 10, 'start': 3, 'end': 5}]
    assert segment['text'] == '你好😀谢谢'
    with pytest.raises(ValueError, match='改动'):
        punctuation.punctuated_segment(segment, '您好😀，谢谢。')


def test_ocr_keeps_source_punctuation_when_correcting_glyphs():
    assert punctuation.preserve_source_punctuation('你好，精行。', '你好经行') == '你好，经行。'


def test_punctuation_keeps_english_word_spaces_when_model_omits_them():
    assert punctuation.distribute_punctuation(
        [{'text': '使用 in your own words skill'}],
        '使用inyourownwordsskill。',
    ) == ['使用 in your own words skill。']
    segment = {'start': 0, 'end': 4, 'text': '使用 in your own words skill。'}
    assert punctuation.punctuated_segment(
        segment, '使用inyourownwordsskill，',
    )['text'] == '使用 in your own words skill，'


def test_continuous_prose_maps_back_to_cues_without_word_or_time_changes():
    cues = [{'start': 1, 'end': 2, 'text': '你觉得'}, {'start': 2, 'end': 3, 'text': '怎么样'},
            {'start': 3, 'end': 4, 'text': '我觉得很好'}]
    assert punctuation.distribute_punctuation(cues, '你觉得怎么样？我觉得很好。') == [
        '你觉得', '怎么样？', '我觉得很好。']
    assert punctuation.distribute_punctuation(cues, '您觉得怎么样？我觉得很好。') == [
        '你觉得', '怎么样？', '我觉得很好。']
    with pytest.raises(ValueError, match='连续无标点'):
        punctuation.distribute_punctuation([{'text': '你好' * 50}], '你好' * 50)


def test_extracts_only_aligned_punctuation_and_discards_models_glyph_corrections():
    original = '还有心脏动不动跳的很快'
    result = punctuation.distribute_punctuation([{'text': original}], '还有心脏动不动跳得很快，')
    assert result == [original + '，']


def test_cache_bound_to_effective_source_and_original_assets_unchanged(tmp_path, monkeypatch):
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    vid = 'BV1kZWX62ENY'
    root = video_study.study_directory(vid)
    root.mkdir(parents=True)
    (root / 'media.json').write_text(json.dumps({'title': 'test', 'duration': 5}))
    raw = {'source': 'bilibili:ai-zh', 'segments': [{'start': 1, 'end': 2, 'text': '你好谢谢'}]}
    source = json.dumps(raw)
    (root / 'subtitles.json').write_text(source)
    monkeypatch.setattr('backend.core.ai.chat.chat_with_provider', lambda **kw: {
        'content': json.dumps({'text': '你好，谢谢。'})})

    punctuation.restore_subtitle_punctuation(vid)
    assert video_study.load_study(vid)['segments'][0]['text'] == '你好，谢谢。'
    assert (root / 'subtitles.json').read_text() == source
    assert video_study.load_study(vid, readable=False)['segments'][0]['text'] == '你好谢谢'
    raw['segments'][0]['text'] = '新内容'
    (root / 'subtitles.json').write_text(json.dumps(raw))
    assert video_study.load_study(vid)['segments'][0]['text'] == '新内容'


def test_personal_rebase_updates_unedited_cues_preserves_actual_edits():
    from backend.core.video.subtitle_document import new_document, load_saved
    original = [{'start': 1, 'end': 2, 'text': '你好谢谢'}, {'start': 2, 'end': 3, 'text': '原始字幕'}]
    saved = new_document(original)
    saved['revision'] = 1
    saved['cues'][1]['text'] = '用户改写'
    fresh = [{**original[0], 'text': '你好，谢谢。'}, original[1]]
    revision, document = load_saved(saved, fresh)
    assert revision == 1
    assert [c['text'] for c in document['cues']] == ['你好，谢谢。', '用户改写']


def test_batches_resume_after_network_failure_without_repeating_finished_work(tmp_path, monkeypatch):
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    vid = 'BV1kZWX62ENY'
    root = video_study.study_directory(vid)
    root.mkdir(parents=True)
    (root / 'media.json').write_text(json.dumps({'title': 'test', 'duration': 100}))
    (root / 'subtitles.json').write_text(json.dumps({'source': 'bilibili:ai-zh', 'segments': [
        {'start': i, 'end': i+1, 'text': '你好'} for i in range(41)]}))
    calls = []
    def model(**kwargs):
        data = json.loads(kwargs['messages'][0]['content'].split('\n上次')[0])
        calls.append(data['text'])
        if len(data['text']) == 2:
            raise RuntimeError('network unavailable')
        return {'content': json.dumps({'text': '你好。' * 40})}
    monkeypatch.setattr('backend.core.ai.chat.chat_with_provider', model)
    with pytest.raises(ValueError, match='保留检查点'):
        punctuation.restore_subtitle_punctuation(vid)
    assert len(json.loads((root / 'punctuated-subtitles.json').read_text())['texts']) == 40
    assert len(calls) == 4
    monkeypatch.setattr('backend.core.ai.chat.chat_with_provider', lambda **kw: {'content': '{"text":"你好。"}'})
    assert punctuation.restore_subtitle_punctuation(vid)['segments'] == 41


def test_audit_judges_continuous_text_not_individual_cues(tmp_path, monkeypatch):
    cues = [{'text': '你好'}] * 60
    assert punctuation.punctuation_quality(cues)['needs_punctuation']
    assert not punctuation.punctuation_quality([{'text': '你好，谢谢。'}] * 60)['needs_punctuation']
    assert not punctuation.punctuation_quality([{'text': '大家好'}])['needs_punctuation']
    monkeypatch.setattr(video_study, 'list_studies', lambda: [
        {'id': 'missing', 'title': '没有字幕'}, {'id': 'raw', 'title': '缺标点'},
        {'id': 'fixed', 'title': '已修复'}])
    def load(vid, *, readable=True):
        return {'subtitle_source': 'test', 'segments': [] if vid == 'missing' else
                [{'text': '你好，谢谢。'}] * 60 if readable and vid == 'fixed' else cues}
    monkeypatch.setattr(video_study, 'load_study', load)
    audit = punctuation.audit_subtitle_punctuation()
    assert audit['counts'] == {'resources': 3, 'with_subtitles': 2, 'without_subtitles': 1,
                               'needs_punctuation': 1, 'readable': 1, 'already_restored': 1}
    assert [v['id'] for v in audit['issues']] == ['raw']


def test_library_repair_continues_after_one_failure_and_records_report(tmp_path, monkeypatch):
    monkeypatch.setattr('backend.core.settings.get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    audit = {'counts': {}, 'issues': [{'id': 'a', 'title': 'A'}, {'id': 'b', 'title': 'B'}], 'errors': []}
    monkeypatch.setattr(punctuation, 'audit_subtitle_punctuation', lambda: audit)
    calls = []
    def restore(vid, **kwargs):
        calls.append(vid)
        if vid == 'a':
            raise ValueError('bad output')
        return {'id': vid, 'status': 'ready'}
    monkeypatch.setattr(punctuation, 'restore_subtitle_punctuation', restore)
    with pytest.raises(ValueError, match='未完成'):
        punctuation.restore_library_punctuation()
    assert calls == ['a', 'b']
    report = json.loads((tmp_path / 'video-study/punctuation-audit.json').read_text())
    assert [r['status'] for r in report['results']] == ['failed', 'ready']


def test_invalid_word_changes_reduce_batch_size_without_accepting_changed_text(tmp_path, monkeypatch):
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    vid = 'BV1kZWX62ENY'
    root = video_study.study_directory(vid)
    root.mkdir(parents=True)
    (root / 'media.json').write_text(json.dumps({'title': 'test', 'duration': 20}))
    raw = [{'start': i, 'end': i+1, 'text': f'你好{i}'} for i in range(9)]
    (root / 'subtitles.json').write_text(json.dumps({'source': 'test', 'segments': raw}))
    sizes = []
    def model(**kwargs):
        text = json.loads(kwargs['messages'][0]['content'].split('\n上次')[0])['text']
        sizes.append(len(text))
        value = text.replace('你', '您') if len(text) > 15 else text + '。'
        return {'content': json.dumps({'text': value})}
    monkeypatch.setattr('backend.core.ai.chat.chat_with_provider', model)
    assert punctuation.restore_subtitle_punctuation(vid)['segments'] == 9
    assert sizes[:3] == [27, 27, 27]
    assert sizes[3] < 27
    assert all(punctuation.content(a['text']) == punctuation.content(b['text'])
               for a, b in zip(raw, video_study.load_study(vid)['segments']))


def test_partial_punctuation_cache_applies_prefix_and_overlays_ocr_glyphs(tmp_path, monkeypatch):
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    vid = 'BV1kZWX62ENY'
    root = video_study.study_directory(vid)
    root.mkdir(parents=True)
    (root / 'media.json').write_text(json.dumps({'title': 'test', 'duration': 10}), encoding='utf-8')
    raw_segments = [
        {'start': 0, 'end': 2, 'text': '精行'},
        {'start': 2, 'end': 4, 'text': '第二句'},
        {'start': 4, 'end': 6, 'text': '第三句'},
    ]
    raw = {'source': 'asr', 'segments': raw_segments}
    (root / 'subtitles.json').write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
    (root / 'punctuated-subtitles.json').write_text(json.dumps({
        'version': punctuation.VERSION,
        'source_key': punctuation.transcript_key(raw_segments),
        'texts': ['精行，', '第二句。'],
    }, ensure_ascii=False), encoding='utf-8')

    readable = video_study.load_study(vid)['segments']
    assert [segment['text'] for segment in readable] == ['精行，', '第二句。', '第三句']

    import hashlib
    (root / 'ocr-corrected-subtitles.json').write_text(json.dumps({
        'source': 'ocr-corrected+asr',
        'base_sha256': hashlib.sha256((root / 'subtitles.json').read_bytes()).hexdigest(),
        'incremental': True,
        'segments': [
            {'start': 0, 'end': 2, 'text': '经行'},
            {'start': 2, 'end': 4, 'text': '第二句'},
            {'start': 4, 'end': 6, 'text': '第三句'},
        ],
    }, ensure_ascii=False), encoding='utf-8')
    corrected_reading = video_study.load_study(vid)['segments']
    assert [segment['text'] for segment in corrected_reading] == ['经行，', '第二句。', '第三句']

    corrected = [
        {'start': 0, 'end': 2, 'text': '经行'},
        {'start': 2, 'end': 4, 'text': '第二句'},
        {'start': 4, 'end': 6, 'text': '第三句'},
    ]
    overlaid = punctuation.apply_punctuation_overlay(corrected, readable)
    assert [segment['text'] for segment in overlaid] == ['经行，', '第二句。', '第三句']
