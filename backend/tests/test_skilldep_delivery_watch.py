import json
import os
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from backend.core.skilldep_materials import delivery_watch as w


def test_probe_waits_for_verifier_account_and_releases_lease(monkeypatch):
    from backend.core.baidu_netdisk import automation, automation_config
    calls = []
    monkeypatch.setattr(w.subprocess, 'run', lambda args, **kw:
        calls.append(args) or SimpleNamespace(returncode=0, stdout='{"token":"test-lease"}'))
    @contextmanager
    def native(owner, **kw):
        assert kw == {'lease_token': 'test-lease', 'account_wait_seconds': 30}
        client = SimpleNamespace(prepare_window=lambda name: None,
            observe_transfers=lambda: (None, SimpleNamespace(texts=lambda: ['上传中', '设计', '3 GB/70 GB'])))
        yield SimpleNamespace(client=client)
    monkeypatch.setattr(automation_config, 'load_automation_config', lambda: None)
    monkeypatch.setattr(automation, 'NetdiskAutomation', lambda cfg: SimpleNamespace(native=native))
    assert w.probe_transfers(['设计'])['rows']['设计']['bytes_label'] == '3 GB/70 GB'
    assert calls[-1][-3:] == ['release', '--token', 'test-lease']


def snapshot(**changes):
    row = {'job_status': 'running', 'stage': 'building', 'heartbeat_at': 2000,
           'build_signature': [3, [['part', 100, 1]]],
           'transfer': {'status': 'observed', 'rows': {}}, 'verification_signature': [[], {}]}
    row.update(changes)
    return row


def test_live_heartbeat_does_not_hide_frozen_archive():
    old = snapshot(); old.update(build_progress_at=100, transfer_progress_at=100)
    result = w.classify(snapshot(), old, 2000)
    assert '压缩输出连续30分钟没有实际增长' in result['faults']


def test_growth_and_busy_desktop_are_not_faults():
    old = snapshot(); old.update(build_progress_at=100)
    result = w.classify(snapshot(build_signature=[4, []], transfer={'status': 'deferred'}), old, 2000)
    assert not result['faults'] and result['build_progress_at'] == 2000


def test_transfer_bytes_not_speed_define_progress():
    old = snapshot(stage='transmitting', transfer={'status': 'observed', 'rows': {'设计': {'bytes_label': '1GB/70GB'}}})
    old.update(build_progress_at=100, transfer_progress_at=100)
    same = snapshot(stage='transmitting', transfer={**old['transfer'], 'speed_label': '3 MB/S'})
    assert '本批可见上传任务连续30分钟没有字节进展' in w.classify(same, old, 2000)['faults']
    growing = snapshot(stage='transmitting', transfer={'status': 'observed', 'rows': {'设计': {'bytes_label': '5GB/70GB'}}})
    assert not w.classify(growing, old, 2000)['faults']


def test_probe_parser_ignores_unrelated_uploads():
    result = w.transfer_progress(['我的私人目录', '1GB/2GB', '设计', '1.76 GB/70.92 GB', '1.18 MB/S', '正在排队'], ['设计'])
    assert list(result['rows']) == ['设计']
    assert result['rows']['设计']['bytes_label'] == '1.76 GB/70.92 GB'


def test_queued_supplement_tracks_preceding_bytes_and_preserves_canonical_name():
    domain = 'SkillDep_补充_20261109'
    def probe(done):
        return w.transfer_progress(['市场营销', f'{done} GB/168 GB',
            'SkillDep 补充 20261109', '0B/1.08 GB', '正在排队...'], [domain])
    old = snapshot(stage='transmitting', transfer=probe(147))
    old.update(transfer_progress_at=100, verification_progress_at=100)
    current = snapshot(stage='transmitting', transfer=probe(148))
    assert current['transfer']['rows'][domain]['queued']
    assert not w.classify(current, old, 2000)['faults']
    frozen = snapshot(stage='transmitting', transfer=probe(147))
    assert '本批可见上传任务连续30分钟没有字节进展' in w.classify(frozen, old, 2000)['faults']


def test_ocr_name_collision_is_not_guessed():
    assert not w.transfer_progress(['A B', '0B/1GB'], ['A_B', 'A B'])['rows']


def setup_batch(tmp_path, job_status, submission=None):
    state = tmp_path/'skilldep-delivery'/'batch'; state.mkdir(parents=True)
    output = tmp_path/'export'/'SkillDep'; output.mkdir(parents=True)
    (state/'plan.json').write_text(json.dumps({'output': str(output)}))
    (state/'status.json').write_text(json.dumps({'stage': 'building', 'built_archives': 3,
        'domains': {'设计': {'submission': submission} if submission else {}}}))
    job = SimpleNamespace(id='old', status=job_status, input_json={'state': str(state)}, heartbeat_at=time.time(),
                          queued_at=time.time(), error_message='worker exited', user_id=7)
    return state, output, job


def test_watch_respects_explicit_cancellation(tmp_path, monkeypatch):
    from backend.core.jobs import local_runtime as jobs
    state, out, job = setup_batch(tmp_path, 'cancelled')
    monkeypatch.setattr(jobs, 'list_local_job_runs', lambda **kw: [job])
    monkeypatch.setattr(jobs, 'submit_local_job_once', lambda **kw: pytest.fail('cancelled job must stay stopped'))
    result = w.run_check(data_dir=tmp_path, observe=lambda d: {'status': 'observed', 'rows': {}})
    assert result['deliveries'][0]['action'] == 'respect_user_cancellation'


def test_dead_worker_restarts_with_same_plan_and_owner(tmp_path, monkeypatch):
    from backend.core.jobs import local_runtime as jobs
    state, out, job = setup_batch(tmp_path, 'interrupted', {'status': 'submitted'})
    calls = []
    monkeypatch.setattr(jobs, 'list_local_job_runs', lambda **kw: [job])
    monkeypatch.setattr(jobs, 'submit_local_job_once', lambda **kw: (calls.append(kw) or SimpleNamespace(id='new'), True))
    result = w.run_check(data_dir=tmp_path, observe=lambda d: {'status': 'deferred'})
    assert result['deliveries'][0]['action'] == 'restarted'
    assert calls[0]['user_id'] == 7 and calls[0]['payload']['state'] == str(state)


def test_ambiguous_submission_is_never_replayed(tmp_path, monkeypatch):
    from backend.core.jobs import local_runtime as jobs
    state, out, job = setup_batch(tmp_path, 'failed', {'status': 'state_unknown'})
    monkeypatch.setattr(jobs, 'list_local_job_runs', lambda **kw: [job])
    monkeypatch.setattr(jobs, 'submit_local_job_once', lambda **kw: pytest.fail('uncertain transfer must not replay'))
    with pytest.raises(RuntimeError, match='不能机械重启'):
        w.run_check(data_dir=tmp_path, observe=lambda d: {'status': 'observed', 'rows': {}})
    assert (state/'watch/latest.json').exists()


@pytest.mark.skipif(os.name != 'nt', reason='PowerShell Windows recovery')
def test_quarantine_keeps_originals_and_completed_archives(tmp_path):
    output = tmp_path/'export'/'SkillDep'; output.mkdir(parents=True)
    partial = output/'pending.zip.partial'; partial.write_bytes(b'partial')
    done = output/'done.zip'; done.write_bytes(b'completed')
    original = tmp_path/'accepted-source.dat'; original.write_bytes(b'accepted')
    state = tmp_path/'state'; state.mkdir()
    assert w.quarantine_partials(output, state, 'stopped-job') == ['pending.zip.partial']
    assert not partial.exists()
    assert (output.parent/'interrupted/stopped-job/pending.zip.partial').read_bytes() == b'partial'
    assert done.read_bytes() == b'completed' and original.read_bytes() == b'accepted'


def test_continuous_watch_keeps_start_to_start_half_hour_cadence(tmp_path, monkeypatch):
    from backend.core.jobs import local_handlers as h, scheduler
    clock = {'at': 0.0}; starts = []; disabled = []
    def check():
        starts.append(clock['at'])
        clock['at'] += 17  # account/UI observation consumes time too
        return {'complete': len(starts) == 2}
    monkeypatch.setattr(w, 'run_check', check)
    monkeypatch.setattr(time, 'monotonic', lambda: clock['at'])
    monkeypatch.setattr(time, 'sleep', lambda seconds: clock.update(at=clock['at']+seconds))
    monkeypatch.setattr(scheduler, 'is_background_task_enabled', lambda key: True)
    monkeypatch.setattr(scheduler, 'set_background_task_enabled', lambda key, value: disabled.append(value))
    context = SimpleNamespace(heartbeat=lambda **kw: None, raise_if_cancelled=lambda: None)
    assert h.run_skilldep_delivery_watch(context, {'continuous': True})['complete']
    assert starts == [0, 1800] and disabled == [False]


def test_continuous_watch_honors_schedule_disable(monkeypatch):
    from backend.core.jobs import local_handlers as h, scheduler
    calls = []
    monkeypatch.setattr(w, 'run_check', lambda: calls.append(True) or {'complete': False})
    monkeypatch.setattr(scheduler, 'is_background_task_enabled', lambda key: False)
    context = SimpleNamespace(heartbeat=lambda **kw: None, raise_if_cancelled=lambda: None)
    assert h.run_skilldep_delivery_watch(context, {'continuous': True})['disabled']
    assert calls == [True]
