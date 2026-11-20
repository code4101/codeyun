"""统一的中国日历底层工具。

向 CodeYun 各业务提供中国法定节假日、周末、调休补班的日期事实，供
DeepSeek 闲忙判断、星图日记以及其他中国日期语义场景复用，避免各业务
各自抓取或维护多套日历。

数据策略：按年缓存、惰性更新。
- 首次查询某年时，从公开数据源一次性拉取全年安排并落盘。
- 之后整年直接读缓存，不重复请求官网。
- 拉取失败时降级为“仅周末规则”，并把法定节假日状态标为 unknown，
  避免把潜在节假日静默当成普通工作日。

本模块只输出“日期事实”，不掺入任何业务规则（如 DeepSeek 高峰时段）。
"""
from __future__ import annotations

import datetime as dt
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests
from filelock import FileLock

from backend.core.settings import get_settings

CHINA_TZ = ZoneInfo("Asia/Shanghai")
_TIMEOUT_SECONDS = 12.0
_CALENDAR_VERSION = 1

# 公开数据源：一次返回全年节假日（holiday=true）与调休补班（holiday=false 且
# 名称带“补班”）。新增数据源时往这里加解析函数即可。
_CALENDAR_URL = "https://date.appworlds.cn/year/{year}"


def _calendar_cache_dir() -> Path:
    return get_settings().data_dir / "calendar"


def _year_cache_path(year: int) -> Path:
    return _calendar_cache_dir() / f"china_{year}.json"


def _year_lock_path(year: int) -> Path:
    return _calendar_cache_dir() / f"china_{year}.lock"


@dataclass(frozen=True)
class ChinaDay:
    """某一天的标准化中国日期事实。"""

    date: str
    is_weekend: bool
    is_public_holiday: bool
    holiday_name: str
    is_adjusted_workday: bool
    day_status: str  # rest | work | unknown
    source: str  # calendar | weekend_fallback


def parse_calendar_payload(payload: dict[str, Any]) -> tuple[dict[str, str], set[str]]:
    """把公开数据源响应解析成 (节假日, 调休补班)。

    节假日：``holiday=true``；调休补班：``holiday=false`` 且名称含“补班”。
    """
    holidays: dict[str, str] = {}
    adjusted_workdays: set[str] = set()
    rows = payload.get("data") if isinstance(payload, dict) else None
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        date_text = str(row.get("date") or "").strip()
        if not date_text:
            continue
        name = str(row.get("name") or "").strip()
        if row.get("holiday") is True:
            holidays[date_text] = name
        elif "补班" in name:
            adjusted_workdays.add(date_text)
    return holidays, adjusted_workdays


def fetch_china_year(year: int) -> tuple[dict[str, str], set[str]]:
    """拉取并解析某一年的日历；失败抛异常，由调用方降级。"""
    response = requests.get(
        _CALENDAR_URL.format(year=year),
        headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
        timeout=_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("code") != 200:
        raise ValueError(f"日历数据源返回异常：{payload if isinstance(payload, dict) else '非 JSON 对象'}")
    holidays, adjusted_workdays = parse_calendar_payload(payload)
    if not holidays and not adjusted_workdays:
        raise ValueError(f"{year} 年日历数据为空")
    return holidays, adjusted_workdays


def _write_year_cache(year: int, holidays: dict[str, str], adjusted_workdays: set[str]) -> None:
    cache_dir = _calendar_cache_dir()
    cache_dir.mkdir(parents=True, exist_ok=True)
    data = {
        "version": _CALENDAR_VERSION,
        "year": year,
        "source": "calendar",
        "fetched_at": dt.datetime.now(CHINA_TZ).replace(microsecond=0).isoformat(),
        "holidays": {date_text: name for date_text, name in sorted(holidays.items())},
        "adjusted_workdays": sorted(adjusted_workdays),
    }
    path = _year_cache_path(year)
    temp_path = path.with_suffix(f"{path.suffix}.{os.getpid()}.tmp")
    temp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp_path, path)


def _read_year_cache(year: int) -> dict[str, Any] | None:
    path = _year_cache_path(year)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _build_weekend_fallback(year: int) -> dict[str, Any]:
    return {
        "version": _CALENDAR_VERSION,
        "year": year,
        "source": "weekend_fallback",
        "fetched_at": dt.datetime.now(CHINA_TZ).replace(microsecond=0).isoformat(),
        "holidays": {},
        "adjusted_workdays": [],
    }


def _normalize_year(value: int) -> int:
    if not (1970 <= int(value) <= 2200):
        raise ValueError(f"年份超出支持范围：{value}")
    return int(value)


def _day_status(
    date_value: dt.date,
    *,
    source: str,
    holidays: dict[str, str],
    adjusted_workdays: set[str],
) -> ChinaDay:
    date_text = date_value.isoformat()
    is_weekend = date_value.weekday() >= 5
    if date_text in adjusted_workdays:
        return ChinaDay(date_text, is_weekend, False, "", True, "work", source)
    name = holidays.get(date_text, "")
    if name:
        return ChinaDay(date_text, is_weekend, True, name, False, "rest", source)
    if source == "calendar":
        return ChinaDay(date_text, is_weekend, False, "", False, "rest" if is_weekend else "work", source)
    return ChinaDay(date_text, is_weekend, False, "", False, "unknown", source)


def _get_year_facts(year: int) -> dict[str, Any]:
    """返回某年的日历事实；惰性拉取，并发时只允许一个请求执行。"""
    year = _normalize_year(year)
    _calendar_cache_dir().mkdir(parents=True, exist_ok=True)
    with FileLock(str(_year_lock_path(year)), timeout=30):
        cached = _read_year_cache(year)
        if cached is None:
            try:
                holidays, adjusted_workdays = fetch_china_year(year)
            except Exception as exc:  # noqa: BLE001 - 拉取或解析失败一律降级周末规则
                _append_calendar_log(year, f"日历拉取失败，降级周末规则：{exc}")
                return _build_weekend_fallback(year)
            _write_year_cache(year, holidays, adjusted_workdays)
            cached = _read_year_cache(year)
    assert cached is not None
    return cached


def china_day(day: dt.date | dt.datetime | None = None) -> ChinaDay:
    """返回某天的中国日期事实；``day=None`` 表示北京时间今天。"""
    if day is None:
        day = dt.datetime.now(CHINA_TZ).date()
    if isinstance(day, dt.datetime):
        day = day.astimezone(CHINA_TZ).date()
    facts = _get_year_facts(day.year)
    holidays = {key: str(value) for key, value in (facts.get("holidays") or {}).items()}
    adjusted_workdays = {str(value) for value in (facts.get("adjusted_workdays") or [])}
    return _day_status(day, source=str(facts.get("source") or "weekend_fallback"),
                       holidays=holidays, adjusted_workdays=adjusted_workdays)


def _calendar_log_path() -> Path:
    return get_settings().data_dir / "logs" / "china-calendar.log"


def _append_calendar_log(year: int, message: str) -> None:
    path = _calendar_log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{dt.datetime.now(CHINA_TZ).isoformat(timespec='seconds')} {year} {message}\n")
    except OSError:
        pass


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="中国日历查询")
    parser.add_argument("date", nargs="?", help="YYYY-MM-DD；缺省为今天")
    args = parser.parse_args()
    if args.date:
        print(json.dumps(china_day(dt.date.fromisoformat(args.date)).__dict__, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(china_day().__dict__, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
