"""Pure route feasibility against the captured no-empty-staging map."""
import copy
import json
from pathlib import Path

from backend.core.fanxiu.data_annotation.dongtian_seating_plan import plan_dongtian_next_team


def sample():
    return json.loads((Path(__file__).parent / 'fixtures/fanxiu_dongtian_no_empty_staging.json').read_text(encoding='utf-8'))


def test_real_map_uses_verified_vacancy_when_swap_staging_is_unavailable():
    snapshot = sample()
    before = copy.deepcopy(snapshot)
    decision = plan_dongtian_next_team(snapshot,
        supported_actions=frozenset({'occupy_empty', 'stage_friendly_swap'}))
    assert (decision['action'], decision['team_id'], decision['mine_id'],
            decision['quality'], decision['seat_id']) == ('occupy_empty', 2, 7, 1, 1)
    assert snapshot == before
    assert snapshot['teams'][2]['state'] == 2  # Existing third team is retained.


def test_explicit_capabilities_never_grant_a_disabled_action():
    assert plan_dongtian_next_team(sample(), supported_actions=frozenset())['status'] == 'no_safe_target'
    decision = plan_dongtian_next_team(sample(), supported_actions=frozenset({'occupy_empty'}))
    assert decision['action'] == 'occupy_empty'
    assert decision['mine_id'] == 7


def test_unrestricted_research_planner_keeps_its_original_detail_requirement():
    decision = plan_dongtian_next_team(sample())
    assert decision['status'] == 'needs_defender_scores'
    assert decision['mine_id'] == 1


def test_capability_filter_does_not_turn_unknown_facts_into_infeasible_targets():
    snapshot = sample()
    snapshot['mines'][0]['seats'][0]['complete'] = False
    decision = plan_dongtian_next_team(snapshot, supported_actions=frozenset({'occupy_empty'}))
    assert decision['status'] == 'runtime_incomplete'
