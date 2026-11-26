from __future__ import annotations

"""Claim Beast Abyss task rewards through its verified GUI contract.

The page adapter supplies an activity-specific claimed label and progress
region. Unmet tasks can navigate elsewhere, so every claim needs fresh
progress authorization; the third-row title observes list advancement.
"""

from collections.abc import Generator, Iterable, Mapping
from dataclasses import dataclass
import re
from typing import Any

from backend.core.fanxiu.data_annotation.tasks.task_reward_rows import claim_task_rows_by_ocr


BEAST_ABYSS_EXPLORE_SCENE_ID = 657
BEAST_ABYSS_TASK_SCENE_ID = 664
BEAST_ABYSS_HOME_SCENE_ID = 535


@dataclass(frozen=True)
class BeastAbyssTaskRewardAssets:
    """UI contract owned by the Beast Abyss task-reward adapter."""

    home_scene_id: int = BEAST_ABYSS_HOME_SCENE_ID
    explore_scene_id: int = BEAST_ABYSS_EXPLORE_SCENE_ID
    task_scene_id: int = BEAST_ABYSS_TASK_SCENE_ID
    task_entry_shape: str = "任务"
    tab_region_shape: str = "奖励tab"
    first_row_shape: str = "首条任务进度区"
    observer_shape: str = "第三行任务标题"
    progress_shape: str = "首条任务状态"
    claimed_shape: str = "首条任务已完成"
    home_tab_shape: str = "兽渊探秘页签"


@dataclass(frozen=True)
class BeastAbyssRewardTab:
    title: str
    center_x: float
    center_y: float


DEFAULT_BEAST_ABYSS_TASK_REWARD_ASSETS = BeastAbyssTaskRewardAssets()


def _view_id(value: Any) -> int | None:
    value = getattr(value, "id", value)
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _normalized_ocr_text(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).strip()


def discover_beast_abyss_reward_tabs(
    lines: Iterable[Mapping[str, Any]],
    *,
    minimum_score: float = 0.80,
) -> tuple[BeastAbyssRewardTab, ...]:
    """Extract current Beast Abyss tabs from one bounded OCR scan."""

    tabs: list[BeastAbyssRewardTab] = []
    seen: set[str] = set()
    for raw in lines:
        title = _normalized_ocr_text(raw.get("text"))
        score = float(raw.get("score") or 0.0)
        if not title or title == "领" or score < float(minimum_score):
            continue
        try:
            x = float(raw.get("x"))
            y = float(raw.get("y"))
            w = float(raw.get("w"))
            h = float(raw.get("h"))
        except (TypeError, ValueError):
            continue
        if w <= 0 or h <= 0 or title in seen:
            continue
        seen.add(title)
        tabs.append(BeastAbyssRewardTab(title, x + w / 2, y + h / 2))
    return tuple(sorted(tabs, key=lambda item: item.center_x))


def _open_beast_abyss_task_page(
    context: Any,
    assets: BeastAbyssTaskRewardAssets,
) -> Generator[Any, None, None]:
    _wait_scene_match = yield from context.wait_scene((assets.home_scene_id, assets.explore_scene_id, assets.task_scene_id), wait=5.0, required=False)
    (scene_id, _score, _frame) = (
        (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
        if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
    )
    if int(scene_id or 0) == assets.explore_scene_id:
        landed = yield from context.wait_click_then_scene(
            assets.explore_scene_id,
            "返回",
            (assets.home_scene_id,),
            timeout=20.0,
            label="兽渊任务奖励：探查页返回封面",
        )
        scene_id = _view_id(landed)
    if int(scene_id or 0) == assets.home_scene_id:
        landed = yield from context.wait_click_then_scene(
            assets.home_scene_id,
            assets.task_entry_shape,
            (assets.task_scene_id,),
            timeout=20.0,
            label="兽渊任务奖励：进入任务页",
        )
        scene_id = _view_id(landed)
    if int(scene_id or 0) != assets.task_scene_id:
        raise RuntimeError(
            "兽渊任务奖励要求从封面、探查页或任务页开始："
            f"scene={scene_id}"
        )


def _return_to_beast_abyss_home(
    context: Any,
    assets: BeastAbyssTaskRewardAssets,
) -> Generator[Any, None, None]:
    landed = yield from context.wait_click_then_scene(
        assets.task_scene_id,
        assets.home_tab_shape,
        (assets.home_scene_id,),
        timeout=20.0,
        label="兽渊任务奖励：返回活动封面",
    )
    if _view_id(landed) != assets.home_scene_id:
        raise RuntimeError("兽渊任务奖励：未返回活动封面")


def claim_beast_abyss_task_rewards(
    context: Any,
    *,
    assets: BeastAbyssTaskRewardAssets = DEFAULT_BEAST_ABYSS_TASK_REWARD_ASSETS,
    activity_id: int | None = None,
    click_settle_seconds: float = 3.0,
    no_change_confirmations: int = 3,
    max_clicks_per_tab: int = 30,
) -> Generator[Any, None, dict[str, Any]]:
    """Claim each tab, binding optional native facts to its visible first row.

    Unmet cultivation tasks navigate out of the activity when clicked. Read
    each first-row progress before clicking; the grey ``已完成`` row is the
    claimed state on this page. The third-row title measures list advancement.
    """

    confirmations = max(1, int(no_change_confirmations))
    click_limit = max(confirmations, int(max_clicks_per_tab))
    yield from _open_beast_abyss_task_page(context, assets)

    _wait_scene_match = yield from context.wait_scene((assets.task_scene_id,), wait=5.0, required=False)
    (scene_id, score, frame) = (
        (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
        if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
    )
    if int(scene_id or 0) != assets.task_scene_id or float(score or 0.0) < 80.0:
        raise RuntimeError("兽渊任务奖励：任务页场景身份无效")
    lines = context.ocr_lines_in_shapes(
        assets.task_scene_id,
        (assets.tab_region_shape,),
        padding=0,
        frame_data_url=frame,
    )
    tabs = discover_beast_abyss_reward_tabs(lines)
    if {tab.title for tab in tabs} != {"榜单", "积分", "修炼"} or len(tabs) != 3:
        raise RuntimeError("兽渊任务奖励：必须完整且唯一识别榜单、积分、修炼三页签")

    results: list[dict[str, Any]] = []
    for tab in tabs:
        context.click_frame_point(
            assets.task_scene_id,
            tab.center_x,
            tab.center_y,
        )
        yield from context.wait_action_settle(0.8)
        selected_configs = None
        def native_progress(frame, subtype={'榜单': 1, '积分': 2, '修炼': 3}[tab.title]):
            nonlocal selected_configs
            if activity_id is None:
                return None
            from backend.core.fanxiu.activity.beast_abyss_task_state import (
                read_beast_task_head, resolve_beast_task_configs,
            )
            if selected_configs is None:
                selected_configs = resolve_beast_task_configs(int(activity_id), subtype)
            head = read_beast_task_head(int(activity_id), subtype, configs=selected_configs)
            lines = context.ocr_lines_in_shapes(
                assets.task_scene_id, [assets.first_row_shape],
                frame_data_url=frame, crop=True, padding=0,
            )
            # 洲/渊 is the observed glyph variant on this verified page.
            # Keep the entire task name, including its tier numeral, exact.
            expected = _normalized_ocr_text(head['name']).replace('兽洲', '兽渊')
            visible = [_normalized_ocr_text(row.get('text')).replace('兽洲', '兽渊') for row in lines]
            if expected not in visible:
                return None
            return bool(head['claimable']), f"task:{head['task_id']}:claimable={head['claimable']}"
        result = yield from claim_task_rows_by_ocr(
            context, scene_id=assets.task_scene_id,
            first_row_shape=assets.first_row_shape, observer_shape=assets.observer_shape,
            progress_shape=assets.progress_shape, claimed_texts=("已完成",),
            claimed_shape=assets.claimed_shape,
            require_ratio_separator=True, claimable_confirmations=2,
            progress_observer=native_progress if activity_id is not None else None,
            progress_context_shape=assets.first_row_shape,
            progress_ocr_options={'text_det_thresh': 0.2, 'text_det_box_thresh': 0.2},
            progress_ocr_padding=16, progress_ocr_min_score=0.7,
            progress_ocr_prefer_padded=True,
            label=f"兽渊任务奖励：Tab「{tab.title}」",
            click_settle_seconds=click_settle_seconds,
            no_change_confirmations=confirmations, max_clicks=click_limit,
        )
        results.append({"tab": tab.title, **result})

    if any(item.get("reason") != "no_claimable_reward" for item in results):
        raise RuntimeError("兽渊任务奖励：领取循环未证明三页签全部无可领项，保留现场")

    yield from _return_to_beast_abyss_home(context, assets)
    return {
        "checked": True,
        "gui_opened": True,
        "tabs": [item.title for item in tabs],
        "tab_results": results,
        "detected_advances": sum(item["detected_advances"] for item in results),
        "remaining_claimable": [],
    }


__all__ = [
    "BeastAbyssTaskRewardAssets",
    "DEFAULT_BEAST_ABYSS_TASK_REWARD_ASSETS",
    "claim_beast_abyss_task_rewards",
    "discover_beast_abyss_reward_tabs",
]
