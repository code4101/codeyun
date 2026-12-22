from __future__ import annotations

from datetime import date, datetime
from typing import Any

from backend.core.fanxiu.activity.beast_abyss import (
    collect_and_store_beast_abyss_shop,
    read_beast_abyss_currency_snapshot,
)
from backend.core.fanxiu.data_annotation.tasks.exchange_tail_planning import (
    ocr_contains_amount as _ocr_contains_amount,
    plan_exchange_tail_purchases,
    verify_exchange_detail as _detail_matches,
)
from backend.core.fanxiu.runtime_gui.common_shop_quantity import (
    set_verified_common_shop_quantity,
)
from backend.core.fanxiu.runtime_gui.exchange_navigation import open_exchange_shop_product
from backend.core.fanxiu.instrumentation.common_shop_buy_dialog import read_common_shop_buy_dialog_snapshot


BEAST_ABYSS_SHOP_SCENE = 536
COMMON_SHOP_DETAIL_SCENE = 566
BEAST_ABYSS_ROW_OCR_ALIASES = {"三阶灵环大宝匣": ("三阶灵环大宝厘",)}


def _exchange_dialog_maximum(row: Any, *, wallet: int, unit_price: int) -> int:
    """Return the quantity range actually selectable in the purchase dialog."""

    affordable = max(0, int(wallet) // int(unit_price))
    if int(row.purchase_limit) < 0:
        return affordable
    remaining_limit = max(
        0,
        int(row.purchase_limit) - int(row.purchased_count),
    )
    return min(remaining_limit, affordable)


def _validate_fresh_exchange_snapshot(
    detail: Any,
    evidence: dict[str, Any],
    *,
    attempt_started_at: datetime,
    label: str,
) -> None:
    """Reject retained or cross-process facts before/after physical purchases."""

    refresh = dict(evidence.get("refresh_status") or {})
    if (
        not bool(detail.currency_fact_fresh)
        or not bool(detail.shop_fact_fresh)
        or refresh.get("currency") != "updated"
        or refresh.get("shop") != "updated"
    ):
        raise RuntimeError(f"{label}：钱包或兑换宝阁不是本次刷新事实")
    try:
        currency_at = datetime.fromisoformat(str(detail.currency_captured_at or ""))
        shop_at = datetime.fromisoformat(str(detail.shop_snapshot_captured_at or ""))
    except ValueError as exc:
        raise RuntimeError(f"{label}：本次刷新时间水位无效") from exc
    watermark = attempt_started_at.replace(microsecond=0)
    if currency_at < watermark or shop_at < watermark:
        raise RuntimeError(f"{label}：钱包或兑换宝阁仍是本 attempt 之前的快照")
    currency_process = dict(evidence.get("currency_runtime") or {})
    shop_process = dict(evidence.get("shop") or {})
    currency_identity = (
        int(currency_process.get("pid") or 0),
        int(currency_process.get("process_start_ticks") or 0),
    )
    shop_identity = (
        int(shop_process.get("pid") or 0),
        int(shop_process.get("process_start_ticks") or 0),
    )
    if 0 in currency_identity or currency_identity != shop_identity:
        raise RuntimeError(f"{label}：钱包与兑换宝阁不来自同一游戏进程")


def _configure_beast_exchange_quantity(
    context: Any,
    *,
    quantity: int,
    unit_price: int,
    business_maximum: int,
    expected_wallet: int,
    label: str,
    initial_snapshot: dict[str, Any] | None = None,
):
    """Configure #566 and bind its Runtime proof to the Beast plan."""

    if int(quantity) > int(business_maximum):
        raise RuntimeError(f"{label}：计划数量超过业务可选上限")
    proof = yield from set_verified_common_shop_quantity(
        context,
        int(quantity),
        unit_price=int(unit_price),
        label=label,
        initial_snapshot=initial_snapshot,
    )
    if int(proof.get("maximum") or 0) < int(quantity):
        raise RuntimeError(f"{label}：运行态可选上限不足")
    if int(proof.get("owned_currency") or 0) != int(expected_wallet):
        raise RuntimeError(f"{label}：购买框余额与本批账本不一致")
    return proof


def execute_beast_abyss_exchange(
    runner: Any,
    ctx: dict[str, Any],
    *,
    activity_id: str,
    stop_event: Any,
):
    """Redeem one fresh Beast Abyss plan and retain every locked row."""

    from sqlmodel import Session

    from backend.db import engine
    from backend.models import FanxiuExchangeActivity

    label = "兽渊_兑换"
    context = runner._behavior_tree_context(ctx, stop_event=stop_event)
    _wait_scene_match = yield from context.wait_scene((BEAST_ABYSS_SHOP_SCENE, COMMON_SHOP_DETAIL_SCENE), wait=5.0, required=False)
    (scene_id, _score, _frame) = (
        (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
        if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
    )
    if scene_id == COMMON_SHOP_DETAIL_SCENE:
        context.click_shape_center(COMMON_SHOP_DETAIL_SCENE, "关闭详情")
        yield from context.wait_scene(
            [BEAST_ABYSS_SHOP_SCENE],
            wait=15.0,
            label=f"{label}：关闭遗留商品详情",
        )
    elif scene_id != BEAST_ABYSS_SHOP_SCENE:
        raise RuntimeError(f"{label}：要求从 #536 兑换宝阁开始")

    collection_started_at = datetime.now().astimezone()
    with Session(engine) as session:
        detail = collect_and_store_beast_abyss_shop(
            session,
            activity_id=activity_id,
            refresh_currency=True,
        )
        activity = session.get(FanxiuExchangeActivity, activity_id)
        if activity is None:
            raise RuntimeError(f"{label}：刷新后失去本期实例")
        collection_evidence = dict(activity.evidence or {})
        session.commit()
    _validate_fresh_exchange_snapshot(
        detail,
        collection_evidence,
        attempt_started_at=collection_started_at,
        label=label,
    )
    wallet = read_beast_abyss_currency_snapshot()
    if wallet.get("source") != "runtime_memory":
        raise RuntimeError(f"{label}：钱包没有提供 Runtime 实时事实")
    expected_wallet = int(wallet["exchange_currency"])
    if int(detail.current_currency) != expected_wallet:
        raise RuntimeError(
            f"{label}：商店与钱包不同窗：activity={detail.current_currency}, "
            f"wallet={expected_wallet}"
        )

    purchases, retained_locked, planning = plan_exchange_tail_purchases(
        detail,
        run_date=date.today(),
        label=label,
    )
    initial_counts = {
        int(row.goods_id): int(row.purchased_count) for row in detail.shop_items
    }
    initial_rows = {int(row.goods_id): row for row in detail.shop_items}
    reserved_tokens = int(planning["reserved_tokens"])
    executed: list[dict[str, Any]] = []

    # Allocation priority determines quantities; the physical visit order
    # follows the observed list to avoid repeatedly traversing its far tail.
    for action in sorted(purchases, key=lambda row: (int(row.source_order), int(row.goods_id))):
        if stop_event.is_set():
            raise InterruptedError()
        # Beast re-sorts equal-priority rows after a sold-out row moves to
        # the tail. Resolve each product from live name/price, rather than
        # extrapolating the initial V_ShowList by deleting completed rows.
        yield from open_exchange_shop_product(
            context, name=str(action.name), unit_price=int(action.unit_price),
            shop_scene=BEAST_ABYSS_SHOP_SCENE,
            max_scrolls=len(detail.shop_items) // 4 + 2, label=label,
            prefer_current_viewport=True,
            # #536's inertia moves >6 rows with the shared #519 .9/.8s
            # gesture, skipping whole products between 5-row viewports.
            # Slow half-page drags retain overlapping rows for name+price
            # matching; keep the other shop variants' proven gesture intact.
            traversal_ratio=0.5, traversal_duration_seconds=1.5,
            row_ocr_aliases=BEAST_ABYSS_ROW_OCR_ALIASES.get(str(action.name), ()),
        )
        identity = read_common_shop_buy_dialog_snapshot()
        if (not identity.get("complete") or not identity.get("identity_complete")
                or int(identity.get("goods_id") or 0) != int(action.goods_id)
                or int(identity.get("item_id") or 0) != int(initial_rows[int(action.goods_id)].item_id)):
            raise RuntimeError(f"{label}：{action.name} 原生购买框商品身份未对齐，禁止购买")
        _detail_matches(
            context,
            expected_name=action.name,
            expected_price=action.unit_price,
        )
        dialog_maximum = _exchange_dialog_maximum(
            initial_rows[int(action.goods_id)],
            wallet=expected_wallet,
            unit_price=int(action.unit_price),
        )
        quantity_proof = yield from _configure_beast_exchange_quantity(
            context,
            quantity=int(action.quantity),
            unit_price=int(action.unit_price),
            business_maximum=int(dialog_maximum),
            expected_wallet=expected_wallet,
            label=f"{label}/{action.name}",
            initial_snapshot=identity,
        )

        expected_total = int(action.quantity) * int(action.unit_price)
        if expected_wallet - expected_total < reserved_tokens:
            raise RuntimeError(
                f"{label}：{action.name} 将突破锁定资源保留额 {reserved_tokens}"
            )
        totals: list[int] = []
        total_text = ""
        for _ in range(3):
            price_frame = context.cur_frame(update=True)
            totals, total_text = context.ocr_numbers_in_shapes(
                COMMON_SHOP_DETAIL_SCENE,
                ("价格",),
                # Beast Abyss renders the total one token row below the common
                # label crop; 30px keeps the amount and wallet in the bounded
                # purchase panel while 8px only sees the label on real #566.
                padding=30,
                frame_data_url=price_frame,
            )
            if _ocr_contains_amount(totals, total_text, expected_total):
                break
            yield from context.wait_action_settle(0.4)
        if not _ocr_contains_amount(totals, total_text, expected_total):
            raise RuntimeError(
                f"{label}：{action.name} 数量调整后总价未闭环为 {expected_total}"
            )
        yield from context.click_shape_center_then_scene(
            COMMON_SHOP_DETAIL_SCENE,
            "购买",
            BEAST_ABYSS_SHOP_SCENE,
            timeout=15.0,
            label=f"{label}：购买 {action.name} 后返回宝阁",
        )
        expected_wallet -= expected_total
        executed.append({
            "goods_id": int(action.goods_id),
            "name": str(action.name),
            "quantity": int(action.quantity),
            "unit_price": int(action.unit_price),
            "quantity_proof": quantity_proof,
        })

    if expected_wallet != int(planning["planned_remaining_tokens"]):
        raise RuntimeError(f"{label}：物理动作没有完整核销理论预算")

    verification_started_at = datetime.now().astimezone()
    with Session(engine) as session:
        final_detail = collect_and_store_beast_abyss_shop(
            session,
            activity_id=activity_id,
            refresh_currency=True,
        )
        final_activity = session.get(FanxiuExchangeActivity, activity_id)
        if final_activity is None:
            raise RuntimeError(f"{label}：购买后失去本期实例")
        final_evidence = dict(final_activity.evidence or {})
        session.commit()
    _validate_fresh_exchange_snapshot(
        final_detail,
        final_evidence,
        attempt_started_at=verification_started_at,
        label=label,
    )
    final_rows = {int(row.goods_id): row for row in final_detail.shop_items}
    for purchase in purchases:
        original = next(
            row for row in detail.shop_items
            if int(row.goods_id) == int(purchase.goods_id)
        )
        if int(original.purchase_limit) < 0:
            continue
        expected_count = initial_counts[int(purchase.goods_id)] + int(purchase.quantity)
        actual = final_rows.get(int(purchase.goods_id))
        if actual is None or int(actual.purchased_count) != expected_count:
            raise RuntimeError(
                f"{label}：商品 {purchase.goods_id} 最终购买数没有闭环"
            )
    final_wallet = read_beast_abyss_currency_snapshot()
    if (
        final_wallet.get("source") != "runtime_memory"
        or int(final_detail.current_currency) != expected_wallet
        or int(final_wallet["exchange_currency"]) != expected_wallet
    ):
        raise RuntimeError(
            f"{label}：最终钱包未闭环为 {expected_wallet}"
        )
    return {
        "result": "success",
        "message": (
            f"{label}完成：兑换 {len(executed)} 种，"
            f"保留锁定 {len(retained_locked)} 种，余额 {expected_wallet}"
        ),
        "activity_id": activity_id,
        "purchases": executed,
        "planning": planning,
        "currency_remaining": expected_wallet,
        "current_scene": BEAST_ABYSS_SHOP_SCENE,
    }


__all__ = [
    "BEAST_ABYSS_EXCHANGE_COUNT_ASSETS",
    "_exchange_dialog_maximum",
    "execute_beast_abyss_exchange",
]
