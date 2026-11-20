import json
from types import SimpleNamespace
from pathlib import Path
from backend.core.video import chan_transcription as chan
from backend.core.video import study as video_study


def test_pending_media_visible_and_idle_resume_keeps_corrected_text(tmp_path, monkeypatch):
    from backend.core.jobs import local_runtime
    settings=lambda: SimpleNamespace(data_dir=tmp_path)
    monkeypatch.setattr(chan,'get_settings',settings)
    monkeypatch.setattr(video_study,'get_settings',settings)
    monkeypatch.setattr(chan,'idle_resources',lambda:True)
    monkeypatch.setattr(local_runtime,'find_active_local_job_run',lambda *a:None)
    model=tmp_path/'models'/'wechat-sensevoice-int8-20240717';model.mkdir(parents=True)
    (model/'manifest.json').write_text(json.dumps({'files':{'model.int8.onnx':'hash'}}))
    directory=video_study.study_directory('local-'+'a'*24);directory.mkdir(parents=True)
    media=tmp_path/'source.mp4';media.write_bytes(b'a');stat=media.stat()
    (directory/'media.json').write_text(json.dumps({'title':'pending','duration':240,
        'video_path':str(media),'source_root':str(tmp_path),
        'signature':{'size':1,'mtime_ns':stat.st_mtime_ns}}))
    assert video_study.list_studies()[0]['title']=='pending'
    assert video_study.load_study(directory.name)['segments']==[]
    calls=[]
    def recognize(path, model, *, start_seconds, duration_seconds):
        calls.append(start_seconds)
        if start_seconds==120: raise RuntimeError('transient')
        return {'segments':[{'start':start_seconds,'end':start_seconds+1,'text':'识别'}]}
    monkeypatch.setattr(chan,'transcribe_local_video',recognize)
    chan.run_chan_transcription_slice()
    assert json.loads((directory/'transcription.json').read_text())['offset']==120
    assert not (directory/'subtitles.json').exists()
    assert calls==[0,120]
    # Backoff skips the failed item, then resumes at exactly the saved offset.
    chan.run_chan_transcription_slice();assert calls==[0,120]
    state=json.loads((directory/'transcription.json').read_text());state['retry_at']=0
    (directory/'transcription.json').write_text(json.dumps(state))
    monkeypatch.setattr(chan,'transcribe_local_video',lambda *a,**kw:{'segments':[{'start':kw['start_seconds'],'end':121,'text':'续跑'}]})
    (directory/'my-subtitles-1.json').write_text('protected')
    chan.run_chan_transcription_slice()
    assert [s['start'] for s in video_study.load_study(directory.name)['segments']]==[0,120]
    assert (directory/'my-subtitles-1.json').read_text()=='protected'
    chan.run_chan_transcription_slice()
    assert (directory/'my-subtitles-1.json').read_text()=='protected'


def test_busy_machine_does_not_start_model(monkeypatch):
    from backend.core.jobs import local_runtime
    monkeypatch.setattr(local_runtime,'find_active_local_job_run',lambda *a:None)
    monkeypatch.setattr(chan,'idle_resources',lambda:False)
    assert chan.run_chan_transcription_slice()['status']=='deferred'

def test_queue_keeps_natural_path_order_even_with_later_checkpoint(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from backend.core.video import study as video_study
    from backend.core.video import chan_transcription as chan
    monkeypatch.setattr(video_study,'get_settings',lambda:SimpleNamespace(data_dir=tmp_path/'data'))
    monkeypatch.setattr(chan,'CHAN_ROOT',tmp_path/'lessons')
    for i,name in enumerate(['第10课','第2课','第1课']):
        path=chan.CHAN_ROOT/'2021'/f'{name}.mp4';path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'video')
        d=video_study.study_directory('local-'+str(i)*24);d.mkdir(parents=True)
        (d/'media.json').write_text(json.dumps({'title':name,'duration':100,'video_path':str(path)}))
        if i==0:(d/'transcription.json').write_text(json.dumps({'offset':20}))
    p=chan.chan_transcription_progress()
    assert [r['title'] for r in p['queue']]==['第1课','第2课','第10课']
    assert p['total']==3 and p['processed_seconds']==20
    assert p['folders']==[{'name':'2021','total':3,'completed':0}]
