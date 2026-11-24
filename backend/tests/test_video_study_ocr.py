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
    assert progress['subtitle_ready_ids'] == ['video-0', 'video-1', 'video-2', 'video-3']
    assert progress['checked'] == 5
    assert progress['review_required'] == 1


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


def test_ocr_is_registered_as_default_idle_background_job():
    from backend.core.jobs import local_handlers, scheduler
    from backend.core.jobs.local_runtime import get_local_job_spec
    spec=get_local_job_spec('video_study_ocr')
    assert spec.resource_key=='video-study-ocr' and spec.cancellable is False
    assert 'video_study_ocr' in scheduler.DEFAULT_ENABLED_TASK_KEYS
    task=next(item for item in scheduler.BACKGROUND_TASK_SPECS if item.key=='video_study_ocr')
    assert task.category=='媒体' and task.schedule_label=='每两分钟检查资源'


def test_short_video_with_one_burned_cue_stays_visible_for_review(tmp_path,monkeypatch):
    from backend.core.video import ocr_jobs as jobs
    d=tmp_path/'study';d.mkdir()
    (d/'subtitles.json').write_text(json.dumps({'segments':[{'start':1,'end':2,'text':'经行'}]}))
    (d/'media.json').write_text(json.dumps({'duration':3}))
    monkeypatch.setattr(jobs,'study_directory',lambda _:d)
    result=jobs.audit_completed_ocr('unused',{'subtitle_sha256':'stable'},{
        'fps':2,'total_frames':6,'ocr_frames':1,
        'observations':[{'time':1,'lines':[{'text':'经行','score':.99}],'recognition':'ocr'}],
    })
    assert result['status']=='review-required'
    candidate=json.loads((d/'ocr-candidate-subtitles.json').read_text())
    assert candidate['segments'][0]['text']=='经行'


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
