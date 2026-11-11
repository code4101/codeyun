from copy import deepcopy
from datetime import datetime
import time

import pytest

from backend.core.fanxiu.activity import xianyuan_gift_receipts as receipts


def inventory_evidence(observed=100):
    return {'pid': 1, 'process_start_ticks': 2, 'requested_item_ids': [37092001],
            'source': 'BackpackMgr.Model.BackpackData.ItemVoDic', 'read_only': True,
            'observed_at': observed, 'completed_at': observed + .1}


def facts(monkeypatch, tmp_path):
    monkeypatch.setattr(receipts, '_path', lambda: tmp_path / 'receipts.json')
    batch = {'action': 'gift', 'npc_id': 4005, 'runtime_index': 350, 'base_id': 37092001,
             'quantity': 80, 'progress_track': 'reset_favor', 'favor_before': 4000, 'expected_favor_after': 12000}
    before = {'runtime_complete': True, 'runtime_updated_at': 100,
              'runtime_debug': {'pid': 1, 'process_start_ticks': 2},
              'people': [{'npc_id': 4005, 'runtime_index': 350, 'reset_favor': 4000}]}
    after = deepcopy(before)
    after['runtime_updated_at'] = 101
    after['people'][0]['reset_favor'] = 12000
    return batch, before, after


def test_unresolved_action_blocks_replay_and_verified_effect_is_idempotent(monkeypatch, tmp_path):
    batch, before, after = facts(monkeypatch, tmp_path)
    row = receipts.begin_xianyuan_gift_action(batch, before, inventory_before=1111, inventory_before_evidence=inventory_evidence())
    with pytest.raises(RuntimeError, match='禁止重复'):
        receipts.begin_xianyuan_gift_action(batch, before, inventory_before=1111, inventory_before_evidence=inventory_evidence())
    settled = receipts.settle_xianyuan_gift_action(row['action_id'], after, inventory_after=1031, inventory_after_evidence=inventory_evidence(101))
    assert settled['effect']['favor_delta'] == 8000
    assert settled['status'] == 'verified'
    assert receipts.settle_xianyuan_gift_action(row['action_id'], {}, inventory_after=0, inventory_after_evidence=inventory_evidence(101)) == settled
    assert len(receipts.read_xianyuan_gift_actions()) == 1


def test_failed_observation_keeps_original_action_pending(monkeypatch, tmp_path):
    batch, before, after = facts(monkeypatch, tmp_path)
    row = receipts.begin_xianyuan_gift_action(batch, before, inventory_before=1111, inventory_before_evidence=inventory_evidence())
    after['people'][0]['reset_favor'] = 4000
    with pytest.raises(RuntimeError, match='禁止重放'):
        receipts.settle_xianyuan_gift_action(row['action_id'], after, inventory_after=1031, inventory_after_evidence=inventory_evidence(101))
    assert receipts.read_xianyuan_gift_actions()[0]['status'] == 'pending'
    with pytest.raises(RuntimeError, match='禁止重复'):
        receipts.begin_xianyuan_gift_action(batch, before, inventory_before=1031, inventory_before_evidence=inventory_evidence())


def test_stale_snapshot_cannot_settle_consumed_stock(monkeypatch, tmp_path):
    batch, before, after = facts(monkeypatch, tmp_path)
    row = receipts.begin_xianyuan_gift_action(batch, before, inventory_before=1111, inventory_before_evidence=inventory_evidence())
    after['runtime_updated_at'] = before['runtime_updated_at']
    with pytest.raises(RuntimeError, match='时间'):
        receipts.settle_xianyuan_gift_action(row['action_id'], after, inventory_after=1031, inventory_after_evidence=inventory_evidence(101))
    assert receipts.read_xianyuan_gift_actions()[0]['status'] == 'pending'


@pytest.mark.parametrize('consumed', [0, 1])
def test_zero_effect_requires_retained_selection_and_unchanged_stock(monkeypatch, tmp_path, consumed):
    batch, before, _ = facts(monkeypatch, tmp_path)
    before['people'][0].update(favor=12000, favor_level=12, reset_favor_level=4, rewards=[])
    row = receipts.begin_xianyuan_gift_action(batch, before, inventory_before=1111,
        inventory_before_evidence=inventory_evidence())
    # The receipt timestamp is owned by the provider; move only the test clock.
    moment = datetime.fromisoformat(row['created_at']).timestamp() + 40
    monkeypatch.setattr(time, 'time', lambda: moment + 1)
    after = deepcopy(before)
    after['runtime_updated_at'] = moment
    page = {'complete': True, 'npc_id': 4005, 'native_npc_id': 4005,
            'captured_at': moment + .3, 'quantity_modal': None,
            'selected_items': [{'base_id': 37092001, 'quantity': 80}],
            'evidence': {'pid': 1, 'process_start_ticks': 2}}
    args = dict(inventory_after=1111-consumed, inventory_after_evidence=inventory_evidence(moment),
                selected_page=page, scene_id=759)
    if consumed:
        with pytest.raises(RuntimeError, match='零效果'):
            receipts.reconcile_unapplied_xianyuan_gift_action(row['action_id'], after, **args)
        assert receipts.read_xianyuan_gift_actions()[0]['status'] == 'pending'
    else:
        settled = receipts.reconcile_unapplied_xianyuan_gift_action(row['action_id'], after, **args)
        assert settled['status'] == 'not_applied'
        assert settled['effect']['quantity'] == 0
        assert receipts.reconcile_unapplied_xianyuan_gift_action(row['action_id'], {}, **args) == settled
