from __future__ import annotations

"""Shared NPC gift/return-gift cycle; only explicitly configured themes opt in.

Scene assets own geometry. The caller owns theme lifetime and recipient policy.
The all-select route is restricted to a verified single-gift theme screen; it is
not an adapter for arbitrary flower inventories or recipient planning.
"""

from dataclasses import dataclass
import base64
import io
import time

from PIL import Image

from backend.core.fanxiu.instrumentation.backpack import read_backpack_item_counts


@dataclass(frozen=True)
class ThemeNpcGiftSpec:
    recipient: str
    item_id: int
    item_name: str
    cover_scene: int
    entry_shape: str
    single_gift_screen: bool = False


XIANYUAN_GIFT = ThemeNpcGiftSpec(
    "仙园仙尊", 7020030, "游宴趣闻", 630, "寻访仙尊", True,
)


def _wait(context, scenes, wait=5):
    return (yield from context.wait_scene_exact(
        scenes, timeout=wait, label="仙缘赠礼目标页确认"))


def _count(spec):
    counts, _ = read_backpack_item_counts(
        [spec.item_id], manager_key="theme-npc-gift", force_refresh=True,
    )
    return int(counts[spec.item_id])


def _text(context, scene, shape, frame=None):
    return "".join(context.ocr_text_in_shapes(
        scene, [shape], frame_data_url=frame or context.cur_frame(update=True),
    ).split())


def _recipient(context, scene, shape, spec, frame=None):
    """Read identity on ``frame`` (the matched page) when given, never a later frame."""
    if spec.recipient not in _text(context, scene, shape, frame):
        raise RuntimeError(f"仙缘赠礼：#{scene} 收礼人物无法确认为 {spec.recipient}")


def _all_selected(context):
    """Read the green tick inside the annotated all-select control."""
    box = context.shape(759, "全选").raw
    frame = context.cur_frame(update=True)
    im = Image.open(io.BytesIO(base64.b64decode(frame.split(",", 1)[1]))).convert("RGB")
    w, h = im.size
    crop = im.crop((int(box["x"]*w), int(box["y"]*h),
                    int((box["x"]+box["w"])*w), int((box["y"]+box["h"])*h)))
    return sum(g > r*1.25 and g > b*1.08 and g > 95 for r, g, b in crop.getdata()) >= 20


def claim_npc_return_gifts(context, spec=XIANYUAN_GIFT, *, completion_reader=None,
                           recipient_reader=None, individual_claim=None):
    """Claim once; optionally prove completion from the caller's native facts.

    The bag shell loads before the reward list: wait for its action, never
    classify an empty loading frame as completion.
    """
    yield from _wait(context, [762], wait=15)
    def require_recipient():
        if recipient_reader is None:
            _recipient(context, 762, "人物名称", spec)
        elif recipient_reader() is not True:
            raise RuntimeError('仙缘回礼当前原生人物身份未确认')
    require_recipient()
    claimed = False
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        button = _text(context, 762, "一键领取")
        if "前往送礼" in button or button in ('重置礼物', '重置回礼'):
            if completion_reader is not None and not completion_reader():
                # The client exposes OneGetBtn only above its configured
                # reward-count threshold. GiftBtn is independent navigation;
                # a small remainder must use native-verified item controls.
                if individual_claim is not None and not claimed:
                    require_recipient()
                    yield from individual_claim()
                    claimed = True
                    if completion_reader():
                        return {'claimed': True, 'verified': True, 'native_verified': True}
                raise RuntimeError('仙缘回礼按钮与原生领取状态不一致')
            return {"claimed": claimed, "verified": True,
                    "reset_available": button in ('重置礼物', '重置回礼')}
        if "键领取" in button and not claimed:
            yield from context.wait_click(762, "一键领取", before_click=require_recipient)
            claimed = True
        yield from context.wait_action_settle(1)
        if claimed and completion_reader is not None and completion_reader():
            return {"claimed": True, "verified": True, "native_verified": True}
    raise RuntimeError("仙缘回礼未出现已领完的前往送礼按钮")


def finish_npc_gift_result(context, spec):
    """Advance the result animation, then actually close it and open the bag.

    NpcFavorChangeView's background click advances states 1/2/3 before
    state 4 can close. A click is not proof of leaving #760. Each bounded
    step re-observes the real page and never submits another gift.
    """
    for _ in range(7):
        current = yield from _wait(context, [760, 761, 762, 951], wait=15)
        if int(current) == 762:
            return current
        if int(current) == 951:
            # 查看礼物 can briefly expose the NPC world page before the bag
            # opens. Settle and re-observe; only a stable #951 is a landing.
            yield from context.wait_action_settle(1)
            current = yield from _wait(context, [762, 951], wait=15)
            if int(current) == 762:
                return current
            # A verified reset-favor gift can finish directly at its NPC's
            # world location, without a reward dialog. Reopen the same NPC's
            # bag through the permanent entry; never submit the gift again.
            if spec.cover_scene != 197:
                raise RuntimeError("主题人物驻留世界页的回礼入口尚未验收")
            _recipient(context, 951, '人物名称', spec, current.frame_data_url)
            from .xianyuan_gift_gui import (
                require_xianyuan_navigation_budget, open_selected_npc_detail,
            )
            require_xianyuan_navigation_budget(batch_seconds=240)
            yield from context.wait_click(951, '离开')
            yield from context.wait_scene_exact([34, 20, 661], timeout=20)
            yield from open_selected_npc_detail(context, name=spec.recipient)
            yield from context.wait_click(198, '储物袋页签')
            return (yield from _wait(context, [762], wait=20))
        if int(current) == 760:
            _recipient(context, 760, '收礼人物', spec)
            yield from context.wait_click(760, '关闭')
        else:
            yield from context.wait_click(761, '查看礼物')
        yield from context.wait_action_settle(1)
    raise RuntimeError('仙缘赠礼结果未在有界动画推进后进入人物储物袋')


def execute_theme_npc_gift(context, spec=XIANYUAN_GIFT):
    """One idempotent bounded round, ending at #34 only after verification.

    Each attempt re-enters the configured NPC. Existing gift results/rewards
    remain claimable from the NPC bag, so no saved GUI cursor is required.
    """
    if not spec.single_gift_screen:
        raise ValueError("只有实测仅含指定礼品的主题允许全选赠送")
    before = _count(spec)
    yield from context.go_scene(spec.cover_scene)
    yield from context.wait_click(spec.cover_scene, spec.entry_shape)
    yield from _wait(context, [198], wait=15)
    _recipient(context, 198, "人物名称", spec)
    if before:
        yield from context.wait_click(198, "前往")
        # Location travel includes a long animation, unlike ordinary popups.
        yield from _wait(context, [199], wait=45)
        yield from context.wait_click(199, "送礼")
        yield from _wait(context, [759], wait=15)
        _recipient(context, 759, "收礼人物", spec)
        if not _all_selected(context):
            yield from context.wait_click(759, "全选")
            yield from context.wait_action_settle(0.5)
        if not _all_selected(context):
            raise RuntimeError("仙缘赠礼：全选状态未确认")
        yield from context.wait_click(759, "赠送")
        yield from _wait(context, [760], wait=15)
        _recipient(context, 760, "收礼人物", spec)
        if _count(spec) != 0:
            raise RuntimeError("仙缘赠礼：赠送后指定礼品未清空")
        yield from finish_npc_gift_result(context, spec)
    else:
        # Empty gift stock does not imply that return gifts were claimed.
        yield from context.wait_click(198, "储物袋页签")
    rewards = yield from claim_npc_return_gifts(context, spec)
    after = _count(spec)
    if after:
        raise RuntimeError("仙缘赠礼收尾期间出现新礼品，需要重新核对")
    yield from context.wait_click(762, "关闭")
    yield from context.go_scene(34)
    return {"status": "round_complete", "gift_before": before,
            "gift_after": after, "rewards": rewards, "scene": 34}
