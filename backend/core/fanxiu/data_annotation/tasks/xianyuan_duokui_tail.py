from __future__ import annotations

"""Settlement-window exchange execution for 仙缘夺魁."""

from datetime import datetime
import re
from typing import Any

from sqlmodel import Session, select

from backend.core.fanxiu.activity.ranking_lifecycle import RankingOccurrence
from backend.core.fanxiu.activity.xianyuan_duokui import XIANYUAN_DUOKUI_CURRENCY_TYPE
from backend.core.fanxiu.data_annotation.ocr_spatial import (
    group_ocr_tokens as _group_ocr_tokens,
)
from backend.core.fanxiu.data_annotation.tasks.exchange_tail_planning import (
    authorize_exchange_purchase,
    ocr_contains_amount as _ocr_contains_amount,
    plan_exchange_tail_physical_actions,
    plan_exchange_tail_purchases,
    verify_exchange_purchase_counts,
    verify_exchange_wallet,
)
from backend.core.fanxiu.runtime_gui.common_shop_quantity import (
    set_verified_common_shop_quantity,
)
from backend.core.fanxiu.runtime_gui.activity_bottom_tab import (
    resolve_vertical_bottom_tab as resolve_magic_invasion_bottom_tab,
)
from backend.core.fanxiu.instrumentation.common_shop_buy_dialog import (
    read_common_shop_buy_dialog_snapshot,
)
from backend.core.fanxiu.instrumentation.runtime_memory import FanxiuRuntimeMemoryError
from backend.core.fanxiu.instrumentation.wallet import read_wallet_currency_snapshot
from backend.core.fanxiu.runtime_gui.exchange_navigation import open_exchange_shop_product


XIANYUAN_SHOP_GEOMETRY_SCENE = 559
COMMON_SHOP_DIALOG_SCENE = 566


def _compact(value: Any) -> str:
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "", str(value or ""))


def read_xianyuan_shop_wallet_from_ocr(context: Any, *, update: bool = True) -> tuple[int, int]:
    """Read the two exact activity-local counters from the open shop header."""

    lines = _group_ocr_tokens(context.full_frame_ocr_tokens(update=update))
    numeric_lines = [
        line
        for line in lines
        if re.fullmatch(r"\d+", _compact(line.get("text")))
    ]

    def amount_after(label: str) -> int:
        inline = []
        for line in lines:
            text = _compact(line.get("text"))
            match = re.fullmatch(re.escape(label) + r"(\d+)", text)
            if match:
                inline.append(int(match.group(1)))
        if len(inline) == 1:
            return inline[0]
        if len(inline) > 1:
            raise RuntimeError(f"{label}同行合并数值命中数为 {len(inline)}")
        labels = [line for line in lines if _compact(line.get("text")) == label]
        if len(labels) != 1:
            raise RuntimeError(f"{label}命中数为 {len(labels)}")
        row = labels[0]
        center_y = float(row.get("y") or 0) + float(row.get("h") or 0) / 2
        right = float(row.get("x") or 0) + float(row.get("w") or 0)
        candidates = [
            line
            for line in numeric_lines
            if float(line.get("x") or 0) >= right - 8
            and abs(
                float(line.get("y") or 0)
                + float(line.get("h") or 0) / 2
                - center_y
            ) <= 24
        ]
        if len(candidates) != 1:
            raise RuntimeError(f"{label}同行数值命中数为 {len(candidates)}")
        return int(_compact(candidates[0].get("text")))

    try:
        current = amount_after("当前拥有夺魁灵玉")
        cumulative = amount_after("活动期间累计夺魁灵玉")
        if current < 0 or cumulative < 0 or current > cumulative:
            raise RuntimeError(f"钱包数值不满足 0 <= 当前 {current} <= 累计 {cumulative}")
    except RuntimeError as exc:
        visible = " | ".join(_compact(line.get("text")) for line in lines)
        raise RuntimeError(
            f"仙缘_兑换收尾：钱包标题未唯一对齐：{exc}；{visible[:1000]}"
        ) from exc
    return current, cumulative


def _shop_ready(context: Any, *, attempts: int = 20, fail_if_missing: bool = True):
    """Recognize the shop from its labels without interpreting the coin glyph."""
    visible = ()
    for attempt in range(attempts):
        visible = tuple(
            _compact(line.get("text"))
            for line in _group_ocr_tokens(context.full_frame_ocr_tokens(update=True))
        )
        if all(any(label in line for line in visible) for label in (
            "兑换宝阁", "当前拥有夺魁灵玉", "活动期间累计夺魁灵玉",
        )):
            return True
        if attempt + 1 < attempts:
            yield from context.wait_action_settle(1.0)
    if fail_if_missing:
        raise RuntimeError(f"仙缘_兑换收尾：兑换宝阁标题未就绪：{' | '.join(visible)[:800]}")
    return False


def _stable_panel_wallet(context: Any, *, attempts: int = 5):
    last = ""
    previous: tuple[int, int] | None = None
    for _ in range(max(1, int(attempts))):
        try:
            wallet = read_xianyuan_shop_wallet_from_ocr(context, update=True)
            if wallet == previous:
                return wallet
            previous = wallet
            last = f"仙缘_兑换收尾：钱包等候连续两帧一致，当前 {wallet}"
        except RuntimeError as exc:
            last = str(exc)
            previous = None
        yield from context.wait_action_settle(1.0)
    raise RuntimeError(last or "仙缘_兑换收尾：兑换宝阁钱包未就绪")


def read_xianyuan_shop_wallet(
    context: Any, *, expected_balance: int | None = None, attempts: int = 5,
):
    """Read the native activity wallet and wait for a submitted debit to settle."""
    native_seen = False
    last_error = None
    for attempt in range(attempts):
        try:
            wallet = read_wallet_currency_snapshot(XIANYUAN_DUOKUI_CURRENCY_TYPE)
        except FanxiuRuntimeMemoryError as exc:
            last_error = exc
        else:
            native_seen = True
            current = int(wallet["exchange_currency"])
            cumulative = int(wallet["cumulative_currency"])
            if expected_balance is None or current == expected_balance:
                return current, cumulative, {
                    **wallet["evidence"],
                    "source": wallet["source"],
                    "wallet_type": XIANYUAN_DUOKUI_CURRENCY_TYPE,
                }
            last_error = RuntimeError(
                f"仙缘_兑换收尾：原生钱包未闭环为 {expected_balance}，当前 {current}"
            )
        if attempt + 1 < attempts:
            yield from context.wait_action_settle(0.75)
    if native_seen or expected_balance is not None:
        raise RuntimeError(f"仙缘_兑换收尾：扣款回读未确认，保留现场：{last_error}")
    # Some active instances have not materialized a WalletVO yet. The panel
    # can supply an opening budget, which is independently checked in #566.
    current, cumulative = yield from _stable_panel_wallet(context)
    return current, cumulative, {
        "source": "exact_open_xianyuan_shop_header_ocr",
        "wallet_type": XIANYUAN_DUOKUI_CURRENCY_TYPE,
    }


def _open_exchange_tab(context: Any, scene: int) -> None:
    lines = _group_ocr_tokens(context.full_frame_ocr_tokens(update=True))
    target = resolve_magic_invasion_bottom_tab(
        lines,
        tab_name="兑换宝阁",
        frame_width=900,
        frame_height=1600,
    )
    context.click_frame_point(scene, target.x, target.y)


def _wait_ended_home_ready(context: Any, *, attempts: int = 20, allow_active: bool = False):
    last = ""
    for _ in range(max(1, int(attempts))):
        tokens = context.full_frame_ocr_tokens(update=True)
        last = _compact("".join(str(token.get("text") or "") for token in tokens))
        if (
            "仙缘夺魁" in last
            and (allow_active or "活动已结束" in last)
            and "兑换宝阁" in last
        ):
            return True
        yield from context.wait_action_settle(1.0)
    raise RuntimeError(f"仙缘_兑换收尾：结束态主页业务文本未就绪：{last[:1000]}")


def _store_shop_wallet(
    session: Session,
    *,
    activity: Any,
    current: int,
    cumulative: int,
    wallet_evidence: dict[str, Any],
) -> None:
    captured_at = datetime.now().astimezone().isoformat(timespec="seconds")
    evidence = dict(activity.evidence or {})
    refresh = dict(evidence.get("refresh_status") or {})
    refresh.update({
        "currency": "updated",
        "currency_reason": "",
        "currency_stale": False,
        "currency_captured_at": captured_at,
    })
    evidence.update({
        "refresh_status": refresh,
        "currency_runtime": {
            **wallet_evidence,
            "same_window_shop_runtime": True,
        },
    })
    # The collector may have materialized this same schema moments earlier
    # while the generic WalletVO path was unavailable.  Invalidate only that
    # derived plan so the next read recomputes budgets from the exact panel
    # counters and the already-current V_ShowList purchase progress.
    exchange_plan = dict(evidence.get("exchange_plan") or {})
    exchange_plan["schema"] = 0
    evidence["exchange_plan"] = exchange_plan
    activity.current_currency = int(current)
    activity.cumulative_currency = int(cumulative)
    activity.captured_at = captured_at
    activity.evidence = evidence
    session.add(activity)


def execute_xianyuan_duokui_tail_checkpoint(
    runner: Any,
    ctx: dict[str, Any],
    payload: dict[str, Any],
    stop_event: Any,
    *,
    occurrence: RankingOccurrence,
    exchange_only: bool = False,
):
    from backend.core.fanxiu.activity.exchange_event import list_exchange_activity_snapshot
    from backend.core.fanxiu.activity.xianyuan_duokui import (
        collect_and_store_xianyuan_duokui_activity,
        ensure_xianyuan_duokui_activity,
    )
    from backend.core.fanxiu.data_annotation.effective_time import job_now
    from backend.core.fanxiu.activity.runtime_schedule import (
        read_fanxiu_activity_runtime_schedule,
    )
    from backend.core.fanxiu.data_annotation.schedule_navigation import (
        resolve_schedule_runtime_activity_targets,
        runtime_activity_entities_for_date,
    )
    from backend.db import engine
    from backend.models import FanxiuExchangeActivity

    del payload
    label = "仙缘_兑换收尾"
    now = job_now()
    if now.tzinfo is None:
        now = now.astimezone()
    from backend.core.fanxiu.activity.ranking_lifecycle import occurrence_prayer_exchange_window_contains
    allowed = (occurrence_prayer_exchange_window_contains(occurrence, now)
               if exchange_only else occurrence.end_at < now < occurrence.close_at)
    if not allowed:
        raise RuntimeError(f"{label}：当前不在正式结束后的兑换保留阶段")

    with Session(engine) as session:
        activity_id = ensure_xianyuan_duokui_activity(session)
        activity = session.get(FanxiuExchangeActivity, activity_id)
        if activity is None or (
            int(activity.cross_count) != int(occurrence.cross_count)
            or activity.end_date != occurrence.end_at.date().isoformat()
        ):
            raise RuntimeError(f"{label}：数据库实例与 Runtime occurrence 未对齐")
        session.commit()

    context = runner._behavior_tree_context(ctx, stop_event=stop_event)
    already_shop = yield from _shop_ready(context, attempts=2, fail_if_missing=False)
    if already_shop:
        context.click_shape_center(XIANYUAN_SHOP_GEOMETRY_SCENE, "返回")
        yield from context.wait_action_settle(1.0)
    yield from context.go_scene(66)
    # Use full-frame OCR before any inherited shape OCR touches this frame.
    # The current #66 variant exposes a healthy header/calendar to the full
    # detector while the two cropped shape reads may both return empty.
    schedule = read_fanxiu_activity_runtime_schedule(
        allow_discovery=True,
        force_refresh=True,
    )
    if not bool(schedule.get("available") and schedule.get("complete")):
        raise RuntimeError(f"{label}：Runtime 日程不可用或不完整")
    ui_today = datetime.now().astimezone().date()
    day_offset = (occurrence.end_at.date() - ui_today).days
    entities = runtime_activity_entities_for_date(
        schedule,
        r"仙缘夺魁",
        target_date=occurrence.end_at.date(),
    )
    exact_entities = tuple(
        entity
        for entity in entities
        if occurrence.runtime_id in str(entity.key).split("|")
    )
    if len(exact_entities) != 1:
        raise RuntimeError(
            f"{label}：Runtime 日程未唯一包含 occurrence {occurrence.runtime_id}"
        )
    for attempt in range(5):
        frame = context.cur_frame(update=True)
        lines = _group_ocr_tokens(context.full_frame_ocr_tokens(frame_data_url=frame))
        try:
            targets = resolve_schedule_runtime_activity_targets(
                header_lines=[line for line in lines if 190 <= float(line["y"]) < 340],
                calendar_lines=[line for line in lines if 295 <= float(line["y"]) < 750],
                runtime_entities=exact_entities,
                day_offset=day_offset,
                anchor_date=ui_today,
                expected_cross_count=occurrence.cross_count,
            )
            if len(targets) == 1:
                break
            raise RuntimeError(f"候选行数量 {len(targets)}")
        except RuntimeError as exc:
            if attempt == 4:
                from backend.core.fanxiu.data_annotation.scene_diagnostics import (
                    save_scene_diagnostic_frame,
                )

                evidence = save_scene_diagnostic_frame(
                    runner, frame, kind="xianyuan_exchange_calendar",
                    label="仙缘兑换日程未唯一对齐", expected_scene_ids=[66], matched_scene_id=66,
                )
                raise RuntimeError(
                    f"{label}：#66 未唯一对齐 occurrence {occurrence.runtime_id}：{exc}；{evidence}"
                ) from exc
            yield from context.wait_action_settle(1.0)
    context.click_frame_point(66, targets[0].x, targets[0].y)
    yield from context.wait_action_settle(0.8)
    yield from _wait_ended_home_ready(context, allow_active=exchange_only)
    _open_exchange_tab(context, 34)
    yield from _shop_ready(context)
    current, cumulative, wallet_evidence = yield from read_xianyuan_shop_wallet(context)
    with Session(engine) as session:
        detail = collect_and_store_xianyuan_duokui_activity(session, activity_id=activity_id)
        activity = session.get(FanxiuExchangeActivity, activity_id)
        if activity is None:
            raise RuntimeError(f"{label}：活动实例消失")
        _store_shop_wallet(
            session,
            activity=activity,
            current=current,
            cumulative=cumulative,
            wallet_evidence=wallet_evidence,
        )
        session.commit()
        detail = list_exchange_activity_snapshot(
            session,
            activity_type="xianyuan-duokui",
            activity_id=activity_id,
        ).selected_activity
    if detail is None or not bool(detail.exchange_plan.get("budget_ready")):
        raise RuntimeError(f"{label}：同窗口钱包与商店事实未形成可执行预算")

    purchases, retained_locked, planning = plan_exchange_tail_purchases(
        detail,
        run_date=occurrence.end_at.date(),
        label=label,
    )
    actions = plan_exchange_tail_physical_actions(
        detail.shop_items,
        purchases,
        label=label,
    )
    expected_wallet = int(current)
    executed: list[dict[str, Any]] = []

    for action in actions:
        if stop_event.is_set():
            raise InterruptedError()
        # Purchases can reorder the list and a retained scroll offset can
        # shift every visible row. Resolve the live row before each purchase.
        yield from open_exchange_shop_product(
            context,
            name=action.name,
            unit_price=action.unit_price,
            max_scrolls=len(detail.shop_items),
            shop_scene=XIANYUAN_SHOP_GEOMETRY_SCENE,
            label=label,
            prefer_current_viewport=True,
        )
        dialog = read_common_shop_buy_dialog_snapshot()
        if not dialog.get("complete") or dialog.get("goods_id") != action.goods_id:
            raise RuntimeError(
                f"{label}：购买框商品与计划 {action.goods_id}/{action.name} 不一致："
                f"{dialog.get('reason') or dialog.get('goods_id')}"
            )
        proof = yield from set_verified_common_shop_quantity(
            context,
            action.quantity,
            unit_price=action.unit_price,
            label=f"{label}/{action.name}",
            initial_snapshot=dialog,
        )
        if proof["snapshot"].get("goods_id") != action.goods_id:
            raise RuntimeError(f"{label}：调整数量后购买框商品已变化，拒绝购买")
        verify_exchange_wallet(
            expected_wallet,
            {"购买框 Runtime": proof["owned_currency"]},
            label=label,
            stage=f"购买 {action.name} 前",
        )
        cost, remaining_wallet = authorize_exchange_purchase(
            current_wallet=expected_wallet,
            quantity=action.quantity,
            unit_price=action.unit_price,
            reserved_tokens=planning["reserved_tokens"],
            name=action.name,
            label=label,
        )
        totals, total_text = context.ocr_numbers_in_shapes(
            COMMON_SHOP_DIALOG_SCENE,
            ("价格",),
            padding=8,
        )
        if not _ocr_contains_amount(totals, total_text, cost):
            raise RuntimeError(
                f"{label}：{action.name} 数量调整后总价未闭环为 {cost}，拒绝购买"
            )
        context.click_shape_center(COMMON_SHOP_DIALOG_SCENE, "购买")
        yield from read_xianyuan_shop_wallet(context, expected_balance=remaining_wallet)
        yield from _shop_ready(context)
        expected_wallet = remaining_wallet
        executed.append({
            "goods_id": action.goods_id,
            "name": action.name,
            "quantity": action.quantity,
            "unit_price": action.unit_price,
        })

    final_current, final_cumulative, wallet_evidence = yield from read_xianyuan_shop_wallet(
        context, expected_balance=expected_wallet if executed else None,
    )
    verify_exchange_wallet(
        int(planning["planned_remaining_tokens"]),
        {"商店": final_current, "执行账本": expected_wallet},
        label=label,
    )
    with Session(engine) as session:
        final_detail = collect_and_store_xianyuan_duokui_activity(session, activity_id=activity_id)
        verify_exchange_purchase_counts(
            detail.shop_items,
            final_detail.shop_items,
            purchases,
            label=label,
        )
        activity = session.get(FanxiuExchangeActivity, activity_id)
        if activity is None:
            raise RuntimeError(f"{label}：活动实例消失")
        _store_shop_wallet(
            session,
            activity=activity,
            current=final_current,
            cumulative=final_cumulative,
            wallet_evidence=wallet_evidence,
        )
        session.commit()

    # Purchase verification is already closed before navigation.  Returning
    # home is best-effort with respect to idempotency: a navigation failure
    # must never cause the irreversible batch to replay.
    try:
        context.click_shape_center(XIANYUAN_SHOP_GEOMETRY_SCENE, "返回")
        yield from context.wait_action_settle(1.0)
        yield from context.go_scene(34)
    except Exception as exc:  # pragma: no cover - exercised by live monitor
        runner._log("warning", f"{label}已完成兑换，但返回 #34 失败：{exc}")

    return {
        "status": "completed",
        "message": (
            f"仙缘 occurrence {occurrence.runtime_id} 兑换完成："
            f"兑换 {len(executed)} 种，余额 {final_current}"
        ),
        "activity_id": activity_id,
        "purchases": executed,
        "planning": planning,
        "currency_remaining": final_current,
        "retained_locked_goods_ids": sorted(retained_locked),
    }


__all__ = [
    "execute_xianyuan_duokui_tail_checkpoint",
    "read_xianyuan_shop_wallet",
    "read_xianyuan_shop_wallet_from_ocr",
]
