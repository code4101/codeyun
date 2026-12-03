"""DeepSeek 闲忙时段判断的单元测试。"""
import datetime as dt

import pytest

from backend.core.ai.providers import deepseek_pricing
from backend.core.reference_data.china_calendar import ChinaDay
from backend.core.ai.providers.deepseek_pricing import deepseek_phase, deepseek_phase_status, is_peak_time


def _day(**overrides):
    base = dict(
        date="2026-01-05",
        is_weekend=False,
        is_public_holiday=False,
        holiday_name="",
        is_adjusted_workday=False,
        day_status="work",
        source="calendar",
    )
    base.update(overrides)
    return ChinaDay(**base)


@pytest.fixture(autouse=True)
def fixed_day(monkeypatch):
    state = {"day": _day()}

    def fake_china_day(now=None):
        return state["day"]

    monkeypatch.setattr(deepseek_pricing, "china_day", fake_china_day)
    return state


@pytest.mark.parametrize("clock,expected", [
    (dt.time(8, 59), False),
    (dt.time(9, 0), True),
    (dt.time(11, 59), True),
    (dt.time(12, 0), False),
    (dt.time(13, 59), False),
    (dt.time(14, 0), True),
    (dt.time(17, 59), True),
    (dt.time(18, 0), False),
    (dt.time(23, 0), False),
])
def test_peak_window_boundaries(clock, expected):
    assert is_peak_time(clock) is expected


def test_workday_morning_peak(fixed_day):
    phase = deepseek_phase(dt.datetime(2026, 1, 5, 9, 30, tzinfo=deepseek_pricing.CHINA_TZ))
    assert phase.phase == "peak"
    assert "高峰" in phase.reason


def test_workday_night_offpeak(fixed_day):
    phase = deepseek_phase(dt.datetime(2026, 1, 5, 19, 0, tzinfo=deepseek_pricing.CHINA_TZ))
    assert phase.phase == "offpeak"


def test_status_projection_shows_price_difference(fixed_day):
    peak = deepseek_phase_status(dt.datetime(2026, 1, 5, 9, 30, tzinfo=deepseek_pricing.CHINA_TZ))
    offpeak = deepseek_phase_status(dt.datetime(2026, 1, 5, 19, 0, tzinfo=deepseek_pricing.CHINA_TZ))
    assert (peak["phase"], peak["phase_label"]) == ("peak", "忙时 ×2")
    assert (offpeak["phase"], offpeak["phase_label"]) == ("offpeak", "闲时 5 折")
    assert "09:00–12:00" in peak["phase_title"]
    assert "2 倍" in peak["phase_title"]
    assert "5 折" in offpeak["phase_title"]


def test_public_holiday_all_day_offpeak(fixed_day):
    fixed_day["day"] = _day(day_status="rest", is_public_holiday=True, holiday_name="元旦")
    phase = deepseek_phase(dt.datetime(2026, 1, 1, 10, 0, tzinfo=deepseek_pricing.CHINA_TZ))
    assert phase.phase == "offpeak"
    assert "元旦" in phase.reason


def test_weekend_rest_offpeak(fixed_day):
    fixed_day["day"] = _day(day_status="rest", is_weekend=True)
    phase = deepseek_phase(dt.datetime(2026, 1, 3, 10, 0, tzinfo=deepseek_pricing.CHINA_TZ))
    assert phase.phase == "offpeak"


def test_adjusted_workday_can_be_peak(fixed_day):
    fixed_day["day"] = _day(day_status="work", is_weekend=True, is_adjusted_workday=True)
    phase = deepseek_phase(dt.datetime(2026, 10, 10, 10, 0, tzinfo=deepseek_pricing.CHINA_TZ))
    assert phase.phase == "peak"


def test_unknown_weekend_is_offpeak(fixed_day):
    fixed_day["day"] = _day(day_status="unknown", is_weekend=True)
    phase = deepseek_phase(dt.datetime(2026, 1, 3, 10, 0, tzinfo=deepseek_pricing.CHINA_TZ))
    assert phase.phase == "offpeak"


def test_unknown_workday_uses_clock(fixed_day):
    fixed_day["day"] = _day(day_status="unknown")
    peak = deepseek_phase(dt.datetime(2026, 1, 5, 10, 0, tzinfo=deepseek_pricing.CHINA_TZ))
    off = deepseek_phase(dt.datetime(2026, 1, 5, 19, 0, tzinfo=deepseek_pricing.CHINA_TZ))
    assert peak.phase == "peak"
    assert off.phase == "offpeak"
    assert "日历未知" in off.reason
