from __future__ import annotations

import json
from contextlib import nullcontext
from types import SimpleNamespace

from filelock import FileLock
import pytest

from backend.core.maintenance import git_maintenance as maintenance


def fake_git(monkeypatch, *, ahead=12, behind=0, push_url=None, push_error=None):
    calls, pushed = [], [False]
    def run(cwd, *args, **kwargs):
        calls.append(args)
        if args[0] == 'symbolic-ref':
            return 'main'
        if args[:2] == ('rev-parse', '--symbolic-full-name'):
            return 'refs/remotes/origin/main'
        if args[:2] == ('config', '--get'):
            return 'origin' if args[2].endswith('.remote') else 'refs/heads/main'
        if args[:2] == ('remote', 'get-url'):
            return (push_url if '--push' in args and push_url else 'https://github.com/owner/repo.git')
        if args[0] == 'fetch':
            return ''
        if args[:2] == ('rev-list', '--left-right'):
            return '0 0' if pushed[0] else f'{behind} {ahead}'
        if args == ('rev-parse', 'HEAD'):
            return 'a' * 40
        if args[0] == 'push':
            if push_error:
                raise RuntimeError(push_error)
            pushed[0] = True
            return 'pushed'
        if args[0] == 'ls-remote':
            return 'a' * 40 + '\trefs/heads/main'
        if args[:2] == ('rev-list', '--objects'):
            return 'b' * 40 + ' src/private.py'
        raise AssertionError(args)
    monkeypatch.setattr(maintenance, '_git', run)
    return calls


@pytest.mark.parametrize('ahead,behind', [(9,0), (12,1)])
def test_threshold_and_divergence_never_push(monkeypatch, ahead, behind):
    calls = fake_git(monkeypatch, ahead=ahead, behind=behind)
    result = maintenance.push_git_repository_if_eligible('repo')
    assert result['status'] == ('blocked' if behind else 'skipped')
    assert not any(args[0] == 'push' for args in calls)


@pytest.mark.parametrize('url', ['https://github.com/other/repo.git', 'https://example.com/owner/repo.git'])
def test_target_mismatch_stops_before_fetch(monkeypatch, url):
    calls = fake_git(monkeypatch, push_url=url)
    result = maintenance.push_git_repository_if_eligible('repo')
    assert result['status'] == 'failed'
    assert not any(args[0] in {'fetch', 'push'} for args in calls)


def test_push_uses_only_explicit_upstream_and_verifies_head(monkeypatch):
    calls = fake_git(monkeypatch)
    result = maintenance.push_git_repository_if_eligible('repo')
    assert result['status'] == 'pushed'
    assert result['remote_head'] == result['pushed_head']
    assert result['after'] == {'ahead':0, 'behind':0}
    assert [args for args in calls if args[0]=='push'] == [
        ('push','--porcelain','origin','HEAD:refs/heads/main')]
    assert not any(args[0] in {'add','commit','reset','checkout','clean','merge','rebase'} for args in calls)


def test_hook_failure_preserves_error_and_resolves_blob_path(monkeypatch):
    error = 'private filename in history\nprivate blob bbbbbbbbbbbb'
    calls = fake_git(monkeypatch, push_error=error)
    result = maintenance.push_git_repository_if_eligible('repo')
    assert result['status'] == 'failed' and result['error'] == error
    assert result['precheck_issues'][1]['path'] == 'src/private.py'
    assert result['precheck_issues'][1]['issue_type'] == 'private_blob_in_history'
    assert result['after']['ahead'] == 12
    assert len([args for args in calls if args[0]=='push']) == 1


def configure_round(monkeypatch, tmp_path, *, active=False, provider='ollama', worker_error=False):
    monkeypatch.setattr(maintenance, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    session = SimpleNamespace(get=lambda model, key: SimpleNamespace(id=key))
    monkeypatch.setattr(maintenance, 'Session', lambda engine: nullcontext(session))
    monkeypatch.setattr(maintenance, 'get_auto_git_commit_status', lambda session: {
        'active_run':{'id':'active'} if active else None})
    candidates = [SimpleNamespace(name='repo',cwd=str(tmp_path/'repo'),user_id=1)] * 2
    monkeypatch.setattr(maintenance, 'select_auto_git_commit_candidates', lambda session: candidates)
    monkeypatch.setattr(maintenance, 'resolve_ai_git_commit_runtime_config', lambda **kwargs: (provider,None,None,'local',()))
    monkeypatch.setattr(maintenance, 'create_auto_git_commit_run', lambda *args,**kwargs: SimpleNamespace(id='run'))
    def worker(*args, **kwargs):
        if worker_error:
            raise RuntimeError('original worker error')
    monkeypatch.setattr(maintenance, 'run_auto_git_commit_worker', worker)
    monkeypatch.setattr(maintenance, 'serialize_auto_git_commit_run', lambda run: {'id':'run','status':'failed' if worker_error else 'skipped'})
    pushes = []
    monkeypatch.setattr(maintenance, 'push_git_repository_if_eligible', lambda cwd:
        pushes.append(cwd) or {'cwd':cwd,'status':'skipped'})
    return pushes


@pytest.mark.parametrize('worker_error,provider', [(True,'ollama'), (False,'paid')])
def test_commit_failure_still_checks_deduplicated_pushes(monkeypatch, tmp_path, worker_error, provider):
    pushes = configure_round(monkeypatch,tmp_path,worker_error=worker_error,provider=provider)
    result = maintenance.run_git_maintenance()
    assert len(pushes) == 1
    assert result['status']=='partial' and result['needs_attention']
    assert 'original worker error' in result['commit_error'] if worker_error else '本地模型' in result['commit_error']
    assert json.loads((tmp_path/'git-maintenance/latest.json').read_text(encoding='utf-8')) == result


def test_active_run_exits_and_persists_actual_skip(monkeypatch,tmp_path):
    pushes = configure_round(monkeypatch,tmp_path,active=True)
    result = maintenance.run_git_maintenance()
    assert result['status']=='skipped' and not pushes
    assert maintenance.get_git_maintenance_status()['status']=='skipped'


def test_round_lock_excludes_second_process_entry(monkeypatch,tmp_path):
    pushes = configure_round(monkeypatch,tmp_path)
    directory = tmp_path/'git-maintenance'
    directory.mkdir()
    with FileLock(str(directory/'round.lock')):
        result = maintenance.run_git_maintenance()
    assert result['status']=='skipped' and not pushes
