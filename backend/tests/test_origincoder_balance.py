from backend.core.ai.providers import origincoder_balance as origin
import datetime as dt


def test_history_keeps_real_samples_and_bounds_old_data(monkeypatch, tmp_path):
    monkeypatch.setattr(origin, 'get_origincoder_history_path', lambda: tmp_path / 'history.json')
    origin.record_origincoder_balance(9990, 1)
    origin.record_origincoder_balance(9980, 2)
    origin.record_origincoder_balance(9970, 2)
    assert origin.read_origincoder_balance_history() == [
        dict(observed_at=1, balance=9990), dict(observed_at=2, balance=9970)]
    origin.record_origincoder_balance(9960, 401 * 86400)
    assert origin.read_origincoder_balance_history() == [dict(observed_at=401 * 86400, balance=9960)]


def test_weekly_boundary_is_monday_midnight_beijing_and_does_not_reuse_old_balance():
    monday = dt.datetime.fromisoformat('2026-11-30T00:00:00+08:00')
    old = dict(observed_at=monday.timestamp() - 1, balance=9800)
    fresh = dict(observed_at=monday.timestamp(), balance=10000)
    before = origin.build_origincoder_weekly_window([old, fresh], now=monday - dt.timedelta(seconds=1))
    assert before['window_start'] == '2026-11-23T00:00:00+08:00'
    assert [p['value'] for p in before['points']] == [9800]
    after = origin.build_origincoder_weekly_window([old], now=monday)
    assert after['window_start'] == '2026-11-30T00:00:00+08:00'
    assert after['window_end'] == '2026-12-07T00:00:00+08:00'
    assert after['points'] == []
    at_boundary = origin.build_origincoder_weekly_window([old, fresh], now=monday.astimezone(dt.timezone.utc))
    assert [p['value'] for p in at_boundary['points']] == [10000]
