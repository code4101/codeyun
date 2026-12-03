"""OpenCode Go 对 DeepSeek 模型忙闲计价的单元测试。"""
import datetime as dt

from backend.core.ai.providers.opencode_pricing import opencode_go_peak, opencode_go_phase_status

UTC = dt.timezone.utc


def test_peak_windows_follow_utc_weekdays():
    # UTC 01:00–04:00、06:00–10:00 为加成时段，边界左闭右开。
    assert opencode_go_peak(dt.datetime(2026, 1, 5, 0, 59, tzinfo=UTC)) is False
    assert opencode_go_peak(dt.datetime(2026, 1, 5, 1, 0, tzinfo=UTC)) is True
    assert opencode_go_peak(dt.datetime(2026, 1, 5, 3, 59, tzinfo=UTC)) is True
    assert opencode_go_peak(dt.datetime(2026, 1, 5, 4, 0, tzinfo=UTC)) is False
    assert opencode_go_peak(dt.datetime(2026, 1, 5, 5, 59, tzinfo=UTC)) is False
    assert opencode_go_peak(dt.datetime(2026, 1, 5, 6, 0, tzinfo=UTC)) is True
    assert opencode_go_peak(dt.datetime(2026, 1, 5, 10, 0, tzinfo=UTC)) is False


def test_weekend_is_always_base_price():
    assert opencode_go_peak(dt.datetime(2026, 1, 3, 2, 0, tzinfo=UTC)) is False
    assert opencode_go_peak(dt.datetime(2026, 1, 4, 8, 0, tzinfo=UTC)) is False


def test_status_projection_in_beijing_time():
    peak = opencode_go_phase_status(dt.datetime(2026, 1, 5, 2, 0, tzinfo=UTC))
    offpeak = opencode_go_phase_status(dt.datetime(2026, 1, 5, 5, 0, tzinfo=UTC))
    assert (peak["phase"], peak["phase_label"]) == ("peak", "忙时 ×2")
    assert (offpeak["phase"], offpeak["phase_label"]) == ("offpeak", "闲时 5 折")
    assert "09:00–12:00" in peak["phase_title"]
    assert "14:00–18:00" in peak["phase_title"]
    assert "不随中国法定节假日调整" in peak["phase_title"]
    assert "5 折" in offpeak["phase_title"]


def test_holiday_workday_is_not_excluded():
    # OpenCode Go 只按 UTC 星期判断：2026-10-01（周四，中国法定节假日）
    # 的 UTC 02:00 仍处于加成时段，与 DeepSeek 官方规则不同。
    status = opencode_go_phase_status(dt.datetime(2026, 10, 1, 2, 0, tzinfo=UTC))
    assert status["phase"] == "peak"
