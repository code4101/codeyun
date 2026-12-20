from __future__ import annotations

"""Settlement-window exchange tail for one Magic Invasion occurrence."""

from datetime import date, datetime
import re
import time
import logging
import statistics
from typing import Any

from sqlmodel import Session

from backend.core.fanxiu.activity.ranking_lifecycle import (
    EXCHANGE_TAIL_KIND,
    PRAYER_EXCHANGE_PRECLOSE_KIND,
    RankingOccurrence,
    occurrence_exchange_tail_window_contains,
)
from backend.core.fanxiu.data_annotation.ocr_spatial import (
    group_ocr_tokens as _group_ocr_tokens,
)
from backend.core.fanxiu.data_annotation.tasks.exchange_tail_planning import (
    authorize_exchange_purchase,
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
from backend.core.fanxiu.runtime_gui.exchange_navigation import open_exchange_shop_product
from backend.core.fanxiu.runtime_gui import ocr_name_similarity


MAGIC_SHOP_SCENE = 519
MAGIC_ENDED_HOME_SCENE = 522
COMMON_SHOP_DIALOG_SCENE = 566


class _MagicTailTiming:
    """Nonoverlapping wall stages include yield/queue waits and I/O, not CPU time.

    Stage aggregates summarize differing goods in this attempt; they are not
    repeated identical-work benchmarks. Never add aggregates to their samples.
    """
    def __init__(self, *, identity=None):
        self.identity = dict(identity or {})
        self.started_at = datetime.now().astimezone().isoformat()
        self.started = self.stage_started = time.perf_counter()
        self.stage = 'admission_and_navigation'
        self.goods_id = None
        self.samples = []

    def mark(self, stage, *, goods_id=None):
        now = time.perf_counter()
        self.samples.append({'stage': self.stage, 'goods_id': self.goods_id,
                             'seconds': now - self.stage_started, 'completed': True})
        self.stage, self.goods_id, self.stage_started = stage, goods_id, now

    def snapshot(self, *, completed):
        now = time.perf_counter()
        samples = self.samples + [{'stage': self.stage, 'goods_id': self.goods_id,
                                  'seconds': now - self.stage_started, 'completed': completed}]
        aggregates = {}
        for stage in {sample['stage'] for sample in samples}:
            group = [sample for sample in samples if sample['stage'] == stage]
            seconds = [sample['seconds'] for sample in group]
            aggregates[stage] = {'count': len(seconds), 'total_seconds': sum(seconds),
                                 'mean_seconds': statistics.fmean(seconds),
                                 'std_seconds': statistics.pstdev(seconds),
                                 'completed_count': sum(sample['completed'] for sample in group)}
        return {'identity': self.identity, 'started_at': self.started_at,
                'observed_at': datetime.now().astimezone().isoformat(),
                'elapsed_seconds': now - self.started, 'time_semantics': 'nonoverlapping_wall_stages',
                'samples': samples, 'aggregates': aggregates, 'completed': completed,
                'aggregation_semantics': 'same_attempt_different_goods_not_identical_benchmark'}


def _compact(value: Any) -> str:
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "", str(value or ""))


def open_magic_invasion_exchange_tab(context: Any, scene: int) -> None:
    """Open the shared Magic Invasion exchange tab from an activity subpage."""

    tokens = context.full_frame_ocr_tokens(update=True)
    target = resolve_magic_invasion_bottom_tab(
        _group_ocr_tokens(tokens),
        tab_name="兑换宝阁",
        frame_width=900,
        frame_height=1600,
    )
    context.click_frame_point(scene, target.x, target.y)


def _exchange_shop_business_ready(lines: list[dict[str, Any]]) -> bool:
    visible = [_compact(line.get("text")) for line in lines]
    title_ready = any(
        # The calligraphic heading can OCR 兑 as 免. The footer still has to
        # identify the exact exchange tab, alongside both wallet labels.
        re.search(r"[兑免]换宝阁", text) is not None
        and float(line.get("y") or 0) < 500
        and float(line.get("w") or 0) > float(line.get("h") or 0)
        for text, line in zip(visible, lines)
    )
    wallet_ready = any(
        re.search(r"当前拥有(?:位面)?魔晶", text) is not None
        for text in visible
    )
    total_ready = any(
        re.search(r"活动期间累计(?:位面)?魔晶", text) is not None
        for text in visible
    )
    try:
        resolve_magic_invasion_bottom_tab(
            lines,
            tab_name="兑换宝阁",
            frame_width=900,
            frame_height=1600,
        )
        tab_ready = True
    except RuntimeError:
        tab_ready = False
    return title_ready and wallet_ready and total_ready and tab_ready


def wait_magic_invasion_exchange_shop_ready(
    context: Any,
    *,
    label: str,
    attempts: int = 20,
    fail_if_missing: bool = True,
):
    """Wait for the shop by business text when the strict View scores 82%."""

    last_visible = ""
    started = time.monotonic()
    for _attempt in range(max(1, int(attempts))):
        lines = _group_ocr_tokens(context.full_frame_ocr_tokens(update=True))
        visible = [_compact(line.get("text")) for line in lines]
        last_visible = " | ".join(text for text in visible if text)
        if _exchange_shop_business_ready(lines):
            # 一次调用只记一行：尝试次数与总耗时决定“慢的是游戏过场还是
            # 我们的轮询节奏”，后续优化必须先看这条真实数据。
            context.runner._log(
                "detail",
                f"{label}：宝阁就绪等待 {_attempt + 1} 次尝试，"
                f"{time.monotonic() - started:.1f}s",
            )
            return True
        yield from context.wait_action_settle(1.0)
    if not fail_if_missing:
        return False
    raise RuntimeError(
        f"{label}：兑换宝阁业务终态未就绪：{last_visible[:1200]}"
    )


def _ui_calendar_day_offset(*, target_date: date, ui_today: date) -> int:
    """Map an occurrence date onto the currently rendered #66 calendar.

    ``job_now()`` is a business clock and may intentionally be advanced by a
    planned Scheduler run.  The game's ``今天`` column, however, follows the
    device wall clock.  Mixing the two selects yesterday's occurrence during
    an early 00:30 settlement rehearsal.
    """

    return (target_date - ui_today).days


def _resolve_exact_magic_calendar_fallback(
    *,
    calendar_lines: list[dict[str, Any]],
    runtime_entity: Any,
    day_offset: int,
    target_x: float,
) -> tuple[Any, ...]:
    """Recover one noisy title only when the instance qualifier stays exact."""

    from backend.core.fanxiu.data_annotation.schedule_navigation import (
        ScheduleActivityTarget,
    )

    payload = runtime_entity.payload
    activity_name = str(payload.get("name") or "魔道入侵")
    qualifier = str(
        payload.get("littleName")
        or payload.get("little_name")
        or payload.get("subtitle")
        or ""
    ).strip()
    if not qualifier:
        return ()
    title_rows = [
        row
        for row in calendar_lines
        if ocr_name_similarity(activity_name, str(row.get("text") or "")) >= 0.68
    ]
    qualifier_rows = [
        row
        for row in calendar_lines
        if ocr_name_similarity(qualifier, str(row.get("text") or "")) >= 0.90
    ]
    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for title in title_rows:
        title_x = float(title.get("x") or 0) + float(title.get("w") or 0) / 2
        title_y = float(title.get("y") or 0) + float(title.get("h") or 0) / 2
        for subtitle in qualifier_rows:
            subtitle_x = float(subtitle.get("x") or 0) + float(subtitle.get("w") or 0) / 2
            subtitle_y = float(subtitle.get("y") or 0) + float(subtitle.get("h") or 0) / 2
            if abs(title_x - subtitle_x) <= 90 and 0 < subtitle_y - title_y <= 80:
                pairs.append((title, subtitle))
    if len(pairs) != 1:
        return ()
    title, subtitle = pairs[0]
    return (
        ScheduleActivityTarget(
            day_offset=int(day_offset),
            x=float(target_x),
            y=float(title.get("y") or 0) + float(title.get("h") or 0) / 2,
            matched_text=(
                f"{str(title.get('text') or '').strip()} "
                f"{str(subtitle.get('text') or '').strip()}"
            ).strip(),
            runtime_key=str(runtime_entity.key),
            alignment_score=1.0,
        ),
    )


def _resolve_exact_magic_historical_date_cell(
    *,
    calendar_lines: list[dict[str, Any]],
    runtime_entity: Any,
    day_offset: int,
    target_x: float,
) -> tuple[Any, ...]:
    """Project one unique Magic row onto a historical date column.

    Ended gold cards sometimes omit their stylized qualifier from both the
    shared and cropped OCR.  This fallback is historical-only and retains the
    exact Runtime occurrence key.  The entered shop is still independently
    checked against the occurrence cross count before any purchase.
    """

    from backend.core.fanxiu.data_annotation.schedule_navigation import (
        ScheduleActivityTarget,
    )

    if int(day_offset) >= 0:
        return ()
    activity_name = str(runtime_entity.payload.get("name") or "魔道入侵")
    title_rows = [
        row
        for row in calendar_lines
        if ocr_name_similarity(activity_name, str(row.get("text") or "")) >= 0.90
    ]
    unique_rows: list[dict[str, Any]] = []
    for row in sorted(title_rows, key=lambda item: float(item.get("y") or 0)):
        center_y = float(row.get("y") or 0) + float(row.get("h") or 0) / 2
        if any(
            abs(
                center_y
                - (float(existing.get("y") or 0) + float(existing.get("h") or 0) / 2)
            )
            < 12
            for existing in unique_rows
        ):
            continue
        unique_rows.append(row)
    if len(unique_rows) != 1:
        return ()
    title = unique_rows[0]
    return (
        ScheduleActivityTarget(
            day_offset=int(day_offset),
            x=float(target_x),
            y=float(title.get("y") or 0) + float(title.get("h") or 0) / 2,
            matched_text=str(title.get("text") or "").strip(),
            runtime_key=str(runtime_entity.key),
            alignment_score=1.0,
        ),
    )






def execute_magic_invasion_tail_checkpoint(
    runner: Any,
    ctx: dict[str, Any],
    payload: dict[str, Any],
    stop_event: Any,
    *,
    occurrence: RankingOccurrence,
    exchange_only: bool = False,
):
    """Execute the original guarded tail and retain success/failure phase timing.

    Diagnostics never retry a purchase, change waits, or prove its game effect.
    Exact formal terminal receipts remain the execution/consumption authority.
    """
    attempt_id = str(payload.get('__scheduler_attempt_id') or '').strip()
    timing = _MagicTailTiming(identity={
        'scheduler_attempt_id': attempt_id or None,
        'binding_status': 'bound' if attempt_id else 'unbound',
        'runtime_id': occurrence.runtime_id,
        'instance_key': occurrence.instance_key,
        'activity_id': occurrence.activity_id,
        'checkpoint_kind': PRAYER_EXCHANGE_PRECLOSE_KIND if exchange_only else EXCHANGE_TAIL_KIND,
    })
    performance = None
    try:
        result = yield from _execute_magic_invasion_tail_checkpoint(
            runner, ctx, payload, stop_event, occurrence=occurrence,
            exchange_only=exchange_only, timing=timing)
    except BaseException as exc:
        try:
            performance = timing.snapshot(completed=False)
            exc.magic_tail_performance = performance
        except Exception as diagnostic_error:
            logging.getLogger(__name__).warning('Magic tail failure timing unavailable: %s', type(diagnostic_error).__name__)
        raise
    else:
        try:
            performance = timing.snapshot(completed=True)
            result['performance'] = performance
        except Exception as diagnostic_error:
            logging.getLogger(__name__).warning('Magic tail success timing unavailable: %s', type(diagnostic_error).__name__)
        return result
    finally:
        # A diagnostic storage failure cannot replace the original game error
        # or turn a successfully verified purchase into a business failure.
        try:
            from backend.core.fanxiu.data_annotation.kernel_scheduler_control import record_world_discovery
            if performance is not None:
                record_world_discovery('magic-tail-performance:' + str(occurrence.runtime_id), performance)
        except Exception as diagnostic_error:
            logging.getLogger(__name__).warning('Magic tail timing unavailable: %s', type(diagnostic_error).__name__)


def _execute_magic_invasion_tail_checkpoint(
    runner, ctx, payload, stop_event, *, occurrence, exchange_only, timing,
):
    """Refresh same-window facts, redeem by common policy, and verify wallet."""

    from backend.core.fanxiu.activity.magic_invasion import (
        collect_and_store_magic_invasion_activity,
    )
    from backend.core.fanxiu.activity.ranking_reconcile import seed_ranking_occurrence
    from backend.core.fanxiu.activity.runtime_schedule import (
        read_fanxiu_activity_runtime_schedule,
    )
    from backend.core.fanxiu.data_annotation.effective_time import job_now
    from backend.core.fanxiu.data_annotation.schedule_navigation import (
        ScheduleActivityTarget,
        parse_schedule_header,
        resolve_schedule_runtime_activity_targets,
        runtime_activity_entities_for_date,
    )
    from backend.core.fanxiu.instrumentation.wallet import (
        read_wallet_currency_snapshot,
    )
    from backend.db import engine

    del payload
    label = "魔道_兑换收尾"
    business_now = job_now()
    if business_now.tzinfo is None:
        business_now = business_now.astimezone()
    ui_today = datetime.now().astimezone().date()
    from backend.core.fanxiu.activity.ranking_lifecycle import occurrence_prayer_exchange_window_contains
    allowed = (occurrence_prayer_exchange_window_contains(occurrence, business_now)
               if exchange_only else occurrence_exchange_tail_window_contains(occurrence, business_now))
    if not allowed:
        raise RuntimeError(f"{label}：当前不在正式结束后的兑换保留阶段")

    schedule = read_fanxiu_activity_runtime_schedule(
        allow_discovery=True,
        force_refresh=True,
    )
    if not bool(schedule.get("available") and schedule.get("complete")):
        raise RuntimeError(f"{label}：Runtime 日程不可用或不完整")

    timing.mark('occurrence_projection')
    with Session(engine) as session:
        activity = seed_ranking_occurrence(
            session,
            occurrence,
            captured_at=business_now.isoformat(timespec="seconds"),
        )
        activity_id = str(activity.id)
        session.commit()

    timing.mark('shop_navigation')
    context = runner._behavior_tree_context(ctx, stop_event=stop_event)
    _wait_scene_match = yield from context.wait_scene((COMMON_SHOP_DIALOG_SCENE,), wait=5.0, required=False)
    (dialog_scene, _dialog_score, _dialog_frame) = (
        (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
        if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
    )
    if dialog_scene == COMMON_SHOP_DIALOG_SCENE:
        context.click_shape_center(COMMON_SHOP_DIALOG_SCENE, "关闭详情")
        yield from wait_magic_invasion_exchange_shop_ready(
            context,
            label=f"{label}：关闭上次安全拦截的购买框",
        )
    initial_shop_ready = yield from wait_magic_invasion_exchange_shop_ready(
        context,
        label=f"{label}：识别补跑起点",
        attempts=3,
        fail_if_missing=False,
    )
    if initial_shop_ready:
        # A previous fail-closed attempt may legitimately leave this exact
        # checkpoint inside its shop. Normalize through the annotated
        # activity return before asking the global navigator for #34/#66;
        # otherwise the intentionally OCR-heavy shop can be confused with an
        # unrelated full-frame candidate and safe navigation will refuse it.
        context.click_shape_center(MAGIC_SHOP_SCENE, "兑换宝阁标题")
        yield from context.wait_action_settle(0.35)
        context.click_shape_center(MAGIC_SHOP_SCENE, "返回")
        yield from context.wait_scene(
            [34,
            509,
            MAGIC_ENDED_HOME_SCENE],
            wait=20.0,
            label=f"{label}：从本期兑换宝阁返回活动主页",
        )
    _wait_scene_match = yield from context.wait_scene((34, 66), wait=5.0, required=False)
    (current_scene, _score, _frame) = (
        (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
        if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
    )
    if current_scene != 34:
        # Normalize every retry through the world.  Item-description overlays
        # can survive the shop's return action and corrupt #66 calendar OCR;
        # a fresh #34 -> #66 entry must not inherit that prior-attempt UI.
        yield from context.go_scene(34)
    yield from context.go_scene(66)
    # Item tooltips are global overlays and can survive scene navigation.
    # The annotated #66 title has no jump/action; tapping it dismisses the
    # overlay before any calendar OCR or qualifier comparison.
    context.click_shape_center(66, "日程")
    yield from context.wait_action_settle(0.35)
    yield from context.wait_scene([66], wait=10.0, label=f"{label}：清理日程浮层")
    # Settlement cards may have left the rotating promo carousel even though
    # their dated calendar cell and shop are still open.  Resolve the exact
    # historical cell from Runtime identity + visible date axis, then click
    # that cell (calendar clicks enter the activity directly).
    # Use the full-frame detector first. On the current #66 variant, invoking
    # inherited shape OCR first can populate an empty cache entry for the same
    # frame and hide otherwise healthy calendar text.
    header_lines: list[dict[str, Any]] = []
    calendar_lines: list[dict[str, Any]] = []
    for _attempt in range(3):
        full_lines = _group_ocr_tokens(context.full_frame_ocr_tokens(update=True))
        header_lines = [line for line in full_lines if 200 <= float(line["y"]) < 340]
        calendar_lines = [line for line in full_lines if 295 <= float(line["y"]) < 750]
        if header_lines and calendar_lines:
            break
        yield from context.wait_action_settle(1.0)
        yield from context.wait_scene([66], wait=10.0, label=f"{label}：等待日程稳定")
    entities = runtime_activity_entities_for_date(
        schedule,
        r"魔道入侵",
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
    day_offset = _ui_calendar_day_offset(
        target_date=occurrence.end_at.date(),
        ui_today=ui_today,
    )
    try:
        targets = resolve_schedule_runtime_activity_targets(
            header_lines=header_lines,
            calendar_lines=calendar_lines,
            runtime_entities=exact_entities,
            day_offset=day_offset,
            anchor_date=ui_today,
            expected_cross_count=int(occurrence.cross_count),
        )
    except RuntimeError as exc:
        resolution_error = exc
        targets = ()
        # Stylized gold activity cards can be completely absent from shared
        # full-frame Paddle tokens even while they are plainly visible.  Run
        # one targeted OCR pass over the formal #66 header/calendar shapes
        # before falling back to any weaker identity rule.
        cropped_tokens = context.ocr_tokens_in_shapes(
            66,
            ("表头", "日历"),
            padding=0,
            crop=True,
        )
        cropped_lines = _group_ocr_tokens(cropped_tokens)
        cropped_header = [
            line for line in cropped_lines if 200 <= float(line["y"]) < 340
        ]
        cropped_calendar = [
            line for line in cropped_lines if 295 <= float(line["y"]) < 750
        ]
        if cropped_header and cropped_calendar:
            try:
                targets = resolve_schedule_runtime_activity_targets(
                    header_lines=cropped_header,
                    calendar_lines=cropped_calendar,
                    runtime_entities=exact_entities,
                    day_offset=day_offset,
                    anchor_date=ui_today,
                    expected_cross_count=int(occurrence.cross_count),
                )
                header_lines = cropped_header
                calendar_lines = cropped_calendar
            except RuntimeError as cropped_exc:
                resolution_error = cropped_exc
        # OCR may corrupt only the small ``(预赛)`` qualifier while the main
        # title, exact date column and Runtime occurrence remain unambiguous.
        # Permit that narrow three-fact alignment instead of weakening the
        # shared scorer globally.
        if not targets:
            header = parse_schedule_header(header_lines, anchor_date=ui_today)
            target_x = header.x_for_day_offset(day_offset)
            targets = _resolve_exact_magic_calendar_fallback(
                calendar_lines=calendar_lines,
                runtime_entity=exact_entities[0],
                day_offset=day_offset,
                target_x=target_x,
            )
        if not targets:
            targets = _resolve_exact_magic_historical_date_cell(
                calendar_lines=calendar_lines,
                runtime_entity=exact_entities[0],
                day_offset=day_offset,
                target_x=target_x,
            )
        if not targets:
            visible = " | ".join(
                str(item.get("text") or "").strip()
                for item in calendar_lines
                if str(item.get("text") or "").strip()
            )
            raise RuntimeError(
                f"{resolution_error}；当前日历OCR={visible[:1200]}"
            ) from resolution_error
    exact = [
        target
        for target in targets
        if occurrence.runtime_id in target.runtime_key.split("|")
    ]
    if len(exact) != 1:
        raise RuntimeError(
            f"{label}：历史日程单元格未唯一对齐 occurrence {occurrence.runtime_id}"
        )
    context.click_frame_point(66, exact[0].x, exact[0].y)
    yield from context.wait_scene(
        [509,
        519,
        520,
        521,
        MAGIC_ENDED_HOME_SCENE],
        wait=30.0,
        label=f"{label}：等待结束态活动页",
    )
    _wait_scene_match = yield from context.wait_scene((509, 519, 520, 521, MAGIC_ENDED_HOME_SCENE), wait=5.0, required=False)
    (scene, _score, _frame) = (
        (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
        if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
    )
    if scene != MAGIC_SHOP_SCENE:
        if scene not in {509, 520, 521, MAGIC_ENDED_HOME_SCENE}:
            raise RuntimeError(f"{label}：活动页场景无法对齐：{scene}")
        open_magic_invasion_exchange_tab(context, int(scene))
    yield from wait_magic_invasion_exchange_shop_ready(context, label=label)

    timing.mark('initial_shop_projection')
    with Session(engine) as session:
        runtime_period_override = {
            "game_activity_id": int(occurrence.activity_id),
            "cross_count": int(occurrence.cross_count),
            "start_date": occurrence.start_at.date().isoformat(),
            "end_date": occurrence.end_at.date().isoformat(),
            "captured_at": business_now.isoformat(timespec="seconds"),
            "record_id": f"context:{occurrence.runtime_id}",
            "packet_id": f"context:{occurrence.runtime_id}",
            "world_level": int(occurrence.world_level),
            "runtime_id": occurrence.runtime_id,
        }
        detail = collect_and_store_magic_invasion_activity(
            session,
            activity_id=activity_id,
            collect_runtime_shop=True,
            runtime_period_override=runtime_period_override,
        )
        session.commit()

    timing.mark('wallet_and_planning')
    # The client omits an event currency at exact zero (GetCurrencyByType
    # then returns 0); the shop balance check below still fails closed if the
    # page shows a non-zero amount.
    wallet = read_wallet_currency_snapshot(
        int(detail.currency_type),
        allow_discovery=False,
        missing_as_zero=True,
    )
    expected_wallet = int(wallet["exchange_currency"])
    verify_exchange_wallet(
        expected_wallet,
        {"商店": detail.current_currency},
        label=label,
        stage="购买前",
    )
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
    executed: list[dict[str, Any]] = []

    # Allocation is fixed by Runtime business priority, but completed rows do
    # not have a stable remove/reorder contract across shop variants.  Walk
    # monotonically downward and require live name+unit-price row identity
    # before every click; the dialog check remains an independent second gate.
    remaining_scroll_budget = len(detail.shop_items) + 5
    for action in actions:
        if stop_event.is_set():
            raise InterruptedError()
        timing.mark('product_navigation', goods_id=action.goods_id)
        yield from open_exchange_shop_product(
            context,
            name=action.name,
            unit_price=action.unit_price,
            max_scrolls=remaining_scroll_budget,
            shop_scene=MAGIC_SHOP_SCENE,
            label=label,
            # #519 惯性位移可超过手势长度。保留相邻画面重叠，让被顶部公告遮挡的商品在另一页可读。
            traversal_ratio=0.58,
        )
        timing.mark('quantity_verification', goods_id=action.goods_id)
        quantity_proof = yield from set_verified_common_shop_quantity(
            context,
            action.quantity,
            unit_price=action.unit_price,
            label=f"{label}/{action.name}",
        )
        _cost, remaining_wallet = authorize_exchange_purchase(
            current_wallet=expected_wallet,
            quantity=action.quantity,
            unit_price=action.unit_price,
            reserved_tokens=planning["reserved_tokens"],
            name=action.name,
            label=label,
        )
        timing.mark('purchase_and_shop_return', goods_id=action.goods_id)
        context.click_shape_center(COMMON_SHOP_DIALOG_SCENE, "购买")
        yield from wait_magic_invasion_exchange_shop_ready(
            context,
            label=f"{label}：购买 {action.name} 后返回宝阁",
        )
        expected_wallet = remaining_wallet
        executed.append({
            "goods_id": action.goods_id,
            "name": action.name,
            "quantity": action.quantity,
            "unit_price": action.unit_price,
            "quantity_proof": quantity_proof,
        })

    timing.mark('final_shop_projection')
    with Session(engine) as session:
        final_detail = collect_and_store_magic_invasion_activity(
            session,
            activity_id=activity_id,
            collect_runtime_shop=True,
            runtime_period_override=runtime_period_override,
        )
        session.commit()
    timing.mark('final_count_and_wallet_verification')
    verify_exchange_purchase_counts(
        detail.shop_items,
        final_detail.shop_items,
        purchases,
        label=label,
    )
    final_wallet = read_wallet_currency_snapshot(
        int(final_detail.currency_type),
        allow_discovery=False,
        missing_as_zero=True,  # same client zero semantics as the pre-purchase read
    )
    verify_exchange_wallet(
        expected_wallet,
        {
            "商店": final_detail.current_currency,
            "钱包": final_wallet["exchange_currency"],
            "计划": planning["planned_remaining_tokens"],
        },
        label=label,
    )
    # #519 is deliberately recognized by business OCR because its historical
    # currency label differs from the old required identity anchor. Leave via
    # its annotated return first; asking the global navigator to start from an
    # 82% unknown candidate would correctly fail closed.
    timing.mark('return_to_world')
    context.click_shape_center(MAGIC_SHOP_SCENE, "返回")
    yield from context.wait_scene(
        [34,
        509,
        MAGIC_ENDED_HOME_SCENE],
        wait=20.0,
        label=f"{label}：离开兑换宝阁",
    )
    _wait_scene_match = yield from context.wait_scene((34, 509, MAGIC_ENDED_HOME_SCENE), wait=5.0, required=False)
    (landed, _score, _frame) = (
        (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
        if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
    )
    if landed != 34:
        yield from context.go_scene(34)
    return {
        "status": "completed",
        "message": (
            f"魔道 occurrence {occurrence.runtime_id} 兑换收尾完成："
            f"兑换 {len(executed)} 种，保留锁定 {len(retained_locked)} 种"
        ),
        "activity_id": activity_id,
        "purchases": executed,
        "planning": planning,
        "currency_remaining": expected_wallet,
        "retained_locked_goods_ids": sorted(retained_locked),
    }


__all__ = [
    "execute_magic_invasion_tail_checkpoint",
    "open_magic_invasion_exchange_tab",
    "wait_magic_invasion_exchange_shop_ready",
]
