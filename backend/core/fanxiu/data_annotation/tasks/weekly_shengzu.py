from __future__ import annotations

from datetime import datetime, time as dt_time, timedelta
from pathlib import Path
from typing import Any


WEEKLY_SHENGZU_WEEKDAY = 6  # Python weekday: Sunday
WEEKLY_SHENGZU_TRIGGER_TIME = dt_time(20, 0)
# The in-game schedule explicitly opens Sunday 20:00–20:30. The previous
# five-minute admission window incorrectly discarded recoverable failures.
WEEKLY_SHENGZU_WINDOW_END = dt_time(20, 30)


def _now() -> datetime:
    return datetime.now()


def _next_weekly_shengzu_trigger(now: datetime) -> datetime:
    for day_offset in range(8):
        candidate_date = now.date() + timedelta(days=day_offset)
        if candidate_date.weekday() != WEEKLY_SHENGZU_WEEKDAY:
            continue
        candidate = datetime.combine(candidate_date, WEEKLY_SHENGZU_TRIGGER_TIME)
        if candidate > now:
            return candidate
    raise RuntimeError("无法计算周常_圣祖下次触发时间")


def _weekly_shengzu_in_window(now: datetime) -> bool:
    return (
        now.weekday() == WEEKLY_SHENGZU_WEEKDAY
        and WEEKLY_SHENGZU_TRIGGER_TIME <= now.time() <= WEEKLY_SHENGZU_WINDOW_END
    )


def weekly_shengzu_boss_is_finished(snapshot: dict[str, Any], now: datetime) -> bool:
    """Only this week's positively dead native boss can close this obligation.

    Next-refresh identity rejects a stale previous week's cached dead VO.
    The caller must first prove the real #385 Saint Ancestor entrance page.
    """
    return (_weekly_shengzu_in_window(now) and snapshot.get("complete") is True and snapshot.get("is_big_boss") is True
            and snapshot.get("is_dead") is True and snapshot.get("hp") == 0
            and snapshot.get("next_refresh_epoch_ms") == int(_next_weekly_shengzu_trigger(now).timestamp() * 1000))


class WeeklyShengzuTaskMixin:
    """执行周日 20:00-20:30 的“周常_圣祖”闭环。"""

    def weekly_shengzu_admission(self, payload: dict[str, Any] | None = None) -> dict[str, Any] | None:
        payload = dict(payload or {})
        now = _now()
        if _weekly_shengzu_in_window(now):
            return None
        return self._persist_admission_decision(payload, {
            "result": "success",
            "message": "周常_圣祖：当前不在周日 20:00:00-20:30:00 窗口，未执行游戏操作",
            "next_time": _next_weekly_shengzu_trigger(now).strftime("%Y-%m-%d %H:%M:%S"),
            "current_scene": None,
        })

    def _open_weekly_shengzu_from_daily(
        self,
        context: Any,
        *,
        max_scrolls: int,
        transition_timeout: float,
    ):
        yield from context.go_scene(69)
        for scroll_index in range(max(0, int(max_scrolls)) + 1):
            frame = context.cur_frame(update=True)
            items = context.find_floating_items_by_anchor_text(
                69,
                "任务块模板",
                "标题",
                "圣祖",
                container_shape="滚动窗口",
                frame_data_url=frame,
                match_mode="contains",
            )
            if len(items) > 1:
                raise RuntimeError("周常_圣祖：#69 中“圣祖”任务块不唯一，停止点击")
            if len(items) == 1:
                item = items[0]
                if not context.floating_item_is_fully_inside(item, "滚动窗口"):
                    raise RuntimeError("周常_圣祖：#69“圣祖”任务块位于滚动窗口边缘，停止点击")
                if not context.floating_item_field_is_inside(item, "任务状态", "滚动窗口"):
                    raise RuntimeError("周常_圣祖：#69“圣祖”任务块的前往按钮不在滚动窗口内，停止点击")
                status_text = context.read_floating_item_field(
                    item,
                    "任务状态",
                    frame_data_url=frame,
                )
                if not status_text.strip():
                    # This task row can omit its action caption entirely.
                    # Its unique, fully visible title is also a verified entry;
                    # require the real #384 landing before proceeding.
                    context.click_floating_item_field(item, "标题")
                    self._log("action", "周常_圣祖：状态区域为空，点击已唯一核对的任务标题入口")
                elif "前往" in status_text:
                    context.click_floating_item_field(item, "任务状态")
                else:
                    raise RuntimeError(f"周常_圣祖：#69“圣祖”任务状态不是前往：{status_text!r}")
                yield from context.wait_scene(
                    [384],
                    wait=transition_timeout,
                    label="周常_圣祖：等待入口页 #384",
                )
                return
            if scroll_index >= max_scrolls:
                break
            changed = yield from context.scroll_shape_content(69, "滚动窗口")
            if not changed:
                break
        raise RuntimeError("周常_圣祖：滚动 #69 后仍未找到“圣祖”任务块")

    def _goto_weekly_shengzu(
        self,
        context: Any,
        *,
        max_scrolls: int,
        transition_timeout: float,
    ):
        _wait_scene_match = yield from context.wait_scene([338, 383, 384, 385, 85, 69, 34], wait=5.0, required=False)
        (scene_id, _score, _frame) = (
            (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
            if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
        )
        if scene_id in {338, 85}:
            # A previous attempt can have entered combat before its navigation
            # observation failed. Consume the live combat boundary instead of
            # navigating back into the challenge a second time.
            return scene_id
        if scene_id == 385:
            return 385
        if scene_id == 383:
            # The live announcement can enter combat directly. Consume that
            # landing once; navigating back to #385 would replay the entrance.
            landed = yield from context.wait_click_then_scene(
                383, "前往", [338, 385, 85], timeout=transition_timeout,
                label="周常_圣祖：从降临公告核对真实落点")
            return getattr(landed, "id", landed)
        if scene_id != 384:
            yield from self._open_weekly_shengzu_from_daily(
                context,
                max_scrolls=max_scrolls,
                transition_timeout=transition_timeout,
            )
        # A defeated weekly boss leaves a silhouette/unknown card, with no
        # live "前往" control. Never click that old fixed button position.
        yield from context.wait_scene_exact([384], timeout=transition_timeout)
        from backend.core.fanxiu.instrumentation.cross_big_boss import read_cross_big_boss_snapshot
        boss = read_cross_big_boss_snapshot()
        if weekly_shengzu_boss_is_finished(boss, _now()):
            return 384
        yield from context.click_shape_center_then_scene(
            384,
            "前往",
            385,
            timeout=transition_timeout,
            label="周常_圣祖：等待挑战页 #385",
        )

    def _execute_weekly_shengzu_task(
        self,
        ctx: dict[str, Any],
        stop_event: Any,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = dict(payload or {})
        now = _now()
        next_time = _next_weekly_shengzu_trigger(now).strftime("%Y-%m-%d %H:%M:%S")

        asset_tree_path = ctx.get("asset_tree_path")
        if not isinstance(asset_tree_path, Path):
            raise RuntimeError("缺少周常_圣祖资产树路径，无法执行作业")
        context = self._behavior_tree_context(ctx, asset_tree_path, stop_event=stop_event)
        transition_timeout = float(payload.get("transition_timeout_seconds") or 20.0)
        max_scrolls = max(0, int(payload.get("max_daily_scrolls") or 30))
        challenge_wait_seconds = max(30.0, float(payload.get("challenge_wait_seconds") or 30.0))

        entry_scene_id = yield from self._goto_weekly_shengzu(
            context,
            max_scrolls=max_scrolls,
            transition_timeout=transition_timeout,
        )
        completed_view = entry_scene_id
        verified_combat = entry_scene_id == 338
        if entry_scene_id == 85:
            combat = yield from context.wait_scene_exact([85], timeout=transition_timeout)
            # 圣祖与魔祖的战斗控件相同，魔祖专用标识不匹配时会落到通用战斗页。
            objective = context.ocr_text_in_shapes(
                338, ["战斗数据标题"], frame_data_url=combat.frame_data_url, crop=True, padding=4,
            )
            verified_combat = "合力击败圣祖" in "".join(objective.split())
        if not verified_combat:
            yield from context.wait_scene_exact(
                [entry_scene_id if entry_scene_id in {384, 85} else 385], timeout=transition_timeout)
            from backend.core.fanxiu.instrumentation.cross_big_boss import read_cross_big_boss_snapshot
            boss = read_cross_big_boss_snapshot()
            if not boss.get("complete"):
                raise RuntimeError("周常_圣祖：入口已打开但原生 Boss 状态不完整，未提交挑战")
            if weekly_shengzu_boss_is_finished(boss, _now()):
                yield from context.go_scene(34)
                yield from context.wait_scene_exact([34], timeout=transition_timeout)
                context.set_next_time(next_time)
                message = "周常_圣祖：本期 Boss 已被击败，本次未完成参战；不补打，下周再运行"
                context.set_completion_message(message)
                return {"result": "success", "business_status": "unavailable", "achieved": False,
                        "message": message, "boss_observation": boss, "current_scene": 34}
            if entry_scene_id == 85:
                raise RuntimeError("周常_圣祖：入口已执行，但普通战斗画面尚未证明圣祖参战；保留落点，禁止重放入口")
            completed_view = yield from context.wait_click_then_scene(
                385,
                "前往挑战",
                [338, 34, 339],
                timeout=challenge_wait_seconds,
                label="周常_圣祖：等待挑战落点",
            )
        completed_scene_id = getattr(completed_view, "id", completed_view)
        if completed_scene_id == 338:
            combat = yield from context.wait_scene_exact([338], timeout=10.0)
            title = context.ocr_text_in_shapes(338, ["圣祖战斗身份"], frame_data_url=combat.frame_data_url)
            if "圣祖" not in title:
                raise RuntimeError(f"周常_圣祖：共用战斗页尚未证明圣祖身份：{title!r}")
        yield from context.wait_action_settle(challenge_wait_seconds)
        if completed_scene_id in {338, 85}:
            # The shared combat exit is an annotated icon. Floating effects
            # can cover its caption, so use the verified Shape contract.
            yield from context.wait_click(completed_scene_id, "离开")
            self._log("action", f"周常_圣祖：运行至少 {challenge_wait_seconds:.0f} 秒后点击共用战斗页离开 Shape")
            yield from context.wait_action_settle(1.0)
        yield from context.go_scene(34)
        message = f"周常_圣祖：已参战并运行至少 {challenge_wait_seconds:.0f} 秒，离开后返回世界 #34"
        context.set_next_time(next_time)
        self._log("success", message)
        return {
            "result": "success",
            "message": message,
            "current_scene": 34,
        }
