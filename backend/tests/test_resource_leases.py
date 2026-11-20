"""Lease boundaries and real cross-process crash/competition contracts."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.core.runtime.resource_leases import (
    ResourceLeaseStore, ResourceLease, LeaseError, hold_resource, require_held,
)


@pytest.fixture
def clocked(tmp_path):
    now = [1000.0]
    return ResourceLeaseStore(tmp_path, clock=lambda: now[0]), now


def test_default_expiry_and_resource_independence(clocked):
    store, now = clocked
    grant = store.acquire('gui:desktop:local', 'task-a')
    assert grant['expires_at'] == 1300
    assert 'token' not in store.status('gui:desktop:local')
    with pytest.raises(LeaseError, match='resource_busy'):
        store.acquire('gui:desktop:local', 'task-a')
    assert store.acquire('gui:desktop:other', 'task-b')['active']
    now[0] = 1300
    assert not store.status('gui:desktop:local')['active']
    replacement = store.acquire('gui:desktop:local', 'task-b')
    assert replacement['generation'] == 2
    assert replacement['token'] != grant['token']


def test_renewal_only_last_minute_and_resets_to_five_minutes(clocked):
    store, now = clocked
    grant = store.acquire('desktop', 'task')
    now[0] = 1239.999
    with pytest.raises(LeaseError, match='renewal_too_early'):
        store.renew('desktop', grant['token'])
    now[0] = 1240
    assert store.renew('desktop', grant['token'])['expires_at'] == 1540
    with pytest.raises(LeaseError, match='renewal_too_early'):
        store.renew('desktop', grant['token'])
    now[0] = 1539.999
    assert store.renew('desktop', grant['token'])['expires_at'] == pytest.approx(1839.999)


def test_progress_respects_renewal_window_and_short_grant_duration(clocked):
    store, now = clocked
    with pytest.raises(ValueError, match='ttl_seconds'):
        store.acquire('desktop', 'task', ttl_seconds=301)
    grant = store.acquire('desktop', 'task', ttl_seconds=90)
    lease = ResourceLease(store, 'desktop', grant['token'])
    now[0] = 1029
    assert lease.progress()['expires_at'] == 1090
    now[0] = 1030
    assert lease.progress()['expires_at'] == 1120
    now[0] = 1120
    with pytest.raises(LeaseError, match='lease_expired'):
        lease.progress()


def test_expired_and_foreign_holders_cannot_renew_or_clear_successor(clocked):
    store, now = clocked
    grant = store.acquire('desktop', 'task')
    with pytest.raises(LeaseError, match='not_owner'):
        store.renew('desktop', 'foreign')
    now[0] = 1300
    with pytest.raises(LeaseError, match='lease_expired'):
        store.renew('desktop', grant['token'])
    assert ResourceLease(store, 'desktop', grant['token']).lost()
    successor = store.acquire('desktop', 'task')
    assert not store.release('desktop', grant['token'])
    with pytest.raises(LeaseError, match='not_owner'):
        store.check('desktop', grant['token'])
    assert store.check('desktop', successor['token'])['active']


def test_context_releases_on_failure_and_stale_cleanup_is_safe(clocked):
    store, now = clocked
    with pytest.raises(RuntimeError, match='task failed'):
        with hold_resource('desktop', 'task', store=store):
            raise RuntimeError('task failed')
    assert not store.status('desktop')['active']
    with hold_resource('desktop', 'task', store=store) as lease:
        now[0] += 300
        replacement = store.acquire('desktop', 'next-task')
        assert lease.lost()
    assert store.check('desktop', replacement['token'])['active']


def test_stale_context_cannot_use_successor_implicit_ownership(clocked):
    store, now = clocked
    acquired = threading.Event()
    resume = threading.Event()

    def old_owner():
        with hold_resource('desktop', 'old', store=store):
            assert require_held('desktop')
            acquired.set()
            assert resume.wait(timeout=10)
            with pytest.raises(LeaseError, match='not_owner'):
                require_held('desktop')

    with ThreadPoolExecutor(max_workers=1) as pool:
        old = pool.submit(old_owner)
        assert acquired.wait(timeout=10)
        now[0] = 1300
        with hold_resource('desktop', 'new', store=store) as successor:
            resume.set()
            old.result(timeout=10)
            assert require_held('desktop') == successor


def test_wait_can_be_cancelled_and_read_does_not_persist(tmp_path):
    store = ResourceLeaseStore(tmp_path)
    assert not store.status('desktop')['active']
    assert list(tmp_path.glob('*.json')) == []
    stop = threading.Event()
    stop.set()
    with pytest.raises(InterruptedError):
        with hold_resource('desktop', 'task', store=store, stop_event=stop):
            pytest.fail('Cancelled task acquired resource')


CHILD = '''
import json,os,sys
from pathlib import Path
from backend.core.runtime.resource_leases import ResourceLeaseStore,LeaseError
store=ResourceLeaseStore(Path(sys.argv[1]),clock=lambda:1000)
try:
    grant=store.acquire('desktop',sys.argv[2])
    print(json.dumps(grant),flush=True)
except LeaseError as exc:
    print(json.dumps({'error':exc.code}),flush=True)
os._exit(9)
'''


def _child(code, *args):
    return subprocess.Popen(
        [sys.executable, '-c', code, *map(str, args)],
        cwd=Path(__file__).resolve().parents[2],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )


def test_concurrent_processes_have_one_winner_and_crash_expires(tmp_path):
    children = [_child(CHILD, tmp_path, f'task-{i}') for i in range(4)]
    results = []
    try:
        for child in children:
            out, err = child.communicate(timeout=20)
            assert child.returncode == 9, err
            results.append(json.loads(out))
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.wait()
    assert sum('token' in result for result in results) == 1
    assert sum(result.get('error') == 'resource_busy' for result in results) == 3
    store = ResourceLeaseStore(tmp_path, clock=lambda: 1300)
    # No finally/release ran in any child; expiry alone admits the next task.
    grant = store.acquire('desktop', 'after-crash')
    assert grant['generation'] == 2


STALLED_CHILD = '''
import json
import os
import sys
from pathlib import Path
from backend.core.runtime.resource_leases import LeaseError, ResourceLease, ResourceLeaseStore

root = Path(sys.argv[1])
now = 1000
store = ResourceLeaseStore(root, clock=lambda: now)
grant = store.acquire('job', 'old', ttl_seconds=60)
lease = ResourceLease(store, 'job', grant['token'])
if sys.argv[2] == 'crash':
    with lease.fence():
        os._exit(9)
if sys.argv[2] == 'commit':
    now = 1059
    with lease.fence():
        print('committing', flush=True)
        if sys.stdin.readline().strip() != 'finish':
            raise RuntimeError('missing commit instruction')
        (root / 'commits.txt').write_text('old\\n', encoding='utf-8')
    sys.exit(0)

print('ready', flush=True)
for command in sys.stdin:
    now = int(command)
    try:
        with lease.fence():
            with (root / 'commits.txt').open('a') as output:
                output.write('old\\n')
    except LeaseError as exc:
        print(exc.code, flush=True)
    else:
        print('committed', flush=True)
print(json.dumps({'released': store.release('job', lease.token)}), flush=True)
'''


def test_live_stalled_process_cannot_commit_after_expiry_or_takeover(tmp_path):
    with _child(STALLED_CHILD, tmp_path, 'stall') as old:
        try:
            assert old.stdout.readline().strip() == 'ready'
            store = ResourceLeaseStore(tmp_path, clock=lambda: 1059)
            with pytest.raises(LeaseError, match='resource_busy'):
                store.acquire('job', 'new')

            old.stdin.write('1060\n')
            old.stdin.flush()
            assert old.stdout.readline().strip() == 'lease_expired'

            store = ResourceLeaseStore(tmp_path, clock=lambda: 1060)
            successor = store.acquire('job', 'new')
            assert successor['generation'] == 2
            assert old.poll() is None
            with store.fence('job', successor['token']):
                (tmp_path / 'commits.txt').write_text('new\n', encoding='utf-8')

            # Even a stale clock cannot revive the replaced token.
            out, err = old.communicate('1059\n', timeout=10)
            assert old.returncode == 0, err
            assert out.splitlines() == ['not_owner', '{"released": false}']
            assert (tmp_path / 'commits.txt').read_text(encoding='utf-8') == 'new\n'
            assert store.check('job', successor['token'])['active']
        finally:
            if old.poll() is None:
                old.kill()


def test_crash_inside_fence_releases_mutex_without_clearing_lease(tmp_path):
    with _child(STALLED_CHILD, tmp_path, 'crash') as child:
        try:
            _, err = child.communicate(timeout=10)
            assert child.returncode == 9, err
        finally:
            if child.poll() is None:
                child.kill()
    store = ResourceLeaseStore(tmp_path, clock=lambda: 1059)
    with pytest.raises(LeaseError, match='resource_busy'):
        store.acquire('job', 'new')
    store = ResourceLeaseStore(tmp_path, clock=lambda: 1060)
    successor = store.acquire('job', 'new')
    with store.fence('job', successor['token']):
        assert successor['generation'] == 2


def test_takeover_waits_for_commit_admitted_before_expiry(tmp_path):
    with _child(STALLED_CHILD, tmp_path, 'commit') as old, ThreadPoolExecutor(max_workers=1) as pool:
        try:
            assert old.stdout.readline().strip() == 'committing'
            store = ResourceLeaseStore(tmp_path, clock=lambda: 1060)
            acquiring = threading.Event()

            def take_over():
                acquiring.set()
                successor = store.acquire('job', 'new')
                with store.fence('job', successor['token']):
                    return (tmp_path / 'commits.txt').read_text(encoding='utf-8')

            contender = pool.submit(take_over)
            assert acquiring.wait(timeout=10)
            with pytest.raises(TimeoutError):
                contender.result(timeout=0.2)
            _, err = old.communicate('finish\n', timeout=10)
            assert old.returncode == 0, err
            assert contender.result(timeout=10) == 'old\n'
        finally:
            if old.poll() is None:
                old.kill()


def test_api_uses_same_authority_and_rejects_invalid_renewal(clocked, monkeypatch):
    from backend.api.routes.runtime import resource_leases as api
    store, now = clocked
    monkeypatch.setattr(api, 'ResourceLeaseStore', lambda: store)
    app = FastAPI()
    app.include_router(api.router, prefix='/api/resource-leases')
    app.dependency_overrides[api.get_current_active_superuser] = lambda: True
    client = TestClient(app)
    path = '/api/resource-leases'
    grant = client.post(path + '/acquire', json={'resource': 'desktop', 'owner': 'task'}).json()
    credentials = {'resource': 'desktop', 'token': grant['token']}
    assert 'token' not in client.get(path + '/status', params={'resource': 'desktop'}).json()
    assert client.post(path + '/renew', json=credentials).status_code == 409
    now[0] = 1240
    assert client.post(path + '/renew', json=credentials).json()['expires_at'] == 1540
    assert client.post(path + '/check', json=credentials).status_code == 200
    assert client.post(path + '/release', json=credentials).json() == {'released': True}
    assert client.post(path + '/check', json=credentials).status_code == 409
