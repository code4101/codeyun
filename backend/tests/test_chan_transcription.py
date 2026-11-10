import json
from types import SimpleNamespace
from pathlib import Path
from backend.core import chan_transcription as chan, video_study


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
