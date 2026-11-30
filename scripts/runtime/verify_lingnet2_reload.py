"""Verify the staged LingNet2 bundle and supplier menu after an idle launcher reload.

The production launcher serves this session, so it can only be replaced after the
current turn drains. Start this script before ending the turn; it waits for the new
process, then checks the public mount instead of trusting the staged files alone.
"""
from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

LOG = Path(os.environ.get('TEMP', '.')) / 'codeyun' / 'lingnet2-post-reload.log'
ORIGIN = 'http://127.0.0.1:8795'
SERVICE = '/api/lingnet2/api/runtime/service'
OVERVIEW = '/api/lingnet2/api/overview'
WEB = '/api/lingnet2/'


def log(message: str) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open('a', encoding='utf-8') as output:
        output.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")} {message}\n')


def token() -> str:
    from backend.core.access.auth import create_local_owner_session

    return create_local_owner_session(username='code4101', expires_minutes=5)['access_token']


def get(path: str):
    import httpx
    response = httpx.get(ORIGIN + path, headers={'Authorization': 'Bearer ' + token()}, trust_env=False, timeout=120)
    response.raise_for_status()
    return response


def get_json(path: str):
    return get(path).json()


def check_suppliers() -> bool:
    rows = get_json(OVERVIEW).get('runtimeSuppliers') or {}
    labels = {ai: [(item.get('id'), item.get('label')) for item in items] for ai, items in rows.items()}
    log(f'Suppliers: {labels}')
    ok = True
    codex = labels.get('codex') or []
    if not codex or codex[0][0] != '@combination':
        log('FAIL codex does not start with 组合供应')
        ok = False
    if (None, 'ChatGPT 账号') not in codex:
        log('FAIL codex is missing the ChatGPT 账号 channel')
        ok = False
    if any(label in ('运行器默认供应', '默认供应') for _, label in codex):
        log('FAIL codex still exposes a runner-default channel')
        ok = False
    for ai in ('claude-code', 'dsh'):
        if any(item_id is None for item_id, _ in labels.get(ai) or []):
            log(f'FAIL {ai} exposes an unsealed primary channel')
            ok = False
    return ok


def check_price(reference: str) -> bool:
    ai, session = reference.split('/', 1)
    data = get_json(f'/api/lingnet2/api/sessions/{ai}/{session}')
    priced, usd, models = 0, 0.0, set()
    for message in data.get('messages') or []:
        usage = message.get('usage') or {}
        cost = usage.get('estimatedCost')
        model = message.get('model') or ''
        if model.startswith('deepseek'):
            models.add(model)
        if cost and isinstance(cost.get('usd'), (int, float)):
            priced += 1
            usd += cost['usd']
    log(f'Price: models={sorted(models)} priced={priced} usd={round(usd, 10)}')
    return priced > 0 and usd > 0


def wait_for_pid(previous: int, timeout: float) -> dict | None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            status = get_json(SERVICE)
        except Exception:
            time.sleep(3)
            continue
        if status.get('pid') != previous:
            log(f'Launcher replaced: pid={status.get("pid")} restartRequestedAt={status.get("restartRequestedAt")}')
            return status
        time.sleep(3)
    log('FAIL launcher did not reload before the deadline')
    return None


def page_ready(asset: str) -> bool:
    for _ in range(30):
        try:
            if asset in get(WEB).text:
                return True
        except Exception:
            pass
        time.sleep(2)
    return False


def public_page_ready(asset: str) -> bool:
    import httpx
    try:
        response = httpx.get('https://code4101.com/api/lingnet2/', trust_env=False, timeout=30)
        return response.is_success and asset in response.text
    except Exception:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expected-pid', type=int, required=True)
    parser.add_argument('--expect-asset', default='')
    parser.add_argument('--verify-session', default='')
    parser.add_argument('--timeout', type=float, default=3600)
    args = parser.parse_args()
    pid = args.expected_pid
    for attempt in range(2):
        status = wait_for_pid(pid, args.timeout)
        if status is None:
            return 1
        pid = status['pid']
        web = page_ready(args.expect_asset)
        log(f'Public web asset ready: {public_page_ready(args.expect_asset)}')
        try:
            menu = check_suppliers()
            price = check_price(args.verify_session) if args.verify_session else True
        except Exception as error:
            log(f'Check failed: {error!r}')
            menu = price = False
        if web and menu and price:
            log(f'PASS asset={args.expect_asset or "any"} service={status}')
            return 0
        if attempt:
            log(f'FAIL asset={web} menu={menu} price={price}')
            return 1
        # A node-only replacement keeps the launcher's old environment and web mount.
        # Ask the same launcher to drain and reload the host settings once more.
        try:
            from backend.core.runtime.lingnet_cutover import request_live_node_launcher_reload
            request_live_node_launcher_reload()
            log('Requested a full launcher reload to apply the staged web bundle')
        except RuntimeError as error:
            log(f'Launcher reload already pending or unavailable: {error}')
        time.sleep(3)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
