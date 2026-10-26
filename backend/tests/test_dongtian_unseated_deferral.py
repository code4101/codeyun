"""Pure terminal semantics: unavailable verified routes never mean all seated."""
import copy
import json
from datetime import datetime
from pathlib import Path

from backend.core.fanxiu.data_annotation.tasks.dongtian_seating_job import build_dongtian_unseated_deferral


def sample(name='fanxiu_dongtian_verified_routes_exhausted.json'):
    return json.loads((Path(__file__).parent / 'fixtures' / name).read_text(encoding='utf-8'))


def test_real_exhausted_map_retains_unseated_obligation_and_fixed_schedule():
    s = sample()
    before = copy.deepcopy(s)
    r = build_dongtian_unseated_deferral(s, now=datetime(2026, 10, 26, 20, 5))
    assert r['result'] == 'partial' and r['completed'] is False
    assert r['seated_team_ids'] == [1, 2] and r['remaining_team_ids'] == [3]
    assert r['unsupported_routes_pending'] is True
    assert r['unsupported_routes'] == ['challenge_seat', 'conquer_enemy_fudi']
    assert r['next_time'] == '2026-10-27 10:00:00'
    assert s == before


def test_incomplete_facts_cannot_be_normalized_to_a_deferral():
    for key in ('available', 'seating_summary_complete', 'teams_complete', 'mines_seating_complete'):
        s = sample()
        s[key] = False
        assert build_dongtian_unseated_deferral(s) is None
    for key in ('own_role_id', 'own_union_id'):
        s = sample()
        s[key] = None
        assert build_dongtian_unseated_deferral(s) is None


def test_real_available_vacancy_cannot_be_skipped_as_route_exhaustion():
    s = sample('fanxiu_dongtian_no_empty_staging.json')
    assert build_dongtian_unseated_deferral(s) is None


def test_unknown_seat_does_not_become_a_normal_partial_result():
    s = sample()
    s['mines'][0]['seats'][0]['complete'] = False
    assert build_dongtian_unseated_deferral(s) is None
