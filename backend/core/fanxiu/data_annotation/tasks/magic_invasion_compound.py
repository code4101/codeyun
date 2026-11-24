from __future__ import annotations

"""19:00 Magic Invasion adapter owned by the shared ranking lifecycle Job."""

import threading
from datetime import datetime
from typing import Any

from backend.core.fanxiu.activity.magic_invasion_explore import (
    MAGIC_INVASION_EXPLORE_BATCH_SIZE,
    MAGIC_INVASION_MAX_BATCHES,
    MAGIC_INVASION_TARGET_BATCHES,
    TIANYAN_ITEM_ID,
)
from backend.core.fanxiu.activity.ranking_lifecycle import RankingOccurrence
from backend.core.fanxiu.data_annotation.effective_time import job_now
from backend.core.fanxiu.data_annotation.tasks.magic_invasion import (
    MAGIC_INVASION_RESULT_SCENE_ID,
    execute_magic_invasion_explore_job,
    load_magic_invasion_occurrence_progress,
    wait_magic_invasion_cover_after_schedule_entry,
)
from backend.core.fanxiu.data_annotation.tasks.magic_invasion_task_rewards import (
    claim_magic_invasion_task_rewards,
)
from backend.core.fanxiu.data_annotation.tasks.magic_invasion_supply import (
    ensure_magic_tianyan_supply,
)
from backend.core.fanxiu.instrumentation.backpack import read_backpack_item_counts


MAGIC_INVASION_SUPPLY_TRIGGER = 2_000
MAGIC_INVASION_SUPPLY_TARGET = 3_000


def _remaining_tianyan_requirement(
    payload: dict[str, Any], occurrence: RankingOccurrence
) -> int:
    del payload
    from backend.core.fanxiu.data_annotation.tasks.magic_invasion import (
        MagicInvasionOccurrence,
    )

    progress = load_magic_invasion_occurrence_progress(
        MagicInvasionOccurrence(
            occurrence_id=occurrence.runtime_id,
            activity_id=occurrence.activity_id,
            runtime_id=int(occurrence.runtime_id),
            start_time_ms=int(occurrence.start_at.timestamp() * 1000),
            end_time_ms=int(occurrence.end_at.timestamp() * 1000),
            server_count=occurrence.cross_count,
            mode="cross" if occurrence.cross_count > 1 else "server",
        )
    )
    progress_occurrence = str(progress.get("occurrence_id") or "")
    state = str(progress.get("state") or "")
    if (
        progress_occurrence
        and progress_occurrence != occurrence.runtime_id
        and state not in {"", "complete"}
    ):
        raise RuntimeError("上一魔道 occurrence 的不可逆进度尚未闭合")
    resumable_states = {
        "confirmed",
        "use_armed",
        "topup_confirmed",
        "explore_armed",
        "result_observed",
    }
    if (
        progress_occurrence == occurrence.runtime_id
        and state not in {"", "ready", "complete", *resumable_states}
    ):
        raise RuntimeError("魔道存在无法恢复的不可逆证据，禁止继续")
    confirmed = (
        list(progress.get("confirmed_batches") or [])
        if progress_occurrence == occurrence.runtime_id
        else []
    )
    if progress_occurrence == occurrence.runtime_id and state == "complete":
        return 0
    fourth_decision = progress.get("fourth_batch_required")
    required_batches = (
        MAGIC_INVASION_TARGET_BATCHES
        if fourth_decision is False
        else MAGIC_INVASION_MAX_BATCHES
    )
    remaining_batches = max(0, required_batches - len(confirmed))
    return remaining_batches * MAGIC_INVASION_EXPLORE_BATCH_SIZE


def execute_magic_invasion_compound_checkpoint(
    runner: Any,
    ctx: dict[str, Any],
    payload: dict[str, Any],
    stop_event: threading.Event,
    *,
    occurrence: RankingOccurrence,
    claim_rewards: bool = True,
):
    """Run one occurrence: enter → ensure supply → 3×500 (+1 on miss) → rewards."""

    required_tianyan = _remaining_tianyan_requirement(payload, occurrence)

    from backend.core.fanxiu.activity.runtime_schedule import (
        read_fanxiu_activity_runtime_schedule,
    )
    from backend.core.fanxiu.data_annotation.schedule_navigation import (
        select_schedule_activity,
    )

    schedule = read_fanxiu_activity_runtime_schedule(
        allow_discovery=True,
        force_refresh=True,
    )
    if not bool(schedule.get("available") and schedule.get("complete")):
        raise RuntimeError("魔道任务步骤的 Runtime 日程不可用")
    context = runner._behavior_tree_context(ctx, stop_event=stop_event)
    # Consume a retained result at the business boundary before generic
    # navigation can discard it. The explorer verifies the exact occurrence
    # and persisted debit evidence and reads the current result anew.
    retained = yield from context.wait_scene(
        [MAGIC_INVASION_RESULT_SCENE_ID], wait=5.0, required=False,
    )
    if retained is not None and retained.scene_id == MAGIC_INVASION_RESULT_SCENE_ID:
        yield from execute_magic_invasion_explore_job(
            runner, ctx,
            {**payload, "expected_occurrence_id": occurrence.runtime_id},
            stop_event,
            prepared_context=context,
            prepared_schedule=schedule,
        )
        required_tianyan = _remaining_tianyan_requirement(payload, occurrence)
    yield from context.go_scene(66)
    yield from select_schedule_activity(
        context,
        r"魔道入侵",
        enter=True,
        runtime_schedule=schedule,
        require_runtime_alignment=True,
        now=job_now(),
    )
    yield from wait_magic_invasion_cover_after_schedule_entry(
        context,
        [509],
        wait_seconds=30.0,
        label="魔道入侵：等待活动主页",
    )
    counts, inventory_evidence = read_backpack_item_counts(
        (TIANYAN_ITEM_ID,),
        manager_key="magic-invasion-compound",
    )
    tianyan_before_supply = int(counts.get(TIANYAN_ITEM_ID) or 0)
    if not required_tianyan:
        supply_result = {
            "status": "not_needed",
            "tianyan_before": tianyan_before_supply,
            "tianyan_after": tianyan_before_supply,
            "evidence": inventory_evidence,
            "executions": [],
        }
        already_on_main_scene = True
    elif tianyan_before_supply >= max(
        required_tianyan,
        MAGIC_INVASION_SUPPLY_TRIGGER,
    ):
        supply_result = {
            "status": "sufficient",
            "tianyan_before": tianyan_before_supply,
            "tianyan_after": tianyan_before_supply,
            "required_tianyan": required_tianyan,
            "evidence": inventory_evidence,
            "executions": [],
        }
        already_on_main_scene = True
    else:
        supply_result = yield from ensure_magic_tianyan_supply(
            runner,
            ctx,
            stop_event,
            required_tianyan=MAGIC_INVASION_SUPPLY_TARGET,
        )
        supply_result = {
            **dict(supply_result),
            "tianyan_before": tianyan_before_supply,
            "trigger": MAGIC_INVASION_SUPPLY_TRIGGER,
            "target": MAGIC_INVASION_SUPPLY_TARGET,
            "activity_page_inventory_evidence": inventory_evidence,
        }
        already_on_main_scene = False

    explore_payload = {
        **{
            key: value
            for key, value in payload.items()
            if key != "magic_invasion_progress"
        },
        "target_batches": MAGIC_INVASION_TARGET_BATCHES,
        "batch_size": MAGIC_INVASION_EXPLORE_BATCH_SIZE,
        "expected_occurrence_id": occurrence.runtime_id,
    }
    explore_result = yield from execute_magic_invasion_explore_job(
        runner,
        ctx,
        explore_payload,
        stop_event,
        manage_schedule=False,
        prepared_context=context,
        prepared_schedule=schedule,
        already_on_main_scene=already_on_main_scene,
    )
    explore_progress = (
        dict(explore_result.get("progress") or {})
        if isinstance(explore_result, dict)
        else {}
    )
    confirmed_batches = explore_progress.get("confirmed_batches")
    confirmed_batches = (
        list(confirmed_batches) if isinstance(confirmed_batches, list) else []
    )
    confirmed_count = len(confirmed_batches)
    valid_batch_count = confirmed_count in {
        MAGIC_INVASION_TARGET_BATCHES,
        MAGIC_INVASION_MAX_BATCHES,
    }
    valid_fourth_decision = (
        confirmed_count == MAGIC_INVASION_TARGET_BATCHES
        and not bool(explore_progress.get("fourth_batch_required"))
    ) or (
        confirmed_count == MAGIC_INVASION_MAX_BATCHES
        and bool(explore_progress.get("fourth_batch_required"))
    )
    if (
        str(explore_progress.get("occurrence_id") or "")
        != occurrence.runtime_id
        or str(explore_progress.get("state") or "") != "complete"
        or not valid_batch_count
        or not valid_fourth_decision
        or int(explore_progress.get("base_explore_count") or 0)
        != confirmed_count * MAGIC_INVASION_EXPLORE_BATCH_SIZE
    ):
        raise RuntimeError(
            "魔道探查缺少同一 occurrence 的 3×500 完成证据，或无兑币时的 "
            "4×500 完成证据，"
            "拒绝提交复合 checkpoint"
        )

    if not claim_rewards:
        # Evening initialization owns reward collection after its yield model
        # is saved. Supply/exploration remain reusable without early claiming.
        return {"status": "completed", "supply": supply_result,
                "exploration": explore_result, "tasks": {"status": "deferred"}}

    task_result = yield from claim_magic_invasion_occurrence_rewards(context, occurrence, schedule=schedule)
    return {
        "status": "completed",
        "message": (
            f"魔道 occurrence {occurrence.runtime_id}：补给、"
            f"{confirmed_count}×500 探查、"
            "任务奖励闭环完成"
        ),
        "tasks": task_result,
        "supply": supply_result,
        "exploration": explore_result,
    }


def claim_magic_invasion_occurrence_rewards(context, occurrence, *, schedule=None, allow_closed=False):
    """Enter the exact live occurrence and claim available task rewards once."""
    from backend.core.fanxiu.activity.runtime_schedule import read_fanxiu_activity_runtime_schedule
    from backend.core.fanxiu.data_annotation.schedule_navigation import select_schedule_activity
    from .magic_invasion_tail import MAGIC_ENDED_HOME_SCENE

    now = datetime.now(occurrence.end_at.tzinfo)
    closed = {
        "status": "unavailable",
        "runtime_id": str(occurrence.runtime_id),
        "activity_id": int(occurrence.activity_id),
        "claim_attempted": False,
        "message": "魔道本期已结束，任务领奖入口关闭；未确认领取",
    }
    if allow_closed and now >= occurrence.close_at:
        return {**closed, "closure_evidence": "runtime_close_at"}
    if schedule is None:
        schedule = read_fanxiu_activity_runtime_schedule(allow_discovery=True, force_refresh=True)
    if not schedule.get("available") or not schedule.get("complete"):
        raise RuntimeError("魔道领奖需要完整 Runtime 日程")
    yield from context.go_scene(66)
    selected = yield from select_schedule_activity(
        context,
        r"魔道入侵",
        day_offset=(min(now.date(), occurrence.end_at.date()) - now.date()).days,
        enter=True,
        runtime_schedule=schedule,
        require_runtime_alignment=True,
        expected_activity_id=int(occurrence.activity_id),
        expected_runtime_id=str(occurrence.runtime_id),
        expected_cross_count=int(occurrence.cross_count),
        now=now,
    )
    if not selected.runtime_key:
        raise RuntimeError("魔道领奖未回读精确 Runtime 实例标识")
    match = yield from wait_magic_invasion_cover_after_schedule_entry(
        context,
        [509, MAGIC_ENDED_HOME_SCENE],
        wait_seconds=30.0,
        label="魔道入侵：核对本期领奖入口",
    )
    if int(match.scene_id) == MAGIC_ENDED_HOME_SCENE:
        if allow_closed and datetime.now(occurrence.end_at.tzinfo) > occurrence.end_at:
            yield from context.go_scene(34)
            return {**closed, "closure_evidence": "runtime_end_at_and_scene", "scene_id": MAGIC_ENDED_HOME_SCENE}
        raise RuntimeError("魔道本期落到结束页 #522，拒绝领取任务奖励")
    task_result = yield from claim_magic_invasion_task_rewards(
        context,
        activity_id=occurrence.activity_id,
    )
    return task_result


__all__ = ["execute_magic_invasion_compound_checkpoint", "claim_magic_invasion_occurrence_rewards"]
