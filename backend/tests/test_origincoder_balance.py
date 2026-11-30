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


def test_snapshot_measures_this_weeks_spend_not_cumulative_wallet_drop(monkeypatch, tmp_path):
    monkeypatch.setattr(origin, 'get_origincoder_history_path', lambda: tmp_path / 'history.json')
    monday = dt.datetime.fromisoformat('2026-11-23T00:00:00+08:00')
    observed = dt.datetime.fromisoformat('2026-11-29T00:00:03+08:00')
    for at, balance in [(monday, 10_000), (monday + dt.timedelta(days=1), 9_950), (observed, 9_929.58)]:
        origin.record_origincoder_balance(balance, int(at.timestamp()))
    entry = dict(text='$9929.58', observed_at=int(observed.timestamp()), error='')
    monkeypatch.setattr(origin, 'read_recorded_balance', lambda provider: entry)
    monkeypatch.setattr(origin, 'read_origincoder_balance', lambda key: (_ for _ in ()).throw(AssertionError('GET must use cache')))
    data = origin.get_origincoder_balance_snapshot(now=observed)
    assert data['weekly_allowance'] == 200
    assert data['total_budget'] == 10_000
    assert data['weekly_window']['points'] == [
        dict(at='2026-11-23T00:00:00+08:00', value=200),
        dict(at='2026-11-24T00:00:00+08:00', value=150),
        dict(at=observed.isoformat(), value=129.58),
    ]
    entry['text'] = '$9000.00'
    overspent = origin.get_origincoder_balance_snapshot(now=observed)
    assert overspent['weekly_allowance'] == 200
    assert overspent['weekly_window']['points'][-1]['value'] == -800
    monday = dt.datetime.fromisoformat('2026-11-30T00:00:00+08:00')
    second_week = origin.get_origincoder_balance_snapshot(now=monday)
    assert second_week['weekly_window']['points'] == []
    assert second_week['total_budget'] == 9_800


def test_total_budget_steps_down_by_one_weekly_allowance():
    def budget(at):
        return origin.weekly_total_budget(dt.datetime.fromisoformat(at))

    assert budget('2026-11-23T00:00:00+08:00') == 10_000
    assert budget('2026-11-29T23:59:59+08:00') == 10_000
    assert budget('2026-11-30T00:00:00+08:00') == 9_800
    assert budget('2026-12-07T00:00:00+08:00') == 9_600
    assert budget('2028-01-01T00:00:00+08:00') == 0


def test_previous_week_is_estimated_from_grant_and_boundary_samples(monkeypatch, tmp_path):
    monkeypatch.setattr(origin, 'get_origincoder_history_path', lambda: tmp_path / 'history.json')
    samples = [
        ('2026-11-23T00:00:00+08:00', 10_000),
        ('2026-11-29T00:00:03+08:00', 9_929.58),
        ('2026-11-29T17:48:45+08:00', 9_719.76),
        ('2026-11-30T00:00:11+08:00', 9_671.5376905),
    ]
    for at, balance in samples:
        origin.record_origincoder_balance(balance, int(dt.datetime.fromisoformat(at).timestamp()))
    observed = dt.datetime.fromisoformat('2026-11-30T00:00:11+08:00')
    entry = dict(text='$9671.54', observed_at=int(observed.timestamp()), error='')
    monkeypatch.setattr(origin, 'read_recorded_balance', lambda provider: entry)
    monkeypatch.setattr(origin, 'read_origincoder_balance', lambda key: (_ for _ in ()).throw(AssertionError('GET must use cache')))
    data = origin.get_origincoder_balance_snapshot(now=observed)
    assert data['total_budget'] == 9_800
    assert data['weekly_window']['previous_points'] == [
        dict(at='2026-11-23T00:00:00+08:00', value=200.0),
        dict(at='2026-11-29T00:00:03+08:00', value=129.58),
        dict(at='2026-11-29T17:48:45+08:00', value=-80.24),
        dict(at='2026-11-30T00:00:00+08:00', value=-128.44),
    ]


def test_collection_returns_chart_and_keeps_previous_reading(monkeypatch, tmp_path):
    monkeypatch.setattr(origin, 'get_provider_balance_snapshot_path', lambda: tmp_path / 'balance.json')
    monkeypatch.setattr(origin, 'get_origincoder_history_path', lambda: tmp_path / 'history.json')
    now = int(dt.datetime.now(dt.timezone.utc).timestamp())
    entry = dict(text='$9929.58', observed_at=now - 60, error='')
    monkeypatch.setattr(origin, 'read_recorded_balance', lambda provider: entry)
    monkeypatch.setattr(origin, 'resolve_origincoder_key', lambda: 'test-key')
    monkeypatch.setattr(origin, 'read_origincoder_balance', lambda key: 9829.46)
    def save(provider, text, low=False):
        entry.update(text=text, observed_at=now, error='')
        return entry
    monkeypatch.setattr(origin, 'record_balance', save)
    data = origin.collect_origincoder_balance()
    assert data['weekly_allowance'] == 200
    assert [row['balance'] for row in origin.read_origincoder_balance_history()] == [9929.58, 9829.46]
