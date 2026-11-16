"""Pure vacancy classification from the real occupied #342 first scene."""
import json
from copy import deepcopy
from pathlib import Path

from backend.core.fanxiu.data_annotation.tasks.dongtian_seating_job import (
    classify_dongtian_empty_master_target, classify_dongtian_empty_target,
)


def snapshot():
    return json.loads((Path(__file__).parent/'fixtures/fanxiu_dongtian_occupied_master_list.json').read_text(encoding='utf-8'))


TARGET = {'mine_id': 1, 'quality': 1, 'seat_id': 1}


def test_real_empty_id_list_means_target_occupied_not_permission_to_choose():
    assert classify_dongtian_empty_master_target(snapshot(), TARGET) == {
        'status': 'changed', 'reason': 'target_occupied', 'empty_ids': []}


def test_unique_empty_target_is_ready_without_modifying_facts():
    state = snapshot()
    state['mines'][0]['seats'][0]['empty'] = True
    prior = deepcopy(state)
    assert classify_dongtian_empty_master_target(state, TARGET)['status'] == 'ready'
    assert state == prior


def test_multiple_vacancies_do_not_authorize_ambiguous_picker():
    state = snapshot()
    for row in state['mines'][0]['seats'][:2]:
        row['empty'] = True
    assert classify_dongtian_empty_master_target(state, TARGET)['status'] == 'ambiguous'


def test_incomplete_data_does_not_enter_replan_as_known_occupied():
    for broken in ('summary', 'mine', 'seat', 'missing_target', 'union'):
        state = snapshot()
        if broken == 'summary':
            state['seating_summary_complete'] = False
        elif broken == 'mine':
            state['mines'][0]['seats_complete'] = False
        elif broken == 'seat':
            state['mines'][0]['seats'][0]['complete'] = False
        elif broken == 'missing_target':
            state['mines'][0]['seats'].pop(0)
        else:
            state['own_union_id'] = None
        assert classify_dongtian_empty_master_target(state, TARGET)['status'] == 'incomplete'


def test_changed_ownership_revokes_vacancy_intention():
    state = snapshot()
    state['mines'][0]['cross_union_id'] += 1
    assert classify_dongtian_empty_master_target(state, TARGET) == {
        'status': 'changed', 'reason': 'mine_owner_changed'}


def test_attendant_vacancy_uses_exact_quality_and_seat():
    state = snapshot()
    mine = state['mines'][0]
    mine['seats'] = [s for s in mine['seats'] if s['quality'] == 1]
    mine['seats'].append({'quality': 2, 'id': 8, 'complete': True, 'empty': False})
    target = {'mine_id': 1, 'quality': 2, 'seat_id': 8}
    assert classify_dongtian_empty_target(state, target) == {
        'status': 'changed', 'reason': 'target_occupied', 'empty_ids': []}
    mine['seats'][-1]['empty'] = True
    assert classify_dongtian_empty_target(state, target) == {'status': 'ready', 'empty_ids': [8]}
    mine['seats'][-1]['complete'] = False
    assert classify_dongtian_empty_target(state, target)['status'] == 'incomplete'
