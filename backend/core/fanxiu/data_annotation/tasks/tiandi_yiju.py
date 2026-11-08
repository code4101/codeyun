from __future__ import annotations

"""天地弈局 target selection, dialog configuration, and bounded execution."""

from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
import re
import threading
import time
from typing import Any

from backend.core.fanxiu.activity.ranking_lifecycle import RankingOccurrence
from backend.core.fanxiu.data_annotation.effective_time import job_now
from backend.core.fanxiu.data_annotation.ocr_spatial import group_ocr_tokens
from backend.core.fanxiu.data_annotation.tasks.gameplay_rank_task_rewards import (
    GameplayRankTaskAssets,
    GameplayRankTaskTab,
    claim_gameplay_rank_task_tabs,
)
from backend.core.fanxiu.data_annotation.tasks.tiandi_yiju_config import (
    MASTER_SKILL_ITEM,
    QUADRUPLE_CHESS_TOKEN_ITEM,
    TIANDI_YIJU_AUTO_CONFIG_OPTIONS,
    plan_tiandi_yiju_auto_challenge_from_runtime,
)
from backend.core.fanxiu.data_annotation.tasks.tiandi_yiju_count import (
    TIANDI_YIJU_MAX_BATCH_ROUNDS,
    TiandiYijuCountAssets,
    read_tiandi_yiju_round_count,
    set_tiandi_yiju_funded_rounds,
    set_tiandi_yiju_round_count,
)
from backend.core.fanxiu.data_annotation.tasks.tiandi_yiju_yield import (
    record_tiandi_yiju_completed_batch,
    load_tiandi_yiju_yield_samples,
    plan_tiandi_yiju_batch_rounds,
)
from backend.core.fanxiu.instrumentation.tiandi_yiju import (
    PLAYABLE_ACTIVITY_IDS,
    read_tiandi_yiju_auto_dialog_snapshot,
    read_tiandi_yiju_recommended_target,
    read_tiandi_yiju_runtime_snapshot,
)
from backend.core.fanxiu.instrumentation.tiandi_yiju_task_rewards import (
    read_tiandi_yiju_task_reward_snapshot,
)
from backend.core.fanxiu.runtime_gui.activity_bottom_tab import (
    resolve_vertical_bottom_tab,
)


TIANDI_YIJU_HOME_SCENE = 677
TIANDI_YIJU_EXCHANGE_SCENE = 911
TIANDI_YIJU_BOARD_SCENE = 678
TIANDI_YIJU_PIECE_INFO_SCENE = 679
TIANDI_YIJU_AUTO_DIALOG_SCENE = 680
TIANDI_YIJU_RESULT_SCENE = 681
# The live result page closes only from its bottom safe area.
TIANDI_YIJU_RESULT_OVERLAY_SCENE: int | None = 692
TIANDI_YIJU_RESULT_CONFIRM_SHAPE = "点击屏幕关闭"
TIANDI_YIJU_TASK_SCORE_SCENE = 683
TIANDI_YIJU_TASK_CULTIVATION_SCENE = 684
TIANDI_YIJU_POINT_LIST_SCENE = 686
TIANDI_YIJU_ALLY_CONFIRM_SCENE = 687
TIANDI_YIJU_AUTO_RUNNING_SCENE = 690
TIANDI_YIJU_AUTO_COMPLETED_SCENE = 691
TIANDI_YIJU_ALLY_NO_REMINDER_SHAPE = "不再提醒"
TIANDI_YIJU_ALLY_CONFIRM_SHAPE = "仍要对弈"
TIANDI_YIJU_MASTER_SKILL_ITEM_ID = 100000008
TIANDI_YIJU_QUADRUPLE_TOKEN_ITEM_ID = 100000002

RuntimeReader = Callable[[], dict[str, Any]]


TIANDI_YIJU_TASK_ASSETS = GameplayRankTaskAssets(
    activity_label="天地弈局",
    home_scene_id=TIANDI_YIJU_HOME_SCENE,
    tabs=(
        GameplayRankTaskTab("修炼", 6, TIANDI_YIJU_TASK_CULTIVATION_SCENE, "修炼页签"),
        GameplayRankTaskTab("夺分", 7, TIANDI_YIJU_TASK_SCORE_SCENE, "夺分页签"),
    ),
)


def claim_tiandi_yiju_task_rewards(context: Any, *, activity_id: int):
    return (
        yield from claim_gameplay_rank_task_tabs(
            context,
            assets=TIANDI_YIJU_TASK_ASSETS,
            reader=lambda **options: read_tiandi_yiju_task_reward_snapshot(
                activity_id, **options
            ),
        )
    )


def _scene_id(value: Any) -> int:
    raw = getattr(value, "id", value)
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("天地弈局页面等待结果缺少场景编号") from exc


def _assert_safe_snapshot(snapshot: Mapping[str, Any], *, label: str) -> None:
    if not snapshot.get("ok") or not snapshot.get("available") or not snapshot.get("complete"):
        raise RuntimeError(f"天地弈局 {label} Runtime 事实不完整")
    if not snapshot.get("choose_state_loaded"):
        raise RuntimeError(f"天地弈局 {label} 资源开关状态未加载")


def _compact_ocr(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or ""))


def _full_frame_compact_ocr(context: Any, frame: Any) -> str:
    """Join authoritative Paddle lines when the legacy OCR string is empty."""

    reader = getattr(context, "full_frame_ocr_tokens", None)
    if not callable(reader):
        return ""
    return _compact_ocr(
        "".join(
            str(line.get("text") or "")
            for line in group_ocr_tokens(reader(frame))
        )
    )


def _recommended_piece_shape(context: Any, piece_id: int) -> Any:
    """Resolve one #686 point by Runtime id without duplicating its title map."""

    prefix = f"棋点{int(piece_id):03d}-"
    candidates = [
        shape
        for shape in context.view(TIANDI_YIJU_POINT_LIST_SCENE).get_shapes()
        if str(getattr(shape, "title", "") or "").startswith(prefix)
    ]
    if len(candidates) != 1:
        raise RuntimeError(
            f"天地弈局 Runtime 棋点 {int(piece_id)} 无法唯一对齐 #686 Shape："
            f"matches={len(candidates)}"
        )
    return candidates[0]


def _assert_dialog_shape_assets(context: Any, titles: list[str]) -> None:
    """Fail before GUI mutation when the formal #680 contract is incomplete."""

    available = {
        str(getattr(shape, "title", "") or "")
        for shape in context.view(TIANDI_YIJU_AUTO_DIALOG_SCENE).get_shapes()
    }
    missing = [title for title in titles if title not in available]
    if missing:
        raise RuntimeError(
            "天地弈局 #680 缺少正式 Shape，拒绝开始配置或次数调整："
            + ", ".join(missing)
        )


def _assert_tiandi_yiju_production_asset_contract(context: Any) -> None:
    """Reject the checkpoint before navigation while formal assets are incomplete."""

    count_assets = TiandiYijuCountAssets()
    _assert_dialog_shape_assets(
        context,
        [
            count_assets.count_region,
            count_assets.count_decrease,
            count_assets.count_increase,
            count_assets.count_slider_thumb,
            *[
                str(option["shape"])
                for option in TIANDI_YIJU_AUTO_CONFIG_OPTIONS
            ],
        ],
    )
    ally_confirm_shapes = {
        str(getattr(shape, "title", "") or "")
        for shape in context.view(TIANDI_YIJU_ALLY_CONFIRM_SCENE).get_shapes()
    }
    missing_ally_shapes = [
        title
        for title in (
            TIANDI_YIJU_ALLY_NO_REMINDER_SHAPE,
            TIANDI_YIJU_ALLY_CONFIRM_SHAPE,
        )
        if title not in ally_confirm_shapes
    ]
    if missing_ally_shapes:
        raise RuntimeError(
            "天地弈局 #687 盟友确认弹窗缺少正式 Shape："
            + ", ".join(missing_ally_shapes)
        )
    result_scene = TIANDI_YIJU_RESULT_OVERLAY_SCENE
    if result_scene is None:
        raise RuntimeError(
            "天地弈局『批战结束』结果浮层尚未接入正式 scene，"
            "拒绝在生产 checkpoint 中开始对弈"
        )
    available = {
        str(getattr(shape, "title", "") or "")
        for shape in context.view(result_scene).get_shapes()
    }
    if TIANDI_YIJU_RESULT_CONFIRM_SHAPE not in available:
        raise RuntimeError(
            f"天地弈局新版结果 scene #{result_scene} 缺少正式"
            f"『{TIANDI_YIJU_RESULT_CONFIRM_SHAPE}』Shape，拒绝开始对弈"
        )


def _wait_tiandi_yiju_auto_dialog_ready(context: Any, *, timeout: float = 20.0):
    """Accept #680 by its tightly cropped count, not the changing score bars."""

    deadline = time.monotonic() + float(timeout)
    while True:
        try:
            if read_tiandi_yiju_round_count(context, TiandiYijuCountAssets()) > 0:
                return TIANDI_YIJU_AUTO_DIALOG_SCENE
        except RuntimeError:
            pass
        if time.monotonic() >= deadline:
            raise TimeoutError("天地弈局挑战配置页未读到合法次数")
        yield from context.wait_action_settle(0.5)


def open_tiandi_yiju_recommended_target(
    context: Any,
    *,
    target_reader: RuntimeReader | None = None,
    recommendation_override: Mapping[str, Any] | None = None,
):
    """Open the exact Runtime-selected point through the verified #686 route."""

    landed = yield from context.wait_click_then_scene(
        TIANDI_YIJU_BOARD_SCENE,
        "弈局",
        TIANDI_YIJU_POINT_LIST_SCENE,
        timeout=20.0,
        label="天地弈局：打开精确棋点列表",
    )
    if _scene_id(landed) != TIANDI_YIJU_POINT_LIST_SCENE:
        raise RuntimeError("天地弈局未进入精确棋点列表")

    recommendation = (
        dict(recommendation_override)
        if recommendation_override is not None
        else (target_reader or read_tiandi_yiju_recommended_target)()
    )
    if not bool(recommendation.get("ok") and recommendation.get("complete")):
        raise RuntimeError("天地弈局 Runtime 推荐棋点事实不完整")
    target = dict(recommendation.get("target") or {})
    piece_id = int(target.get("piece_id") or 0)
    if piece_id <= 0:
        raise RuntimeError("天地弈局 Runtime 推荐棋点缺少有效 piece_id")
    context.click_shape_center(
        TIANDI_YIJU_POINT_LIST_SCENE,
        _recommended_piece_shape(context, piece_id),
    )
    yield from context.wait_action_settle(0.8)
    context.click_shape_center(TIANDI_YIJU_POINT_LIST_SCENE, "跳转")
    # The board camera transition is visibly asynchronous.  Waiting before
    # scene recognition prevents reading the still-present #686 frame.
    yield from context.wait_action_settle(2.5)
    landed = yield from context.wait_scene(
        [TIANDI_YIJU_PIECE_INFO_SCENE],
        wait=20.0,
        label=f"天地弈局：跳转棋点 {piece_id}",
    )
    if _scene_id(landed) != TIANDI_YIJU_PIECE_INFO_SCENE:
        raise RuntimeError(f"天地弈局未进入棋点 {piece_id} 信息页")
    return {"recommendation": dict(recommendation), "target": target}


def configure_tiandi_yiju_auto_dialog(
    context: Any,
    *,
    cross_count: int,
    reader: RuntimeReader | None = None,
    feature_item_available: Mapping[str, bool] | None = None,
):
    """Apply only Runtime-proven switch differences and verify the result."""

    resolved_reader = reader or read_tiandi_yiju_auto_dialog_snapshot
    before = resolved_reader()
    plan = plan_tiandi_yiju_auto_challenge_from_runtime(
        before,
        cross_count=int(cross_count),
        feature_item_available=feature_item_available,
    )
    _assert_dialog_shape_assets(
        context,
        [str(action["shape"]) for action in plan["actions"]],
    )
    for action in plan["actions"]:
        context.click_shape_center(
            TIANDI_YIJU_AUTO_DIALOG_SCENE,
            str(action["shape"]),
        )
        yield from context.wait_action_settle(0.6)
    after = resolved_reader()
    verified = plan_tiandi_yiju_auto_challenge_from_runtime(
        after,
        cross_count=int(cross_count),
        feature_item_available=feature_item_available,
    )
    if not verified["already_configured"]:
        pending = ", ".join(str(item["label"]) for item in verified["actions"])
        raise RuntimeError(f"天地弈局自动对弈配置未稳定生效：{pending}")
    return {"before": dict(before), "plan": plan, "after": dict(after)}


def run_tiandi_yiju_bounded_batch(
    context: Any,
    *,
    requested_rounds: int,
    cross_count: int,
    snapshot_reader: RuntimeReader | None = None,
    target_reader: RuntimeReader | None = None,
    recommendation_override: Mapping[str, Any] | None = None,
    verified_available_rounds: int | None = None,
    feature_item_available: Mapping[str, bool] | None = None,
):
    """Execute one bounded batch and return to #678 for re-planning."""

    requested = int(requested_rounds)
    available = int(verified_available_rounds or 0)
    if requested <= 0 or (
        requested > TIANDI_YIJU_MAX_BATCH_ROUNDS
        and (available <= 0 or requested > available)
    ):
        raise ValueError(
            f"天地弈局普通单批必须为 1..{TIANDI_YIJU_MAX_BATCH_ROUNDS} 次；"
            "更大批次必须位于 Runtime 精确证明的可用次数内"
        )
    _assert_tiandi_yiju_production_asset_contract(context)
    opened = yield from open_tiandi_yiju_recommended_target(
        context,
        target_reader=target_reader,
        recommendation_override=recommendation_override,
    )
    target = dict(opened["target"])
    # An unoccupied point needs exactly one round to establish ownership.
    if int(target.get("total_score") or 0) == 0:
        requested = 1

    yield from context.wait_click(TIANDI_YIJU_PIECE_INFO_SCENE, "对弈")
    yield from context.wait_action_settle(0.8)
    landed = yield from _wait_tiandi_yiju_auto_dialog_ready(context)
    if _scene_id(landed) != TIANDI_YIJU_AUTO_DIALOG_SCENE:
        raise RuntimeError("天地弈局未进入自动对弈设置")
    configured = yield from configure_tiandi_yiju_auto_dialog(
        context,
        cross_count=int(cross_count),
        reader=snapshot_reader,
        feature_item_available=feature_item_available,
    )
    # Every normal batch already carries a Runtime-proven resource ceiling.
    # Use one proportional drag even for the final 100 rounds; the live OCR
    # readback, rather than the requested number, is the consumed batch size.
    if available > 0:
        count_result = yield from set_tiandi_yiju_funded_rounds(
            context, requested, available
        )
    else:
        count_result = yield from set_tiandi_yiju_round_count(context, requested)
    requested = int(count_result["after"])
    result = yield from _start_one_tiandi_yiju_round_and_wait_result(
        context,
        timeout=max(120.0, float(requested) * 3.0),
    )

    if result.get("terminal_kind") not in {
        "direct_board", "legacy_scene", "new_result_overlay"
    }:
        raise RuntimeError("天地弈局结果缺少正式 scene/shape，保留现场")
    yield from close_tiandi_yiju_batch_results(
        context, initial_scene_id=int(result["scene_id"])
    )
    return {
        "requested_rounds": requested,
        "recommendation": dict(opened["recommendation"]),
        "target": target,
        "configuration": configured,
        "count": count_result,
        "result": result,
    }


def close_tiandi_yiju_batch_results(context: Any, *, initial_scene_id: int):
    """Drain native result layers in either order, stopping only at the board.

    A batch with a remaining single round can leave #681 underneath #692.
    Excluding the just-clicked layer prevents a stale frame from authorizing
    another click; the finite limit preserves unexpected UI for diagnosis.
    """
    from backend.core.fanxiu.behavior_tree.errors import SceneClickMismatch

    scene_id = int(initial_scene_id)
    result_shapes = {
        TIANDI_YIJU_RESULT_SCENE: "点击屏幕继续",
        TIANDI_YIJU_RESULT_OVERLAY_SCENE: TIANDI_YIJU_RESULT_CONFIRM_SHAPE,
        TIANDI_YIJU_AUTO_DIALOG_SCENE: "关闭",
    }
    for _ in range(6):
        if scene_id == TIANDI_YIJU_BOARD_SCENE:
            return scene_id
        shape = result_shapes.get(scene_id)
        if shape is None:
            raise RuntimeError(f"天地弈局结果关闭遇到未知场景 #{scene_id}")
        try:
            yield from context.wait_click(scene_id, shape)
        except SceneClickMismatch:
            # Native completion can advance between recognition and click.
            # The click guard rejected the action; observe the actual layer.
            landed = yield from context.wait_scene(
                [TIANDI_YIJU_BOARD_SCENE, *result_shapes], wait=10.0
            )
            scene_id = _scene_id(landed)
            continue
        yield from context.wait_action_settle(1.0)
        landed = yield from context.wait_scene(
            [candidate for candidate in [
                TIANDI_YIJU_BOARD_SCENE, *result_shapes
            ] if candidate != scene_id],
            wait=20.0,
            label="天地弈局：关闭结果层并返回棋盘",
        )
        next_scene = _scene_id(landed)
        if next_scene == scene_id:
            raise RuntimeError("天地弈局结果层关闭后未发生场景切换")
        scene_id = next_scene
    raise RuntimeError("天地弈局结果层超过六层，保留现场")


def _required_closing_currency(detail: Any, *, activity_id: str) -> int:
    """Consume the unified exchange plan without recalculating its target."""

    if detail is None or str(getattr(detail, "id", "")) != str(activity_id):
        raise RuntimeError("天地弈局兑换计划活动实例发生切换")
    if str(getattr(detail, "activity_type", "")) != "tiandi-yiju":
        raise RuntimeError("天地弈局兑换计划活动类型错误")
    if not bool(getattr(detail, "is_active", False)):
        raise RuntimeError("天地弈局兑换活动已不在有效期")
    plan = dict(getattr(detail, "exchange_plan", None) or {})
    if not bool(getattr(detail, "budget_ready", False)) or not bool(
        plan.get("budget_ready")
    ):
        reason = str(
            getattr(detail, "budget_block_reason", "")
            or plan.get("budget_block_reason")
            or "原因未知"
        )
        raise RuntimeError(f"天地弈局收尾道具预算 freshness 门禁失效：{reason}")
    closing = dict(dict(plan.get("target_budgets") or {}).get("收尾道具") or {})
    if "required_new_currency" not in closing:
        raise RuntimeError("天地弈局统一兑换计划缺少收尾道具 required_new_currency")
    gap = int(closing["required_new_currency"])
    if gap < 0:
        raise RuntimeError("天地弈局统一兑换计划的收尾道具缺口无效")
    return gap


def _closing_currency_targets(detail: Any, *, activity_id: str) -> tuple[int, int]:
    """Read the persisted target amounts captured while the shop was open."""

    _required_closing_currency(detail, activity_id=activity_id)
    plan = dict(getattr(detail, "exchange_plan", None) or {})
    closing = dict(dict(plan.get("target_budgets") or {}).get("收尾道具") or {})
    target_total = int(closing.get("target_total_tokens") or 0)
    target_remaining = int(closing.get("target_remaining_tokens") or 0)
    if target_total <= 0 or target_remaining < 0:
        raise RuntimeError("天地弈局统一兑换计划缺少有效的收尾道具目标金额")
    return target_total, target_remaining


def _wallet_identity(snapshot: Mapping[str, Any], *, currency_type: int) -> tuple[Any, ...]:
    evidence = dict(snapshot.get("evidence") or {})
    identity = (
        int(snapshot.get("currency_type") or 0),
        str(snapshot.get("source") or ""),
        int(evidence.get("pid") or 0),
        int(evidence.get("process_start_ticks") or 0),
    )
    if (
        identity[0] != int(currency_type)
        or identity[1] != "runtime_memory"
        or min(identity[2:]) <= 0
    ):
        raise RuntimeError(f"天地弈局钱包 Runtime 身份不完整：{identity!r}")
    return identity


def _run_tiandi_yiju_exchange_target_loop(
    context: Any,
    *,
    occurrence: RankingOccurrence,
    stop_event: threading.Event,
    max_batches: int = 1000,
    supply_executor: Callable[..., Any] | None = None,
    yield_samples: Iterable[Any] = (),
    yield_feature_specs: Iterable[Any] = (),
    feature_item_fractions: Mapping[str, float] | None = None,
):
    """Run one complete round per finite shop milestone under shared policy."""

    from backend.core.fanxiu.activity.exchange_challenge_planning import (
        exchange_challenge_milestones, plan_exchange_challenge_batch,
    )
    from backend.core.fanxiu.data_annotation.tasks.tiandi_yiju_yield import (
        TIANDI_YIJU_YIELD_LEDGER_KEY,
    )

    from sqlmodel import Session, select

    from backend.core.fanxiu.activity.exchange_event import (
        list_exchange_activity_snapshot,
    )
    from backend.core.fanxiu.activity.exchange_planning import (
        ExchangeYieldScatterSample,
        calculate_exchange_currency_gap,
    )
    from backend.core.fanxiu.instrumentation.backpack import (
        read_backpack_item_counts,
    )
    from backend.core.fanxiu.instrumentation.wallet import (
        read_wallet_currency_snapshot,
    )
    from backend.db import engine
    from backend.models import FanxiuExchangeActivity

    scatter_feature_specs = tuple(yield_feature_specs)
    allowed_feature_keys = {str(spec.key) for spec in scatter_feature_specs}
    with Session(engine) as session:
        activity = session.exec(
            select(FanxiuExchangeActivity).where(
                FanxiuExchangeActivity.activity_type == "tiandi-yiju",
                FanxiuExchangeActivity.instance_key == occurrence.instance_key,
            )
        ).first()
        if activity is None:
            raise RuntimeError("天地弈局缺少当前 occurrence 的通用活动实例")
        activity_id = str(activity.id)
        detail = list_exchange_activity_snapshot(
            session,
            activity_type="tiandi-yiju",
            activity_id=activity_id,
        ).selected_activity
        currency_type = int(getattr(detail, "currency_type", 0) or 0)
        target_total_tokens, target_remaining_tokens = _closing_currency_targets(
            detail,
            activity_id=activity_id,
        )
        persisted_samples = load_tiandi_yiju_yield_samples(
            dict(activity.evidence or {}),
            occurrence_instance_key=occurrence.instance_key,
            allowed_feature_keys=allowed_feature_keys,
        )
        milestones = exchange_challenge_milestones([item.model_dump() for item in detail.shop_items])
        completed_batches = [
            {"completed_attempts": int(row["rounds"]), "requested_attempts": int(row["rounds"]),
             "currency_delta": int(row["currency_delta"])}
            for row in dict(activity.evidence or {}).get(TIANDI_YIJU_YIELD_LEDGER_KEY, [])
            if row.get("occurrence_instance_key") == occurrence.instance_key
            and row.get("same_process_verified")
            and int(row.get("rounds") or 0) > 0 and int(row.get("currency_delta") or 0) > 0
        ]
    if currency_type <= 0:
        raise RuntimeError("天地弈局通用活动实例缺少棋符货币类型")

    from .gameplay_rank_reward_cadence import claim_initial_gameplay_rewards_once
    def claim_initial_rewards():
        yield from enter_tiandi_yiju_occurrence_home(context, occurrence=occurrence)
        return (yield from claim_tiandi_yiju_task_rewards(context, activity_id=occurrence.activity_id))
    completed_rounds = sum(row["completed_attempts"] for row in completed_batches)
    initial_rewards_checked = completed_rounds >= 100
    if initial_rewards_checked:
        yield from claim_initial_gameplay_rewards_once(occurrence, claim_initial_rewards)
    # At opening, an initialized wallet may omit this currency at zero.
    wallet_before = read_wallet_currency_snapshot(
        currency_type, allow_discovery=True, missing_as_zero=True,
    )
    wallet_identity = _wallet_identity(wallet_before, currency_type=currency_type)
    remaining_gap = calculate_exchange_currency_gap(
        target_total_tokens=target_total_tokens,
        target_remaining_tokens=target_remaining_tokens,
        current_currency=int(wallet_before["exchange_currency"]),
        cumulative_currency=int(wallet_before["cumulative_currency"]),
    )
    required_new_currency = int(remaining_gap.required_new_currency)
    total_rounds = 0
    batches: list[dict[str, Any]] = []
    locked_recommendation: dict[str, Any] | None = None
    scatter_samples = [*persisted_samples, *yield_samples]

    for _batch_index in range(max(1, int(max_batches))):
        if required_new_currency == 0:
            break
        if stop_event.is_set():
            raise InterruptedError()
        board = read_tiandi_yiju_runtime_snapshot()
        strength_item_id = int(board.get("strength_item_id") or 0)
        if strength_item_id <= 0:
            raise RuntimeError("天地弈局 Runtime 缺少仙弈盒物品 ID")
        item_counts, _ = read_backpack_item_counts(
            [
                strength_item_id,
                TIANDI_YIJU_MASTER_SKILL_ITEM_ID,
                TIANDI_YIJU_QUADRUPLE_TOKEN_ITEM_ID,
            ],
            manager_key="tiandi-yiju-batch-items",
        )
        available_rounds = int(board.get("natural_play_budget") or 0) + int(
            item_counts.get(strength_item_id, 0)
        )
        planning = plan_exchange_challenge_batch(
            milestones=milestones, current_currency=int(wallet_before["exchange_currency"]),
            cumulative_currency=int(wallet_before["cumulative_currency"]),
            samples=completed_batches, capacity=10**12,
            now=job_now(occurrence.end_at.tzinfo), activity_end_at=occurrence.end_at,
        )
        requested = int(planning["count"])
        if planning["status"] == "ready" and available_rounds < requested:
            if supply_executor is None:
                from backend.core.fanxiu.data_annotation.tasks.tiandi_yiju_supply import (
                    ensure_tiandi_yiju_round_supply,
                )

                supply_executor = ensure_tiandi_yiju_round_supply
            supply = yield from supply_executor(
                context,
                required_boxes=max(
                    0,
                    requested
                    - int(board.get("natural_play_budget") or 0),
                ),
            )
            if dict(supply or {}).get("status") == "supplied":
                yield from enter_tiandi_yiju_occurrence_home(context, occurrence=occurrence)
                context.click_shape_center(TIANDI_YIJU_HOME_SCENE, "进入弈局")
                yield from context.wait_scene(
                    [TIANDI_YIJU_BOARD_SCENE],
                    wait=40.0,
                    label="天地弈局：补给后返回棋盘",
                )
            board = read_tiandi_yiju_runtime_snapshot()
            if int(board.get("strength_item_id") or 0) != strength_item_id:
                raise RuntimeError("天地弈局补给前后仙弈盒物品 ID 变化")
            item_counts, _ = read_backpack_item_counts(
                [
                    strength_item_id,
                    TIANDI_YIJU_MASTER_SKILL_ITEM_ID,
                    TIANDI_YIJU_QUADRUPLE_TOKEN_ITEM_ID,
                ],
                manager_key="tiandi-yiju-batch-items-after-supply",
            )
            available_rounds = int(board.get("natural_play_budget") or 0) + int(
                item_counts.get(strength_item_id, 0)
            )
        planning = plan_exchange_challenge_batch(
            milestones=milestones, current_currency=int(wallet_before["exchange_currency"]),
            cumulative_currency=int(wallet_before["cumulative_currency"]),
            samples=completed_batches, capacity=available_rounds,
            now=job_now(occurrence.end_at.tzinfo), activity_end_at=occurrence.end_at,
        )
        if planning["status"] != "ready":
            status = {"completed": "completed", "deferred": "retained", "pass": "unavailable"}[planning["status"]]
            return {
                "status": status, "target_reached": planning["status"] == "completed",
                "rounds": total_rounds, "batch_count": len(batches), "batches": batches,
                "planning": planning, "required_new_currency": int(planning.get("gap") or 0),
                "message": ("天地弈局最高档保留至玩法末日" if planning["status"] == "deferred" else
                    f"天地弈局逐档挑战：{planning['reason']}；整轮需 {planning.get('needed', 0)} 次，可供 {available_rounds} 次"),
            }
        requested = int(planning["count"])
        feature_item_available = {
            MASTER_SKILL_ITEM: int(occurrence.cross_count) > 1
            and item_counts[TIANDI_YIJU_MASTER_SKILL_ITEM_ID] > 0,
            QUADRUPLE_CHESS_TOKEN_ITEM: int(occurrence.cross_count) > 1
            and item_counts[TIANDI_YIJU_QUADRUPLE_TOKEN_ITEM_ID] > 0,
        }
        batch = yield from run_tiandi_yiju_bounded_batch(
            context,
            requested_rounds=requested,
            cross_count=int(occurrence.cross_count),
            recommendation_override=locked_recommendation,
            verified_available_rounds=available_rounds,
            feature_item_available=feature_item_available,
        )
        actual_rounds = int(batch["requested_rounds"])
        batch_target = dict(batch["target"])
        if locked_recommendation is None:
            recommendation = dict(batch.get("recommendation") or {})
            if recommendation:
                locked_recommendation = recommendation

        wallet_after = read_wallet_currency_snapshot(
            currency_type,
            allow_discovery=False,
        )
        if _wallet_identity(wallet_after, currency_type=currency_type) != wallet_identity:
            raise RuntimeError("天地弈局批次前后游戏进程或钱包身份变化")
        current_delta = int(wallet_after["exchange_currency"]) - int(
            wallet_before["exchange_currency"]
        )
        cumulative_delta = int(wallet_after["cumulative_currency"]) - int(
            wallet_before["cumulative_currency"]
        )
        if current_delta <= 0 or cumulative_delta <= 0:
            raise RuntimeError("天地弈局批次后棋符钱包没有正向增长")
        if current_delta != cumulative_delta:
            raise RuntimeError("天地弈局批次余额与累计棋符增量不一致")

        feature_usage: dict[str, int] | None = {}
        if any(feature_item_available.values()):
            after_feature_counts, _ = read_backpack_item_counts(
                [
                    TIANDI_YIJU_MASTER_SKILL_ITEM_ID,
                    TIANDI_YIJU_QUADRUPLE_TOKEN_ITEM_ID,
                ],
                manager_key="tiandi-yiju-feature-items-after-batch",
            )
            feature_usage = {
                MASTER_SKILL_ITEM: int(
                    item_counts[TIANDI_YIJU_MASTER_SKILL_ITEM_ID]
                )
                - int(after_feature_counts[TIANDI_YIJU_MASTER_SKILL_ITEM_ID]),
                QUADRUPLE_CHESS_TOKEN_ITEM: int(
                    item_counts[TIANDI_YIJU_QUADRUPLE_TOKEN_ITEM_ID]
                )
                - int(after_feature_counts[TIANDI_YIJU_QUADRUPLE_TOKEN_ITEM_ID]),
            }
            if any(value < 0 or value > actual_rounds for value in feature_usage.values()):
                feature_usage = None
            elif feature_usage is not None:
                feature_usage = {
                    key: value for key, value in feature_usage.items() if value > 0
                }

        if feature_usage is not None and set(feature_usage).issubset(
            allowed_feature_keys
        ):
            scatter_samples.append(
                ExchangeYieldScatterSample(
                    exchange_currency_delta=current_delta,
                    attempt_count=actual_rounds,
                    feature_item_usage=tuple(sorted(feature_usage.items())),
                )
            )
        with Session(engine) as session:
            record_tiandi_yiju_completed_batch(
                session, activity_id=activity_id,
                occurrence_instance_key=occurrence.instance_key,
                batch_id=f"{wallet_identity[2]}:{wallet_identity[3]}:{wallet_after['cumulative_currency']}",
                rounds=actual_rounds,
                currency_delta=current_delta,
                process_identity=wallet_identity,
                feature_item_usage=feature_usage,
            )

        completed_rounds += actual_rounds
        if not initial_rewards_checked and completed_rounds >= 100:
            rewards = yield from claim_initial_gameplay_rewards_once(occurrence, claim_initial_rewards)
            initial_rewards_checked = True
            if not rewards.get("skipped"):
                # Keep task rewards outside the challenge-yield sample, then
                # use the post-reward wallet for the next milestone budget.
                wallet_after = read_wallet_currency_snapshot(currency_type, allow_discovery=False)
                if _wallet_identity(wallet_after, currency_type=currency_type) != wallet_identity:
                    raise RuntimeError("天地弈局首次领奖前后钱包实例变化")
        remaining_gap = calculate_exchange_currency_gap(
            target_total_tokens=target_total_tokens,
            target_remaining_tokens=target_remaining_tokens,
            current_currency=int(wallet_after["exchange_currency"]),
            cumulative_currency=int(wallet_after["cumulative_currency"]),
        )
        required_new_currency = int(remaining_gap.required_new_currency)
        batches.append(
            {
                "requested_rounds": actual_rounds,
                "piece_id": int(batch_target.get("piece_id") or 0),
                "currency_delta": current_delta,
                "required_new_currency_after": required_new_currency,
            }
        )
        total_rounds += actual_rounds
        completed_batches.append({"completed_attempts": actual_rounds,
            "requested_attempts": actual_rounds, "currency_delta": current_delta})
        wallet_before = wallet_after

    reached = required_new_currency == 0
    return {
        "status": "completed" if reached else "incomplete",
        "target_reached": reached,
        "rounds": total_rounds,
        "batch_count": len(batches),
        "batches": batches,
        "required_new_currency": required_new_currency,
        "message": (
            f"天地弈局收尾道具目标已满足，共完成 {total_rounds} 次对弈"
            if reached
            else f"天地弈局达到批次数上限，仍缺棋符 {required_new_currency}"
        ),
    }


def run_tiandi_yiju_exchange_target_loop(
    context: Any,
    *,
    occurrence: RankingOccurrence,
    stop_event: threading.Event,
    max_batches: int = 1000,
    yield_samples: Iterable[Any] = (),
    yield_feature_specs: Iterable[Any] = (),
    feature_item_fractions: Mapping[str, float] | None = None,
):
    """Read shop facts and challenge; collect rewards once after 100 runs."""

    # The opponent portrait changes the full-frame score of #677.  The caller
    # has already returned to the activity home, so validate the stable action
    # instead of re-navigating by the volatile scene score. Board Runtime is
    # validated after entering #678; opening #677 does not load its ranks.
    yield from _wait_tiandi_yiju_home_ready(context)
    task_rewards = {"skipped": True, "message": "首次100次后领奖与21:30补查独立于补档循环"}
    exchange_facts = yield from _refresh_tiandi_yiju_exchange_facts(
        context,
        occurrence=occurrence,
    )
    from backend.core.fanxiu.data_annotation.tasks.tiandi_yiju_tail import (
        execute_tiandi_yiju_exchange_tail,
    )

    if int(exchange_facts.get("required_new_currency", -1)) == 0:
        result = {
            "status": "completed",
            "target_reached": True,
            "rounds": 0,
            "batch_count": 0,
            "batches": [],
            "required_new_currency": 0,
            "message": "天地弈局收尾道具目标已满足，无需再次进入棋盘",
        }
        result["exchange_tail"] = yield from execute_tiandi_yiju_exchange_tail(
            None,
            {},
            occurrence=occurrence,
            stop_event=stop_event,
            context=context,
            start="home",
        )
        result["task_rewards"] = task_rewards
        result["exchange_facts"] = exchange_facts
        return result
    _assert_tiandi_yiju_production_asset_contract(context)
    context.click_shape_center(TIANDI_YIJU_HOME_SCENE, "进入弈局")
    yield from context.wait_scene(
        [TIANDI_YIJU_BOARD_SCENE],
        wait=40.0,
        label="天地弈局：进入棋盘",
    )
    result = yield from _run_tiandi_yiju_exchange_target_loop(
        context,
        occurrence=occurrence,
        stop_event=stop_event,
        max_batches=max_batches,
        yield_samples=yield_samples,
        yield_feature_specs=yield_feature_specs,
        feature_item_fractions=feature_item_fractions,
    )
    if result.get("target_reached"):
        # The board's exit lands in the world. Activity homes have a dynamic
        # occurrence identity, so enter through its public schedule gate.
        yield from enter_tiandi_yiju_occurrence_home(context, occurrence=occurrence)
        result["exchange_tail"] = yield from execute_tiandi_yiju_exchange_tail(
            None,
            {},
            occurrence=occurrence,
            stop_event=stop_event,
            context=context,
            start="home",
        )
    result["task_rewards"] = task_rewards
    result["exchange_facts"] = exchange_facts
    return result


def _wait_tiandi_yiju_home_ready(
    context: Any,
    *,
    reader: RuntimeReader | None = None,
    timeout: float = 35.0,
):
    """Wait for the stable home action before loading shop or chess-board facts.

    Opening the home does not load a playable board. Shop collection and
    board execution each validate their own Runtime facts after navigation.
    """

    deadline = time.monotonic() + float(timeout)
    last_text = ""
    while True:
        frame = context.cur_frame(update=True)
        lines = context.ocr_fragments_in_shapes(
            TIANDI_YIJU_HOME_SCENE,
            ["进入弈局"],
            frame_data_url=frame,
            crop=True,
        )
        last_text = " ".join(str(item.get("text") or "") for item in lines)
        if "进入弈局" in _compact_ocr(last_text):
            snapshot = reader() if reader is not None else None
            if snapshot is not None:
                _assert_safe_snapshot(snapshot, label="活动主页")
            return {"snapshot": snapshot, "ocr": last_text}
        if time.monotonic() >= deadline:
            raise TimeoutError(f"天地弈局主页未出现『进入弈局』：{last_text!r}")
        yield from context.wait_action_settle(0.8)


def _goto_tiandi_yiju_schedule(context: Any):
    """Open #66 through the observed #34 -> #477 -> #66 schedule route."""

    current = yield from context.current_scene()
    if current[0] == 682:
        landed = yield from context.wait_click_then_scene(
            682, "返回", [66, 34], timeout=15.0,
            label="天地弈局：离开赛后榜页",
        )
        if _scene_id(landed) == 66:
            return
    yield from context.go_scene(34)
    landed = yield from context.wait_click_then_scene(
        34,
        "日程",
        [66, 477],
        settle_seconds=0.8,
        timeout=25.0,
        label="天地弈局：打开日程入口",
    )
    if _scene_id(landed) == 477:
        landed = yield from context.wait_click_then_scene(
            477,
            "返回",
            [66],
            settle_seconds=0.8,
            timeout=25.0,
            label="天地弈局：从日程封面进入活动列表",
        )
    if _scene_id(landed) != 66:
        raise RuntimeError("天地弈局日程入口未到达 #66")


def enter_tiandi_yiju_occurrence_home(
    context: Any,
    *,
    occurrence: RankingOccurrence,
):
    """Enter this exact panel; shops remain accessible after scoring ends."""

    from backend.core.fanxiu.activity.runtime_schedule import (
        read_fanxiu_activity_runtime_schedule,
    )
    from backend.core.fanxiu.data_annotation.schedule_cards import (
        enter_schedule_occurrence_panel,
    )

    schedule = read_fanxiu_activity_runtime_schedule(
        allow_discovery=True,
        force_refresh=True,
    )
    if not bool(schedule.get("available") and schedule.get("complete")):
        raise RuntimeError("天地弈局 Runtime 日程不可用或不完整")
    current = yield from context.current_scene()
    if current[0] != 66:
        yield from _goto_tiandi_yiju_schedule(context)
    yield from enter_schedule_occurrence_panel(
        context,
        schedule,
        activity_id=occurrence.activity_id,
        runtime_id=occurrence.runtime_id,
        now=job_now(),
    )


def _refresh_tiandi_yiju_exchange_facts(
    context: Any,
    *,
    occurrence: RankingOccurrence,
    timeout: float = 20.0,
    return_to_home: bool = True,
):
    """Load the live exchange manager, persist it, then return to the home tab."""

    from sqlmodel import Session, select

    from backend.core.fanxiu.activity.tiandi_yiju import (
        collect_and_store_tiandi_yiju_activity,
    )
    from backend.core.fanxiu.instrumentation.runtime_memory import (
        FanxiuRuntimeMemoryError,
    )
    from backend.db import engine
    from backend.models import FanxiuExchangeActivity

    context.click_shape_center(TIANDI_YIJU_HOME_SCENE, "兑换宝阁")
    yield from context.wait_scene([TIANDI_YIJU_EXCHANGE_SCENE], wait=15)
    deadline = time.monotonic() + float(timeout)
    last_error = ""
    detail: Any | None = None
    while detail is None:
        try:
            with Session(engine) as session:
                activity = session.exec(
                    select(FanxiuExchangeActivity).where(
                        FanxiuExchangeActivity.activity_type == "tiandi-yiju",
                        FanxiuExchangeActivity.instance_key == occurrence.instance_key,
                    )
                ).first()
                if activity is None:
                    raise RuntimeError("天地弈局缺少当前 occurrence 的通用活动实例")
                detail = collect_and_store_tiandi_yiju_activity(
                    session,
                    activity_id=str(activity.id),
                )
        except (FanxiuRuntimeMemoryError, ValueError) as exc:
            last_error = str(exc)
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"天地弈局兑换宝阁 Runtime 未在期限内完整加载：{last_error}"
                ) from exc
            yield from context.wait_action_settle(0.8)

    if return_to_home:
        frame = context.cur_frame(update=True)
        lines = group_ocr_tokens(context.full_frame_ocr_tokens(frame))
        frame_width, frame_height = context.runner._frame_size(
            context.view(TIANDI_YIJU_HOME_SCENE).raw
        )
        target = resolve_vertical_bottom_tab(
            lines, tab_name="天地弈局",
            frame_width=frame_width, frame_height=frame_height,
        )
        context.click_frame_point(TIANDI_YIJU_HOME_SCENE, target.x, target.y)
        yield from context.wait_action_settle(0.8)
        yield from _wait_tiandi_yiju_home_ready(context)
    return {
        "activity_id": str(getattr(detail, "id", "") or ""),
        "instance_key": str(getattr(detail, "instance_key", "") or ""),
        "shop_item_count": len(getattr(detail, "shop_items", None) or []),
        "current_currency": int(getattr(detail, "current_currency", 0) or 0),
        "cumulative_currency": int(
            getattr(detail, "cumulative_currency", 0) or 0
        ),
        "required_new_currency": _required_closing_currency(
            detail,
            activity_id=str(getattr(detail, "id", "") or ""),
        ) if return_to_home else None,
    }


def _start_one_tiandi_yiju_round_and_wait_result(context: Any, *, timeout: float = 120.0):
    """Click once and accept a result overlay or the live direct-board terminal.

    #687 also covers the optional-item suggestion with the same confirmation
    layout. Continuing preserves the Runtime-verified dialog configuration;
    it never follows the suggestion to enable another consumable.
    """

    _wait_scene_match = yield from context.wait_scene([TIANDI_YIJU_ALLY_CONFIRM_SCENE], wait=5.0, required=False)
    (scene_id, _score, _frame) = (
        (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
        if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
    )
    if scene_id != TIANDI_YIJU_ALLY_CONFIRM_SCENE:
        yield from context.wait_click(TIANDI_YIJU_AUTO_DIALOG_SCENE, "对弈")
        yield from context.wait_action_settle(1.0)
    deadline = time.monotonic() + float(timeout)
    last_text = ""
    ally_confirmation_handled = False
    running_seen = False
    board_seen_at: float | None = None
    while True:
        candidates = [
            TIANDI_YIJU_BOARD_SCENE,
            TIANDI_YIJU_ALLY_CONFIRM_SCENE,
            TIANDI_YIJU_RESULT_SCENE,
            TIANDI_YIJU_AUTO_RUNNING_SCENE,
            TIANDI_YIJU_AUTO_COMPLETED_SCENE,
        ]
        if TIANDI_YIJU_RESULT_OVERLAY_SCENE is not None:
            candidates.append(TIANDI_YIJU_RESULT_OVERLAY_SCENE)
        _wait_scene_match = yield from context.wait_scene(candidates, wait=5.0, required=False)
        (scene_id, score, frame) = (
            (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
            if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
        )
        last_text = context.ocr_text(frame)
        compact = _compact_ocr(last_text)
        if not any(title in compact for title in ("批战结束", "挑战结束")):
            compact = _full_frame_compact_ocr(context, frame)
        if scene_id == TIANDI_YIJU_ALLY_CONFIRM_SCENE:
            if ally_confirmation_handled:
                raise RuntimeError("天地弈局对弈确认后弹窗仍未关闭")
            yield from context.wait_click(
                TIANDI_YIJU_ALLY_CONFIRM_SCENE,
                TIANDI_YIJU_ALLY_NO_REMINDER_SHAPE,
            )
            yield from context.wait_action_settle(0.4)
            yield from context.wait_click(
                TIANDI_YIJU_ALLY_CONFIRM_SCENE,
                TIANDI_YIJU_ALLY_CONFIRM_SHAPE,
            )
            ally_confirmation_handled = True
            yield from context.wait_action_settle(1.0)
            continue
        if scene_id == TIANDI_YIJU_AUTO_COMPLETED_SCENE:
            running_seen = True
            yield from context.wait_click(TIANDI_YIJU_AUTO_COMPLETED_SCENE, "确认")
            yield from context.wait_action_settle(0.8)
            continue
        if scene_id == TIANDI_YIJU_AUTO_RUNNING_SCENE:
            running_seen = True
        if scene_id == TIANDI_YIJU_RESULT_SCENE:
            return {
                "terminal_kind": "legacy_scene",
                "scene_id": scene_id,
                "score": score,
                "ocr": last_text,
            }
        if running_seen and scene_id == TIANDI_YIJU_BOARD_SCENE:
            if board_seen_at is None:
                board_seen_at = time.monotonic()
            elif time.monotonic() - board_seen_at >= 5.0:
                return {
                    "terminal_kind": "direct_board",
                    "scene_id": scene_id,
                    "score": score,
                    "ocr": last_text,
                }
        else:
            board_seen_at = None
        if (
            TIANDI_YIJU_RESULT_OVERLAY_SCENE is not None
            and scene_id == TIANDI_YIJU_RESULT_OVERLAY_SCENE
        ):
            return {
                "terminal_kind": "new_result_overlay",
                "scene_id": scene_id,
                "score": score,
                "ocr": last_text,
            }
        if (
            any(title in compact for title in ("批战结束", "挑战结束"))
            and "体力消耗" in compact
            and "个人棋符" in compact and "阵营棋符" in compact
        ):
            return {
                "terminal_kind": "new_result_overlay",
                "scene_id": TIANDI_YIJU_RESULT_OVERLAY_SCENE,
                "score": score,
                "ocr": compact,
            }
        if time.monotonic() >= deadline:
            raise TimeoutError(f"天地弈局唯一一局未出现结果终态：{last_text[:500]!r}")
        yield from context.wait_action_settle(1.0)


def execute_tiandi_yiju_daily_reconcile_checkpoint(
    runner: Any,
    ctx: dict[str, Any],
    stop_event: threading.Event,
    *,
    occurrence: RankingOccurrence,
    captured_at: datetime,
    required_fact_watermark: datetime,
):
    """Load this occurrence's shop before daily reconciliation; never purchase.

    V_ShowList belongs to the open exchange page. A world-page Runtime read
    cannot load it. Reuse the exact occurrence entry and existing shop loader,
    then validate the persisted facts without reading the now-closed shop again.
    Future preparation retains the reconcile API's normal waiting outcome.
    """
    from sqlmodel import Session
    from backend.core.fanxiu.activity.ranking_reconcile import (
        reconcile_ranking_occurrence, seed_ranking_occurrence,
    )
    from backend.db import engine

    if (
        captured_at < occurrence.prepare_at
        or captured_at < occurrence.start_at
        or captured_at > occurrence.close_at
    ):
        with Session(engine) as session:
            return reconcile_ranking_occurrence(
                session, occurrence,
                captured_at=captured_at.isoformat(timespec="seconds"),
                required_fact_watermark=required_fact_watermark,
            )
    with Session(engine) as session:
        seed_ranking_occurrence(
            session, occurrence,
            captured_at=captured_at.isoformat(timespec="seconds"),
        )
        session.commit()
    context = runner._behavior_tree_context(ctx, ctx.get("asset_tree_path"), stop_event=stop_event)
    yield from enter_tiandi_yiju_occurrence_home(context, occurrence=occurrence)
    settled = captured_at > occurrence.end_at
    if settled:
        yield from context.wait_scene([682], wait=15)
    else:
        yield from _wait_tiandi_yiju_home_ready(context)
    yield from _refresh_tiandi_yiju_exchange_facts(
        context, occurrence=occurrence, return_to_home=not settled,
    )
    with Session(engine) as session:
        result = reconcile_ranking_occurrence(
            session, occurrence,
            captured_at=captured_at.isoformat(timespec="seconds"),
            required_fact_watermark=required_fact_watermark,
            collect_live_facts=False,
        )
    if settled:
        # The complete exact shop snapshot proves its naturally loaded page.
        # Its common-shop Back exits the activity directly, including when the
        # scoring home tab has disappeared; do not navigate via that old tab.
        context.click_shape_center(TIANDI_YIJU_EXCHANGE_SCENE, "返回")
        yield from context.wait_scene([66, 34], wait=15)
    yield from context.go_scene(34)
    return result


def tiandi_yiju_board_closed_for_day(occurrence: RankingOccurrence, now: datetime) -> bool:
    """A multi-day occurrence can remain open between daily board sessions."""
    daily_close = datetime.combine(now.date(), occurrence.end_at.timetz())
    return daily_close <= now < occurrence.end_at and now.date() < occurrence.end_at.date()


def observe_tiandi_yiju_closed_group_stage(context: Any):
    """Check the real group-stage page before treating rewards as inaccessible."""
    deadline = time.monotonic() + 15
    switched = False
    while time.monotonic() < deadline:
        frame = context.cur_frame(update=True)
        lines = group_ocr_tokens(context.full_frame_ocr_tokens(frame_data_url=frame))
        text = _compact_ocr("".join(str(line.get("text") or "") for line in lines))
        if all(anchor in text for anchor in ("小组赛", "排位赛", "进入弈局", "外交")):
            if "小组赛已结束" in text and "任务" not in text:
                return True
            if not switched and "小组赛已结束" not in text:
                context.click_ocr_text(
                    TIANDI_YIJU_HOME_SCENE, "小组赛", in_shapes=["天地弈局标题"], frame_data_url=frame,
                )
                switched = True
        yield from context.wait_action_settle(0.8)
    return False


def execute_tiandi_yiju_checkpoint(
    runner: Any,
    ctx: dict[str, Any],
    payload: dict[str, Any],
    stop_event: threading.Event,
    *,
    occurrence: RankingOccurrence,
):
    """Enter the exact Runtime occurrence and run the exchange-target loop."""

    if occurrence.activity_id not in PLAYABLE_ACTIVITY_IDS:
        raise RuntimeError(f"天地弈局 activityId={occurrence.activity_id} 不是可操作棋盘")
    now = job_now(occurrence.end_at.tzinfo)
    # The occurrence spans both stages, but the next day's board does not
    # open when today's board closes. Today's missed checkpoint is terminal;
    # the next stage already has its own independently scheduled checkpoint.
    if tiandi_yiju_board_closed_for_day(occurrence, now):
        return {
            "status": "unavailable",
            "outcome": "missed_daily_board_window",
            "message": f"天地弈局：{now:%Y-%m-%d} 棋盘窗口已于 {occurrence.end_at:%H:%M} 关闭",
        }
    context = runner._behavior_tree_context(ctx, ctx.get("asset_tree_path"), stop_event=stop_event)
    yield from enter_tiandi_yiju_occurrence_home(
        context,
        occurrence=occurrence,
    )
    result = yield from run_tiandi_yiju_exchange_target_loop(
        context,
        occurrence=occurrence,
        stop_event=stop_event,
        max_batches=max(1, int(payload.get("max_batches") or 1000)),
    )
    if result.get("status") in {"completed", "incomplete"}:
        yield from context.go_scene(34)
    return result


__all__ = [
    "execute_tiandi_yiju_daily_reconcile_checkpoint",
    "execute_tiandi_yiju_checkpoint",
    "enter_tiandi_yiju_occurrence_home",
    "claim_tiandi_yiju_task_rewards",
    "configure_tiandi_yiju_auto_dialog",
    "open_tiandi_yiju_recommended_target",
    "run_tiandi_yiju_bounded_batch",
    "close_tiandi_yiju_batch_results",
    "run_tiandi_yiju_exchange_target_loop",
]
