"""Exact static/runtime IDs captured from the 4/16-server replacement ladders."""
import pytest

from backend.core.fanxiu.activity.lingchong_jingwu import resolve_loaded_pet_talent_ladder_size


@pytest.mark.parametrize('base', [404290150, 1604290150])
def test_complete_replacement_signature_and_missing_or_changed_tier(base):
    targets = (50, 100, 200, 300, 400, 500, 700, 1000, 1500, 2000, 3000, 4000, 5000, 6000)
    rows = [{'id': base + (order + 14 if order <= 3 else order), 'sort': order,
             'finishCondition': [f'PetTalent|{target}']}
            for order, target in enumerate(targets, 1)]
    ids = [r['id'] for r in rows]
    assert resolve_loaded_pet_talent_ladder_size(rows, ids) == 14
    with pytest.raises(ValueError):
        resolve_loaded_pet_talent_ladder_size(rows, ids[:-1])
    changed = [dict(r) for r in rows]
    changed[-1]['finishCondition'] = ['PetTalent|5001']
    with pytest.raises(ValueError):
        resolve_loaded_pet_talent_ladder_size(changed, ids)
