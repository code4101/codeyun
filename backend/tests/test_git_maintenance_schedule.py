from types import SimpleNamespace

from backend.core.maintenance import git_maintenance_schedule as schedule


def test_only_new_faults_wake_lingnet_and_recovery_rearms(tmp_path, monkeypatch):
    pushes = [{
        'name': 'codeyun', 'status': 'failed', 'after': {'ahead': 134},
        'precheck_issues': [{'issue_type': 'private_blob_in_history', 'object': 'old'}],
    }]
    report = {'status': 'partial', 'needs_attention': True, 'pushes': pushes,
              'report_path': str(tmp_path / 'latest.json')}
    delivered = []
    monkeypatch.setattr(schedule, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(schedule, 'get_git_maintenance_status', lambda: report)
    monkeypatch.setattr(schedule, 'run_git_maintenance', lambda **kwargs: report)
    monkeypatch.setattr(schedule, '_wake_git_maintenance', delivered.append)

    assert schedule.run_scheduled_git_maintenance()['alert'] == 'unchanged'
    pushes[0]['after']['ahead'] += 1
    assert schedule.run_scheduled_git_maintenance()['alert'] == 'unchanged'
    report['pushes'] = [{'name': 'codeyun', 'status': 'failed', 'error': 'git push 超时'}]
    assert schedule.run_scheduled_git_maintenance()['alert'] == 'queued'
    report['pushes'] = pushes
    assert schedule.run_scheduled_git_maintenance()['alert'] == 'unchanged'
    pushes[0]['precheck_issues'][0]['object'] = 'new'
    assert schedule.run_scheduled_git_maintenance()['alert'] == 'queued'
    assert schedule.run_scheduled_git_maintenance()['alert'] == 'unchanged'

    report.update(status='completed', needs_attention=False, pushes=[{'name': 'codeyun', 'status': 'pushed'}])
    assert schedule.run_scheduled_git_maintenance()['alert'] == 'none'
    report.update(status='partial', needs_attention=True, pushes=pushes)
    assert schedule.run_scheduled_git_maintenance()['alert'] == 'queued'
    assert len(delivered) == 3
