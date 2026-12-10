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


def openai_credit_collection_enabled(path: Path | None = None) -> bool:
    """Whether this account may still be sampled from the billing page.

    Disabled accounts keep their measured history read-only: the chart still
    renders stored points, but no scheduled, on-demand or forced path may open
    a billing tab.
    """
    return bool(_read(path or credit_state_path()).get('config', {}).get('collection_enabled', True))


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
                                  collection_enabled: bool = True,
                                  history_until: str = '',
                                  path: Path | None = None) -> None:
    """Set the included API allowance and a verified timezone-aware billing anchor.

    A zero allowance means the subscription includes no API credits. The anchor
    still supplies a calendar boundary when there is no measured history yet.
    """
    anchor = dt.datetime.fromisoformat(renewal_at)
    if anchor.tzinfo is None or anchor.day > 28:
        raise ValueError('续费时间须含时区，重置日须为 1–28 日')
    if not math.isfinite(monthly_allowance) or monthly_allowance < 0:
        raise ValueError('月额度须为非负数')
    cutoff = dt.datetime.fromisoformat(history_until) if history_until else None
    if cutoff and cutoff.tzinfo is None:
        raise ValueError('历史截止时间须含时区')
    path = path or credit_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + '.lock', timeout=30):
        state = _read(path)
        state['config'] = {'monthly_allowance': monthly_allowance,
                           'renewal_at': anchor.astimezone(BEIJING).isoformat(),
                           'organization_id': organization_id,
                           'collection_enabled': bool(collection_enabled),
                           'history_until': cutoff.astimezone(BEIJING).isoformat() if cutoff else ''}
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
    allowance = float(config.get('monthly_allowance') or 0)
    all_points = state.get('points', [])
    if config.get('history_until'):
        cutoff = dt.datetime.fromisoformat(config['history_until'])
        all_points = [p for p in all_points if dt.datetime.fromisoformat(p['at']) <= cutoff]
    grant = state.get('grant', {})
    if allowance > 0:
        start, end = monthly_credit_bounds(now or dt.datetime.now(BEIJING), anchor)
        points = [p for p in all_points if start <= dt.datetime.fromisoformat(p['at']) < end]
        # A new billing cycle starts empty and the next scrape may still be blocked
        # by login. Keep the last complete cycle visible instead of replacing valid
        # history with an error-only card.
        if not points and all_points:
            latest_any = max(all_points, key=lambda p: dt.datetime.fromisoformat(p['at']))
            start, end = monthly_credit_bounds(dt.datetime.fromisoformat(latest_any['at']), anchor)
            points = [p for p in all_points if start <= dt.datetime.fromisoformat(p['at']) < end]
        if grant.get('expires_at') != end.isoformat():
            grant = {}
    else:
        # No included allowance means there is no monthly reset. Keep every
        # measured balance so the card remains a continuous account history.
        points = all_points
        grant = {}
        if points:
            start = dt.datetime.fromisoformat(points[0]['at'])
            end = dt.datetime.fromisoformat(points[-1]['at'])
            if end <= start:
                start = end - dt.timedelta(days=1)
        else:
            start, end = monthly_credit_bounds(now or dt.datetime.now(BEIJING), anchor)
    latest = points[-1] if points else None
    return {'configured': bool(config), 'available': latest is not None,
            'monthly_allowance': allowance,
            'window_start': start.isoformat(), 'window_end': end.isoformat(),
            'balance': latest['value'] if latest else None,
            'grant_amount': grant.get('amount'), 'grant_start': grant.get('start_at', ''),
            'observed_at': latest['at'] if latest else '', 'points': points,
            'last_attempt_at': state.get('last_attempt_at', ''),
            'last_error_at': state.get('last_error_at', ''),
            'error': state.get('last_error', '') if config else '尚未配置 OpenAI API 余额跟踪'}


def record_openai_credit_balance(*, balance: float, observed_at: dt.datetime,
                                 source_id: str, grant: dict | None = None,
                                 path: Path | None = None) -> dict:
    """Record authoritative remaining USD; isolate organization changes."""
    if not math.isfinite(balance):
        raise ValueError('OpenAI API 余额无效')
    path = path or credit_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + '.lock', timeout=30):
        state = _read(path)
        same_source = state.get('source_id') == source_id
        points = state.get('points', []) if same_source else []
        if not same_source:
            state.pop('grant', None)
        stamp = observed_at.astimezone(BEIJING).isoformat()
        points = [p for p in points if p['at'] < stamp][-2400:]
        points.append({'at': stamp, 'value': balance})
        state.update(points=points, source_id=source_id, last_error='', last_error_at='')
        if grant is not None:
            state['grant'] = grant
        _write(path, state)
    return get_openai_credit_usage(now=observed_at, path=path)


def parse_subscription_credits(payload: dict, now: dt.datetime) -> dict:
    """Read only active ChatGPT promotional grants; paid balances stay separate."""
    active = [g for g in payload.get('grants', {}).get('data', [])
              if str(g.get('id', '')).startswith('chatgpt_api_credits_promo_')
              and not g.get('is_scheduled') and not g.get('is_held_for_prepaid_transition')
              and isinstance(g.get('effective_at'), (int, float))
              and isinstance(g.get('expires_at'), (int, float))
              and g['effective_at'] <= now.timestamp() < g['expires_at']]
    if not active:
        raise ValueError('当前组织没有有效的 ChatGPT API 赠送额度')
    amount = sum(float(g['grant_amount']) for g in active)
    balance = sum(float(g['grant_amount']) - float(g['used_amount']) for g in active)
    if not math.isfinite(amount) or not math.isfinite(balance) or amount < 0:
        raise ValueError('API 赠送额度数据无效')
    return {'balance': balance, 'grant': {
        'amount': amount,
        'start_at': dt.datetime.fromtimestamp(min(g['effective_at'] for g in active), BEIJING).isoformat(),
        'expires_at': dt.datetime.fromtimestamp(min(g['expires_at'] for g in active), BEIJING).isoformat(),
    }}


def parse_billing_credit_balance(payload: dict, now: dt.datetime) -> dict:
    """The dashboard's authoritative net balance may be negative.

    Legacy aggregate grants can have null IDs/timestamps. They establish an
    account balance, never an inferred subscription amount or renewal date.
    """
    balance = payload.get('total_available')
    if isinstance(balance, bool) or not isinstance(balance, (int, float)) or not math.isfinite(balance):
        raise ValueError('OpenAI 账单未返回有效的账户余额')
    try:
        grant = parse_subscription_credits(payload, now)['grant']
    except ValueError:
        grant = None
    return {'balance': float(balance), 'grant': grant}


def collect_openai_credit_snapshot(*, force: bool = False, now: dt.datetime | None = None) -> dict:
    """Read the official billing page's credit response through its logged-in DP tab.

    Browser session credentials never leave Chrome. The collector owns a short-lived
    tab and does not change the user's tabs or perform login/payment actions.
    """
    path = credit_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + '.collect.lock', timeout=1):
        state = _read(path)
        config = state.get('config', {})
        if not config:
            return {'payload': {'configured': False}}
        now = (now or dt.datetime.now(BEIJING)).astimezone(BEIJING)
        if not openai_credit_collection_enabled(path) or (not force and float(config.get('monthly_allowance') or 0) <= 0):
            # Disabled accounts are permanently read-only: even an endpoint
            # marked force must not open a billing tab. A zero allowance alone
            # still permits an explicit maintenance refresh.
            payload = get_openai_credit_usage(now=now)
            return {'payload': payload, 'observed_at': payload['observed_at'], 'skipped': True}
        attempted = state.get('last_attempt_at', '')
        if not force and attempted and dt.datetime.fromisoformat(attempted).astimezone(BEIJING).replace(minute=0, second=0, microsecond=0) == now.replace(minute=0, second=0, microsecond=0):
            payload = get_openai_credit_usage(now=now)
            return {'payload': payload, 'observed_at': payload['observed_at'], 'skipped': True}
        state['last_attempt_at'] = now.isoformat()
        _write(path, state)
        tab = None
        temporary = False
        try:
            from DrissionPage import Chromium, ChromiumOptions
            from backend.core.devices.dp_browser import resolve_dp_browser_debug_address
            browser = Chromium(ChromiumOptions(read_file=False)
                               .set_address(resolve_dp_browser_debug_address()).existing_only())
            tabs = browser.get_tabs(url=BILLING_URL)
            tab = tabs[0] if tabs else browser.new_tab('about:blank', background=True)
            temporary = not tabs
            tab.listen.start(targets=['https://api.openai.com/v1/dashboard/billing/credit_grants'])
            if temporary:
                tab.get(BILLING_URL, timeout=30, retry=0)
            else:
                # Same-URL navigation may reuse the document without issuing
                # the balance request. Reload once; do not retry a failed read.
                tab.refresh()
            packet = tab.listen.wait(timeout=25)
            if not packet:
                from urllib.parse import urlsplit
                page = urlsplit(tab.url)
                signed_out = page.hostname in {'auth.openai.com', 'auth0.openai.com'} or page.path.startswith(('/auth/', '/login', '/log-in'))
                if signed_out:
                    raise ValueError('OpenAI 账单跳转到登录页，需恢复 API Platform 登录；保留上次余额')
                raise ValueError('OpenAI 账单页面未返回余额接口响应；保留上次余额，等待下个采集周期')
            if packet.response.status == 401:
                raise ValueError('OpenAI 账单会话已过期，请登录 API Platform 后手动刷新')
            if packet.response.status == 403:
                raise ValueError('OpenAI 账单访问被拒绝，请检查当前组织的账单权限')
            if packet.response.status != 200:
                raise ValueError(f'OpenAI 账单接口返回 HTTP {packet.response.status}，保留缓存，等待下个整点')
            organization = next((str(v) for k, v in packet.request.headers.items()
                                 if k.lower() == 'openai-organization'), '')
            expected = state['config'].get('organization_id', '')
            if not organization or (expected and organization != expected):
                raise ValueError('API 账单组织与配置不一致，请切回已关联订阅的组织')
            parsed = parse_billing_credit_balance(packet.response.body, now)
            record_openai_credit_balance(**parsed, observed_at=now, source_id='account:' + organization)
        except Exception as exc:
            # No raw request exceptions or URLs: those may carry session credentials.
            message = str(exc) if isinstance(exc, ValueError) else f'OpenAI API 额度采集失败（{type(exc).__name__}），保留上次结果'
            with FileLock(str(path) + '.lock', timeout=30):
                state = _read(path)
                state['last_error'] = message
                state['last_error_at'] = now.isoformat()
                # Safe navigation diagnostics make subsequent failures observable
                # without retaining account DOM, authorization or query strings.
                if tab is not None:
                    try:
                        from urllib.parse import urlsplit
                        page = urlsplit(tab.url)
                        state['last_failure_page'] = {'host': page.hostname, 'path': page.path}
                    except Exception:
                        pass
                _write(path, state)
        finally:
            if tab is not None and temporary:
                tab.close()
        payload = get_openai_credit_usage()
        return {'payload': payload, 'observed_at': payload['observed_at']}
