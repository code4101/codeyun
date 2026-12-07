from types import SimpleNamespace

import httpx
import pytest

from backend.core.maintenance import git_maintenance_schedule as schedule
from backend.core.access import auth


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


def test_git_events_follow_the_native_lingnet_rule(tmp_path, monkeypatch):
    post_status = [200]
    rules = [[{'name': 'git-maintenance', 'ai': 'codex', 'session_id': 'existing-thread',
               'enabled': True, 'schedule': {'kind': 'event'}}]]
    requests = []

    def respond(request):
        requests.append((request.url.port, request.url.path, request.method))
        assert request.headers['Authorization'] == 'Bearer isolated-owner'
        if request.method == 'GET':
            return httpx.Response(200, json=rules[0])
        return httpx.Response(post_status[0], json={'state': 'queued'})

    client = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda **kwargs: client(**kwargs, transport=httpx.MockTransport(respond)))
    monkeypatch.setattr(schedule, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(auth, 'create_local_owner_session', lambda **_: {'access_token': 'isolated-owner'})
    schedule._wake_git_maintenance('测试事件')
    assert requests == [(8793, '/lingnet/api/session-triggers', 'GET'),
        (8793, '/lingnet/api/sessions/codex/existing-thread/triggers/git-maintenance/wake', 'POST')]

    requests.clear()
    post_status[0] = 503
    with pytest.raises(httpx.HTTPStatusError):
        schedule._wake_git_maintenance('派发失败保持待处理')
    assert requests == [(8793, '/lingnet/api/session-triggers', 'GET'),
        (8793, '/lingnet/api/sessions/codex/existing-thread/triggers/git-maintenance/wake', 'POST')]

    requests.clear()
    post_status[0] = 200
    rules[0] = []
    with pytest.raises(RuntimeError, match='事件规则'):
        schedule._wake_git_maintenance('没有规则')
    assert requests == [(8793, '/lingnet/api/session-triggers', 'GET')]
