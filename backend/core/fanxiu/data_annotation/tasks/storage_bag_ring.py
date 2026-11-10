"""Exact reward attribution for the two selected second-tier ring boxes."""
from collections.abc import Mapping
from datetime import datetime
from dataclasses import replace

from backend.core.fanxiu.storage_bag_usage import derive_storage_bag_open_delta


RING_INVENTORY_SOURCE = "BackpackMgr.Model.BackpackData._EquipGemItemDic"
RING_BOX_IDS = frozenset({19010195, 19010277})


def derive_ring_box_open_delta(before, after, *, target_base_id, target_instance_id,
                               catalog_cards_by_id, ring_before, ring_after,
                               targets, process_identity):
    """Use the independent ring inventory as the sole ring reward authority.

    The UI list also changes during background activities. Preserve unrelated
    positive item observations as evidence, without crediting them to this box.
    Generic inventory validation still rejects other consumption; ring inventory
    validation still requires exactly one allowed ring per consumed box.
    """
    initial = next(row for row in before["items"]
                   if str(row.get("instance_id")) == target_instance_id and not row.get("is_padding"))
    remaining = sum(row["num"] for row in after["items"]
                    if str(row.get("instance_id")) == target_instance_id and not row.get("is_padding"))
    rewards = verify_ring_reward_delta(ring_before, ring_after, targets=targets,
        opened_count=initial["num"] - remaining, process_identity=process_identity)
    delta = derive_storage_bag_open_delta(before, after, target_base_id=target_base_id,
        target_instance_id=target_instance_id, catalog_cards_by_id=catalog_cards_by_id,
        additional_rewards=rewards)
    observed = []
    # UI-derived rows have no reward_key; independently verified rows do.
    independent = {row["item_id"]: row["quantity"] for row in rewards}
    for row in delta.rewards:
        if row.get("reward_key"):
            continue
        base = row["item_id"]
        if base in targets:
            if row["quantity"] != independent.get(base, 0):
                raise ValueError("储物袋与独立灵环库存增量不一致")
        else:
            card = catalog_cards_by_id.get(str(base)) or {}
            if type(card.get("type")) is not int or card["type"] == 48:
                raise ValueError("储物袋出现未知类型或候选之外灵环增量")
            observed.append(row)
    return replace(delta, rewards=tuple(rewards)), tuple(observed)


def ring_box_reward_targets(box_card: Mapping, cards: Mapping) -> dict[int, str]:
    """Bind the configured one-ring candidates; other type48 boxes fail closed."""
    rewards = box_card.get("optional_gift_rewards") or []
    has_ring = any((cards.get(str(row.get("id"))) or {}).get("type") == 48
                   for row in rewards if isinstance(row, Mapping))
    if not has_ring:
        return {}
    if box_card.get("id") not in RING_BOX_IDS or not rewards:
        raise ValueError("灵环开箱只开放两种已授权二阶箱的独立原子入口")
    result = {}
    for reward in rewards:
        item_id = reward.get("id")
        card = cards.get(str(item_id)) or {}
        if (type(item_id) is not int or item_id <= 0 or item_id in result
                or reward.get("count") != 1 or card.get("type") != 48
                or card.get("sub_type") != 38 or not reward.get("name")):
            raise ValueError("灵环箱候选身份、类型或每箱1个契约不完整")
        result[item_id] = reward["name"]
    return result


def verify_ring_reward_delta(before: Mapping, after: Mapping, *, targets: Mapping[int, str],
                             opened_count: int, process_identity: tuple[int, int]) -> list[dict]:
    """Require exactly one attributed ring per consumed box and no other changes."""
    if type(opened_count) is not int or opened_count < 0 or not targets:
        raise ValueError("灵环收益验账需要实际开箱数量和完整候选")

    def totals(snapshot):
        evidence = snapshot.get("evidence") or {}
        if (snapshot.get("complete") is not True or snapshot.get("source") != RING_INVENTORY_SOURCE
                or (evidence.get("pid"), evidence.get("process_start_ticks")) != process_identity
                or not snapshot.get("fingerprint")):
            raise ValueError("灵环收益库存来源、完整性或进程身份不一致")
        result, seen = {}, set()
        for item in snapshot.get("items") or []:
            instance, base, quantity = (item.get(key) for key in ("instance_id", "base_id", "num"))
            if (not instance or instance in seen or type(base) is not int or base <= 0
                    or type(quantity) is not int or quantity <= 0):
                raise ValueError("灵环收益库存实例或数量无效")
            seen.add(instance)
            result[base] = result.get(base, 0) + quantity
        return result

    previous, current = totals(before), totals(after)
    if datetime.fromisoformat(after["captured_at"]) < datetime.fromisoformat(before["captured_at"]):
        raise ValueError("灵环动作后快照时间倒退")
    deltas = {base: current.get(base, 0) - previous.get(base, 0)
              for base in previous.keys() | current.keys()}
    if any(delta < 0 or (delta and base not in targets) for base, delta in deltas.items()):
        raise ValueError("灵环库存出现减少或候选之外增量")
    if sum(deltas.values()) != opened_count:
        raise ValueError("灵环实际收益与每箱1个及实际开箱量不一致")
    return [{"item_id": base, "reward_key": f"item:{base}", "name": targets[base],
             "quantity": delta} for base, delta in sorted(deltas.items()) if delta > 0]
