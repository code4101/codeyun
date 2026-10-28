"""Pure planning over activity-specific map membership, no simulated game."""
from datetime import date
import pytest
from backend.core.fanxiu.activity.xutian_population_planning import plan_xutian_yandi_day


def test_two_map_edition_uses_only_configured_maps():
    maps = [{'id': 90000+i, 'sort': i} for i in range(1, 5)]
    caps = [{'heavenId': 90001, 'threshold': 300}, {'heavenId': 90002, 'threshold': 0}]
    def plan(population, thresholds=caps):
        return plan_xutian_yandi_day(start_date=date(2026, 10, 28),
            first_day_population=population, map_definitions=maps, thresholds=thresholds)
    assert plan(50)['selected_date'] == '2026-10-29'
    assert plan(50)['expected_heaven'] == 90002
    assert len(plan(50)['days']) == 2
    assert plan(301)['selected_date'] == '2026-10-28'
    for invalid in ([], caps+caps, [caps[1]], [{'heavenId': 99999, 'threshold': 300}]):
        with pytest.raises(ValueError, match='身份不一致'):
            plan(50, invalid)
    four = [{'heavenId': 90000+i, 'threshold': cap}
            for i, cap in enumerate([300, 200, 100, 0], 1)]
    assert plan(50, four)['selected_date'] == '2026-10-31'
    three = [{'heavenId': 90000+i, 'threshold': cap}
             for i, cap in enumerate([500, 100, 0], 1)]
    assert plan(57, three)['selected_date'] == '2026-10-30'
    assert plan(57, three)['expected_heaven'] == 90003
