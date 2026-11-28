from types import SimpleNamespace

import httpx
import pytest

from backend.core.maintenance import git_maintenance_schedule as schedule
from backend.core.access import auth
from backend.core.runtime import lingnet2_service, lingnet_cutover, lingnet_service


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


def test_git_events_follow_the_runtime_that_owns_the_rule(tmp_path, monkeypatch):
    mode = ['primary']
    selection = [None]
    rule_ports = {8792, 8793, 8795}
    post_status = [200]
    requests = []

    def respond(request):
        requests.append((request.url.port, request.url.path, request.method))
        assert request.headers['Authorization'] == 'Bearer isolated-owner'
        if request.method == 'GET':
            if request.url.port not in rule_ports:
                return httpx.Response(200, json=[])
            return httpx.Response(200, json=[{'name': 'git-maintenance', 'ai': 'codex', 'session_id': 'existing-thread',
                'enabled': True, 'schedule': {'kind': 'event'}}])
        return httpx.Response(post_status[0], json={'state': 'queued'})

    client = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda **kwargs: client(**kwargs, transport=httpx.MockTransport(respond)))
    monkeypatch.setattr(schedule, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(auth, 'create_local_owner_session', lambda **_: {'access_token': 'isolated-owner'})
    monkeypatch.setattr(lingnet_service, 'runtime_health', lambda *, require_identity: require_identity)
    monkeypatch.setattr(lingnet2_service, 'release_mode', lambda: mode[0])
    monkeypatch.setattr(lingnet_cutover, 'read_takeover_selection', lambda _: selection[0])
    schedule._wake_git_maintenance('测试事件')
    assert requests == [(8793, '/api/lingnet2/api/session-triggers', 'GET'),
        (8793, '/api/lingnet2/api/sessions/codex/existing-thread/triggers/git-maintenance/wake', 'POST')]
    requests.clear()
    mode[0] = 'enabled'
    schedule._wake_git_maintenance('测试事件')
    assert requests == [(8792, '/api/lingnet/admin/session-triggers', 'GET'),
        (8792, '/api/lingnet/admin/chat/codex/sessions/existing-thread/triggers/git-maintenance/wake', 'POST')]

    requests.clear()
    rule_ports.remove(8793)
    mode[0] = 'primary'
    schedule._wake_git_maintenance('预演期间仍通知旧会话')
    assert requests == [(8793, '/api/lingnet2/api/session-triggers', 'GET'), (8792, '/api/lingnet/admin/session-triggers', 'GET'),
        (8792, '/api/lingnet/admin/chat/codex/sessions/existing-thread/triggers/git-maintenance/wake', 'POST')]

    requests.clear()
    for state in ('standby', 'serving'):
        selection[0] = {'state': state, 'preparedSha256': 'candidate'}
        with pytest.raises(RuntimeError, match='灵网正在切换'):
            schedule._wake_git_maintenance('待派发事件')
    assert requests == []

    selection[0] = {'state': 'live', 'preparedSha256': 'candidate'}
    schedule._wake_git_maintenance('接管后继续通知原会话')
    assert requests == [(8795, '/api/lingnet2/api/session-triggers', 'GET'),
        (8795, '/api/lingnet2/api/sessions/codex/existing-thread/triggers/git-maintenance/wake', 'POST')]
    requests.clear()
    post_status[0] = 503
    with pytest.raises(httpx.HTTPStatusError):
        schedule._wake_git_maintenance('派发失败保持待处理')
    assert requests == [(8795, '/api/lingnet2/api/session-triggers', 'GET'),
        (8795, '/api/lingnet2/api/sessions/codex/existing-thread/triggers/git-maintenance/wake', 'POST')]
    requests.clear()
    selections = iter((selection[0], {'state': 'live', 'preparedSha256': 'other'}))
    monkeypatch.setattr(lingnet_cutover, 'read_takeover_selection', lambda _: next(selections))
    with pytest.raises(RuntimeError, match='灵网正在切换'):
        schedule._wake_git_maintenance('工作区变化时保持待派发')
    assert requests == [(8795, '/api/lingnet2/api/session-triggers', 'GET')]

    requests.clear()
    rule_ports.add(8793)
    monkeypatch.setattr(lingnet_cutover, 'read_takeover_selection', lambda _: None)
    changes = iter(('primary', 'enabled'))
    monkeypatch.setattr(lingnet2_service, 'release_mode', lambda: next(changes))
    with pytest.raises(RuntimeError, match='灵网正在切换'):
        schedule._wake_git_maintenance('待派发事件')
    assert requests == [(8793, '/api/lingnet2/api/session-triggers', 'GET')]
