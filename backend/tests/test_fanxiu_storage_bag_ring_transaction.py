"""Independent-inventory attribution contracts, without a simulated UI."""
from copy import deepcopy
import pytest

from backend.core.fanxiu.data_annotation.tasks.storage_bag_ring import (
    RING_INVENTORY_SOURCE, verify_ring_reward_delta, derive_ring_box_open_delta,
)


def observations():
    before = {"complete": True, "source": RING_INVENTORY_SOURCE, "fingerprint": "before",
              "captured_at": "2026-10-08T02:00:00+08:00",
              "evidence": {"pid": 1, "process_start_ticks": 2},
              "items": [{"instance_id": "ring", "base_id": 13010001, "num": 11},
                        {"instance_id": "other", "base_id": 13060000, "num": 5}]}
    after = deepcopy(before)
    after.update(fingerprint="after", captured_at="2026-10-08T02:00:02+08:00")
    after["items"][0]["num"] += 1
    return before, after


def verify(before, after):
    return verify_ring_reward_delta(before, after, targets={13010001: "二阶离火灵环"},
                                    opened_count=1, process_identity=(1, 2))


def test_one_consumed_box_requires_one_exact_independent_ring():
    rewards = verify(*observations())
    assert rewards == [{"item_id": 13010001, "reward_key": "item:13010001",
                        "name": "二阶离火灵环", "quantity": 1}]


@pytest.mark.parametrize("fault", ["empty", "excess", "other", "process", "source"])
def test_unattributed_or_wrong_source_changes_fail_closed(fault):
    before, after = observations()
    if fault == "empty": after["items"][0]["num"] -= 1
    elif fault == "excess": after["items"][0]["num"] += 1
    elif fault == "other": after["items"][1]["num"] += 1
    elif fault == "process": after["evidence"]["pid"] = 3
    else: after["source"] = "normal_backpack"
    with pytest.raises(ValueError): verify(before, after)


def box_observations():
    before = {"complete": True, "source": "active_backpack_panel_item_info_list",
              "fingerprint": "before", "items": [
                  {"instance_id": "box", "base_id": 19010195, "num": 1},
                  {"instance_id": "bell", "base_id": 30030014, "num": 10}]}
    after = deepcopy(before)
    after["fingerprint"] = "after"
    after["items"].pop(0)
    after["items"][0]["num"] = 13
    return before, after


def attribute(before, after):
    ring_before, ring_after = observations()
    return derive_ring_box_open_delta(before, after, target_base_id=19010195,
        target_instance_id="box", catalog_cards_by_id={
            "30030014": {"type": 87, "name": "虚天·请龙铃"},
            "13010001": {"type": 48, "name": "二阶离火灵环"},
            "13060000": {"type": 48}}, ring_before=ring_before, ring_after=ring_after,
        targets={13010001: "二阶离火灵环"}, process_identity=(1, 2))


def test_background_bag_gain_is_evidence_instead_of_box_yield():
    delta, unrelated = attribute(*box_observations())
    assert delta.opened_count == 1
    assert delta.rewards == tuple(verify(*observations()))
    assert unrelated == ({"item_id": 30030014, "name": "虚天·请龙铃", "quantity": 3},)


def test_same_ring_observed_in_two_inventories_is_counted_once():
    before, after = box_observations()
    after["items"].append({"instance_id": "new-ring", "base_id": 13010001, "num": 1})
    delta, _ = attribute(before, after)
    assert sum(row["quantity"] for row in delta.rewards) == 1


@pytest.mark.parametrize("base,quantity", [(13010001, 2), (13060000, 1), (999, 1)])
def test_conflicting_or_unknown_bag_ring_gains_fail_closed(base, quantity):
    before, after = box_observations()
    after["items"].append({"instance_id": "new-ring", "base_id": base, "num": quantity})
    with pytest.raises(ValueError): attribute(before, after)


def test_non_target_consumption_still_fails_closed():
    before, after = box_observations()
    after["items"][0]["num"] = 9
    with pytest.raises(ValueError): attribute(before, after)
