import datetime as dt

import pytest

from backend.core import openai_credit_usage as credits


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


def test_no_fabricated_balance_and_reset_drops_previous_cycle(tmp_path):
    path = tmp_path / 'credits.json'
    credits.configure_openai_credit_cycle(monthly_allowance=200,
        renewal_at='2026-11-08T17:55:16+08:00', path=path)
    before = stamp('2026-11-08T17:55:15+08:00')
    assert credits.get_openai_credit_usage(now=before, path=path)['balance'] is None
    result = credits.record_openai_credit_balance(balance=1, observed_at=before,
        source_id='org-a', path=path)
    assert result['balance'] == 1
    after = credits.get_openai_credit_usage(now=before + dt.timedelta(seconds=1), path=path)
    assert after['balance'] is None
    assert after['available'] is False
    assert after['points'] == []


def test_organization_changes_do_not_mix_history(tmp_path):
    path = tmp_path / 'credits.json'
    now = stamp('2026-10-29T16:00:00+08:00')
    credits.record_openai_credit_balance(balance=66, observed_at=now, source_id='a', path=path)
    result = credits.record_openai_credit_balance(balance=3,
        observed_at=now + dt.timedelta(minutes=1), source_id='b', path=path)
    assert len(result['points']) == 1
    assert result['balance'] == 3


def test_refresh_error_preserves_last_success(tmp_path, monkeypatch):
    path = tmp_path / 'credits.json'
    monkeypatch.setattr(credits, 'credit_state_path', lambda: path)
    now = dt.datetime.now(credits.BEIJING)
    credits.configure_openai_credit_cycle(monthly_allowance=200,
        renewal_at='2026-11-08T17:55:16+08:00', path=path)
    credits.record_openai_credit_balance(balance=66, observed_at=now, source_id='a', path=path)
    from backend.core import dp_browser
    monkeypatch.setattr(dp_browser, 'resolve_dp_browser_debug_address', lambda: (_ for _ in ()).throw(RuntimeError('secret')))
    result = credits.collect_openai_credit_snapshot()['payload']
    assert result['available'] is True
    assert result['balance'] == 66
    assert result['error'] and 'secret' not in result['error']
