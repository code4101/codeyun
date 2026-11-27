import json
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
    monkeypatch.setattr(worker, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(worker, 'release_mode', lambda: 'primary')
    monkeypatch.setattr(worker, '_owner_token', lambda: 'fixture-owner')
    monkeypatch.setattr(cutover, 'read_takeover_selection', lambda _: selection or None)
    monkeypatch.setattr(cutover, 'prepare_cutover_accounts', lambda _: events.append('accounts'))

    def estimate(destination, _seed):
        assert destination == tmp_path / 'capture'
        assert not holds
        if failed_at == 'seed':
            raise ValueError('invalid precopy index')
        return {'fits': failed_at != 'capacity'}

    def status(name):
        if name == 'candidate':
            return {'state': 'held', 'holdId': candidate_id, 'writes': 0, 'workspace': scope, 'instance': instance}
        return {'state': 'held' if name in holds else 'open', 'holdId': holds.get(name),
                'instance': 'f' * 32 if name in holds and failed_at == 'restart' else instance}

    def hold(name):
        assert failed_at not in ('capacity', 'seed')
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
        action = argv[4]
        events.append(action)
        if failed_at == action:
            raise TimeoutError('capture timed out')
        assert kwargs['timeout'] == 10
        return SimpleNamespace(stdout=json.dumps({'legacyCopyId': instance}))

    def public(revision, observed, state):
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
    options = dict(publish=publish, reuse_from=None, drain_timeout=5, work_timeout=10, mirror_port=port)
    if failed_at:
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
    before_mirror = ('capacity', 'seed', 'capture', 'restart')
    expected_stopped = [] if failed_at in before_mirror else ['mirror']
    if not kept and failed_at not in (*before_mirror, 'mirror', 'arm'):
        expected_stopped.append('candidate')
    assert stopped == expected_stopped


def test_public_probe_validates_revision_identity_and_catalog(monkeypatch):
    expected = {'workspace': 'workspace', 'instance': 'instance'}
    requests = []

    def response(request):
        requests.append(request)
        assert str(request.url).startswith('https://code4101.com/')
        if request.url.path == '/api/lingnet-host/release':
            return httpx.Response(200, json={'mode': 'primary', 'revision': 'approved'})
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
    with pytest.raises(RuntimeError, match='未指向已验封'):
        worker._public_status('different', expected, 'held')
