import json
from hashlib import sha256
import socket
from types import SimpleNamespace

import httpx
import pytest

from backend.core.runtime import lingnet_cutover_job as worker


@pytest.mark.parametrize(
    ('publish', 'failed_at', 'phase', 'actions', 'kept'),
    [
        (False, None, 'rehearsed', ['abort'], False),
        (True, 'capacity', 'failed', [], False),
        (True, 'seed', 'failed', [], False),
        (True, 'idle', 'failed', [], False),
        (True, 'drain', 'failed', [], False),
        (True, 'busy-before-idle', 'published', ['promote', 'open'], True),
        (True, 'queue-drain', 'published', ['promote', 'open'], True),
        (True, 'queue-expiry', 'published', ['promote', 'open'], True),
        (True, 'queue-ack-lost', 'failed', [], False),
        (True, None, 'published', ['promote', 'open'], True),
        (True, 'held', 'failed', ['promote', 'abort'], False),
        (True, 'open', 'published-unverified', ['promote', 'open'], True),
        (True, 'open-marker', 'published-unverified', ['promote', 'open'], True),
        (True, 'mirror', 'failed', [], False),
        (True, 'capture', 'failed', [], False),
        (True, 'arm', 'failed', [], False),
        (True, 'restart', 'failed', [], False),
    ],
)
def test_independent_job_owns_only_its_holds(tmp_path, monkeypatch, publish, failed_at, phase, actions, kept):
    cutover = worker.cutover
    holds = {}
    selection = {}
    events = []
    stopped = []
    candidate_id = 'c' * 32
    instance = 'a' * 32
    scope = 'b' * 64
    clock = [100.0]
    legacy_polls = []
    queue_polls = []
    queue_mode = failed_at in ('queue-drain', 'queue-expiry', 'queue-ack-lost')
    lease_store = worker.ResourceLeaseStore(tmp_path / 'runtime' / 'resource-leases', clock=lambda: clock[0])
    dispatch_resource = cutover.LEGACY_DISPATCH_RESOURCE
    monkeypatch.setattr(worker, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(worker, 'release_mode', lambda: 'primary')
    monkeypatch.setattr(worker, '_owner_token', lambda: 'fixture-owner')
    monkeypatch.setattr(worker, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(worker, 'sleep', lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    monkeypatch.setattr(worker, 'ResourceLeaseStore', lambda _: lease_store)
    monkeypatch.setattr(worker, 'LEASE_SECONDS', 2)
    monkeypatch.setattr(cutover, 'read_takeover_selection', lambda _: selection or None)
    monkeypatch.setattr(cutover, 'prepare_cutover_accounts', lambda _: events.append('accounts'))

    def estimate(destination, _seed):
        assert destination == tmp_path / 'capture'
        assert not holds
        if failed_at == 'seed':
            raise ValueError('invalid precopy index')
        return {'fits': failed_at != 'capacity'}

    def status(name, token=None):
        if name == 'candidate':
            return {'state': 'held', 'holdId': candidate_id, 'writes': 0, 'workspace': scope, 'instance': instance}
        assert token == ('fixture-owner' if name == 'native' else None)
        busy = False
        if name == 'legacy':
            legacy_polls.append(bool(holds))
            busy = (failed_at == 'idle' or (failed_at == 'drain' and name in holds)
                    or (failed_at == 'busy-before-idle' and len(legacy_polls) <= 3))
        pause = None
        if name == 'legacy' and queue_mode:
            lease = lease_store.status(dispatch_resource)
            pause = {'active': lease['active'] and failed_at != 'queue-ack-lost', 'generation': lease['generation']}
            queue_polls.append((bool(holds), pause['active']))
            busy = lease['active'] and failed_at == 'queue-expiry'
        state = ('draining' if busy else 'held') if name in holds else 'open'
        return {'state': state, 'holdId': holds.get(name), 'writes': 0, 'work': {'chat': int(busy)},
                **({'dispatchPause': pause} if pause is not None else {}),
                'instance': 'f' * 32 if name in holds and failed_at == 'restart' else instance}

    def hold(name):
        assert failed_at not in ('capacity', 'seed', 'idle')
        if failed_at == 'busy-before-idle':
            assert len(legacy_polls) >= 4 and not any(legacy_polls[:4])
        if failed_at in ('queue-drain', 'queue-expiry'):
            assert lease_store.status(dispatch_resource)['active'] is (failed_at == 'queue-drain')
        holds[name] = str(len(holds) + 1) * 32
        return holds[name]

    def release(name, owner):
        assert not selection and holds.pop(name) == owner

    def arm(_, *, timeout):
        assert events == ['accounts', 'capture', 'prepare']
        assert timeout == 10
        if failed_at == 'arm':
            raise TimeoutError('seal verification timed out')
        selection.update(candidateHoldId=candidate_id, workspace=scope, preparedSha256=scope, state='standby')
        return {'candidateHoldId': candidate_id}

    def change(action, owner):
        assert owner == candidate_id and len(holds) == 2
        events.append(action)
        if action == 'abort':
            selection.clear()
        else:
            selection['state'] = 'serving' if action == 'promote' else 'live'
            if action == 'open' and failed_at == 'open-marker':
                raise RuntimeError('cannot remove candidate marker after persisting the live selection')

    def command(argv, **kwargs):
        assert lease_store.status(dispatch_resource)['active'] is False
        action = argv[4]
        events.append(action)
        if failed_at == action:
            raise TimeoutError('capture timed out')
        assert kwargs['timeout'] == 10
        return SimpleNamespace(stdout=json.dumps({'legacyCopyId': instance}))

    def public(revision, observed, state, web):
        assert revision == scope[:16] and observed['workspace'] == scope
        assert selection['state'] == ('serving' if state == 'held' else 'live')
        if failed_at == state:
            raise RuntimeError('public verification failed')

    def mirror(request):
        assert request.headers['authorization'] == 'Bearer fixture-owner'
        assert request.url.path == '/api/lingnet/admin/migration-mirror'
        return httpx.Response(200, json={'dispatch': False, 'copy_id': 'other' if failed_at == 'mirror' else instance})

    client = httpx.Client
    monkeypatch.setattr(worker.httpx, 'Client', lambda **kwargs: client(transport=httpx.MockTransport(mirror), **kwargs))
    monkeypatch.setattr(cutover, 'hold_status', status)
    monkeypatch.setattr(cutover, 'estimate_cutover', estimate)
    monkeypatch.setattr(cutover, 'request_hold', hold)
    monkeypatch.setattr(cutover, 'release_hold', release)
    monkeypatch.setattr(cutover, 'arm_takeover', arm)
    monkeypatch.setattr(cutover, 'change_takeover', change)
    monkeypatch.setattr(cutover, 'cutover_mirror_command', lambda *_: (['mirror'], {}))
    monkeypatch.setattr(worker, 'run_quiet_tree_safe', command)
    monkeypatch.setattr(worker, 'popen_service', lambda args, **_: SimpleNamespace(args=args, poll=lambda: None))
    monkeypatch.setattr(worker, '_stop', lambda proc: stopped.append('mirror' if proc.args[0] == 'mirror' else 'candidate'))
    monkeypatch.setattr(worker, '_public_status', public)
    worker._job_status(tmp_path, 'starting')
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    options = dict(publish=publish, reuse_from=None, idle_timeout=5, drain_timeout=5, work_timeout=10, mirror_port=port)
    if phase in ('failed', 'published-unverified'):
        with pytest.raises((TimeoutError, RuntimeError, ValueError)):
            worker.run_cutover_job(tmp_path, **options)
    else:
        assert worker.run_cutover_job(tmp_path, **options)['phase'] == phase
    result = json.loads((tmp_path / 'status.json').read_bytes())
    assert result['phase'] == phase
    assert [event for event in events if event in ('promote', 'open', 'abort')] == actions
    assert bool(holds) is kept
    assert bool(selection) is kept
    assert result['cleanupErrors'] == []
    assert lease_store.status(dispatch_resource)['active'] is False
    if queue_mode and failed_at != 'queue-ack-lost':
        assert (False, True) in queue_polls
    if failed_at == 'queue-ack-lost':
        assert result['lastPhase'] == 'queue-drain'
    if failed_at in ('idle', 'drain'):
        assert result['lastPhase'] == ('waiting-idle' if failed_at == 'idle' else 'draining')
        assert result['sourceWork']['legacy'] == {'writes': 0, 'work': {'chat': 1}}
    before_mirror = ('capacity', 'seed', 'idle', 'drain', 'capture', 'restart', 'queue-ack-lost')
    expected_stopped = [] if failed_at in before_mirror else ['mirror']
    if not kept and failed_at not in (*before_mirror, 'mirror', 'arm'):
        expected_stopped.append('candidate')
    assert stopped == expected_stopped


def test_public_probe_validates_revision_identity_and_catalog(monkeypatch):
    expected = {'workspace': 'workspace', 'instance': 'instance'}
    requests = []
    script = b'export {};'

    def response(request):
        requests.append(request)
        assert str(request.url).startswith('https://code4101.com/')
        if request.url.path == '/api/lingnet-host/release':
            return httpx.Response(200, json={'mode': 'primary', 'revision': 'approved'})
        if request.url.path == '/api/lingnet2/assets/fixture.js':
            return httpx.Response(200, content=script)
        if request.headers.get('authorization') != 'Bearer fixture-owner':
            return httpx.Response(401)
        if request.url.path.endswith('/migration-hold'):
            return httpx.Response(200, json={**expected, 'state': 'held'})
        return httpx.Response(200, json={'mode': 'native', 'legacyHostedTakeover': True, 'sessions': []})

    client = httpx.Client
    monkeypatch.setattr(worker.httpx, 'Client', lambda **kwargs: client(transport=httpx.MockTransport(response), **kwargs))
    monkeypatch.setattr(worker, '_owner_token', lambda: 'fixture-owner')
    worker._public_status('approved', expected, 'held')
    assert len(requests) == 6
    worker._public_status('approved', expected, 'held', {'assets/fixture.js': sha256(script).hexdigest()})
    with pytest.raises(RuntimeError, match='公网前端资源与验封候选不一致'):
        worker._public_status('approved', expected, 'held', {'assets/fixture.js': sha256(b'older').hexdigest()})
    with pytest.raises(RuntimeError, match='未指向已验封'):
        worker._public_status('different', expected, 'held')
