import json
from types import SimpleNamespace

from backend.core.skilldep_materials import maintenance as m


def test_delta_counts_growth_not_removed_bytes():
    old = {'content_judgments': 4, 'materials': {
        'a': {'have_bytes': 100, 'organized': False}, 'b': {'have_bytes': 200}}}
    new = {'content_judgments': 7, 'materials': {
        'a': {'have_bytes': 150, 'organized': True}, 'b': {'have_bytes': 100, 'organized': False},
        'new': {'have_bytes': 1000, 'organized': False}}}
    delta = m.progress_delta(old, new)
    assert delta['download_bytes_gained'] == 50
    assert delta['newly_organized'] == ['a']
    assert delta['new_content_judgments'] == 3


def test_closeout_never_restarts_downloads(tmp_path, monkeypatch):
    from backend.core.jobs import local_runtime as jobs
    from backend.core.skilldep_materials import resume_queue
    q = tmp_path / 'skilldep-resume'
    q.mkdir()
    (q / 'config.json').write_text('{"closed":true}')
    calls = []
    monkeypatch.setattr(jobs, 'find_active_local_job_run', lambda kind: None)
    monkeypatch.setattr(jobs, 'submit_local_job', lambda **kw:
                        calls.append(kw['job_type']) or SimpleNamespace(id='job'))
    hub = SimpleNamespace(progress=lambda: {})
    assert m.run_check(hub=hub, data_dir=tmp_path)['downloads_closed']
    assert calls == ['skilldep.auto-finalize']
    monkeypatch.setattr(resume_queue, 'queue_dir', lambda: q)
    assert resume_queue.tick(hub=hub)['skipped'] == 'downloads closed'


def test_audit_nudges_idle_queue_and_reports_stalls_per_lane(tmp_path, monkeypatch):
    from backend.core.jobs import local_runtime as jobs
    calls = []
    monkeypatch.setattr(jobs, 'find_active_local_job_run', lambda kind:
                        SimpleNamespace(id='active') if kind == 'skilldep.resume' else None)
    monkeypatch.setattr(jobs, 'submit_local_job', lambda **kw:
                        calls.append(kw) or SimpleNamespace(id='new'))
    class Hub:
        def progress(self):
            return {'a': {'stage': 'downloading', 'have_bytes': 100},
                    'b': {'stage': 'organize', 'have_bytes': 100}}
    result = m.run_check(hub=Hub(), data_dir=tmp_path)
    assert result['delta']['baseline']
    assert len(calls) == 1 and calls[0]['job_type'] == 'skilldep.auto-finalize'
    path = tmp_path / 'skilldep-maintenance/latest.json'
    prev = json.loads(path.read_text(encoding='utf-8'))
    prev['organize_last_progress_at'] = '2020-01-01T00:00:00+00:00'
    prev['download_last_progress_at'] = '2020-01-01T00:00:00+00:00'
    path.write_text(json.dumps(prev), encoding='utf-8')
    cache = tmp_path / 'skilldep-content-api/cache'
    cache.mkdir(parents=True)
    (cache / 'one.json').write_text('{}')
    result = m.run_check(hub=Hub(), data_dir=tmp_path)
    assert result['delta']['new_content_judgments'] == 1
    assert result['alerts'] == ['download: 90 分钟未检测到实际增量']
