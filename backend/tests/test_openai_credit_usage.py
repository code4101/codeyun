import datetime as dt

import pytest

from backend.core.ai.providers import openai_credit_usage as credits


def stamp(value):
    return dt.datetime.fromisoformat(value)


@pytest.mark.parametrize('now,start,end', [
    ('2026-11-08T17:55:15+08:00', '2026-10-08', '2026-11-08'),
    ('2026-11-08T17:55:16+08:00', '2026-11-08', '2026-12-08'),
    ('2027-01-01T00:00:00+08:00', '2026-12-08', '2027-01-08'),
    ('2028-03-01T00:00:00+08:00', '2028-02-08', '2028-03-08'),
])
def test_calendar_cycle_preserves_verified_clock(now, start, end):
    bounds = credits.monthly_credit_bounds(stamp(now), stamp('2026-11-08T17:55:16+08:00'))
    assert [x.isoformat() for x in bounds] == [start + 'T17:55:16+08:00', end + 'T17:55:16+08:00']


def test_grants_exclude_paid_future_expired_and_held():
    now = stamp('2026-10-29T16:00:00+08:00')
    grant = {'id': 'chatgpt_api_credits_promo_test', 'grant_amount': 66,
             'used_amount': 0.25, 'effective_at': now.timestamp() - 3600,
             'expires_at': now.timestamp() + 3600}
    payload = {'grants': {'data': [grant, dict(grant, id='paid'),
               dict(grant, is_scheduled=True), dict(grant, is_held_for_prepaid_transition=True),
               dict(grant, expires_at=now.timestamp()), dict(grant, effective_at=now.timestamp() + 1)]}}
    parsed = credits.parse_subscription_credits(payload, now)
    assert parsed['balance'] == 65.75
    assert parsed['grant']['amount'] == 66
    with pytest.raises(ValueError):
        credits.parse_subscription_credits({'grants': {'data': []}}, now)


def test_no_fabricated_balance_and_empty_new_cycle_keeps_last_valid_cycle(tmp_path):
    path = tmp_path / 'credits.json'
    credits.configure_openai_credit_cycle(monthly_allowance=200,
        renewal_at='2026-11-08T17:55:16+08:00', path=path)
    before = stamp('2026-11-08T17:55:15+08:00')
    assert credits.get_openai_credit_usage(now=before, path=path)['balance'] is None
    result = credits.record_openai_credit_balance(balance=1, observed_at=before,
        source_id='org-a', path=path)
    assert result['balance'] == 1
    after = credits.get_openai_credit_usage(now=before + dt.timedelta(seconds=1), path=path)
    assert after['balance'] == 1
    assert after['available'] is True
    assert len(after['points']) == 1
    assert after['window_start'] == '2026-10-08T17:55:16+08:00'
    assert after['window_end'] == '2026-11-08T17:55:16+08:00'


def test_organization_changes_do_not_mix_history(tmp_path):
    path = tmp_path / 'credits.json'
    now = stamp('2026-10-29T16:00:00+08:00')
    credits.record_openai_credit_balance(balance=66, observed_at=now, source_id='a', path=path)
    result = credits.record_openai_credit_balance(balance=3,
        observed_at=now + dt.timedelta(minutes=1), source_id='b', path=path)
    assert len(result['points']) == 1
    assert result['balance'] == 3


def test_zero_allowance_keeps_all_measured_history_without_a_monthly_reset(tmp_path):
    path = tmp_path / 'credits.json'
    credits.configure_openai_credit_cycle(monthly_allowance=0,
        renewal_at='2026-11-08T17:55:16+08:00', path=path)
    first = stamp('2026-11-08T18:25:00+08:00')
    second = stamp('2026-12-10T18:05:00+08:00')
    credits.record_openai_credit_balance(balance=10, observed_at=first, source_id='account:org', path=path)
    result = credits.record_openai_credit_balance(balance=-1.74, observed_at=second,
        source_id='account:org', path=path)
    assert result['monthly_allowance'] == 0
    assert result['grant_amount'] is None
    assert [point['value'] for point in result['points']] == [10, -1.74]
    assert result['window_start'] == first.isoformat()
    assert result['window_end'] == second.isoformat()


def test_zero_allowance_skips_automatic_collection(tmp_path, monkeypatch):
    from backend.core.devices import dp_browser
    path = tmp_path / 'credits.json'
    monkeypatch.setattr(credits, 'credit_state_path', lambda: path)
    credits.configure_openai_credit_cycle(monthly_allowance=0,
        renewal_at='2026-11-08T17:55:16+08:00', path=path)
    attempts = []
    def unavailable():
        attempts.append(True)
        raise RuntimeError('private detail')
    monkeypatch.setattr(dp_browser, 'resolve_dp_browser_debug_address', unavailable)
    now = stamp('2026-12-10T18:05:00+08:00')
    result = credits.collect_openai_credit_snapshot(now=now)
    assert result['skipped'] is True
    assert result['payload']['monthly_allowance'] == 0
    assert attempts == []
    forced = credits.collect_openai_credit_snapshot(force=True, now=now)
    assert attempts == [True]
    assert forced['payload']['error'] and 'private detail' not in forced['payload']['error']


def test_disabled_collection_skips_even_forced_refresh(tmp_path, monkeypatch):
    from backend.core.devices import dp_browser
    path = tmp_path / 'credits.json'
    monkeypatch.setattr(credits, 'credit_state_path', lambda: path)
    credits.configure_openai_credit_cycle(monthly_allowance=200,
        renewal_at='2026-11-08T17:55:16+08:00', collection_enabled=False, path=path)
    monkeypatch.setattr(dp_browser, 'resolve_dp_browser_debug_address',
                        lambda: pytest.fail('disabled collection must not open Chrome'))
    result = credits.collect_openai_credit_snapshot(force=True, now=stamp('2026-12-10T18:05:00+08:00'))
    assert result['skipped'] is True


def test_history_cutoff_hides_a_flat_tail_without_deleting_samples(tmp_path):
    path = tmp_path / 'credits.json'
    credits.configure_openai_credit_cycle(monthly_allowance=0,
        renewal_at='2026-11-08T17:55:16+08:00', history_until='2026-11-24T16:00:00+08:00', path=path)
    for at, value in [('2026-11-24T15:00:00+08:00', 2.36),
                      ('2026-11-24T16:00:00+08:00', -1.74),
                      ('2026-11-25T09:00:00+08:00', -1.74)]:
        credits.record_openai_credit_balance(balance=value, observed_at=stamp(at),
            source_id='account:org', path=path)
    result = credits.get_openai_credit_usage(path=path)
    assert [point['value'] for point in result['points']] == [2.36, -1.74]
    assert result['window_end'] == '2026-11-24T16:00:00+08:00'


def test_refresh_error_preserves_last_success(tmp_path, monkeypatch):
    path = tmp_path / 'credits.json'
    monkeypatch.setattr(credits, 'credit_state_path', lambda: path)
    now = dt.datetime.now(credits.BEIJING)
    credits.configure_openai_credit_cycle(monthly_allowance=200,
        renewal_at='2026-11-08T17:55:16+08:00', path=path)
    credits.record_openai_credit_balance(balance=66, observed_at=now, source_id='a', path=path)
    from backend.core.devices import dp_browser
    monkeypatch.setattr(dp_browser, 'resolve_dp_browser_debug_address', lambda: (_ for _ in ()).throw(RuntimeError('secret')))
    result = credits.collect_openai_credit_snapshot()['payload']
    assert result['available'] is True
    assert result['balance'] == 66
    assert result['error'] and 'secret' not in result['error']
    assert result['last_attempt_at'] and result['last_error_at']
    recovered = credits.record_openai_credit_balance(balance=65, observed_at=now + dt.timedelta(minutes=1), source_id='a')
    assert recovered['last_error_at'] == '' and recovered['error'] == ''


def test_dashboard_negative_balance_and_null_grant_dates_are_valid_account_data(tmp_path):
    now = stamp('2026-11-08T18:25:00+08:00')
    payload = {'total_available': -2.2553074, 'grants': {'data': [
        {'id': 'chatgpt_api_credits_promo_legacy', 'grant_amount': 66, 'used_amount': 68.2553074,
         'effective_at': None, 'expires_at': None}]}}
    parsed = credits.parse_billing_credit_balance(payload, now)
    assert parsed == {'balance': -2.2553074, 'grant': None}
    result = credits.record_openai_credit_balance(**parsed, observed_at=now, source_id='account:org', path=tmp_path / 'credits.json')
    assert result['available'] and result['balance'] == -2.2553074
    assert result['grant_amount'] is None


def test_verified_subscription_grant_can_also_have_a_real_negative_balance():
    now = stamp('2026-11-08T18:25:00+08:00')
    payload = {'total_available': -1, 'grants': {'data': [
        {'id': 'chatgpt_api_credits_promo_test', 'grant_amount': 10, 'used_amount': 11,
         'effective_at': now.timestamp() - 60, 'expires_at': now.timestamp() + 3600}]}}
    result = credits.parse_billing_credit_balance(payload, now)
    assert result['balance'] == -1 and result['grant']['amount'] == 10


def test_automatic_failure_does_not_open_more_tabs_within_same_hour(tmp_path, monkeypatch):
    from backend.core.devices import dp_browser
    monkeypatch.setattr(credits, 'credit_state_path', lambda: tmp_path / 'credits.json')
    credits.configure_openai_credit_cycle(monthly_allowance=200, renewal_at='2026-11-08T17:55:16+08:00')
    attempts = []
    def unavailable():
        attempts.append(True)
        raise RuntimeError('private detail')
    monkeypatch.setattr(dp_browser, 'resolve_dp_browser_debug_address', unavailable)
    now = stamp('2026-11-08T18:25:00+08:00')
    credits.collect_openai_credit_snapshot(now=now)
    skipped = credits.collect_openai_credit_snapshot(now=now + dt.timedelta(minutes=1))
    assert skipped['skipped'] and attempts == [True]
    credits.collect_openai_credit_snapshot(now=now + dt.timedelta(hours=1))
    assert attempts == [True, True]


def test_existing_billing_tab_reloads_once_instead_of_same_url_navigation(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import DrissionPage
    from backend.core.devices import dp_browser
    path = tmp_path / 'credits.json'
    monkeypatch.setattr(credits, 'credit_state_path', lambda: path)
    credits.configure_openai_credit_cycle(monthly_allowance=200, renewal_at='2026-11-08T17:55:16+08:00')
    calls = []
    packet = SimpleNamespace(response=SimpleNamespace(status=200, body={'total_available': 72.9}),
                             request=SimpleNamespace(headers={'openai-organization': 'org-test'}))
    tab = SimpleNamespace(listen=SimpleNamespace(start=lambda **kw: None, wait=lambda **kw: packet),
                          refresh=lambda: calls.append('reload'))
    monkeypatch.setattr(dp_browser, 'resolve_dp_browser_debug_address', lambda: '127.0.0.1:9222')
    monkeypatch.setattr(DrissionPage, 'Chromium', lambda *args: SimpleNamespace(get_tabs=lambda **kw: [tab]))
    result = credits.collect_openai_credit_snapshot(force=True)['payload']
    assert calls == ['reload']
    assert result['balance'] == 72.9 and result['error'] == ''
