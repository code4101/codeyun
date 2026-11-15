"""Manual natural-point clearing; never enable native auto or consume talismans."""
from datetime import datetime
import time
import uuid
from sqlmodel import Session
from backend.db import engine
from backend.models import FanxiuExchangeActivity
from backend.core.fanxiu.instrumentation.beast_abyss_runtime import read_beast_abyss_budget_snapshot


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
            for name in ("beast_abyss_initialization", "beast_abyss_formal"):
                if (data.get(name) or {}).get("pending_batch"):
                    raise RuntimeError("兽渊存在未结自动批次，不能穿插手动清理")
            data[key] = state
            row.instance_data = data
            row.updated_at = time.time()
            session.add(row)
            session.commit()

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
        state["pending_action"] = {"action_id": uuid.uuid4().hex,
            "points_before": points, "cost": cost, "items_before": items,
            "intent_at": datetime.now().astimezone().isoformat()}
        persist()
        yield from context.wait_click(657, "探查")
        yield from context.wait_action_settle(2)
        yield from context.wait_scene_exact([657], timeout=30)
    raise RuntimeError("兽渊手动探查达到40次边界，保留真实进度")
