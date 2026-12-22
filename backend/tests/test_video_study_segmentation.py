import json
from types import SimpleNamespace

from backend.core.video import study as video_study
from backend.core.video.segmentation import (
    LOCAL_TRANSCRIPT_SOURCE,
    merge_recognized_windows,
    migrate_local_subtitle_segments,
    split_recognized_segments,
)
from backend.core.video.subtitle_document import new_document
from backend.core.video.timing import timed_fragments


def _segment(text, *, start=0.0, end=15.0, step=0.35):
    times = [start + .12 + index * step for index in range(len(text))]
    return {'start': start, 'end': end, 'text': text, 'tokens': list(text), 'timestamps': times}


def _window(text, *, start, end, context_start, times):
    assert len(text) == len(times)
    return {'start': start, 'end': end, 'context_start': context_start, 'text': text,
            'tokens': list(text), 'timestamps': times}


def test_split_recognized_segments_uses_sentence_boundaries_and_keeps_all_text():
    text = '第一句话说完了。第二句话还没有说完，继续往下说。'
    segment = _segment(text)
    cues = split_recognized_segments([segment])

    assert [cue['text'] for cue in cues] == ['第一句话说完了。', '第二句话还没有说完，继续往下说。']
    assert ''.join(cue['text'] for cue in cues) == text
    assert cues[0]['start'] == 0.0 and cues[-1]['end'] == 15.0
    assert all(cue['start'] < cue['end'] for cue in cues)
    assert all(left['end'] <= right['start'] for left, right in zip(cues, cues[1:]))


def test_split_recognized_segments_breaks_long_sentence_at_clause_and_pause():
    text = '这是一个没有句号但非常长的分句，' * 5 + '最后保持原文完整。'
    cues = split_recognized_segments([_segment(text, step=.05)])
    assert len(cues) > 1
    assert ''.join(cue['text'] for cue in cues) == text
    assert all(len(cue['text']) <= 72 for cue in cues)
    assert all(cue['start'] < cue['end'] for cue in cues)


def test_split_recognized_segments_rejoins_window_boundary_without_splitting_words():
    first = _segment('研究员开源直', start=10.0, end=11.4, step=0.1)
    second = _segment('播换脸视频模型。', start=11.4, end=16.0, step=0.1)
    cues = split_recognized_segments([first, second])

    assert [cue['text'] for cue in cues] == ['研究员开源直播换脸视频模型。']
    assert cues[0]['start'] == 10.0 and cues[0]['end'] == 16.0

    finished = split_recognized_segments([_segment('第一句。', step=.2), _segment('第二句。', start=2.0, end=4.0, step=.2)])
    assert [cue['text'] for cue in finished] == ['第一句。', '第二句。']


def test_split_recognized_segments_does_not_join_across_long_pause():
    first = _segment('没有结束标点', start=0.0, end=2.0, step=.15)
    second = _segment('停了一会儿才继续。', start=3.0, end=5.0, step=.15)
    cues = split_recognized_segments([first, second])
    assert [cue['text'] for cue in cues] == ['没有结束标点', '停了一会儿才继续。']


def test_timed_fragments_prefer_punctuation_and_real_pauses_not_ten_char_chunks():
    short = '这是一句没有标点但长度足够的正常字幕'
    times = [index * .18 for index in range(len(short))]
    fragments = timed_fragments(short, list(short), times, 6)
    assert len(fragments) == 1
    assert ''.join(short[item['from']:item['to']] for item in fragments) == short

    paused = '前半句说得很快后半句停顿很久'
    tokens = list(paused)
    times = [index * .15 for index in range(len(paused))]
    times[-6:] = [time + 1.1 for time in times[-6:]]
    fragments = timed_fragments(paused, tokens, times, 6)
    assert len(fragments) == 2
    assert ''.join(paused[item['from']:item['to']] for item in fragments) == paused


def test_speech_ranges_do_not_overlap_at_bounded_caps():
    import numpy as np
    from backend.core.video.imports import speech_ranges

    sample_rate = 16000
    ranges = speech_ranges(np.ones(sample_rate * 20) * .1, sample_rate)
    assert len(ranges) == 2
    assert abs(ranges[0][0]) < 1e-6 and abs(ranges[0][1] - 15) < .01
    assert abs(ranges[1][0] - ranges[0][1]) < 1e-6
    assert all(end - start <= 15.02 for start, end in ranges)


def test_merge_recognized_windows_recovers_word_cut_at_15s_cap():
    prev = _window('他就动手干活，打游戏手速比人还。', start=0, end=15, context_start=0,
                   times=[12.02 + index * .19 for index in range(16)])
    current = _window('手速比人还快，还能指挥他画UI剪片子。', start=15, end=23, context_start=14.2,
                      times=[14.24, 14.36, 14.48, 14.60, 14.72, 15.10, 15.26, 15.40, 15.58,
                             15.76, 15.94, 16.12, 16.30, 16.50, 16.66, 16.86, 17.06, 17.26, 17.44])
    merged = merge_recognized_windows([prev, current])

    assert ''.join(item['text'] for item in merged) == '他就动手干活，打游戏手速比人还快，还能指挥他画UI剪片子。'
    assert merged[0]['text'].endswith('还') and merged[1]['text'].startswith('快')
    assert merged[0]['tokens'][-1] == '还' and merged[1]['tokens'][0] == '快'
    assert merged[0]['end'] == merged[1]['start'] == 15.10
    assert all('context_start' not in item for item in merged)


def test_merge_recognized_windows_skips_context_glitch_and_restores_compound_word():
    prev = _window('大肥鱼能在后台操作桌面。', start=38, end=44.7, context_start=38,
                   times=[39.0, 39.4, 39.8, 40.2, 40.6, 41.0, 41.4, 43.8, 44.0, 44.2, 44.4, 44.6])
    current = _window('台操作桌面软件不跟你抢鼠标键盘。', start=44.7, end=52, context_start=43.9,
                      times=[43.92, 43.98, 44.18, 44.38, 44.58, 44.78, 44.96, 45.2, 45.4, 45.6,
                             45.8, 46.0, 46.2, 46.4, 46.6, 46.8])
    merged = merge_recognized_windows([prev, current])

    assert ''.join(item['text'] for item in merged) == '大肥鱼能在后台操作桌面软件不跟你抢鼠标键盘。'
    assert merged[1]['tokens'][0] == '软' and merged[1]['timestamps'][0] == 44.78


def test_merge_recognized_windows_joins_partial_latin_word_and_single_char_anchor():
    prev = _window('这款工具用skyd', start=65, end=75, context_start=65,
                   times=[65.0, 65.4, 65.8, 66.2, 66.6, 74.35, 74.55, 74.75, 74.95])
    current = _window('skydive剪视频。', start=75, end=80, context_start=74.2,
                      times=[74.35, 74.55, 74.75, 74.95, 75.12, 75.28, 75.44, 75.7, 75.9, 76.1, 76.3])
    merged = merge_recognized_windows([prev, current])
    assert ''.join(item['text'] for item in merged) == '这款工具用skydive剪视频。'
    assert merged[1]['text'].startswith('ive') and merged[1]['start'] == 75.12

    single_prev = _window('完成了。', start=10, end=15, context_start=10,
                          times=[14.0, 14.2, 14.4, 14.6])
    single_current = _window('了就走。', start=15, end=20, context_start=14.2,
                             times=[14.45, 15.1, 15.3, 15.5])
    single = merge_recognized_windows([single_prev, single_current])
    assert ''.join(item['text'] for item in single) == '完成了就走。'
    assert single[0]['text'] == '完成了' and single[1]['text'] == '就走。'


def test_merge_recognized_windows_ignores_repeated_phrase_later_in_window():
    prev = _window('前文。研究员开源直。', start=150, end=165, context_start=150,
                   times=[160.0, 160.2, 160.4, 164.1, 164.22, 164.34, 164.52, 164.7, 164.82, 164.94])
    current = _window('研究员开源直播换脸视频模型，实际。研究员开源虚拟试穿。', start=165, end=180, context_start=164.2,
                      times=[164.2, 164.32, 164.44, 164.56, 164.74, 164.92, 164.98, 165.22, 165.34,
                             165.52, 165.64, 165.82, 165.88, 166.06, 166.24, 166.36, 166.6, 174.0,
                             174.2, 174.4, 174.6, 174.8, 175.0, 175.2, 175.4, 175.6, 175.8])
    merged = merge_recognized_windows([prev, current])

    assert ''.join(item['text'] for item in merged) == '前文。研究员开源直播换脸视频模型，实际。研究员开源虚拟试穿。'
    assert merged[0]['text'].endswith('直') and merged[1]['text'].startswith('播')


def test_merge_recognized_windows_keeps_separate_phrases_after_silence():
    prev = _window('第一句话。', start=0, end=5, context_start=0, times=[1, 1.2, 1.4, 1.6, 1.8])
    current = _window('第二句话。', start=7, end=10, context_start=6.2,
                      times=[7, 7.2, 7.4, 7.6, 7.8])
    merged = merge_recognized_windows([prev, current])
    assert [item['text'] for item in merged] == ['第一句话。', '第二句话。']
    assert [item['start'] for item in merged] == [0, 7]
    assert all('context_start' not in item for item in merged)


def test_default_groups_keep_complete_sentences_and_do_not_merge_coarse_windows():
    coarse = [{'start': index * 15.0, 'end': (index + 1) * 15.0,
               'text': '甲' * 90 + '。'} for index in range(3)]
    document = new_document(coarse)
    assert [len(block['cueIds']) for block in document['blocks']] == [1, 1, 1]

    sentences = [
        {'start': 0, 'end': 5, 'text': '这是一句长度足够但因为逗号还没有结束的句子，'},
        {'start': 5, 'end': 10, 'text': '紧接着把这句话完整收住。'},
        {'start': 12, 'end': 17, 'text': '但是新的一段应该从这里开始。'},
    ]
    grouped = new_document(sentences)
    assert grouped['blocks'][0]['cueIds'] == ['cue-0001', 'cue-0002']
    assert grouped['blocks'][1]['cueIds'] == ['cue-0003']


def test_migrate_local_subtitle_segments_is_idempotent_and_preserves_personal_documents(tmp_path, monkeypatch):
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    video_id = 'local-' + '1' * 24
    directory = video_study.study_directory(video_id)
    directory.mkdir(parents=True)
    (directory / 'media.json').write_text(json.dumps({'title': 'Sample', 'duration': 30}), encoding='utf-8')
    segment = _segment('第一句话说完了。第二句话还没有说完，继续往下说。')
    (directory / 'subtitles.json').write_text(json.dumps({
        'source': 'local-sensevoice-int8:energy-phrases-v1', 'timing': 'approximate-speech-boundaries',
        'segments': [segment],
    }, ensure_ascii=False), encoding='utf-8')

    result = migrate_local_subtitle_segments(video_id)
    assert result['status'] == 'migrated' and result['after'] == 2
    saved = json.loads((directory / 'subtitles.json').read_text(encoding='utf-8'))
    assert saved['source'] == LOCAL_TRANSCRIPT_SOURCE and len(saved['segments']) == 2
    assert migrate_local_subtitle_segments(video_id)['status'] == 'unchanged'

    (directory / 'my-subtitles-7.json').write_text(json.dumps({'revision': 1, 'blocks': []}), encoding='utf-8')
    assert migrate_local_subtitle_segments(video_id)['status'] == 'personal-document-preserved'


def test_load_study_lazily_migrates_legacy_local_transcript(tmp_path, monkeypatch):
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    video_id = 'local-' + '2' * 24
    directory = video_study.study_directory(video_id)
    directory.mkdir(parents=True)
    (directory / 'media.json').write_text(json.dumps({'title': 'Sample', 'duration': 30}), encoding='utf-8')
    (directory / 'subtitles.json').write_text(json.dumps({
        'source': 'local-sensevoice-int8:energy-phrases-v1', 'timing': 'approximate-speech-boundaries',
        'segments': [_segment('第一句话说完了。第二句话还没有说完，继续往下说。')],
    }, ensure_ascii=False), encoding='utf-8')

    loaded = video_study.load_study(video_id, readable=False)
    assert [segment['text'] for segment in loaded['segments']] == [
        '第一句话说完了。', '第二句话还没有说完，继续往下说。',
    ]
    assert loaded['subtitle_source'] == LOCAL_TRANSCRIPT_SOURCE
    assert json.loads((directory / 'subtitles.json').read_text(encoding='utf-8'))['source'] == LOCAL_TRANSCRIPT_SOURCE
