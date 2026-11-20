"""Daily provider-recorded errors, not failed tasks or inferred device counts.

The authenticated /api/log/self feed includes explicit errors (type=5) and
stream failures inside billed requests (type=2, other.stream_status). It cannot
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
from backend.core.ai.providers.hahamodel_usage import fetch_hahamodel_browser_account

HAHAMODEL_ERRORS_TASK_KEY = 'hahamodel_daily_errors'
ERRORS_SCHEMA_VERSION = 2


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


def stream_error_category(row: dict) -> str | None:
    """Billed streams can fail after headers/tokens; type=5 alone misses them."""
    other = row.get('other') or {}
    if isinstance(other, str):
        other = json.loads(other)
    status = other.get('stream_status') or {}
    if status.get('status') != 'error' and status.get('response_status') != 'failed':
        return None
    # The provider records client cancellation here rather than as HTTP 499.
    if status.get('end_reason') == 'client_gone':
        return 'http_499'
    return classify_error(str(status.get('end_error') or ''))


def aggregate_error_pages(get: Callable[[str], Any], *, start: dt.datetime, end: dt.datetime,
                          get_many: Callable[[list[str]], list[Any]] | None = None) -> list[dict]:
    """Read a closed interval of days, validating every page and exact count.

    Server timestamps are inclusive, so query [start, end - 1 second]. Provider
    log IDs are presentation IDs. Deduplicate error records by real request_id,
    preferring a stream's final outcome when both log types describe it. A retry
    with a new request_id counts separately, even if it later succeeds. Rows
    without request IDs remain separate. Failure never becomes a zero snapshot.
    """
    days = {}
    day = start
    while day < end:
        days[day.date().isoformat()] = {'date': day.date().isoformat(), 'total': 0, 'categories': {}, 'keys': {}}
        day += dt.timedelta(days=1)
    size, received, expected = 100, 0, None
    events = {}

    def path(page):
        return (f'/api/log/self/?type=0&p={page}&size={size}'
                f'&start_timestamp={int(start.timestamp())}&end_timestamp={int(end.timestamp()) - 1}')

    def consume(data, page):
        nonlocal received, expected
        if not isinstance(data, dict) or not isinstance(data.get('items'), list):
            raise ValueError('错误日志分页格式无效')
        if int(data.get('page', page)) != page:
            raise ValueError('错误日志页码无效')
        total = int(data['total'])
        if expected is not None and total != expected:
            raise ValueError('错误日志总数变化，稍后重试')
        expected = total
        rows = data['items']
        if len(rows) != min(size, max(0, total - (page - 1) * size)):
            raise ValueError('错误日志分页不完整')
        for index, row in enumerate(rows):
            stamp = int(row['created_at'])
            if not start.timestamp() <= stamp < end.timestamp():
                raise ValueError('错误日志筛选范围无效')
            kind = row.get('type')
            category = (classify_error(str(row.get('content') or '')) if kind == 5
                        else stream_error_category(row) if kind == 2 else None)
            if category is None:
                continue
            identity = str(row.get('request_id') or f'row:{page}:{index}')
            if identity not in events or kind == 2:
                events[identity] = (row, category)
        received += len(rows)

    consume(get(path(1)), 1)
    pages = (expected + size - 1) // size
    if pages > 1000:
        raise ValueError('错误日志分页计数无效')
    for first in range(2, pages + 1, 4):
        batch = list(range(first, min(first + 4, pages + 1)))
        responses = get_many([path(page) for page in batch]) if get_many else [get(path(page)) for page in batch]
        if len(responses) != len(batch):
            raise ValueError('错误日志分页不完整')
        for page, data in zip(batch, responses):
            consume(data, page)
    if received != expected:
        raise ValueError('错误日志分页计数无效')
    for row, category in events.values():
        record = days[dt.datetime.fromtimestamp(int(row['created_at']), tz=start.tzinfo).date().isoformat()]
        key = str(row.get('token_name') or '')
        key = key if key in ('claude', 'gpt', 'gemini', 'qwen') else 'other'
        record['total'] += 1
        for field, name in (('categories', category), ('keys', key)):
            record[field][name] = record[field].get(name, 0) + 1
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

    Re-read yesterday for delayed records. Backfills work newest day first and
    checkpoint each validated day. A later failure resumes from that day rather
    than discarding a large scan or leaving yesterday's obsolete zero in place.
    Lock spans fetch+save so simultaneous retries cannot overwrite checkpoints.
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
        migrating = saved.get('schema_version') != ERRORS_SCHEMA_VERSION
        versions = saved.get('completed_versions', {})
        if days and not migrating:
            start = max(start, dt.datetime.combine(dt.date.fromisoformat(max(days)), dt.time(), tzinfo=end.tzinfo))
        try:
            for offset in range(1, (end.date() - start.date()).days + 1):
                day = end - dt.timedelta(days=offset)
                date = day.date().isoformat()
                if migrating and versions.get(date) == ERRORS_SCHEMA_VERSION:
                    continue
                result = fetch_hahamodel_browser_account(start=day, end=day + dt.timedelta(days=1), mode='errors')
                fetched = result['error_days']
                if len(fetched) != 1 or fetched[0]['date'] != date:
                    raise ValueError('每日错误统计不完整')
                days[date] = fetched[0]
                versions[date] = ERRORS_SCHEMA_VERSION
                saved.update(source='provider-request-logs', completed_versions=versions,
                             days=sorted(days.values(), key=lambda row: row['date']),
                             observed_at=current.isoformat(), error='')
                _save(path, saved)
            saved['schema_version'] = ERRORS_SCHEMA_VERSION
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

    Device-observed request errors include recorded retries and failures from
    every turn. They may overlap provider logs, so never add the two sources.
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
                counts = row.get('error_categories')
                total = row.get('error_total')
                if row.get('covered') is False and total is None:
                    continue
                if (not isinstance(total, int) or total < 0 or not isinstance(counts, dict)
                        or any(not isinstance(value, int) or value < 0 for value in counts.values())
                        or sum(counts.values()) != total):
                    raise ValueError('CodeHub 错误计数无效')
                days.append({key: row[key] for key in ('date', 'requests', 'final_errors', 'retries',
                                                       'by_status', 'by_kind', 'by_entrypoint', 'by_model',
                                                       'error_total', 'error_categories')})
            saved = {key: data.get(key) for key in ('coverage', 'source', 'provider_attribution')}
            saved.update(days=days, observed_at=dt.datetime.now().astimezone().isoformat(), error='')
        except Exception:
            saved['error'] = 'CodeHub 错误统计采集失败，保留上次统计'
            _save(path, saved)
            raise
        _save(path, saved)
        return saved


def collect_hahamodel_daily_errors() -> dict:
    """Collect both error sources independently; one failure preserves the other."""
    result, failed = {}, []
    for name, collector in (('website', collect_hahamodel_errors), ('codehub', collect_codehub_errors)):
        try:
            result[name] = collector()['observed_at']
        except Exception:
            failed.append(name)
    if failed:
        raise RuntimeError('每日错误统计采集失败：' + ', '.join(failed))
    return result
