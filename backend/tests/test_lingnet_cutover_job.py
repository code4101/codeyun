import json
from hashlib import sha256
import socket
from types import SimpleNamespace

import httpx
import pytest

from backend.core.runtime import lingnet_cutover_job as worker
from backend.core.runtime import lingnet_cutover_workers as retirement


@pytest.mark.parametrize(
    ('publish', 'failed_at', 'phase', 'actions', 'kept'),
    [
        (False, None, 'rehearsed', ['abort'], False),
        (True, 'gateway', 'failed', [], False),
        (True, 'gateway-changed', 'failed', [], False),
        (True, 'capacity', 'failed', [], False),
        (True, 'seed', 'failed', [], False),
        (True, 'idle', 'failed', [], False),
        (True, 'drain', 'failed', [], False),
        (True, 'busy-before-idle', 'published', ['promote', 'open'], True),
        (True, 'native-unavailable-once', 'published', ['promote', 'open'], True),
        (True, 'native-unavailable', 'failed', [], False),
        (True, 'native-denied', 'failed', [], False),
        (True, 'native-changed-after-unavailable', 'failed', [], False),
        (True, 'queue-drain', 'published', ['promote', 'open'], True),
        (True, 'queue-expiry', 'published', ['promote', 'open'], True),
        (True, 'queue-ack-lost', 'failed', [], False),
        (True, None, 'published', ['promote', 'open'], True),
        (True, 'entry-sample-missing', 'failed', [], False),
        (True, 'entry-different-history', 'failed', ['promote', 'abort'], False),
        (True, 'entry-unavailable-once', 'published', ['promote', 'open'], True),
        (True, 'entry-unavailable', 'failed', ['promote', 'abort'], False),
        (True, 'public-held-unavailable-once', 'published', ['promote', 'open'], True),
        (True, 'public-open-unavailable-once', 'published', ['promote', 'open'], True),
        (True, 'public-open-unavailable', 'published-unverified', ['promote', 'open'], True),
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
    native_polls = []
    gateway_polls = []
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
    def gateway():
        assert not holds
        gateway_polls.append(True)
        if failed_at == 'gateway' or (failed_at == 'gateway-changed' and len(gateway_polls) == 2):
            raise RuntimeError('old gateway')
        return True

    monkeypatch.setattr(cutover, 'require_cutover_gateway', gateway)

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
        if name == 'native':
            native_polls.append(bool(holds))
            if (failed_at == 'native-unavailable' and len(native_polls) >= 2 or
                failed_at in ('native-unavailable-once', 'native-denied', 'native-changed-after-unavailable')
                and len(native_polls) == 2):
                request = httpx.Request('GET', 'http://127.0.0.1:8793/api/lingnet2/api/runtime/migration-hold')
                response = httpx.Response(401 if failed_at == 'native-denied' else 503, request=request)
                response.raise_for_status()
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
        restarted = (name in holds and failed_at == 'restart' or name == 'native' and
                     failed_at == 'native-changed-after-unavailable' and len(native_polls) >= 3)
        return {'state': state, 'holdId': holds.get(name), 'writes': 0, 'work': {'chat': int(busy)},
                **({'dispatchPause': pause} if pause is not None else {}),
                'instance': 'f' * 32 if restarted else instance}

    def hold(name):
        assert failed_at not in ('gateway', 'gateway-changed', 'capacity', 'seed', 'idle')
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
        return SimpleNamespace(stdout=json.dumps({
            'legacyCopyId': instance,
            'verification': {'entrySamples': [] if failed_at == 'entry-sample-missing' else ['codex/original']},
        }))

    public_checks = {'held': 0, 'open': 0}
    history_checks = []

    def unavailable():
        request = httpx.Request('GET', 'https://code4101.com/api/lingnet2/api/overview')
        httpx.Response(503, request=request).raise_for_status()

    def public(revision, observed, state, web):
        assert revision == scope[:16] and observed['workspace'] == scope
        assert selection['state'] == ('serving' if state == 'held' else 'live')
        if failed_at == state:
            raise RuntimeError('public verification failed')
        public_checks[state] += 1
        if failed_at == f'public-{state}-unavailable' or (
            failed_at == f'public-{state}-unavailable-once' and public_checks[state] == 1
        ):
            unavailable()
        return True

    def verify_history(references, headers):
        assert selection['state'] == 'serving' and 'open' not in events
        assert references == ['codex/original']
        assert headers == {'Authorization': 'Bearer fixture-owner'}
        if failed_at == 'entry-different-history':
            raise RuntimeError('public history verification failed')
        history_checks.append(True)
        if failed_at == 'entry-unavailable' or failed_at == 'entry-unavailable-once' and len(history_checks) == 1:
            unavailable()
        return [{'session': 'codex/original', 'pages': 2, 'messages': 2}]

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
    monkeypatch.setattr(worker, '_verify_public_session_history', verify_history)
    worker._job_status(tmp_path, 'starting')
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    options = dict(publish=publish, reuse_from=None, idle_timeout=5, drain_timeout=5, work_timeout=10, mirror_port=port)
    if phase in ('failed', 'published-unverified'):
        with pytest.raises((TimeoutError, RuntimeError, ValueError, httpx.HTTPStatusError)):
            worker.run_cutover_job(tmp_path, **options)
    else:
        assert worker.run_cutover_job(tmp_path, **options)['phase'] == phase
    result = json.loads((tmp_path / 'status.json').read_bytes())
    assert result['phase'] == phase
    if phase == 'published':
        assert result['entrySessions'] == [{'session': 'codex/original', 'pages': 2, 'messages': 2}]
    if failed_at == 'entry-unavailable':
        assert len(history_checks) > 1 and result['lastPhase'] == 'checking-entry'
    if failed_at == 'entry-unavailable-once':
        assert len(history_checks) == 2
    if failed_at in ('public-held-unavailable-once', 'public-open-unavailable-once'):
        assert public_checks['held' if 'held' in failed_at else 'open'] == 2
    if failed_at == 'public-open-unavailable':
        assert public_checks['open'] > 1 and result['lastPhase'] == 'verifying'
    assert [event for event in events if event in ('promote', 'open', 'abort')] == actions
    assert bool(holds) is kept
    assert bool(selection) is kept
    assert result['cleanupErrors'] == []
    assert lease_store.status(dispatch_resource)['active'] is False
    if failed_at == 'native-unavailable':
        assert len(native_polls) > 2 and result['error'] == '原运行实例空闲等待超时'
    if failed_at == 'native-denied':
        assert len(native_polls) == 2 and '401' in result['error']
    if failed_at == 'native-changed-after-unavailable':
        assert len(native_polls) == 3 and '原运行实例或停派状态已变化' in result['error']
    if queue_mode and failed_at != 'queue-ack-lost':
        assert (False, True) in queue_polls
    if failed_at == 'queue-ack-lost':
        assert result['lastPhase'] == 'queue-drain'
    if failed_at in ('idle', 'drain'):
        assert result['lastPhase'] == ('waiting-idle' if failed_at == 'idle' else 'draining')
        assert result['sourceWork']['legacy'] == {'writes': 0, 'work': {'chat': 1}}
    before_mirror = ('gateway', 'gateway-changed', 'capacity', 'seed', 'idle', 'drain', 'capture', 'restart', 'queue-ack-lost',
                     'native-unavailable', 'native-denied', 'native-changed-after-unavailable')
    expected_stopped = [] if failed_at in before_mirror else ['mirror']
    if not kept and failed_at not in (*before_mirror, 'mirror', 'arm', 'entry-sample-missing'):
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


@pytest.mark.parametrize('protocol, mode, failure', [
    (None, 'primary', '尚未加载灵网候选路由'),
    ('1', 'enabled', '尚未使用灵网主入口模式'),
    ('1', 'primary', None),
])
def test_cutover_gateway_checks_running_host_capability(monkeypatch, protocol, mode, failure):
    def response(request):
        assert str(request.url) == 'http://127.0.0.1:8000/api/lingnet-host/release'
        return httpx.Response(200, json={'mode': mode}, headers={'X-LingNet-Takeover': protocol} if protocol else {})

    client = httpx.Client
    monkeypatch.setattr(worker.httpx, 'Client', lambda **kwargs: client(transport=httpx.MockTransport(response), **kwargs))
    if failure:
        with pytest.raises(RuntimeError, match=failure):
            worker.cutover.require_cutover_gateway()
    else:
        assert worker.cutover.require_cutover_gateway() is True


def test_observation_retries_host_restart_but_rejects_access_failure(monkeypatch):
    request = httpx.Request('GET', 'http://127.0.0.1/runtime')
    results = iter((503, 502, 200, 403))
    monkeypatch.setattr(worker, 'sleep', lambda _: None)
    def observe():
        return httpx.Response(next(results), request=request).raise_for_status().status_code

    assert worker._wait_until('观察运行状态', 1, observe) == 200
    with pytest.raises(httpx.HTTPStatusError, match='403'):
        worker._wait_until('观察运行状态', 1, observe)


@pytest.mark.parametrize('failure', [None, 'wrong-session', 'anonymous-history', 'different-history', 'anonymous-restarting'])
def test_public_old_session_link_compares_body_history_and_access(monkeypatch, failure):
    path = '/api/lingnet2/api/sessions/codex/original'

    def response(request):
        public = request.url.host == 'code4101.com'
        if request.headers.get('authorization') != 'Bearer fixture-owner':
            assert public
            if failure == 'anonymous-history' and request.url.path == path + '/history':
                return httpx.Response(200)
            if failure == 'anonymous-restarting' and request.url.path == path + '/history':
                return httpx.Response(503)
            return httpx.Response(401)
        if request.url.path == path:
            session_id = 'different' if public and failure == 'wrong-session' else 'original'
            return httpx.Response(200, json={'session': {'ai': 'codex', 'id': session_id},
                                           'messages': [{'text': '最近答复'}], 'nextBefore': 24})
        assert request.url.path == path + '/history' and request.url.params['before'] == '24'
        body = '另一条记录' if public and failure == 'different-history' else '原始记录'
        return httpx.Response(200, json={'messages': [{'text': body}], 'nextBefore': None})

    client = httpx.Client
    monkeypatch.setattr(worker.httpx, 'Client', lambda **kwargs: client(transport=httpx.MockTransport(response), **kwargs))
    headers = {'Authorization': 'Bearer fixture-owner'}
    if failure == 'anonymous-restarting':
        with pytest.raises(httpx.HTTPStatusError) as exc:
            worker._verify_public_session_history(['codex/original'], headers)
        assert exc.value.response.status_code == 503
    elif failure:
        with pytest.raises(RuntimeError, match='原会话地址|公网会话'):
            worker._verify_public_session_history(['codex/original'], headers)
    else:
        assert worker._verify_public_session_history(['codex/original'], headers) == [
            {'session': 'codex/original', 'pages': 2, 'messages': 2},
        ]


def test_settled_worker_proof_requires_persisted_reply_in_its_own_turn(monkeypatch):
    monkeypatch.setattr(retirement, 'time', lambda: 200.0)
    state = {'session_id': 'original', 'delivered': True, 'light': 'green', 'settled': True, 'done': False, 'started_at': 100_000}
    events = [{'type': 'items', 'items': [{'kind': 'text', 'text': '原回复'}]},
              {'type': 'result', 'is_error': False}, {'type': 'settled', 'ts': 135_000}]
    snapshot = {'state': state, 'events': events, 'pending': []}
    evidence = retirement._settled_reply(snapshot)
    assert evidence == ('original', '原回复', 100_000, 135_000)
    assert not retirement._settled_reply({**snapshot, 'pending': ['approval']})
    assert not retirement._settled_reply({**snapshot, 'state': {**state, 'settled': False}})

    for stamp, expected in ((30, False), (120, True), (190, False)):
        def response(request):
            assert str(request.url).startswith('http://127.0.0.1:8792/api/lingnet/admin/chat/codex/sessions/original/messages')
            return httpx.Response(200, json={'start': 0, 'items': [{'kind': 'text', 'text': '原回复', 'ts': stamp}]})

        with httpx.Client(transport=httpx.MockTransport(response)) as client:
            assert retirement._durable_reply(client, 'http://127.0.0.1:8792', 'owner', *evidence) is expected
