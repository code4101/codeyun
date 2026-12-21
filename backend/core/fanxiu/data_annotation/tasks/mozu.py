from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Any

from backend.core.fanxiu.data_annotation.effective_time import job_now
from backend.core.fanxiu.data_annotation.schedule_navigation import (
    ScheduleActivityNotFoundError,
    select_schedule_activity,
)
from backend.core.fanxiu.instrumentation.demon_boss import (
    read_demon_boss_snapshot,
)


_MOZU_PARTICIPATION_SECONDS = 30.0
# A real accepted entry on 2026-10-24 was still loading after the old
# 30-second observation, then naturally reached #338 without another click.
# World can be a transient transfer landing; keep observing the SAME request.
# This budget never authorizes another entry or treats missing counters as zero.
_MOZU_LANDING_OBSERVE_SECONDS = 180.0
# On 2026-11-20 three complete recognition passes consumed the 30-second
# exit budget while combat effects were active. A later frame matched #338
# with its existing identity markers. Allow more fresh observations without
# relaxing which scenes can authorize a leave action.
_MOZU_EXIT_OBSERVE_SECONDS = 90.0
_MOZU_BATTLEFIELD_SCENES = frozenset({338, 557})
_MOZU_ENTRY_REQUEST_ATTEMPTS = 3
# Clicking #337 前往 can briefly show world #34 and then settle back in world
# without any participation when the entry request fails to complete (seen
# 2026-10-24 and 2026-12-21). Only a continuous, stable world observation is
# treated as an unaccepted entry request eligible for a bounded re-request;
# unknown/loading transitions keep the original single request alive.
_MOZU_WORLD_SETTLE_SECONDS = 30.0


def mozu_snapshot_facts(snapshot: dict[str, Any] | None) -> dict[str, Any]:
    """Diagnostic projection; counters are only trusted from complete snapshots."""
    snapshot = dict(snapshot or {})
    complete = snapshot.get("complete") is True
    left_times = snapshot.get("left_times") if complete else None
    return {
        "complete": complete,
        "reason": snapshot.get("reason"),
        "left_times": left_times if isinstance(left_times, int) else None,
    }


def _landing_scene_id(view: Any) -> int | None:
    scene_id = getattr(view, "id", view)
    return scene_id if isinstance(scene_id, int) else None


def judge_mozu_landing(
    scene_id: int | None,
    before_snapshot: dict[str, Any] | None,
    after_snapshot: dict[str, Any] | None,
) -> dict[str, Any]:
    """Pure participation decision after the single entry click.

    Participation is proven only by an explicit battlefield scene id or a
    decrease between two complete Runtime counters. Generic #85, the world,
    unknown scenes or missing counters never prove participation.
    """
    before = mozu_snapshot_facts(before_snapshot)
    after = mozu_snapshot_facts(after_snapshot)
    runtime_confirmed = (
        before["left_times"] is not None
        and after["left_times"] is not None
        and after["left_times"] < before["left_times"]
    )
    entry_observed = scene_id in _MOZU_BATTLEFIELD_SCENES
    return {
        "scene_id": scene_id,
        "entry_observed": entry_observed,
        "runtime_confirmed": runtime_confirmed,
        "participation_confirmed": entry_observed or runtime_confirmed,
        "before": before,
        "after": after,
    }


def mozu_post_participation_exit(scene_id: int | None) -> str | None:
    """Pure exit decision after the minimum participation wait.

    Applies to every participation_confirmed branch, including a counter-only
    confirmation. Only a dedicated battlefield id may be left via its own
    "离开" shape; the world/#339 are already safe. Generic #85 or unknown
    scenes return None: keep the scene and fail, never leave blindly.
    """
    if scene_id in _MOZU_BATTLEFIELD_SCENES:
        return "leave"
    if scene_id in {20, 34, 339}:
        return "safe"
    return None


def observe_mozu_safe_exit_scene(context: Any):
    """Observe a fresh permitted exit state through transient battle effects.

    Used by both participation and its formal idempotent finish-only attempt.
    No entry/leave action is issued; generic #85 never grants exit authority.
    """
    return (yield from context.wait_scene_exact(
        [338, 557, 20, 34, 339], timeout=_MOZU_EXIT_OBSERVE_SECONDS,
        label="日常_魔祖：参战完成后复核安全离场场景",
    ))


def plan_daily_mozu_admission(now: datetime) -> dict[str, Any] | None:
    """Pure entry-window decision; a normal skip never proves participation.

    The technical execution can succeed while no game action took place.
    Existing entry/exit evidence belongs to its original attempt and must not
    be inferred from this later scheduling decision.
    """
    window_start = now.replace(hour=12, minute=30, second=0, microsecond=0)
    window_end = now.replace(hour=12, minute=35, second=0, microsecond=0)
    if window_start <= now <= window_end:
        return None
    next_run = window_start if now < window_start else window_start + timedelta(days=1)
    return {
        "result": "success", "outcome": "skipped_window",
        "game_actions_performed": False,
        "message": "日常_魔祖：当前不在 12:30:00-12:35:00 窗口，未执行游戏操作",
        "next_time": next_run.strftime("%Y-%m-%d %H:%M:%S"),
        "current_scene": None,
    }


class MozuTaskMixin:
    def daily_mozu_admission(self, payload: dict[str, Any] | None = None) -> dict[str, Any] | None:
        payload = dict(payload or {})
        if payload.get("finish_only") is True:
            return None
        return self._persist_admission_decision(payload, plan_daily_mozu_admission(job_now()))

    def _finish_mozu_battlefield(self, context: Any):
        """Leave one freshly verified battlefield and prove the world landing."""
        view = yield from observe_mozu_safe_exit_scene(context)
        scene_id = view.scene_id
        exit_action = mozu_post_participation_exit(scene_id)
        if exit_action is None:
            raise RuntimeError("日常_魔祖：仅收尾要求已确认的魔祖战场")
        if exit_action == "leave":
            # Heavy battle effects can hide both source and landing for many
            # frames. Observe the same request; never replay it after timeout.
            transition = yield from context.wait_click_then_scene(
                scene_id, "离开", [186, 339, 20, 34], timeout=_MOZU_EXIT_OBSERVE_SECONDS,
                settle_seconds=1.5, retry_if_source_remains=False, allow_already_at_target=True,
                label="日常_魔祖：最低参战时间完成后主动离开战场",
            )
            scene_id = _landing_scene_id(transition)
        if scene_id != 34:
            yield from context.go_scene(34)
        yield from context.wait_scene_exact([34], timeout=20.0, label="日常_魔祖：收尾确认返回世界")

    def daily_mozu_finish_flow(self, context: Any):
        """仅收尾已进入的魔祖战场；允许窗口外执行，绝不重新参战。"""
        yield from self._finish_mozu_battlefield(context)
        next_run = (job_now() + timedelta(days=1)).replace(hour=12, minute=30, second=0, microsecond=0)
        context.set_next_time(next_run.strftime("%Y-%m-%d %H:%M:%S"))
        return {"result": "success", "message": "日常_魔祖：已确认战场安全退出并返回世界（仅收尾）", "exit_confirmed": True, "current_scene": 34}

    def _open_mozu_entry_page(self, context: Any, *, allow_activity_absent: bool):
        yield from context.go_scene(34)
        yield from context.wait_click_then_scene(34, "日程", 66)
        yield from context.wait_action_settle(3.0)
        try:
            yield from select_schedule_activity(context, r"魔祖", enter=True)
        except ScheduleActivityNotFoundError as exc:
            if not exc.exhaustive or not allow_activity_absent:
                raise
            return False
        yield from context.wait_scene(
            [336], wait=20.0, label="日常_魔祖：等待已校验的活动卡片进入 #336"
        )
        yield from context.wait_click_then_scene(336, "前往", 337)
        return True

    def daily_mozu_flow(self, context: Any):
        now = job_now()
        window_start = now.replace(hour=12, minute=30, second=0, microsecond=0)
        next_run_text = (window_start + timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
        judgement: dict[str, Any] = {}
        for entry_attempt in range(1, _MOZU_ENTRY_REQUEST_ATTEMPTS + 1):
            entered = yield from self._open_mozu_entry_page(
                context,
                allow_activity_absent=entry_attempt == 1,
            )
            if not entered:
                context.set_next_time(next_run_text)
                return {
                    "result": "success",
                    "message": (
                        "日常_魔祖：已逐页核对日程活动卡，今日没有覆盖当前时点的魔祖活动，"
                        f"未执行游戏操作；下次 {next_run_text}"
                    ),
                    "current_scene": 66,
                    "runtime_confirmed": False,
                    "entry_observed": False,
                    "exit_confirmed": False,
                    "left_times": None,
                }
            before_snapshot = read_demon_boss_snapshot()
            # 战场传送会经过 #661/#85；两次真实故障均在通用 12 秒预算
            # 耗尽后才到达 #338。等待完整加载；稳定落回世界且无参战证据时，
            # 仅把该次入口请求视为未生效，在受限次数内从正式日程入口重新发起。
            completed_view = yield from context.wait_click_then_scene(
                337, "前往", [338, 34, 339], timeout=60.0,
                retry_if_source_remains=False,
            )
            judgement = judge_mozu_landing(
                _landing_scene_id(completed_view), before_snapshot, read_demon_boss_snapshot()
            )
            deadline = time.monotonic() + _MOZU_LANDING_OBSERVE_SECONDS
            world_since = (
                time.monotonic()
                if judgement["scene_id"] == 34 and not judgement["participation_confirmed"]
                else None
            )
            retry_after_world = False
            while not judgement["participation_confirmed"] and time.monotonic() < deadline:
                yield from context.wait_action_settle(1.0)
                observed = yield from context.wait_scene(
                    [338, 557, 339, 34], wait=min(5.0, max(0.0, deadline - time.monotonic())),
                    required=False, label="日常_魔祖：有界观察入口落点",
                )
                judgement = judge_mozu_landing(
                    _landing_scene_id(observed), before_snapshot, read_demon_boss_snapshot()
                )
                if judgement["participation_confirmed"]:
                    break
                if judgement["scene_id"] == 34:
                    if world_since is None:
                        world_since = time.monotonic()
                    elif time.monotonic() - world_since >= _MOZU_WORLD_SETTLE_SECONDS:
                        retry_after_world = True
                        break
                else:
                    world_since = None
            if judgement["participation_confirmed"]:
                break
            if retry_after_world and entry_attempt < _MOZU_ENTRY_REQUEST_ATTEMPTS:
                context.runner._log(
                    "warning",
                    "日常_魔祖：入口请求后稳定停留在世界 #34，未确认战场或计数下降；"
                    f"按未生效入口重新发起第 {entry_attempt + 1}/{_MOZU_ENTRY_REQUEST_ATTEMPTS} 次",
                )
                continue
            raise RuntimeError(
                "日常_魔祖：入口请求后 "
                f"{_MOZU_LANDING_OBSERVE_SECONDS:.0f} 秒内未确认魔祖战场或完整计数下降，保留现场；"
                f"当前 #{judgement['scene_id'] or 'unknown'}，"
                f"before={judgement['before']}，after={judgement['after']}"
            )
        entry_observed = judgement["entry_observed"]
        runtime_confirmed = judgement["runtime_confirmed"]
        before_left_times = judgement["before"]["left_times"]
        after_left_times = judgement["after"]["left_times"]

        # 计数下降只证明已参战，不证明最低驻留已完成：所有确认分支统一等待。
        yield from context.wait_action_settle(_MOZU_PARTICIPATION_SECONDS)
        # 活动战场本身可能持续二十多分钟；完成最低参战时间后使用已有
        # 安全离开图标主动退出，不能把“等整场结束”当收尾。通用 #85 或
        # 未知落点不得凭此盲目离场，保留现场失败。
        yield from self._finish_mozu_battlefield(context)
        final_facts = mozu_snapshot_facts(read_demon_boss_snapshot())
        context.set_next_time(next_run_text)
        evidence = (
            f"Runtime 剩余次数 {before_left_times}->{after_left_times}"
            if runtime_confirmed
            else "已进入魔祖战场"
        )
        return {
            "result": "success",
            "message": (
                f"日常_魔祖：{evidence}，"
                + "已参战并运行至少 30 秒，离开后返回世界 #34"
            ),
            "current_scene": 34,
            "runtime_confirmed": runtime_confirmed,
            "entry_observed": entry_observed,
            "exit_confirmed": True,
            "left_times": final_facts["left_times"],
            "snapshots": {"before": judgement["before"], "after": judgement["after"], "final": final_facts},
        }
