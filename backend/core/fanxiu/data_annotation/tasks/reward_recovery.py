"""找回：仅领取免费奖励，以日常入口「领」消失为完成事实。"""
from __future__ import annotations

STAGE_ID = "reward-recovery"
STAGE_VERSION = "3"
DAILY_SCENE = 69
RECOVERY_SCENES = (793, 794)
REWARD_OVERLAY_SCENE = 227


def daily_has_recovery_reward(context):
    match = yield from context.wait_scene([DAILY_SCENE], wait=5)
    if match.scene_id != DAILY_SCENE:
        raise RuntimeError("找回：未确认日常页面，不能判定无奖励")
    # 全部找回后整个入口会消失，页面身份由 wait_scene 确认。
    frame = context.cur_frame()
    if context.shape_score(DAILY_SCENE, "奖励找回文字", frame_data_url=frame) < 100:
        return False
    return context.find_ocr_text(
        DAILY_SCENE, "领", in_shapes=["奖励找回/可领取"],
        crop=True, padding=4, frame_data_url=frame,
    ) is not None


def finish_submitted_free_recovery(context):
    """Close the result of a known free claim and verify its daily badge."""
    match = yield from context.wait_scene_exact(
        [REWARD_OVERLAY_SCENE], timeout=15, observation_scenes=RECOVERY_SCENES,
        label="找回：等待免费找回结果",
    )
    # 免费请求异步回包；原页面 #794 仍可短暂命中，不能作为领取结果。
    if match.scene_id == REWARD_OVERLAY_SCENE:
        match = yield from context.wait_click_then_scene(
            REWARD_OVERLAY_SCENE, "继续", 794, timeout=15,
            allow_already_at_target=True,
            label="找回：关闭奖励过场并确认结果页",
        )
    yield from context.wait_click_then_scene(
        match.scene_id, "返回", DAILY_SCENE, timeout=8,
        label="找回：返回日常并确认落点",
    )
    if (yield from daily_has_recovery_reward(context)):
        raise RuntimeError("找回：一键免费后入口仍有领，保留现场待检查")


def recover_rewards(context):
    """整单重入先返回日常重新判断；一轮最多点击一次一键免费。

    「已找回部分」只说明列表中的一项状态，不能替代入口完成判据。
    不点击任何付费找回按钮；完成后回到 #34 才返回组件凭证。
    """
    match = yield from context.wait_scene(
        [DAILY_SCENE, *RECOVERY_SCENES, REWARD_OVERLAY_SCENE, 34], wait=5,
        label="找回：确认当前页面",
    )
    if match.scene_id == REWARD_OVERLAY_SCENE:
        yield from finish_submitted_free_recovery(context)
    elif match.scene_id in RECOVERY_SCENES:
        yield from context.wait_click_then_scene(
            match.scene_id, "返回", DAILY_SCENE, timeout=8,
            label="找回：返回日常并确认落点",
        )
    yield from context.go_scene(DAILY_SCENE)

    claimed = False
    if (yield from daily_has_recovery_reward(context)):
        yield from context.wait_click(DAILY_SCENE, "奖励找回")
        match = yield from context.wait_scene(list(RECOVERY_SCENES), wait=8)
        if match.scene_id not in RECOVERY_SCENES:
            raise RuntimeError(f"找回：进入了非预期页面 #{match.scene_id}")
        yield from context.wait_click(match.scene_id, "一键免费")
        yield from finish_submitted_free_recovery(context)
        claimed = True

    yield from context.wait_click(DAILY_SCENE, "退出")
    match = yield from context.wait_scene([34], wait=8)
    if match.scene_id != 34:
        raise RuntimeError("找回：完成后未返回 #34")
    return {"result": "success", "outcome": "claimed" if claimed else "absent",
            "claim_badge_present": False, "scene_id": 34}
