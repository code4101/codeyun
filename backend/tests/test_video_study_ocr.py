import json
from types import SimpleNamespace
import pytest
from backend.core import video_study,video_study_ocr as ocr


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
    from backend.core.video_study_timing import timed_fragments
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
