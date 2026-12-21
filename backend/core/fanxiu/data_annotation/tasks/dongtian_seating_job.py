from __future__ import annotations

"""Keep all three Dongtian teams seated, retaining every existing seat.

Mail is only a wake-up signal.  This Job decides completion exclusively from
one fresh, complete Dongtian Runtime snapshot and never consumes mail content
as action authorization. Fixed daily checks and Monday competition rechecks
share this idempotent goal: fill idle teams, never optimize occupied seats.
"""

import threading
import re
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Mapping

from backend.core.fanxiu.data_annotation.dongtian_seat_geometry import (
    resolve_dongtian_fixed_seat,
)
from backend.core.fanxiu.data_annotation.dongtian_seating_click import (
    build_dongtian_seating_place_authorization,
)
from backend.core.fanxiu.data_annotation.dongtian_seating_schedule import (
    dongtian_activity_open,
    next_dongtian_seating_at,
)
from backend.core.fanxiu.instrumentation.dongtian import (
    read_dongtian_seating_probe,
    read_dongtian_snapshot,
)


DONGTIAN_SEATING_TASK_ID = "dongtian-seating"
DONGTIAN_TEAM_COUNT = 3
DONGTIAN_FRIENDLY_ATTENDANT_TRUCE_SCENE = 984
DONGTIAN_VERIFIED_SEATING_ACTIONS = frozenset({'occupy_empty', 'stage_friendly_swap'})
# A full friendly place can require nine UI defender reads plus map travel.
# Keep the normal Job budget and the container's absolute ceiling; only
# newly proven seating/defender facts buy time for the next place.
DONGTIAN_SEATING_PROGRESS_LEASE_SECONDS = 420


class DongtianFriendSwapUnavailable(RuntimeError):
    """The staged team is safe, but the intended ally swap is no longer authorized."""


class DongtianEmptySeatChanged(RuntimeError):
    """The vacancy changed before input, or a submitted occupation lost the race."""
    def __init__(self, snapshot, decision, *, source_scene_id=342, submitted=False):
        super().__init__(f'洞天空席目标已变化：{decision}')
        self.snapshot = snapshot
        self.decision = decision
        self.source_scene_id = source_scene_id
        self.submitted = submitted


def classify_dongtian_empty_target(snapshot, target):
    """Separate an occupied stale target from missing or ambiguous evidence."""
    if snapshot.get('seating_summary_complete') is not True:
        return {'status': 'incomplete', 'reason': 'summary_incomplete'}
    mines = [m for m in snapshot.get('mines', []) if m.get('id') == target['mine_id']]
    if len(mines) != 1 or mines[0].get('seats_complete') is not True:
        return {'status': 'incomplete', 'reason': 'mine_incomplete'}
    mine = mines[0]
    if not snapshot.get('own_union_id') or not mine.get('cross_union_id'):
        return {'status': 'incomplete', 'reason': 'union_identity_missing'}
    if mine['cross_union_id'] != snapshot['own_union_id']:
        return {'status': 'changed', 'reason': 'mine_owner_changed'}
    quality = target.get('quality', 1)
    if quality not in (1, 2):
        return {'status': 'incomplete', 'reason': 'seat_quality_invalid'}
    seats = [s for s in mine.get('seats', []) if s.get('quality') == quality]
    selected = [s for s in seats if s.get('id') == target['seat_id']]
    if (not seats or any(s.get('complete') is not True for s in seats)
            or len(selected) != 1):
        return {'status': 'incomplete', 'reason': 'master_identity_incomplete'}
    empty_ids = [s['id'] for s in seats if s.get('empty') is True]
    if selected[0].get('empty') is False:
        return {'status': 'changed', 'reason': 'target_occupied', 'empty_ids': empty_ids}
    if selected[0].get('empty') is not True:
        return {'status': 'incomplete', 'reason': 'vacancy_unknown'}
    return {'status': 'ready' if empty_ids == [target['seat_id']] else 'ambiguous',
            'empty_ids': empty_ids}


def classify_dongtian_empty_master_target(snapshot, target):
    """Compatibility entry for the master-list vacancy guard."""
    return classify_dongtian_empty_target(snapshot, {**target, 'quality': 1})


def _observe_empty_target(context: Any, target: Mapping[str, Any], *, scene_id: int):
    """Wait for a complete fresh read after loading a place or its seat list."""
    for observation in range(3):
        yield from context.wait_scene_exact([scene_id], timeout=15)
        snapshot = read_dongtian_snapshot()
        decision = classify_dongtian_empty_target(snapshot, target)
        if decision.get("reason") not in {"summary_incomplete", "mine_incomplete"}:
            return snapshot, decision
        if observation < 2:
            context.runner._log(
                "detail",
                f"洞天空席：暂未读全，原地复读 #{scene_id}，"
                f"地图={snapshot.get('map_complete')}，席位={snapshot.get('mines_seating_complete')}，"
                f"队伍={snapshot.get('teams_complete')}，原因={snapshot.get('reason') or decision['reason']}",
            )
            yield from context.wait_action_settle(1.0)
    return snapshot, decision


def prepare_dongtian_empty_master_picker(context, target):
    """Revalidate the visible master list before opening its empty picker."""
    current, decision = yield from _observe_empty_target(context, {**target, "quality": 1}, scene_id=342)
    if decision['status'] == 'changed':
        raise DongtianEmptySeatChanged(current, decision)
    from backend.core.fanxiu.instrumentation.dongtian_swap import (
        read_dongtian_master_list_snapshot, validate_dongtian_empty_master_display,
    )
    display = read_dongtian_master_list_snapshot(int(target['mine_id']))
    if (decision['status'] not in {'ready', 'ambiguous'}
            or not validate_dongtian_empty_master_display(current, target, display)):
        raise RuntimeError(f'洞天空尊主：列表未证明唯一目标空席，未选择：{decision}')
    yield from context.wait_click_then_scene(342, '占领', 886, max_clicks=1, retry_if_source_remains=False)


def resolve_dongtian_friend_swap_route(
    *, quality: int, seat_id: int, master_display_position: int | None = None,
) -> dict[str, Any]:
    """Describe a panel route; master clicks require a fresh physical row.

    A native seat ID selects cached defender facts, never a list coordinate.
    Without a current row binding the master route grants navigation only.
    """
    if int(quality) == 1:
        # 尊主详情页没有互换按钮；真实客户端将 changeBtn 放在 #342
        # 尊主列表的对应行，列表 Runtime 详情也是战力复核来源。
        if master_display_position is not None and (
            type(master_display_position) is not int or not 1 <= master_display_position <= 3
        ):
            raise ValueError("尊主互换需要已标注的当前显示行1–3")
        return {
            "source_scene_id": 342,
            "shape_title": (f"尊主互换{master_display_position}" if master_display_position is not None else None),
            "detail_cache": "seat",
        }
    if int(quality) == 2:
        return {
            "source_scene_id": 607,
            "shape_title": "互换采气",
            "detail_cache": "final_guard",
        }
    raise ValueError(f"不支持的洞天互换席位类型：{quality}")


def open_dongtian_seating_place(context: Any, mine_id: int):
    """Open a current friendly place for inspection, without occupying a seat.

    The provider resolves the full Runtime identity and revalidates it before
    navigation. Both diagnosis and the Job use the same authorized route.
    """
    snapshot = read_dongtian_snapshot()
    if snapshot.get("seating_summary_complete") is not True:
        raise RuntimeError(f"洞天地点检查：Runtime 不完整：{snapshot.get('reason') or snapshot}")
    mine = next((m for m in snapshot.get("mines") or [] if m.get("id") == mine_id), None)
    if mine is None:
        raise ValueError(f"洞天地点不存在：{mine_id}")
    if mine.get("cross_union_id") != snapshot.get("own_union_id"):
        raise RuntimeError("洞天地点检查：目标不是本方联盟地点")
    # The seating probe deliberately omits full places. Inspection must be
    # able to open those places to learn defender strength; it grants no
    # occupy authority and consumes the full model's current identity.
    # The daily list retains its scroll cursor. Its generic scene edge is a
    # fixed hitbox and cannot express finding the current 洞天/九曜玄墨 row.
    # Reuse the same semantic entry as the scheduled seating check instead.
    current = yield from context.wait_scene([279, 341], wait=5, required=False)
    if current is not None and current.scene_id == 341:
        # A previous inspection or placement ends on a place detail. Its
        # verified 返回 lands on #279; a world round-trip costs minutes per
        # place and exhausted the Job budget during multi-place scans.
        yield from context.wait_click_then_scene(341, "返回", 279)
    elif current is None or current.scene_id != 279:
        from .dongtian_research import enter_dongtian_home_for_research

        yield from context.go_scene(34)
        yield from enter_dongtian_home_for_research(
            context.runner, context.ctx, context.stop_event, context.payload,
        )
    yield from context.wait_scene_exact([279], timeout=15)
    yield from context.runner._daily_dongtian_click_place(
        context, context.stop_event, [str(mine["config_name"])],
        max_scrolls=24, task_label="洞天守军检查",
    )
    return (yield from context.wait_scene([341], wait=15, label="洞天守军检查：地点详情"))


def inspect_dongtian_place_defenders(context: Any, mine_id: int, *, group: int, seat_keys: list[str] | None = None):
    """Read all occupied defenders through their actual native GUI panels.

    Opens no swap/occupy confirmation. Each follower result must identify the
    requested mine and seat in the GUI-populated Runtime cache, so a shifted
    map cannot silently assign one defender's strength to another seat.
    Returns ``(scores, master_role_ids)``; only master details carry the
    occupant ``guarder_role_id``, follower details identify the seat only.
    """
    from backend.core.fanxiu.instrumentation.dongtian import DongtianSeatingRuntimeSession

    scores: dict[str, int] = {}
    master_role_ids: dict[str, Any] = {}
    wanted = set(seat_keys) if seat_keys is not None else {f"{mine_id}:{1 if i < 4 else 2}:{i}" for i in range(1, 13)}
    yield from context.wait_scene_exact([341], timeout=15)
    session = DongtianSeatingRuntimeSession.open(max_age_seconds=600)
    if any(f"{mine_id}:1:{i}" in wanted for i in (1, 2, 3)):
        yield from context.wait_click_then_scene(341, "位置1", 342)
        for seat_id in (1, 2, 3):
            if f"{mine_id}:1:{seat_id}" not in wanted:
                continue
            for observation in range(3):
                result = session.cached_seat_detail(mine_id=mine_id, quality=1, seat_id=seat_id)
                detail = result.get("detail") or {}
                if result.get("complete") and detail.get("complete"):
                    break
                # Opening the list refreshes live membership. A defender can
                # leave during navigation; absence of a cached team is not a
                # zero score. Skip it only when a fresh complete model proves
                # this exact seat empty, then let the outer planner reread.
                _, vacancy = yield from _observe_empty_target(
                    context, {"mine_id": mine_id, "seat_id": seat_id, "quality": 1}, scene_id=342,
                )
                if vacancy['status'] in {'ready', 'ambiguous'}:
                    context.runner._log('skip', f'洞天守军：{mine_id}:1:{seat_id} 已由完整当前事实证明空席，不记录战力')
                    break
                if observation == 2:
                    raise RuntimeError(f"洞天尊主详情未就绪：{result}")
                context.runner._log("detail", f"洞天尊主：{mine_id}:1:{seat_id} 地图与详情尚未一致，重新加载列表")
                yield from context.wait_click_then_scene(342, "关闭", 341, max_clicks=1)
                yield from context.wait_click_then_scene(341, "位置1", 342, max_clicks=1)
            if not result.get("complete") or not detail.get("complete"):
                continue
            scores[f"{mine_id}:1:{seat_id}"] = int(detail["fight_score"])
            master_role_ids[f"{mine_id}:1:{seat_id}"] = detail.get("guarder_role_id")
            context.runner._log(
                "detail", f"洞天守军：{mine_id}:1:{seat_id} 战力={detail['fight_score']}"
            )
        yield from context.wait_click_then_scene(342, "关闭", 341)
    for seat_id in range(4, 13):
        if f"{mine_id}:2:{seat_id}" not in wanted:
            continue
        yield from context.wait_scene_exact([341], timeout=15)
        geometry = resolve_dongtian_fixed_seat(2, seat_id, group=group)
        context.click_frame_point(341, *geometry.point)
        landed = yield from context.wait_scene([607, 343, DONGTIAN_FRIENDLY_ATTENDANT_TRUCE_SCENE], wait=15)
        if landed.scene_id not in (607, 343, DONGTIAN_FRIENDLY_ATTENDANT_TRUCE_SCENE):
            raise RuntimeError(f"洞天侍从检查落点异常：#{landed.scene_id}")
        result = session.cached_final_guard_team_detail(mine_id=mine_id, quality=2, seat_id=seat_id)
        detail = result.get("detail") or {}
        if not (result.get("complete") and detail.get("complete")
                and detail.get("observed_mine_id") == mine_id
                and detail.get("observed_seat_id") == seat_id):
            raise RuntimeError(f"洞天侍从详情身份不符：{result}")
        scores[f"{mine_id}:2:{seat_id}"] = int(detail["fight_score"])
        context.runner._log("detail", f"洞天守军：{mine_id}:2:{seat_id} 战力={detail['fight_score']}")
        if landed.scene_id == 607:
            yield from context.wait_click_then_scene(607, "返回", 341)
        else:
            # #343's left backdrop was verified on the real unsubmitted
            # defender panel: closes to #341, no power/team changes. The
            # asset owns its geometry; never use 占领 as an exit.
            # Truce hides the swap/return controls but still opens the same
            # identity-bound native defender cache. Only its backdrop closes.
            yield from context.wait_click_then_scene(landed.scene_id, "关闭", 341, max_clicks=1)
    return scores, master_role_ids


def occupy_dongtian_empty_seat(context: Any, target: Mapping[str, Any]):
    """Commit a prepared empty seat, verifying team, vacancy and exact result."""
    from backend.core.fanxiu.data_annotation.dongtian_seating_plan import plan_dongtian_friend_staging
    from backend.core.fanxiu.data_annotation.dongtian_seating_postcondition import evaluate_dongtian_seating_postcondition

    snapshot = read_dongtian_snapshot()
    # Navigation freezes a safe staging destination, not a globally optimal
    # live ranking. A newly vacated different place must not cause endless
    # chasing; revalidate both players' absence and the selected seat here.
    exact = {**snapshot, "mines": [m for m in snapshot.get("mines") or [] if m.get("id") == target["mine_id"]]}
    if "friend_role_id" in target:
        fresh = plan_dongtian_friend_staging(
            exact, friend_role_id=int(target["friend_role_id"]), team_id=int(target["team_id"]),
        )
        keys = ("status", "mine_id", "quality", "seat_id", "team_id", "seat_kind")
        if any(fresh.get(k) != target.get(k) for k in keys) or fresh.get("seat_kind") != "empty":
            raise RuntimeError(f"洞天交换落脚席已变化，未占领：{fresh}")
    if not classify_dongtian_team_seating(snapshot)["ok"]:
        raise RuntimeError("洞天空席：队伍状态不完整")
    team = next(t for t in snapshot["teams"] if t["id"] == target["team_id"])
    mine = next(m for m in snapshot["mines"] if m["id"] == target["mine_id"])
    seat = next(s for s in mine["seats"] if s["quality"] == target["quality"] and s["id"] == target["seat_id"])
    if (mine.get("cross_union_id") != snapshot["own_union_id"]
            or seat.get("complete") is not True or seat.get("empty") is not True
            or team.get("state") != 1 or team.get("mine_id") != 0
            or any(t.get("mine_id") == target["mine_id"] for t in snapshot["teams"])):
        raise RuntimeError("洞天空席：归属、空席或队伍状态已变化，未占领")
    yield from context.wait_scene_exact([886], timeout=15)
    yield from context.wait_click(886, f"队伍{target['team_id']}")
    yield from context.wait_action_settle(1.5)
    for observation in range(5):
        yield from context.wait_scene_exact([886], timeout=15)
        text = context.ocr_text_in_shapes(886, ["我方当前战力"], frame_data_url=context.cur_frame(update=True), crop=True)
        match = re.search(r"战力[:：]?\s*([0-9]+(?:\.[0-9]+)?)\s*([万亿兆京]?)", text)
        if match:
            scale = {"": 1, "万": 10**4, "亿": 10**8, "兆": 10**12, "京": 10**16}[match[2]]
            shown = Decimal(match[1]) * scale
            quantum = Decimal(10) ** Decimal(-len(match[1].partition('.')[2])) * scale
            if abs(shown - int(team["fight_score"])) <= quantum:
                break
        if observation == 4:
            raise RuntimeError(f"洞天空席：未确认所选队伍战力，未占领：{text}")
        yield from context.wait_action_settle(1.0)
    from backend.core.fanxiu.instrumentation.dongtian_swap import read_dongtian_empty_picker_snapshot
    picker = read_dongtian_empty_picker_snapshot()
    if (picker.get('complete') is not True or picker.get('empty') is not True
            or picker.get('own_mine') is not True
            or any(picker.get(k) != target.get(k) for k in ('mine_id', 'quality', 'seat_id', 'team_id'))
            or any(picker.get('evidence', {}).get(k) != snapshot.get('evidence', {}).get(k)
                   for k in ('pid', 'process_start_ticks'))):
        raise RuntimeError(f'洞天空席：占领前原生选队目标未与计划绑定，未提交：{picker}')
    yield from context.wait_click_then_scene(886, "占领", 341, max_clicks=1, retry_if_source_remains=False)
    after = read_dongtian_snapshot()
    checked = evaluate_dongtian_seating_postcondition(after, target)
    if checked["status"] == "seat_taken":
        # A lost race is a recoverable business outcome only when a second
        # fresh read still proves a different owner and our team is idle.
        yield from context.wait_action_settle(1.0)
        after = read_dongtian_snapshot()
        checked = evaluate_dongtian_seating_postcondition(after, target)
        evidence = checked["evidence"]
        owner = evidence.get("guarder_role_id")
        our_role = evidence.get("own_role_id")
        if (checked["status"] == "seat_taken" and evidence.get("team_state") == 1
                and owner and our_role and owner != our_role):
            raise DongtianEmptySeatChanged(after, checked, source_scene_id=341, submitted=True)
    if not checked.get("ok"):
        raise RuntimeError(f"洞天空席占领后验证失败：{checked}")
    return after


def prepare_dongtian_friend_swap(context: Any, target: Mapping[str, Any], staging: Mapping[str, Any]):
    """Verify both destinations and open the team picker, without submitting."""
    from backend.core.fanxiu.instrumentation.dongtian import (
        read_dongtian_cached_final_guard_team_detail,
        read_dongtian_cached_seat_detail,
    )
    from backend.core.fanxiu.data_annotation.dongtian_seating_postcondition import evaluate_dongtian_seating_postcondition

    snapshot = read_dongtian_snapshot()
    checked = evaluate_dongtian_seating_postcondition(snapshot, staging)
    if not checked.get("ok"):
        raise RuntimeError(f"洞天互换：落脚席不属于预定队伍：{checked}")
    mine = next(m for m in snapshot["mines"] if m["id"] == target["mine_id"])
    stage_mine = next(m for m in snapshot["mines"] if m["id"] == staging["mine_id"])
    seat = next(s for s in mine["seats"] if s["id"] == target["seat_id"] and s["quality"] == target["quality"])
    friend = int(staging["friend_role_id"])
    if (mine["cross_union_id"] != snapshot["own_union_id"]
            or seat.get("guarder_role_id") != friend
            or any(s.get("guarder_role_id") == friend for s in stage_mine["seats"])
            or any(s.get("guarder_role_id") == snapshot["own_role_id"] for s in mine["seats"])):
        raise DongtianFriendSwapUnavailable("洞天互换：双方身份或地点互斥条件已变化，未申请")
    quality = int(target["quality"])
    # 原生侍从互换入口要求目标地点全部侍从席有人。检查期间有人
    # 离席时按钮仍可见，但只提示有空席，不打开队伍选择页。
    if quality == 2 and any(
        s.get("quality") == 2 and s.get("empty") is True
        for s in mine["seats"]
    ):
        raise DongtianFriendSwapUnavailable("洞天互换：目标地点已有空侍从席，保留落脚席")
    route = resolve_dongtian_friend_swap_route(
        quality=quality, seat_id=int(target["seat_id"]),
    )
    detail_reader = (
        read_dongtian_cached_seat_detail
        if route["detail_cache"] == "seat"
        else read_dongtian_cached_final_guard_team_detail
    )
    detail = detail_reader(
        mine_id=int(target["mine_id"]), quality=quality, seat_id=int(target["seat_id"]),
    )
    score = (detail.get("detail") or {}).get("fight_score")
    team3 = next(t for t in snapshot["teams"] if t["id"] == 3)
    if not detail.get("complete") or not isinstance(score, int) or score * 5 >= team3["fight_score"] * 4:
        raise DongtianFriendSwapUnavailable(
            f"洞天互换：守军超过三队80%安全线或事实不完整：{detail}"
        )
    if quality == 1:
        from backend.core.fanxiu.instrumentation.dongtian_swap import read_dongtian_master_list_snapshot

        row_snapshot = read_dongtian_master_list_snapshot(int(target["mine_id"]))
        rows = [row for row in row_snapshot.get("rows") or []
                if row.get("native_seat_id") == int(target["seat_id"])]
        if (row_snapshot.get("complete") is not True or len(rows) != 1
                or rows[0].get("materialized") is not True
                or rows[0].get("occupied") is not True
                or rows[0].get("guarder_role_id") != friend
                or rows[0].get("fight_score") != score
                or any(row_snapshot.get("evidence", {}).get(key) != snapshot.get("evidence", {}).get(key)
                       for key in ("pid", "process_start_ticks"))):
            raise DongtianFriendSwapUnavailable(f"洞天互换：尊主当前显示行未与席位及战力对齐：{row_snapshot}")
        route = resolve_dongtian_friend_swap_route(
            quality=quality, seat_id=int(target["seat_id"]),
            master_display_position=rows[0]["display_position"],
        )
    yield from context.wait_click_then_scene(
        route["source_scene_id"],
        route["shape_title"],
        612,
        max_clicks=1,
        retry_if_source_remains=False,
    )
    yield from context.wait_click(612, f"{target['team_id']}队")
    yield from context.wait_action_settle(1.5)
    from backend.core.fanxiu.instrumentation.dongtian_swap import (
        read_dongtian_swap_picker_snapshot, validate_dongtian_swap_picker,
    )
    picker = read_dongtian_swap_picker_snapshot()
    team = next(t for t in snapshot["teams"] if t["id"] == int(target["team_id"]))
    verified = validate_dongtian_swap_picker(
        picker, dict(target), team_score=int(team["fight_score"]),
        team3_score=int(team3["fight_score"]),
    )
    if (not verified["ok"] or any(picker.get("evidence", {}).get(key) != snapshot.get("evidence", {}).get(key)
                                  for key in ("pid", "process_start_ticks"))):
        raise DongtianFriendSwapUnavailable(f"洞天互换：申请前真实选队目标未对齐：{verified}")
    return {"target": dict(target), "staging": dict(staging), "friend_role_id": friend}


def complete_dongtian_friend_swap(context: Any, target: Mapping[str, Any], staging: Mapping[str, Any]):
    """Swap the staged team and prove the ally received the staging seat."""
    from backend.core.fanxiu.data_annotation.dongtian_seating_postcondition import evaluate_dongtian_seating_postcondition

    yield from prepare_dongtian_friend_swap(context, target, staging)
    # 仙侍互换确认为专用 #613；尊主互换由服务端回包后弹通用提示 #47
    # 「您的队伍战力高于该尊主，可直接与对方互换位置。」。显式声明 #47，
    # 否则 Layer 0 以「空白」关闭这个未归属提示，等于取消互换。
    prompt = yield from context.wait_click_then_scene(
        612, "申请换位", 613, 47, timeout=20, max_clicks=1, retry_if_source_remains=False,
    )
    if prompt.scene_id == 613:
        yield from context.wait_click_then_scene(613, "确认", 341, max_clicks=1, retry_if_source_remains=False)
    else:
        text = context.ocr_text_in_shapes(47, ["提示正文"], frame_data_url=prompt.frame_data_url)
        if int(target["quality"]) != 1 or "高于该尊主" not in text or "互换位置" not in text:
            raise RuntimeError(f"洞天互换：#47 未证明尊主直接互换语义，保留现场：{text}")
        context.click_ocr_text(47, "确认", in_shapes=["确认区域"], frame_data_url=prompt.frame_data_url, match_mode="exact")
        context.runner._log("action", f"洞天互换：确认尊主直接互换：{text}")
        yield from context.wait_scene_exact([341, 342], timeout=15)
    after = read_dongtian_snapshot()
    checked = evaluate_dongtian_seating_postcondition(after, target)
    if not checked.get("ok"):
        raise RuntimeError(f"洞天互换后我方席位不符：{checked}")
    mine = next(m for m in after["mines"] if m["id"] == staging["mine_id"])
    seat = next(s for s in mine["seats"] if s["quality"] == staging["quality"] and s["id"] == staging["seat_id"])
    if not seat.get("complete") or seat.get("guarder_role_id") != staging["friend_role_id"]:
        raise RuntimeError(f"洞天互换后未确认盟友落脚席：{seat}")
    context.runner._log("success", f"洞天互换：{target['team_id']}队进入 {target['mine_id']}:{target['seat_id']}，盟友进入 {staging['mine_id']}:{staging['seat_id']}")
    return after


def open_dongtian_empty_seat(context: Any, target: Mapping[str, Any]):
    """Open an empty seat's team picker; no occupy action is submitted."""
    yield from open_dongtian_seating_place(context, int(target["mine_id"]))
    # Map navigation may take minutes. Revalidate the original exact vacancy
    # before its read-only seat click, for both masters and attendants.
    current, vacancy = yield from _observe_empty_target(context, target, scene_id=341)
    if vacancy['status'] == 'changed':
        raise DongtianEmptySeatChanged(current, vacancy, source_scene_id=341)
    if vacancy['status'] not in {'ready', 'ambiguous'}:
        raise RuntimeError(f'洞天空席：点击前目标身份不完整，未选择：{vacancy}')
    geometry = resolve_dongtian_fixed_seat(int(target["quality"]), int(target["seat_id"]), group=int(target.get("config_group") or 4))
    context.click_frame_point(341, *geometry.point)
    if target["quality"] == 1:
        yield from prepare_dongtian_empty_master_picker(context, target)
        return (yield from context.wait_scene_exact([886], timeout=15))
    landing = yield from context.wait_scene_exact([886, 607, 343, DONGTIAN_FRIENDLY_ATTENDANT_TRUCE_SCENE], timeout=15)
    if landing.scene_id == 886:
        return landing
    # The vacancy may change between the guard and click. A friendly defender
    # page is observation only: bind its native target before closing/replanning.
    from backend.core.fanxiu.instrumentation.dongtian_swap import read_dongtian_empty_picker_snapshot
    display = read_dongtian_empty_picker_snapshot()
    current = read_dongtian_snapshot()
    vacancy = classify_dongtian_empty_target(current, target)
    if (display.get('complete') is True and display.get('empty') is False
            and display.get('own_mine') is True
            and all(display.get(k) == target.get(k) for k in ('mine_id', 'quality', 'seat_id'))
            and vacancy['status'] == 'changed'):
        raise DongtianEmptySeatChanged(current, vacancy, source_scene_id=landing.scene_id)
    raise RuntimeError(f'洞天空席：落点未证明本次目标变化，未占领或互换：{display}; {vacancy}')


def seat_dongtian_team_by_friendly_swap(context: Any, snapshot: Mapping[str, Any], target: Mapping[str, Any], scores: Mapping[str, int]):
    """Prepare a safe vacant Fudi, then exchange both seats atomically in game."""
    from backend.core.fanxiu.data_annotation.dongtian_seating_plan import plan_dongtian_friend_staging

    mine = next(m for m in snapshot["mines"] if m["id"] == target["mine_id"])
    seat = next(s for s in mine["seats"] if s["quality"] == target["quality"] and s["id"] == target["seat_id"])
    staging = plan_dongtian_friend_staging(
        snapshot, friend_role_id=int(seat["guarder_role_id"]), team_id=int(target["team_id"]), defender_scores=scores,
    )
    if staging.get("status") != "ready" or staging.get("seat_kind") != "empty":
        raise RuntimeError(f"洞天互换：尚无已验证的空落脚席路线：{staging}")
    yield from open_dongtian_empty_seat(context, staging)
    yield from occupy_dongtian_empty_seat(context, staging)
    yield from open_dongtian_seating_place(context, int(target["mine_id"]))
    route = resolve_dongtian_friend_swap_route(
        quality=int(target["quality"]), seat_id=int(target["seat_id"]),
    )
    try:
        if route["source_scene_id"] == 342:
            yield from context.wait_click_then_scene(
                341, "位置1", 342, max_clicks=1, retry_if_source_remains=False,
            )
        else:
            geometry = resolve_dongtian_fixed_seat(2, int(target["seat_id"]), group=int(target["config_group"]))
            context.click_frame_point(341, *geometry.point)
            landing = yield from context.wait_scene_exact([607, DONGTIAN_FRIENDLY_ATTENDANT_TRUCE_SCENE], timeout=15)
            if landing.scene_id == DONGTIAN_FRIENDLY_ATTENDANT_TRUCE_SCENE:
                yield from context.wait_click_then_scene(landing.scene_id, "关闭", 341, max_clicks=1)
                raise DongtianFriendSwapUnavailable("目标仙侍在休战保护中")
        return (yield from complete_dongtian_friend_swap(context, target, staging))
    except DongtianFriendSwapUnavailable as exc:
        # The preliminary occupy is already a valid business result. If the
        # ally or power facts changed before submit, keep that safe seat and
        # let the outer planner recognize all teams seated on its next pass.
        from backend.core.fanxiu.data_annotation.dongtian_seating_postcondition import (
            evaluate_dongtian_seating_postcondition,
        )

        after = read_dongtian_snapshot()
        checked = evaluate_dongtian_seating_postcondition(after, staging)
        if not checked.get("ok"):
            raise RuntimeError(f"洞天互换受限且落脚席复验失败：{checked}") from exc
        context.runner._log(
            "skip",
            f"洞天互换目标已失效，保留 {staging['team_id']}队的合法落脚席 "
            f"{staging['mine_id']}:{staging['seat_id']}：{exc}",
        )
        return after


def choose_dongtian_empty_follower_target(
    snapshot: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Choose the first friendly empty follower seat in native mine order.

    This production fast path never inspects or replaces an occupied seat.
    #343 natively selects the lowest-numbered complete idle team when opening
    an empty seat, so the target records that same deterministic team.
    """

    own_union_id = snapshot.get("own_union_id")
    if isinstance(own_union_id, bool) or not isinstance(own_union_id, int):
        return None
    teams = [row for row in snapshot.get("teams") or [] if isinstance(row, Mapping)]
    idle = sorted(
        (
            row
            for row in teams
            if row.get("complete") is True
            and row.get("state") == 1
            and row.get("mine_id") == 0
            and row.get("dead") is False
            and isinstance(row.get("id"), int)
            and not isinstance(row.get("id"), bool)
        ),
        key=lambda row: int(row["id"]),
    )
    if not idle:
        return None
    occupied_mine_ids = {
        int(row["mine_id"])
        for row in teams
        if row.get("state") == 2
        and isinstance(row.get("mine_id"), int)
        and not isinstance(row.get("mine_id"), bool)
        and int(row["mine_id"]) > 0
    }
    for mine in snapshot.get("mines") or []:
        if not isinstance(mine, Mapping):
            continue
        mine_id = mine.get("id")
        group = mine.get("config_group")
        if (
            isinstance(mine_id, bool)
            or not isinstance(mine_id, int)
            or mine_id in occupied_mine_ids
            or mine.get("cross_union_id") != own_union_id
            or mine.get("seats_complete") is not True
            or isinstance(group, bool)
            or not isinstance(group, int)
        ):
            continue
        for seat in mine.get("seats") or []:
            if not isinstance(seat, Mapping):
                continue
            seat_id = seat.get("id")
            if (
                seat.get("complete") is True
                and seat.get("quality") == 2
                and seat.get("empty") is True
                and seat.get("guarder_present") is False
                and seat.get("guarder_type") in {None, 0}
                and isinstance(seat_id, int)
                and not isinstance(seat_id, bool)
            ):
                return {
                    "mine_id": mine_id,
                    "quality": 2,
                    "seat_id": seat_id,
                    "team_id": int(idle[0]["id"]),
                    "config_group": group,
                    "mode": "occupy_empty",
                }
    return None


def choose_dongtian_ranked_empty_target(
    snapshot: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Execute only a vacancy chosen by the SAME planner used by research.

    An unresolved higher-priority defender is not evidence that its location
    is unavailable. Never skip it to find an easier but inferior vacant mine.
    Team-specific safety/yield preferences therefore cannot diverge here.
    """
    from backend.core.fanxiu.data_annotation.dongtian_seating_plan import plan_dongtian_next_team
    decision = plan_dongtian_next_team(snapshot)
    if decision.get("status") != "ready" or decision.get("action") != "occupy_empty":
        return None
    return {**decision, "mode": "occupy_empty"}


def validate_dongtian_empty_follower_target(
    snapshot: Mapping[str, Any], target: Mapping[str, Any],
) -> bool:
    """Revalidate the exact empty seat and natively selected idle team.

    Navigation can outlive an empty seat during the Monday reset.  An older
    place authorization proves neither current vacancy nor which team #343
    will select.  Re-evaluate both from one complete current model before
    opening the seat and again before committing its confirmation.
    """
    if not classify_dongtian_team_seating(snapshot)["ok"]:
        return False
    exact = dict(snapshot)
    exact["mines"] = [
        mine for mine in snapshot.get("mines") or []
        if isinstance(mine, Mapping) and mine.get("id") == target.get("mine_id")
    ]
    if len(exact["mines"]) != 1:
        return False
    mine = dict(exact["mines"][0])
    mine["seats"] = [
        seat for seat in mine.get("seats") or []
        if isinstance(seat, Mapping) and seat.get("id") == target.get("seat_id")
    ]
    if len(mine["seats"]) != 1:
        return False
    exact["mines"] = [mine]
    return choose_dongtian_ranked_empty_target(exact) == dict(target)


def classify_dongtian_team_seating(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    # The provider's early-stop probe proves the complete own-team vector
    # without decoding unrelated mines. It grants completion only: selecting
    # a new seat still requires the full map below in the Runtime Job.
    own_team_probe_complete = (
        snapshot.get("status") == "noop_no_idle"
        and snapshot.get("ok") is True and snapshot.get("complete") is True
    )
    if (
        snapshot.get("available") is not True
        or not (snapshot.get("seating_summary_complete") is True or own_team_probe_complete)
    ):
        return {
            "ok": False,
            "status": "runtime_incomplete",
            "reason": str(snapshot.get("reason") or "洞天 Runtime 不完整"),
            "seated_team_ids": [],
            "idle_team_ids": [],
        }

    teams = [row for row in snapshot.get("teams") or [] if isinstance(row, Mapping)]
    normalized: dict[int, Mapping[str, Any]] = {}
    for row in teams:
        team_id = row.get("id")
        if isinstance(team_id, bool) or not isinstance(team_id, int):
            continue
        if team_id in normalized:
            return {
                "ok": False,
                "status": "runtime_incomplete",
                "reason": "洞天 Runtime 出现重复队伍",
                "seated_team_ids": [],
                "idle_team_ids": [],
            }
        normalized[team_id] = row
    if set(normalized) != {1, 2, 3} or any(
        row.get("complete") is not True for row in normalized.values()
    ):
        return {
            "ok": False,
            "status": "runtime_incomplete",
            "reason": "洞天三支队伍身份或完整性不足",
            "seated_team_ids": [],
            "idle_team_ids": [],
        }

    seated: list[int] = []
    idle: list[int] = []
    for team_id in (1, 2, 3):
        row = normalized[team_id]
        state = row.get("state")
        mine_id = row.get("mine_id")
        seat_index = row.get("seat_index")
        if state == 2 and isinstance(mine_id, int) and mine_id > 0 and isinstance(seat_index, int) and seat_index > 0:
            seated.append(team_id)
        elif state == 1 and mine_id == 0:
            idle.append(team_id)
        else:
            return {
                "ok": False,
                "status": "runtime_incomplete",
                "reason": f"洞天队伍{team_id}状态无法归类",
                "seated_team_ids": seated,
                "idle_team_ids": idle,
            }
    return {
        "ok": True,
        "status": "all_seated" if len(seated) == DONGTIAN_TEAM_COUNT else "reseat_required",
        "reason": "三支队伍均已上座" if len(seated) == DONGTIAN_TEAM_COUNT else "存在空闲队伍",
        "seated_team_ids": seated,
        "idle_team_ids": idle,
    }


def build_dongtian_unseated_deferral(snapshot, *, defender_scores=None, now=None):
    """Describe exhausted verified routes without asserting all teams seated.

    ``no_safe_target`` is scoped to this executor's capabilities, not proof
    that no enemy could be beaten. Keep that distinction in the committed
    business receipt. Unknown facts, missing defender scores, or a currently
    executable target remain nonterminal and cannot be hidden by a deferral.
    This pure function writes no completion facts or Scheduler state.
    """
    from backend.core.fanxiu.data_annotation.dongtian_seating_plan import plan_dongtian_next_team

    state = classify_dongtian_team_seating(snapshot)
    if (not state['ok'] or state['status'] != 'reseat_required'
            or snapshot.get('teams_complete') is not True
            or snapshot.get('mines_seating_complete') is not True
            or not snapshot.get('own_role_id') or not snapshot.get('own_union_id')):
        return None
    decision = plan_dongtian_next_team(snapshot,
        defender_scores=defender_scores,
        supported_actions=DONGTIAN_VERIFIED_SEATING_ACTIONS)
    if decision.get('status') != 'no_safe_target':
        return None
    return {
        'result': 'partial', 'status': 'unseated_deferred', 'completed': False,
        'reason': 'no_verified_friendly_seating_route',
        'seated_team_ids': state['seated_team_ids'],
        'remaining_team_ids': state['idle_team_ids'],
        'planning_scope': sorted(DONGTIAN_VERIFIED_SEATING_ACTIONS),
        'unsupported_routes': ['challenge_seat', 'conquer_enemy_fudi'],
        'unsupported_routes_pending': True,
        'next_time': next_dongtian_seating_at(now).strftime('%Y-%m-%d %H:%M:%S'),
    }


def execute_dongtian_seating_job(
    runner: Any,
    payload: Mapping[str, Any] | None = None,
    *,
    snapshot_reader: Callable[[], Mapping[str, Any]] = read_dongtian_snapshot,
) -> str:
    """Close the idempotent all-seated branch; fail closed before unsafe GUI.

    The friend-swap action path is deliberately not synthesized here: only two
    occupied attendant hitboxes currently have real click evidence, while the
    permanent policy requires the true minimum across every occupied seat in
    a location.  A partial scan must never kick a player.
    """

    task_id = str((payload or {}).get("__scheduler_task_id") or DONGTIAN_SEATING_TASK_ID)
    snapshot = snapshot_reader()
    state = classify_dongtian_team_seating(snapshot)
    if not state["ok"]:
        raise RuntimeError(f"洞天_上座：{state['reason']}")
    if state["status"] != "all_seated":
        raise RuntimeError(
            "洞天_上座：检测到空闲队伍，但全地点当前最低仙侣战力扫描尚未具备完整真实落点；"
            "按3队80%安全规则拒绝从部分候选中换位"
        )

    runner._persist_scheduler_task_next_time(task_id, next_dongtian_seating_at().strftime("%Y-%m-%d %H:%M:%S"))
    runner._log(
        "success",
        "洞天_上座：Runtime 已确认1/2/3队全部在座；保留现有座位，已安排下次固定检查",
    )
    return "success"


def _dongtian_seat_defender_identity(snapshot: Mapping[str, Any], key: str) -> tuple[Any, Any] | None:
    """Return the current (guarder_type, guarder_role_id) of ``mine:quality:seat``."""
    mine_id, quality, seat_id = (int(part) for part in key.split(":"))
    mine = next((m for m in snapshot.get("mines") or [] if isinstance(m, Mapping) and m.get("id") == mine_id), None)
    seat = next((s for s in (mine or {}).get("seats") or []
                 if isinstance(s, Mapping) and s.get("quality") == quality and s.get("id") == seat_id), None)
    if seat is None or seat.get("complete") is not True or seat.get("guarder_present") is not True:
        return None
    role_id = seat.get("guarder_role_id")
    if isinstance(role_id, bool) or not isinstance(role_id, int):
        return None
    return seat.get("guarder_type"), role_id


def bind_dongtian_defender_scores(
    before: Mapping[str, Any],
    after: Mapping[str, Any],
    scanned: Mapping[str, int],
    master_role_ids: Mapping[str, Any] | None = None,
) -> tuple[dict[str, int], dict[str, tuple[Any, Any]]]:
    """Bind scanned scores only to a defender proven unchanged across the scan.

    A key is kept when ``before`` (the snapshot the planner used) and ``after``
    (read after the scan) both hold the same complete identity and, for a
    master seat, the detail's ``guarder_role_id`` equals that identity. Unknown
    or changed keys are dropped so their score never reaches the planner.
    Follower details expose no occupant id, so an A-B-A change inside the scan
    window remains undetectable.
    """
    scores: dict[str, int] = {}
    identities: dict[str, tuple[Any, Any]] = {}
    for key, score in scanned.items():
        identity = _dongtian_seat_defender_identity(before, key)
        if identity is None or _dongtian_seat_defender_identity(after, key) != identity:
            continue
        if key.split(":")[1] == "1":
            detail_role_id = (master_role_ids or {}).get(key)
            if isinstance(detail_role_id, bool) or detail_role_id != identity[1]:
                continue
        scores[key] = score
        identities[key] = identity
    return scores, identities


def retain_dongtian_defender_scores(
    snapshot: Mapping[str, Any], scores: Mapping[str, int], identities: Mapping[str, tuple[Any, Any]],
) -> dict[str, int]:
    """Keep only scores whose seat still holds the same defender in ``snapshot``."""
    return {
        key: score for key, score in scores.items()
        if key in identities and _dongtian_seat_defender_identity(snapshot, key) == identities[key]
    }


def execute_dongtian_seating_runtime_job(
    runner: Any,
    ctx: Mapping[str, Any],
    stop_event: threading.Event,
    payload: Mapping[str, Any] | None = None,
    *,
    snapshot_reader: Callable[[], Mapping[str, Any]] = read_dongtian_snapshot,
    probe_reader: Callable[..., Mapping[str, Any]] = read_dongtian_seating_probe,
):
    """Seat idle teams through verified vacancies or staged friendly swaps.

    Read missing defender facts, prepare a safe destination for a displaced
    ally, and verify both seats after exchange. Unsupported conquest/master
    swap routes still stop with their exact decision and preserve the UI.
    """

    task_id = str((payload or {}).get("__scheduler_task_id") or DONGTIAN_SEATING_TASK_ID)
    probe = dict(probe_reader())
    probe_state = classify_dongtian_team_seating(probe)
    if probe_state["ok"] and probe_state["status"] == "all_seated":
        return execute_dongtian_seating_job(
            runner, {"__scheduler_task_id": task_id}, snapshot_reader=lambda: probe,
        )
    snapshot = dict(snapshot_reader())
    state = classify_dongtian_team_seating(snapshot)
    if not state["ok"]:
        raise RuntimeError(f"洞天_上座：{state['reason']}")
    if state["status"] == "all_seated":
        return execute_dongtian_seating_job(
            runner,
            {"__scheduler_task_id": task_id},
            snapshot_reader=lambda: snapshot,
        )

    asset_tree_path = ctx.get("asset_tree_path")
    if not isinstance(asset_tree_path, Path):
        raise RuntimeError("洞天_上座：缺少资产树路径")
    context = runner._behavior_tree_context(
        dict(ctx),
        asset_tree_path,
        stop_event=stop_event,
    )
    placements = 0
    defender_scores: dict[str, int] = {}
    defender_identities: dict[str, tuple[Any, Any]] = {}
    unbound_rescanned = False
    vacancy_replans = 0
    credited_defender_seats: set[str] = set()
    while True:
        # The initial read or the previous placement's full postcondition
        # supplies fresh places and teams; do not repeat that expensive read.
        state = classify_dongtian_team_seating(snapshot)
        if not state["ok"]:
            raise RuntimeError(f"洞天_上座：{state['reason']}")
        if state["status"] == "all_seated":
            runner._persist_scheduler_task_next_time(task_id, next_dongtian_seating_at().strftime("%Y-%m-%d %H:%M:%S"))
            runner._log(
                "success",
                f"洞天_上座：Runtime 已确认1/2/3队全部在座；本轮完成入座 {placements} 队，已安排下次固定检查",
            )
            return "success"
        if not dongtian_activity_open():
            # Outside 10-22 the game refuses every place click; the seat
            # cannot change until the next fixed check inside the window.
            from datetime import datetime
            next_time = next_dongtian_seating_at(datetime.now())
            runner._persist_scheduler_task_next_time(task_id, next_time.strftime("%Y-%m-%d %H:%M:%S"))
            runner._log(
                "warning",
                f"洞天_上座：存在空闲队伍 {state['idle_team_ids']}，但当前非洞天活动时间（10-22点），"
                f"本轮入座 {placements} 队；已安排 {next_time:%Y-%m-%d %H:%M} 固定检查",
            )
            return "skipped"

        from backend.core.fanxiu.data_annotation.dongtian_seating_plan import plan_dongtian_next_team
        # Every snapshot (scan reread or placement postcondition) invalidates
        # scores whose seat no longer holds the bound defender.
        defender_scores = retain_dongtian_defender_scores(snapshot, defender_scores, defender_identities)
        defender_identities = {key: defender_identities[key] for key in defender_scores}
        # This executor has real empty-seat and staged-friendly-swap routes.
        # Neutral/conquest battles remain research capabilities, not reasons
        # to strand idle teams when a lower-preference verified vacancy exists.
        decision = plan_dongtian_next_team(snapshot, defender_scores=defender_scores,
            supported_actions=DONGTIAN_VERIFIED_SEATING_ACTIONS)
        if decision.get('status') == 'no_safe_target':
            deferred = build_dongtian_unseated_deferral(snapshot, defender_scores=defender_scores)
            if deferred is None:
                raise RuntimeError('洞天_上座：无目标状态未获完整当前事实确认，保留现场')
            runner._persist_scheduler_task_next_time(task_id, deferred['next_time'])
            runner._log('warning',
                f"洞天_上座：已在座{deferred['seated_team_ids']}，待入座{deferred['remaining_team_ids']}；"
                '当前已验证本方路线无可执行目标，未开放挑战或征服，未提交动作、未写三队完成；'
                f"合法部分完成，下次固定检查{deferred['next_time']}")
            return deferred
        if decision.get("status") == "needs_defender_scores":
            mine_id = int(decision["mine_id"])
            mine = next(m for m in snapshot["mines"] if m["id"] == mine_id)
            yield from open_dongtian_seating_place(context, mine_id)
            scanned, master_role_ids = yield from inspect_dongtian_place_defenders(
                context, mine_id, group=int(mine["config_group"]), seat_keys=list(decision["seat_keys"]),
            )
            before = snapshot
            snapshot = dict(snapshot_reader())
            bound, identities = bind_dongtian_defender_scores(before, snapshot, scanned, master_role_ids)
            unbound = sorted(set(scanned) - set(bound))
            if unbound:
                # A changed occupant justifies one rescan; a persistently
                # unknown identity must not loop the GUI scan.
                if unbound_rescanned:
                    raise RuntimeError(f"洞天_上座：守军身份扫描前后不一致或未知，保留现场：{unbound}")
                unbound_rescanned = True
                runner._log("warning", f"洞天_上座：守军身份未确认，丢弃评分并重读：{unbound}")
            defender_scores.update(bound)
            defender_identities.update(identities)
            new_seats = set(bound) - credited_defender_seats
            if new_seats:
                credited_defender_seats.update(new_seats)
                runner.renew_job_liveness_lease(
                    DONGTIAN_SEATING_PROGRESS_LEASE_SECONDS,
                    f"洞天地点 {mine_id} 新核实 {len(new_seats)} 个守军位，累计 {len(credited_defender_seats)} 个",
                )
            continue
        try:
            if decision.get("status") == "needs_friend_swap_research":
                snapshot = yield from seat_dongtian_team_by_friendly_swap(context, snapshot, decision, defender_scores)
            elif decision.get("status") == "ready" and decision.get("action") == "occupy_empty":
                yield from open_dongtian_empty_seat(context, decision)
                snapshot = yield from occupy_dongtian_empty_seat(context, decision)
            else:
                raise RuntimeError(f"洞天_上座：当前计划尚缺真实执行分支：{decision}")
        except DongtianEmptySeatChanged as exc:
            # A verified competing claim permits replanning. Unknown outcomes
            # remain errors because replay could duplicate a submitted action.
            vacancy_replans += 1
            if vacancy_replans > 3:
                raise RuntimeError('洞天空席连续变化超过三次，保留现场') from exc
            source = exc.source_scene_id
            if source != 341:
                title = '返回' if source == 607 else '关闭'
                yield from context.wait_click_then_scene(source, title, 341, max_clicks=1)
            else:
                yield from context.wait_scene_exact([341], timeout=15)
            snapshot = dict(exc.snapshot)
            boundary = '提交后确认其他角色占领、当前队伍仍空闲' if exc.submitted else '提交前目标已变化'
            runner._log('warning', f'洞天空席：{boundary}，按当前完整事实重规划：{exc.decision}')
            continue
        placements += 1
        vacancy_replans = 0
        runner.renew_job_liveness_lease(
            DONGTIAN_SEATING_PROGRESS_LEASE_SECONDS,
            f"洞天已核实队伍 {decision['team_id']} 入座",
        )



__all__ = [
    "DONGTIAN_SEATING_TASK_ID",
    "classify_dongtian_team_seating",
    "choose_dongtian_empty_follower_target",
    "validate_dongtian_empty_follower_target",
    "execute_dongtian_seating_job",
    "execute_dongtian_seating_runtime_job",
]
