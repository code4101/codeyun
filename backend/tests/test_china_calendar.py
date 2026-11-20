"""统一中国日历工具的单元测试。"""
import datetime as dt

import pytest

from backend.core.reference_data import china_calendar
from backend.core.reference_data.china_calendar import ChinaDay, china_day, parse_calendar_payload


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(china_calendar, "_calendar_cache_dir", lambda: tmp_path)
    yield tmp_path


def test_parse_calendar_payload_splits_holidays_and_adjusted_workdays():
    payload = {
        "code": 200,
        "data": [
            {"date": "2026-01-01", "holiday": True, "name": "元旦"},
            {"date": "2026-02-17", "holiday": True, "name": "初一"},
            {"date": "2026-10-10", "holiday": False, "name": "国庆节后补班"},
        ],
    }
    holidays, adjusted = parse_calendar_payload(payload)
    assert holidays == {"2026-01-01": "元旦", "2026-02-17": "初一"}
    assert adjusted == {"2026-10-10"}


def _seed_year(year, monkeypatch, *, holidays=None, adjusted=(), fail=False):
    calls = []

    def fake_fetch(value):
        calls.append(value)
        if fail:
            raise RuntimeError("网络失败")
        return (holidays or {}), set(adjusted)

    monkeypatch.setattr(china_calendar, "fetch_china_year", fake_fetch)
    return calls


def test_year_is_fetched_once_then_cached(monkeypatch):
    calls = _seed_year(
        2026,
        monkeypatch,
        holidays={"2026-01-01": "元旦"},
        adjusted=("2026-10-10",),
    )
    first = china_day(dt.date(2026, 1, 1))
    second = china_day(dt.date(2026, 1, 2))
    assert first.is_public_holiday is True
    assert second.day_status == "work"
    assert len(calls) == 1


def test_adjusted_workday_is_work_on_weekend(monkeypatch):
    _seed_year(2026, monkeypatch, holidays={"2026-10-01": "国庆节"}, adjusted=("2026-10-10",))
    day = china_day(dt.date(2026, 10, 10))
    assert day.is_weekend is True
    assert day.is_adjusted_workday is True
    assert day.day_status == "work"


def test_weekend_without_adjustment_is_rest(monkeypatch):
    _seed_year(2026, monkeypatch, holidays={"2026-01-01": "元旦"})
    day = china_day(dt.date(2026, 1, 3))
    assert day.is_weekend is True
    assert day.day_status == "rest"


def test_fetch_failure_falls_back_to_unknown(monkeypatch):
    _seed_year(2026, monkeypatch, fail=True)
    workday = china_day(dt.date(2026, 1, 5))
    weekend = china_day(dt.date(2026, 1, 3))
    assert workday.day_status == "unknown"
    assert weekend.day_status == "unknown"
    assert workday.source == "weekend_fallback"


def test_datetime_uses_china_timezone(monkeypatch):
    _seed_year(2026, monkeypatch, holidays={"2026-01-01": "元旦"})
    # 2026-01-01T00:30Z 已是北京时间 1 月 1 日 08:30
    day = china_day(dt.datetime(2026, 1, 1, 0, 30, tzinfo=dt.timezone.utc))
    assert day.date == "2026-01-01"
    assert day.is_public_holiday is True
