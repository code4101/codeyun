from backend.core.video_study_timing import timed_fragments

def test_real_token_timing_preserves_text_and_ignores_mismatching_recognition():
    text='量变就会变成质变，这就好像一辆大巴车。'
    raw='量变就会变成赤变，这就好像一辆大巴车。'
    times=[i*.18 for i in range(len(raw))]
    pieces=timed_fragments(text,list(raw),times,6)
    assert ''.join(text[p['from']:p['to']] for p in pieces)==text
    assert len(pieces)>1
    assert pieces[1]['start'] in times
    assert timed_fragments(text,['错'],[0],6)==[]
