"""OpenAI API credits: measured balances, calendar billing cycles and hourly history.

The subscription allowance is a reference, not a fabricated account balance.
Only successful readings create chart points. Login failure keeps past readings.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
from pathlib import Path

from filelock import FileLock
from backend.core.settings import get_settings

BEIJING = dt.timezone(dt.timedelta(hours=8))
BILLING_URL = 'https://platform.openai.com/settings/organization/billing/overview'


def credit_state_path() -> Path:
    return get_settings().data_dir / 'codex' / 'openai_api_credits.json'


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _write(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(f'.{os.getpid()}.tmp')
    temp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temp, path)


def configure_openai_credit_cycle(*, monthly_allowance: float, renewal_at: str,
                                  organization_id: str = '',
                                  path: Path | None = None) -> None:
    """Set the monthly reference and a verified timezone-aware renewal anchor."""
    anchor = dt.datetime.fromisoformat(renewal_at)
    if anchor.tzinfo is None or anchor.day > 28:
        raise ValueError('续费时间须含时区，重置日须为 1–28 日')
    if not math.isfinite(monthly_allowance) or monthly_allowance <= 0:
        raise ValueError('月额度须为正数')
    path = path or credit_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + '.lock', timeout=30):
        state = _read(path)
        state['config'] = {'monthly_allowance': monthly_allowance,
                           'renewal_at': anchor.astimezone(BEIJING).isoformat(),
                           'organization_id': organization_id}
        _write(path, state)


def monthly_credit_bounds(now: dt.datetime, anchor: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    """Calendar months preserve the actual renewal clock, including year rollover."""
    now = now.astimezone(BEIJING)
    anchor = anchor.astimezone(BEIJING)
    boundary = now.replace(day=anchor.day, hour=anchor.hour, minute=anchor.minute,
                           second=anchor.second, microsecond=0)
    month = boundary.year * 12 + boundary.month - 1
    if now < boundary:
        month -= 1
    year, zero_month = divmod(month, 12)
    start = boundary.replace(year=year, month=zero_month + 1)
    year, zero_month = divmod(month + 1, 12)
    return start, boundary.replace(year=year, month=zero_month + 1)


def get_openai_credit_usage(*, now: dt.datetime | None = None, path: Path | None = None) -> dict:
    state = _read(path or credit_state_path())
    config = state.get('config', {})
    anchor = dt.datetime.fromisoformat(config.get('renewal_at', '2000-01-08T00:00:00+08:00'))
    start, end = monthly_credit_bounds(now or dt.datetime.now(BEIJING), anchor)
    points = [p for p in state.get('points', [])
              if start <= dt.datetime.fromisoformat(p['at']) < end]
    latest = points[-1] if points else None
    grant = state.get('grant', {})
    if grant.get('expires_at') != end.isoformat():
        grant = {}
    return {'configured': bool(config), 'available': latest is not None,
            'monthly_allowance': config.get('monthly_allowance', 200),
            'window_start': start.isoformat(), 'window_end': end.isoformat(),
            'balance': latest['value'] if latest else None,
            'grant_amount': grant.get('amount'), 'grant_start': grant.get('start_at', ''),
            'observed_at': latest['at'] if latest else '', 'points': points,
            'error': state.get('last_error', '') if config else '尚未配置 OpenAI API 月度额度'}


def record_openai_credit_balance(*, balance: float, observed_at: dt.datetime,
                                 source_id: str, grant: dict | None = None,
                                 path: Path | None = None) -> dict:
    """Record authoritative remaining USD; isolate organization changes."""
    if not math.isfinite(balance) or balance < 0:
        raise ValueError('OpenAI API 余额无效')
    path = path or credit_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + '.lock', timeout=30):
        state = _read(path)
        points = state.get('points', []) if state.get('source_id') == source_id else []
        stamp = observed_at.astimezone(BEIJING).isoformat()
        points = [p for p in points if p['at'] < stamp][-2400:]
        points.append({'at': stamp, 'value': balance})
        state.update(points=points, source_id=source_id, last_error='')
        if grant is not None:
            state['grant'] = grant
        _write(path, state)
    return get_openai_credit_usage(now=observed_at, path=path)


def parse_subscription_credits(payload: dict, now: dt.datetime) -> dict:
    """Read only active ChatGPT promotional grants; paid balances stay separate."""
    active = [g for g in payload.get('grants', {}).get('data', [])
              if str(g.get('id', '')).startswith('chatgpt_api_credits_promo_')
              and not g.get('is_scheduled') and not g.get('is_held_for_prepaid_transition')
              and g['effective_at'] <= now.timestamp() < g['expires_at']]
    if not active:
        raise ValueError('当前组织没有有效的 ChatGPT API 赠送额度')
    amount = sum(float(g['grant_amount']) for g in active)
    balance = sum(float(g['grant_amount']) - float(g['used_amount']) for g in active)
    if not math.isfinite(amount) or not math.isfinite(balance) or amount < 0 or balance < 0:
        raise ValueError('API 赠送额度数据无效')
    return {'balance': balance, 'grant': {
        'amount': amount,
        'start_at': dt.datetime.fromtimestamp(min(g['effective_at'] for g in active), BEIJING).isoformat(),
        'expires_at': dt.datetime.fromtimestamp(min(g['expires_at'] for g in active), BEIJING).isoformat(),
    }}


def collect_openai_credit_snapshot() -> dict:
    """Read the official billing page's credit response through its logged-in DP tab.

    Browser session credentials never leave Chrome. The collector owns a short-lived
    tab and does not change the user's tabs or perform login/payment actions.
    """
    path = credit_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + '.collect.lock', timeout=1):
        state = _read(path)
        if not state.get('config'):
            return {'payload': {'configured': False}}
        now = dt.datetime.now(BEIJING)
        tab = None
        try:
            from DrissionPage import Chromium, ChromiumOptions
            from backend.core.dp_browser import resolve_dp_browser_debug_address
            browser = Chromium(ChromiumOptions(read_file=False)
                               .set_address(resolve_dp_browser_debug_address()).existing_only())
            tab = browser.new_tab('about:blank', background=True)
            tab.listen.start(targets=['https://api.openai.com/v1/dashboard/billing/credit_grants'])
            tab.get(BILLING_URL, timeout=30)
            packet = tab.listen.wait(timeout=25)
            if not packet or packet.response.status != 200:
                raise ValueError('OpenAI 账单登录态不可用，请在 Chrome 登录 API Platform 后刷新')
            organization = next((str(v) for k, v in packet.request.headers.items()
                                 if k.lower() == 'openai-organization'), '')
            expected = state['config'].get('organization_id', '')
            if not organization or (expected and organization != expected):
                raise ValueError('API 账单组织与配置不一致，请切回已关联订阅的组织')
            parsed = parse_subscription_credits(packet.response.body, now)
            record_openai_credit_balance(**parsed, observed_at=now, source_id=organization)
        except Exception as exc:
            # No raw request exceptions or URLs: those may carry session credentials.
            message = str(exc) if isinstance(exc, ValueError) else 'OpenAI API 额度采集失败，请检查 Chrome 登录状态'
            with FileLock(str(path) + '.lock', timeout=30):
                state = _read(path)
                state['last_error'] = message
                _write(path, state)
        finally:
            if tab is not None:
                tab.close()
        payload = get_openai_credit_usage()
        return {'payload': payload, 'observed_at': payload['observed_at']}
