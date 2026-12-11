import json

import httpx

from scripts.runtime import lingnet_queue_health as health
from scripts.runtime.lingnet_queue_health import compare, summarize


def detail(queue, **updates):
    return {'queue': queue, 'messages': [], **updates}


def test_head_and_successor_settle_across_history_pages():
    observed = ({'state': 'running', 'item': 'original', 'reply': 'answer',
                 'next_item': 'following', 'history_floor': 10},)
    current = detail([], nextBefore=110, messages=[{'id': 'later', 'role': 'user'}])
    pages = {
        110: {'nextBefore': 60, 'messages': [{'id': 'next-answer', 'role': 'assistant'}]},
        60: {'nextBefore': 10, 'messages': [{'id': 'original', 'role': 'user'},
                                             {'id': 'answer', 'role': 'assistant'},
                                             {'id': 'following', 'role': 'user'}]},
    }
    calls = []
    def handle(request):
        assert request.url.path == '/sessions/codex/s/history'
        cursor = int(request.url.params['before'])
        calls.append(cursor)
        return httpx.Response(200, json=pages[cursor])

    with httpx.Client(base_url='http://test', transport=httpx.MockTransport(handle)) as client:
        busy = {**current, 'turn': {'id': 'original'}}
        assert health.receipt_history(client, '/sessions/codex/s', busy, observed) is busy
        history = health.receipt_history(client, '/sessions/codex/s', current, observed)
        assert calls == [110, 60]
        assert health.delivery_receipts(history, observed) == {'original': 'saved'}
        assert health.following_receipts(history, observed) == {'following': 'saved'}


def test_due_session_is_detected_even_with_another_session_working():
    pending = summarize(detail([{'id': 'a', 'state': 'pending'}]), 1000, False)
    future = summarize(detail([{'id': 'b', 'state': 'pending', 'notBefore': 2000}]), 1000, False)
    paused = summarize(detail([{'id': 'c', 'state': 'uncertain'}], queuePaused=True), 1000, False)
    archive = summarize(detail([{'id': 'd', 'state': 'pending'}]), 1000, True)
    active = summarize(detail([], turn={'id': 'e', 'text': 'hello'}), 1000, False)
    immediate = summarize(detail([{'id': 'later', 'state': 'pending', 'notBefore': 2000},
                                  {'id': 'now', 'state': 'pending'}]), 1000, False)
    assert (future['state'], paused['state'], archive['state'], immediate['item']) == (
        'scheduled', 'paused', 'readonly_archive', 'now')
    snapshot = dict(ready=pending, future=future, paused=paused, archive=archive, active=active)
    assert compare(snapshot, snapshot, {}, 1000)['findings'] == {'ready': 'unclaimed'}


def test_failed_login_and_delayed_quota_retain_the_native_reason():
    queue = [{'id': 'later', 'state': 'pending', 'notBefore': 5000},
             {'id': 'original', 'state': 'failed', 'modelBlocked': 'login'}]
    failed = summarize(detail(queue), 1000, False)
    assert (failed['item'], failed['state'], failed['model_blocked']) == ('original', 'failed', 'login')
    assert compare({'s': failed}, {'s': failed}, {}, 1000)['findings'] == {'s': 'failed'}
    waiting = summarize(detail([{'id': 'q', 'state': 'pending', 'modelBlocked': 'quota', 'retryAt': 2000}]), 1000, False)
    assert (waiting['state'], waiting['model_blocked']) == ('retry_wait', 'quota')
    assert not compare({'s': waiting}, {'s': waiting}, {}, 1000)['findings']


def test_retry_deadline_is_respected_and_repeated_failure_is_detected():
    waiting = {'item': 'a', 'state': 'retry_wait', 'retry_at': 2000}
    assert not compare({'s': waiting}, {'s': waiting}, {}, 1000)['findings']
    later = {**waiting, 'retry_at': 7000}
    result = compare({'s': later}, {'s': later}, {'sessions': {'s': waiting}}, 4000)
    assert result['findings'] == {'s': 'repeated_retry'}


def test_imminent_retry_is_observed_after_its_deadline_in_the_same_probe(tmp_path, monkeypatch):
    from backend.core.access import auth

    clock = [1000.]
    session = {'ai': 'claude-code', 'id': 'cc', 'folder': 'f', 'archived': False, 'queueCount': 2}

    def sleep(delay):
        clock[0] += delay

    def handle(request):
        if request.url.path.endswith('/overview'):
            return httpx.Response(200, json={'mode': 'native', 'folders': [], 'sessions': [session]})
        deadline = 1_030_000 if clock[0] < 1030 else 1_090_000
        return httpx.Response(200, json=detail([{'id': 'original', 'state': 'pending', 'retryAt': deadline},
                                                {'id': 'next', 'state': 'pending'}], session=session))

    client = httpx.Client(base_url='http://test/api/', transport=httpx.MockTransport(handle))
    monkeypatch.setattr(health.httpx, 'Client', lambda **_: client)
    monkeypatch.setattr(auth, 'create_local_owner_session', lambda **_: {'access_token': 'test'})
    monkeypatch.setattr(health.time, 'time', lambda: clock[0])
    monkeypatch.setattr(health.time, 'sleep', sleep)
    report = health.check_queues('http://test', tmp_path / 'site-health.jsonl')
    assert report['findings'] == {'claude-code/cc': 'repeated_retry'}


def test_only_meaningful_progress_clears_a_silent_turn_and_input_is_exempt():
    turn = {'id': 'a', 'text': '', 'trace': [{'kind': 'tools', 'ids': ['command']}]}
    now = 2_000_000
    before = summarize(detail([], turn={**turn, 'lastActivityAt': 1000}), now, False)
    after = summarize(detail([], turn={**turn, 'lastActivityAt': now}), now, False)
    old = {'sessions': {'s': before}, 'at': now - 1_800_000}
    assert compare({'s': before}, {'s': after}, old, now)['findings'] == {'s': 'check_silent_turn'}
    advanced = summarize(detail([], turn={**turn, 'text': 'ok'}), now, False)
    assert compare({'s': before}, {'s': advanced}, old, now)['advanced'] == {'s': 'turn_advanced'}
    waiting = summarize(detail([], turn={**turn, 'approvals': [{'id': 'p'}]}), now, False)
    assert not compare({'s': waiting}, {'s': waiting}, old, now)['findings']
    unrelated = summarize(detail([], messages=[{'role': 'assistant', 'id': 'unrelated'}]), now, False)
    assert not compare({'s': before}, {'s': unrelated}, old, now)['advanced']
    history = detail([], messages=[{'role': 'user', 'id': 'a'}, {'role': 'assistant', 'id': 'answer'}])
    done = {**summarize(history, now, False), 'receipts': health.delivery_receipts(history, (before,))}
    assert compare({'s': before}, {'s': done}, old, now)['advanced'] == {'s': 'reply_saved'}


def test_silent_worker_with_ready_successor_is_investigated_on_first_visit():
    now = 2_000_000
    queue = [{'id': 'a', 'state': 'running'}, {'id': 'b', 'state': 'pending'}]
    snapshot = detail(queue, turn={'id': 'a', 'text': 'answer', 'lastActivityAt': now - 8 * 60_000})
    def findings(**changes):
        row = summarize({**snapshot, **changes}, now, False)
        return compare({'s': row}, {'s': row}, {}, now)['findings']
    assert findings() == {'s': 'check_silent_turn'}
    assert not findings(queuePaused=True)
    assert not findings(queue=[queue[0], {**queue[1], 'notBefore': now + 1}])
    assert not findings(turn={**snapshot['turn'], 'approvals': [{'id': 'request'}]})


def test_a_fresh_worker_for_the_same_item_is_distinguished_from_turn_progress():
    original = {'item': 'a', 'reply': 'first', 'state': 'running', 'progress': [4]}
    retried = {**original, 'reply': 'second', 'progress': [1]}
    report = compare({'s': retried}, {'s': retried}, {'sessions': {'s': original}}, 5000)
    assert report['findings'] == {'s': 'check_retried_turn'} and not report['advanced']
    claimed = {**original, 'progress': [0]}
    assert not compare({'s': {'item': 'a', 'state': 'due'}}, {'s': claimed}, {}, 5000)['advanced']
    resumed = {**claimed, 'progress': [0, 0, 0, 0, 59]}
    assert not compare({'s': {'item': 'a', 'state': 'retry_wait'}}, {'s': resumed}, {}, 5000)['advanced']
    completed_tool = {**resumed, 'progress': [0, 0, 0, 0, 60]}
    assert compare({'s': resumed}, {'s': completed_tool}, {}, 5000)['advanced'] == {'s': 'turn_advanced'}


def test_probe_includes_later_archive_pages_and_keeps_other_evidence_on_partial_failure(tmp_path, monkeypatch):
    from backend.core.access import auth

    session = {'ai': 'codex', 'id': 'active', 'folder': 'f', 'status': 'busy', 'queueCount': 0}
    archived = {**session, 'id': 'archived', 'status': 'idle', 'queueCount': 1}
    reads = []

    def handle(request):
        assert request.method == 'GET'
        path = request.url.path.rsplit('/', 1)[-1]
        reads.append(path)
        if path == 'overview':
            data = {'mode': 'native', 'folders': [{'id': 'f', 'writable': True}], 'sessions': [session], 'nextArchiveOffset': 60}
        elif path == 'archive':
            data = {'sessions': [archived], 'nextOffset': None}
        elif path == 'active':
            return httpx.Response(503)
        else:
            data = detail([{'id': 'head', 'state': 'pending'}], session={'archived': True})
        return httpx.Response(200, json=data)

    client = httpx.Client(base_url='http://test/api/', transport=httpx.MockTransport(handle))
    monkeypatch.setattr(health.httpx, 'Client', lambda **_: client)
    monkeypatch.setattr(auth, 'create_local_owner_session', lambda **_: {'access_token': 'test'})
    monkeypatch.setattr(health.time, 'sleep', lambda _: None)
    report = health.check_queues('http://test', tmp_path / 'site-health.jsonl')
    assert reads.count('active') == 3 and reads.count('archived') == 2
    assert report['interrupted_reads'] == {'codex/active': 503}
    assert report['findings'] == {'codex/active': 'queue_read_failed', 'codex/archived': 'unclaimed'}


def test_host_restart_between_samples_preserves_the_original_receipt_and_successor(tmp_path, monkeypatch):
    from backend.core.access import auth

    reads = []
    sleeps = []
    session = {'ai': 'codex', 'id': 'active', 'folder': 'f', 'status': 'busy', 'queueCount': 2}

    def handle(request):
        assert request.method == 'GET'
        if request.url.path.endswith('/overview'):
            return httpx.Response(200, json={'mode': 'native', 'folders': [], 'sessions': [session]})
        reads.append(request.url.path)
        if len(reads) == 2:
            return httpx.Response(502)
        first = len(reads) == 1
        item = 'original' if first else 'next'
        messages = [{'id': 'original', 'role': 'user'}]
        if not first:
            messages.extend([{'id': 'answer', 'role': 'assistant'}, {'id': 'next', 'role': 'user'}])
        queue = [{'id': item, 'state': 'running'}]
        if first:
            queue.append({'id': 'next', 'state': 'pending'})
        return httpx.Response(200, json=detail(queue, session={'archived': False}, messages=messages,
                                              turn={'id': item, 'replyId': 'answer' if first else 'next-answer'}))

    client = httpx.Client(base_url='http://test/api/', transport=httpx.MockTransport(handle))
    monkeypatch.setattr(health.httpx, 'Client', lambda **_: client)
    monkeypatch.setattr(auth, 'create_local_owner_session', lambda **_: {'access_token': 'test'})
    monkeypatch.setattr(health.time, 'sleep', sleeps.append)
    report = health.check_queues('http://test', tmp_path / 'site-health.jsonl')
    row = report['sessions']['codex/active']
    assert row['receipts'] == {'original': 'saved'}
    assert row['following_receipts'] == {'next': 'claimed'}
    assert report['interrupted_reads'] == {'codex/active': 502}
    assert report['findings'] == {}
    assert len(reads) == 3 and len(sleeps) == 2


def test_catalog_finds_a_single_blocked_message_even_while_another_session_progresses(tmp_path, monkeypatch):
    from backend.core.access import auth

    def entry(key, **fields):
        return {'ai': 'codex', 'id': key, 'folder': 'f', 'status': 'idle', 'queueCount': 0,
                'archived': False, 'updatedAt': 10, **fields}

    clock = [1.]
    reads = []
    def handle(request):
        name = request.url.path.rsplit('/', 1)[-1]
        reads.append(name)
        if name == 'overview':
            data = {'mode': 'native', 'folders': [], 'sessions': [
                entry('legacy'), entry('busy', queueDepth=1, status='busy'), entry('empty', queueDepth=0)],
                    'nextArchiveOffset': 60}
        elif name == 'archive':
            data = {'sessions': [entry('failed', queueDepth=1, archived=True), entry('old-empty', archived=True)]}
        elif name == 'busy':
            data = detail([{'id': name, 'state': 'running'}], session=entry(name),
                          turn={'id': name, 'text': 'a' * reads.count(name)})
        else:
            queue = [] if name == 'old-empty' and clock[0] == 1. else [
                {'id': name, 'state': 'uncertain' if name == 'legacy' else 'failed'}]
            data = detail(queue, session=entry(name, archived=name == 'failed'))
        return httpx.Response(200, json=data)

    client_type = httpx.Client
    monkeypatch.setattr(health.httpx, 'Client', lambda **_: client_type(
        base_url='http://test/api/', transport=httpx.MockTransport(handle)))
    monkeypatch.setattr(auth, 'create_local_owner_session', lambda **_: {'access_token': 'test'})
    monkeypatch.setattr(health.time, 'time', lambda: clock[0])
    monkeypatch.setattr(health.time, 'sleep', lambda _: None)
    log = tmp_path / 'site-health.jsonl'
    first = health.check_queues('http://test', log)
    assert first['findings'] == {'codex/legacy': 'uncertain', 'codex/failed': 'failed'}
    assert first['advanced'] == {'codex/busy': 'turn_advanced'}
    assert 'empty' not in reads and 'old-empty' in reads and 'codex/old-empty' not in first['sessions']
    log.write_text(json.dumps({'queue_health': first}))
    clock[0] += 60
    reads.clear()
    second = health.check_queues('http://test', log)
    # A legacy queue can change without advancing the conversation timestamp.
    assert second['findings'] == {**first['findings'], 'codex/old-empty': 'failed'}
    assert second['legacy_detail_reads'] == 1


def test_recovered_failed_head_and_following_message_require_new_persisted_answers():
    observed = summarize(detail([{'id': 'a', 'state': 'failed'}, {'id': 'b', 'state': 'pending'}]), 500, False)
    assert observed['next_item'] == 'b' and 'next_ready' not in observed
    prompt = {'id': 'a', 'role': 'user'}
    answer = {'id': 'reply', 'role': 'assistant', 'text': 'ok', 'model': 'test'}
    assert health.delivery_receipts(detail([], messages=[prompt, {**answer, 'createdAt': 480}]), (observed,)) == {}
    assert health.delivery_receipts(detail([]), (observed,)) == {}
    saved = detail([], messages=[prompt, {**answer, 'createdAt': 510}, {'id': 'b', 'role': 'user'},
                                  {**answer, 'id': 'next', 'createdAt': 520}])
    assert health.delivery_receipts(saved, (observed,)) == {'a': 'saved'}
    assert health.following_receipts(saved, (observed,)) == {'b': 'saved'}


def test_manual_stop_needs_the_exact_turn_and_receipt_and_cannot_hide_more_work(tmp_path):
    log = tmp_path / 'history'
    key = 'codex/example'
    prior = {'state': 'running', 'item': 'head', 'last_reply': None, 'observed_at': 95_000}
    log.write_text(json.dumps({'queue_health': {'at': 95_000, 'sessions': {key: prior}}}))
    item = {'id': 'head', 'state': 'failed', 'error': '已停止运行'}
    def sample(queue, revision=100_000):
        return summarize(detail(queue, session={'updatedAt': revision}), 120_000, False)

    first = sample([item])
    for receipt in (None, 80_000, 106_000):
        row = first.copy()
        health._verify_stop(key, row, {}, first, log, lambda *_: receipt)
        assert row['state'] == 'failed'
    for queue in ([{**item, 'id': 'replacement'}], [item, {'id': 'next', 'state': 'pending'}],
                  [{**item, 'error': 'provider timeout'}], [{**item, 'state': 'uncertain'}]):
        row = sample(queue)
        health._verify_stop(key, row, {}, row.copy(), log, lambda *_: 101_000)
        assert row['state'] in ('failed', 'uncertain')
    verified = first.copy()
    health._verify_stop(key, verified, {}, first, log, lambda *_: 101_000)
    assert verified['state'] == 'stopped' and verified['verified_stop_at'] == 101_000
    cached = first.copy()
    health._verify_stop(key, cached, verified, first, log, None)
    assert cached['state'] == 'stopped'
    retried = sample([item], revision=115_000)
    health._verify_stop(key, retried, verified, retried.copy(), log, None)
    assert retried['state'] == 'failed'


def test_original_delivery_is_checked_after_multiple_turns_or_a_missing_sidebar_row(tmp_path, monkeypatch):
    from backend.core.access import auth

    running = {'item': 'original', 'reply': 'expected', 'state': 'running', 'count': 0}
    sessions = {f'claude-code/{name}': running for name in ('saved', 'missing')}
    monkeypatch.setattr(health, 'previous_sample', lambda _: {'sessions': sessions})
    missing_reply = 'different-attempt'

    def handle(request):
        name = request.url.path.rsplit('/', 1)[-1]
        if name == 'overview':
            return httpx.Response(200, json={'mode': 'native', 'folders': [], 'sessions': []})
        messages = [{'role': 'user', 'id': 'original'},
                    {'role': 'assistant', 'id': 'expected' if name == 'saved' else missing_reply},
                    {'role': 'user', 'id': 'later'}, {'role': 'assistant', 'id': 'other-answer'}]
        return httpx.Response(200, json=detail([], messages=messages, session={'archived': False}))

    client_type = httpx.Client
    monkeypatch.setattr(health.httpx, 'Client', lambda **_: client_type(base_url='http://test/api/', transport=httpx.MockTransport(handle)))
    monkeypatch.setattr(auth, 'create_local_owner_session', lambda **_: {'access_token': 'test'})
    monkeypatch.setattr(health.time, 'sleep', lambda _: None)
    report = health.check_queues('http://test', tmp_path / 'site-health.jsonl')
    assert report['advanced'] == {'claude-code/saved': 'reply_saved'}
    assert report['findings'] == {'claude-code/missing': 'check_delivery'}
    assert report['sessions']['claude-code/missing']['receipts'] == {'original': 'unverified'}
    sessions = report['sessions']
    again = health.check_queues('http://test', tmp_path / 'site-health.jsonl')
    assert again['findings'] == report['findings']
    assert again['sessions']['claude-code/missing']['pending_receipts'] == sessions['claude-code/missing']['pending_receipts']
    sessions = again['sessions']
    missing_reply = 'expected'
    resolved = health.check_queues('http://test', tmp_path / 'site-health.jsonl')
    assert not resolved['findings']
    assert resolved['advanced'] == {'claude-code/missing': 'reply_saved'}
    assert 'pending_receipts' not in resolved['sessions']['claude-code/missing']


def test_old_unverified_guide_receipt_survives_rotation_and_requires_new_settlement(tmp_path):
    log = tmp_path / 'site-health.jsonl'
    key = 'claude-code/test'
    old = {'item': 'original', 'state': 'running', 'last_reply': 'split', 'reply': 'first'}
    def entry(at, row):
        return json.dumps({'queue_health': {'at': at, 'sessions': {key: row}}})
    log.with_suffix('.jsonl.1').write_text(entry(1000, old))
    log.write_text(entry(2000, {'count': 0, 'state': 'empty', 'receipts': {'original': 'unverified', 'lost': 'unverified'}}))
    observations = tuple(health.previous_sample(log)['sessions'][key]['pending_receipts'])
    original = {'id': 'original', 'role': 'user', 'trace': [{'kind': 'tools', 'at': 1100}]}
    split = {'id': 'split', 'role': 'assistant', 'createdAt': 800}
    guide = {'id': 'guide', 'role': 'user', 'createdAt': 900}
    reply = {'id': 'resumed', 'role': 'assistant', 'model': 'claude', 'createdAt': 1200, 'text': 'done'}
    def receipts(*messages):
        return health.delivery_receipts(detail([], messages=messages), observations)
    assert receipts(original, split, guide, reply) == {'original': 'saved', 'lost': 'unverified'}
    assert receipts({**original, 'trace': [{'at': 999}]}, split, guide, reply)['original'] == 'unverified'
    assert receipts(original, split, guide, {**guide, 'id': 'later', 'createdAt': 1190}, reply)['original'] == 'unverified'
    assert receipts(original, split, guide, {**reply, 'model': None})['original'] == 'unverified'


def test_resumed_delivery_needs_new_settlement_evidence_on_the_original_prompt():
    prompt = {'role': 'user', 'id': 'original', 'activity': [{'status': 'completed'}]}
    turn = {'id': 'original', 'replyId': 'first-attempt', 'trace': [{'kind': 'thinking', 'text': 'live'}]}

    def sample(messages):
        return summarize(detail([], messages=messages, turn=turn), 1000, False)

    observed = sample([prompt])
    settled = {**prompt, 'trace': turn['trace']}
    answer = {'role': 'assistant', 'id': 'resumed-attempt', 'text': 'done'}

    def receipt(messages, *observations):
        return health.delivery_receipts(detail([], messages=messages), observations)['original']

    assert receipt([settled, answer], observed) == 'saved'
    assert receipt([settled, answer], observed, sample([settled])) == 'saved'
    assert receipt([prompt, answer], observed) == 'unverified'
    assert receipt([settled, {**answer, 'text': ''}], observed) == 'unverified'
    assert receipt([settled, {**prompt, 'id': 'later'}, answer], observed) == 'unverified'
    guide = {'role': 'user', 'id': 'accepted-guide'}
    split = summarize(detail([], messages=[prompt, guide], turn={**turn, 'textBase': 42}), 1000, False)
    assert receipt([settled, guide, answer], split) == 'saved'
    assert receipt([prompt, guide, answer], split) == 'unverified'
    assert receipt([settled, guide, {**guide, 'id': 'unrelated'}, answer], split) == 'unverified'
    for incomplete in (sample([]), sample([settled]), sample([prompt, answer]),
                       {'item': 'original', 'reply': 'first-attempt', 'state': 'running'}):
        assert receipt([settled, answer], incomplete) == 'unverified'


def test_reorder_and_queue_controls_do_not_require_an_assistant_receipt():
    pending = {'item': 'a', 'state': 'due'}
    queue = [{'id': 'higher-priority', 'state': 'pending'}, {'id': 'a', 'state': 'pending'}]
    assert not health.delivery_receipts(detail(queue), (pending,))
    assert not health.delivery_receipts(detail([]), ({**pending, 'control': True},))


def test_next_message_claim_or_saved_reply_is_verified_after_a_long_turn():
    queue = [{'id': 'a', 'state': 'running'}, {'id': 'b', 'state': 'pending'}]
    old = summarize(detail(queue, turn={'id': 'a'}), 1000, False)
    assert old['next_item'] == 'b'
    between_attempts = summarize(detail([{'id': 'a', 'state': 'pending', 'retryAt': 2000}, queue[1]]), 1000, False)
    assert between_attempts['state'] == 'retry_wait' and between_attempts['next_item'] == 'b'
    assert not health.following_receipts(detail(queue, turn={'id': 'a'}), (old,))
    assert health.following_receipts(detail([{'id': 'b', 'state': 'running'}], turn={'id': 'b'}), (old,)) == {'b': 'claimed'}
    saved = detail([], messages=[{'id': 'b', 'role': 'user'}, {'id': 'reply-b', 'role': 'assistant'}])
    assert health.following_receipts(saved, (old,)) == {'b': 'saved'}
    assert not health.following_receipts(detail([]), (old,))
