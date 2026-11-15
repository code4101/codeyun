"""Business admission must expose omitted execution, without game mocks."""
from datetime import datetime, timedelta, timezone

import pytest

from backend.core.fanxiu.activity import ranking_lifecycle as lifecycle


def occurrence(kind):
    start = datetime(2026, 11, 15, 5, tzinfo=timezone(timedelta(hours=8)))
    return lifecycle.RankingOccurrence(
        activity_type=kind, family='resource_rank' if kind == 'lingchong-jingwu' else 'gameplay_rank',
        runtime_id='current', activity_id=1, cross_count=4,
        start_at=start, end_at=start + timedelta(days=1),
        prepare_at=start - timedelta(days=1), close_at=start + timedelta(days=2),
    )


def test_current_pet_instance_needs_its_own_spending_grant():
    item = occurrence('lingchong-jingwu')
    authorized = lifecycle.authorize_lingchong_resource_occurrences([item], ['old-instance'])
    with pytest.raises(RuntimeError, match='精确实例授权'):
        lifecycle.require_active_ranking_capabilities(authorized, now=item.start_at)
    authorized = lifecycle.authorize_lingchong_resource_occurrences([item], [item.instance_key])
    lifecycle.require_active_ranking_capabilities(authorized, now=item.start_at)
    lifecycle.require_active_ranking_capabilities([item], now=item.start_at - timedelta(seconds=1))
    lifecycle.require_active_ranking_capabilities([item], now=item.end_at)


def test_disabled_beast_executor_cannot_disappear_from_business_admission(monkeypatch):
    item = occurrence('beast-abyss')
    monkeypatch.setattr(lifecycle, 'PRODUCTION_BEAST_ABYSS_ACTIVE_KINDS', frozenset())
    with pytest.raises(RuntimeError, match='不能跳过'):
        lifecycle.require_active_ranking_capabilities([item], now=item.start_at)
    monkeypatch.setattr(lifecycle, 'PRODUCTION_BEAST_ABYSS_ACTIVE_KINDS', frozenset({
        lifecycle.BEAST_ABYSS_INITIALIZATION_KIND, lifecycle.BEAST_ABYSS_FORMAL_KIND,
    }))
    lifecycle.require_active_ranking_capabilities([item], now=item.start_at)
