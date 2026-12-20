from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.core.fanxiu.data_annotation.effective_time import job_now
from backend.core.fanxiu.data_annotation.tasks.resource_daily_contract import RESOURCE_DAILY_LABEL
from backend.core.fanxiu.data_annotation.jobs import (
    get_fanxiu_data_annotation_task_cell_definition,
    list_fanxiu_data_annotation_task_cell_definitions,
    normalize_data_annotation_go_scene_payload,
    register_fanxiu_data_annotation_task_cell,
)


# Registration is authoritative; this cache is filled only after a complete pass.
_DEFAULT_BEHAVIOR_TREE_JOB_TYPES: tuple[str, ...] = ()


def _run_manual_standard_job(
    runner: Any,
    task_id: str,
    operation: Any,
    *,
    schedule: bool = True,
):
    """Keep a manually triggered Job dormant after every normal return.

    ``schedule=False`` is used by components internalized into the canonical
    theme-collection Job.  Those components must never write a retired
    first-level id, including during a manual/AI debug run.
    """

    result = operation()
    if hasattr(result, "send"):
        result = yield from result
    if schedule:
        runner._persist_scheduler_task_next_time(task_id, None)
    return result


def register_fanxiu_default_jobs(*, force: bool = False) -> None:
    """Register defaults; AI may explicitly refresh handlers in an idle Kernel.

    ``force`` replaces definitions, not Kernel state or an active generator.
    The caller must own the idle execution slot before hot-loading definitions.
    """
    global _DEFAULT_BEHAVIOR_TREE_JOB_TYPES
    if not force and _DEFAULT_BEHAVIOR_TREE_JOB_TYPES and all(get_fanxiu_data_annotation_task_cell_definition(task_type) is not None for task_type in _DEFAULT_BEHAVIOR_TREE_JOB_TYPES):
        return

    def _compact_detect_scene_trace(trace: list[dict[str, Any]], *, max_candidates: int = 12) -> list[dict[str, Any]]:
        compact: list[dict[str, Any]] = []
        for event in trace:
            item = dict(event)
            candidates = item.get("candidates")
            if isinstance(candidates, list) and len(candidates) > max_candidates:
                selected_ids = {int(scene_id) for scene_id in item.get("selected_ids") or []}
                selected = [
                    candidate
                    for candidate in candidates
                    if isinstance(candidate, dict) and int(candidate.get("scene_id") or -1) in selected_ids
                ]
                top = sorted(
                    [candidate for candidate in candidates if isinstance(candidate, dict)],
                    key=lambda candidate: float(candidate.get("score") or 0),
                    reverse=True,
                )[:max_candidates]
                merged: list[dict[str, Any]] = []
                seen: set[int] = set()
                for candidate in [*selected, *top]:
                    scene_id = int(candidate.get("scene_id") or -1)
                    if scene_id in seen:
                        continue
                    seen.add(scene_id)
                    merged.append(candidate)
                item["candidate_count"] = len(candidates)
                item["candidates"] = merged
                item["candidates_note"] = f"compact_top_{max_candidates}_plus_selected"
            compact.append(item)
        return compact

    @register_fanxiu_data_annotation_task_cell("detect_scene", "单步识别", scheduler_supported=False)
    def _run_data_annotation_detect_scene_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> str:
        del stop_event
        raw_preferred = payload.get("preferred_scene_ids") or payload.get("candidates") or payload.get("scene_ids")
        preferred_scene_ids: list[int] | None = None
        if isinstance(raw_preferred, list):
            preferred_scene_ids = [int(item) for item in raw_preferred if str(item).strip()]
        elif isinstance(raw_preferred, str) and raw_preferred.strip():
            preferred_scene_ids = [int(part.strip().lstrip("#")) for part in raw_preferred.split(",") if part.strip()]
        trace_enabled = bool(payload.get("trace") or payload.get("debug") or payload.get("explain"))
        trace: list[dict[str, Any]] | None = [] if trace_enabled else None
        frame = runner._screencap(ctx)
        scene_id, score = runner._identify_scene_number(ctx, frame, preferred_scene_ids, trace=trace)
        if scene_id is not None or preferred_scene_ids is None:
            runner._commit_scene_observation(ctx, frame, scene_id, score)
        with runner._lock:
            runner._status.update({
                "phase": "detect_scene_debug" if trace_enabled else "manual_tick",
                "current_scene": scene_id,
                "message": f"单步识别：{('#' + str(scene_id)) if scene_id is not None else 'unknown'} {score:.0f}%",
                "updated_at": time.time(),
            })
            runner._log_locked("detail", runner._status["message"])
            if trace is not None:
                logged_trace = trace if bool(payload.get("full_trace")) else _compact_detect_scene_trace(
                    trace,
                    max_candidates=max(3, min(50, int(payload.get("max_trace_candidates") or 12))),
                )
                max_chars = max(1000, min(30000, int(payload.get("max_trace_chars") or 12000)))
                runner._log_locked("detail", f"detect_scene trace: {json.dumps(logged_trace, ensure_ascii=False, default=str)[:max_chars]}")
        return "success"

    @register_fanxiu_data_annotation_task_cell("manual_tick", "单步识别", scheduler_supported=False)
    def _run_data_annotation_manual_tick_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> str:
        return _run_data_annotation_detect_scene_task_cell(runner, ctx, payload, stop_event)

    @register_fanxiu_data_annotation_task_cell(
        "probe_scene_jump", "场景跳转落点探测", scheduler_supported=False,
    )
    def _run_data_annotation_probe_scene_jump_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ):
        """Click one named Shape once and report independently observed landings.

        This is an annotation research action, not a navigation shortcut: it
        never writes a jump target or retries a click. Two matching fresh
        observations are required before the landing can be used as a fact.
        """
        source_id = int(payload.get("source_scene_id") or 0)
        shape_title = str(payload.get("shape_title") or "").strip()
        if source_id <= 0 or not shape_title:
            raise ValueError("落点探测需要 source_scene_id 和 shape_title")
        asset_tree_path = ctx.get("asset_tree_path")
        if not isinstance(asset_tree_path, Path):
            raise RuntimeError("落点探测缺少资产树路径")
        context = runner._behavior_tree_context(
            ctx, asset_tree_path, stop_event=stop_event,
        )
        source = yield from context.wait_scene(
            [source_id], wait=8.0, label="落点探测：点击前确认来源",
        )
        if source.scene_id != source_id:
            raise RuntimeError(f"落点探测来源已变为 #{source.scene_id}")
        context.click_shape(
            source_id, shape_title, frame_data_url=source.frame_data_url,
        )
        observations: list[dict[str, Any]] = []
        for index in range(4):
            yield from context.wait_action_settle(1.0)
            match = yield from context.wait_scene(
                wait=2.0, required=False,
                label=f"落点探测：第 {index + 1} 帧全局识别",
            )
            observations.append({
                "scene_id": match.scene_id if match is not None else None,
                "score": round(float(match.score or 0.0), 2) if match is not None else 0.0,
            })
            if (
                len(observations) >= 2
                and observations[-1]["scene_id"] is not None
                and observations[-1]["scene_id"] == observations[-2]["scene_id"]
                and observations[-1]["scene_id"] != source_id
            ):
                break
        confirmed_id = (
            observations[-1]["scene_id"]
            if len(observations) >= 2
            and observations[-1]["scene_id"] is not None
            and observations[-1]["scene_id"] == observations[-2]["scene_id"]
            else None
        )
        return {
            "result": "success",
            "message": (
                f"落点探测：#{source_id}「{shape_title}」两帧确认 #{confirmed_id}"
                if confirmed_id is not None else
                f"落点探测：#{source_id}「{shape_title}」落点尚未确认"
            ),
            "source_scene_id": source_id,
            "shape_title": shape_title,
            "landing_scene_id": confirmed_id,
            "observations": observations,
        }

    @register_fanxiu_data_annotation_task_cell(
        "maintenance_recovery",
        "系统_维护恢复",
        scheduler_supported=True,
    )
    def _run_data_annotation_maintenance_recovery_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return runner._execute_maintenance_recovery_task(ctx, stop_event, payload)

    @register_fanxiu_data_annotation_task_cell(
        "login_game",
        "登录",
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="login-game",
        standard_job_description="手动",
        standard_job_payload={"unbounded_execution": True},
    )
    def _run_data_annotation_login_game_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        result = yield from _run_manual_standard_job(
            runner,
            "login-game",
            lambda: runner._execute_login_game_task(ctx, stop_event, payload),
        )
        terminal_message = str(
            getattr(runner, "_login_game_terminal_message", "") or ""
        ).strip()
        if result == "success" and terminal_message:
            return {"result": "success", "message": terminal_message}
        return result

    @register_fanxiu_data_annotation_task_cell("weekly_gift_code", "每周_礼包码", scheduler_supported=True)
    def _run_data_annotation_weekly_gift_code_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> dict[str, Any]:
        # The weekly task owns its post-redemption departure because it must
        # persist the next trigger before treating departure as best effort.
        return (yield from runner._execute_weekly_gift_code_task(ctx, stop_event, payload))

    @register_fanxiu_data_annotation_task_cell(
        "tianjige_forum_quiz",
        "天机阁_有奖竞答",
        scheduler_supported=True,
    )
    def _run_data_annotation_tianjige_forum_quiz_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> dict[str, Any]:
        from backend.core.fanxiu.data_annotation.tasks.tianjige_forum_quiz import (
            execute_tianjige_forum_quiz_task,
        )

        return execute_tianjige_forum_quiz_task(runner, ctx, payload, stop_event)

    @register_fanxiu_data_annotation_task_cell(
        "go_scene",
        "到场景",
        scheduler_supported=True,
        normalize_payload=normalize_data_annotation_go_scene_payload,
    )
    def _run_data_annotation_go_scene_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        target_scene_id = int(payload.get("target_scene_id") or 49)
        with runner._lock:
            runner._set_status_locked("running", f"场景移动到 #{target_scene_id}", phase="go_scene")
        if target_scene_id == 49:
            runner._align_settings(ctx, stop_event)
            return "success"
        asset_tree_path = ctx.get("asset_tree_path")
        if not isinstance(asset_tree_path, Path):
            raise RuntimeError("缺少场景移动资产树路径，当前只支持直接对齐 #49")
        return runner._go_scene_task(
            ctx,
            asset_tree_path,
            target_scene_id,
            stop_event,
            layer0_wait_seconds=payload.get("layer0_wait_seconds"),
        )

    @register_fanxiu_data_annotation_task_cell(
        "hide_floating_window",
        "隐藏浮动窗",
        scheduler_supported=True,
    )
    def _run_data_annotation_hide_floating_window_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        # Login and explicit hiding share the same verified SDK postcondition.
        # A dispatched drag is not proof that the overlay disappeared.
        result = yield from runner._ensure_bubble_hidden(ctx, stop_event, payload)
        if runner._execute_hide_floating_window(ctx, stop_event):
            context = runner._behavior_tree_context(ctx, ctx.get("asset_tree_path"), stop_event=stop_event)
            for _ in range(2):
                yield from context.wait_action_settle(0.8)
                frame = context.cur_frame(update=True)
                if context.shape_matches(58, "图标", frame_data_url=frame) is not None:
                    raise RuntimeError("隐藏浮动窗：拖拽后图标仍可见")
            result = {"result": "success", "message": "隐藏浮动窗：气泡及通用浮窗均已验证隐藏"}
        runner._persist_scheduler_task_next_time(
            str(payload.get("__scheduler_task_id") or "hide-floating-window"), None,
        )
        return result

    @register_fanxiu_data_annotation_task_cell(
        "daily_mozu",
        "日常_魔祖",
        scheduler_supported=True,
        admission=lambda runner, payload: runner.daily_mozu_admission(payload),
    )
    def _run_data_annotation_daily_mozu_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return (yield from runner._execute_daily_task(
            ctx,
            stop_event,
            payload,
            task_type="daily_mozu",
            label="日常_魔祖",
            flow=runner.daily_mozu_finish_flow if payload.get("finish_only") is True else runner.daily_mozu_flow,
        ))

    @register_fanxiu_data_annotation_task_cell(
        "daily_zhenxie",
        "\u65e5\u5e38_\u9547\u90aa",
        scheduler_supported=True,
        admission=lambda runner, payload: runner.daily_zhenxie_admission(payload),
    )
    def _run_data_annotation_daily_zhenxie_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        result = yield from runner._execute_daily_task(
            ctx,
            stop_event,
            payload,
            task_type="daily_zhenxie",
            label="\u65e5\u5e38_\u9547\u90aa",
            flow=runner.daily_zhenxie_flow,
        )
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell("daily_activity", "日常_活跃度", scheduler_supported=True)
    def _run_data_annotation_daily_activity_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from runner._execute_daily_activity_task(ctx, stop_event, payload)
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "activity_daily_list_sync",
        "活动_每日清单同步",
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="activity-daily-list-sync",
        standard_job_description="每日",
    )
    def _run_data_annotation_daily_activity_list_sync_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return (
            yield from runner._execute_daily_activity_list_sync_task(
                ctx,
                stop_event,
                payload,
            )
        )

    @register_fanxiu_data_annotation_task_cell("weekly_activity", "周常_活跃度", scheduler_supported=True)
    def _run_data_annotation_weekly_activity_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from runner._execute_weekly_activity_task(ctx, stop_event, payload)
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell("daily_redpacket", "日常_红包", scheduler_supported=True)
    def _run_data_annotation_daily_redpacket_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        transition_timeout = max(3.0, float(payload.get("transition_timeout_seconds") or 15.0))
        yield from runner._prepare_daily_redpacket_world(
            context,
            transition_timeout=transition_timeout,
        )
        # Every red-packet terminal owns and verifies its own return-to-world
        # transaction.  A second generic goto here can race with the world's
        # auto-battle cinematic and turn a confirmed rewarded UID into a false
        # Scheduler error after the business result was already persisted.
        return (yield from runner._execute_daily_redpacket_task(ctx, stop_event, payload))

    @register_fanxiu_data_annotation_task_cell("daily_signup", "日常_报名", scheduler_supported=True)
    def _run_data_annotation_daily_signup_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from runner._execute_daily_task(
            ctx,
            stop_event,
            payload,
            task_type="daily_signup",
            label="日常_报名",
            flow=runner.日常报名流程,
        )
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "moyu_signup",
        "魔狱_报名",
        scheduler_supported=True,
        admission=lambda runner, payload: runner.moyu_signup_admission(payload),
    )
    def _run_data_annotation_moyu_signup_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        result = yield from runner._execute_daily_task(
            ctx,
            stop_event,
            payload,
            task_type="moyu_signup",
            label="魔狱_报名",
            flow=runner.moyu_signup_flow,
        )
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "moyu_challenge",
        "魔狱_挑战",
        scheduler_supported=True,
        admission=lambda runner, payload: runner.moyu_challenge_admission(payload),
    )
    def _run_data_annotation_moyu_challenge_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return (yield from runner._execute_daily_task(
            ctx,
            stop_event,
            payload,
            task_type="moyu_challenge",
            label="魔狱_挑战",
            flow=runner.moyu_challenge_flow,
        ))

    @register_fanxiu_data_annotation_task_cell("daily_boss", "日常_首领", scheduler_supported=True)
    def _run_data_annotation_daily_boss_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        # Every business branch already owns its entry normalization and
        # `_return_daily_boss_to_world` cleanup.  A wrapper-level second goto
        # can replay the unknown-scene fallback during the long exit animation
        # and overwrite a completed boss result with run_status=error.
        return (yield from runner._execute_daily_boss_task(ctx, stop_event, payload))

    @register_fanxiu_data_annotation_task_cell("daily_experience", "日常_经验", scheduler_supported=True)
    def _run_data_annotation_daily_experience_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        # The Job owns its business completion point and best-effort departure.
        # A wrapper-level second goto can turn an already-complete run into an
        # error during a long exit animation and must not replay cleanup.
        result = yield from runner._execute_daily_experience_task(ctx, stop_event, payload)
        if not isinstance(result, dict) or result.get("result") != "success":
            return result
        # Experience income arrives after the 00:00 resource run; its daily
        # receipt must not defer affordable sixth-hole steps to tomorrow. The
        # step is budget-gated and intent-keyed, so re-entry spends nothing.
        from .tasks.realm_breakthrough import prepare_sixth_xianqiao_daily

        preparation = yield from prepare_sixth_xianqiao_daily(context)
        steps = len(preparation.get("transactions") or [])
        gap = preparation.get("full_open_gap")
        suffix = f"；通窍准备：本次推进 {steps} 级" + (f"，完整开窍尚差修为 {gap}" if gap is not None else "")
        admission = preparation.get("realm_breakthrough") or {}
        if admission:
            suffix += f"；突破准入：{admission.get('state')}" + (
                f"（{'；'.join(admission['blockers'])}）" if admission.get("blockers") else "")
        return {**result, "realm_preparation": preparation,
                "message": f"{result.get('message') or ''}{suffix}"}

    @register_fanxiu_data_annotation_task_cell("daily_jianling", "日常_剑灵", scheduler_supported=False)
    def _run_data_annotation_daily_jianling_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return runner._execute_daily_jianling_task(ctx, stop_event, payload)

    @register_fanxiu_data_annotation_task_cell(
        "jianling_cuiling",
        "剑灵_淬灵",
        scheduler_supported=True,
        # This manual transaction starts from the #349 page the user has
        # already opened and finishes in place when the level reaches 1000.
    )
    def _run_data_annotation_jianling_cuiling_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return _run_manual_standard_job(
            runner,
            "jianling-cuiling",
            lambda: runner._execute_jianling_cuiling_task(ctx, stop_event, payload),
        )

    @register_fanxiu_data_annotation_task_cell(
        "lingzhuang_strengthening",
        "灵装化道_强化",
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="lingzhuang-strengthening",
        standard_job_description="手动",
        standard_job_payload={
            "target_tier": 14,
            "max_clicks": 200,
            "max_execution_seconds": 7200,
        },
    )
    def _run_data_annotation_lingzhuang_strengthening_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.lingzhuang_strengthening import (
            STANDARD_JOB_ID,
            execute_lingzhuang_strengthening_task,
        )

        context = runner._behavior_tree_context(ctx, ctx.get("asset_tree_path"), stop_event=stop_event)
        current_fact_scene_ids = (445, 446)
        _wait_scene_match = yield from context.wait_scene(current_fact_scene_ids, wait=5.0, required=False)
        (current_scene_id, _score, _frame) = (
            (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
            if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
        )
        if current_scene_id not in current_fact_scene_ids:
            yield from context.go_scene(34)
        result = yield from _run_manual_standard_job(
            runner,
            STANDARD_JOB_ID,
            lambda: execute_lingzhuang_strengthening_task(
                runner,
                ctx,
                payload,
                stop_event,
            ),
        )
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "beast_spirit_update",
        "兽魂更新",
        scheduler_supported=False,
    )
    def _run_data_annotation_beast_spirit_update_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.beast_spirit_update import (
            STANDARD_JOB_ID,
            execute_beast_spirit_update_task,
            next_beast_spirit_update_at,
        )

        context = runner._behavior_tree_context(
            ctx,
            ctx.get("asset_tree_path"),
            stop_event=stop_event,
        )
        result = yield from execute_beast_spirit_update_task(
            runner,
            ctx,
            payload,
            stop_event,
        )
        yield from context.go_scene(34)
        if result.get("ok") is not True or result.get("outcome") != "complete":
            raise RuntimeError(f"兽魂更新未达到业务完成终态：{result.get('outcome')}")
        if payload.get("schedule") is not False:
            runner._persist_scheduler_task_next_time(
                STANDARD_JOB_ID,
                next_beast_spirit_update_at().strftime("%Y-%m-%d %H:%M:%S"),
            )
        return {"result": "success", **result}

    @register_fanxiu_data_annotation_task_cell(
        "sect_prayer_inspection",
        "宗门祈福只读检查",
        scheduler_supported=False,
    )
    def _run_data_annotation_sect_prayer_inspection_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        """手动只读检查：核对下一次祈福成本后回世界，不祈福、不写日程。"""
        from backend.core.fanxiu.data_annotation.popup_guard import (
            FanxiuEmulatorRestartRequired,
        )
        from backend.core.fanxiu.data_annotation.tasks.sect_prayer import inspect_sect_prayer

        context = runner._behavior_tree_context(
            ctx,
            ctx.get("asset_tree_path"),
            stop_event=stop_event,
        )
        try:
            result = yield from inspect_sect_prayer(context)
        except (InterruptedError, GeneratorExit, FanxiuEmulatorRestartRequired):
            raise
        except Exception as primary_error:
            # 检查失败仍须按公共导航回世界；收尾结果附在原错误上，原错误照常抛出。
            try:
                yield from context.go_scene(34)
                yield from context.wait_scene_exact([34], timeout=20)
                primary_error.add_note("宗门祈福检查失败后已返回 #34")
            except (InterruptedError, GeneratorExit, FanxiuEmulatorRestartRequired):
                raise
            except Exception as cleanup_error:
                primary_error.add_note(
                    "宗门祈福检查失败后的返回世界收尾失败："
                    f"{type(cleanup_error).__name__}: {cleanup_error}"
                )
            raise
        return {"result": "success", **result}

    @register_fanxiu_data_annotation_task_cell(
        "storage_bag_inspection", "储物袋_库存与规则预检", scheduler_supported=False,
    )
    def _run_storage_bag_inspection_task_cell(runner, ctx, payload, stop_event):
        """Observe live inventory and the production plan without new consumption.

        Reuses the production preflight, including pending-receipt reconciliation,
        unknown discovery and rule projection. This component never advances the
        daily Job calendar or claims that its planned actions were performed.
        """
        from backend.core.fanxiu.data_annotation.tasks.storage_bag_auto_claim_execution import (
            preflight_storage_bag_auto_claim_task,
        )
        result = yield from preflight_storage_bag_auto_claim_task(runner, ctx, payload, stop_event)
        return {**result, "outcome": "inspection_complete", "consumption_performed": False,
                "business_complete": False, "daily_schedule_changed": False}

    @register_fanxiu_data_annotation_task_cell(
        "storage_bag_operation",
        "储物袋_操作",
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="storage-bag-operation",
        standard_job_description="每日",
        standard_job_payload={"max_rounds": 3},
    )
    def _run_data_annotation_storage_bag_operation_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.storage_bag_operation import (
            STANDARD_JOB_ID,
            execute_storage_bag_operation_task,
            storage_bag_operation_follow_up,
            storage_bag_research_result_verified,
        )

        result = yield from execute_storage_bag_operation_task(
            runner,
            ctx,
            payload,
            stop_event,
        )
        # An explicit atomic acceptance is not the whole selected daily queue.
        if storage_bag_research_result_verified(payload, result):
            return result
        if not isinstance(result, dict):
            raise RuntimeError(f"储物袋使用仍有未完成项，不能推进下次时间：{result}")
        # A proven closed daily run advances to tomorrow; newly generated
        # actionable stock advances to a one-minute follow-up. An unprovable
        # scope (unsupported/deferred completion-required items, or partial
        # without remaining stock) leaves the Job failed for diagnosis and
        # never silently advances the calendar.
        try:
            follow_up = storage_bag_operation_follow_up(result, now=job_now())
        except ValueError as exc:
            raise RuntimeError(f"储物袋使用仍有未完成项，不能推进下次时间：{exc}") from exc
        # NPC gifts run on their own Monday schedule. Daily bag completion
        # reports the route without waking it or claiming its stock was used.
        runner._persist_scheduler_task_next_time(
            STANDARD_JOB_ID,
            follow_up['next_time'],
        )
        return {**result, 'follow_up': follow_up}

    @register_fanxiu_data_annotation_task_cell(
        "resource_auto_use",
        RESOURCE_DAILY_LABEL,
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="resource-auto-use",
        standard_job_description="每日",
        standard_job_payload={"max_rounds": 3, "max_execution_seconds": 10800},
    )
    def _run_data_annotation_resource_auto_use_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.resource_daily import execute_resource_daily_task
        return (yield from execute_resource_daily_task(runner, ctx, payload, stop_event))

    @register_fanxiu_data_annotation_task_cell("danling_upgrade", "丹灵升级", scheduler_supported=False)
    def _run_danling_upgrade_component(runner, ctx, payload, stop_event):
        from backend.core.fanxiu.data_annotation.tasks.danling_upgrade import upgrade_danling
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        return (yield from upgrade_danling(context))

    @register_fanxiu_data_annotation_task_cell("xianfu_science", "仙府_玄机阁升级", scheduler_supported=False)
    def _run_xianfu_science_component(runner, ctx, payload, stop_event):
        from backend.core.fanxiu.data_annotation.tasks.xianfu_science import execute_xianfu_science_task
        return (yield from execute_xianfu_science_task(runner, ctx, payload, stop_event))

    @register_fanxiu_data_annotation_task_cell(
        "xianyuan_auto_gift",
        "仙缘_自动送礼",
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="xianyuan-auto-gift",
        standard_job_description="每周一零点",
    )
    def _run_data_annotation_xianyuan_auto_gift_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.xianyuan_auto_gift import (
            STANDARD_JOB_ID,
            execute_xianyuan_auto_gift_task,
            xianyuan_auto_gift_next_time,
        )
        from backend.core.fanxiu.data_annotation.kernel_scheduler_control import read_scheduler_tasks
        result = yield from execute_xianyuan_auto_gift_task(runner, ctx, payload, stop_event)
        # Only this attempt's own scheduled trigger identifies its gift week.
        attempt_id = payload.get('__scheduler_attempt_id')
        trigger = next((task.get('attempt_original_trigger') for task in read_scheduler_tasks()
                        if attempt_id and task.get('id') == STANDARD_JOB_ID
                        and task.get('attempt_id') == attempt_id), None)
        runner._persist_scheduler_task_next_time(STANDARD_JOB_ID,
            xianyuan_auto_gift_next_time(result, payload, trigger=trigger))
        return result

    @register_fanxiu_data_annotation_task_cell(
        "tianhe_task_rewards", "天河仙会_活跃任务奖励", scheduler_supported=False,
    )
    def _run_tianhe_task_rewards_task_cell(runner, ctx, payload, stop_event):
        from backend.core.fanxiu.data_annotation.tasks.tianhe_task_rewards import execute_tianhe_task_rewards
        return (yield from execute_tianhe_task_rewards(runner, ctx, payload, stop_event))

    @register_fanxiu_data_annotation_task_cell(
        "tianhe_cumulative_rewards", "天河仙会_累计奖励", scheduler_supported=False,
    )
    def _run_tianhe_cumulative_rewards_task_cell(runner, ctx, payload, stop_event):
        from backend.core.fanxiu.data_annotation.tasks.prize_wheel_claims import execute_tianhe_cumulative_claim_task
        return (yield from execute_tianhe_cumulative_claim_task(runner, ctx, payload, stop_event))

    @register_fanxiu_data_annotation_task_cell(
        "tianhe_prize_wheel", "天河仙会_首个大奖", scheduler_supported=False,
    )
    def _run_tianhe_prize_wheel_task_cell(runner, ctx, payload, stop_event):
        from backend.core.fanxiu.data_annotation.tasks.prize_wheel_draw import execute_tianhe_draw_task
        return (yield from execute_tianhe_draw_task(runner, ctx, payload, stop_event))

    @register_fanxiu_data_annotation_task_cell(
        "holy_wood_prayer",
        "圣木祈愿",
        scheduler_supported=False,
    )
    def _run_data_annotation_holy_wood_prayer_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.holy_wood_prayer import (
            HOLY_WOOD_TASK_ID,
            execute_holy_wood_prayer_task,
        )

        return (
            yield from _run_manual_standard_job(
                runner,
                HOLY_WOOD_TASK_ID,
                lambda: execute_holy_wood_prayer_task(
                    runner,
                    ctx,
                    payload,
                    stop_event,
                ),
                schedule=False,
            )
        )

    @register_fanxiu_data_annotation_task_cell(
        "xianyan_host_baihua",
        "仙宴_清理",
        scheduler_supported=False,
    )
    def _run_data_annotation_xianyan_host_baihua_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return (
            yield from _run_manual_standard_job(
                runner,
                "xianyan-host-baihua",
                lambda: runner._execute_xianyan_clean_task(
                    ctx, stop_event, {**payload, "schedule": False}
                ),
                schedule=False,
            )
        )

    @register_fanxiu_data_annotation_task_cell(
        "xianyan_participation",
        "仙宴_参与同档",
        scheduler_supported=False,
    )
    def _run_data_annotation_xianyan_participation_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return (
            yield from _run_manual_standard_job(
                runner,
                "xianyan-participation",
                lambda: runner._execute_xianyan_participation_task(
                    ctx, stop_event, {**payload, "schedule": False}
                ),
                schedule=False,
            )
        )

    @register_fanxiu_data_annotation_task_cell(
        "xianyan_rewards",
        "仙宴_获得奖励",
        scheduler_supported=False,
    )
    def _run_data_annotation_xianyan_rewards_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return runner._execute_xianyan_rewards_task(
            ctx, stop_event, {**payload, "schedule": False}
        )

    @register_fanxiu_data_annotation_task_cell(
        "theme_collection",
        "主题集",
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="theme-collection",
        standard_job_description="动态",
        standard_job_payload={"max_execution_seconds": 10800},
    )
    def _run_data_annotation_theme_collection_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.theme_collection import (
            execute_theme_collection_job,
        )

        return (
            yield from execute_theme_collection_job(
                runner,
                ctx,
                payload,
                stop_event,
            )
        )

    @register_fanxiu_data_annotation_task_cell(
        "daily_youli",
        "日常_游历",
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="legacy-daily-youli",
        standard_job_description="动态",
        standard_job_payload={"natural_energy_daily": True, "purchase_uses": 0,
                              "daily_time": "08:00", "retry_seconds": 600,
                              "max_execution_seconds": 600},
    )
    def _run_data_annotation_daily_youli_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        if payload.get("natural_energy_daily", True):
            from .tasks.youli import execute_youli_natural_daily_job
            return (yield from execute_youli_natural_daily_job(runner, context, payload, stop_event))
        yield from context.go_scene(34)
        result = yield from _run_manual_standard_job(
            runner,
            "legacy-daily-youli",
            lambda: runner._execute_daily_youli_task(ctx, stop_event, payload),
        )
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell("daily_lingta", "日常_灵塔", scheduler_supported=False)
    def _run_data_annotation_daily_lingta_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return runner._execute_daily_lingta_task(ctx, stop_event, payload)

    from backend.core.fanxiu.data_annotation.tasks.lingta_challenge import (
        lingta_challenge_admission,
    )

    @register_fanxiu_data_annotation_task_cell(
        "lingta_challenge",
        "灵塔_挑战",
        scheduler_supported=True,
        admission=lambda runner, payload: runner.apply_lingta_challenge_admission(payload),
        standard_job=True,
        standard_job_id="lingta-challenge",
        standard_job_description="每日",
        standard_job_payload={
            "max_execution_seconds": 5400,
            "monitor_timeout_seconds": 3600,
            "monitor_poll_seconds": 2,
            "max_scrolls": 30,
        },
    )
    def _run_data_annotation_lingta_challenge_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return runner._execute_lingta_challenge_task(ctx, stop_event, payload)

    @register_fanxiu_data_annotation_task_cell("daily_lingzu", "日常_灵祖", scheduler_supported=False)
    def _run_data_annotation_daily_lingzu_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return runner._execute_daily_lingzu_task(ctx, stop_event, payload)

    @register_fanxiu_data_annotation_task_cell(
        "daily_shuangxiu",
        "日常_双修",
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="legacy-daily-shuangxiu",
        standard_job_description="手动",
    )
    def _run_data_annotation_daily_shuangxiu_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from _run_manual_standard_job(
            runner,
            "legacy-daily-shuangxiu",
            lambda: runner._execute_daily_shuangxiu_task(ctx, stop_event, payload),
        )
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell("daily_yaowang", "日常_妖王来袭", scheduler_supported=False)
    def _run_data_annotation_daily_yaowang_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return runner._execute_daily_yaowang_task(ctx, stop_event, payload)

    @register_fanxiu_data_annotation_task_cell("daily_yaozu", "日常_妖族袭城", scheduler_supported=False)
    def _run_data_annotation_daily_yaozu_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return runner._execute_daily_yaozu_task(ctx, stop_event, payload)

    @register_fanxiu_data_annotation_task_cell(
        "daily_xianyuan",
        "日常_挑战仙缘",
        scheduler_supported=True,
    )
    def _run_data_annotation_daily_xianyuan_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        result = yield from runner._execute_daily_xianyuan_task(ctx, stop_event, payload)
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        # Battle exit can briefly hide the entire HUD while loading the world.
        # Keep the declared landing alive; a ready world still returns at once.
        yield from context.go_scene(34, wait=float(payload.get("battle_leave_timeout") or 90.0))
        runner._xianyuan_evidence('world_return', {'scene_id': 34, 'source': 'formal_go_scene_target_verified'})
        return result

    @register_fanxiu_data_annotation_task_cell(
        "daozu_challenge",
        "道祖_挑战",
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="daozu-challenge",
        standard_job_description="每日",
        standard_job_payload={"max_execution_seconds": 1800},
    )
    def _run_data_annotation_daozu_challenge_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return (yield from runner._execute_daozu_challenge_task(ctx, stop_event, payload))

    @register_fanxiu_data_annotation_task_cell(
        "daily_task_rewards",
        "日常_任务奖励",
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="daily-task-rewards",
        standard_job_description="首领完成后",
        standard_job_payload={"max_execution_seconds": 1800},
    )
    def _run_data_annotation_daily_task_rewards_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return (yield from runner._execute_daily_task_rewards_task(ctx, stop_event, payload))

    @register_fanxiu_data_annotation_task_cell("daily_baiye", "日常_拜谒", scheduler_supported=True)
    def _run_data_annotation_daily_baiye_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        # The business handler owns entry normalization and the complete
        # #266 -> #265 -> #264 -> #34 return stack.  Repeating go_scene here
        # can turn a confirmed拜谒 into an error while the world transition is
        # still visually unknown.
        result = yield from runner._execute_daily_baiye_task(ctx, stop_event, payload)
        if result == "success":
            return {
                "result": "success",
                "message": "日常_拜谒：今日拜谒已确认完成",
            }
        return {
            "result": "success",
            "message": "日常_拜谒：本轮未确认完成，已按业务规则安排复查",
        }

    @register_fanxiu_data_annotation_task_cell("daily_green_bottle_baiye", "日常_绿瓶拜谒", scheduler_supported=True)
    def _run_data_annotation_daily_green_bottle_baiye_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from runner._execute_daily_green_bottle_baiye_task(ctx, stop_event, payload)
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell("daily_yihuo", "日常_异火", scheduler_supported=True)
    def _run_data_annotation_daily_yihuo_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from runner._execute_daily_task(
            ctx,
            stop_event,
            payload,
            task_type="daily_yihuo",
            label="日常_异火",
            flow=runner.日常异火流程,
        )
        yield from context.go_scene(34)
        return result

    # 日常_助手的一键执行已经覆盖供奉；保留 Cell 实现用于调试，但不再作为
    # 独立 Scheduler Job 暴露或触发。
    @register_fanxiu_data_annotation_task_cell("daily_gongfeng", "日常_供奉", scheduler_supported=False)
    def _run_data_annotation_daily_gongfeng_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from runner._execute_daily_task(
            ctx,
            stop_event,
            payload,
            task_type="daily_gongfeng",
            label="日常_供奉",
            flow=runner.日常供奉流程,
        )
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell("daily_xianshi", "仙市_秘藏阁", scheduler_supported=False)
    def _run_data_annotation_daily_xianshi_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        # The business handler owns both its #34 entry normalization and its
        # best-effort completion cleanup.  A second wrapper-level goto can
        # replay the unknown-scene fallback while the game is still in the
        # long return animation, turning a completed claim into run_status=error.
        return (yield from runner._execute_daily_xianshi_task(ctx, stop_event, payload))

    @register_fanxiu_data_annotation_task_cell(
        "xianshi_weekly_resources",
        "仙市_每周资源",
        scheduler_supported=True,
        admission=lambda runner, payload: runner.xianshi_weekly_resources_admission(payload),
    )
    def _run_data_annotation_xianshi_weekly_resources_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from runner._execute_xianshi_weekly_resources_task(ctx, stop_event, payload)
        yield from context.go_scene(34)
        if result == "skipped":
            message = "仙市_每周资源：未确认业务终态，已保留本周期并写入短重试"
        else:
            message = "仙市_每周资源：已确认当前免费资源集合达到业务终态，并写入下一周期"
        return {"result": result, "message": message}

    @register_fanxiu_data_annotation_task_cell(
        "xianshi_zhenwuge",
        "仙市_真悟阁",
        scheduler_supported=False,
    )
    def _run_data_annotation_xianshi_zhenwuge_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return runner._execute_xianshi_zhenwuge_task(ctx, stop_event, payload)

    @register_fanxiu_data_annotation_task_cell(
        "xianshi_langya_rankings",
        "仙市_琅琊榜",
        scheduler_supported=False,
    )
    def _run_data_annotation_xianshi_langya_rankings_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return runner._execute_xianshi_langya_rankings_task(ctx, stop_event, payload)

    @register_fanxiu_data_annotation_task_cell(
        "daily_xianmeng",
        "仙盟_挑战",
        scheduler_supported=False,
        # This manual task starts from the Xianmeng page prepared by the user.
        # It intentionally performs no framework-level navigation.
    )
    def _run_data_annotation_daily_xianmeng_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return runner._execute_daily_xianmeng_task(ctx, stop_event, payload)

    @register_fanxiu_data_annotation_task_cell(
        "daily_lundao",
        "论道_座位",
        scheduler_supported=True,
        admission=lambda runner, payload: runner.daily_lundao_admission(payload),
    )
    def _run_data_annotation_daily_lundao_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        current_fact_scene_ids = (
            20, 34, 661, 69, 296, 297, 298, 371, 372, 375, 295,
            329, 301, 302, 303, 318, 304, 391, 52, 53, 47,
        )
        # 弹窗确认后可能短暂出现地图过渡页。等待业务落点，不能依据
        # 单帧兜底结果启动回世界导航，否则随后出现的 #301 会被错误退出。
        match = yield from context.wait_scene(
            current_fact_scene_ids, wait=15.0,
            label="论道_座位：等待入口或当前入座流程稳定",
        )
        visible_seated_roster = (
            match.scene_id not in current_fact_scene_ids
            and runner._daily_lundao_is_visible_own_seat_roster(
                context,
                match.frame_data_url,
            )
        )
        if match.scene_id not in current_fact_scene_ids and not visible_seated_roster:
            # 过渡页会自行离开，所以不能凭单帧就导航回世界；连续两次识别到同一个
            # 列表外场景，才认定是“上一个作业失败留下的稳定现场”（实测红包失败会把
            # GUI 留在群聊 #30）。此时场景图有回世界的路径，先有界恢复再重试入口，
            # 否则每个重试周期都会在原地失败，把队列卡死在这一项上。
            confirmed = yield from context.wait_scene(
                [match.scene_id], wait=5.0, required=False,
                label="论道_座位：复核未声明场景是否稳定",
            )
            if confirmed is not None and int(confirmed.scene_id or 0) == int(match.scene_id):
                runner._log(
                    "detail",
                    f"论道_座位：连续两次识别为列表外稳定场景 #{match.scene_id}，"
                    "按上一作业遗留现场处理，先回世界再重试入口",
                )
                yield from context.go_scene(34)
                match = yield from context.wait_scene(
                    current_fact_scene_ids, wait=15.0,
                    label="论道_座位：回世界后重新等待入口",
                )
        if match.scene_id not in current_fact_scene_ids and not visible_seated_roster:
            raise RuntimeError(
                f"论道_座位：入口等待后落到未声明场景 #{match.scene_id}，"
                "已停止，未点击返回"
            )
        # 登录允许在绿瓶结束；这是稳定入口，不是论道动作后的过渡页。
        # 仅对此已确认的入口使用场景图回世界，保留已有入座中间页。
        if match.scene_id == 20:
            yield from context.go_scene(34)
        result = yield from runner._execute_daily_lundao_task(ctx, stop_event, payload)
        world = yield from context.wait_scene([34, 661], wait=5.0, required=False)
        if world is None or world.scene_id not in {34, 661}:
            yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "daily_daofa",
        "道法争锋",
        scheduler_supported=True,
        admission=lambda runner, payload: runner.daily_daofa_admission(payload),
    )
    def _run_data_annotation_daily_daofa_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        # The DaoFa task owns both its one-click idempotency mark and best-effort
        # cleanup.  A second unconditional goto(34) here used to turn a
        # completed zero-attempt run back into run_status=error when #376 had
        # no graph route to the world.
        return (yield from runner._execute_daily_daofa_task_managed(ctx, stop_event, payload))

    @register_fanxiu_data_annotation_task_cell(
        "daily_xianyuan_duel",
        "仙缘斗法",
        scheduler_supported=True,
        admission=lambda runner, payload: runner.daily_xianyuan_duel_admission(payload),
    )
    def _run_data_annotation_daily_xianyuan_duel_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from runner._execute_daily_xianyuan_duel_task(ctx, stop_event, payload)
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "daily_mojie_raid",
        "日常_奇袭魔界",
        scheduler_supported=True,
        admission=lambda runner, payload: runner.daily_mojie_raid_admission(payload),
    )
    def _run_data_annotation_daily_mojie_raid_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from runner._execute_daily_mojie_raid_task(ctx, stop_event, payload)
        yield from context.go_scene(34)
        completion_message = str(context.attrs.get("completion_message") or "").strip()
        if completion_message:
            # go_scene(34) 已在新帧确认世界；上报落点供派发阻断按任务终态解除。
            return {"result": "success", "message": completion_message, "current_scene": 34}
        return result

    @register_fanxiu_data_annotation_task_cell("daily_weekly_dungeon", "日常_周本", scheduler_supported=True)
    def _run_data_annotation_daily_weekly_dungeon_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from runner._execute_daily_weekly_dungeon_task(ctx, stop_event, payload)
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell("weekly_hanli", "周常_韩立", scheduler_supported=True)
    def _run_data_annotation_weekly_hanli_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from runner._execute_weekly_hanli_task(ctx, stop_event, payload)
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "weekly_wanxian", "周常_万仙", scheduler_supported=True,
        admission=lambda runner, payload: runner.weekly_wanxian_admission(payload),
    )
    def _run_data_annotation_weekly_wanxian_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        # 整单幂等：每次 attempt 都从世界 #34 重入，是否参战由 #69 的次数进度决定。
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        return (yield from runner._execute_weekly_wanxian_task(ctx, stop_event, payload))

    @register_fanxiu_data_annotation_task_cell(
        "bubble_weekly_pills",
        "气泡_每周丹药",
        scheduler_supported=True,
    )
    def _run_data_annotation_bubble_weekly_pills_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        # The 37 bubble is an Android top-level overlay, not a game scene.
        # The lifecycle must read this week's claim fact before deciding
        # whether any SDK page needs opening; normalizing the underlying game
        # to #34 here strands claimed-week runs on unrelated pages.
        return (yield from runner._execute_bubble_weekly_task(ctx, stop_event, payload))

    @register_fanxiu_data_annotation_task_cell(
        "daily_lingquan",
        "日常_灵泉",
        scheduler_supported=True,
        admission=lambda runner, payload: runner.daily_lingquan_admission(payload),
    )
    def _run_data_annotation_daily_lingquan_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        result = yield from runner._execute_daily_lingquan_task(ctx, stop_event, payload)
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "weekly_shengzu",
        "周常_圣祖",
        scheduler_supported=True,
        admission=lambda runner, payload: runner.weekly_shengzu_admission(payload),
    )
    def _run_data_annotation_weekly_shengzu_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        result = yield from runner._execute_weekly_shengzu_task(ctx, stop_event, payload)
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell("daily_vip", "日常_vip", scheduler_supported=False)
    def _run_data_annotation_daily_vip_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from runner._execute_daily_vip_task(ctx, stop_event, payload)
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell("resource_xinghai", "资源_星海", scheduler_supported=True)
    def _run_resource_xinghai(runner: Any, ctx: dict[str, Any], payload: dict[str, Any], stop_event: threading.Event) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.xinghai import execute_xinghai_task
        return (yield from execute_xinghai_task(runner, ctx, payload, stop_event))

    @register_fanxiu_data_annotation_task_cell("daily_signin", "日常_签到", scheduler_supported=False)
    def _run_data_annotation_daily_signin_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        # A new attempt never inherits a previous attempt's UI step.  Normalize
        # every start through the generic navigation graph, then run the whole
        # idempotent business operation from its stable entry.
        yield from context.go_scene(34)
        # Every successful sign-in branch closes through
        # ``_daily_signin_finish_from_404``.  That helper owns the one bounded
        # departure attempt after the business postcondition is committed.
        # Repeating ``go_scene(34)`` here used to mistake the text-free world
        # transition for an actionable unknown page and run the generic return
        # fallback a second time.
        return (yield from runner._execute_daily_signin_task(ctx, stop_event, payload))

    @register_fanxiu_data_annotation_task_cell("daily_xuanhuang", "日常_玄荒", scheduler_supported=True)
    def _run_data_annotation_daily_xuanhuang_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        # Xuanhuang owns battle resumption and every departure branch itself.
        # A generic pre/post goto(34) cannot distinguish a live #186/#419
        # battle or its blank exit transition from an ordinary navigable page;
        # it used to fail before the task's recovery logic could run and could
        # also duplicate cleanup after the business result was committed.
        return (yield from runner._execute_daily_xuanhuang_task(ctx, stop_event, payload))

    @register_fanxiu_data_annotation_task_cell(
        "daily_dongtian",
        "洞天_领取",
        scheduler_supported=True,
        admission=lambda runner, payload: runner.daily_dongtian_admission(payload),
    )
    def _run_data_annotation_daily_dongtian_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from runner._execute_daily_dongtian_task(ctx, stop_event, payload)
        # 离场导航会更新执行器消息；正式终态保留领取/已完成的业务凭证。
        business_message = str(runner.status().get("message") or "")
        yield from context.go_scene(34)
        return {"result": result, "message": business_message}

    @register_fanxiu_data_annotation_task_cell(
        "daily_dongtian_clear",
        "洞天_行动力",
        scheduler_supported=True,
        admission=lambda runner, payload: runner.daily_dongtian_clear_admission(payload),
    )
    def _run_data_annotation_daily_dongtian_clear_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from runner._execute_daily_dongtian_clear_task(ctx, stop_event, payload)
        # 收益面板可覆盖地点详情；收尾前先消费其专用身份，避免导航
        # 将面板背后的 #341 当作可交互页面。
        yield from runner._close_dongtian_profit_overlay(context)
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "dongtian_seating",
        "洞天_上座",
        scheduler_supported=True,
        admission=lambda runner, payload: runner.dongtian_seating_admission(payload),
        standard_job=True,
        standard_job_id="dongtian-seating",
        standard_job_description="每日",
        # 三队整单包含多地点完整守军扫描；实机900秒只能完成两队。
        standard_job_payload={"max_execution_seconds": 1800},
    )
    def _run_data_annotation_dongtian_seating_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.dongtian_seating_job import (
            execute_dongtian_seating_runtime_job,
        )
        from backend.core.fanxiu.data_annotation.tasks.dongtian_research import (
            enter_dongtian_home_for_research,
        )

        # Entering the native panel synchronizes the server model. A cached
        # all-seated model observed from the world is not this check's result.
        context = runner._behavior_tree_context(ctx, ctx.get("asset_tree_path"), stop_event=stop_event)
        current = yield from context.wait_scene([279, 341], wait=5, required=False)
        if current is not None and current.scene_id == 341:
            # A place detail is inside the same live panel; its verified
            # 返回 lands on #279 without rescanning the daily list.
            yield from context.wait_click_then_scene(341, "返回", 279)
        elif current is None or current.scene_id != 279:
            yield from context.go_scene(34)
            yield from enter_dongtian_home_for_research(runner, ctx, stop_event, payload)
        # Already in the live native panel: read current Runtime below, rather
        # than leave and rescan the daily list just to return to this same page.
        result = yield from execute_dongtian_seating_runtime_job(
            runner,
            ctx,
            stop_event,
            payload,
        )
        # Both the no-op and placement paths finish at the world anchor.
        yield from context.go_scene(34)
        landing = yield from context.wait_scene([34], wait=15, label="洞天_上座：收尾确认世界")
        if landing.scene_id != 34:
            raise RuntimeError(f"洞天_上座：收尾未回到 #34，实际 #{landing.scene_id}")
        return result

    @register_fanxiu_data_annotation_task_cell(
        "daily_lingmai",
        "灵脉_座位",
        scheduler_supported=True,
        admission=lambda runner, payload: runner.daily_lingmai_admission(payload),
    )
    def _run_data_annotation_daily_lingmai_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        # Lingmai owns resumable stable states such as the occupied-seat page
        # #588. Let the business task finish those states before the generic
        # world-page normalization runs.
        result = yield from runner._execute_daily_lingmai_task(ctx, stop_event, payload)
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "daily_lingmai_clear",
        "灵脉_清体力",
        scheduler_supported=True,
        admission=lambda runner, payload: runner.daily_lingmai_clear_admission(payload),
    )
    def _run_data_annotation_daily_lingmai_clear_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from runner._execute_daily_lingmai_clear_task(ctx, stop_event, payload)
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "daily_dungeon",
        "日常_每日副本",
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="legacy-daily-dungeon",
        standard_job_description="手动",
        standard_job_payload={"max_runs": 6, "max_purchase_uses": 3},
    )
    def _run_data_annotation_daily_dungeon_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from _run_manual_standard_job(
            runner,
            "legacy-daily-dungeon",
            lambda: runner._execute_daily_dungeon_task(ctx, stop_event, payload),
        )
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell("daily_assistant", "日常_助手", scheduler_supported=True)
    def _run_data_annotation_daily_assistant_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from runner._execute_daily_assistant_task(ctx, stop_event, payload)
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "lilian_claim",
        "历练_领取",
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="lilian-claim",
        standard_job_description="手动",
    )
    def _run_data_annotation_lilian_claim_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.lilian_claim import (
            execute_lilian_claim_task,
        )

        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from _run_manual_standard_job(
            runner,
            "lilian-claim",
            lambda: execute_lilian_claim_task(
                runner,
                ctx,
                payload,
                stop_event,
            ),
        )
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "lilian_event",
        "历练_事件",
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="lilian-event",
        standard_job_description="手动",
    )
    def _run_data_annotation_lilian_event_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.lilian_event import (
            execute_lilian_event_task,
        )
        from backend.core.fanxiu.data_annotation.popup_guard import (
            FanxiuEmulatorRestartRequired,
        )

        context = runner._behavior_tree_context(
            ctx,
            ctx.get("asset_tree_path") if isinstance(ctx.get("asset_tree_path"), Path) else None,
            stop_event=stop_event,
        )
        # A Job attempt does not persist a previous generator's local state.
        # Normalize through the shared scene graph, then run the whole
        # idempotent business transaction from its stable #34 entry.
        yield from context.go_scene(34)
        try:
            result = yield from _run_manual_standard_job(
                runner,
                "lilian-event",
                lambda: execute_lilian_event_task(
                    runner,
                    ctx,
                    payload,
                    stop_event,
                ),
            )
        except (InterruptedError, GeneratorExit, FanxiuEmulatorRestartRequired):
            raise
        except Exception as primary_error:
            # The scheduler's incident hold stops subsequent dispatch. Preserve
            # both the frame and live scene for diagnosis instead of navigating
            # away from the failed transaction.
            from .scene_diagnostics import save_scene_diagnostic_frame
            evidence_path = save_scene_diagnostic_frame(
                runner, context.cur_frame(), kind="lilian-event-failure",
                label=f"{type(primary_error).__name__}: {primary_error}",
                expected_scene_ids=[428, 434, 437, 438],
            )
            if evidence_path:
                primary_error.add_note(f"历练失败首现场：{evidence_path}")
            raise
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "activity_quiz",
        "活动_答题",
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="activity-quiz",
        standard_job_description="手动",
        standard_job_payload={
            "max_execution_seconds": 240,
            "native_snapshot_max_age_seconds": 2,
            "native_prompt_match_threshold": 82,
            "match_score_threshold": 82,
            "ai_timeout_seconds": 45,
        },
    )
    def _run_data_annotation_activity_quiz_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        # DAILY ONE-SHOT: this callable is intentionally registered as a manual
        # task.  An Agent may submit it only after an explicit user command;
        # questions such as “现在启动？” authorize inspection, not execution.
        # Once submitted, do not run screenshots/doctor probes beside its
        # ten-second countdown. See skills/凡修/references/业务层/活动答题.md.
        from backend.core.fanxiu.data_annotation.tasks.activity_quiz import (
            execute_activity_quiz_task,
        )

        return execute_activity_quiz_task(runner, ctx, payload, stop_event)

    @register_fanxiu_data_annotation_task_cell(
        "activity_quiz_final",
        "活动_答题决赛",
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="activity-quiz-final",
        standard_job_description="手动",
        standard_job_payload={
            "max_execution_seconds": 900,
            "start_wait_seconds": 180,
            "idle_after_click_seconds": 15,
            "scene_exit_grace_seconds": 8,
            "poll_seconds": 0.12,
            "native_snapshot_max_age_seconds": 1,
            "native_wait_seconds": 1.2,
            "native_prompt_match_threshold": 82,
            "match_score_threshold": 82,
            "ai_timeout_seconds": 45,
            "ai_hint_interval_seconds": 1,
            "ai_hint_max_clicks": 3,
        },
    )
    def _run_data_annotation_activity_quiz_final_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        # LIMITED LIVE EVENT: explicit user authorization is required for every
        # run.  The entry/result flow is not known yet, so this task only waits
        # for read-only scene #61 and runs its question loop; it must not guess
        # navigation or assume that an option keeps the same position.
        from backend.core.fanxiu.data_annotation.tasks.activity_quiz_final import (
            execute_activity_quiz_final_task,
        )

        return _run_manual_standard_job(
            runner,
            "activity-quiz-final",
            lambda: execute_activity_quiz_final_task(runner, ctx, payload, stop_event),
        )

    @register_fanxiu_data_annotation_task_cell("daily_audit", "日常_复核", scheduler_supported=False)
    def _run_data_annotation_daily_audit_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return runner._execute_daily_audit_task(ctx, stop_event, payload)

    @register_fanxiu_data_annotation_task_cell("body_prayer_box_sample", "淬体_单箱研究", scheduler_supported=False)
    def _run_data_annotation_body_prayer_box_sample_task_cell(
        runner: Any, ctx: dict[str, Any], payload: dict[str, Any], stop_event: threading.Event,
    ) -> Any:
        """Permanent research entry: exactly one box, native targets, durable no-replay ledger.

        This is not a scheduled cleanup or a batch opener. The existing public
        sampler owns catalogue/version, weekly category, inventory and round
        guards; held or already-measured outcomes remain explicit business facts.
        """
        from .tasks.prayer_box_experiment import sample_exclusive_body_box, sample_mixed_body_box, sample_body_prayer_choice_box
        base_id = payload.get('base_id')
        fingerprint = payload.get('expected_catalog_fingerprint')
        if type(base_id) is not int or base_id <= 0:
            raise ValueError('单箱研究需要正整数 base_id')
        if not isinstance(fingerprint, str) or len(fingerprint) != 64 or any(
                ch not in '0123456789abcdef' for ch in fingerprint):
            raise ValueError('单箱研究需要已核验的目录指纹')
        quantity = payload.get('open_quantity', 1)
        if type(quantity) is not int or quantity != 1:
            raise ValueError('本研究入口只允许单箱数量1')
        resource_scope = payload.get('resource_scope', 'exclusive')
        if resource_scope not in ('exclusive', 'contains_body'):
            raise ValueError('单箱研究资源范围必须为exclusive或contains_body')
        if payload.get('operation_kind') == 'choice' and resource_scope != 'exclusive':
            raise ValueError('自选研究沿用显式选项，不声明复合随机资源范围')
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        if payload.get('operation_kind') == 'choice':
            sample = yield from sample_body_prayer_choice_box(
                context, base_id=base_id, expected_catalog_fingerprint=fingerprint,
                choice_key=payload.get('choice_key'),
                minimum_score_gap=payload.get('minimum_score_gap', 5000),
            )
        else:
            sampler = sample_mixed_body_box if resource_scope == 'contains_body' else sample_exclusive_body_box
            sample = yield from sampler(
                context, base_id=base_id, expected_catalog_fingerprint=fingerprint,
                operation_kind=payload.get('operation_kind', 'fixed'),
                minimum_score_gap=payload.get('minimum_score_gap', 5000),
            )
        return {**sample, 'result': 'success', 'requested_open_quantity': 1,
                'message': f"淬体单箱研究：{sample.get('outcome', 'unknown')}"}

    @register_fanxiu_data_annotation_task_cell("xianqiao_trial", "仙窍_试炼", scheduler_supported=True)
    def _run_data_annotation_xianqiao_trial_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from runner._execute_xianqiao_trial_task(ctx, stop_event, payload)
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell("mail_selective_claim", "邮件_选择性领取", scheduler_supported=True)
    def _run_data_annotation_mail_selective_claim_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        business_message = ""
        runner._mail_selective_claim_terminal_message = ""
        result = yield from runner._execute_mail_selective_claim_task(
            ctx,
            stop_event,
            payload,
            cleanup_after_claim=bool(payload.get("cleanup_after_claim", True)),
        )
        business_message = str(
            getattr(runner, "_mail_selective_claim_terminal_message", "") or ""
        ).strip()
        yield from context.go_scene(34)
        if (result.get("result") if isinstance(result, dict) else result) != "success":
            raise RuntimeError(
                "邮件_选择性领取：业务流程未返回 success，拒绝推进次日调度；"
                f"result={result!r}"
            )
        if not business_message:
            raise RuntimeError(
                "邮件_选择性领取：业务完成但缺少领取/删除终态摘要，拒绝推进次日调度"
            )
        business_message = runner._finish_mail_selective_claim_schedule(
            payload,
            business_message,
            deferred_count=len(result.get("deferred_mail_ids") or []) if isinstance(result, dict) else 0,
        )
        runner._mail_selective_claim_terminal_message = business_message
        # go_scene(34) 已真实确认世界页。将安全边界纳入业务终态，
        # 让执行器解除本次正式复验之前的事故阻断，供超时交权正常恢复工程。
        return {**(result if isinstance(result, dict) else {}),
                "result": "success", "message": business_message, "current_scene": 34}

    @register_fanxiu_data_annotation_task_cell(
        "mail_claim_law",
        "邮件_领法则",
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="mail-claim-law",
        standard_job_description="动态",
        standard_job_payload={"max_execution_seconds": 10800},
    )
    def _run_data_annotation_mail_claim_law_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return (yield from runner._execute_mail_claim_law_task(ctx, stop_event, payload))

    @register_fanxiu_data_annotation_task_cell(
        "prayer_update",
        "祈愿更新",
        scheduler_supported=False,
        # #449 is an existing visually similar store asset that can win the
        # scene score after the free prayer card disappears.  The task verifies
        # the Prayer OCR identity before treating it as a resumable state.
    )
    def _run_data_annotation_prayer_update_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return (yield from runner._execute_prayer_daily_resource_task(ctx, stop_event, payload))

    @register_fanxiu_data_annotation_task_cell(
        "daily_prayer_closeout", "日常_祈愿周日收尾", scheduler_supported=True,
    )
    def _run_data_annotation_prayer_closeout_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        """周日23点独立收尾；每日祈愿后可显式进入箱子补分验收链。

        不使用资源每日聚合作业的完成凭证，也不由祈愿组件写每日触发。
        默认仅每日祈愿；箱子补分尚未真实验收，开关默认关闭，且不采购。
        """
        from backend.core.fanxiu.data_annotation.tasks.resource_daily_execution import internal_component_payload
        from backend.core.fanxiu.prayer_cycle import PRAYER_CYCLE_TIMEZONE
        from backend.core.fanxiu.data_annotation.tasks.prayer_sunday_closeout import (
            next_prayer_closeout_time, prayer_closeout_window_open,
        )

        task_id = str(payload.get("__scheduler_task_id") or "daily-prayer-closeout")
        now = datetime.now(PRAYER_CYCLE_TIMEZONE)
        if not prayer_closeout_window_open(now):
            next_time = next_prayer_closeout_time(now)
            runner._persist_scheduler_task_next_time(task_id, next_time)
            return {"result": "success", "outcome": "outside_window", "opened_count": 0,
                    "message": f"祈愿周日收尾：当前不在周日23:00至周一00:00窗口，下次 {next_time}"}
        if job_now(PRAYER_CYCLE_TIMEZONE).date() != now.date():
            raise RuntimeError("祈愿周日收尾：作业业务日期与实际周日窗口不一致")
        from backend.core.fanxiu.data_annotation.tasks.ranking_lifecycle import read_prayer_exchange_preclose_state
        prerequisite = read_prayer_exchange_preclose_state(now=now)
        if not prerequisite['complete']:
            raise RuntimeError(f"周日22:30兑换前置义务尚未完成，保留祈愿补分现场：{prerequisite['pending']}")

        result = yield from runner._execute_prayer_daily_resource_task(
            ctx, stop_event, internal_component_payload(payload),
        )
        if isinstance(result, dict) and result.get("result") == "success" and payload.get("prayer_box_closeout_enabled") is True:
            # 新执行链尚待真实游戏验收，默认关闭；验收时显式提供已核实
            # 各类满轮目标。它独立证明补分终态，不能借用每日领奖成功。
            from backend.core.fanxiu.data_annotation.tasks.prayer_box_closeout_execution import execute_prayer_box_closeout
            result = yield from execute_prayer_box_closeout(runner,ctx,payload,stop_event)
        if not isinstance(result, dict) or result.get("result") != "success":
            raise RuntimeError(f"祈愿周日收尾未取得业务完成终态：{result!r}")
        next_time = next_prayer_closeout_time(datetime.now(PRAYER_CYCLE_TIMEZONE))
        runner._persist_scheduler_task_next_time(task_id, next_time)
        return {**result, "message": f"祈愿周日收尾：{result.get('message', '')}，下次 {next_time}"}

    @register_fanxiu_data_annotation_task_cell(
        "resource_rank_daily_free_gift",
        "资源榜_每日免费礼包",
        scheduler_supported=False,
    )
    def _run_data_annotation_resource_rank_daily_free_gift_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        return (
            yield from runner._execute_resource_rank_daily_free_gift_task(
                ctx,
                stop_event,
                payload,
            )
        )

    @register_fanxiu_data_annotation_task_cell(
        "dandao_score_resource_batch", "丹道_积分补足批次", scheduler_supported=False,
    )
    def _run_dandao_score_resource_batch(runner, ctx, payload, stop_event):
        from backend.core.fanxiu.data_annotation.tasks.dandao_resource_use import run_dandao_score_resource_batch
        options = dict(payload)
        options.pop('__scheduler_task_id', None)
        options['manage_schedule'] = False
        def flow(context):
            return (yield from run_dandao_score_resource_batch(
                context, activity_id=int(options['activity_id']),
                max_crafts=int(options.get('max_crafts', 12)),
                target_scope=str(options.get('target_scope', 'next_milestone')),
                allow_final_threshold=options.get('allow_final_threshold') is True))
        return (yield from runner._execute_daily_task(
            ctx, stop_event, options, task_type='dandao_score_resource_batch',
            label='丹道_积分补足批次', flow=flow))

    @register_fanxiu_data_annotation_task_cell(
        "dandao_task_rewards",
        "丹道_任务奖励",
        scheduler_supported=False,
    )
    def _run_data_annotation_dandao_task_rewards_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        internal_payload = dict(payload)
        internal_payload.pop("__scheduler_task_id", None)
        internal_payload["manage_schedule"] = False
        return (
            yield from runner._execute_dandao_task_rewards_task(
                ctx,
                stop_event,
                internal_payload,
            )
        )

    @register_fanxiu_data_annotation_task_cell(
        "yuanding_sansheng_daily_gift",
        "缘定三生_每日礼包",
        scheduler_supported=False,
    )
    def _run_data_annotation_yuanding_sansheng_daily_gift_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        internal_payload = dict(payload)
        internal_payload.pop("__scheduler_task_id", None)
        internal_payload["manage_schedule"] = False
        return (yield from runner._execute_yuanding_sansheng_daily_gift_task(
            ctx, stop_event, internal_payload
        ))

    @register_fanxiu_data_annotation_task_cell(
        "yuanding_sansheng_resource_unit",
        "缘定三生_正式运行",
        scheduler_supported=False,
    )
    def _run_data_annotation_yuanding_sansheng_resource_unit_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        """活动期每天 10/12/15/18/20 的正式运行单元（资源榜 checkpoint 调度）。"""
        internal_payload = dict(payload)
        internal_payload.pop("__scheduler_task_id", None)
        internal_payload["manage_schedule"] = False
        return (yield from runner._execute_yuanding_sansheng_resource_unit(
            ctx, stop_event, internal_payload
        ))

    @register_fanxiu_data_annotation_task_cell("xianfu_visit_partner", "仙府_寻访仙侣", scheduler_supported=True)
    def _run_data_annotation_xianfu_visit_partner_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        # 业务函数的所有正常终态都经专属链路回到世界；包装器若再做一次
        # 世界场景导航，会重复整帧识别/规划并拉长短作业。异常终态原本也
        # 不会执行这里的尾部清理，因此只保留起点归一化。
        return (yield from runner._execute_xianfu_visit_partner_task(ctx, stop_event, payload))

    @register_fanxiu_data_annotation_task_cell("xianfu_learn_skill", "仙府_领悟绝技", scheduler_supported=True)
    def _run_data_annotation_xianfu_learn_skill_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from runner._execute_xianfu_learn_skill_task(ctx, stop_event, payload)
        arrived = yield from context.go_scene(34)
        # go_scene raises unless #34 is confirmed; report it structurally so a
        # success terminal satisfies task_terminal_ended_at_world. skipped stays
        # skipped, and next_time was already persisted by the handler.
        return {"result": str(result), "current_scene": 34 if arrived == "success" else None}

    @register_fanxiu_data_annotation_task_cell(
        "penglai_xianzang_config",
        "蓬莱仙藏_配置",
        scheduler_supported=False,
    )
    def _run_data_annotation_penglai_xianzang_config_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.penglai_xianzang_jobs import (
            execute_xianzang_config_job,
        )

        # The dedicated job owns both its resumable #448 transaction and its
        # final return to #34.  A generic wrapper-level goto would strand an
        # incomplete choice page before the job can idempotently resume it.
        return execute_xianzang_config_job(
            runner, ctx, {**payload, "schedule": False}, stop_event
        )

    @register_fanxiu_data_annotation_task_cell(
        "penglai_xianzang_lottery",
        "蓬莱仙藏_抽奖",
        scheduler_supported=False,
    )
    def _run_data_annotation_penglai_xianzang_lottery_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.penglai_xianzang_jobs import (
            execute_xianzang_lottery_job,
        )

        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        # 本 cell 自己是生成器函数：框架只驱动这一层。内层作业生成器必须
        # yield from 进来，否则任务体不会执行（实测只剩两次 go_scene(34)，
        # 无任何蓬莱业务日志，随后因“未形成 next_time 调度决策”被判技术错误，
        # 每 600 秒重试一次）。
        result = yield from execute_xianzang_lottery_job(
            runner, ctx, {**payload, "schedule": False}, stop_event
        )
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "kunlun_secret_config",
        "昆仑秘藏_配置",
        scheduler_supported=False,
    )
    def _run_data_annotation_kunlun_secret_config_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.kunlun_secret_jobs import (
            execute_kunlun_config_job,
        )

        return execute_kunlun_config_job(
            runner, ctx, {**payload, "schedule": False}, stop_event
        )

    @register_fanxiu_data_annotation_task_cell(
        "kunlun_secret_lottery",
        "昆仑秘藏_抽奖",
        scheduler_supported=False,
    )
    def _run_data_annotation_kunlun_secret_lottery_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.kunlun_secret_jobs import (
            execute_kunlun_lottery_job,
        )

        return execute_kunlun_lottery_job(
            runner, ctx, {**payload, "schedule": False}, stop_event
        )

    @register_fanxiu_data_annotation_task_cell(
        "lingxiao_xianhui",
        "灵霄仙会",
        scheduler_supported=False,
    )
    def _run_data_annotation_lingxiao_xianhui_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.lingxiao_xianhui import (
            execute_lingxiao_xianhui_job,
        )

        return (yield from execute_lingxiao_xianhui_job(
            runner, ctx, {**payload, "schedule": False}, stop_event
        ))

    @register_fanxiu_data_annotation_task_cell(
        "wanbao_zhenbao",
        "万宝臻宝",
        scheduler_supported=False,
    )
    def _run_data_annotation_wanbao_zhenbao_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.wanbao_zhenbao_job import (
            WANBAO_ZHENBAO_TASK_ID,
            execute_wanbao_zhenbao_job,
        )

        return (
            yield from _run_manual_standard_job(
                runner,
                WANBAO_ZHENBAO_TASK_ID,
                lambda: execute_wanbao_zhenbao_job(
                    runner,
                    ctx,
                    {**payload, "schedule": False},
                    stop_event,
                ),
                schedule=False,
            )
        )

    @register_fanxiu_data_annotation_task_cell(
        "xutian_palace_rankings",
        "虚天殿_榜单数据",
        scheduler_supported=False,
    )
    def _run_data_annotation_xutian_palace_rankings_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.xutian_palace_rankings import (
            execute_xutian_palace_rankings_job,
        )

        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        yield from context.go_scene(34)
        result = yield from execute_xutian_palace_rankings_job(runner, ctx, payload, stop_event)
        yield from context.go_scene(34)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "xutian_palace_native_auto",
        "虚天殿_自动挑战",
        scheduler_supported=False,
    )
    def _run_data_annotation_xutian_palace_native_auto_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.xutian_native_auto import (
            execute_xutian_native_auto_job,
        )

        return (
            yield from execute_xutian_native_auto_job(
                runner,
                ctx,
                payload,
                stop_event,
            )
        )

    @register_fanxiu_data_annotation_task_cell(
        "xutian_yandi_prepare",
        "虚天殿_炎帝战令定位",
        scheduler_supported=False,
    )
    def _run_data_annotation_xutian_yandi_prepare_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.xutian_yandi_prepare import (
            execute_xutian_yandi_prepare_job,
        )

        return (
            yield from execute_xutian_yandi_prepare_job(
                runner, ctx, payload, stop_event
            )
        )

    @register_fanxiu_data_annotation_task_cell(
        "xutian_yandi_snipe", "虚天殿_炎帝单次狙击", scheduler_supported=False,
    )
    def _run_data_annotation_xutian_yandi_snipe_task_cell(runner, ctx, payload, stop_event):
        from backend.core.fanxiu.data_annotation.tasks.xutian_yandi_prepare import execute_xutian_yandi_snipe_job
        return (yield from execute_xutian_yandi_snipe_job(runner, ctx, payload, stop_event))

    @register_fanxiu_data_annotation_task_cell(
        "xutian_palace_task_rewards", "虚天殿_任务奖励", scheduler_supported=False,
    )
    def _run_data_annotation_xutian_task_rewards_task_cell(runner, ctx, payload, stop_event):
        from backend.core.fanxiu.data_annotation.tasks.xutian_active import execute_xutian_task_reward_job
        return (yield from execute_xutian_task_reward_job(runner, ctx, payload, stop_event))

    @register_fanxiu_data_annotation_task_cell(
        "xutian_palace_finite_goal", "虚天殿_有限档补档", scheduler_supported=False,
    )
    def _run_data_annotation_xutian_finite_goal_task_cell(runner, ctx, payload, stop_event):
        from backend.core.fanxiu.data_annotation.tasks.xutian_active import execute_xutian_finite_goal_job
        return (yield from execute_xutian_finite_goal_job(runner, ctx, payload, stop_event))

    @register_fanxiu_data_annotation_task_cell(
        "xutian_palace_exchange_tail", "虚天殿_兑换与榜单收尾", scheduler_supported=False,
    )
    def _run_data_annotation_xutian_exchange_tail_task_cell(runner, ctx, payload, stop_event):
        from backend.core.fanxiu.data_annotation.tasks.xutian_tail import execute_xutian_exchange_tail_job
        return (yield from execute_xutian_exchange_tail_job(runner, ctx, payload, stop_event))

    @register_fanxiu_data_annotation_task_cell(
        "yunmeng_trial_auto_challenge",
        "云梦试剑_自动挑战",
        scheduler_supported=False,
    )
    def _run_data_annotation_yunmeng_trial_auto_challenge_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        """Run the verified native Yunmeng flow as an AI-callable subtask."""

        from backend.core.fanxiu.data_annotation.tasks.yunmeng_native_auto import (
            execute_yunmeng_native_auto_job,
        )

        return (
            yield from execute_yunmeng_native_auto_job(
                runner,
                ctx,
                payload,
                stop_event,
            )
        )

    @register_fanxiu_data_annotation_task_cell(
        "ranking_lifecycle",
        "玩法榜",
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="ranking-lifecycle",
        standard_job_description="动态",
        standard_job_payload={"max_execution_seconds": 10800},
    )
    def _run_data_annotation_ranking_lifecycle_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.ranking_lifecycle import (
            execute_ranking_lifecycle_job,
        )

        return (
            yield from execute_ranking_lifecycle_job(
                runner,
                ctx,
                payload,
                stop_event,
            )
        )

    @register_fanxiu_data_annotation_task_cell(
        "magic_invasion_count_inspection", "魔道_次数读取性能验收", scheduler_supported=False,
    )
    def _run_magic_invasion_count_inspection(runner, ctx, payload, stop_event):
        from .tasks.magic_invasion_count_inspection import execute_magic_invasion_count_inspection
        return (yield from execute_magic_invasion_count_inspection(runner, ctx, payload, stop_event))

    @register_fanxiu_data_annotation_task_cell(
        "magic_invasion_initialization_rnd",
        "魔道_实例化研发",
        scheduler_supported=False,
        standard_job=False,
    )
    def _run_data_annotation_magic_invasion_initialization_rnd_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.ranking_lifecycle import (
            execute_magic_invasion_initialization_rnd_cell,
        )

        return (yield from execute_magic_invasion_initialization_rnd_cell(
            runner,
            ctx,
            payload,
            stop_event,
        ))

    @register_fanxiu_data_annotation_task_cell(
        "magic_invasion_initialization_rewards_rnd",
        "魔道_初始化与任务奖励研发",
        scheduler_supported=False,
        standard_job=False,
    )
    def _run_data_annotation_magic_invasion_initialization_rewards_rnd_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.magic_invasion_initialization_rewards import (
            execute_magic_invasion_initialization_rewards_rnd_cell,
        )

        return (yield from execute_magic_invasion_initialization_rewards_rnd_cell(
            runner,
            ctx,
            payload,
            stop_event,
        ))

    @register_fanxiu_data_annotation_task_cell(
        "magic_invasion_active_rnd",
        "魔道_正式运行研发",
        scheduler_supported=False,
        standard_job=False,
    )
    def _run_data_annotation_magic_invasion_active_rnd_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.ranking_lifecycle import (
            execute_magic_invasion_active_rnd_cell,
        )

        return (yield from execute_magic_invasion_active_rnd_cell(
            runner,
            ctx,
            payload,
            stop_event,
        ))

    @register_fanxiu_data_annotation_task_cell(
        "magic_invasion_native_auto_rnd",
        "魔道_自动除魔研发",
        scheduler_supported=False,
        standard_job=False,
    )
    def _run_data_annotation_magic_invasion_native_auto_rnd_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.ranking_lifecycle import (
            execute_magic_invasion_native_auto_rnd_cell,
        )

        return (yield from execute_magic_invasion_native_auto_rnd_cell(
            runner,
            ctx,
            payload,
            stop_event,
        ))

    @register_fanxiu_data_annotation_task_cell(
        "beast_abyss_lifecycle_rnd",
        "兽渊_生命周期研发",
        scheduler_supported=False,
        standard_job=False,
    )
    def _run_data_annotation_beast_abyss_lifecycle_rnd_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.ranking_lifecycle import (
            execute_beast_abyss_lifecycle_rnd_cell,
        )
        return (yield from execute_beast_abyss_lifecycle_rnd_cell(
            runner, ctx, payload, stop_event,
        ))

    @register_fanxiu_data_annotation_task_cell(
        "beast_abyss_initialization_rnd",
        "兽渊_初始化研发",
        scheduler_supported=False,
        standard_job=False,
    )
    def _run_data_annotation_beast_abyss_initialization_rnd_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.ranking_lifecycle import (
            execute_beast_abyss_initialization_rnd_cell,
        )

        return (yield from execute_beast_abyss_initialization_rnd_cell(
            runner,
            ctx,
            payload,
            stop_event,
        ))

    @register_fanxiu_data_annotation_task_cell(
        "beast_abyss_rank_refresh_rnd",
        "兽渊_榜单刷新研发",
        scheduler_supported=False,
        standard_job=False,
    )
    def _run_data_annotation_beast_abyss_rank_refresh_rnd_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.ranking_lifecycle import (
            execute_beast_abyss_rank_refresh_rnd_cell,
        )

        return (yield from execute_beast_abyss_rank_refresh_rnd_cell(
            runner,
            ctx,
            payload,
            stop_event,
        ))

    @register_fanxiu_data_annotation_task_cell(
        "beast_abyss_exchange_tail_rnd",
        "兽渊_兑换收尾研发",
        scheduler_supported=False,
        standard_job=False,
    )
    def _run_data_annotation_beast_abyss_exchange_tail_rnd_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.ranking_lifecycle import (
            execute_beast_abyss_exchange_tail_rnd_cell,
        )

        return (yield from execute_beast_abyss_exchange_tail_rnd_cell(
            runner,
            ctx,
            payload,
            stop_event,
        ))

    @register_fanxiu_data_annotation_task_cell("lingchong_task_rewards", "灵宠任务奖励", scheduler_supported=False)
    def _run_lingchong_task_rewards_cell(runner, ctx, payload, stop_event):
        from .tasks.lingchong_task_rewards import execute_lingchong_task_rewards_cell
        return (yield from execute_lingchong_task_rewards_cell(runner, ctx, payload, stop_event))

    @register_fanxiu_data_annotation_task_cell("lingchong_round_rewards", "灵宠积分轮次", scheduler_supported=False)
    def _run_lingchong_round_rewards_cell(runner, ctx, payload, stop_event):
        from .tasks.lingchong_round_rewards import execute_lingchong_round_rewards_cell
        return (yield from execute_lingchong_round_rewards_cell(runner, ctx, payload, stop_event))

    @register_fanxiu_data_annotation_task_cell(
        "shequn_lianti_navigation_rnd", "社团炼体_退出配置验收", scheduler_supported=False,
    )
    def _run_shequn_lianti_navigation_rnd(runner, ctx, payload, stop_event):
        from backend.core.fanxiu.data_annotation.tasks.shequn_lianti import verify_shequn_lianti_settings_exit
        from backend.core.messaging.codex_results import result_store
        context = runner._behavior_tree_context(ctx, ctx.get("asset_tree_path"), stop_event=stop_event)
        result = yield from verify_shequn_lianti_settings_exit(context)
        result_store().set_meta('fanxiu_shequn_lianti_navigation_formal_acceptance_20261010', result)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "shequn_lianti_rewards_rnd", "社团炼体_已达标档次领取", scheduler_supported=False,
    )
    def _run_shequn_lianti_rewards_rnd(runner, ctx, payload, stop_event):
        from backend.core.fanxiu.data_annotation.tasks.shequn_lianti import claim_shequn_lianti_goal_rewards
        from backend.core.fanxiu.activity.shequn_lianti_receipts import record_shequn_lianti_goal_result
        from backend.core.messaging.codex_results import result_store
        context = runner._behavior_tree_context(ctx, ctx.get("asset_tree_path"), stop_event=stop_event)
        result = yield from claim_shequn_lianti_goal_rewards(context, allow_partial=True)
        goal = result['goal_evidence']
        record_shequn_lianti_goal_result({
            'result': 'success' if result['completed'] else 'partial',
            'goal_completed': result['completed'], 'occurrence_key': goal['occurrence_key'],
            'target_score': goal['target_score'], 'activity_progress': goal['activity_progress'],
            'reason': None if result['completed'] else 'remaining_target_after_partial_rewards',
            'claimed': result, 'goal_evidence': goal, 'action_ids': [],
            'started_batches': 0, 'recovered_batches': 0})
        result_store().set_meta('fanxiu_shequn_lianti_partial_rewards_formal_acceptance_20261010', result)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "shequn_lianti_goal_rnd", "社团炼体_整单研发", scheduler_supported=False,
    )
    def _run_shequn_lianti_goal_rnd(runner, ctx, payload, stop_event):
        # The whole business entry is explicit R&D until its real highest-tier
        # and reward path passes acceptance; no production Job is added here.
        from backend.core.fanxiu.data_annotation.tasks.shequn_lianti import run_shequn_lianti_goal
        from backend.core.fanxiu.activity.shequn_lianti_receipts import record_shequn_lianti_goal_result

        context = runner._behavior_tree_context(ctx, ctx.get("asset_tree_path"), stop_event=stop_event)
        result = yield from run_shequn_lianti_goal(
            context, stop_event=stop_event, max_batches=payload.get("max_batches", 1))
        if result.get('occurrence_key'):
            record_shequn_lianti_goal_result(result)
        return result

    @register_fanxiu_data_annotation_task_cell(
        "resource_ranking",
        "资源榜",
        scheduler_supported=True,
        standard_job=True,
        standard_job_id="resource-ranking",
        standard_job_description="动态",
        standard_job_payload={"max_execution_seconds": 10800},
    )
    def _run_data_annotation_resource_ranking_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.ranking_lifecycle import (
            execute_resource_ranking_job,
        )

        return (yield from execute_resource_ranking_job(
            runner, ctx, payload, stop_event
        ))

    @register_fanxiu_data_annotation_task_cell(
        "yunmeng_tail",
        "云梦_收尾",
        scheduler_supported=False,
    )
    def _run_data_annotation_yunmeng_tail_task_cell(
        runner: Any,
        ctx: dict[str, Any],
        payload: dict[str, Any],
        stop_event: threading.Event,
    ) -> Any:
        from backend.core.fanxiu.data_annotation.tasks.yunmeng_tail import (
            execute_yunmeng_tail_job,
        )

        return (yield from execute_yunmeng_tail_job(runner, ctx, payload, stop_event))

    @register_fanxiu_data_annotation_task_cell(
        'celebration_trade_auto', '商盟争霸_原生自动贸易',
        scheduler_supported=True, standard_job=True,
        standard_job_id='celebration-trade-auto', standard_job_description='动态',
    )
    def _run_celebration_trade_auto(runner, ctx, payload, stop_event):
        from backend.core.fanxiu.data_annotation.tasks.celebration_trade_auto import execute_celebration_trade_auto
        context = runner._behavior_tree_context(ctx, stop_event=stop_event)
        return (yield from execute_celebration_trade_auto(context,
            activity_id=payload['activity_id'], runtime_id=payload['runtime_id'],
            max_trades=payload.get('max_trades', 30),
            timeout_seconds=payload.get('auto_timeout_seconds', 600),
            scheduler_task_id=payload.get('__scheduler_task_id'),
            reconcile_only=payload.get('reconcile_only', False),
            claim_task_rewards=payload.get('claim_task_rewards', False)))

    _DEFAULT_BEHAVIOR_TREE_JOB_TYPES = tuple(
        definition.task_type
        for definition in list_fanxiu_data_annotation_task_cell_definitions()
        if definition.handler.__module__ == __name__
    )
