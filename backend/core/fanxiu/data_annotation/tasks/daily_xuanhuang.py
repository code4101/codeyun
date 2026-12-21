from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from backend.core.fanxiu.data_annotation.ocr_values import parse_ocr_values


# Live Xuanhuang uses both dedicated and shared battle layouts. None of
# these scenes proves settlement; only #420 ends the battle wait.
XUANHUANG_BATTLE_SCENES = frozenset({85, 186, 419, 678})
XUANHUANG_DAILY_TASK_ID = 1049
XUANHUANG_DAILY_RUN_TARGET = 2


def xuanhuang_daily_target_complete(snapshot: dict[str, Any]) -> bool:
    """按用户策略每天完成两次玄荒；Quest 奖励档位不扩大自动化目标。

    Quest1049 的 targetTurn 是游戏任务奖励门槛，可能显示三次；保留原生
    事实用于诊断，但两次已满足本作业，不为第三次要求额外奖励次数或购买。
    finishTasks 是原生已完成集合，完成后任务条目可被移除。
    仍要求事实完整，缺失或错误任务身份不能当作已完成。
    """
    if (snapshot.get("complete") is not True
            or snapshot.get("task_id") != XUANHUANG_DAILY_TASK_ID
            or not (snapshot.get("present") is True or snapshot.get("done") is True)):
        raise RuntimeError("日常_玄荒：日常任务1049事实未完整加载，不能判断参与目标")
    if snapshot.get("done") is not True:
        turn, target = snapshot.get("turn"), snapshot.get("target_turn")
        if (type(turn) is not int or type(target) is not int
                or turn < 0 or target <= 0 or turn > target):
            raise RuntimeError("日常_玄荒：日常任务1049参与进度不完整或矛盾")
    return snapshot.get("done") is True or snapshot["turn"] >= XUANHUANG_DAILY_RUN_TARGET


def _now() -> datetime:
    return datetime.now()


def next_daily_xuanhuang_time(now: datetime | None = None) -> str:
    """Return the next calendar day's 05:00 trigger."""

    current = now or _now()
    return (current + timedelta(days=1)).replace(
        hour=5,
        minute=0,
        second=0,
        microsecond=0,
    ).strftime("%Y-%m-%d %H:%M:%S")


def open_xuanhuang_recommended_boss(context: Any, *, view_timeout: float):
    """Open the details of the boss marked by the live recommendation badge."""
    deadline = time.monotonic() + view_timeout
    while True:
        view = yield from context.wait_scene_exact(
            [417], timeout=max(0.0, deadline - time.monotonic()),
            label="日常_玄荒：点击前复核推荐窗口",
        )
        match = context.find_ocr_text(
            417, "推荐", in_shapes=["窗口"],
            frame_data_url=view.frame_data_url, match_mode="exact",
        )
        if match is not None:
            break
        # The badge can disappear from OCR between the scrolling search and
        # the click guard. Sample again without scrolling or reusing old coordinates.
        if time.monotonic() >= deadline:
            raise TimeoutError("日常_玄荒：点击前未确认唯一完整推荐标记")
        yield from context.wait_action_settle(0.5)
    # The badge is attached to the top right of the portrait on both map
    # layouts. Clicking directly under the badge can land on a tier selector;
    # the portrait centre sits left 1.5 badge-heights and only 0.5 below the
    # badge bottom (2026-12-21 #417 live: +1.5 landed below the hit area and
    # stayed on #417 instead of opening #418).
    click_x, click_y = match.point(anchor="bottom_center", offset=(-1.5, 0.5), offset_unit="height")
    frame = context.view(417).raw
    if not (0 <= click_x < frame["width"] and 0 <= click_y < frame["height"]):
        raise RuntimeError("日常_玄荒：推荐首领点击点超出当前帧，停止")
    context.click_frame_point(417, click_x, click_y)
    return (yield from context.wait_scene_exact(
        [418], timeout=view_timeout, observation_scenes=[417],
        label="日常_玄荒：等待挑战页 #418",
    ))


def leave_xuanhuang(context: Any, *, view_timeout: float = 60.0, stalled_battle: bool = False):
    """执行已获准的玄荒退出；离开确认统一由弹窗守护处理。

    点击离开后只等待最终落点，不把弹窗出现前短暂的 #85 当作下一步。
    未到最终落点就停止；本函数不决定何时结束战斗。
    ``stalled_battle`` 仅由已证明零伤害进展的调用方开启，才允许从 #419
    经已确认的「离开」退出；奖励次数在拾取时扣除，离开未结算战斗不耗次数。
    """
    timeout = max(30.0, float(view_timeout))
    in_battle = (420, 85, 419) if stalled_battle else (420, 85)
    landing = yield from context.wait_scene(
        [*in_battle, 395, 34, 55], wait=timeout, label="日常_玄荒：识别退出起点",
    )
    # 2026-10-19 实机：#476 确认后整段等待仍停在同一副本 #85（离开请求被吞）。
    # 离开已清场副本无资源副作用；只有完整等待仍在副本内才重走一次离开。
    for leave_round in range(2):
        if landing.id in in_battle:
            yield from context.wait_click(landing.id, "离开", timeout=timeout)
        elif landing.id == 395:
            # #395 复用现有 #420 的同位置离开标注。
            context.click_shape_center(420, "离开")
        elif landing.id not in (34, 55):
            raise RuntimeError(f"日常_玄荒：退出起点 #{landing.id} 不支持，停止")
        landing = yield from context.wait_scene(
            [34, 55], wait=timeout,
            label="日常_玄荒：等待最终退出落点（离开确认由弹窗守护处理）",
        )
        if landing.id not in in_battle or leave_round:
            break
        landing = yield from context.wait_scene(
            list(in_battle), wait=timeout, label="日常_玄荒：离开未生效，复核仍在副本",
        )
    if landing.id == 55:
        yield from context.go_scene(34)
        landing = yield from context.wait_scene(
            [34], wait=timeout, label="日常_玄荒：验证返回世界 #34",
        )
    if landing.id != 34:
        raise RuntimeError(f"日常_玄荒：退出未到世界 #34，实际 #{landing.id}，停止")
    return landing


# Chinese magnitude suffixes in ascending order (each step x10^4).
_DAMAGE_UNITS = ("", "万", "亿", "兆", "京", "垓", "秭", "穰", "沟", "涧", "正", "载")
_DAMAGE_READING = re.compile(r"(\d+(?:\.\d+)?)\s*([^\d\s.]*)")


def xuanhuang_damage_reading(text: str) -> tuple[str, float, str] | None:
    """解析 #419「个人伤害」OCR：``("unreadable"|"zero"|"value", 数值, 单位原文)``。

    2026-10-20 实机：零伤害时 OCR 只读出「伤害」（单个 0 常被漏读），非零为
    「伤害55.6核域」（垓垓 的单位字可能误读）。缺少「伤害」标签视为面板不可读，
    不能当零伤害证据；返回 None 表示 OCR 原文为空。
    """
    raw = "".join(str(text or "").split())
    if not raw:
        return None
    if "伤害" not in raw:
        return ("unreadable", 0.0, "")
    match = _DAMAGE_READING.search(raw.split("伤害", 1)[1])
    if match is None or float(match.group(1)) == 0:
        return ("zero", 0.0, "")
    return ("value", float(match.group(1)), match.group(2))


def _damage_exponent(unit: str) -> int | None:
    """复合中文单位逐字累加量级（万京=万x京）；任一未知字符返回 None。"""
    if any(ch not in _DAMAGE_UNITS[1:] for ch in unit):
        return None
    return sum(_DAMAGE_UNITS.index(ch) for ch in unit)


def xuanhuang_damage_grew(previous: tuple[float, str] | None, current: tuple[float, str]) -> bool:
    """累计伤害是否可信增长：按规范量级严格变大；未知单位或无基线均不算进展。

    单位误读、回落或档位未知都不算进展，OCR 噪声不能无限续租。
    """
    if previous is None:
        return False
    old, new = _damage_magnitude(*previous), _damage_magnitude(*current)
    return old is not None and new is not None and new > old


def _damage_magnitude(value: float, unit: str) -> Decimal | None:
    """规范量级（值 x 10^(4*指数)）；非有限、负数或未知单位返回 None。"""
    exponent = _damage_exponent(unit)
    number = Decimal(str(value))
    if exponent is None or not number.is_finite() or number < 0:
        return None
    return number.scaleb(4 * exponent)


def xuanhuang_verified_remaining(snapshot: Any) -> int | None:
    """只接受完整加载的原生奖励次数（非 bool 非负 int）；其余为未核验。"""
    if (not isinstance(snapshot, dict) or snapshot.get("complete") is not True
            or snapshot.get("counter_loaded") is not True):
        return None
    value = snapshot.get("remaining")
    return value if type(value) is int and value >= 0 else None


def xuanhuang_stall_verdict(before: Any, after: Any) -> str:
    """停滞离场前后计数：下降=settled，相等=stalled，未知或上升=unverified。"""
    if type(before) is not int or type(after) is not int or before < 0 or after < 0 or after > before:
        return "unverified"
    return "settled" if after < before else "stalled"


class DailyXuanhuangTaskMixin:
    def _daily_xuanhuang_target_snapshot(self) -> dict[str, Any]:
        from backend.core.fanxiu.instrumentation.daily_task import read_daily_task_snapshot
        snapshot = read_daily_task_snapshot(XUANHUANG_DAILY_TASK_ID)
        xuanhuang_daily_target_complete(snapshot)
        return snapshot

    def _daily_xuanhuang_finish_daily_target(
        self, context: Any, rounds_completed: int, *, reward_chances_remaining: int | None,
    ):
        """按每日两次收尾；奖励剩余次数只是事实，不增加每日参与义务。"""
        daily = self._daily_xuanhuang_target_snapshot()
        done = xuanhuang_daily_target_complete(daily)
        from backend.core.fanxiu.data_annotation.kernel_scheduler_control import record_world_discovery
        reason = "每日两次目标已完成" if done else "奖励次数耗尽，每日两次目标未满"
        record_world_discovery("daily_xuanhuang", {
            "updated_at": time.time(), "scheduler_task_id": "daily-xuanhuang",
            "business_complete": done, "daily_target": daily,
            "daily_run_target": XUANHUANG_DAILY_RUN_TARGET,
            "reward_chances_remaining": reward_chances_remaining, "reason": reason,
        })
        context.set_next_time(next_daily_xuanhuang_time())
        yield from context.go_scene(34)
        return {
            "result": "success",
            "outcome": "daily_target_complete" if done else "reward_supply_required",
            "completion_scope": "daily_two_runs" if done else "reward_chances",
            "reward_chances_remaining": reward_chances_remaining,
            "daily_task_id": XUANHUANG_DAILY_TASK_ID,
            "daily_target_complete": done, "daily_target": daily,
            "daily_run_target": XUANHUANG_DAILY_RUN_TARGET,
            "rounds_completed": rounds_completed, "current_scene": 34,
            "message": ("日常_玄荒：每日两次已完成，保留剩余奖励次数，今日不再进入" if done else
                        f"日常_玄荒：奖励次数耗尽，每日参与仍为{daily['turn']}/{XUANHUANG_DAILY_RUN_TARGET}，未完成每日目标"),
        }

    def _daily_xuanhuang_finish_reward_clear(self, context: Any, rounds_completed: int):
        """奖励耗尽时同样按每日两次判据收尾，不要求三次任务奖励档位。"""
        return (yield from self._daily_xuanhuang_finish_daily_target(
            context, rounds_completed, reward_chances_remaining=0))

    def _daily_xuanhuang_defer_zero_damage(
        self, context: Any, rounds_completed: int, stalled_entries: int, retry_minutes: float,
    ):
        """重复零伤害停滞且已安全回 #34：业务延后重试，不是日常完成。

        2026-10-20 实机：不同首领重进均 300 秒伤害 0，技能可释放但首领 100%；
        游戏侧原因未明。作为技术错误会冻结全部派发，这里如实写 outcome，
        由本分支自行写回有界的 next_time（不晚于次日 05:00）。
        """
        counter = self._daily_xuanhuang_runtime_snapshot()
        if xuanhuang_verified_remaining(counter) is None:
            raise RuntimeError("日常_玄荒：零伤害延后前原生奖励次数无法核验，已回 #34，停止")
        daily = self._daily_xuanhuang_target_snapshot()
        done = xuanhuang_daily_target_complete(daily)
        retry_at = min(_now() + timedelta(minutes=retry_minutes),
                       datetime.strptime(next_daily_xuanhuang_time(), "%Y-%m-%d %H:%M:%S"))
        next_time = retry_at.strftime("%Y-%m-%d %H:%M:%S")
        message = (f"日常_玄荒：连续 {stalled_entries} 次进入战斗无个人伤害推进，已安全回 #34；"
                   f"原生奖励次数 {counter.get('remaining')}，每日参与 {daily.get('turn')}/{XUANHUANG_DAILY_RUN_TARGET}，"
                   f"未完成日常目标，{next_time} 重试")
        from backend.core.fanxiu.data_annotation.kernel_scheduler_control import record_world_discovery
        record_world_discovery("daily_xuanhuang", {
            "updated_at": time.time(), "scheduler_task_id": "daily-xuanhuang",
            "business_complete": done, "daily_target": daily,
            "reward_chances_remaining": counter.get("remaining"),
            "reason": "零伤害停滞，游戏侧原因待查，延后重试", "retry_at": next_time,
        })
        context.set_next_time(next_time)
        yield from context.go_scene(34)
        return {
            "result": "success",
            "outcome": "daily_target_complete" if done else "zero_damage_deferred",
            "completion_scope": "deferred_retry",
            "reward_chances_remaining": counter.get("remaining"),
            "daily_task_id": XUANHUANG_DAILY_TASK_ID,
            "daily_target_complete": done, "daily_target": daily,
            "daily_run_target": XUANHUANG_DAILY_RUN_TARGET,
            "rounds_completed": rounds_completed, "stalled_entries": stalled_entries,
            "current_scene": 34, "message": message,
        }

    def _daily_xuanhuang_runtime_snapshot(
        self,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        override = (payload or {}).get(
            "__daily_xuanhuang_runtime_snapshot_override"
        )
        if isinstance(override, dict):
            return dict(override)
        try:
            from backend.core.fanxiu.instrumentation.xuanhuang import (
                read_xuanhuang_snapshot,
            )

            return read_xuanhuang_snapshot()
        except Exception as exc:
            return {
                "ok": False,
                "available": False,
                "complete": False,
                "source": "runtime_memory",
                "reason": f"{type(exc).__name__}: {exc}",
            }

    def _daily_xuanhuang_open_counter(
        self,
        context: Any,
        *,
        payload: dict[str, Any] | None,
        view_timeout: float,
        recommend_timeout_seconds: float,
    ):
        yield from context.go_scene(69)
        entry_result = yield from context.open_daily_entry(
            label="日常_玄荒",
            title_pattern="玄荒",
            progress_can_mark_done=False,
            zero_progress_can_mark_done=False,
            max_scrolls=30,
            initial_checks=3,
        )
        if entry_result == "done":
            raise RuntimeError(
                "日常_玄荒：日常列表状态不能作为完成证据，必须进入 #418 读取次数"
            )
        if entry_result != "open":
            raise RuntimeError(f"日常_玄荒：无法打开日常入口，结果={entry_result!r}")

        yield from context.wait_scene_exact(
            [400],
            timeout=view_timeout,
            label="日常_玄荒：等待玄荒入口 #400",
        )
        yield from context.wait_click(
            400,
            "玄荒",
            timeout=view_timeout,
        )
        yield from context.wait_scene_exact(
            [417],
            timeout=view_timeout,
            label="日常_玄荒：等待推荐窗口 #417",
        )

        # 进入玄荒模块后计数管理器已经加载。若动态事实明确为 0，
        # 不应再依赖推荐列表 OCR 才能进入 #418；已完成时推荐项本身
        # 可能消失，继续找“推”只会制造无意义重试。
        runtime_snapshot = self._daily_xuanhuang_runtime_snapshot(payload)
        runtime_remaining = runtime_snapshot.get("remaining")
        if (
            runtime_snapshot.get("complete") is True
            and runtime_snapshot.get("counter_loaded") is True
            and isinstance(runtime_remaining, int)
            and not isinstance(runtime_remaining, bool)
            and runtime_remaining == 0
        ):
            log = getattr(self, "_log", None)
            if callable(log):
                log(
                    "detail",
                    "日常_玄荒：#417 Runtime 读取剩余次数 0，"
                    "跳过推荐列表 OCR（GodsoultowerData.leftChangeTimes）",
                )
            return "done"

        match = yield from context.wait_ocr_any_text(
            417,
            ("推荐",),
            in_shapes=["窗口"],
            padding=0,
            timeout_seconds=recommend_timeout_seconds,
        )
        if match is None:
            # #417 默认停在 3 级。角色战力不满足 3 级推荐条件时，
            # 当前列表即使完整左右遍历也不会出现“推”；切到 2 级后
            # 必须重新从头遍历同一个可加载窗口，再决定是否失败。
            yield from context.wait_click(
                417,
                "2级",
                timeout=view_timeout,
            )
            match = yield from context.wait_ocr_any_text(
                417,
                ("推荐",),
                in_shapes=["窗口"],
                padding=0,
                timeout_seconds=recommend_timeout_seconds * 3,
                direction_cycles=3,
                cycle_pause_seconds=2,
            )
        if match is None:
            raise TimeoutError(
                f"日常_玄荒：3级完整滚动 {recommend_timeout_seconds:g} 秒，"
                f"2级三轮往返滚动 {recommend_timeout_seconds * 3:g} 秒后"
                "仍未识别到完整「推荐」标记"
            )
        yield from open_xuanhuang_recommended_boss(context, view_timeout=view_timeout)
        return "open"

    def _daily_xuanhuang_read_remaining(
        self,
        context: Any,
        *,
        payload: dict[str, Any] | None = None,
        attempts: int,
        retry_seconds: float,
    ):
        runtime_snapshot = self._daily_xuanhuang_runtime_snapshot(payload)
        runtime_remaining = runtime_snapshot.get("remaining")
        if (
            runtime_snapshot.get("complete") is True
            and runtime_snapshot.get("counter_loaded") is True
            and isinstance(runtime_remaining, int)
            and not isinstance(runtime_remaining, bool)
            and runtime_remaining >= 0
        ):
            log = getattr(self, "_log", None)
            if callable(log):
                log(
                    "detail",
                    "日常_玄荒：Runtime 读取剩余次数 "
                    f"{runtime_remaining}"
                    "（GodsoultowerData.leftChangeTimes）",
                )
            return runtime_remaining

        last_text = ""
        for attempt in range(attempts):
            frame = context.cur_frame(update=True)
            _numbers, last_text = context.ocr_numbers_in_shapes(
                418,
                ("次数",),
                padding=16,
                frame_data_url=frame,
            )
            fraction = parse_ocr_values(last_text, expected_count=2)
            if fraction is not None:
                remaining, total = fraction
                if 0 <= remaining <= total:
                    return remaining
            if attempt + 1 < attempts:
                yield from context.wait_action_settle(retry_seconds)
        raise RuntimeError(
            f"日常_玄荒：无法从 #418[次数] 稳定识别分子/分母，OCR={last_text!r}"
        )

    def _daily_xuanhuang_scene_evidence(
        self, event: str, frame: str, raw_ocr: Any, reading: Any, *,
        scene_id: Any, score: Any, elapsed_seconds: float, last_damage: Any, entry_snapshot: Any,
    ) -> None:
        """Persist one already-observed #419 frame and its raw 个人伤害 OCR.

        Diagnostic only: one bounded read-only combat Runtime observation,
        no extra GUI action, never changes the battle verdict. Only formal
        Cells (task/attempt identity) record; frames go
        to the bounded TEMP scene-diagnostics store. Absent facts are listed
        in ``missing`` instead of guessed.
        """
        from backend.core.fanxiu.data_annotation.subtask_execution import current_job_log_context
        identity = current_job_log_context()
        if not identity.get("task_id") or not identity.get("attempt_id"):
            return
        try:
            import json
            from backend.core.fanxiu.data_annotation.scene_diagnostics import save_scene_diagnostic_frame
            snapshot = entry_snapshot if isinstance(entry_snapshot, dict) else {}
            process = snapshot.get("evidence") if isinstance(snapshot.get("evidence"), dict) else {}
            facts = {
                "event": event, "recorded_at": datetime.now().isoformat(timespec="seconds"),
                "task_id": identity["task_id"], "attempt_id": identity["attempt_id"],
                "scene_id": scene_id, "score": score, "elapsed_seconds": round(elapsed_seconds, 1),
                "raw_ocr": raw_ocr, "reading": list(reading) if reading is not None else None,
                "last_damage": list(last_damage) if last_damage is not None else None,
                "entry_counter": {key: snapshot.get(key) for key in (
                    "complete", "counter_loaded", "remaining", "reborn_remaining", "reborn_max", "captured_at")},
                "process": {key: process.get(key) for key in ("pid", "process_start_ticks")},
            }
            from backend.core.fanxiu.instrumentation.xuanhuang_combat import read_xuanhuang_combat_snapshot
            combat = read_xuanhuang_combat_snapshot()
            same_process = all(process.get(key) is not None and process.get(key) == combat.get(key)
                               for key in ("pid", "process_start_ticks"))
            facts["combat_runtime"] = combat if same_process else {
                "complete": False, "reason": "entry_and_combat_process_identity_unverified"}
            facts["frame_path"] = save_scene_diagnostic_frame(
                self, frame, kind="xuanhuang_first_scene", label=event,
                expected_scene_ids=[419], matched_scene_id=scene_id)
            facts["missing"] = ["role_id"] + [
                name for name, value in (("frame_path", facts["frame_path"]), ("raw_ocr", raw_ocr),
                                         ("process.pid", process.get("pid")),
                                         ("entry_counter.remaining", snapshot.get("remaining")))
                if value is None]
            text = json.dumps(facts, ensure_ascii=False, default=str)
            if facts["frame_path"]:
                Path(facts["frame_path"]).with_suffix(".xuanhuang.json").write_text(text, encoding="utf-8")
            self._log("detail", f"日常_玄荒现场证据：{text}")
        except Exception as exc:
            try:
                self._log("warning", f"玄荒现场证据未持久化：{type(exc).__name__}: {exc}")
            except Exception:
                pass  # Diagnostics never alter the battle wait.

    def _daily_xuanhuang_wait_battle_done(
        self,
        context: Any,
        *,
        timeout_seconds: float,
        poll_seconds: float,
        stall_seconds: float = 300.0,
        entry_snapshot: Any = None,
    ):
        """等待 #420 结算；返回 ``"settled"`` 或零伤害停滞 ``"stalled"``。

        ``timeout_seconds`` 只约束连续无法识别战斗/结算画面。战斗画面不是
        进展：2026-10-20 实机 #419 持续 46 分钟、首领 100%、伤害 0，旧逻辑按
        画面续租占住设备。只有 #419「个人伤害」可信增长才续外层活性租约。
        超过 ``stall_seconds`` 无增长、且最近读数确为可读面板时才判停滞交调用方
        安全离场；面板持续不可读不算零伤害，不续租也不离场，由外层预算兜底。
        """
        started_at = time.monotonic()
        deadline = started_at + timeout_seconds
        progress_deadline = started_at + stall_seconds
        next_status_at = started_at
        last_damage: tuple[float, str] | None = None
        last_readable_at: float | None = None
        first_scene_recorded = False
        last_419: tuple[Any, ...] | None = None
        while True:
            _wait_scene_match = yield from context.wait_scene([*XUANHUANG_BATTLE_SCENES, 420], wait=5.0, required=False)
            (scene_id, _score, frame) = (
                (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
                if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
            )
            if scene_id == 420:
                return "settled"
            now = time.monotonic()
            if scene_id in XUANHUANG_BATTLE_SCENES:
                deadline = now + timeout_seconds
            if scene_id == 419 and frame:
                raw_ocr = context.ocr_text_in_shapes(
                    419, ("个人伤害",), padding=4, frame_data_url=frame,
                )
                reading = xuanhuang_damage_reading(raw_ocr)
                last_419 = (frame, raw_ocr, reading, scene_id, _score)
                if not first_scene_recorded:
                    first_scene_recorded = True
                    self._daily_xuanhuang_scene_evidence(
                        "first_419", frame, raw_ocr, reading, scene_id=scene_id, score=_score,
                        elapsed_seconds=now - started_at, last_damage=last_damage,
                        entry_snapshot=entry_snapshot)
                if reading is not None and reading[0] != "unreadable":
                    last_readable_at = now
                if reading is not None and reading[0] == "value" and (
                        xuanhuang_damage_grew(last_damage, (reading[1], reading[2]))
                        if last_damage is not None else _damage_magnitude(reading[1], reading[2]) is not None):
                    last_damage = (reading[1], reading[2])
                    progress_deadline = now + stall_seconds
                    renew = getattr(self, "renew_job_liveness_lease", None)
                    if callable(renew):
                        renew(stall_seconds + 60.0, f"玄荒个人伤害增长至 {reading[1]:g}{reading[2]}")
            if now >= next_status_at:
                status_setter = getattr(self, "_set_status_locked", None)
                status_lock = getattr(self, "_lock", None)
                if callable(status_setter) and status_lock is not None:
                    with status_lock:
                        status_setter(
                            "running",
                            f"日常_玄荒：自动战斗中，已等待 {int(now - started_at)} 秒，"
                            f"个人伤害 {f'{last_damage[0]:g}{last_damage[1]}' if last_damage else 0}",
                            phase="daily_xuanhuang_battle",
                            current_scene=scene_id,
                        )
                    status_persister = getattr(self, "_persist_status", None)
                    if callable(status_persister):
                        status_persister(min_interval_seconds=2.0)
                next_status_at = now + 30.0
            if (now >= progress_deadline and last_readable_at is not None
                    and now - last_readable_at <= 30.0):
                log = getattr(self, "_log", None)
                if callable(log):
                    log("warning", f"日常_玄荒：{stall_seconds:g} 秒无个人伤害推进"
                                   f"（末次可信读数 {last_damage or 0}，场景 #{scene_id}），判定零进展停滞")
                if last_419 is not None:
                    self._daily_xuanhuang_scene_evidence(
                        "stall", last_419[0], last_419[1], last_419[2], scene_id=last_419[3],
                        score=last_419[4], elapsed_seconds=now - started_at,
                        last_damage=last_damage, entry_snapshot=entry_snapshot)
                return "stalled"
            if now >= deadline:
                raise TimeoutError(
                    "日常_玄荒：连续无法识别玄荒战斗或结算 #420 "
                    f"超过 {timeout_seconds:g} 秒"
                )
            yield from context.wait_action_settle(poll_seconds)

    def _daily_xuanhuang_leave_finished_battle(
        self,
        context: Any,
        *,
        view_timeout: float,
    ):
        return (yield from leave_xuanhuang(context, view_timeout=view_timeout))

    def _daily_xuanhuang_fight_and_leave(
        self,
        context: Any,
        *,
        view_timeout: float,
        timeout_seconds: float,
        poll_seconds: float,
        stall_seconds: float,
    ):
        """等待当前战斗并离场到 #34；结算返回 True，零伤害停滞返回 False。

        停滞离场前后各读一次原生奖励次数并记日志：次数下降说明期间已结算
        领奖，按结算计轮，不把真实消耗当作停滞重进。
        """
        before_snapshot = self._daily_xuanhuang_runtime_snapshot()
        before = xuanhuang_verified_remaining(before_snapshot)
        outcome = yield from self._daily_xuanhuang_wait_battle_done(
            context,
            timeout_seconds=timeout_seconds,
            poll_seconds=poll_seconds,
            stall_seconds=stall_seconds,
            entry_snapshot=before_snapshot,
        )
        if outcome == "stalled":
            yield from leave_xuanhuang(context, view_timeout=view_timeout, stalled_battle=True)
            after = xuanhuang_verified_remaining(self._daily_xuanhuang_runtime_snapshot())
            log = getattr(self, "_log", None)
            if callable(log):
                log("detail", f"日常_玄荒：零伤害停滞离场，原生奖励次数 {before} -> {after}")
            verdict = xuanhuang_stall_verdict(before, after)
            if verdict == "unverified":
                # Unknown/contradictory counts cannot prove no chance was spent;
                # both call sites stop at #34 instead of re-entering.
                raise RuntimeError(
                    f"日常_玄荒：零伤害离场后原生奖励次数无法核验或矛盾（{before} -> {after}），"
                    "已回 #34，停止不再入场"
                )
            return verdict == "settled"
        yield from self._daily_xuanhuang_leave_finished_battle(
            context,
            view_timeout=view_timeout,
        )
        return True

    def _run_daily_xuanhuang_flow(
        self,
        context: Any,
        payload: dict[str, Any],
    ):
        view_timeout = max(1.0, float(payload.get("view_timeout") or 60.0))
        recommend_timeout_seconds = max(
            0.01,
            float(payload.get("recommend_timeout_seconds") or 60.0),
        )
        battle_timeout_seconds = max(
            0.01,
            # This is the maximum continuous time without recognizing either
            # an active battle or its result; recognized frames only renew
            # this deadline, never the outer Job liveness lease.
            float(payload.get("battle_timeout_seconds") or 120.0),
        )
        # Damage progress, not battle-scene identity, keeps the device. Normal
        # rewarded kills settle in ~2 minutes (live 2026-10-19).
        battle_stall_seconds = max(
            1.0,
            float(payload.get("battle_stall_seconds") or 300.0),
        )
        # Entering does not spend reward chances (deducted on pickup), so one
        # fresh entry may follow a zero-damage stall; a repeat stops the Job.
        max_stalled_entries = max(0, int(payload.get("max_stalled_entries", 1)))
        zero_damage_retry_minutes = max(
            10.0, float(payload.get("zero_damage_retry_minutes") or 120.0))
        stalled_entries = 0
        battle_poll_seconds = max(
            0.0,
            float(payload.get("battle_poll_seconds") or 1.0),
        )
        battle_entry_timeout_seconds = max(
            1.0,
            float(payload.get("battle_entry_timeout_seconds") or 15.0),
        )
        battle_entry_max_clicks = max(
            1,
            int(payload.get("battle_entry_max_clicks") or 3),
        )
        counter_attempts = max(1, int(payload.get("counter_attempts") or 8))
        counter_retry_seconds = max(
            0.0,
            float(payload.get("counter_retry_seconds") or 0.8),
        )
        current_scene_probe_attempts_value = payload.get(
            "current_scene_probe_attempts",
            payload.get("resume_probe_attempts") or 3,
        )
        current_scene_probe_attempts = max(1, int(current_scene_probe_attempts_value))
        current_scene_probe_retry_seconds_value = payload.get(
            "current_scene_probe_retry_seconds",
            payload.get("resume_probe_retry_seconds") or 0.5,
        )
        current_scene_probe_retry_seconds = max(0.0, float(current_scene_probe_retry_seconds_value))
        resume_transition_timeout_seconds = max(
            1.0,
            float(payload.get("resume_transition_timeout_seconds") or 60.0),
        )
        max_rounds = max(1, int(payload.get("max_rounds") or 20))
        rounds_completed = 0

        start_from_counter = False
        resume_battle_scene: int | None = None
        for attempt in range(current_scene_probe_attempts):
            # 作业入口必须先回答“当前实际在哪”，不能只把 #418 当作一次性
            # 候选探针；后者偶发漏判时会错误地先 goto #34，丢掉已在挑战页
            # 且次数为 0 的业务终态。
            _wait_scene_match = yield from context.wait_scene(wait=5.0, required=False)
            (current_scene, _score, _frame) = (
                (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
                if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
            )
            if current_scene == 418:
                start_from_counter = True
                break
            if current_scene in XUANHUANG_BATTLE_SCENES | {420}:
                resume_battle_scene = current_scene
                break
            if current_scene is not None:
                break
            if attempt + 1 < current_scene_probe_attempts:
                yield from context.wait_action_settle(current_scene_probe_retry_seconds)

        if current_scene is None:
            # A long #186/#419 battle can finish between Scheduler attempts.
            # Its departure briefly renders a blank transition frame with no
            # actionable control. Treating that frame as a missing route makes
            # go_scene(34) fail before the world page has time to appear.
            # Wait only for existing safe anchors; this adds no asset identity
            # and performs no irreversible click during the transition.
            resumed = yield from context.wait_scene(
                [34,
                418,
                186,
                419,
                420,
                85,
                678,
                395,
                55],
                wait=resume_transition_timeout_seconds,
                label="日常_玄荒：等待战斗退出过渡落到已知页面",
            )
            current_scene = resumed.id
            if current_scene == 418:
                start_from_counter = True
            elif current_scene in XUANHUANG_BATTLE_SCENES | {420}:
                resume_battle_scene = current_scene
            elif current_scene in {395, 55}:
                yield from context.go_scene(34)

        while True:
            # 每日两次是用户目标。不能等奖励次数耗尽才检查，否则有额外
            # 奖励次数时会无端再入场；正在进行的战斗仍先安全完成/离场。
            if resume_battle_scene is None and xuanhuang_daily_target_complete(
                    self._daily_xuanhuang_target_snapshot()):
                remaining = xuanhuang_verified_remaining(self._daily_xuanhuang_runtime_snapshot(payload))
                return (yield from self._daily_xuanhuang_finish_daily_target(
                    context, rounds_completed, reward_chances_remaining=remaining))
            # A settled round has already loaded this period's counter. The
            # final round can remove its daily-list entry, so navigating back
            # through open_daily_entry first needlessly scans the whole list
            # (live 2026-10-10: last remaining=1, #420 -> #34, native=0).
            # This shortcut is only after this attempt observed settlement;
            # This is the reward counter, not the daily participation target.
            # Unrewarded entry cannot kill below20%; report the deficit separately.
            # initial entry still naturally loads the module, and resumed
            # battles must finish before their counter can close the Job.
            if rounds_completed and resume_battle_scene is None:
                settled = self._daily_xuanhuang_runtime_snapshot(payload)
                if (settled.get("complete") is True
                        and settled.get("counter_loaded") is True
                        and settled.get("remaining") == 0):
                    return (yield from self._daily_xuanhuang_finish_reward_clear(context, rounds_completed))
            if resume_battle_scene is not None:
                if resume_battle_scene != 420:
                    resumed_counter = self._daily_xuanhuang_runtime_snapshot(payload)
                    if (resumed_counter.get("complete") is True
                            and resumed_counter.get("counter_loaded") is True
                            and resumed_counter.get("remaining") == 0):
                        # Re-entry into an unrewarded fight must not wait for
                        # an impossible kill/settlement below20% HP. Current
                        # Quest facts decide completed versus supply-required.
                        return (yield from self._daily_xuanhuang_finish_reward_clear(context, rounds_completed))
                    settled = yield from self._daily_xuanhuang_fight_and_leave(
                        context,
                        view_timeout=view_timeout,
                        timeout_seconds=battle_timeout_seconds,
                        poll_seconds=battle_poll_seconds,
                        stall_seconds=battle_stall_seconds,
                    )
                else:
                    yield from self._daily_xuanhuang_leave_finished_battle(
                        context,
                        view_timeout=view_timeout,
                    )
                    settled = True
                resume_battle_scene = None
                if settled:
                    rounds_completed += 1
                else:
                    stalled_entries += 1
                    if stalled_entries > max_stalled_entries:
                        return (yield from self._daily_xuanhuang_defer_zero_damage(
                            context, rounds_completed, stalled_entries, zero_damage_retry_minutes))
                continue
            if not start_from_counter:
                yield from context.go_scene(34)
                counter_state = yield from self._daily_xuanhuang_open_counter(
                    context,
                    payload=payload,
                    view_timeout=view_timeout,
                    recommend_timeout_seconds=recommend_timeout_seconds,
                )
                if counter_state == "done":
                    return (yield from self._daily_xuanhuang_finish_reward_clear(context, rounds_completed))
            start_from_counter = False
            remaining = yield from self._daily_xuanhuang_read_remaining(
                context,
                payload=payload,
                attempts=counter_attempts,
                retry_seconds=counter_retry_seconds,
            )
            if remaining == 0:
                return (yield from self._daily_xuanhuang_finish_reward_clear(context, rounds_completed))
            if rounds_completed >= max_rounds:
                raise RuntimeError(
                    f"日常_玄荒：已挑战 {rounds_completed} 轮但剩余次数仍为 {remaining}"
                )

            # #418 的「前往」偶发会吞掉一次点击。不能在没有确认页面状态的
            # 情况下直接补点（挑战次数属于不可逆动作）；复用 Runtime 的
            # wait_click_then_scene：只有新帧仍可靠识别为源场景 #418 时才重试，
            # 一旦已进入 #419/#420 或变成 unknown 就停止补点。
            yield from context.wait_click_then_scene(
                418,
                "前往",
                *XUANHUANG_BATTLE_SCENES,
                420,
                timeout=battle_entry_timeout_seconds,
                settle_seconds=1.0,
                retry_if_source_remains=True,
                max_clicks=battle_entry_max_clicks,
                label="日常_玄荒：点击前往后等待玄荒战斗或结算 #420",
            )
            settled = yield from self._daily_xuanhuang_fight_and_leave(
                context,
                view_timeout=view_timeout,
                timeout_seconds=battle_timeout_seconds,
                poll_seconds=battle_poll_seconds,
                stall_seconds=battle_stall_seconds,
            )
            if settled:
                rounds_completed += 1
                continue
            stalled_entries += 1
            if stalled_entries > max_stalled_entries:
                return (yield from self._daily_xuanhuang_defer_zero_damage(
                    context, rounds_completed, stalled_entries, zero_damage_retry_minutes))

    def _execute_daily_xuanhuang_task(
        self,
        ctx: dict[str, Any],
        stop_event: threading.Event,
        payload: dict[str, Any] | None = None,
    ):
        payload = dict(payload or {})
        asset_tree_path = ctx.get("asset_tree_path")
        if not isinstance(asset_tree_path, Path):
            raise RuntimeError("缺少日常_玄荒资产树路径，无法执行作业")
        return (
            yield from self._execute_daily_task(
                ctx,
                stop_event,
                payload,
                task_type="daily_xuanhuang",
                label="日常_玄荒",
                flow=lambda context: self._run_daily_xuanhuang_flow(context, payload),
            )
        )
