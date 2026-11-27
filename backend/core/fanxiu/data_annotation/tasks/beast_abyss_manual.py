"""Manual natural-point clearing; never enable native auto or consume talismans.

The live action branch remains outside production admission until a complete
open-window Job succeeds. Expired obligations reconcile existing receipts.
"""
from datetime import datetime
import time
import uuid
from sqlmodel import Session
from backend.db import engine
from backend.models import FanxiuExchangeActivity
from backend.core.fanxiu.instrumentation.beast_abyss_runtime import read_beast_abyss_budget_snapshot


def return_from_manual_exploration(context):
    """Close the recognized result and confirm the exploration page."""
    dismiss = {988: "稍后处理", 989: "确定"}
    match = yield from context.wait_scene_exact([657, *dismiss], timeout=30)
    if match.scene_id in dismiss:
        yield from context.wait_click_then_scene(
            match.scene_id, dismiss[match.scene_id], 657, max_clicks=1, allow_already_at_target=True,
            label="兽渊手动探查：关闭结果并返回探查页",
        )


def clear_manual_exploration(context, occurrence, activity):
    """Journal one input before clicking; an ambiguous receipt stops, never retries."""
    key = "beast_abyss_manual_clear"
    state = dict(dict(activity.instance_data or {}).get(key) or {})

    def persist():
        with Session(engine) as session:
            row = session.get(FanxiuExchangeActivity, activity.id)
            if row is None or row.instance_key != occurrence.instance_key:
                raise RuntimeError("兽渊手动清理实例已变化")
            data = dict(row.instance_data or {})
            for name, batch in data.items():
                if (name in {"beast_abyss_initialization", "beast_abyss_formal"}
                        or name.startswith("beast_abyss_auto_clear:")) and (batch or {}).get("pending_batch"):
                    raise RuntimeError("兽渊存在未结自动批次，不能穿插手动清理")
            data[key] = state
            row.instance_data = data
            row.updated_at = time.time()
            session.add(row)
            session.commit()

    if datetime.now().astimezone() >= occurrence.end_at:
        # Expiry closes the action window, not the historical obligation.
        # Retain an ambiguous receipt verbatim; neither replay nor fabricate
        # completion when a VM failure prevented acceptance before the cutoff.
        pending = state.get("pending_action")
        if pending:
            try:
                observed = read_beast_abyss_budget_snapshot()
                after = int(observed["explore"]["count"])
                items = int(observed["supplement_item_counts"].get(30050000, 0))
                state["expired_observation"] = observed
                if (after == pending["points_before"] - pending["cost"]
                        and items == pending["items_before"]):
                    state.setdefault("actions", []).append({**pending,
                        "points_after": after, "recovered_after_expiry": True,
                        "confirmed_at": datetime.now().astimezone().isoformat()})
                    state["pending_action"] = None
            except Exception as exc:
                state["receipt_read_error"] = f"{type(exc).__name__}: {exc}"
        state.update(status="unavailable", achieved=False,
                     terminal_reason="activity_ended_before_manual_acceptance",
                     ended_at=datetime.now().astimezone().isoformat())
        persist()
        yield from context.go_scene(34)
        return {"status": "unavailable", "achieved": False,
            "phase": "manual_clear", "terminal_reason": state["terminal_reason"],
            "message": "兽渊已结束，本期手动清理未达成；保留原动作与消费核验记录，未重放",
            "manual_clear": state, "current_scene": 34}

    if state.get("pending_action"):
        yield from return_from_manual_exploration(context)
    for _ in range(40):
        budget = read_beast_abyss_budget_snapshot()
        points = int(budget["explore"]["count"])
        cost = int(budget["capacity"]["explore_cost"])
        items = int(budget["supplement_item_counts"].get(30050000, 0))
        if cost <= 0:
            raise RuntimeError("兽渊探查消耗未知，禁止点击")
        pending = state.get("pending_action")
        if pending:
            if points != pending["points_before"] - pending["cost"] or items != pending["items_before"]:
                raise RuntimeError("兽渊手动探查回执未成立，保留原 action_id，禁止重放")
            state.setdefault("actions", []).append({**pending, "points_after": points,
                "confirmed_at": datetime.now().astimezone().isoformat()})
            state["pending_action"] = None
            persist()
        if points < cost:
            state.update(status="completed", points_after=points, cost=cost,
                         completed_at=datetime.now().astimezone().isoformat())
            persist()
            yield from context.go_scene(34)
            return {"status": "completed", "phase": "manual_clear", "achieved": True,
                "message": f"兽渊手动探查清理完成，剩余{points}点，单次需要{cost}；未使用探查符",
                "manual_clear": state, "current_scene": 34}
        if datetime.now().astimezone() >= occurrence.end_at:
            raise RuntimeError("兽渊已结束，手动清理未完成，保留真实剩余点数")
        yield from context.wait_scene_exact([657], timeout=20)
        def before_click():
            fresh = read_beast_abyss_budget_snapshot()
            if (int(fresh["explore"]["count"]) != points
                    or int(fresh["capacity"]["explore_cost"]) != cost
                    or int(fresh["supplement_item_counts"].get(30050000, 0)) != items):
                raise RuntimeError("兽渊手动探查：点击前资源已变化，停止提交")
            now = datetime.now().astimezone()
            if now >= occurrence.end_at:
                raise RuntimeError("兽渊活动已结束，停止提交手动探查")
            state["pending_action"] = {"action_id": uuid.uuid4().hex,
                "points_before": points, "cost": cost, "items_before": items,
                "intent_at": now.isoformat()}
            persist()

        yield from context.wait_click(657, "探查", before_click=before_click)
        yield from context.wait_action_settle(2)
        yield from return_from_manual_exploration(context)
    raise RuntimeError("兽渊手动探查达到40次边界，保留真实进度")
