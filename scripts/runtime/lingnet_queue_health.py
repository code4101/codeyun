"""Observe native message delivery through the same authenticated API as the web client."""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from pathlib import Path
import json
import time
from urllib.parse import quote

import httpx


DELIVERY_STATES = {'running', 'awaiting_input', 'missing_worker', 'due', 'retry_wait'}
RECEIPT_FIELDS = ('item', 'reply', 'state', 'observed_state', 'awaiting_saved_reply', 'guide_tail',
                  'last_reply', 'observed_at', 'missing_observation', 'history_floor')


def _queue_samples(log: Path):
    for path in (log, log.with_suffix(log.suffix + '.1')):
        if not path.is_file():
            continue
        # The site-health log is size-rotated. A partial last line may be a concurrent append.
        for line in reversed(path.read_bytes().splitlines()):
            try:
                sample = json.loads(line).get('queue_health', {})
            except (ValueError, UnicodeError):
                continue
            if 'sessions' in sample:
                yield sample


def previous_sample(log: Path) -> dict:
    samples = _queue_samples(log)
    latest = next(samples, {})
    # Older reports kept the verdict but not the observation needed to verify it.
    missing = {(key, item) for key, row in latest.get('sessions', {}).items()
               for item, verdict in row.get('receipts', {}).items() if verdict == 'unverified'
               and not any(o['item'] == item for o in row.get('pending_receipts', []))}
    if not missing:
        return latest
    for sample in samples:
        for key, item in tuple(missing):
            old = sample['sessions'].get(key, {})
            if old.get('item') == item and old.get('observed_state', old.get('state')) in DELIVERY_STATES:
                proof = {k: old[k] for k in RECEIPT_FIELDS if k in old}
                proof.setdefault('observed_at', sample.get('at'))
                latest['sessions'][key].setdefault('pending_receipts', []).append(proof)
                missing.remove((key, item))
        if not missing:
            return latest
    for key, item in missing:
        latest['sessions'][key].setdefault('pending_receipts', []).append(
            {'item': item, 'state': 'running', 'missing_observation': True})
    return latest


def settled_after_guide(messages: list[dict], row: dict) -> bool:
    """Match a resumed reply when the original sample predates guide_tail tracking."""
    observed = row.get('observed_at')
    if not (observed and row.get('last_reply') and row.get('reply')):
        return False
    trace = []
    after_split = saw_guide = False
    for message in messages:
        if message['role'] == 'user' and message['id'] == row['item']:
            trace = message.get('trace') or []
        elif message['role'] == 'assistant' and message['id'] == row['last_reply']:
            after_split = bool(trace) and 0 < (message.get('createdAt') or 0) <= observed
        elif after_split:
            created = message.get('createdAt') or 0
            if message['role'] == 'user' and 0 < created <= observed:
                saw_guide = True
                continue
            # Only successful settlement writes trace onto the original prompt. A subsequent
            # prompt or split reply cannot certify this delivery. Split replies have no model.
            return (saw_guide and message['role'] == 'assistant' and bool(message.get('model'))
                    and bool((message.get('text') or '').strip())
                    and any(observed < (step.get('at') or 0) <= created for step in trace))
    return False


def delivery_receipts(detail: dict, observed: tuple[dict, ...]) -> dict:
    """Reconcile previously observed work with this session's persisted history, even after the next turn finishes."""
    outstanding = {q['id'] for q in detail['queue']}
    if detail.get('turn'):
        outstanding.add(detail['turn']['id'])
    receipts = {}
    for row in observed:
        item = row.get('item')
        state = row.get('observed_state', row.get('state'))
        recovered_failure = state in ('failed', 'uncertain') and bool(row.get('observed_at'))
        if (not item or item in outstanding or row.get('control')
                or (state not in DELIVERY_STATES and not recovered_failure)):
            continue
        if receipts.get(item) == 'saved':
            continue
        if row.get('missing_observation'):
            receipts[item] = 'unverified'
            continue
        messages = detail['messages']
        previous_user = None
        saved = False
        for index, message in enumerate(messages):
            if message['role'] == 'user':
                previous_user = message['id']
            elif message['role'] == 'assistant':
                saved = message['id'] == row['reply'] if row.get('reply') else previous_user == item
                if recovered_failure:
                    # Removing a failed item or retaining an old partial reply is not delivery.
                    if (saved and (message.get('createdAt') or 0) > row['observed_at']
                            and message.get('model') and (message.get('text') or '').strip()):
                        receipts[item] = 'saved'
                        break
                    continue
                # Resuming a worker changes its reply ID. The native repository writes the final
                # trace onto the exact prompt at settlement. Require a newly persisted trace
                # AND a new, adjacent answer before accepting another attempt's reply ID.
                if not saved and row.get('awaiting_saved_reply') and index:
                    prompt = messages[index - 1]
                    tail = row.get('guide_tail', item)
                    saved = (prompt['role'] == 'user' and prompt['id'] == tail
                             and bool((message.get('text') or '').strip()) and
                             any(m['role'] == 'user' and m['id'] == item and m.get('trace')
                                 for m in messages[:index]))
                if saved:
                    break
        if not recovered_failure:
            receipts[item] = 'saved' if saved or settled_after_guide(messages, row) else 'unverified'
    return receipts


def following_receipts(detail: dict, observed: tuple[dict, ...]) -> dict:
    """A long-running head may finish between checks along with the ordinary message behind it."""
    receipts = {}
    outstanding = {q['id'] for q in detail['queue']}
    turn_id = (detail.get('turn') or {}).get('id')
    for row in observed:
        following = row.get('next_item')
        if not following or row.get('item') in outstanding or row.get('item') == turn_id:
            continue
        if following == turn_id:
            receipts[following] = 'claimed'
        elif following not in outstanding:
            # A user can withdraw or reorder a pending item. Only record positive delivery evidence.
            result = delivery_receipts(detail, ({'item': following, 'state': 'due'},))
            if result.get(following) == 'saved':
                receipts[following] = 'saved'
    return receipts


def receipt_history(client, route: str, detail: dict, observations: tuple[dict, ...]) -> dict:
    """Look back to the observed page when a tracked prompt has rolled out of the latest snapshot."""
    cursor = detail.get('nextBefore')
    outstanding = {q['id'] for q in detail['queue']} | {(detail.get('turn') or {}).get('id')}
    while cursor is not None:
        verdicts = delivery_receipts(detail, observations)
        visible = {m['id'] for m in detail['messages']}
        needed = False
        for row in observations:
            if row.get('history_floor', cursor) >= cursor or row.get('item') in outstanding:
                continue
            needs_reply = verdicts.get(row.get('item')) == 'unverified' or row.get('state') in ('failed', 'uncertain')
            missing_head = needs_reply and row.get('item') not in visible
            following = row.get('next_item')
            if missing_head or (following and following not in outstanding and following not in visible):
                needed = True
                break
        if not needed:
            break
        page = client.get(route + '/history', params={'before': cursor}).raise_for_status().json()
        older = page['nextBefore']
        if older is not None and not 0 <= older < cursor:
            raise ValueError('invalid history cursor')
        detail = {**detail, 'messages': page['messages'] + detail['messages']}
        cursor = older
    return detail


def summarize(detail: dict, now: int, readonly_archive: bool) -> dict:
    queue = detail['queue']
    turn = detail.get('turn') or {}
    item = next((q for q in queue if q['state'] == 'running'), None)
    reply = replied_to = None
    for message in reversed(detail['messages']):
        if not reply and message['role'] == 'assistant':
            reply = message['id']
        elif reply and message['role'] == 'user':
            replied_to = message['id']
            break
    sample = {'count': len(queue), 'last_reply': reply, 'replied_to': replied_to}
    if (len(queue) > 1 and queue[1]['state'] == 'pending' and not queue[1].get('control') and
            (queue[0]['id'] == turn.get('id') or queue[0]['state'] in ('running', 'failed', 'uncertain') or queue[0].get('retryAt'))):
        sample['next_item'] = queue[1]['id']
        if (queue[0]['state'] not in ('failed', 'uncertain') and not readonly_archive and not detail.get('queuePaused') and
                all((queue[1].get(field) or 0) <= now for field in ('notBefore', 'editingUntil', 'retryAt'))):
            sample['next_ready'] = True
    if turn:
        trace = turn.get('trace') or []
        last = detail['messages'][-1] if detail['messages'] else {}
        prompt = next((m for m in reversed(detail['messages']) if m['id'] == turn['id'] and m['role'] == 'user'), None)
        if (prompt and not prompt.get('trace') and last.get('role') == 'user' and
                (last['id'] == turn['id'] or 'textBase' in turn)):
            sample['awaiting_saved_reply'] = True
            # After an accepted guide, settle writes the trace on the original prompt
            # and the final answer immediately after the last accepted guide.
            if last['id'] != turn['id']:
                sample['guide_tail'] = last['id']
        tools = (prompt or {}).get('activity') or []
        progress = [len(turn.get('text') or ''), sum(len(s.get('text') or '') for s in trace),
                    sum(len(s.get('ids') or []) for s in trace), len(trace),
                    sum(t['status'] in ('completed', 'failed', 'denied') for t in tools)]
        waiting = turn.get('approvals') or turn.get('questionRequests')
        return {**sample, 'item': turn['id'], 'state': 'awaiting_input' if waiting else 'running', 'observed_at': now,
                'progress': progress, 'activity_at': turn.get('lastActivityAt'), 'reply': turn.get('replyId')}
    if item:
        return {**sample, 'item': item['id'], 'state': 'missing_worker'}
    if not queue:
        return {**sample, 'state': 'empty'}
    head = queue[0]
    plan = detail.get('queuePlan') or {}
    if readonly_archive or (detail.get('queuePaused') and not head.get('priorityGuide')):
        state = 'readonly_archive' if readonly_archive else 'paused'
    elif plan.get('automatic') and plan.get('state') == 'running':
        state = 'planning'
    else:
        # Ordinary future sends can be overtaken. Retries and queue controls retain their position.
        head = next((q for q in queue if q['state'] != 'pending' or q.get('retryAt') or q.get('control')
                     or (q.get('notBefore') or 0) <= now), head)
        if head.get('modelBlocked') in ('login', 'model', 'quota'):
            sample['model_blocked'] = head['modelBlocked']
        control = head.get('control') or {}
        due = max(head.get('notBefore') or 0, head.get('editingUntil') or 0, control.get('resumeAt') or 0)
        if head['state'] in ('failed', 'uncertain'):
            state = head['state']
            sample['observed_at'] = now
            if (len(queue) == 1 and state == 'failed' and head.get('error') == '已停止运行'
                    and detail.get('session', {}).get('updatedAt')):
                sample['stop_revision'] = detail['session']['updatedAt']
        elif control.get('kind') == 'pause' and not control.get('resumeAt'):
            state = 'paused'
        elif due > now:
            state = 'scheduled'
        elif (head.get('retryAt') or 0) > now:
            state = 'retry_wait'
        else:
            state = 'due'
        if due:
            sample['due_at'] = due
    if head.get('retryAt'):
        sample['retry_at'] = head['retryAt']
    if head.get('control'):
        sample['control'] = True
    return {**sample, 'item': head['id'], 'state': state}


def compare(before: dict, after: dict, previous: dict, now: int) -> dict:
    """A running flag, a moved retry deadline, and unrelated busy sessions cannot prove delivery."""
    findings = {}
    advanced = {}
    old_rows = previous.get('sessions', {})
    for key, row in after.items():
        first, old = before.get(key, {}), old_rows.get(key, {})
        same = row.get('item') is not None and first.get('item') == row['item']
        prior = row.get('item') is not None and old.get('item') == row['item']
        state = row['state']
        if state == 'unobserved':
            findings[key] = 'queue_read_failed'
            continue
        elif state in ('due', 'missing_worker') and same and first['state'] == state:
            findings[key] = 'unclaimed' if state == 'due' else 'missing_worker'
        elif state in ('failed', 'uncertain'):
            findings[key] = state
        elif state in ('retry_wait', 'due') and any(
            v.get('item') == row.get('item') and 0 < v.get('retry_at', 0) <= now
            and row.get('retry_at', 0) > v['retry_at'] for v in (first, old)
        ):
            findings[key] = 'repeated_retry'
        elif state == 'running' and prior and row.get('reply') and old.get('reply') and old['reply'] != row['reply']:
            # The runner assigns a fresh reply ID for each launch of the same queued item.
            findings[key] = 'check_retried_turn'
        elif state == 'running' and same and first.get('progress') == row['progress']:
            # With an eligible successor, investigate silence sooner. This finding is
            # a request to verify the harness, never permission to replay either prompt.
            silence_ms = (5 if row.get('next_ready') else 10) * 60_000
            stale_event = 0 < (row.get('activity_at') or 0) < now - silence_ms
            unchanged = (prior and old.get('progress') == row['progress']
                         and previous.get('at', now) <= now - 10 * 60_000)
            if stale_event or unchanged:
                findings[key] = 'check_silent_turn'
        elif state == 'planning' and prior and old['state'] == state and previous.get('at', now) <= now - 10 * 60_000:
            findings[key] = 'check_planner'
        receipts = row.get('receipts', {})
        if 'unverified' in receipts.values():
            findings.setdefault(key, 'check_delivery')
        if 'saved' in receipts.values():
            advanced[key] = 'reply_saved'
        for earlier in (old, first):
            if not earlier.get('item'):
                continue
            if earlier['item'] != row.get('item') or state != 'running' or (earlier.get('reply') and earlier['reply'] != row.get('reply')):
                continue
            previous_progress = earlier.get('progress')
            # A resumed turn inherits completed tools in history. Only a measured increase
            # or output from the new turn itself proves the worker has made progress.
            progressed = (any(a > b for a, b in zip(row['progress'], previous_progress)) if previous_progress
                          else any(row['progress'][:4]))
            if progressed:
                advanced.setdefault(key, 'turn_advanced')
    return {'at': now, 'sessions': after, 'states': dict(Counter(v['state'] for v in after.values())),
            'findings': findings, 'advanced': advanced}


StopLookup = Callable[[str, int], int | None]


def _verify_stop(key: str, row: dict, old: dict, first: dict, log: Path, read_stop: StopLookup | None) -> None:
    """A session-wide stop receipt is useful only when tied to the observed turn and unchanged native result."""
    revision = row.get('stop_revision')
    if not revision or first.get('item') != row['item'] or first.get('stop_revision') != revision:
        return
    if (old.get('state') == 'stopped' and old.get('item') == row['item']
            and old.get('stop_revision') == revision and old.get('verified_stop_at')):
        row.update(state='stopped', verified_stop_at=old['verified_stop_at'])
        return
    if not read_stop or not 0 <= row['observed_at'] - revision < 86_400_000:
        return
    for sample in _queue_samples(log):
        prior = sample['sessions'].get(key, {})
        observed = prior.get('observed_at') or 0
        if sample.get('at', 0) < revision - 60_000:
            break
        if prior.get('state') != 'running' or observed > revision:
            continue
        if (prior.get('item') == row['item'] and prior.get('last_reply') == row.get('last_reply')
                and revision - 60_000 <= observed):
            stopped = read_stop(key, revision)
            if stopped is not None and observed <= stopped and abs(stopped - revision) <= 5_000:
                row.update(state='stopped', verified_stop_at=stopped)
        break


def check_queues(origin: str, log: Path, mount: str = '/lingnet', *, read_stop: StopLookup | None = None) -> dict:
    from backend.core.access.auth import create_local_owner_session

    previous = previous_sample(log)
    old_rows = previous.get('sessions', {})
    credential = create_local_owner_session(username='code4101', expires_minutes=5)['access_token']
    with httpx.Client(base_url=origin + mount + '/api/', trust_env=False, timeout=8,
                      headers={'Authorization': 'Bearer ' + credential}) as client:
        view = client.get('overview').raise_for_status().json()
        if view.get('mode') != 'native':
            return {'error': 'NativeDispatcherUnavailable', 'mode': view.get('mode')}
        folders = {f['id']: f for f in view['folders']}
        targets = {}
        discovery_only = set()
        page = view
        offset = 0
        while True:
            for s in page['sessions']:
                key = s['ai'] + '/' + s['id']
                old = old_rows.get(key, {})
                if (s.get('queueDepth') or s['queueCount'] or s['status'] == 'busy'
                        or old.get('count') or old.get('state') == 'unobserved'):
                    targets[key] = s
                elif ('queueDepth' not in s and not s.get('liveTerminal')
                      and not folders.get(s.get('folder'), {}).get('source')):
                    # Older catalogs count pending items only. Queue transitions do not always
                    # update the conversation timestamp, so inspect the actual native queue.
                    targets[key] = s
                    discovery_only.add(key)
            following = page.get('nextArchiveOffset' if page is view else 'nextOffset')
            if following is None:
                break
            if following <= offset:
                raise ValueError('invalid archive cursor')
            offset = following
            page = client.get('archive', params={'offset': offset}).raise_for_status().json()

        for key, row in old_rows.items():
            if row.get('pending_receipts') or (row.get('item') and row.get('observed_state', row.get('state')) in DELIVERY_STATES):
                ai, session_id = key.split('/', 1)
                targets.setdefault(key, {'ai': ai, 'id': session_id})

        def sample(key: str, first: dict | None = None) -> dict:
            session = targets[key]
            old = old_rows.get(key, {})
            route = 'sessions/' + quote(session['ai'], safe='') + '/' + quote(session['id'], safe='')
            observations = (*old.get('pending_receipts', []), old, first or {})
            try:
                detail = client.get(route).raise_for_status().json()
                history = receipt_history(client, route, detail, observations)
            except (httpx.HTTPError, ValueError) as error:
                observed = first or old
                status = error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None
                return {**observed, 'observed_state': observed.get('observed_state', observed.get('state')),
                        'state': 'unobserved', 'error': type(error).__name__, 'http_status': status}
            folder = folders.get(detail['session'].get('folder', session.get('folder')), {})
            readonly = detail['session']['archived'] and (folder.get('source') or folder.get('writable') is False)
            row = summarize(detail, int(time.time() * 1000), bool(readonly))
            if row.get('item') and 'nextBefore' in detail:
                row['history_floor'] = detail['nextBefore'] or 0
                if old.get('item') == row['item'] and 'history_floor' in old:
                    row['history_floor'] = min(row['history_floor'], old['history_floor'])
            receipts = delivery_receipts(history, observations)
            if receipts:
                row['receipts'] = receipts
                pending = []
                for observed in observations:
                    if receipts.get(observed.get('item')) == 'unverified':
                        proof = {k: observed[k] for k in RECEIPT_FIELDS if k in observed}
                        if proof not in pending:
                            pending.append(proof)
                if pending:
                    row['pending_receipts'] = pending
            following = following_receipts(history, (old, first or {}))
            if following:
                row['following_receipts'] = following
            return row

        before = {key: sample(key) for key in targets}
        after = before.copy()
        recheck = [key for key, row in before.items() if 'unverified' in row.get('receipts', {}).values()
                   or row['state'] in ('running', 'due', 'missing_worker', 'retry_wait', 'planning',
                                       'failed', 'uncertain', 'unobserved')]
        if recheck:
            # A failed pre-launch can reschedule every minute without ever starting a worker.
            # Sample just after an imminent retry so both reads do not fall inside the same wait.
            now = time.time()
            wait = 8
            for key in recheck:
                if before[key]['state'] == 'retry_wait':
                    delay = before[key]['retry_at'] / 1000 - now
                    if 0 < delay <= 60:
                        wait = max(wait, delay + 2)
            time.sleep(wait)
            after.update((key, sample(key, before[key])) for key in recheck)
        # A staged host restart can land *between* the two observations. Keep the first
        # message IDs and re-read only the affected sessions after one shared startup window.
        interrupted = {key: row.get('http_status') or row['error'] for key, row in after.items()
                       if row['state'] == 'unobserved' and (row.get('http_status') in (502, 503, 504) or
                           row.get('error') in ('ConnectError', 'ConnectTimeout', 'ReadError', 'ReadTimeout', 'RemoteProtocolError'))}
        if interrupted:
            time.sleep(13)
            after.update((key, sample(key, before[key])) for key in interrupted)
        for key in discovery_only:
            if after[key]['state'] == 'empty' and not after[key].get('receipts') and not after[key].get('following_receipts'):
                del after[key]
        for key, row in after.items():
            if row.get('stop_revision'):
                _verify_stop(key, row, old_rows.get(key, {}), before[key], log, read_stop)
        report = compare(before, after, previous, int(time.time() * 1000))
        if interrupted:
            report['interrupted_reads'] = interrupted
        return {**report, 'legacy_detail_reads': len(discovery_only)}
