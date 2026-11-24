"""通用参考汇率：一份 ECB 同日快照，每周更新；读取不访问外网。

公共入口 get_exchange_rates / convert_currency / refresh_exchange_rates。
缓存仅保留当前快照，失败保留最后有效值；缓存日期、采集时间、来源和过期状态随数据返回。
"""
from __future__ import annotations

import json
import math
import os
import tempfile
import time
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Callable

import requests
from filelock import FileLock, Timeout

SOURCE = 'https://api.frankfurter.dev/v2/providers/ecb/rates?base=USD'
WEEK = 7 * 86400
RETRY = 86400
TASK_KEY = 'exchange_rates_refresh'
JOB_TYPE = 'reference.exchange-rates-refresh'


class ExchangeRateUnavailable(RuntimeError):
    pass


def fetch_reference_rates() -> list[dict]:
    """Frankfurter v2 的 ECB 原始报价；不混用不同机构或不同日期的数据。"""
    response = requests.get(SOURCE, timeout=(5, 12))
    response.raise_for_status()
    return response.json()


class ExchangeRateStore:
    def __init__(self, path: Path, *, fetch: Callable = fetch_reference_rates, clock: Callable = time.time):
        self.path, self.fetch, self.clock = Path(path), fetch, clock

    def _read(self) -> dict | None:
        try:
            if self.path.stat().st_size > 128_000:
                return None
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if data.get('base') != 'USD' or not isinstance(data.get('rates'), dict) or 'updated_at' not in data:
                return None
            return data
        except (OSError, ValueError, TypeError):
            return None

    def _write(self, value: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent, suffix='.tmp', delete=False) as handle:
                temporary = Path(handle.name)
                json.dump(value, handle, ensure_ascii=False, allow_nan=False)
            os.replace(temporary, self.path)
        finally:
            if temporary and temporary.exists():
                temporary.unlink()

    def projection_input(self) -> dict:
        """提供同一份未舍入的 USD 快照和本次读取的时钟，用于计算 HTTP 响应。"""
        data = self._read()
        if not data or not data.get('rates'):
            raise ExchangeRateUnavailable('参考汇率尚未采集')
        return {'snapshot': data, 'checked_at': self.clock(), 'next_update_at': data['updated_at'] + WEEK}

    def snapshot(self, base: str = 'USD') -> dict:
        """只读缓存；所有交叉汇率都从同一快照折算，base 不限于最初消费者 USD/CNY。"""
        projection = self.projection_input()
        data = projection['snapshot']
        base = base.strip().upper()
        if base not in data['rates']:
            raise ValueError(f'不支持的币种：{base}')
        divisor = data['rates'][base]
        return {**data, 'base': base, 'rates': {key: round(rate / divisor, 12) for key, rate in data['rates'].items()},
                'stale': projection['checked_at'] >= projection['next_update_at'], 'next_update_at': projection['next_update_at']}

    def due(self) -> bool:
        data = self._read()
        if not data:
            return True
        return self.clock() >= max(data['updated_at'] + WEEK, data.get('last_attempt_at', 0) + RETRY)

    def refresh(self, *, force: bool = False) -> dict:
        """单个缓存文件的跨进程锁负责去重；无效/倒退报价不会覆盖最后有效快照。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with FileLock(str(self.path) + '.lock', timeout=0):
                if not force and not self.due():
                    return {'status': 'cached', **self.snapshot()}
                now, old = self.clock(), self._read()
                try:
                    rows = self.fetch()
                    if not isinstance(rows, list) or not rows:
                        raise ValueError('汇率响应为空')
                    rates, dates = {'USD': 1.0}, set()
                    for row in rows:
                        quote, rate = row.get('quote', ''), row.get('rate')
                        if row.get('base') != 'USD' or len(quote) != 3 or not quote.isalpha() or quote != quote.upper():
                            raise ValueError('汇率币种不合法')
                        if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not math.isfinite(rate) or rate <= 0:
                            raise ValueError('汇率必须为正数')
                        dates.add(date.fromisoformat(row['date']).isoformat())
                        rates[quote] = rate
                    if len(dates) != 1 or 'CNY' not in rates:
                        raise ValueError('汇率缺少人民币或混用了不同日期')
                    rate_date = dates.pop()
                    if old and old.get('rate_date') and rate_date < old['rate_date']:
                        raise ValueError('报价日期倒退')
                    value = {'base': 'USD', 'rates': rates, 'rate_date': rate_date, 'updated_at': now,
                             'last_attempt_at': now, 'provider': 'ECB / Frankfurter', 'source': SOURCE, 'last_error': ''}
                    self._write(value)
                    return {'status': 'updated', **self.snapshot()}
                except Exception as exc:
                    previous = old or {'base': 'USD', 'rates': {}, 'updated_at': 0}
                    self._write({**previous, 'last_attempt_at': now, 'last_error': str(exc)[:300]})
                    raise ExchangeRateUnavailable(f'参考汇率更新失败：{exc}') from exc
        except Timeout:
            return {'status': 'busy'}


@lru_cache(maxsize=1)
def exchange_rate_store() -> ExchangeRateStore:
    from backend.core.settings import get_settings
    return ExchangeRateStore(get_settings().data_dir / 'reference-data' / 'exchange-rates.json')


def get_exchange_rates(base: str = 'USD') -> dict:
    return exchange_rate_store().snapshot(base)


def convert_currency(amount: float, base: str, quote: str) -> dict:
    """金额 × 同日交叉汇率；返回来源和日期，使复用方能解释计算口径。"""
    if not math.isfinite(amount):
        raise ValueError('金额必须为有限数值')
    snapshot = get_exchange_rates(base)
    quote = quote.strip().upper()
    if quote not in snapshot['rates']:
        raise ValueError(f'不支持的币种：{quote}')
    return {'amount': amount, 'base': snapshot['base'], 'quote': quote, 'rate': snapshot['rates'][quote],
            'converted': amount * snapshot['rates'][quote], 'rate_date': snapshot['rate_date'],
            'provider': snapshot['provider'], 'stale': snapshot['stale']}


def refresh_exchange_rates(*, force: bool = False) -> dict:
    return exchange_rate_store().refresh(force=force)


def refresh_exchange_rates_if_due() -> None:
    """HTTP 后台补采失败不影响已经返回的缓存；一日内不重复重试。"""
    try:
        refresh_exchange_rates()
    except ExchangeRateUnavailable:
        pass
