from __future__ import annotations

import time
from datetime import datetime, time as dt_time, timedelta
from pathlib import Path
from typing import Any

from backend.core.fanxiu.data_annotation.schedule_navigation import (
    select_schedule_activity,
)
from backend.core.fanxiu.client.mumu_control import text_mumu_adb


LINGQUAN_TRIGGER_TIME = dt_time(20, 30)
LINGQUAN_QUESTION_START_TIME = dt_time(20, 33)
LINGQUAN_QUESTION_CUTOFF = dt_time(20, 41)
LINGQUAN_EXIT_TIME = dt_time(20, 43)
# 单次离场落点重识别等待上限，避免窄期望集合把一次 wait_scene 拖满整段
# deadline；外层循环仍以总 deadline 反复重试。
LINGQUAN_LEAVE_REDISCOVER_WAIT_SECONDS = 10.0
# 每层「离开 → 确认弹窗 → 加载」实测约 35-40 秒（加载期分层识别可达
# 20 余秒），#388 → #85 → #34 至少两层，总预算须覆盖多层而非单层。
LINGQUAN_EXIT_TIMEOUT_SECONDS = 150.0
# 20:41 后的补跑只负责把仍停留在灵泉活动场景的角色带回 #34；超过该时刻
# 不再入场观察，避免很晚的补跑占用模拟器。
LINGQUAN_RERUN_EXIT_UNTIL = dt_time(21, 0)
LINGQUAN_DEW_DIALOGUE = 993
LINGQUAN_DEW_CONFIRM = 994
LINGQUAN_EXIT_SCENES = [34, 389, 388, 186, 85, LINGQUAN_DEW_DIALOGUE, LINGQUAN_DEW_CONFIRM]


class _LingquanWindowExpired(RuntimeError):
    """Internal control flow: the current day's Lingquan window has ended."""


def _now() -> datetime:
    return datetime.now()


def _next_trigger(now: datetime) -> datetime:
    candidate = datetime.combine(now.date(), LINGQUAN_TRIGGER_TIME)
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate


def _deadline(now: datetime, value: dt_time) -> datetime:
    return datetime.combine(now.date(), value)


class LingquanTaskMixin:
    """Daily Lingquan entry, timed quiz loop, and timed scene exit."""

    def daily_lingquan_admission(self, payload: dict[str, Any] | None = None) -> dict[str, Any] | None:
        payload = dict(payload or {})
        now = _now()
        if LINGQUAN_TRIGGER_TIME <= now.time() < LINGQUAN_RERUN_EXIT_UNTIL:
            return None
        return self._persist_admission_decision(payload, {
            "result": "success",
            "message": "日常_灵泉：当前不在 20:30:00-20:59:59 入场/答题/离场窗口，未执行游戏操作",
            "next_time": _next_trigger(now).strftime("%Y-%m-%d %H:%M:%S"),
            "current_scene": None,
        })

    def _wait_lingquan_until(self, context: Any, deadline: datetime, *, poll_seconds: float = 1.0):
        while True:
            remaining = (deadline - _now()).total_seconds()
            if remaining <= 0:
                return
            yield from context.wait_action_settle(min(max(0.1, poll_seconds), remaining))

    @staticmethod
    def _lingquan_timeout(deadline: datetime, requested: float) -> float:
        remaining = (deadline - _now()).total_seconds()
        if remaining <= 0:
            raise _LingquanWindowExpired("日常_灵泉：本日窗口已结束")
        return min(max(0.1, float(requested)), remaining)

    @staticmethod
    def _lingquan_window_timeout(deadline: datetime) -> float:
        remaining = (deadline - _now()).total_seconds()
        if remaining <= 0:
            raise _LingquanWindowExpired("日常_灵泉：本日窗口已结束")
        return max(0.1, remaining)

    @staticmethod
    def _lingquan_question_page_timeout(deadline: datetime, requested: float) -> float:
        """Wait through the pre-question holding screen instead of failing at 20 seconds."""
        now = _now()
        ready_at = _deadline(now, LINGQUAN_QUESTION_START_TIME)
        target = now + timedelta(seconds=max(0.1, float(requested)))
        if now < ready_at:
            target = max(target, ready_at + timedelta(seconds=max(0.1, float(requested))))
        return LingquanTaskMixin._lingquan_window_timeout(min(deadline, target))

    @staticmethod
    def _view_id(view: Any) -> int | None:
        value = getattr(view, "id", view)
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    def _click_lingquan_enter_question(
        self,
        context: Any,
        *,
        deadline: datetime,
        transition_timeout: float,
    ):
        # #388's pre-question page keeps a countdown until 20:33; the
        # "前往回答" button (shape 进入问答) can legitimately appear later than
        # the generic 20s wait_click shape budget. Share the windowed pre-click
        # timeout with the shape wait instead of letting wait_click_then_scene
        # fall back to its default while the post-click wait is already extended.
        timeout = self._lingquan_question_page_timeout(deadline, transition_timeout)
        yield from context.wait_click(388, "进入问答", timeout=timeout)
        yield from context.wait_action_settle(1.0)
        yield from context.wait_scene_exact(
            [389],
            timeout=self._lingquan_timeout(deadline, transition_timeout),
            label="日常_灵泉：进入问答后等待 #389",
        )

    def _enter_lingquan(self, context: Any, *, transition_timeout: float, deadline: datetime):
        activity_scenes = [LINGQUAN_DEW_DIALOGUE, LINGQUAN_DEW_CONFIRM, 389, 388, 387, 386]
        entry_scenes = [*activity_scenes, 66, 34, 52, 53]
        _wait_scene_match = yield from context.wait_scene(entry_scenes, wait=5.0, required=False)
        (scene_id, _score, _frame) = (
            (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
            if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
        )
        if scene_id is None:
            self._log("info", "日常_灵泉：当前为过渡/未知画面，等待进入稳定业务场景")
            waited = yield from context.wait_scene(
                activity_scenes,
                wait=self._lingquan_window_timeout(deadline),
                label="日常_灵泉：等待过渡结束并进入稳定业务场景",
            )
            scene_id = self._view_id(waited)
        if scene_id == 389:
            self._log("info", "日常_灵泉：已在答题页 #389，直接继续本轮答题")
            return
        if scene_id in {52, 53}:
            # A higher-priority window can preempt Lundao after seating but
            # before its reward confirmation/exit. That business boundary is
            # not a generic goto edge: resolve it through Lundao's native fact
            # guard and annotated exit before opening the activity schedule.
            if scene_id == 52:
                scene_id, _score, _text = yield from self._confirm_daily_lundao_reward_scene(context)
            if scene_id in {53, 186}:
                yield from self._leave_daily_lundao_seated_for_daily_entry(context, scene_id)
            yield from context.go_scene(34)
            yield from context.wait_scene_exact([34], timeout=self._lingquan_timeout(deadline, transition_timeout))
            scene_id = 34
        if scene_id == LINGQUAN_DEW_DIALOGUE:
            timeout = self._lingquan_timeout(deadline, transition_timeout)
            yield from context.wait_click_then_scene(
                LINGQUAN_DEW_DIALOGUE, "品尝灵露", LINGQUAN_DEW_CONFIRM, timeout=timeout,
            )
            scene_id = LINGQUAN_DEW_CONFIRM
        if scene_id == LINGQUAN_DEW_CONFIRM:
            timeout = self._lingquan_timeout(deadline, transition_timeout)
            yield from context.wait_click_then_scene(LINGQUAN_DEW_CONFIRM, "品尝", 388, timeout=timeout)
            scene_id = 388
        if scene_id == 388:
            yield from self._click_lingquan_enter_question(
                context,
                deadline=deadline,
                transition_timeout=transition_timeout,
            )
            return
        if scene_id == 34:
            self._log("info", "日常_灵泉：未识别到 #386，使用 #34 → #66[前往] 活动入口")
            self._lingquan_timeout(deadline, transition_timeout)
            yield from context.go_scene(66)
            scene_id = 66
        elif scene_id not in {66, 386, 387}:
            self._log("info", "日常_灵泉：当前不在活动入口，使用 #34 → #66[前往] 活动入口")
            yield from context.go_scene(34)
            self._lingquan_timeout(deadline, transition_timeout)
            yield from context.go_scene(66)
            scene_id = 66
        if scene_id == 66:
            settle_seconds = self._lingquan_timeout(deadline, 3.0)
            yield from context.wait_action_settle(settle_seconds)
            timeout = self._lingquan_timeout(deadline, transition_timeout)
            yield from select_schedule_activity(
                context,
                r"灵泉",
                enter=True,
                settle_seconds=min(0.8, settle_seconds),
            )
            yield from context.wait_scene(
                [386],
                wait=timeout,
                label="日常_灵泉：等待已校验的活动卡片进入 #386",
            )
            scene_id = 386
        if scene_id == 386:
            landed = yield from context.wait_click_then_scene(
                386, "前往", [387, 388, 389],
                timeout=self._lingquan_window_timeout(deadline),
                label="日常_灵泉：等待过渡结束并进入 #387/#388/#389",
            )
            scene_id = self._view_id(landed)
        if scene_id == 389:
            return
        if scene_id == 388:
            yield from self._click_lingquan_enter_question(
                context,
                deadline=deadline,
                transition_timeout=transition_timeout,
            )
            return
        if scene_id != 387:
            raise RuntimeError(f"日常_灵泉：过渡结束后落点无效：{scene_id!r}")
        timeout = self._lingquan_timeout(deadline, transition_timeout)
        yield from context.wait_click_then_scene(387, "灵泉", 303, timeout=timeout)
        yield from context.advance_dialogue(303, "对话", label="日常_灵泉：推进管事对话")
        timeout = self._lingquan_timeout(deadline, transition_timeout)
        yield from context.wait_scene([388], wait=timeout, label="日常_灵泉：等待准备页 #388")
        yield from self._click_lingquan_enter_question(
            context,
            deadline=deadline,
            transition_timeout=transition_timeout,
        )

    def _ensure_lingquan_question_scene(
        self,
        context: Any,
        *,
        cutoff: datetime,
        transition_timeout: float,
    ):
        """Keep the active quiz window anchored at #389."""
        _wait_scene_match = yield from context.wait_scene([389, 388, 387, 386, 66, 34], wait=5.0, required=False)
        (scene_id, _score, _frame) = (
            (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
            if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
        )
        if scene_id == 389:
            return
        self._log(
            "warning",
            f"日常_灵泉：答题窗口内发现当前不在 #389（#{scene_id or 'unknown'}），自动恢复答题页",
        )
        yield from self._enter_lingquan(
            context,
            transition_timeout=transition_timeout,
            deadline=cutoff,
        )
        _wait_scene_match = yield from context.wait_scene([389], wait=5.0, required=False)
        (scene_id, _score, _frame) = (
            (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
            if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
        )
        if scene_id != 389:
            raise TimeoutError("日常_灵泉：窗口内恢复后仍未确认到 #389")

    def _answer_lingquan_question(
        self,
        context: Any,
        *,
        frame_data_url: str | None,
        transition_timeout: float,
        score_threshold: float,
        cutoff: datetime,
        question_text: str | None = None,
        previous_matched_question: str = "",
    ):
        started_at = time.perf_counter()
        from backend.core.fanxiu.quiz.store import (
            match_lingquan_question_cached,
        )

        question_text = str(
            question_text
            if question_text is not None
            else context.ocr_text_in_shapes(389, ("题目",), frame_data_url=frame_data_url)
        ).strip()
        matched, score = match_lingquan_question_cached(question_text)
        if matched is None or score <= score_threshold:
            self._log("warning", f"日常_灵泉：题库未可靠匹配（{score:.1f}），跳过：{question_text!r}")
            return {"answered": False, "question": question_text, "score": score}
        if previous_matched_question and matched.question == previous_matched_question:
            return {
                "answered": False,
                "duplicate": True,
                "question": question_text,
                "matched_question": matched.question,
                "score": score,
            }

        self._log("info", f"日常_灵泉：匹配 {score:.1f}%，答案：{matched.answer}")
        # 打开的是 MuMu/Android 系统输入法；键盘会改变画面底部，不能把
        # “必须识别成 #390”作为继续输入的前置条件。#390 只提供发送按钮
        # 的宿主 Shape 配置，实际画面和坐标仍以当前业务宿主为准。
        remaining = (cutoff - _now()).total_seconds()
        if remaining <= 0:
            return {"answered": False}
        page = yield from context.wait_scene([389], wait=min(remaining, transition_timeout), required=False)
        if page is None or page.scene_id != 389 or _now() >= cutoff:
            return {"answered": False}
        context.click_shape(389, "输入", frame_data_url=page.frame_data_url)
        yield from context.wait_action_settle(0.5)
        input_ready_at = time.perf_counter()
        # The Unicode MuMuManager command can exceed the default 5s while
        # loading the next question. Give this windowed task an explicit
        # bounded transport budget; a timeout still preserves its uncertainty.
        text_mumu_adb(matched.answer, timeout_s=15)
        yield from context.wait_action_settle(0.5)
        text_ready_at = time.perf_counter()
        # 第一击只关闭输入法弹窗；强制间隔两秒后第二击才真正发送。
        # 当前业务状态与按钮宿主已由 #389/#390 明确，限时路径不能再为
        # 每一击重复取帧、OCR「发送」并保存动作前截图。坐标仍从正式
        # #390[发送] 标注解析，只跳过这两类昂贵的重复证据。
        context.click_shape_center_fast(390, "发送")
        first_click_at = time.perf_counter()
        yield from context.wait_action_settle(2.0)
        context.click_shape_center_fast(390, "发送")
        second_click_at = time.perf_counter()
        self._log(
            "detail",
            (
                "日常_灵泉：答题关键路径耗时 "
                f"输入框={input_ready_at - started_at:.2f}s，"
                f"文本输入={text_ready_at - input_ready_at:.2f}s，"
                f"首击={first_click_at - text_ready_at:.2f}s，"
                f"双击完成={second_click_at - started_at:.2f}s"
            ),
        )
        return {
            "answered": True,
            "question": question_text,
            "matched_question": matched.question,
            "answer": matched.answer,
            "score": score,
        }

    def _run_lingquan_question_loop(
        self,
        context: Any,
        *,
        cutoff: datetime,
        transition_timeout: float,
        score_threshold: float,
        poll_seconds: float,
    ):
        answers = 0
        previous_matched_question = ""
        while _now() < cutoff:
            from backend.core.fanxiu.instrumentation import (
                fanxiu_instrumentation_service,
            )

            runtime_question = (
                fanxiu_instrumentation_service.lingquan_question_snapshot(
                    max_age_seconds=2.0,
                )
            )
            use_runtime_question = bool(
                runtime_question.get("available")
                and runtime_question.get("fresh")
                and runtime_question.get("phase") == "question"
                and str(runtime_question.get("question") or "").strip()
            )
            frame: str | None = None
            if use_runtime_question:
                question_text = str(runtime_question["question"]).strip()
                countdown = int(runtime_question.get("remaining_seconds") or 0)
                countdown_text = f"Runtime：{countdown}秒"
                self._log(
                    "info",
                    "日常_灵泉：动态插桩读取到"
                    f"第{runtime_question.get('question_index') or '?'}题，"
                    f"剩余 {countdown} 秒",
                )
            else:
                frame = context.cur_frame(update=True)
                question_text = str(
                    context.ocr_text_in_shapes(
                        389,
                        ("题目",),
                        frame_data_url=frame,
                    )
                    or ""
                ).strip()
                countdown = 0
                countdown_text = ""
            if not question_text:
                self._log("debug", "日常_灵泉：等待 #389 出现题目文本")
                # 正常答题过程始终停留在 #389。先读当前题面，只有题面与
                # Runtime 快照都缺失时才付出整场景识别/恢复成本；此前每题
                # 开头无条件识别 #389，会在 OCR 退化时额外消耗 7-27 秒。
                yield from self._ensure_lingquan_question_scene(
                    context,
                    cutoff=cutoff,
                    transition_timeout=transition_timeout,
                )
                yield from self._wait_lingquan_until(
                    context, min(cutoff, _now() + timedelta(seconds=poll_seconds)), poll_seconds=poll_seconds,
                )
                continue
            if not use_runtime_question:
                numbers, countdown_text = context.ocr_numbers_in_shapes(
                    389,
                    ("倒计时",),
                    frame_data_url=frame,
                )
                countdown = numbers[0] if numbers else 0
            # 题目文本决定是否作答；倒计时只用于控制答完后的刷新等待，
            # OCR 失败时退化成短轮询，不能因此跳过整轮答题。
            detected_at = _now()
            refresh_deadline = detected_at + timedelta(seconds=countdown if countdown > 0 else poll_seconds)
            self._log(
                "info",
                f"日常_灵泉：识别到题目，倒计时 {countdown_text!r}，刷新截止 {refresh_deadline:%H:%M:%S}",
            )
            result = yield from self._answer_lingquan_question(
                context,
                frame_data_url=frame,
                transition_timeout=transition_timeout,
                score_threshold=score_threshold,
                question_text=question_text,
                previous_matched_question=previous_matched_question,
                cutoff=cutoff,
            )
            answers += int(bool(result.get("answered")))
            if result.get("answered"):
                previous_matched_question = str(result.get("matched_question") or "")
            yield from self._wait_lingquan_until(context, min(refresh_deadline, cutoff), poll_seconds=poll_seconds)
        return answers

    def _exit_lingquan_to_world(self, context: Any, *, timeout: float, allow_absent: bool = False):
        """Consume every nested leave layer until the real world scene is reached.

        ``allow_absent`` is for post-window reruns: when no Lingquan layer (nor
        #34) is observed, the character is not inside the activity and there is
        nothing to leave.
        """
        deadline = time.monotonic() + max(1.0, float(timeout))
        _wait_scene_match = yield from context.wait_scene(LINGQUAN_EXIT_SCENES, wait=5.0, required=False)
        scene_id = _wait_scene_match.scene_id if _wait_scene_match is not None else None
        if scene_id is None and allow_absent:
            _wait_scene_match = yield from context.wait_scene(
                LINGQUAN_EXIT_SCENES, wait=LINGQUAN_LEAVE_REDISCOVER_WAIT_SECONDS, required=False,
            )
            scene_id = _wait_scene_match.scene_id if _wait_scene_match is not None else None
            if scene_id is None:
                self._log("info", "日常_灵泉：补跑时未处于灵泉活动场景，无需离场")
                return None

        # 灵泉结束后可能叠着多层内部场景：活动专用 #388、通用离开层
        # #186、世界侧内部区域 #85，以及每次离开产生的确认弹窗。确认弹窗
        # 由 wait_scene Layer 0 根据刚执行的「离开」动作处理；业务树只观察
        # 可操作场景和最终 #34。
        for _step in range(8):
            # wait_scene / wait_click_then_scene 已经用真实帧确认落到 #34 时，
            # 即使动作恰好耗尽总预算也应以业务成功为准。否则下一轮先算
            # remaining 会把“截止瞬间已回世界”误写成离场超时。
            if scene_id == 34:
                self._log("success", "日常_灵泉：已离场并回到 #34 世界")
                return 34
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("日常_灵泉：多层离场超时，尚未回到 #34")
            if scene_id is None:
                waited = yield from context.wait_scene(
                    LINGQUAN_EXIT_SCENES,
                    wait=min(LINGQUAN_LEAVE_REDISCOVER_WAIT_SECONDS, max(1.0, remaining)),
                    label="日常_灵泉：重新识别多层离场上下文",
                )
                scene_id = self._view_id(waited)
                continue
            if scene_id == LINGQUAN_DEW_DIALOGUE:
                landed = yield from context.wait_click_then_scene(
                    scene_id, "品尝灵露", LINGQUAN_DEW_CONFIRM, timeout=remaining,
                )
                scene_id = self._view_id(landed)
                continue
            if scene_id == LINGQUAN_DEW_CONFIRM:
                landed = yield from context.wait_click_then_scene(
                    scene_id, "品尝", [388, 85, 34], timeout=remaining,
                )
                scene_id = self._view_id(landed)
                continue
            if scene_id in {389, 388, 186, 85}:
                shape = "返回" if scene_id == 389 else "离开"
                self._log("action", f"日常_灵泉：点击 #{scene_id}「{shape}」")
                context.click_shape(scene_id, shape)
                yield from context.wait_action_settle(2.0)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("日常_灵泉：点击离开后等待落点超时")
                landed = yield from context.wait_scene(
                    LINGQUAN_EXIT_SCENES,
                    wait=min(LINGQUAN_LEAVE_REDISCOVER_WAIT_SECONDS, max(1.0, remaining)),
                    label="日常_灵泉：点击离开后重新识别落点",
                )
                scene_id = self._view_id(landed)
                continue
            raise RuntimeError(f"日常_灵泉：多层离场落点异常：#{scene_id or 'unknown'}")

        raise RuntimeError(f"日常_灵泉：多层离场动作次数耗尽，当前 #{scene_id or 'unknown'}")

    def _execute_daily_lingquan_task(
        self,
        ctx: dict[str, Any],
        stop_event: Any,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = dict(payload or {})
        now = _now()
        next_time = _next_trigger(now).strftime("%Y-%m-%d %H:%M:%S")

        asset_tree_path = ctx.get("asset_tree_path")
        if not isinstance(asset_tree_path, Path):
            raise RuntimeError("缺少日常_灵泉资产树路径，无法执行作业")
        context = self._behavior_tree_context(ctx, asset_tree_path, stop_event=stop_event)
        transition_timeout = float(payload.get("transition_timeout_seconds") or 20.0)
        poll_seconds = max(0.2, float(payload.get("poll_seconds") or 1.0))
        score_threshold = float(payload.get("match_score_threshold") or 90.0)
        question_start = _deadline(now, LINGQUAN_QUESTION_START_TIME)
        cutoff = _deadline(now, LINGQUAN_QUESTION_CUTOFF)
        exit_time = _deadline(now, LINGQUAN_EXIT_TIME)

        answers = 0
        exiting = False
        # 只有离场真实确认 #34 才回报世界场景，供调度据此解除派发阻断。
        final_scene: int | None = None
        # 窗口后补跑只负责离场；窗口内入场超时则不能假装已经进入过。
        rerun_after_cutoff = now >= cutoff
        try:
            from sqlmodel import Session

            from backend.core.fanxiu.choice_knowledge.catalog import (
                load_choice_knowledge_catalog,
            )
            from backend.db import engine

            with Session(engine) as session:
                load_choice_knowledge_catalog(session)
            # 第一次 LuaJIT 管理器定位可能较慢，提前在后台预热；查询本身
            # 不阻塞行为树，预热未完成时答题循环仍使用原有 OCR。
            from backend.core.fanxiu.instrumentation import (
                fanxiu_instrumentation_service,
            )

            fanxiu_instrumentation_service.lingquan_question_snapshot(
                max_age_seconds=2.0,
            )
            # 20:30 入场后，问答页可能要到 20:33 才出现稳定的 #389
            # 身份。窗口内的视觉等待超时只代表需要重新识别/恢复，不能
            # 抛给通用工程失败收尾，否则收尾会点击 #389[返回] 离开答题页。
            while _now() < cutoff:
                try:
                    yield from self._enter_lingquan(
                        context,
                        transition_timeout=transition_timeout,
                        deadline=cutoff,
                    )
                    yield from self._wait_lingquan_until(context, question_start, poll_seconds=poll_seconds)
                    answers += yield from self._run_lingquan_question_loop(
                        context,
                        cutoff=cutoff,
                        transition_timeout=transition_timeout,
                        score_threshold=score_threshold,
                        poll_seconds=poll_seconds,
                    )
                    break
                except (TimeoutError, _LingquanWindowExpired) as exc:
                    if _now() >= cutoff:
                        break
                    self._log(
                        "warning",
                        f"日常_灵泉：答题窗口内等待超时，保留活动现场并自动恢复 #389：{exc}",
                    )
                    yield from context.wait_action_settle(min(1.0, (cutoff - _now()).total_seconds()))
            if not rerun_after_cutoff and _now() < exit_time:
                try:
                    timeout = self._lingquan_timeout(exit_time, transition_timeout)
                    page = yield from context.wait_scene([389], wait=timeout, required=False)
                    if page is not None and page.scene_id == 389:
                        context.click_shape(389, "返回", frame_data_url=page.frame_data_url)
                        yield from context.wait_action_settle(2.0)
                except (TimeoutError, _LingquanWindowExpired) as exc:
                    # #389 仍可由多层离场按「返回」消费；这里失败不能直接
                    # 吞掉离场，也不必升级为作业错误。
                    self._log("warning", f"日常_灵泉：答题页返回未确认，交给多层离场处理：{exc}")
            yield from self._wait_lingquan_until(context, exit_time, poll_seconds=poll_seconds)
            exiting = True
            final_scene = yield from self._exit_lingquan_to_world(
                context,
                timeout=float(payload.get("exit_timeout_seconds") or LINGQUAN_EXIT_TIMEOUT_SECONDS),
                allow_absent=rerun_after_cutoff,
            )
        except _LingquanWindowExpired:
            pass
        except TimeoutError:
            # 20:41 后已没有答题价值；即使尚未到 20:43，也必须按本日
            # 完成收束，不能让 Scheduler 把入口/返回超时当失败反复重跑。
            # 进入离场阶段后则只有真实到达 #34 才能成功；多层离场超时
            # 不能再被窗口收束逻辑吞掉。
            if exiting or _now() < cutoff:
                raise

        # 20:43 开始通过当前场景已标注的「离开」动作返回世界。答题窗口
        # 结束后不再重试入口或题目，但离场仍必须完成，不能把活动场景
        # 留给 #424 通用左下角返回兜底。
        # 灵泉是窗口作业：窗口内能回答多少题就回答多少题。
        # 到达硬截止并正常推进到次日触发即为成功，答题数量只作统计，
        # 不能把 0 题改写成失败并让已结束的窗口继续重试。
        # Input completion is not a server correctness receipt, especially
        # after a timeout/retry. Observe the whole day's window independently
        # of this attempt's submission counter.
        from backend.core.fanxiu.instrumentation.lingquan import read_lingquan_personal_reward_receipts
        reward_receipts = None
        receipt_error = ''
        try:
            reward_receipts = read_lingquan_personal_reward_receipts(
                since_epoch_ms=int(_deadline(now, LINGQUAN_TRIGGER_TIME).timestamp() * 1000))
        except Exception as exc:
            receipt_error = f'{type(exc).__name__}: {exc}'
            self._log('warning', f'日常_灵泉：个人奖励回执未完整读取：{receipt_error}')
        receipt_text = (f"；本日观察答对回执 {reward_receipts['counts']['correct']} 条、"
                        f"答错回执 {reward_receipts['counts']['wrong']} 条"
                        if reward_receipts is not None else '；个人奖励回执未核验')
        message = f'日常_灵泉：本日窗口结束，本attempt提交答案 {answers} 次{receipt_text}，已离场'
        self._log("success", message)
        context.set_next_time(next_time)
        return {
            "result": "success",
            "message": message,
            "current_scene": final_scene,
            "answers": answers,
            "submitted_answers_this_attempt": answers,
            "personal_reward_receipts": reward_receipts,
            "personal_reward_receipt_error": receipt_error,
        }
