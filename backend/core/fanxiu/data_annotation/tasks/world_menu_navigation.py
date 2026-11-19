from __future__ import annotations

"""Standard navigation through the dynamic #34 lower function menu."""

from typing import Any, Iterable

from backend.core.fanxiu.instrumentation.world_menu import read_world_menu_snapshot
from backend.core.fanxiu.runtime_gui.world_menu import plan_world_menu_click


def open_world_menu_function(
    context: Any,
    target: str | int,
    *,
    expected_scene_ids: Iterable[int],
    timeout_seconds: float = 20.0,
    retry_if_menu_dismissed: bool = False,
):
    """Open a menu function and return only a verified destination.

    A menu click may merely dismiss a tip and leave the world visible.
    For navigation that opts in, rebuild the menu from fresh evidence once
    after that landing. Never retry from an unrelated page.
    """

    expected = tuple(dict.fromkeys(int(value) for value in expected_scene_ids))
    if not expected:
        raise ValueError("下拉菜单导航必须声明独立后继场景")
    for attempt in range(2 if retry_if_menu_dismissed else 1):
        yield from _click_world_menu_function(context, target, expected, timeout_seconds)
        match = yield from context.wait_scene(
            expected, wait=timeout_seconds,
            label=f"下拉菜单：等待功能 {target} 后继",
        )
        if match.scene_id in expected:
            return match
        if not (retry_if_menu_dismissed and attempt == 0 and match.scene_id == 34):
            expected_text = "/".join(f"#{scene}" for scene in expected)
            raise RuntimeError(
                f"下拉菜单功能 {target} 未就绪：期望 {expected_text}，实际 #{match.scene_id}"
            )


def _click_world_menu_function(context, target, expected, timeout_seconds):
    # #34's shared world artwork also matches an already expanded #35.
    # Re-entry must establish the more specific state before toggling it.
    if not context.match_view(35, frame_data_url=context.cur_frame(update=True))[0]:
        yield from context.go_scene(34)
        if not context.match_view(35, frame_data_url=context.cur_frame(update=True))[0]:
            yield from context.wait_click(34, "打开下方菜单")
    _wait_scene_match = yield from context.wait_scene_exact(
        [35], timeout=timeout_seconds, observation_scenes=[34], label="下拉菜单：等待展开",
    )
    (scene_id, score, frame) = (
        (_wait_scene_match.scene_id, _wait_scene_match.score, _wait_scene_match.frame_data_url)
        if _wait_scene_match is not None else (None, 0.0, context.frame_data_url or "")
    )
    if scene_id != 35 or float(score or 0.0) < 80.0:
        raise RuntimeError(f"下拉菜单未可靠展开：scene={scene_id}, score={score}")
    snapshot = read_world_menu_snapshot()
    tokens = context.ocr_tokens_in_shapes(35, ("菜单",), frame_data_url=frame)
    plan = plan_world_menu_click(
        snapshot,
        target,
        tokens,
        expected_scene_ids=expected,
    )
    if plan.status == "insufficient_geometry":
        # Full-frame OCR can lose a menu label against animated world art.
        # Re-read the same observed menu crop before declaring it unlocatable.
        tokens = context.ocr_tokens_in_shapes(
            35, ("菜单",), frame_data_url=frame, crop=True,
        )
        plan = plan_world_menu_click(
            snapshot, target, tokens, expected_scene_ids=expected,
        )
    if not plan.ready or plan.point is None:
        raise RuntimeError(f"下拉菜单目标无法安全定位：{plan.reason}")
    context.click_frame_point(35, *plan.point)


__all__ = ["open_world_menu_function"]
