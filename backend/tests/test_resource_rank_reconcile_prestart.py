from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from backend.core.fanxiu.activity.ranking_lifecycle import RankingOccurrence
from backend.core.fanxiu.activity.ranking_reconcile import resource_rank_reconcile_prestart_retry


def occurrence():
    # Native incident 37a7: next-day scoring start, advertised before prepare.
    return RankingOccurrence(
        activity_type='lianti-faxiang', family='resource_rank', runtime_id='16043001400077',
        activity_id=16043001, cross_count=16,
        prepare_at=datetime.fromisoformat('2026-10-27T05:00:00+08:00'),
        start_at=datetime.fromisoformat('2026-10-28T05:00:05+08:00'),
        end_at=datetime.fromisoformat('2026-10-29T22:00:00+08:00'),
        close_at=datetime.fromisoformat('2026-10-29T23:58:59+08:00'))


@pytest.mark.parametrize('clock', ['2026-10-27T04:05:25+08:00',
                                  '2026-10-27T05:00:00+08:00',
                                  '2026-10-28T05:00:04+08:00'])
def test_future_resource_board_waits_for_exact_native_start(clock):
    item = occurrence()
    assert resource_rank_reconcile_prestart_retry(item, datetime.fromisoformat(clock)) == item.start_at


def test_start_boundary_and_later_scoring_do_not_wait():
    item = occurrence()
    assert resource_rank_reconcile_prestart_retry(item, item.start_at) is None
    assert resource_rank_reconcile_prestart_retry(item, item.start_at + timedelta(seconds=1)) is None


def test_clock_offset_does_not_change_native_start_comparison():
    item = occurrence()
    assert resource_rank_reconcile_prestart_retry(item, datetime.fromisoformat('2026-10-27T21:00:04+00:00')) == item.start_at


def test_resource_gate_does_not_change_gameplay_preparation():
    item = replace(occurrence(), family='gameplay_rank')
    assert resource_rank_reconcile_prestart_retry(item, item.prepare_at) is None


def test_naive_clock_cannot_authorize_entry():
    with pytest.raises(ValueError):
        resource_rank_reconcile_prestart_retry(occurrence(), datetime(2026, 10, 27, 4, 5))
