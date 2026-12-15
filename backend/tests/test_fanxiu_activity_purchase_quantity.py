from __future__ import annotations

import pytest

from backend.core.fanxiu.data_annotation.tasks import activity_purchase
from backend.core.fanxiu.data_annotation.tasks.activity_purchase import ActivityPurchasePolicy


GOODS = 100
ITEM = 123
COST_ITEM = 147


class _Scene(int):
    @property
    def scene_id(self) -> int:
        return int(self)


class _Ctx:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def wait_scene(self, scenes=None, wait=5.0, *, required=True, label=""):
        self.calls.append(("wait_scene", tuple(scenes or ())))
        scene = tuple(scenes)[0] if scenes else 844
        if False:  # pragma: no cover - generator marker
            yield None
        return _Scene(scene)

    def wait_click(self, scene, shape, **kwargs):
        self.calls.append(("wait_click", scene, shape))
        if False:  # pragma: no cover - generator marker
            yield None

    def wait_action_settle(self, seconds):
        self.calls.append(("settle", seconds))
        if False:  # pragma: no cover - generator marker
            yield None


def _shop_snapshot(purchased: int) -> dict:
    return {
        "complete": True,
        "shop_base_id": 9,
        "currency_types": [COST_ITEM],
        "items": [{
            "goods_id": GOODS,
            "item_id": ITEM,
            "token_cost": 100,
            "discount": None,
            "purchase_limit": 20,
            "currency_type": COST_ITEM,
            "purchased_count": purchased,
        }],
    }


def _dialog(show_num: int) -> dict:
    return {
        "complete": True,
        "identity_complete": True,
        "goods_id": GOODS,
        "item_id": ITEM,
        "cost_item_id": COST_ITEM,
        "Price": 100,
        "maxNum": 20,
        "showNum": show_num,
        "HadPrice": 100000,
        "CanBuy": True,
        "isEnough": True,
    }


class _Policy(ActivityPurchasePolicy):
    def read_snapshot(self):
        return self._snapshots.pop(0)

    def open_offer(self, context, row, snapshot):
        if False:  # pragma: no cover - generator marker
            yield None
        return self._dialog


def _drain(generator):
    try:
        while True:
            next(generator)
    except StopIteration as stop:
        return stop.value


def _policy() -> _Policy:
    policy = _Policy(
        label="灵祖兑换",
        shop_scene=844,
        entry_scene=188,
        entry_pattern="灵祖",
        shop_base_id=9,
        cost_item_id=COST_ITEM,
        offers={GOODS: (ITEM, 100, None, 20)},
        dialog_scene=634,
        dialog_close="关闭",
        dialog_confirm="兑换（高风险）",
    )
    object.__setattr__(policy, "_snapshots", [_shop_snapshot(0), _shop_snapshot(20)])
    object.__setattr__(policy, "_dialog", _dialog(1))
    return policy


def _patch(monkeypatch, outcomes):
    import backend.core.fanxiu.instrumentation.common_shop_buy_dialog as dialog_module
    import backend.core.fanxiu.runtime_gui.common_shop_quantity as quantity_module

    calls = []

    def fake_set(context, desired, **kwargs):
        calls.append(desired)
        outcome = outcomes[len(calls) - 1]
        if isinstance(outcome, Exception):
            raise outcome
        if False:  # pragma: no cover - generator marker
            yield None
        return {"quantity": desired, "snapshot": _dialog(desired)}

    monkeypatch.setattr(quantity_module, "set_verified_common_shop_quantity", fake_set)
    monkeypatch.setattr(dialog_module, "read_common_shop_buy_dialog_snapshot", lambda: _dialog(1))
    return calls


def test_quantity_config_retries_after_popup_swallowed_first_attempt(monkeypatch):
    calls = _patch(monkeypatch, [RuntimeError("灵祖兑换：购买前数量 1 != 20"), None])
    context = _Ctx()

    result = _drain(_policy().buy_current_shop(context))

    assert calls == [20, 20]
    assert result["purchases"] == [{"goods_id": GOODS, "quantity": 20}]
    # The retry re-entered the interruption guard before each attempt.
    guard_calls = [c for c in context.calls if c == ("wait_scene", (634,))]
    assert len(guard_calls) == 2


def test_quantity_config_fails_closed_when_retry_also_blocked(monkeypatch):
    _patch(monkeypatch, [
        RuntimeError("灵祖兑换：购买前数量 1 != 20"),
        RuntimeError("灵祖兑换：购买前数量 1 != 20"),
    ])

    with pytest.raises(RuntimeError, match="购买前数量"):
        _drain(_policy().buy_current_shop(_Ctx()))
