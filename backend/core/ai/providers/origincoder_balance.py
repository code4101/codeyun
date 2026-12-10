"""Read the USD wallet balance used by OriginCoder's key usage page."""
from __future__ import annotations

import json
import datetime as dt
import math
import os
from pathlib import Path
from urllib.parse import urlsplit

import requests
from filelock import FileLock

from backend.core.ai.providers.balances import (
    get_provider_balance_snapshot_path,
    record_balance,
    record_balance_error,
    read_recorded_balance,
)
from backend.core.settings import get_settings

PROVIDER_ID = "origincoder"
ORIGINCODER_BALANCE_TASK_KEY = "origincoder_daily_balance"
ORIGINCODER_BALANCE_JOB_TYPE = "ai.origincoder-balance"
ORIGINCODER_BALANCE_TIME = "00:00"
BEIJING = dt.timezone(dt.timedelta(hours=8))
# The chart treats the annual budget as 50 $200 planning weeks and may go below
# zero while the provider wallet is still usable. The wallet itself is not
# reset weekly. Those constants are only defaults; the persisted budget file
# below owns the values actually drawn.
ORIGINCODER_ANNUAL_BUDGET = 10_000.0
ORIGINCODER_WEEKLY_ALLOWANCE = 200.0
# Week 1 starts on a Monday. Each completed week releases one weekly allowance
# from the total, so the display denominator runs 10,000, 9,800, 9,600, ...
# and never below zero.
ORIGINCODER_FIRST_WEEK_START = dt.datetime.fromisoformat('2026-11-23T00:00:00+08:00')


def get_origincoder_budget_path() -> Path:
    return get_settings().data_dir / 'codex' / 'origincoder_budget.json'


def read_origincoder_budget(path: Path | None = None) -> dict:
    """Planning budget in force; an invalid persisted field falls back to default.

    ``first_week_start`` anchors week 1 and is always a Beijing Monday 00:00 so
    the denominator steps once per chart week.
    """
    annual, weekly = ORIGINCODER_ANNUAL_BUDGET, ORIGINCODER_WEEKLY_ALLOWANCE
    anchor = ORIGINCODER_FIRST_WEEK_START
    try:
        saved = json.loads((path or get_origincoder_budget_path()).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        saved = {}
    if isinstance(saved, dict):
        for key, current in (('annual_budget', annual), ('weekly_allowance', weekly)):
            try:
                value = float(saved.get(key))
            except (TypeError, ValueError):
                continue
            if math.isfinite(value) and value > 0:
                if key == 'annual_budget':
                    annual = value
                else:
                    weekly = value
        try:
            value = dt.datetime.fromisoformat(str(saved.get('first_week_start') or ''))
            if value.tzinfo is not None:
                anchor = value.astimezone(BEIJING)
        except ValueError:
            pass
    return {'annual_budget': annual, 'weekly_allowance': min(weekly, annual),
            'first_week_start': anchor}


def configure_origincoder_budget(*, annual_budget: float, weekly_allowance: float,
                                 first_week_start: str, path: Path | None = None) -> dict:
    """Persist the planning rule behind the total-remaining denominator.

    The denominator is ``annual_budget - weekly_allowance * completed weeks``
    (floored at zero) for the Monday week being drawn. Measured wallet balances
    never move it; only changing this configuration does.
    """
    if not math.isfinite(annual_budget) or annual_budget <= 0:
        raise ValueError('年度预算须为正数')
    if not math.isfinite(weekly_allowance) or weekly_allowance <= 0:
        raise ValueError('每周额度须为正数')
    if weekly_allowance > annual_budget:
        raise ValueError('每周额度不能超过年度预算')
    anchor = dt.datetime.fromisoformat(first_week_start)
    if anchor.tzinfo is None:
        raise ValueError('起始周须含时区')
    anchor = anchor.astimezone(BEIJING)
    if anchor.weekday() != 0 or (anchor.hour, anchor.minute, anchor.second) != (0, 0, 0):
        raise ValueError('起始周须为北京时间周一 00:00')
    target = path or get_origincoder_budget_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(target) + '.lock', timeout=20):
        temporary = target.with_suffix('.tmp')
        temporary.write_text(json.dumps({'annual_budget': annual_budget,
                                         'weekly_allowance': weekly_allowance,
                                         'first_week_start': anchor.isoformat()},
                                        ensure_ascii=False, indent=2), encoding='utf-8')
        temporary.replace(target)
    return read_origincoder_budget(target)


def weekly_total_budget(week_start: dt.datetime, *, budget: dict | None = None) -> float:
    """Wallet-backed total for the planning week that starts at week_start."""
    budget = budget or read_origincoder_budget()
    anchor = budget['first_week_start']
    zone = anchor.tzinfo
    start = week_start if week_start.tzinfo else week_start.replace(tzinfo=zone)
    week_number = max(1, (start.astimezone(zone) - anchor).days // 7 + 1)
    return round(max(0.0, budget['annual_budget'] - budget['weekly_allowance'] * (week_number - 1)), 2)


def get_origincoder_history_path() -> Path:
    return get_provider_balance_snapshot_path().with_name('origincoder_balance_history.json')


def read_origincoder_balance_history() -> list[dict]:
    """Measured dollar balances only; no invented points at quota resets."""
    try:
        rows = json.loads(get_origincoder_history_path().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return [row for row in rows if isinstance(row, dict)
            and type(row.get('observed_at')) in (int, float)
            and type(row.get('balance')) in (int, float)
            and math.isfinite(row['observed_at']) and math.isfinite(row['balance'])] if isinstance(rows, list) else []


def record_origincoder_balance(balance: float, observed_at: int) -> None:
    """Bounded, atomic history, separate from the shared latest-provider cache."""
    path = get_origincoder_history_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path.with_suffix('.lock')), timeout=20):
        cutoff = observed_at - 400 * 86400
        rows = {row['observed_at']: row for row in read_origincoder_balance_history()
                if row['observed_at'] >= cutoff}
        rows[observed_at] = dict(observed_at=observed_at, balance=balance)
        ordered = sorted(rows.values(), key=lambda row: row['observed_at'])[-4096:]
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps(ordered, ensure_ascii=False), encoding='utf-8')
        temporary.replace(path)


def build_origincoder_weekly_window(samples: list[dict], *, now: dt.datetime | None = None) -> dict:
    """Current Monday-to-Monday cycle in Beijing time, containing real samples.

    The fixed reference allowance is supplied separately by the account policy;
    measured balances never define its slope. Old-week readings stay out of the
    new cycle even when the first Monday probe has not succeeded yet.
    """
    zone = dt.timezone(dt.timedelta(hours=8))
    current = now or dt.datetime.now(zone)
    if current.tzinfo is None:
        current = current.replace(tzinfo=zone)
    current = current.astimezone(zone)
    start = (current - dt.timedelta(days=current.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + dt.timedelta(days=7)
    points = [dict(at=dt.datetime.fromtimestamp(row['observed_at'], zone).isoformat(), value=row['balance'])
              for row in sorted(samples, key=lambda row: row['observed_at'])
              if start.timestamp() <= row['observed_at'] <= current.timestamp()]
    return dict(window_start=start.isoformat(), window_end=end.isoformat(), points=points)


def weekly_budget_points(samples: list[dict], window: dict, *, allowance: float | None = None) -> list[dict]:
    """Convert measured wallet balances into this week's remaining budget.

    Only the wallet drop inside this week counts. A previous week's drop must
    not make Monday open below the full allowance. The boundary is estimated
    from the surrounding samples because the daily probe runs just after
    midnight rather than exactly at it. Wallet top-ups are not negative spend.
    """
    allowance = ORIGINCODER_WEEKLY_ALLOWANCE if allowance is None else allowance
    start = dt.datetime.fromisoformat(window['window_start'])
    raw_points = sorted(window['points'], key=lambda point: point['at'])
    if not raw_points:
        return []
    prior = max(
        (row for row in samples if row['observed_at'] < start.timestamp()),
        key=lambda row: row['observed_at'],
        default=None,
    )
    previous = prior
    previous_at = dt.datetime.fromtimestamp(prior['observed_at'], start.tzinfo) if prior else None
    spent = 0.0
    points: list[dict] = []
    for raw in raw_points:
        at = dt.datetime.fromisoformat(raw['at'])
        if previous is not None and previous_at is not None:
            drop = max(0.0, float(previous['balance']) - float(raw['value']))
            if previous_at < start:
                gap = (at - previous_at).total_seconds()
                share = (at - start).total_seconds() / gap if gap > 0 else 0.0
                spent += drop * min(1.0, max(0.0, share))
            else:
                spent += drop
        points.append(dict(at=raw['at'], value=round(allowance - spent, 2)))
        previous = dict(observed_at=int(at.timestamp()), balance=raw['value'])
        previous_at = at
    return points


def previous_week_budget_points(samples: list[dict], *, current_start: dt.datetime,
                                allowance: float | None = None,
                                annual_budget: float | None = None) -> list[dict]:
    """Estimate the first chart week from the wallet grant and later balances.

    The wallet was funded with the annual budget shortly before its first
    recorded Monday. Without samples in the earlier week, seed that Monday at
    the grant amount and apply every measured drop that followed. Split the
    final segment proportionally at midnight so the estimate meets the current
    week's first reading instead of inventing an unrelated endpoint.
    """
    allowance = ORIGINCODER_WEEKLY_ALLOWANCE if allowance is None else allowance
    annual_budget = ORIGINCODER_ANNUAL_BUDGET if annual_budget is None else annual_budget
    start = current_start - dt.timedelta(days=7)
    end = current_start
    ordered = sorted(samples, key=lambda row: row['observed_at'])
    within = [row for row in ordered if start.timestamp() <= row['observed_at'] < end.timestamp()]
    prior = max((row for row in ordered if row['observed_at'] < start.timestamp()),
                key=lambda row: row['observed_at'], default=None)
    if prior is None and (not within or within[0]['observed_at'] != int(start.timestamp())):
        seed = dict(observed_at=int(start.timestamp()), balance=annual_budget)
        within.insert(0, seed)
        samples = [seed, *samples]
    window = {
        'window_start': start.isoformat(),
        'window_end': end.isoformat(),
        'points': [dict(at=dt.datetime.fromtimestamp(row['observed_at'], start.tzinfo).isoformat(),
                        value=row['balance']) for row in within],
    }
    points = weekly_budget_points(samples, window, allowance=allowance)
    if not points:
        points = [dict(at=start.isoformat(), value=round(allowance, 2))]
    elif points[0]['at'] != start.isoformat():
        points.insert(0, dict(at=start.isoformat(), value=round(allowance, 2)))
    last = within[-1] if within else prior
    after = min((row for row in ordered if row['observed_at'] >= end.timestamp()),
                key=lambda row: row['observed_at'], default=None)
    if last is not None and after is not None and after['observed_at'] > last['observed_at']:
        last_value = points[-1]['value']
        drop = max(0.0, float(last['balance']) - float(after['balance']))
        span = after['observed_at'] - last['observed_at']
        share = (end.timestamp() - last['observed_at']) / span if span > 0 else 0.0
        end_value = last_value - drop * min(1.0, max(0.0, share))
    else:
        end_value = points[-1]['value']
    if points[-1]['at'] == end.isoformat():
        points[-1]['value'] = round(end_value, 2)
    else:
        points.append(dict(at=end.isoformat(), value=round(end_value, 2)))
    return points


def get_origincoder_balance_snapshot(*, now: dt.datetime | None = None) -> dict:
    """Cached balance plus the current weekly plot; GET never calls the provider.

    Include the existing shared snapshot as a measured point so the first chart
    is available immediately, even before the historical collector next runs.
    A previous-week observation cannot leak into the current week's curve.
    """
    entry = read_recorded_balance(PROVIDER_ID)
    samples = {row['observed_at']: row for row in read_origincoder_balance_history()}
    try:
        balance = float(str(entry.get('text', '')).removeprefix('$').replace(',', ''))
        observed_at = int(entry.get('observed_at', 0))
        if observed_at > 0 and math.isfinite(balance):
            samples[observed_at] = dict(observed_at=observed_at, balance=balance)
    except (TypeError, ValueError):
        pass
    sample_rows = list(samples.values())
    budget = read_origincoder_budget()
    window = build_origincoder_weekly_window(sample_rows, now=now)
    window['points'] = weekly_budget_points(sample_rows, window, allowance=budget['weekly_allowance'])
    if window['points'] and window['points'][0]['at'] != window['window_start']:
        # The opening budget is fixed; we only estimate the change up to the
        # first sample, without fabricating any intermediate measurements.
        window['points'].insert(0, dict(at=window['window_start'], value=round(budget['weekly_allowance'], 2)))
    window['previous_points'] = previous_week_budget_points(
        sample_rows, current_start=dt.datetime.fromisoformat(window['window_start']),
        allowance=budget['weekly_allowance'], annual_budget=budget['annual_budget'])
    return {**entry, 'weekly_allowance': budget['weekly_allowance'],
            'annual_budget': budget['annual_budget'],
            'first_week_start': budget['first_week_start'].isoformat(),
            'planning_weeks': round(budget['annual_budget'] / budget['weekly_allowance'], 2),
            'total_budget': weekly_total_budget(dt.datetime.fromisoformat(window['window_start']),
                                                budget=budget),
            'weekly_window': window}


def resolve_origincoder_key() -> str:
    key = os.getenv("ORIGINCODER_API_KEY", "").strip()
    if key:
        return key

    # Re-read the active Claude Code configuration on every check. A switch
    # to another gateway must never send its credentials to OriginCoder.
    path = Path.home() / ".claude" / "settings.json"
    try:
        settings = json.loads(path.read_text(encoding="utf-8-sig"))
        env = settings.get("env") or {}
        base = urlsplit(env.get("ANTHROPIC_BASE_URL") or "")
        if base.scheme == "https" and base.hostname == "origincoder.com":
            return str(env.get("ANTHROPIC_AUTH_TOKEN") or env.get("ANTHROPIC_API_KEY") or "").strip()
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return ""


def read_origincoder_balance(api_key: str) -> float:
    try:
        response = requests.get(
            "https://origincoder.com/v1/usage",
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            timeout=15,
            allow_redirects=False,
        )
    except requests.RequestException:
        raise ValueError("OriginCoder 余额查询连接失败") from None
    if response.status_code != 200:
        raise ValueError(f"OriginCoder 余额查询失败（HTTP {response.status_code}）")
    try:
        payload = response.json()
        balance = payload.get("balance")
        if payload.get("isValid") is not False and payload.get("unit") == "USD" and (
            type(balance) in (float, int) and math.isfinite(balance)
        ):
            return float(balance)
    except (ValueError, AttributeError, OverflowError):
        pass
    raise ValueError("OriginCoder 未返回有效的美元钱包余额，请检查 Key 的计费类型")


def collect_origincoder_balance() -> dict:
    path = get_provider_balance_snapshot_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # The manual refresh and the daily worker share this lock across processes.
    with FileLock(str(path.with_name("origincoder.collect.lock")), timeout=20):
        try:
            key = resolve_origincoder_key()
            if not key:
                raise ValueError("未找到 OriginCoder API Key，请检查 Claude Code 配置或 ORIGINCODER_API_KEY")
            balance = read_origincoder_balance(key)
        except ValueError as exc:
            record_balance_error(PROVIDER_ID, str(exc))
            return get_origincoder_balance_snapshot()
        previous = read_recorded_balance(PROVIDER_ID)
        try:
            previous_balance = float(str(previous.get('text', '')).removeprefix('$').replace(',', ''))
            previous_at = int(previous.get('observed_at', 0))
            if math.isfinite(previous_balance) and previous_at > 0:
                record_origincoder_balance(previous_balance, previous_at)
        except (ValueError, TypeError):
            pass
        entry = record_balance(PROVIDER_ID, f"${balance:.2f}", low=balance < 1)
        record_origincoder_balance(balance, entry['observed_at'])
        return get_origincoder_balance_snapshot()
