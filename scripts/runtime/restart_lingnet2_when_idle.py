"""Restart the dedicated LingNet2 launcher (scheduled task) once it is idle.

The launcher process starts the Python supplier feed and the Node server, and it
stays alive across Node reloads. Python pricing/supplier changes and a staged web
bundle therefore only take effect when the launcher itself restarts. Restarting
mid-turn would cut running Codex chats, so this waits until
``/api/runtime/service`` reports no active work for several consecutive checks.

    uv run python scripts/runtime/restart_lingnet2_when_idle.py --max-wait 7200
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SERVICE_PATH = '/api/lingnet2/api/runtime/service'
SESSION_PATH = '/api/lingnet2/api/sessions/%s/%s'
TASK_NAME = 'CodeYun-LingNet2'
LOG = Path(os.environ.get('TEMP', '.')) / 'codeyun' / 'lingnet2-launcher-restart.log'
TOKEN = {'value': '', 'at': 0.0}
LAUNCHERS = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*scripts.runtime.run_lingnet2*' } "
             "| ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")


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

    response = httpx.get('http://127.0.0.1:8795' + path, headers={'Authorization': 'Bearer ' + token()},
                         trust_env=False, timeout=120)
    if response.status_code == 401:
        TOKEN['value'] = ''
        response = httpx.get('http://127.0.0.1:8795' + path, headers={'Authorization': 'Bearer ' + token()},
                             trust_env=False, timeout=120)
    response.raise_for_status()
    return response.json()


def powershell(script: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ['powershell', '-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden', '-Command', script],
        cwd=ROOT, capture_output=True, text=True, timeout=180,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )


def port_owner():
    result = powershell("(Get-NetTCPConnection -LocalPort 8795 -State Listen -ErrorAction SilentlyContinue | "
                        "Select-Object -First 1).OwningProcess")
    value = (result.stdout or '').strip().splitlines()
    return int(value[-1]) if value and value[-1].isdigit() else None


def stop_launcher(expected_pid) -> bool:
    """Stop the task and every leftover launcher so no old-code process can take the lock."""
    stopped = powershell(f'Stop-ScheduledTask -TaskName {TASK_NAME} -ErrorAction Stop')
    if stopped.returncode != 0:
        log(f'Stop-ScheduledTask failed: {stopped.stderr.strip()}')
    powershell(LAUNCHERS)
    if expected_pid:
        powershell(f'taskkill /F /T /PID {int(expected_pid)}')
    for _ in range(20):
        owner = port_owner()
        if owner is None:
            return True
        powershell(f'taskkill /F /T /PID {owner}')
        time.sleep(1)
    return port_owner() is None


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


def restart(expected_pid) -> int:
    log(f'Service idle; restarting scheduled task {TASK_NAME} (pid {expected_pid}).')
    if not stop_launcher(expected_pid):
        log('Port 8795 is still held after stopping launchers; aborting restart.')
        return 1
    for _ in range(20):
        state = (powershell(f'(Get-ScheduledTask -TaskName {TASK_NAME}).State').stdout or '').strip()
        if state and state != 'Running':
            break
        time.sleep(1)
    started = powershell(f'Start-ScheduledTask -TaskName {TASK_NAME} -ErrorAction Stop')
    if started.returncode != 0:
        log(f'Start-ScheduledTask failed: {started.stderr.strip()}')
        return 1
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
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--interval', type=float, default=10.0, help='seconds between idle checks')
    parser.add_argument('--quiet', type=int, default=3, help='consecutive idle checks required before restarting')
    parser.add_argument('--max-wait', type=float, default=7200.0, help='give up after this many seconds')
    parser.add_argument('--verify-session', default='', help='optional ai/id checked for priced messages after restart')
    args = parser.parse_args()

    deadline = time.time() + args.max_wait
    idle = 0
    log('LingNet2 launcher restart queued until no turn is running.')
    while time.time() < deadline:
        try:
            status = get_json(SERVICE_PATH)
        except Exception as error:
            log(f'Service check failed; treating as busy: {error!r}')
            idle = 0
        else:
            busy = int(status.get('activeWork') or 0)
            idle = idle + 1 if busy == 0 else 0
            log(f'activeWork={busy} pid={status.get("pid")} idle_checks={idle}')
            if idle >= args.quiet:
                result = restart(status.get('pid'))
                if result == 0 and args.verify_session:
                    verify_session(args.verify_session)
                return result
        time.sleep(args.interval)
    log('Launcher restart abandoned: the service never became idle.')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())