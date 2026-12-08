"""Observe native message delivery through the same authenticated API as the web client."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import json
import time
from urllib.parse import quote

import httpx


DELIVERY_STATES = {'running', 'awaiting_input', 'missing_worker', 'due', 'retry_wait'}


def previous_sample(log: Path) -> dict:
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
                return sample
    return {}


def delivery_receipts(detail: dict, observed: tuple[dict, ...]) -> dict:
    """Reconcile previously observed work with this session's persisted history, even after the next turn finishes."""
    outstanding = {q['id'] for q in detail['queue']}
    if detail.get('turn'):
        outstanding.add(detail['turn']['id'])
    receipts = {}
    for row in observed:
        item = row.get('item')
        if (not item or item in outstanding or row.get('control')
                or row.get('observed_state', row.get('state')) not in DELIVERY_STATES):
            continue
        if receipts.get(item) == 'saved':
            continue
        messages = detail['messages']
        previous_user = None
        saved = False
        for index, message in enumerate(messages):
            if message['role'] == 'user':
                previous_user = message['id']
            elif message['role'] == 'assistant':
                saved = message['id'] == row['reply'] if row.get('reply') else previous_user == item
                # Resuming a worker changes its reply ID. The native repository writes the final
                # trace onto the exact prompt at settlement. Require a newly persisted trace
                # AND a new, adjacent answer before accepting another attempt's reply ID.
                if not saved and row.get('awaiting_saved_reply') and index:
                    prompt = messages[index - 1]
                    saved = (prompt['role'] == 'user' and prompt['id'] == item and bool(prompt.get('trace'))
                             and bool((message.get('text') or '').strip()))
                if saved:
                    break
        receipts[item] = 'saved' if saved else 'unverified'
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
            (queue[0]['id'] == turn.get('id') or queue[0]['state'] == 'running' or queue[0].get('retryAt'))):
        sample['next_item'] = queue[1]['id']
    if turn:
        trace = turn.get('trace') or []
        last = detail['messages'][-1] if detail['messages'] else {}
        if last.get('role') == 'user' and last['id'] == turn['id'] and not last.get('trace'):
            sample['awaiting_saved_reply'] = True
        tools = next((m.get('activity') or [] for m in reversed(detail['messages']) if m['id'] == turn['id']), [])
        progress = [len(turn.get('text') or ''), sum(len(s.get('text') or '') for s in trace),
                    sum(len(s.get('ids') or []) for s in trace), len(trace),
                    sum(t['status'] in ('completed', 'failed', 'denied') for t in tools)]
        waiting = turn.get('approvals') or turn.get('questionRequests')
        return {**sample, 'item': turn['id'], 'state': 'awaiting_input' if waiting else 'running',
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
        control = head.get('control') or {}
        due = max(head.get('notBefore') or 0, head.get('editingUntil') or 0, control.get('resumeAt') or 0)
        if head['state'] in ('failed', 'uncertain'):
            state = head['state']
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
            stale_event = 0 < (row.get('activity_at') or 0) < now - 10 * 60_000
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


def check_queues(origin: str, log: Path, mount: str = '/lingnet') -> dict:
    from backend.core.access.auth import create_local_owner_session

    previous = previous_sample(log)
    credential = create_local_owner_session(username='code4101', expires_minutes=5)['access_token']
    with httpx.Client(base_url=origin + mount + '/api/', trust_env=False, timeout=8,
                      headers={'Authorization': 'Bearer ' + credential}) as client:
        view = client.get('overview').raise_for_status().json()
        if view.get('mode') != 'native':
            return {'error': 'NativeDispatcherUnavailable', 'mode': view.get('mode')}
        folders = {f['id']: f for f in view['folders']}
        targets = {}
        page = view
        offset = 0
        while True:
            for s in page['sessions']:
                key = s['ai'] + '/' + s['id']
                tracked = previous.get('sessions', {}).get(key, {}).get('count')
                if s['queueCount'] or s['status'] == 'busy' or tracked:
                    targets[key] = s
            following = page.get('nextArchiveOffset' if page is view else 'nextOffset')
            if following is None:
                break
            if following <= offset:
                raise ValueError('invalid archive cursor')
            offset = following
            page = client.get('archive', params={'offset': offset}).raise_for_status().json()

        old_rows = previous.get('sessions', {})
        for key, row in old_rows.items():
            if row.get('item') and row.get('observed_state', row.get('state')) in DELIVERY_STATES:
                ai, session_id = key.split('/', 1)
                targets.setdefault(key, {'ai': ai, 'id': session_id})

        def sample(key: str, first: dict | None = None) -> dict:
            session = targets[key]
            old = old_rows.get(key, {})
            try:
                detail = client.get('sessions/' + quote(session['ai'], safe='') + '/' +
                                    quote(session['id'], safe='')).raise_for_status().json()
            except (httpx.HTTPError, ValueError) as error:
                observed = first or old
                return {**observed, 'observed_state': observed.get('observed_state', observed.get('state')),
                        'state': 'unobserved', 'error': type(error).__name__}
            folder = folders.get(detail['session'].get('folder', session.get('folder')), {})
            readonly = detail['session']['archived'] and (folder.get('source') or folder.get('writable') is False)
            row = summarize(detail, int(time.time() * 1000), bool(readonly))
            receipts = delivery_receipts(detail, (old, first or {}))
            if receipts:
                row['receipts'] = receipts
            following = following_receipts(detail, (old, first or {}))
            if following:
                row['following_receipts'] = following
            return row

        before = {key: sample(key) for key in targets}
        after = before.copy()
        recheck = [key for key, row in before.items() if 'unverified' in row.get('receipts', {}).values()
                   or row['state'] in ('running', 'due', 'missing_worker', 'retry_wait', 'planning', 'unobserved')]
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
        return compare(before, after, previous, int(time.time() * 1000))
