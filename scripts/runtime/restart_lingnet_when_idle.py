"""Reload the dedicated LingNet launcher for Python supplier or settings changes.

The running launcher supervises its own replacement through the local control
API. An issuing chat can disappear during reload without losing the restart
request. Frontend-only changes are published with the stage-web command.

    uv run python scripts/runtime/restart_lingnet_when_idle.py --max-wait 7200
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SERVICE_PATH = '/lingnet/api/runtime/service'
SESSION_PATH = '/lingnet/api/sessions/%s/%s'
WEB_PATH = '/lingnet/'
LOG = Path(os.environ.get('TEMP', '.')) / 'codeyun' / 'lingnet-launcher-restart.log'
TOKEN = {'value': '', 'at': 0.0}


def log(message: str) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open('a', encoding='utf-8') as logfile:
        logfile.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")} {message}\n')


def token() -> str:
    from backend.core.access.auth import create_local_owner_session

    if not TOKEN['value'] or time.time() - TOKEN['at'] > 240:
        TOKEN['value'] = create_local_owner_session(username='code4101', expires_minutes=5)['access_token']
        TOKEN['at'] = time.time()
    return TOKEN['value']


def get_json(path: str) -> dict:
    import httpx

    response = httpx.get('http://127.0.0.1:8793' + path, headers={'Authorization': 'Bearer ' + token()},
                         trust_env=False, timeout=120)
    if response.status_code == 401:
        TOKEN['value'] = ''
        response = httpx.get('http://127.0.0.1:8793' + path, headers={'Authorization': 'Bearer ' + token()},
                             trust_env=False, timeout=120)
    response.raise_for_status()
    return response.json()


def get_text(path: str) -> str:
    import httpx

    response = httpx.get('http://127.0.0.1:8793' + path, headers={'Authorization': 'Bearer ' + token()},
                         trust_env=False, timeout=120)
    response.raise_for_status()
    return response.text


def verify_session(reference: str) -> None:
    """Log the priced DeepSeek messages of one session; reference is ``ai/id``."""
    try:
        ai, session = reference.split('/', 1)
        data = get_json(SESSION_PATH % (ai, session))
    except Exception as error:
        log(f'Price verification failed: {error!r}')
        return
    priced, usd, models = [], 0.0, set()
    for message in data.get('messages') or []:
        if message.get('role') != 'assistant':
            continue
        usage = message.get('usage') or {}
        cost = usage.get('estimatedCost')
        model = message.get('model') or ''
        if model.startswith('deepseek'):
            models.add(model)
        if cost and isinstance(cost.get('usd'), (int, float)):
            priced.append((model, cost['usd']))
            usd += cost['usd']
    log(f'Price verification: models={sorted(models)} priced={len(priced)} usd={round(usd, 10)}')


def verify_web() -> None:
    import re

    try:
        match = re.search(r'index-[A-Za-z0-9_-]+\.js', get_text(WEB_PATH))
        log(f'Web asset verification: {match.group(0) if match else "missing"}')
    except Exception as error:
        log(f'Web asset verification failed: {error!r}')


def wait_for_turn(reference: str, deadline: float) -> bool:
    """Bootstrap-only wait for the turn that is deploying this code.

    Normal reloads must never wait for work. This option exists only when the
    running service is still on old code and cannot hand itself over: the
    helper waits for the issuing turn to finish, then replaces the launcher so
    the answer is not cut in half. Other sessions are never part of the gate.
    """
    captured: str | None = None
    ai, session = reference.split('/', 1)
    while time.time() < deadline:
        try:
            data = get_json(SESSION_PATH % (ai, session))
        except Exception as error:
            log(f'Turn check failed; will retry: {error!r}')
        else:
            turn = data.get('turn') or {}
            turn_id = turn.get('id')
            phase = turn.get('phase')
            if captured is None:
                captured = turn_id
                if not turn_id or phase not in ('pending', 'working'):
                    return True
                log(f'Waiting for issuing turn {turn_id} to finish before activation.')
            elif turn_id != captured or phase not in ('pending', 'working'):
                # Let the final reply event and persistence settle before exit.
                time.sleep(2)
                return True
        time.sleep(2)
    return False


def restart() -> int:
    import httpx

    try:
        status = get_json(SERVICE_PATH)
        expected_pid = int(status['pid'])
        response = httpx.post('http://127.0.0.1:8793' + SERVICE_PATH + '/restart',
                              headers={'Authorization': 'Bearer ' + token()}, json={'expectedPid': expected_pid},
                              trust_env=False, timeout=15)
        response.raise_for_status()
    except (httpx.HTTPError, OSError, ValueError, KeyError, RuntimeError) as error:
        log(f'Launcher reload was not accepted: {error}')
        return 1
    log(f'Launcher reload accepted (pid {expected_pid}); active turns can resume from their checkpoints.')
    for _ in range(120):
        try:
            status = get_json(SERVICE_PATH)
        except Exception:
            time.sleep(2)
            continue
        if status.get('pid') and status.get('pid') != expected_pid:
            log(f'Launcher restarted: pid={status.get("pid")} restartRequestedAt={status.get("restartRequestedAt")}')
            return 0
        time.sleep(2)
    log('Launcher restart did not come back healthy in time.')
    return 1


def main() -> int:
    sys.path.insert(0, str(ROOT.parent / 'xlproject' / 'src'))
    import xlproject.loadenv  # noqa: F401

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--interval', type=float, default=10.0, help='seconds between service availability checks')
    parser.add_argument('--quiet', type=int, default=3, help='deprecated; execution work never gates a restart')
    parser.add_argument('--max-wait', type=float, default=7200.0, help='give up after this many seconds')
    parser.add_argument('--verify-session', default='', help='optional ai/id checked for priced messages after restart')
    parser.add_argument('--after-turn', default='', help='bootstrap only: wait for this ai/id turn to finish before activation')
    args = parser.parse_args()

    deadline = time.time() + args.max_wait
    log('LingNet launcher restart queued; active turns are handed back through native checkpoints.')
    if args.after_turn and not wait_for_turn(args.after_turn, deadline):
        log('Launcher restart abandoned: the issuing turn did not finish in time.')
        return 1
    while time.time() < deadline:
        try:
            status = get_json(SERVICE_PATH)
        except Exception as error:
            log(f'Service check failed; will retry: {error!r}')
        else:
            busy = int(status.get('activeWork') or 0)
            log(f'activeWork={busy} pid={status.get("pid")}; restarting without waiting for idle')
            result = restart()
            if result == 0:
                verify_web()
                if args.verify_session:
                    verify_session(args.verify_session)
            return result
        time.sleep(args.interval)
    log('Launcher restart abandoned: the service never became reachable.')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
