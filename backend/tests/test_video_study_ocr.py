import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from backend.core.video import study as video_study
from backend.core.video import ocr


def test_track_retains_blank_gaps_and_exact_character_disagreements():
    rows=[{'time':t,'lines':[{'text':text,'score':.99}] if text else []} for t,text in [(1,'经行'),(1.5,'经行'),(2,''),(2.5,'金行')]]
    track=ocr.subtitle_track(rows)
    assert [r['text'] for r in track]==['经行','金行']
    assert track[0]['samples']==2 and track[0]['end']<track[1]['start']


def test_track_joins_wrapped_english_lines_with_a_word_gap():
    rows = [
        {'time': 1, 'lines': [
            {'text': 'In Your Own', 'score': .99},
            {'text': 'Words skill', 'score': .99},
        ]},
        {'time': 2, 'lines': [
            {'text': '中文', 'score': .99},
            {'text': '字幕', 'score': .99},
        ]},
    ]
    track = ocr.subtitle_track(rows)
    assert [cue['text'] for cue in track] == ['In Your Own Words skill', '中文字幕']


def test_review_is_version_bound_and_preserves_original_and_user_revision(tmp_path,monkeypatch):
    monkeypatch.setattr(video_study,'get_settings',lambda:SimpleNamespace(data_dir=tmp_path))
    vid='local-'+'a'*24;d=video_study.study_directory(vid);d.mkdir(parents=True)
    (d/'media.json').write_text(json.dumps({'title':'Sample','duration':10}))
    raw={'source':'asr','segments':[{'start':1,'end':3,'text':'金行'}]}
    original=json.dumps(raw);(d/'subtitles.json').write_text(original)
    final=[{'start':1,'end':3,'text':'经行。'}]
    ocr.publish_reviewed_subtitles(vid,final,review_notes=['frame checked'])
    assert video_study.load_study(vid)['segments']==final
    assert (d/'subtitles.json').read_text()==original
    (d/'my-subtitles-1.json').write_text(json.dumps({'revision':1,'segments':raw['segments']}))
    with pytest.raises(ValueError,match='人工修订'):ocr.publish_reviewed_subtitles(vid,final,review_notes=[])
    raw['segments'][0]['text']='new source';(d/'subtitles.json').write_text(json.dumps(raw))
    assert video_study.load_study(vid)['subtitle_source']=='asr'

def test_unaligned_leading_clause_is_still_visible():
    from backend.core.video.timing import timed_fragments
    text='这样，你去买菜的时候，你要有控制。'
    raw='所以你去买菜的时候你要有控制'
    parts=timed_fragments(text,list(raw),[234+i*.2 for i in range(len(raw))],238)
    assert parts and parts[0]['from']==0
    assert ''.join(text[p['from']:p['to']] for p in parts)==text

def test_full_width_band_includes_two_lines_and_rejects_horizontal_crop():
    assert ocr.full_width_subtitle_band(1920,1080)==(0,810,1920,270)
    with pytest.raises(ValueError,match='完整画面宽度'):ocr.full_width_subtitle_band(1920,1080,(100,900,1700,100))


def test_visual_gate_detects_one_character_change_at_far_end_of_long_line():
    import numpy as np
    from PIL import Image,ImageDraw
    base=Image.new('RGB',(1280,86),'#666666');draw=ImageDraw.Draw(base)
    for x in range(10,1260,32):draw.rectangle((x,25,x+20,55),fill='white',outline='black',width=3)
    changed=base.copy();ImageDraw.Draw(changed).rectangle((1240,28,1243,52),fill='black')
    a=ocr.subtitle_visual_features(base)
    assert ocr.subtitle_visual_same(a,ocr.subtitle_visual_features(base))
    assert not ocr.subtitle_visual_same(a,ocr.subtitle_visual_features(changed))


def test_reused_observations_are_not_independent_ocr_votes():
    rows=[{'time':t,'lines':[{'text':'经行','score':.99}],'recognition':kind} for t,kind in [(1,'ocr'),(1.5,'reused'),(2,'reused')]]
    track=ocr.subtitle_track(rows)
    assert track[0]['samples']==3 and track[0]['ocr_samples']==1


def test_reconcile_revises_text_but_preserves_segment_count_timeline_and_empty_slot():
    raw={'source':'asr','segments':[
        {'start':4,'end':5,'text':''},
        {'start':1,'end':3,'text':'精行','tokens':list('精行'),'timestamps':[1.0,2.0]},
        {'start':7,'end':8,'text':'保持原样'},
    ]}
    rows=[{'time':t,'lines':[{'text':'经行','score':.99}]} for t in (1,1.5,2)]
    candidate,metrics=ocr.reconcile_burned_subtitles(raw,rows,fps=2,duration=10)
    assert len(candidate['segments'])==len(raw['segments'])==3
    assert [s['start'] for s in candidate['segments']]==[4,1,7]
    assert [s['end'] for s in candidate['segments']]==[5,3,8]
    assert candidate['segments'][0]['text']=='' and candidate['segments'][2]['text']=='保持原样'
    assert candidate['segments'][1]['text']=='经行'
    assert metrics['accepted_cues']==1 and metrics['changed_segments']==1


def test_reconcile_ignores_ui_noise_low_confidence_and_text_outside_speech():
    raw={'segments':[{'start':10,'end':12,'text':'经行'}]}
    rows=[
        {'time':10,'lines':[{'text':'经行','score':.99}]},
        {'time':10.5,'lines':[{'text':'经行','score':.50}]},
        {'time':11,'lines':[{'text':'关注点赞投币收藏','score':.99}]},
        {'time':11.5,'lines':[{'text':'关注点赞投币收藏','score':.99}]},
        {'time':14,'lines':[{'text':'经行','score':.99}]},
    ]
    candidate,metrics=ocr.reconcile_burned_subtitles(raw,rows,fps=2,duration=20)
    assert candidate['segments'][0]['text']=='经行'
    assert metrics['accepted_cues']==1
    assert metrics['confidence']==pytest.approx(.99)


def test_reconcile_splits_spanning_caption_and_ignores_unrelated_screen_line():
    raw = {'segments': [
        {'start': 0, 'end': .9, 'text': '你往前走两步'},
        {'start': .9, 'end': 2, 'text': '你就知道这有多身了'},
        {'start': 2, 'end': 3, 'text': '我去挑了各位'},
    ]}
    rows = [
        {'time': time, 'lines': [{'text': '你往前走两步你就知道这有多深了', 'score': .99}]}
        for time in (.25, .75, 1.25, 1.75)
    ] + [
        {'time': time, 'lines': [
            {'text': '更多精彩请关注', 'score': .99},
            {'text': '我去跳了各位', 'score': .99},
        ]}
        for time in (2.25, 2.75)
    ]
    candidate, metrics = ocr.reconcile_burned_subtitles(raw, rows, fps=2, duration=3)
    assert [s['text'] for s in candidate['segments']] == ['你往前走两步', '你就知道这有多深了', '我去跳了各位']
    assert [(s['start'], s['end']) for s in candidate['segments']] == [(0, .9), (.9, 2), (2, 3)]
    assert metrics['changed_segments'] == 2


def test_multiline_ui_text_does_not_pollute_long_spoken_paragraph():
    raw = {'segments': [{'start': 0, 'end': 20, 'text': '还快还能指挥他画UI剪片子，甚至能弹电子吉他，每周只能用俩小时。'}]}
    rows = [
        {'time': time, 'lines': [
            {'text': 'Take what we just cut and', 'score': .99},
            {'text': 'move it to a new sequence.', 'score': .99},
            {'text': '还能指挥它画UI剪片子', 'score': .99},
        ]} for time in (1, 1.5)
    ] + [
        {'time': time, 'lines': [{'text': '甚至能弹电子吉他', 'score': .99}]} for time in (3, 3.5)
    ] + [
        {'time': time, 'lines': [{'text': '每周只能用俩小时', 'score': .99}]} for time in (6, 6.5)
    ]
    candidate, metrics = ocr.reconcile_burned_subtitles(raw, rows, fps=2, duration=20)
    assert candidate['segments'][0]['text'] == '还快还能指挥它画UI剪片子，甚至能弹电子吉他，每周只能用俩小时。'
    assert 'Take what' not in candidate['segments'][0]['text']
    assert metrics['accepted_cues'] >= 3 and metrics['auto_publish']


def test_local_phrase_correction_preserves_paragraph_and_ignores_title_card():
    raw = {'segments': [{
        'start': 0, 'end': 20,
        'text': '好在有个开发者只会他逆向复刻自己，30分钟搓出来开源版open AI放出skyd背后。',
    }]}
    rows = [
        {'time': time, 'lines': [{'text': text, 'score': .99}]}
        for time, text in [
            (1, '好在有个开发者'), (1.5, '好在有个开发者'),
            (3, '指挥他逆向复刻自己'), (3.5, '指挥他逆向复刻自己'),
            (6, '30分钟搓出来开源版「Freefall」'), (6.5, '30分钟搓出来开源版「Freefall」'),
            (9, 'OpenAI放出Skydrive背后'),
        ]
    ]
    candidate, metrics = ocr.reconcile_burned_subtitles(raw, rows, fps=2, duration=20)
    text = candidate['segments'][0]['text']
    assert text == '好在有个开发者指挥他逆向复刻自己，30分钟搓出来开源版openAI放出Skydrive背后。'
    assert '「Freefall」' not in text and metrics['changed_segments'] == 1


def test_reconcile_restores_source_spaces_between_english_words():
    raw = {'segments': [{
        'start': 0, 'end': 10,
        'text': '对于能说清楚需求的场景，我们可以选择土豆姐的in your own words skill。',
    }]}
    rows = [
        {'time': time, 'lines': [
            {'text': '选择土豆姐的 In Your Own Words skill', 'score': .99},
        ]}
        for time in (1, 1.5, 2)
    ]
    candidate, _ = ocr.reconcile_burned_subtitles(raw, rows, fps=2, duration=10)
    assert candidate['segments'][0]['text'] == (
        '对于能说清楚需求的场景，我们可以选择土豆姐的In Your Own Words skill。'
    )


def test_source_spacing_only_joins_acronym_when_ocr_consistently_does():
    from backend.core.video.punctuation import preserve_source_spacing
    assert preserve_source_spacing(
        'in your own words skill', 'InYourOwnWordsskill', ocr='InYourOwnWordsskill',
    ) == 'In Your Own Words skill'
    assert preserve_source_spacing(
        '调用 open AI 接口', '调用 openAI 接口', ocr='调用 OpenAI 接口',
    ) == '调用 openAI 接口'
    assert preserve_source_spacing(
        '调用 test API 接口', '调用 testAPI 接口', ocr='调用 test API 接口',
    ) == '调用 test API 接口'


def test_title_card_spanning_segment_boundary_only_corrects_matching_words():
    raw = {'segments': [
        {'start': 0, 'end': 10, 'text': '30分钟搓出来开源版open AI放出skyd背后。'},
        {'start': 9.9, 'end': 20, 'text': '后的实时对话模型，原声支持全双攻视频。'},
    ]}
    rows = [
        {'time': time, 'lines': [{'text': 'OpenAI放出Skydrive背后的实时对话模型', 'score': .99}]}
        for time in (9, 9.5, 10, 10.5)
    ]
    candidate, _ = ocr.reconcile_burned_subtitles(raw, rows, fps=2, duration=20)
    assert candidate['segments'][0]['text'] == '30分钟搓出来开源版openAI放出Skydrive背后。'
    assert candidate['segments'][1]['text'] == '后的实时对话模型，原声支持全双攻视频。'


def test_ocr_noise_fragments_do_not_corrupt_chinese_text():
    raw = {'segments': [{'start': 0, 'end': 15, 'text': '参数少4分之1，扫描一下脑信号就能还原画面。'}]}
    rows = [
        {'time': time, 'lines': [{'text': '参数少1/4', 'score': .99}]} for time in (1, 1.5)
    ] + [
        {'time': time, 'lines': [{'text': '扫描一下脑信号ng', 'score': .99}]} for time in (4, 4.5)
    ] + [
        {'time': time, 'lines': [{'text': '就能还原画面', 'score': .99}]} for time in (7, 7.5)
    ]
    candidate, _ = ocr.reconcile_burned_subtitles(raw, rows, fps=2, duration=15)
    assert candidate['segments'][0]['text'] == raw['segments'][0]['text']


def test_uncovered_speech_is_never_deleted_by_a_short_cue():
    raw = {'segments': [{'start': 0, 'end': 10, 'text': '前面一句话后面一句话很长'}]}
    rows = [
        {'time': time, 'lines': [{'text': '前面一句话', 'score': .99}]} for time in (.5, 1)
    ]
    candidate, _ = ocr.reconcile_burned_subtitles(raw, rows, fps=2, duration=10)
    assert candidate['segments'][0]['text'] == raw['segments'][0]['text']


def test_ocr_derivative_is_source_bound_and_reviewed_final_wins(tmp_path,monkeypatch):
    import hashlib
    monkeypatch.setattr(video_study,'get_settings',lambda:SimpleNamespace(data_dir=tmp_path))
    vid='local-'+'b'*24;d=video_study.study_directory(vid);d.mkdir(parents=True)
    (d/'media.json').write_text(json.dumps({'title':'Sample','duration':10}))
    raw={'source':'asr','segments':[{'start':1,'end':2,'text':'精行'}]}
    raw_bytes=json.dumps(raw).encode();(d/'subtitles.json').write_bytes(raw_bytes)
    corrected={'source':'ocr-corrected+asr','base_sha256':hashlib.sha256(raw_bytes).hexdigest(),
               'segments':[{'start':1,'end':2,'text':'经行'}]}
    (d/'ocr-corrected-subtitles.json').write_text(json.dumps(corrected))
    assert video_study.load_study(vid)['segments'][0]['text']=='经行'
    reviewed={**corrected,'source':'ocr-reviewed+sensevoice',
              'segments':[{'start':1,'end':2,'text':'人工定稿'}]}
    (d/'reviewed-subtitles.json').write_text(json.dumps(reviewed))
    assert video_study.load_study(vid)['segments'][0]['text']=='人工定稿'
    changed=json.dumps({'source':'asr','segments':[{'start':1,'end':2,'text':'新识别'}]})
    (d/'subtitles.json').write_text(changed)
    loaded=video_study.load_study(vid)
    assert loaded['subtitle_source']=='asr' and loaded['segments'][0]['text']=='新识别'


def test_transcript_without_ocr_status_enters_natural_queue(tmp_path,monkeypatch):
    from backend.core.video import ocr_jobs as jobs
    vid='local-'+'c'*24;d=tmp_path/'study';d.mkdir()
    media=tmp_path/'2021'/'第2课.mp4';media.parent.mkdir();media.write_bytes(b'video')
    (d/'subtitles.json').write_text(json.dumps({'segments':[{'start':1,'end':2,'text':'字幕'}]}))
    item={'id':vid,'title':media.name,'duration':10}
    monkeypatch.setattr(jobs,'CHAN_ROOT',tmp_path)
    monkeypatch.setattr(jobs,'list_studies',lambda:[item])
    monkeypatch.setattr(jobs,'study_directory',lambda _:d)
    monkeypatch.setattr(jobs,'study_media_path',lambda _:media)
    monkeypatch.setattr(jobs,'study_group',lambda _:'chan')
    rows=jobs.ocr_candidate_rows('chan')
    assert len(rows)==1 and rows[0]['status']=='pending' and rows[0]['lifecycle']=='pending'
    assert rows[0]['path']=='2021/第2课.mp4'
    import hashlib
    source_hash=hashlib.sha256((d/'subtitles.json').read_bytes()).hexdigest()
    (d/'reviewed-subtitles.json').write_text(json.dumps({
        'source':'ocr-reviewed+sensevoice','base_sha256':source_hash,
        'segments':[{'start':1,'end':2,'text':'人工定稿'}],
    }))
    checked=jobs.ocr_candidate_rows('chan')[0]
    assert checked['status']=='reviewed-preserved' and checked['lifecycle']=='checked'
    (d/'subtitles.json').write_text(json.dumps({'segments':[{'start':1,'end':2,'text':'源稿已变化'}]}))
    assert jobs.ocr_candidate_rows('chan')[0]['lifecycle']=='pending'


def test_subtitle_ready_ids_exclude_unfinished_and_review_required(monkeypatch):
    from backend.core.video import ocr_jobs as jobs

    rows = [
        ('corrected', 'checked'), ('no-burned-subtitles', 'checked'),
        ('reviewed-preserved', 'checked'), ('user-revision-preserved', 'checked'),
        ('review-required', 'checked'), ('pending', 'pending'), ('failed', 'retry'), ('failed', 'failed'),
    ]
    monkeypatch.setattr(jobs, 'ocr_candidate_rows', lambda group: [
        {'id': f'video-{index}', 'status': status, 'lifecycle': lifecycle,
         'sampled_frames': 0, 'total_frames': 0, 'ocr_frames': 0}
        for index, (status, lifecycle) in enumerate(rows)
    ])
    progress = jobs.ocr_progress('bilibili')
    assert progress['subtitle_ready_ids'] == ['video-0', 'video-1', 'video-2']
    assert progress['checked'] == 5
    assert progress['review_required'] == 1


def test_display_stage_requires_current_and_published_ocr_evidence(tmp_path, monkeypatch):
    import hashlib

    from backend.core.video import ocr_jobs as jobs
    from backend.core.video.bilibili_import import write_asset

    video_id = 'BV1q8yRzjEDv'
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    directory = video_study.study_directory(video_id)
    directory.mkdir(parents=True)
    write_asset(directory, 'media', {'title': 'Sample', 'duration': 10, 'cid': 8})
    assert jobs.subtitle_processing_stage(video_id) == 'unprocessed'
    write_asset(directory, 'subtitle-discovery', {'status': 'missing'})
    assert jobs.subtitle_processing_stage(video_id) == 'provisional'

    segments = [{'start': 0, 'end': 1, 'text': '样例'}]
    write_asset(directory, 'subtitles', {'source': 'bilibili:ai-zh', 'segments': segments})
    source = directory / 'subtitles.json'
    sha = hashlib.sha256(source.read_bytes()).hexdigest()
    signature = {'video_id': video_id, 'video_size': None, 'video_mtime_ns': None,
                 'subtitle_sha256': sha, 'algorithm': jobs.ALGORITHM, 'remote_source': {'provider': 'bilibili', 'cid': 8}}
    for state in ('review-required', 'user-revision-preserved', 'corrected', 'reviewed-preserved'):
        write_asset(directory, 'ocr-status', {'status': state, 'source_signature': signature})
        assert jobs.subtitle_processing_stage(video_id) == 'provisional'
    write_asset(directory, 'ocr-status', {'status': 'corrected', 'source_signature': signature})
    write_asset(directory, 'ocr-corrected-subtitles', {'segments': segments, 'base_sha256': sha})
    assert jobs.subtitle_processing_stage(video_id) == 'complete'
    assert jobs.ocr_progress('bilibili', include_stages=True)['subtitle_stages'][video_id] == 'complete'
    write_asset(directory, 'ocr-status', {'status': 'no-burned-subtitles', 'source_signature': signature})
    assert jobs.subtitle_processing_stage(video_id) == 'complete'
    write_asset(directory, 'subtitles', {'source': 'new', 'segments': segments})
    assert jobs.subtitle_processing_stage(video_id) == 'provisional'


def test_completed_scan_without_burned_text_is_marked_checked(tmp_path,monkeypatch):
    from backend.core.video import ocr_jobs as jobs
    d=tmp_path/'study';d.mkdir()
    (d/'subtitles.json').write_text(json.dumps({'segments':[{'start':1,'end':2,'text':'语音'}]}))
    (d/'media.json').write_text(json.dumps({'duration':4}))
    monkeypatch.setattr(jobs,'study_directory',lambda _:d)
    signature={'subtitle_sha256':'stable'}
    result=jobs.audit_completed_ocr('unused',signature,{
        'fps':2,'total_frames':8,'ocr_frames':8,
        'observations':[{'time':t,'lines':[]} for t in (.25,.75,1.25,1.75,2.25,2.75,3.25,3.75)],
    })
    assert result['status']=='no-burned-subtitles'
    assert json.loads((d/'ocr-status.json').read_text())['status']=='no-burned-subtitles'


def test_scan_checkpoint_resumes_after_bounded_batch(tmp_path,monkeypatch):
    import subprocess
    d=tmp_path/'study';d.mkdir()
    source=tmp_path/'source.mp4';source.write_bytes(b'video')
    (d/'media.json').write_text(json.dumps({'duration':5}))
    monkeypatch.setattr(ocr,'study_directory',lambda _:d)
    monkeypatch.setattr(ocr,'study_media_path',lambda _:source)
    monkeypatch.setattr(ocr,'plan_subtitle_ocr_frames',
                        lambda frames,verify_frames=6:[[index] for index in range(len(frames))])

    def fake_run(command,**kwargs):
        if command[0]=='ffprobe':
            return SimpleNamespace(stdout=json.dumps({'streams':[{'width':100,'height':50}]}).encode())
        seconds=float(command[command.index('-t')+1])
        pattern=Path(command[-1])
        for index in range(1,round(seconds*2)+1):
            (pattern.parent/(f'{index:06d}.png')).touch()
        return SimpleNamespace()
    monkeypatch.setattr(subprocess,'run',fake_run)
    monkeypatch.setattr('backend.core.ocr.preview.run_paddle_ocr_batch',
                        lambda paths,**kwargs:[{'document':{'flags':{'paddleocr_payload':{'line':1}}}} for _ in paths])
    monkeypatch.setattr('backend.core.ocr.spatial_document.extract_ocr_spatial_document',
                        lambda payload:{'lines':[{'text':'经行','score':.99}]})
    pause_calls=0
    def pause_after_first_batch():
        nonlocal pause_calls
        pause_calls+=1
        return pause_calls>=2
    first=ocr.scan_burned_subtitles('unused',fps=2,should_pause=pause_after_first_batch)
    assert first['yielded'] and not first['complete']
    assert first['next_frame']==8 and len(first['observations'])==8
    final=ocr.scan_burned_subtitles('unused',fps=2,should_pause=lambda:False)
    assert final['complete'] and final['next_frame']==10 and len(final['observations'])==10
    assert final['ocr_frames']==10


def test_short_video_with_one_burned_cue_stays_visible_for_review(tmp_path,monkeypatch):
    from backend.core.video import ocr_jobs as jobs
    d=tmp_path/'study';d.mkdir()
    (d/'subtitles.json').write_text(json.dumps({'segments':[{'start':1,'end':2,'text':'经行'}]}))
    (d/'media.json').write_text(json.dumps({'duration':3}))
    monkeypatch.setattr(jobs,'study_directory',lambda _:d)
    result=jobs.audit_completed_ocr('unused',{'subtitle_sha256':'stable'},{
        'fps':2,'total_frames':6,'ocr_frames':1,
        'observations':[{'time':(i + .5) / 2,
                         'lines':[{'text':'经行','score':.99}] if i == 2 else [],
                         'recognition':'ocr'} for i in range(6)],
    })
    assert result['status']=='review-required'
    candidate=json.loads((d/'ocr-candidate-subtitles.json').read_text())
    assert candidate['segments'][0]['text']=='经行'


def test_final_review_required_removes_incremental_preview(tmp_path, monkeypatch):
    from backend.core.video import ocr_jobs as jobs
    d = tmp_path/'study'
    d.mkdir()
    (d/'subtitles.json').write_text(json.dumps({'segments':[{'start':1,'end':2,'text':'hello'}]}), encoding='utf-8')
    (d/'media.json').write_text(json.dumps({'duration':3}), encoding='utf-8')
    (d/'ocr-corrected-subtitles.json').write_text(json.dumps({
        'source':'ocr-corrected+asr','incremental':True,
        'segments':[{'start':1,'end':2,'text':'hello'}]}), encoding='utf-8')
    monkeypatch.setattr(jobs,'study_directory',lambda _:d)
    result=jobs.audit_completed_ocr('unused',{'subtitle_sha256':'stable'},{
        'fps':2,'total_frames':6,'ocr_frames':1,
        'observations':[{'time':(i + .5) / 2,
                         'lines':[{'text':'hello','score':.99}] if i == 2 else [],
                         'recognition':'ocr'} for i in range(6)],
    })
    assert result['status']=='review-required'
    assert not (d/'ocr-corrected-subtitles.json').exists()


def test_remote_bilibili_transcript_is_queued_ahead_of_local_courses(tmp_path, monkeypatch):
    from backend.core.video import ocr_jobs as jobs
    remote = 'BV1kZWX62ENY'
    local = 'local-' + 'd'*24
    for vid in [remote, local]:
        root = tmp_path/vid
        root.mkdir()
        (root/'subtitles.json').write_text(json.dumps({'segments':[{'text':'字幕'}]}))
        (root/'media.json').write_text(json.dumps({'cid':123}))
    source = tmp_path/'course.mp4'
    source.write_bytes(b'video')
    def media(vid):
        if vid == remote:
            raise FileNotFoundError(vid)
        return source
    monkeypatch.setattr(jobs, 'study_media_path', media)
    monkeypatch.setattr(jobs, 'study_directory', lambda vid: tmp_path/vid)
    monkeypatch.setattr(jobs, 'list_studies', lambda: [
        {'id':local,'title':'A','duration':5}, {'id':remote,'title':'Z','duration':5}])
    rows = jobs.ocr_candidate_rows()
    assert [r['id'] for r in rows] == [remote, local]
    assert rows[0]['media_source'] == 'bilibili-stream'
    assert rows[0]['source_signature']['remote_source'] == {'provider':'bilibili','cid':123}


def test_full_audit_includes_video_without_transcript_and_readmits_service_failure(tmp_path, monkeypatch):
    from backend.core.video import ocr_jobs as jobs
    from backend.core.video.bilibili_import import write_asset

    video_id = 'BV1q8yRzjEDv'
    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    directory = video_study.study_directory(video_id)
    directory.mkdir(parents=True)
    write_asset(directory, 'media', {'title': 'Sample', 'duration': 1, 'cid': 8})
    row, = jobs.ocr_candidate_rows()
    signature = row['source_signature']
    assert signature['subtitle_sha256'] is None and row['lifecycle'] == 'pending'

    write_asset(directory, 'ocr-status', {
        'status': 'failed', 'attempts': 3, 'retry_at': 9_999_999_999, 'source_signature': signature,
        'error': 'OCR batch 服务请求失败：503 Server Error: Service Unavailable',
    })
    row, = jobs.ocr_candidate_rows()
    assert row['lifecycle'] == 'pending' and row['attempts'] == 0

    scan = {'fps': 2, 'total_frames': 2, 'ocr_frames': 2,
            'observations': [{'time': t, 'lines': [{'text': '画面字幕', 'score': .99}]} for t in (.25, .75)]}
    with pytest.raises(ValueError, match='未完成'):
        jobs.audit_completed_ocr(video_id, signature, {**scan, 'observations': scan['observations'][:1]})
    assert jobs.audit_completed_ocr(video_id, signature, scan)['status'] == 'awaiting-transcript'
    assert jobs.ocr_progress()['awaiting_transcript'] == 1
    assert jobs.subtitle_processing_stage(video_id) == 'provisional'
    assert not (directory / 'ocr-corrected-subtitles.json').exists()

    silent_scan = {**scan, 'observations': [{'time': t, 'lines': []} for t in (.25, .75)]}
    assert jobs.audit_completed_ocr(video_id, signature, silent_scan)['status'] == 'no-burned-subtitles'
    assert jobs.subtitle_processing_stage(video_id) == 'provisional'
    write_asset(directory, 'subtitle-discovery', {'status': 'missing'})
    assert jobs.subtitle_processing_stage(video_id) == 'complete'
    write_asset(directory, 'subtitles', {'segments': [{'start': 0, 'end': 1, 'text': '语音字幕'}]})
    assert jobs.ocr_candidate_rows()[0]['lifecycle'] == 'pending'


def test_ocr_queue_rotates_across_sources_and_keeps_each_sources_order(monkeypatch):
    from backend.core.video import ocr_jobs as jobs

    rows = [
        {'id': 'bili-first', 'group': 'bilibili', 'updated_at': 10},
        {'id': 'bili-next', 'group': 'bilibili', 'updated_at': 0},
        {'id': 'chan-first', 'group': 'chan', 'updated_at': 8},
        {'id': 'titan-first', 'group': 'titan', 'updated_at': 0},
    ]
    for row in rows:
        row.update(status='pending', lifecycle='pending', sampled_frames=0, total_frames=20, ocr_frames=0)
    monkeypatch.setattr(jobs, 'ocr_candidate_rows', lambda group: rows)
    assert jobs.ocr_progress()['current']['id'] == 'titan-first'
    rows[-1]['updated_at'] = 11
    assert jobs.ocr_progress()['current']['id'] == 'chan-first'
    rows[2]['updated_at'] = 12
    assert jobs.ocr_progress()['current']['id'] == 'bili-first'


@pytest.mark.parametrize('next_frame', [0, 8])
def test_eof_completes_near_end_but_missing_initial_frames_is_failure(tmp_path, monkeypatch, next_frame):
    import subprocess
    root = tmp_path/'study'
    root.mkdir()
    source = tmp_path/'video.mp4'
    source.write_bytes(b'video')
    (root/'media.json').write_text(json.dumps({'duration':5}))
    (root/'ocr-observations-gated.json').write_text(json.dumps({
        'signature':[source.stat().st_size,source.stat().st_mtime_ns], 'fps':2,
        'crop':[0,37,100,13], 'observations':[{'time':i/2,'lines':[]} for i in range(next_frame)],
        'next_frame':next_frame,'total_frames':10,'complete':False}))
    monkeypatch.setattr(ocr, 'study_directory', lambda _:root)
    monkeypatch.setattr(ocr, 'study_media_path', lambda _:source)
    monkeypatch.setattr(subprocess, 'run', lambda command,**kwargs: SimpleNamespace(
        stdout=json.dumps({'streams':[{'width':100,'height':50}]}).encode()))
    if next_frame == 0:
        with pytest.raises(ValueError, match='不能判定'):
            ocr.scan_burned_subtitles('unused')
    else:
        result = ocr.scan_burned_subtitles('unused')
        assert result['complete'] and result['total_frames'] == 8
        assert json.loads((root/'ocr-observations-gated.json').read_text())['complete']


def test_stale_incomplete_flag_cannot_keep_completed_scan_in_queue(tmp_path, monkeypatch):
    import subprocess
    root = tmp_path/'study'
    root.mkdir()
    source = tmp_path/'video.mp4'
    source.write_bytes(b'video')
    (root/'media.json').write_text(json.dumps({'duration':5}))
    (root/'ocr-observations-gated.json').write_text(json.dumps({
        'signature':[source.stat().st_size,source.stat().st_mtime_ns], 'fps':2,
        'crop':[0,37,100,13], 'observations':[],
        'next_frame':8,'total_frames':8,'complete':False}))
    monkeypatch.setattr(ocr, 'study_directory', lambda _:root)
    monkeypatch.setattr(ocr, 'study_media_path', lambda _:source)
    commands = []
    def run(command,**kwargs):
        commands.append(command[0])
        return SimpleNamespace(stdout=json.dumps({'streams':[{'width':100,'height':50}]}).encode())
    monkeypatch.setattr(subprocess, 'run', run)
    assert ocr.scan_burned_subtitles('unused')['complete']
    assert commands == ['ffprobe']


def test_viewer_activity_ranks_playing_recent_and_idle(tmp_path, monkeypatch):
    from backend.core.video import activity

    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(activity, 'time', SimpleNamespace(time=lambda: 1000.0))
    activity.touch_video_activity('BV1aaaaaaaaa', playing=True, position=12)
    activity.touch_video_activity('BV1bbbbbbbbb', playing=False, position=4)
    items = activity.read_activities()
    assert activity.activity_priority(items['BV1aaaaaaaaa'], 1005) == (0, -1000.0)
    assert activity.activity_priority(items['BV1bbbbbbbbb'], 1005) == (1, -1000.0)
    assert activity.activity_priority(items['BV1aaaaaaaaa'], 1030) == (1, -1000.0)
    assert activity.activity_priority(items['BV1bbbbbbbbb'], 1301) == (2, 0.0)
    assert activity.active_priority_delay(items, 1005) == 2.0
    items.pop('BV1aaaaaaaaa')
    assert activity.active_priority_delay(items, 1005) == 5.0


def test_ocr_queue_prioritizes_playing_then_recent_video(monkeypatch):
    from backend.core.video import ocr_jobs as jobs

    rows = [
        {'id': 'normal', 'group': 'bilibili', 'updated_at': 0, 'lifecycle': 'pending',
         'activity_rank': 2, 'activity_at': 0},
        {'id': 'recent', 'group': 'chan', 'updated_at': 0, 'lifecycle': 'pending',
         'activity_rank': 1, 'activity_at': 50},
        {'id': 'playing', 'group': 'titan', 'updated_at': 0, 'lifecycle': 'pending',
         'activity_rank': 0, 'activity_at': 60},
    ]
    for row in rows:
        row.update(status='pending', sampled_frames=0, total_frames=20, ocr_frames=0)
    monkeypatch.setattr(jobs, 'ocr_candidate_rows', lambda group: rows)
    assert jobs.ocr_progress()['current']['id'] == 'playing'
    rows[2]['status'] = 'corrected'
    rows[2]['lifecycle'] = 'checked'
    assert jobs.ocr_progress()['current']['id'] == 'recent'
    rows[1]['status'] = 'corrected'
    rows[1]['lifecycle'] = 'checked'
    assert jobs.ocr_progress()['current']['id'] == 'normal'


def test_incremental_ocr_publishes_verified_prefix_only(tmp_path, monkeypatch):
    from backend.core.video import ocr_jobs as jobs

    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    video_id = 'BV1q8yRzjEDv'
    directory = video_study.study_directory(video_id)
    directory.mkdir(parents=True)
    raw = {'source': 'asr', 'segments': [
        {'start': 0, 'end': 2, 'text': '精行'},
        {'start': 4, 'end': 6, 'text': '第二句'},
        {'start': 8, 'end': 9, 'text': '第三句'},
    ]}
    (directory / 'subtitles.json').write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
    (directory / 'media.json').write_text(json.dumps({'title': 'Sample', 'duration': 10}), encoding='utf-8')
    observations = {
        'fps': 2, 'total_frames': 20, 'complete': False,
        'observations': [{'time': t, 'lines': [{'text': '经行', 'score': .99}]}
                         for t in (0.25, 0.75, 1.25, 1.75, 2.25, 2.75, 3.25)],
    }
    result = jobs.publish_incremental_ocr(video_id, observations)
    assert result['status'] == 'partial'
    saved = json.loads((directory / 'ocr-corrected-subtitles.json').read_text(encoding='utf-8'))
    assert saved['incremental'] is True and saved['verified_through'] == 3.25
    assert [segment['text'] for segment in saved['segments']] == ['经行', '第二句', '第三句']
    assert saved['metrics']['verified_segments'] == 1 and saved['metrics']['changed_segments'] == 1


def test_incremental_ocr_waits_until_window_is_fully_observed(tmp_path, monkeypatch):
    from backend.core.video import ocr_jobs as jobs

    monkeypatch.setattr(video_study, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    video_id = 'BV1q8yRzjEDv'
    directory = video_study.study_directory(video_id)
    directory.mkdir(parents=True)
    raw = {'source': 'asr', 'segments': [{'start': 0, 'end': 2, 'text': '精行'}]}
    (directory / 'subtitles.json').write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
    (directory / 'media.json').write_text(json.dumps({'title': 'Sample', 'duration': 10}), encoding='utf-8')
    early = {
        'fps': 2, 'total_frames': 20, 'complete': False,
        'observations': [{'time': t, 'lines': [{'text': '经行', 'score': .99}]}
                         for t in (0.25, 0.75, 1.25)],
    }
    assert jobs.publish_incremental_ocr(video_id, early) is None
    assert not (directory / 'ocr-corrected-subtitles.json').exists()


def test_scan_notifies_incremental_checkpoint_callback(tmp_path, monkeypatch):
    import subprocess

    directory = tmp_path / 'study'
    directory.mkdir()
    source = tmp_path / 'source.mp4'
    source.write_bytes(b'video')
    (directory / 'media.json').write_text(json.dumps({'duration': 5}), encoding='utf-8')
    monkeypatch.setattr(ocr, 'study_directory', lambda _: directory)
    monkeypatch.setattr(ocr, 'study_media_path', lambda _: source)
    monkeypatch.setattr(ocr, 'plan_subtitle_ocr_frames',
                        lambda frames, verify_frames=6: [[index] for index in range(len(frames))])

    def fake_run(command, **kwargs):
        if command[0] == 'ffprobe':
            return SimpleNamespace(stdout=json.dumps({'streams': [{'width': 100, 'height': 50}]}).encode())
        seconds = float(command[command.index('-t') + 1])
        pattern = Path(command[-1])
        for index in range(1, round(seconds * 2) + 1):
            (pattern.parent / (f'{index:06d}.png')).touch()
        return SimpleNamespace()

    monkeypatch.setattr(subprocess, 'run', fake_run)
    monkeypatch.setattr('backend.core.ocr.preview.run_paddle_ocr_batch',
                        lambda paths, **kwargs: [{'document': {'flags': {'paddleocr_payload': {'line': 1}}}}
                                                 for _ in paths])
    monkeypatch.setattr('backend.core.ocr.spatial_document.extract_ocr_spatial_document',
                        lambda payload: {'lines': [{'text': '经行', 'score': .99}]})
    seen = []
    state = ocr.scan_burned_subtitles(
        'unused', fps=2, budget_seconds=100,
        on_checkpoint=lambda value: seen.append((len(value['observations']), bool(value.get('complete')))),
    )
    assert seen == [(8, False), (10, True)]
    assert state['complete']
