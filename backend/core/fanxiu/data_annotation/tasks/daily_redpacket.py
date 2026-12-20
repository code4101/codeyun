from __future__ import annotations

import base64
from io import BytesIO
import re
from statistics import median
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from PIL import Image

from backend.core.fanxiu.data_annotation.ocr_spatial import (
    find_text_matches,
    locate_text_box,
    query_spatial_ocr,
    select_text_match,
)
from backend.core.fanxiu.data_annotation.redpacket_state import (
    QMCH_REWARD_EVENT_KEY,
    classify_redpacket_runtime_snapshot,
    classify_redpacket_runtime_routes,
    read_current_redpacket_state,
    recover_redpacket_runtime_snapshot,
)
from backend.core.fanxiu.instrumentation.chat import (
    read_repeated_chat_phrase,
)
from backend.core.fanxiu.instrumentation.runtime_memory import FanxiuRuntimeMemoryError
from backend.core.fanxiu.client.mumu_control import keyevents_mumu_adb, text_mumu_adb


# 首杀奖励卡片仅显示“首杀【首领名】”，并不含“红包”或“奖赏”。
# 群聊标题与右上角定位入口不能替代卡片本身的文字锚点。
REDPACKET_OCR_PATTERN = re.compile(r"首杀|首领[累猎]杀|奖赏|第一|获赠|红包")
REDPACKET_HISTORY_PATTERN = re.compile(r"你领取了|领取了你的红包|已领取")
REDPACKET_SELF_CHECK_INTERVAL_SECONDS = 12 * 60 * 60


def redpacket_group_logo_point(badge: dict, template_badge: dict, template_logo: dict, window: dict) -> tuple[float, float] | None:
    """Translate the avatar; a clipped row is a scroll candidate, not an action.

    The badge can be visible at the window bottom while the avatar centre is
    still outside it. Return None so the caller re-observes after scrolling;
    never clamp the point onto the window edge or click outside the viewport.
    """
    x = float(badge["x"]) + float(template_logo["x"]) - float(template_badge["x"]) + float(template_logo["w"]) / 2
    y = float(badge["y"]) + float(template_logo["y"]) - float(template_badge["y"]) + float(template_logo["h"]) / 2
    if not (window["x"] <= x <= window["x"] + window["w"] and window["y"] <= y <= window["y"] + window["h"]):
        return None
    return x, y


def redpacket_card_has_icon(text_box: dict, icons: list[dict]) -> bool:
    """Require an envelope at the same height, to the left of the card text."""
    text_x = float(text_box["x"])
    text_y = float(text_box["y"]) + float(text_box["h"]) / 2
    return any(
        float(icon["x"]) + float(icon["w"]) <= text_x
        and text_x - (float(icon["x"]) + float(icon["w"])) <= 6 * float(icon["w"])
        and abs(text_y - (float(icon["y"]) + float(icon["h"]) / 2)) <= float(icon["h"]) / 2
        for icon in icons
    )


def prefer_colored_redpacket_icons(frame: str, icons: list[dict]) -> list[dict]:
    """Disambiguate active and faded copies of the same envelope template."""
    if len(icons) < 2:
        return icons
    with Image.open(BytesIO(base64.b64decode(frame.split(",", 1)[1]))) as source:
        rgb = source.convert("RGB")
    colored = []
    for box in icons:
        x, y, w, h = (float(box[key]) for key in ("x", "y", "w", "h"))
        crop = rgb.crop((round(x), round(y), round(x + w), round(y + h)))
        pixels = crop.tobytes()
        red_green = [red - green for red, green in zip(pixels[::3], pixels[1::3])]
        if red_green and median(red_green) >= 65:
            colored.append(box)
    return colored or icons


def _now() -> datetime:
    return datetime.now()


class DailyRedpacketTaskMixin:
    """执行由巡检调度、由当前画面独立授权的“日常_红包”领取闭环。"""

    # Runtime decides whether work exists; scenes and Shapes locate controls.
    # A missing badge/card is an observation failure, never proof of completion.
    # Completion requires fresh Runtime evidence; leave through annotated exits.

    def _prepare_daily_redpacket_world(self, context: Any, *, transition_timeout: float):
        """Unwind an interrupted chat input layer through formal GUI shapes."""

        _wait_scene_match = yield from context.wait_scene([390, 30, 332, 34], wait=5.0, required=False)
        (scene_id, _score, _frame) = (
            (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
            if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
        )
        if scene_id in {390, 30}:
            self._log(
                "action",
                f"日常_红包：从中断遗留 #{scene_id} 仅通过聊天背景 [返回] 退出",
            )
            landing = yield from self._return_daily_redpacket_group_to_list(
                context,
                transition_timeout=transition_timeout,
            )
            if int(landing.id or 0) == 34:
                return landing
        return (yield from context.go_scene(34))

    def _daily_redpacket_record_next_check(self, payload: dict[str, Any], message: str) -> str:
        interval_seconds = max(
            300,
            int(payload.get("interval_seconds") or REDPACKET_SELF_CHECK_INTERVAL_SECONDS),
        )
        next_time = (_now() + timedelta(seconds=interval_seconds)).strftime("%Y-%m-%d %H:%M:%S")
        task_id = str(payload.get("__scheduler_task_id") or "daily-redpacket")
        self._persist_scheduler_task_next_time(
            task_id,
            next_time,
        )
        self._log("success", f"日常_红包：{message}，下次 {next_time}")
        return next_time

    def _daily_redpacket_result(
        self,
        payload: dict[str, Any],
        message: str,
        *,
        opened_count: int = 0,
        current_scene: int = 34,
        unclaimable_uids: list[str] | None = None,
    ) -> dict[str, Any]:
        next_time = self._daily_redpacket_record_next_check(payload, message)
        return {
            "result": "success",
            "message": f"{message}，下次 {next_time}",
            "current_scene": int(current_scene),
            "opened_count": int(opened_count),
            "unclaimable_uids": list(unclaimable_uids or []),
        }

    @staticmethod
    def _daily_redpacket_runtime_candidates() -> dict[str, Any]:
        """Return fresh trigger facts without granting any GUI action."""

        current = read_current_redpacket_state()
        if (current.get("evidence_levels") or {}).get("structural"):
            return current
        return classify_redpacket_runtime_snapshot(
            recover_redpacket_runtime_snapshot()
        )

    def _daily_redpacket_require_fresh_uid_snapshot(self, *, phase: str) -> dict[str, Any]:
        snapshot = self._daily_redpacket_runtime_candidates()
        levels = snapshot.get("evidence_levels") or {}
        if not levels.get("structural") or not levels.get("semantic"):
            raise RuntimeError(
                f"日常_红包：{phase} Runtime 结构或语义不完整，拒绝以不新鲜事实继续："
                f"{snapshot.get('reason') or snapshot.get('trigger_reason') or 'unknown'}"
            )
        return {
            "uids": frozenset(str(uid) for uid in snapshot.get("pending_uids") or []),
            "pending_count": int(snapshot.get("pending_count") or 0),
            "snapshot": snapshot,
        }

    def _daily_redpacket_runtime_route_plan(self) -> dict[str, Any]:
        """Select the business route before either route performs a GUI action."""

        snapshot = self._daily_redpacket_runtime_candidates()
        plan = {
            **classify_redpacket_runtime_routes(snapshot),
            # Route and trigger must come from the same current snapshot.
            "trigger_ready": bool(snapshot.get("trigger_ready")),
        }
        if plan.get("status") != "ready":
            raise RuntimeError(
                "日常_红包：fresh Runtime 无法唯一分流，拒绝进入旧普通红包流程："
                f"{plan.get('reason') or 'unknown'}"
            )
        terminal_items = self._daily_qmch_terminal_items(snapshot)
        terminal_uids = {str(item["uid"]) for item in terminal_items}
        if plan.get("route") == QMCH_REWARD_EVENT_KEY:
            active_items = [
                item
                for item in plan.get("qmch_reward_items") or []
                if str(item.get("uid") or "") not in terminal_uids
            ]
            if not active_items:
                deferred_ordinary_uids = [
                    str(uid)
                    for uid in plan.get("deferred_ordinary_uids") or []
                    if str(uid).strip()
                ]
                if deferred_ordinary_uids:
                    return {
                        **plan,
                        "route": "ordinary_chat",
                        "uids": deferred_ordinary_uids,
                        "qmch_reward_items": [],
                        "terminal_qmch_items": terminal_items,
                        "deferred_ordinary_uids": [],
                    }
                return {
                    **plan,
                    "route": "qmch_reward_terminal",
                    "uids": sorted(terminal_uids),
                    "qmch_reward_items": terminal_items,
                }
            plan = {
                **plan,
                "uids": [str(item["uid"]) for item in active_items],
                "qmch_reward_items": active_items,
            }
        elif plan.get("route") == "none" and terminal_items:
            return {
                **plan,
                "route": "qmch_reward_terminal",
                "uids": sorted(terminal_uids),
                "qmch_reward_items": terminal_items,
            }
        return plan

    def _wait_daily_redpacket_runtime_route_plan(
        self,
        context: Any,
        *,
        timeout_seconds: float,
        poll_seconds: float,
    ):
        """Wait for chat-opened Runtime data without initializing it ourselves."""

        deadline = time.monotonic() + max(1.0, float(timeout_seconds))
        last_error: FanxiuRuntimeMemoryError | None = None
        while time.monotonic() < deadline:
            try:
                return self._daily_redpacket_runtime_route_plan()
            except FanxiuRuntimeMemoryError as exc:
                if exc.code != "data_not_loaded":
                    raise
                last_error = exc
            yield from context.wait_action_settle(poll_seconds)
        raise RuntimeError(
            "日常_红包：打开聊天后 Chat.ChatGroup 仍未自然加载，拒绝在分流未知时继续"
        ) from last_error

    @staticmethod
    def _daily_qmch_terminal_items(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
        """Return exact, fresh 9033 items whose claimed terminal is proven."""

        chat = (snapshot.get("sources") or {}).get("chat") or {}
        raw_items = [
            *(chat.get("special_event_items") or []),
            *(chat.get("items") or []),
            *(snapshot.get("items") or []),
        ]
        terminals: dict[str, dict[str, Any]] = {}
        for raw_item in raw_items:
            item = dict(raw_item) if isinstance(raw_item, dict) else {}
            uid = str(item.get("uid") or "").strip()
            reasons = {str(reason) for reason in item.get("exclusion_reasons") or []}
            if not (
                uid
                and item.get("id") == 5022
                and item.get("event_type") == 9033
                and item.get("event_key") == QMCH_REWARD_EVENT_KEY
                and item.get("channel") == 101
                and item.get("detail_loaded") is True
                and reasons.intersection({"server_rewarded", "detail_rewarded"})
            ):
                continue
            terminals[uid] = item
        return list(terminals.values())

    def _wait_daily_qmch_uid_terminal(
        self,
        context: Any,
        uid: str,
        *,
        timeout_seconds: float,
        poll_seconds: float,
    ):
        """Require a fresh same-UID rewarded terminal after the one-shot open."""

        deadline = time.monotonic() + max(1.0, float(timeout_seconds))
        while time.monotonic() < deadline:
            snapshot = self._daily_redpacket_runtime_candidates()
            levels = snapshot.get("evidence_levels") or {}
            if levels.get("structural") and levels.get("semantic"):
                terminal = next(
                    (
                        item
                        for item in self._daily_qmch_terminal_items(snapshot)
                        if str(item.get("uid") or "") == uid
                    ),
                    None,
                )
                if terminal is not None:
                    return terminal
            yield from context.wait_action_settle(poll_seconds)
        raise TimeoutError(
            f"日常_红包：鸿运福签打开后 fresh Runtime 未出现同 UID rewarded 终态：{uid}"
        )

    def _dispatch_daily_redpacket_runtime_route(
        self,
        context: Any,
        ctx: dict[str, Any],
        stop_event: Any,
        payload: dict[str, Any],
        route_plan: dict[str, Any],
    ):
        """Dispatch a non-ordinary route; missing business handlers fail closed."""

        route = str(route_plan.get("route") or "")
        if route != QMCH_REWARD_EVENT_KEY:
            raise RuntimeError(f"日常_红包：不支持的专用 Runtime route={route or 'unknown'}")
        handler = getattr(self, "_execute_daily_qmch_reward_route", None)
        if not callable(handler):
            raise RuntimeError(
                "日常_红包：识别到 9033/qmch_reward，专用福入口 handler 未配置；"
                "已硬禁止回落旧普通群聊红包流程"
            )
        return (yield from handler(
            context,
            ctx,
            stop_event,
            payload,
            route_plan,
        ))

    def _wait_daily_qmch_activity_row(
        self,
        context: Any,
        ctx: dict[str, Any],
        *,
        timeout_seconds: float,
        poll_seconds: float,
        anchors: list[str] | None = None,
        max_scrolls: int = 8,
    ):
        """Find the exact activity row from either persisted list position.

        Search towards the start first, then towards the end. Each direction
        has a bounded scroll count; the scene-transition timeout applies to
        each observation, rather than prematurely truncating the whole search.
        """

        image = (ctx.get("images") or {}).get(332)
        window = self._find_shape(image, "窗口") if isinstance(image, dict) else None
        if not isinstance(image, dict) or not isinstance(window, dict):
            raise RuntimeError("日常_红包：缺少 #332[窗口]，无法局部定位鸿运福签")
        window_box = self._box(window, image)
        last_text = ""
        for direction in ("up", "down"):
            for scroll_count in range(max(0, int(max_scrolls)) + 1):
                observed = yield from context.wait_scene(
                    [332], wait=timeout_seconds, label="鸿运福签：确认活动列表搜索现场",
                )
                frame = observed.frame_data_url
                cached = self._shared_spatial_ocr_result(ctx, frame)
                spatial = query_spatial_ocr(cached.get("tokens") or [], window_box)
                tokens = spatial.get("tokens") if isinstance(spatial.get("tokens"), list) else []
                last_text = "".join(str(token.get("text") or "") for token in tokens)
                for anchor in list(anchors or ("鸿运福签",)):
                    match = select_text_match(find_text_matches(tokens, anchor), anchor)
                    if match is not None:
                        return frame, match
                if scroll_count >= max(0, int(max_scrolls)):
                    break
                changed = yield from context.scroll_shape_content(
                    332, "窗口", direction=direction, unchanged_confirmations=2,
                )
                if not changed:
                    break
                yield from context.wait_action_settle(poll_seconds)
        raise TimeoutError(
            "日常_红包：#332[窗口] 未唯一对齐到 Runtime 指定聊天行，"
            f"anchors={list(anchors or ())}，OCR={last_text[:200]}"
        )

    def _execute_daily_qmch_reward_route(
        self,
        context: Any,
        ctx: dict[str, Any],
        stop_event: Any,
        payload: dict[str, Any],
        route_plan: dict[str, Any],
    ):
        """Enter the exact 9033/5022 activity chat without using ordinary claims."""

        del stop_event
        uids = [str(uid) for uid in route_plan.get("uids") or [] if str(uid)]
        if len(uids) != 1:
            raise RuntimeError(f"日常_红包：qmch_reward 要求唯一 fresh UID，实际={uids}")
        uid = uids[0]
        channel = int(route_plan.get("channel") or 0)
        sub_id = int(route_plan.get("sub_id") or 0)
        if channel != 101 or sub_id <= 0:
            raise RuntimeError(
                f"日常_红包：qmch_reward route 非法，channel={channel}, sub_id={sub_id}"
            )
        transition_timeout = max(3.0, float(payload.get("transition_timeout_seconds") or 15.0))
        poll_seconds = max(0.2, float(payload.get("poll_seconds") or 0.8))

        # 9033/5022/channel=101 is already the dedicated activity-channel
        # contract proven by the fresh route plan above.  The GUI target is
        # therefore #332[活动] by business identity; consulting the optional
        # DBMgr.ChatGroup table again only duplicates that fact and breaks on
        # clients where the config table has not been naturally materialized.
        tab_label = "活动"
        phrase_fact = read_repeated_chat_phrase(channel, sub_id)
        phrase = str(phrase_fact.get("phrase") or "").strip()
        if not phrase_fact.get("ready") or not phrase:
            raise RuntimeError(
                "日常_红包：当前活动频道 Runtime 未形成唯一重复话术，拒绝发送："
                f"{phrase_fact.get('reason') or 'unknown'}"
            )
        # World auto-battle can temporarily replace the whole HUD with a
        # cinematic frame.  Require a fresh #34 identity before clicking the
        # annotated chat action.  Do not image-match the chat icon itself here:
        # its unread/red-packet corner badge is dynamic and can make the action
        # Shape score low even though the stable world HUD is fully available.
        entry_timeout = max(
            transition_timeout,
            float(payload.get("redpacket_confirm_seconds") or 60.0),
        )
        yield from context.wait_scene(
            [34],
            wait=entry_timeout,
            label="鸿运福签：等待世界战斗过场结束并确认世界页",
        )
        landing = yield from context.click_shape_center_then_scene(
            34,
            "聊天",
            332,
            333,
            timeout=transition_timeout,
            label="鸿运福签：等待聊天容器",
        )
        if int(landing.id or 0) == 333:
            yield from context.click_shape_center_then_scene(
                333,
                "聊天",
                332,
                timeout=transition_timeout,
                label="鸿运福签：从通讯录切回聊天页",
            )
        yield from context.click_shape_center_then_scene(
            332,
            tab_label,
            332,
            timeout=transition_timeout,
            label="鸿运福签：幂等切到活动消息",
        )
        _frame, row = yield from self._wait_daily_qmch_activity_row(
            context,
            ctx,
            timeout_seconds=transition_timeout,
            poll_seconds=poll_seconds,
            # 列表行身份与发送话术是两个正交真值。祝贺话术会出现在多个
            # 活动预览中，不能用作会话行定位；专用活动标题才是唯一入口。
            anchors=["鸿运福签"],
        )
        context.click_frame_point(332, float(row.x + row.w / 2), float(row.y + row.h / 2))
        # A previous input may survive a failed attempt. The populated editor
        # is the same chat container; the dedicated title below proves route.
        chat_view = yield from context.wait_scene(
            [30, 390],
            wait=transition_timeout,
            label="鸿运福签：等待活动聊天页",
        )
        yield from context.wait_shape(
            chat_view.scene_id,
            context.shape(673, "鸿运福签"),
            timeout=max(60.0, transition_timeout),
            label="鸿运福签：确认专用活动聊天身份",
        )
        # Entering the exact activity chat naturally materializes its detail.
        # Re-read the same UID before sending: a previous attempt may already
        # have completed the claim even if the world-level snapshot still
        # exposed only the active summary.  This is the idempotency boundary
        # that prevents repeated phrase sends and repeated result overlays.
        entered_snapshot = self._daily_redpacket_runtime_candidates()
        entered_terminal = next(
            (
                item
                for item in self._daily_qmch_terminal_items(entered_snapshot)
                if str(item.get("uid") or "") == uid
            ),
            None,
        )
        if entered_terminal is not None:
            return_view = yield from self._return_daily_redpacket_group_to_list(
                context,
                transition_timeout=transition_timeout,
            )
            return_scene = int(return_view.id or 0)
            if return_scene == 332:
                yield from self._close_daily_redpacket_chat_to_world(
                    context,
                    transition_timeout=transition_timeout,
                )
            elif return_scene != 34:
                yield from context.go_scene(34)
            return self._daily_redpacket_result(
                payload,
                f"鸿运福签 UID={uid} 进入频道后确认已 rewarded，幂等零发送",
                opened_count=0,
                current_scene=34,
            )
        self._log(
            "success",
            f"鸿运福签：已按 fresh route channel={channel}, sub_id={sub_id} 进入活动聊天 #30",
        )
        # Runtime 已经给出当前活动频道的唯一话术；GUI 只负责进入对应聊天、
        # 输入、发送和领取。输入框可能保留上次中断的话术，因此先用现有
        # 文本编辑原语幂等清空；禁止再依赖复制图标或“输入框必须为空”。
        context.click_shape_center(673, "输入框空态")
        yield from context.wait_action_settle(0.5)
        keyevents_mumu_adb([
            "KEYCODE_MOVE_END",
            *["KEYCODE_DEL" for _ in range(64)],
        ])
        yield from context.wait_action_settle(0.25)
        # MuMu can apply the native editor text before its CLI returns. Give
        # this single input the full transport budget; never replay a timeout.
        text_mumu_adb(phrase, timeout_s=30)
        yield from context.wait_action_settle(0.5)
        # 输入法打开时，第一次点击发送热区只收起输入层；其后真正的
        # 发送按钮属于 #390 输入完成态，#673 仅提供活动控件参考。
        context.click_shape_center_fast(673, "发送")
        yield from context.wait_action_settle(0.8)
        # Runtime 是当前频道唯一话术的权威来源；输入框会被遮挡并横向滚动，
        # 不得用局部 OCR 反向否定 Runtime，也不建立第二套话术真值。
        yield from context.wait_click_then_shape(
            390,
            "发送",
            397,
            "开",
            timeout=transition_timeout,
            max_clicks=1,
            label="鸿运福签：发送一次并等待真实开包弹窗",
        )

        # Sending can race with a claim performed elsewhere.  Re-check the
        # passive same-UID fact before authorizing the irreversible open.
        pre_open_snapshot = self._daily_redpacket_runtime_candidates()
        already_terminal = next(
            (
                item
                for item in self._daily_qmch_terminal_items(pre_open_snapshot)
                if str(item.get("uid") or "") == uid
            ),
            None,
        )
        opened_count = 0
        if already_terminal is None:
            yield from context.wait_click(397, "开", timeout=transition_timeout)
            opened_count = 1
            yield from context.wait_action_settle(poll_seconds)
            yield from self._wait_daily_qmch_uid_terminal(
                context,
                uid,
                timeout_seconds=transition_timeout,
                poll_seconds=poll_seconds,
            )
        # The same-UID rewarded fact above is the irreversible business
        # postcondition.  Do not keep clicking through the group/chat stack
        # after success: that creates no business value and can hit a message
        # context menu.  Only close the reward-detail overlay that this attempt
        # itself opened, then finish in the activity chat.
        detail_close_error = ""
        final_scene = 30
        if opened_count:
            try:
                context.click_shape_center(672, "弹窗外背景", x_ratio=0.1)
                yield from context.wait_scene(
                    [30],
                    wait=transition_timeout,
                    label="鸿运福签：关闭奖励详情回到活动聊天",
                )
            except Exception as exc:
                detail_close_error = f"{type(exc).__name__}: {exc}"
                final_scene = 672
                self._log(
                    "warning",
                    (
                        f"日常_红包：鸿运福签 UID={uid} 已确认 rewarded；"
                        f"奖励详情关闭失败但不回滚业务成功，保留当前现场：{detail_close_error}"
                    ),
                )
        message = f"鸿运福签 UID={uid} 已确认 rewarded 终态"
        if detail_close_error:
            message += "；奖励详情未关闭，已保留当前现场"
        else:
            message += "；已停在活动聊天，不再执行群聊离场点击"
        return self._daily_redpacket_result(
            payload,
            message,
            opened_count=opened_count,
            current_scene=final_scene,
        )

    def _daily_redpacket_verify_uid_postcondition(
        self,
        before: dict[str, Any],
        *,
        phase: str,
        legal_unclaimable: bool = False,
        require_reduction: bool = False,
    ) -> dict[str, Any]:
        after = self._daily_redpacket_require_fresh_uid_snapshot(phase=f"{phase}后")
        before_uids = set(before.get("uids") or ())
        after_uids = set(after.get("uids") or ())
        removed = sorted(before_uids - after_uids)
        added = sorted(after_uids - before_uids)
        if require_reduction and not removed:
            raise RuntimeError(
                f"日常_红包：{phase}后 fresh Runtime UID 集合未减少，拒绝假成功："
                f"before={sorted(before_uids)}, after={sorted(after_uids)}"
            )
        outcome = (
            "legal_unclaimable"
            if legal_unclaimable
            else "reduced"
            if removed
            else "unchanged"
        )
        self._log(
            "diagnostic",
            (
                f"日常_红包：{phase} Runtime 后验={outcome}，"
                f"removed={removed}，added={added}，pending={after['pending_count']}"
            ),
        )
        return {**after, "removed_uids": removed, "added_uids": added, "outcome": outcome}

    def _daily_redpacket_ocr_targets(
        self,
        context: Any,
        image: dict[str, Any],
        frame: str,
    ) -> list[dict[str, Any]]:
        window = self._find_shape(image, "窗口")
        if not isinstance(window, dict):
            raise RuntimeError("日常_红包：#30 缺少 [窗口] 标注")
        window_box = self._box(window, image)
        cached = self._shared_spatial_ocr_result(context.ctx, frame)
        spatial = query_spatial_ocr(cached.get("tokens") or [], window_box)
        tokens = spatial.get("tokens") if isinstance(spatial.get("tokens"), list) else []
        fragments = [
            fragment
            for fragment in spatial.get("fragments") or []
            if isinstance(fragment, dict)
        ]
        if not any(REDPACKET_OCR_PATTERN.search(str(row.get("text") or "")) for row in fragments):
            return []
        matched_icons = context.shape_matches(
            30, "窗口/红包卡片福袋", frame_data_url=frame, require_unique=False,
        ) or {}
        threshold = float(matched_icons.get("selection_threshold") or 80)
        icons = [
            item["box"] for item in matched_icons.get("matches", [])
            if float(item.get("crop_similarity") or item.get("similarity") or 0) >= threshold
        ]
        icons = prefer_colored_redpacket_icons(frame, icons)
        matches: list[dict[str, Any]] = []
        for fragment in fragments:
            line_text = str(fragment.get("text") or "")
            matched = REDPACKET_OCR_PATTERN.search(line_text)
            if matched is None or REDPACKET_HISTORY_PATTERN.search(line_text):
                continue
            parent_line_id = fragment.get("parent_line_id")
            line_tokens = [
                token
                for token in tokens
                if parent_line_id is None or str(token.get("parent_line_id")) == str(parent_line_id)
            ]
            target_box = locate_text_box(line_tokens, matched.group(0))
            if target_box is None or not redpacket_card_has_icon(target_box, icons):
                continue
            target_center_x = float(target_box["x"]) + float(target_box["w"]) / 2
            target_center_y = float(target_box["y"]) + float(target_box["h"]) / 2
            target_height = max(1.0, float(target_box["h"]))
            claimed_nearby = any(
                "已领取" in str(candidate.get("text") or "")
                and 0.0
                <= (
                    float(candidate.get("y") or 0)
                    + float(candidate.get("h") or 0) / 2
                    - target_center_y
                )
                <= max(120.0, target_height * 3.0)
                and abs(
                    float(candidate.get("x") or 0)
                    + float(candidate.get("w") or 0) / 2
                    - target_center_x
                )
                <= 320.0
                for candidate in fragments
            )
            if claimed_nearby:
                continue
            matches.append({
                "matched_text": matched.group(0),
                "line_text": line_text,
                "box": target_box,
                "x": target_center_x,
                "y": target_center_y,
            })

        return sorted(matches, key=lambda item: (float(item["y"]), float(item["x"])))

    @staticmethod
    def _select_daily_redpacket_ocr_target(matches: list[dict[str, Any]]) -> dict[str, Any] | None:
        if not matches:
            return None
        return max(matches, key=lambda item: (float(item["y"]), float(item["x"])))

    def _daily_redpacket_card_click_point(
        self,
        image: dict[str, Any],
        target: dict[str, Any],
    ) -> tuple[float, float]:
        """Map a text anchor to the clickable red-envelope lane on its card."""

        window = self._find_shape(image, "窗口")
        if not isinstance(window, dict):
            raise RuntimeError("日常_红包：#30 缺少 [窗口] 标注")
        window_box = self._box(window, image)
        # Red-packet messages use a stable card layout: the envelope button is
        # 35% across the chat window, while OCR text is farther to the right.
        # Keep the OCR-derived y so wrapped and vertically moving cards still
        # click their own row.
        click_x = float(window_box["x"]) + float(window_box["w"]) * 0.35
        click_y = float(target["y"])
        return click_x, click_y

    def _daily_redpacket_card_click_points(
        self,
        image: dict[str, Any],
        target: dict[str, Any],
    ) -> list[tuple[float, float]]:
        """Return safe hotspots within one red-packet card, in preferred order."""

        window = self._find_shape(image, "窗口")
        if not isinstance(window, dict):
            raise RuntimeError("日常_红包：#30 缺少 [窗口] 标注")
        window_box = self._box(window, image)
        y = float(target["y"])
        candidates = [
            self._daily_redpacket_card_click_point(image, target),
            (
                float(window_box["x"]) + float(window_box["w"]) * 0.62,
                y,
            ),
            (float(target["x"]), y),
        ]
        unique: list[tuple[float, float]] = []
        for point in candidates:
            if not any(abs(point[0] - old[0]) < 2.0 and abs(point[1] - old[1]) < 2.0 for old in unique):
                unique.append(point)
        return unique

    def _wait_daily_redpacket_ocr_targets(
        self,
        context: Any,
        ctx: dict[str, Any],
        *,
        timeout_seconds: float,
        poll_seconds: float,
    ):
        image = (ctx.get("images") or {}).get(30)
        if not isinstance(image, dict):
            raise RuntimeError("日常_红包：缺少 #30 标注")
        deadline = time.monotonic() + max(1.0, float(timeout_seconds))
        last_text = ""
        previous_target: dict[str, Any] | None = None
        probe_logged = False
        while time.monotonic() < deadline:
            frame = context.cur_frame(update=True)
            matches = self._daily_redpacket_ocr_targets(context, image, frame)
            if not probe_logged:
                self._log("diagnostic", f"日常_红包：卡片首帧候选={len(matches)}，窗口参考={image.get('width')}x{image.get('height')}")
                probe_logged = True
            target = self._select_daily_redpacket_ocr_target(matches)
            # The selected card must survive two observations. Other rows can
            # change independently, and OCR box centers jitter on a still card.
            if (
                target is not None
                and previous_target is not None
                and target["line_text"] == previous_target["line_text"]
                and abs(target["x"] - previous_target["x"]) <= 6
                and abs(target["y"] - previous_target["y"]) <= 6
            ):
                return frame, matches
            previous_target = target
            cached = ctx.get("_ocr_tokens_cache") if isinstance(ctx.get("_ocr_tokens_cache"), dict) else {}
            last_text = "".join(str(token.get("text") or "") for token in cached.get("tokens") or [])
            yield from context.wait_action_settle(poll_seconds)
        raise TimeoutError(f"日常_红包：#30[窗口] 未找到 {REDPACKET_OCR_PATTERN.pattern}，OCR={last_text[:160]}")

    def enter_daily_redpacket_group(
        self, context: Any, *, max_scrolls: int = 12, settle_seconds: float = 0.8,
    ) -> Any:
        """在 #332 群列表按红包图像找群，点击相对定位的群头像。

        Runtime 不参与列表行定位；同一发送者/消息可能出现在多个群。
        角标仅定位头像，头像与角标的位移来自资产，滚动后重新匹配。
        多个红包图标均为合法候选，按从上到下逐群处理。
        """
        yield from context.wait_scene([332], wait=5.0)
        badge_shape = context.shape(332, "窗口/检索区域/红包图标")
        logo_shape = context.shape(332, "窗口/群头像")
        window = context.shape(332, "窗口")
        badge_template = badge_shape.box()
        logo_template = logo_shape.box()
        for scroll_index in range(max(0, int(max_scrolls)) + 1):
            matched = context.shape_matches(332, badge_shape, require_unique=False)
            selection_threshold = float((matched or {}).get("selection_threshold") or 80)
            candidates = [
                item for item in (matched or {}).get("matches", [])
                if float(item.get("crop_similarity") or item.get("similarity") or 0)
                >= selection_threshold
            ]
            for candidate in sorted(candidates, key=lambda item: float(item["box"]["y"])):
                badge = candidate["box"]
                point = redpacket_group_logo_point(badge, badge_template, logo_template, window.box())
                if point is None:
                    self._log("detail", f"日常_红包：红包行头像中心被窗口裁切，滚动后重新匹配，scroll={scroll_index}")
                    continue
                x, y = point
                context.click_frame_point(332, x, y)
                self._log("action", f"日常_红包：红包图像 {candidate['similarity']}% → 群头像，scroll={scroll_index}")
                yield from context.wait_scene([30], wait=15.0)
                return {"x": x, "y": y, "scroll_index": scroll_index}
            if scroll_index == max(0, int(max_scrolls)):
                break
            changed = yield from context.scroll_shape_content(
                window, direction="down", unchanged_confirmations=2,
            )
            if not changed:
                break
            yield from context.wait_action_settle(settle_seconds)
        return None

    def _claim_daily_redpackets(
        self,
        context: Any,
        *,
        transition_timeout: float,
        max_open_count: int,
        current: Any | None = None,
    ):
        if current is None:
            current = yield from context.wait_scene(
                [397,
                399],
                wait=transition_timeout,
                label="日常_红包：等待开红包或已领完状态",
            )
        opened_count = 0
        while int(current.id or 0) == 397:
            if opened_count >= max(1, int(max_open_count)):
                raise RuntimeError(f"日常_红包：已打开 {opened_count} 个红包仍未进入 #399，停止避免无限循环")
            yield from context.wait_click(397, "开", timeout=transition_timeout)
            if all(
                hasattr(context, name)
                for name in ("wait_action_settle", "cur_frame", "ocr_text")
            ):
                # The quota toast is short-lived and the UI immediately falls
                # back to the chat page. Capture the frame before waiting for
                # result scenes, otherwise it is indistinguishable from an
                # unknown transition.
                # Capture in the same tick as the click: yielding a settle
                # step also incurs the scheduler tick delay and can miss the
                # short-lived quota toast entirely.
                quota_frame = context.cur_frame(update=True)
                quota_text = re.sub(r"\s+", "", context.ocr_text(quota_frame))
                if "领取次数不足" in quota_text:
                    attrs = getattr(context, "attrs", None)
                    if isinstance(attrs, dict):
                        attrs["daily_redpacket_quota_exhausted"] = True
                    self._log("success", "日常_红包：今日领取次数不足，停止继续开启红包")
                    return opened_count
            result_view = yield from context.wait_scene(
                [398,
                399,
                672,
                30],
                wait=transition_timeout,
                label="日常_红包：等待红包结果",
            )
            if int(result_view.id or 0) == 672:
                yield from self._dismiss_daily_redpacket_sold_out(
                    context,
                    transition_timeout=transition_timeout,
                )
                self._log(
                    "success",
                    "日常_红包：打开队列期间遇到已抢光红包，已关闭结果并返回当前群聊",
                )
                return opened_count
            if int(result_view.id or 0) not in {398, 399}:
                if int(result_view.id or 0) == 30:
                    # An expired final packet closes directly to chat. Only
                    # fresh complete UID facts can prove this terminal path;
                    # the chat scene itself is not a claim receipt.
                    after_runtime = self._daily_redpacket_require_fresh_uid_snapshot(
                        phase="开包直接返回群聊后的候选复核"
                    )
                    if not after_runtime["uids"]:
                        self._log(
                            "success",
                            "日常_红包：已返回群聊，fresh Runtime 确认无待处理候选；"
                            "本次未显示领取结果，不增加领取计数",
                        )
                        return opened_count
                raise RuntimeError(
                    f"日常_红包：开包后落到 #{result_view.id}，未确认领取结果，停止后续点击"
                )
            opened_count += 1
            if int(result_view.id or 0) == 399:
                current = result_view
                break
            yield from context.wait_click(398, "下一个", timeout=transition_timeout)
            current = yield from context.wait_scene(
                [397,
                399],
                wait=transition_timeout,
                label="日常_红包：等待下一个红包",
            )
        if int(current.id or 0) != 399:
            raise RuntimeError(f"日常_红包：领取循环意外停在 #{current.id if current is not None else 'unknown'}")
        yield from context.wait_click(399, "返回", timeout=transition_timeout)
        yield from context.wait_scene(
            [30],
            wait=transition_timeout,
            label="日常_红包：领取完成后返回群聊 #30",
        )
        return opened_count

    def _dismiss_daily_redpacket_sold_out(self, context: Any, *, transition_timeout: float):
        """Consume #672 only inside the card-click transaction."""

        return (yield from context.click_shape_center_then_scene(
            672,
            "弹窗外背景",
            30,
            timeout=transition_timeout,
            label="日常_红包：关闭已抢光结果并返回当前群聊",
        ))

    def _exit_daily_redpacket_group_to_world(self, context: Any, *, transition_timeout: float):
        """Exit the verified #30 -> #332 -> #34 chat stack explicitly."""

        yield from self._return_daily_redpacket_group_to_list(
            context,
            transition_timeout=transition_timeout,
        )
        yield from self._close_daily_redpacket_chat_to_world(
            context,
            transition_timeout=transition_timeout,
        )

    def _close_daily_redpacket_chat_to_world(self, context: Any, *, transition_timeout: float):
        """Close #332 using only its annotated semantic return action."""

        try:
            return (yield from context.click_shape_center_then_scene(
                332,
                "返回",
                34,
                timeout=transition_timeout,
            ))
        except TimeoutError:
            _wait_scene_match = yield from context.wait_scene([332, 34], wait=5.0, required=False)
            (scene_id, _score, _frame) = (
                (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
                if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
            )
            if scene_id == 34:
                return (yield from context.wait_scene(
                    [34],
                    wait=1.0,
                    label="日常_红包：确认聊天返回已生效",
                ))
            # No reliable background Shape exists here.  Preserve the live
            # page instead of guessing a coordinate inside the chat surface.
            raise

    def _return_daily_redpacket_group_to_list(self, context: Any, *, transition_timeout: float):
        try:
            return (yield from context.click_shape_center_then_scene(
                30,
                "返回",
                [332, 20, 34],
                timeout=transition_timeout,
            ))
        except TimeoutError:
            _wait_scene_match = yield from context.wait_scene([30, 332, 20, 34], wait=5.0, required=False)
            (scene_id, _score, _frame) = (
                (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
                if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
            )
            if scene_id in {332, 20, 34}:
                return (yield from context.wait_scene(
                    [332,
                    20,
                    34],
                    wait=1.0,
                    label="日常_红包：确认群聊返回已生效",
                ))
            # A failed annotated return does not authorize a second guessed
            # click.  In particular, clicking the dimmed/chat area can open a
            # message context menu and make cleanup less recoverable.
            raise

    def inspect_daily_redpacket_cards(self, context: Any) -> dict[str, Any]:
        """Inspect the current chat card using the production detector, without clicking."""
        frame = context.cur_frame(update=True)
        image = context.view(30).raw
        targets = self._daily_redpacket_ocr_targets(context, image, frame)
        return {"targets": targets, "click_points": [self._daily_redpacket_card_click_points(image, target) for target in targets]}

    def process_current_daily_redpacket_group(
        self,
        context: Any,
        *,
        transition_timeout: float,
        poll_seconds: float,
        max_open_count: int,
        max_locator_clicks: int = 5,
    ):
        ctx = context.ctx
        # 局部研发入口：从当前 #30 开始，只处理当前群，完成后仍停在 #30。
        # 列表红包图像只授权进群，群内卡片必须重新识别。
        # #30 右上角的 [红包] 是游戏提供的待领红包定位入口，不是红包
        # 卡片本身。群聊可能停在任意历史消息；先确认 #30 并点击可见定位入口，
        # 再读取当前卡片，未命中时有界重试，直到卡片 OCR 连续两帧
        # 稳定出现。禁止把 #30 参考帧中的卡片坐标当作探针硬点。
        yield from context.wait_scene(
            [30],
            wait=transition_timeout,
            label="日常_红包：等待群聊 #30",
        )
        before_runtime = self._daily_redpacket_require_fresh_uid_snapshot(
            phase="进入当前群事务前"
        )
        locator = context.shape_matches(30, "红包")
        if locator and locator.get("matched"):
            # 表头 [红包] 定位入口只证明本群仍有待领入口，本身不是领取凭证。
            # 点击后若在新帧上重复确认失败，不能中断整个群事务：
            # 结论由下方卡片 OCR + Runtime UID 后验给出。
            try:
                yield from context.wait_click(30, "红包", timeout=transition_timeout)
                yield from context.wait_action_settle(poll_seconds)
            except RuntimeError as exc:
                if "超时" not in str(exc):
                    raise
                self._log(
                    "warning",
                    (
                        f"日常_红包：#30 待领定位入口点击未完成（{exc}），"
                        "改为直接以当前群聊卡片 OCR 继续"
                    ),
                )
        else:
            # Full-frame OCR can miss the small 福 glyph. The exact existing
            # ROI preserves the same visual identity and a fresh click point.
            frame = context.cur_frame(update=True)
            if context.find_ocr_text(30, '福', in_shapes=['红包'], crop=True,
                    padding=0, frame_data_url=frame, match_mode='exact') is not None:
                context.click_ocr_text(30, '福', in_shapes=['红包'], crop=True,
                    padding=0, frame_data_url=frame, match_mode='exact')
                self._log('action', '日常_红包：入口局部OCR识别福字并定位')
                yield from context.wait_action_settle(poll_seconds)
        targets: list[dict[str, Any]] = []
        # Two fresh OCR frames plus the settle interval must fit before
        # falling back to the locator. A 3s cold probe can time out after
        # finding the first valid card, falsely treating it as absent.
        short_probe_timeout = max(3.0, min(8.0, float(transition_timeout)))
        for locator_attempt in range(max(0, int(max_locator_clicks)) + 1):
            try:
                _frame, targets = yield from self._wait_daily_redpacket_ocr_targets(
                    context,
                    ctx,
                    timeout_seconds=(
                        short_probe_timeout
                        if locator_attempt < max(0, int(max_locator_clicks))
                        else transition_timeout
                    ),
                    poll_seconds=poll_seconds,
                )
                break
            except TimeoutError:
                if locator_attempt >= max(0, int(max_locator_clicks)):
                    self._daily_redpacket_verify_uid_postcondition(
                        before_runtime, phase="红包定位耗尽", require_reduction=True,
                    )
                    return 0, False
                try:
                    # Locator visibility only authorizes locating a card. Its
                    # absence cannot negate the provider's pending UID set.
                    yield from context.wait_shape(
                        30,
                        "红包",
                        timeout=transition_timeout,
                        label="日常_红包：确认右上红包定位入口仍存在",
                    )
                except TimeoutError:
                    frame = context.cur_frame(update=True)
                    if context.find_ocr_text(30, '福', in_shapes=['红包'], crop=True,
                            padding=0, frame_data_url=frame, match_mode='exact') is not None:
                        context.click_ocr_text(30, '福', in_shapes=['红包'], crop=True,
                            padding=0, frame_data_url=frame, match_mode='exact')
                        self._log('action', '日常_红包：入口局部OCR复核福字并定位')
                        yield from context.wait_action_settle(poll_seconds)
                        continue
                    self._daily_redpacket_verify_uid_postcondition(
                        before_runtime, phase="未识别到红包卡片或定位入口", require_reduction=True,
                    )
                    return 0, False
                context.click_shape_center(30, "红包")
                self._log(
                    "action",
                    (
                        "日常_红包：当前 #30 窗口未见红包卡片，"
                        f"点击右上红包定位入口 {locator_attempt + 1}/{max(1, int(max_locator_clicks))}"
                    ),
                )
                yield from context.wait_action_settle(poll_seconds)
        target = self._select_daily_redpacket_ocr_target(targets)
        if target is None:
            return 0, False
        image = (ctx.get("images") or {}).get(30)
        if not isinstance(image, dict):
            raise RuntimeError("日常_红包：缺少 #30 标注")
        click_points = self._daily_redpacket_card_click_points(image, target)
        attempt_timeout = max(3.0, float(transition_timeout) / len(click_points))
        current = None
        for attempt, (click_x, click_y) in enumerate(click_points, start=1):
            # Every retry is a new action. Re-observe the current #30 card and
            # refuse to reuse a stale OCR hotspot from the previous click.
            if attempt > 1:
                try:
                    _fresh_frame, fresh_targets = yield from self._wait_daily_redpacket_ocr_targets(
                        context,
                        ctx,
                        timeout_seconds=attempt_timeout,
                        poll_seconds=poll_seconds,
                    )
                except TimeoutError:
                    return 0, False
                target = self._select_daily_redpacket_ocr_target(fresh_targets)
                if target is None:
                    return 0, False
                click_points = self._daily_redpacket_card_click_points(image, target)
                click_x, click_y = click_points[min(attempt - 1, len(click_points) - 1)]
            context.click_frame_point(30, click_x, click_y)
            self._log(
                "action",
                (
                    f"日常_红包：#30[窗口] 找到 {len(targets)} 个未领取 OCR 候选，"
                    f"按最新的“{target['matched_text']}”点击同卡片热区 "
                    f"{attempt}/{len(click_points)} ({click_x:.1f},{click_y:.1f})"
                ),
            )
            try:
                current = yield from context.wait_scene(
                    [397,
                    399,
                    672],
                    wait=attempt_timeout,
                    label="日常_红包：等待开红包、已领完或已抢光状态",
                )
            except TimeoutError:
                current = None
            else:
                if int(current.id or 0) in {397, 399, 672}:
                    break
                # wait_scene 的 Layer 1/2 兜底会把列表外场景作为 SceneMatch 返回：
                # 实测热区点击没生效时这里会带回仍停在的 #30。它不是开包结果，
                # 直接交给领取循环会抛「领取循环意外停在 #30」并把 GUI 留在群聊，
                # 所以按“本次点击未生效”处理，换下一个热区继续。
                current = None
            _wait_scene_match = yield from context.wait_scene([30], wait=5.0, required=False)
            (scene_id, _score, _frame) = (
                (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
                if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
            )
            if scene_id != 30:
                return 0, False
        if current is None:
            self._daily_redpacket_verify_uid_postcondition(
                before_runtime, phase="红包卡片三处热区均无响应", require_reduction=True,
            )
            return 0, False
        if int(current.id or 0) == 672:
            yield from self._dismiss_daily_redpacket_sold_out(
                context,
                transition_timeout=transition_timeout,
            )
            self._log(
                "success",
                "日常_红包：当前传音群红包已抢光（页面可领数为 0），继续检查其他群",
            )
            self._daily_redpacket_verify_uid_postcondition(
                before_runtime,
                phase="#672 已抢光并回到 #30",
                legal_unclaimable=True,
            )
            return 0, False
        opened_count = yield from self._claim_daily_redpackets(
            context,
            transition_timeout=transition_timeout,
            max_open_count=max_open_count,
            current=current,
        )
        self._daily_redpacket_verify_uid_postcondition(
            before_runtime,
            phase="红包领取并回到 #30",
            require_reduction=opened_count > 0,
        )
        return opened_count, True

    def _execute_daily_redpacket_task(
        self,
        ctx: dict[str, Any],
        stop_event: Any,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = dict(payload or {})
        asset_tree_path = ctx.get("asset_tree_path")
        if not isinstance(asset_tree_path, Path):
            raise RuntimeError("日常_红包：缺少资产树路径")
        context = self._behavior_tree_context(ctx, asset_tree_path, stop_event=stop_event)
        transition_timeout = max(3.0, float(payload.get("transition_timeout_seconds") or 15.0))
        # Job 可从上一作业的灵脉/论道页启动；先取得真实世界入口，不能
        # 在非世界页跳过红包雨后借用普通红包空队列宣称整项完成。
        initial = yield from context.wait_scene([887, 34], wait=5.0, required=False)
        if initial is None or initial.scene_id != 887:
            yield from self._prepare_daily_redpacket_world(context, transition_timeout=transition_timeout)
        from .festival_redpacket_rain import claim_visible_festival_redpacket_rain
        rain = yield from claim_visible_festival_redpacket_rain(context)
        if rain is not None:
            self._log('success', f'鸿运红包雨：{rain}')
        from ..festival_rain_state import inspect_festival_rain_game_state
        if inspect_festival_rain_game_state().get('due_task_ids'):
            raise RuntimeError('红包雨活动仍在窗口内且未参与，不能以普通红包空队列作为完成')
        poll_seconds = max(0.2, float(payload.get("poll_seconds") or 0.8))
        # Real group lists can place the alliance row after nine upward
        # swipes. Keep enough headroom while preserving the existing hard cap.
        max_scrolls = max(0, min(20, int(payload.get("max_group_scrolls") or 12)))
        # A single group can legitimately accumulate well over 20 packets.
        # Keep a hard bound for unattended execution, but do not abort a
        # healthy #397 -> #398 -> #397 progress loop at the old low default.
        max_open_count = max(1, min(100, int(payload.get("max_open_count") or 100)))
        max_group_count = max(1, min(100, int(payload.get("max_group_count") or 50)))
        max_locator_clicks = max(1, min(20, int(payload.get("max_locator_clicks") or 5)))
        # Runtime is the authority for packet identity and route selection.
        # The 9033 QMCH entry uses a dedicated ``福`` surface and must be
        # dispatched before #395/#332 or any ordinary group/card action.
        route_plan: dict[str, Any] | None
        try:
            route_plan = self._daily_redpacket_runtime_route_plan()
        except FanxiuRuntimeMemoryError as exc:
            if exc.code != "data_not_loaded":
                raise
            route_plan = None
            self._log(
                "diagnostic",
                "日常_红包：Chat.ChatGroup 尚未自然加载；先服从世界页视觉门卫，再决定是否打开聊天加载",
            )
        if route_plan is not None and route_plan.get("route") == "qmch_reward_terminal":
            terminal_uids = [str(uid) for uid in route_plan.get("uids") or []]
            return self._daily_redpacket_result(
                payload,
                f"鸿运福签已是 rewarded 终态，幂等零动作跳过：{terminal_uids}",
                opened_count=0,
                current_scene=34,
            )
        if route_plan is not None and route_plan.get("route") == QMCH_REWARD_EVENT_KEY:
            return (yield from self._dispatch_daily_redpacket_runtime_route(
                context,
                ctx,
                stop_event,
                payload,
                route_plan,
            ))
        # Re-read the provider's current fact; the world badge may be covered
        # by voice UI and has no authority over whether chat should be opened.
        if route_plan is None:
            pending = self._daily_redpacket_require_fresh_uid_snapshot(
                phase="进入聊天前"
            )["snapshot"]
            has_pending = bool(pending.get("trigger_ready"))
        else:
            has_pending = bool(route_plan.get("trigger_ready"))
        if not has_pending:
            return self._daily_redpacket_result(
                payload, "当前 Runtime 无待处理红包", current_scene=34,
            )
        landing = yield from context.click_shape_center_then_scene(
            34, "聊天", [332, 333], timeout=transition_timeout,
            label="日常_红包：Runtime 有待处理红包，进入聊天",
        )
        # The chat popup preserves its last selected tab.  Opening it can
        # therefore legitimately land on #333 (contacts) instead of #332
        # (chat).  Follow the annotated tab edge instead of treating that
        # stable page as a dead end or repeatedly closing/reopening it.
        if int(landing.id or 0) == 333:
            yield from context.click_shape_center_then_scene(
                333,
                "聊天",
                332,
                timeout=transition_timeout,
                label="日常_红包：从通讯录切回聊天页 #332",
            )

        if route_plan is None:
            route_plan = yield from self._wait_daily_redpacket_runtime_route_plan(
                context,
                timeout_seconds=transition_timeout,
                poll_seconds=poll_seconds,
            )
            if route_plan.get("route") in {"qmch_reward_terminal", QMCH_REWARD_EVENT_KEY}:
                yield from self._close_daily_redpacket_chat_to_world(
                    context,
                    transition_timeout=transition_timeout,
                )
                if route_plan.get("route") == "qmch_reward_terminal":
                    terminal_uids = [str(uid) for uid in route_plan.get("uids") or []]
                    return self._daily_redpacket_result(
                        payload,
                        f"鸿运福签已是 rewarded 终态，幂等零动作跳过：{terminal_uids}",
                        opened_count=0,
                        current_scene=34,
                    )
                return (yield from self._dispatch_daily_redpacket_runtime_route(
                    context,
                    ctx,
                    stop_event,
                    payload,
                    route_plan,
                ))

        # 普通红包统一走群聊列表图标；Runtime 只负责触发、特殊活动分流与终态复核。
        yield from context.click_shape_center_then_scene(
            332, "群聊", 332, timeout=transition_timeout,
        )
        opened_count = 0
        processed_groups = 0
        quota_exhausted = False
        while processed_groups < max_group_count:
            group = yield from self.enter_daily_redpacket_group(
                context, max_scrolls=max_scrolls, settle_seconds=poll_seconds,
            )
            if group is None:
                break
            processed_groups += 1
            count, _opened_page = yield from self.process_current_daily_redpacket_group(
                context, transition_timeout=transition_timeout,
                poll_seconds=poll_seconds, max_open_count=max_open_count,
                max_locator_clicks=max_locator_clicks,
            )
            opened_count += int(count)
            quota_exhausted = bool(context.attrs.pop("daily_redpacket_quota_exhausted", False))
            landing = yield from self._return_daily_redpacket_group_to_list(
                context, transition_timeout=transition_timeout,
            )
            if int(landing.id or 0) != 332:
                if int(landing.id or 0) != 34:
                    yield from context.go_scene(34)
                break
            if quota_exhausted:
                break
        else:
            raise RuntimeError(f"日常_红包：处理 {processed_groups} 个群仍未结束，停止避免无限循环")

        # 正常收尾先回世界，再写业务终态；图标未命中不能把剩余 UID 记作成功。
        yield from self._prepare_daily_redpacket_world(context, transition_timeout=transition_timeout)
        remaining = self._daily_redpacket_require_fresh_uid_snapshot(phase="返回世界后的红包终态")
        if remaining["uids"] and not quota_exhausted:
            raise RuntimeError(f"日常_红包：图像扫描结束但仍有待处理红包 {sorted(remaining['uids'])}，保留失败供排查")
        message = (
            f"今日红包领取次数已用尽，处理 {processed_groups} 个群，共打开 {opened_count} 个红包"
            if quota_exhausted else f"红包处理完成，处理 {processed_groups} 个群，共打开 {opened_count} 个红包"
        )
        return self._daily_redpacket_result(payload, message, opened_count=opened_count)
