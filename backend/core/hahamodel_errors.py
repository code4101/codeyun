"""Daily provider-recorded errors, not failed tasks or inferred device counts.

The authenticated /api/log/self type=5 feed includes upstream errors. It cannot
cover client/network errors that never reach the provider, or identify CodeHub
when IP/device metadata is absent. Never infer a device from a shared API key.
Persist only aggregates; raw error messages may contain private request details.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from typing import Callable, Any

from filelock import FileLock

from backend.core.settings import get_settings
from backend.core.hahamodel_usage import fetch_hahamodel_browser_account

HAHAMODEL_ERRORS_TASK_KEY = 'hahamodel_daily_errors'


def classify_error(content: str) -> str:
    """Keep stable low-cardinality categories; never persist arbitrary text."""
    match = re.search(r'status_code[=: ]+(\d{3})', content)
    if match:
        return f'http_{match[1]}'
    text = content.lower()
    for category, terms in (
        ('timeout', ('timeout', 'timed out', '超时')),
        ('rate_limit', ('rate limit', 'too many requests', '限流')),
        ('authentication', ('unauthorized', 'invalid api key', '认证')),
        ('connection', ('connection', 'do request failed', '连接')),
        ('quota', ('quota', '余额', '额度')),
    ):
        if any(term in text for term in terms):
            return category
    return 'other'


def aggregate_error_pages(get: Callable[[str], Any], *, start: dt.datetime, end: dt.datetime) -> list[dict]:
    """Read a closed interval of days, validating every page and exact count.

    Server timestamps are inclusive, so query [start, end - 1 second]. Provider
    log IDs are presentation IDs and cannot be used for deduplication. Replace
    completed days atomically instead. Failure never turns missing data to zero.
    """
    days = {}
    day = start
    while day < end:
        days[day.date().isoformat()] = {'date': day.date().isoformat(), 'total': 0, 'categories': {}, 'keys': {}}
        day += dt.timedelta(days=1)
    size, page, received, expected = 100, 1, 0, None
    while True:
        data = get(f'/api/log/self/?type=5&p={page}&size={size}'
                   f'&start_timestamp={int(start.timestamp())}&end_timestamp={int(end.timestamp()) - 1}')
        if not isinstance(data, dict) or not isinstance(data.get('items'), list):
            raise ValueError('错误日志分页格式无效')
        if int(data.get('page', page)) != page:
            raise ValueError('错误日志页码无效')
        total = int(data['total'])
        if expected is not None and total != expected:
            raise ValueError('错误日志总数变化，稍后重试')
        expected = total
        rows = data['items']
        if not rows and received < total:
            raise ValueError('错误日志分页不完整')
        for row in rows:
            stamp = int(row['created_at'])
            if row.get('type') != 5 or not start.timestamp() <= stamp < end.timestamp():
                raise ValueError('错误日志筛选范围无效')
            record = days[dt.datetime.fromtimestamp(stamp, tz=start.tzinfo).date().isoformat()]
            category = classify_error(str(row.get('content') or ''))
            key = str(row.get('token_name') or '')
            key = key if key in ('claude', 'gpt', 'gemini', 'qwen') else 'other'
            record['total'] += 1
            for field, name in (('categories', category), ('keys', key)):
                record[field][name] = record[field].get(name, 0) + 1
        received += len(rows)
        if received == total:
            break
        if received > total or page >= 1000:
            raise ValueError('错误日志分页计数无效')
        page += 1
    return list(days.values())


def error_history_path():
    return get_settings().data_dir / 'codex' / 'hahamodel_errors.json'


def read_hahamodel_errors() -> dict:
    path = error_history_path()
    if not path.exists():
        return {'days': [], 'observed_at': '', 'error': ''}
    return json.loads(path.read_text(encoding='utf-8'))


def collect_hahamodel_errors(*, now: dt.datetime | None = None) -> dict:
    """At local midnight collect yesterday, catch up missed days, initial 14 days.

    Re-read yesterday for delayed records. All 14 days are validated on first
    collection; subsequent collections preserve earlier aggregates. Lock spans
    fetch+save so retries and manual runs cannot overwrite newer snapshots.
    """
    timezone = dt.timezone(dt.timedelta(hours=8))
    current = (now or dt.datetime.now(timezone)).astimezone(timezone)
    end = current.replace(hour=0, minute=0, second=0, microsecond=0)
    path = error_history_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path.with_suffix('.lock')), timeout=5):
        saved = read_hahamodel_errors()
        days = {row['date']: row for row in saved['days']}
        start = end - dt.timedelta(days=14)
        if days:
            start = max(start, dt.datetime.combine(dt.date.fromisoformat(max(days)), dt.time(), tzinfo=end.tzinfo))
        try:
            result = fetch_hahamodel_browser_account(start=start, end=end, mode='errors')
            fetched = result['error_days']
            if len(fetched) != (end.date() - start.date()).days:
                raise ValueError('每日错误统计不完整')
            days.update({row['date']: row for row in fetched})
            saved = {'days': sorted(days.values(), key=lambda row: row['date']),
                     'observed_at': current.isoformat(), 'error': ''}
        except Exception:
            saved['error'] = 'hahamodel 错误日志采集失败，保留上次统计'
            _save(path, saved)
            raise
        _save(path, saved)
        return saved


def _save(path, payload):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)


def codehub_history_path():
    return get_settings().data_dir / 'codex' / 'codehub_hahamodel_errors.json'


def read_codehub_errors() -> dict:
    path = codehub_history_path()
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'days': [], 'observed_at': '', 'error': ''}


def collect_codehub_errors() -> dict:
    """Pull the paired device's aggregate API; never read remote raw session logs.

    Claude Code final failures are a distinct measurement from provider HTTP
    errors. Persist the device's coverage/attribution alongside its aggregates.
    """
    import requests
    from lingnet.config import ConfigStore
    from urllib.parse import urlsplit, urlunsplit

    path = codehub_history_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path.with_suffix('.lock')), timeout=5):
        saved = read_codehub_errors()
        try:
            peer = ConfigStore(get_settings().data_dir / 'lingnet').peer('CodeHub')
            origin = urlsplit(peer['url'])
            url = urlunsplit((origin.scheme, origin.netloc, '/api/model-usage/hahamodel-errors', '', ''))
            with requests.Session() as http:
                http.trust_env = False
                response = http.get(url, params={'days': 14}, headers={'Authorization': f"Bearer {peer['token']}"},
                                    timeout=60, allow_redirects=False)
            if response.status_code != 200:
                raise ValueError('CodeHub 统计接口不可用')
            data = response.json()
            if data.get('device') != 'codehub' or data.get('source') != 'claude-code-jsonl':
                raise ValueError('CodeHub 统计来源无效')
            days = []
            for row in data['days']:
                dt.date.fromisoformat(row['date'])
                if not isinstance(row['final_errors'], int) or row['final_errors'] < 0:
                    raise ValueError('CodeHub 错误计数无效')
                days.append({key: row[key] for key in ('date', 'requests', 'final_errors', 'retries',
                                                       'by_status', 'by_kind', 'by_entrypoint', 'by_model')})
            saved = {key: data.get(key) for key in ('coverage', 'source', 'provider_attribution')}
            saved.update(days=days, observed_at=dt.datetime.now().astimezone().isoformat(), error='')
        except Exception:
            saved['error'] = 'CodeHub 错误统计采集失败，保留上次统计'
            _save(path, saved)
            raise
        _save(path, saved)
        return saved


def collect_hahamodel_daily_errors() -> dict:
    """Collect both sources independently. A failure retains the other success."""
    result, errors = {}, []
    for name, collector in (('website', collect_hahamodel_errors), ('codehub', collect_codehub_errors)):
        try:
            result[name] = collector()['observed_at']
        except Exception:
            errors.append(name)
    if errors:
        raise RuntimeError('每日错误统计采集失败：' + ', '.join(errors))
    return result
