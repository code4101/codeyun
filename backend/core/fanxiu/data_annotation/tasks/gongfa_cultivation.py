"""功法书养成组件：悟境、通玄、法则均消耗已有材料至不足。

业务结果页必须显式继续，不属于弹窗守护。所有动作使用资产 scene/Shape；
只执行现场教学流程：快速融合、快速共鸣、悟境/通玄、法则、返回世界。
不进入单项共鸣详情。秘术的秘传页仅点亮有提示且持有功法书的卡片。
"""
from __future__ import annotations

import re
import time

BOOK = 781
# 书页会记住上次页签：从世界入口进入时可能停在自创等其它页签，此时是另一个真实页面，
# 必须先切回功法书页签再执行养成流程。
BOOK_OTHER_TAB = 800
STAGE_ID = "gongfa-cultivation"
STAGE_VERSION = "2"
TABS = ("剑修", "法修", "魔修", "体修", "仙术")
ENLIGHTENMENT = 786
ENLIGHTENMENT_RESULT = 787
TRANSCENDENCE = 788
TRANSCENDENCE_RESULT = 789
LAW_UPGRADE = 790
FUSION_RESULT = 783
SHARED_CONTINUE = 839
UPGRADES = {
    ENLIGHTENMENT: ("悟境", ENLIGHTENMENT_RESULT),
    TRANSCENDENCE: ("通玄", TRANSCENDENCE_RESULT),
    LAW_UPGRADE: ("升级", None),
}


def require_scene(context, scene_id):
    """等待动画中的专属身份完整出现，不点击全局回退识别出的通用页。"""
    for attempt in range(3):
        match = yield from context.wait_scene([scene_id], wait=8)
        if match.scene_id == scene_id:
            return match
        if attempt < 2:
            yield from context.wait_action_settle(.5)
            context.cur_frame(update=True)
    raise RuntimeError(f"功法升级：预期 #{scene_id}，实际 #{match.scene_id}")


def is_quick_fusion_result(context, match):
    if match.scene_id == FUSION_RESULT:
        return True
    if match.scene_id != SHARED_CONTINUE:
        return False
    # A banner can obscure the fusion title in full-frame OCR, leaving the
    # generic continue identity. Recheck the title crop on the action frame.
    title = context.ocr_text_in_shapes(
        FUSION_RESULT, ["功法融合标题"], frame_data_url=match.frame_data_url, crop=True,
    )
    return "功法融合" in "".join(title.split())


def parse_enlightenment_fusion_count(text: str) -> tuple[int, int] | None:
    """Parse the entire numeric Shape; a ratio embedded in overlay text is unsafe."""
    match = re.fullmatch(r"\s*([0-9]+)\s*[/／]\s*([0-9]+)\s*", text)
    if match is None or int(match[2]) <= 0:
        return None
    return int(match[1]), int(match[2])


def complete_current_upgrade(context, scene_id: int, *, max_actions: int = 100):
    """从当前悟境/通玄/法则页整单重入，材料不足才结束；不购买材料。

    每次读取独立数量 Shape，悟境/通玄显式处理结果页，法则原页刷新。
    下一轮核验材料实际减少；无进展或识别不明保留现场报错。
    """
    action, result_scene = UPGRADES[scene_id]
    previous = None
    actions = 0
    while True:
        yield from require_scene(context, scene_id)
        frame = context.cur_frame(update=True)
        if scene_id == ENLIGHTENMENT:
            terminal = context.ocr_text_in_shapes(
                scene_id, ["满级状态"], crop=True, padding=0, frame_data_url=frame,
            )
            if "大圆满" in re.sub(r"\s+", "", terminal):
                return {"upgrade": action, "actions": actions, "outcome": "max_level"}
        text = context.ocr_text_in_shapes(
            scene_id, ["材料数量"], crop=True, padding=0, frame_data_url=frame,
        )
        ratios = re.findall(r"(\d+)\s*[/／]\s*(\d+)", text)
        if len(ratios) != 1 or int(ratios[0][1]) <= 0:
            raise RuntimeError(f"功法{action}材料数量不明确：{text!r}")
        available, cost = map(int, ratios[0])
        if previous is not None and available >= previous:
            raise RuntimeError(f"功法{action}材料未减少：{previous}→{available}")
        if available < cost:
            return {"upgrade": action, "actions": actions,
                    "remaining": available, "required": cost}
        if scene_id == ENLIGHTENMENT:
            previous_ratio = None
            for attempt in range(5):
                fusion = context.ocr_text_in_shapes(
                    scene_id, ["融合次数"], crop=True, padding=0, frame_data_url=frame)
                ratio = parse_enlightenment_fusion_count(fusion)
                if ratio is not None and ratio == previous_ratio:
                    break
                previous_ratio = ratio
                if attempt < 4:
                    yield from context.wait_action_settle(0.5)
                    frame = context.cur_frame(update=True)
            else:
                from backend.core.fanxiu.data_annotation.scene_diagnostics import (
                    save_scene_diagnostic_frame,
                )

                evidence = save_scene_diagnostic_frame(
                    context.runner, frame, kind="gongfa_fusion_count",
                    label="悟境融合次数未稳定", expected_scene_ids=[scene_id],
                    matched_scene_id=scene_id,
                )
                raise RuntimeError(f"功法悟境融合次数不明确：{fusion!r}；原始帧={evidence}")
            fused, required = ratio
            if fused < required:
                return {"upgrade": action, "actions": actions, "outcome": "fusion_insufficient",
                        "fused": fused, "required_fusions": required}
        if actions >= max_actions:
            raise RuntimeError(f"功法{action}超过单次动作上限 {max_actions}")
        yield from context.wait_click(scene_id, action)
        if result_scene is not None:
            yield from require_scene(context, result_scene)
            yield from context.wait_click(result_scene, "继续")
        else:
            yield from context.wait_action_settle(1)
        previous = available
        actions += 1


def _book_name_ink_frame(frame: str) -> str:
    """Keep the colored book title and remove white and green floating text."""
    import base64
    import cv2
    import numpy as np

    pixels = cv2.imdecode(
        np.frombuffer(base64.b64decode(frame.split(",", 1)[1]), np.uint8),
        cv2.IMREAD_COLOR,
    ).astype(float)
    blue, green, red = cv2.split(pixels)
    ink = ((blue > red * 1.12) & (green > red * 1.12)) | (
        (red > green * 1.12) & (blue > green * 1.12))
    monochrome = np.where(ink, 0, 255).astype(np.uint8)
    encoded = base64.b64encode(cv2.imencode(".png", monochrome)[1]).decode()
    return "data:image/png;base64," + encoded


def _normalize_book_name(text: str) -> str:
    # OCR can omit the decorative separator in titles such as 心法·青锋映日.
    return re.sub(r"[\s·•・]", "", text)


def _read_candidate_book_name(context, item, frame: str, names: set[str]) -> str:
    field = "功法名称"
    raw = context.read_floating_item_field(item, field, padding=0, frame_data_url=frame)
    exact = [title for title in names if _normalize_book_name(raw) == _normalize_book_name(title)]
    if len(exact) == 1:
        return exact[0]
    raw = context.read_floating_item_field(
        item, field, padding=0, frame_data_url=_book_name_ink_frame(frame),
    )
    # A surviving overlay fragment may precede the complete colored title.
    # Only a unique, unabridged catalogue title can authorize opening it.
    normalized = _normalize_book_name(raw)
    suffixes = [title for title in names if normalized.endswith(_normalize_book_name(title))]
    if len(suffixes) == 1:
        return suffixes[0]
    raise RuntimeError(f"功法升级候选书名不明确：{raw!r}，保留现场")


def enter_candidate_upgrade(context, scene_id: int, book_name: str):
    """Bind the clicked book, then explicitly select its requested upgrade tab.

    Client list hints prioritize TongXuan; the detail's checkJumpRed instead
    prioritizes WuJing. Both hints can legitimately coexist on one book. Only
    the two known detail pages may be normalized, and identity is checked on
    both sides of the tab switch before any material-consuming operation.
    """
    expected_name = _normalize_book_name(book_name)
    if scene_id not in (ENLIGHTENMENT, TRANSCENDENCE) or not expected_name:
        raise ValueError("功法升级候选缺少明确书名或升级类型")
    match = yield from context.wait_scene_exact(
        [ENLIGHTENMENT, TRANSCENDENCE], timeout=20,
    )

    def verify_name(current_scene):
        for attempt in range(3):
            text = context.ocr_text_in_shapes(
                current_scene, ["功法名称"], crop=True, padding=0,
                frame_data_url=context.cur_frame(update=True),
                # 彩色书名与白色轮播公告重叠时，默认 OCRv4 会只读公告。
                # 实机 #786 验证 OCRv5 仍能读出完整书名；保持精确身份门禁。
                options={"ocr_version": "PP-OCRv5"},
            )
            if _normalize_book_name(text) == expected_name:
                return
            # 通知与书名同位置，等待并不能移除持续轮播。仅在原始 OCR
            # 未命中时提取蓝/青、紫色书名字形，去掉白色正文和绿色通知；
            # 不改变点击位置，处理后仍须完整精确匹配，未知颜色失败关闭。
            text = context.ocr_text_in_shapes(
                current_scene, ["功法名称"], crop=True, padding=0,
                frame_data_url=_book_name_ink_frame(context.cur_frame(update=True)),
                options={"ocr_version": "PP-OCRv5"},
            )
            if _normalize_book_name(text) == expected_name:
                return
            if attempt < 2:
                yield from context.wait_action_settle(.5)
        raise RuntimeError(f"功法升级书名不一致：预期 {book_name!r}，实际 {text!r}")

    yield from verify_name(match.scene_id)
    if match.scene_id != scene_id:
        shape = "通玄页签" if scene_id == TRANSCENDENCE else "悟境"
        yield from context.wait_click(match.scene_id, shape)
    yield from require_scene(context, scene_id)
    yield from verify_name(scene_id)


def activate_secret_legacy(context):
    """清理秘术→秘传的点亮提示；其它秘术分类留给各自业务规则。

    总页签与秘传页签红点只用于定位，实际候选由列表上的
    「点亮功法书」文字确认。一次只点亮一件，结果页继续后重新从
    功法书稳定入口观察；素材不足或页面不明确时保留现场报错。
    """
    actions = 0
    for _ in range(30):
        yield from require_scene(context, BOOK)
        if not context.shape_matches(
            BOOK, "秘术激活点", frame_data_url=context.cur_frame(update=True),
        ):
            return {"outcome": "clear", "actions": actions}
        yield from context.wait_click(BOOK, "秘术页签")
        match = yield from context.wait_scene([828, 826], wait=12)
        if match.scene_id == 828:
            yield from context.wait_click(828, "秘传")
            yield from require_scene(context, 826)
        elif match.scene_id != 826:
            raise RuntimeError(f"秘术页未进入秘传：#{match.scene_id}")

        frame = context.cur_frame(update=True)
        if not context.shape_matches(826, "秘传激活点", frame_data_url=frame):
            # 秘术总红点还可能属于绝招、双人、异能或斗技。
            yield from context.wait_click(826, "功法书页签")
            return {"outcome": "secret_legacy_clear", "actions": actions}
        candidate = yield from find_secret_legacy_candidate(context)
        if candidate is None:
            raise RuntimeError("秘传仍有提示，但列表未找到点亮功法书候选")
        context.click_ocr_text(
            826, "点亮功法书", in_shapes=["秘传列表"], crop=True,
            occurrence=0, frame_data_url=candidate,
        )
        yield from require_scene(context, 827)
        # The detail's title can identify #827 before its action text finishes
        # drawing. Require the same exact button in fresh frames; never repeat
        # the candidate click or weaken authorization to a scene-only match.
        deadline = time.monotonic() + 8
        observed = []
        while True:
            frame = context.cur_frame(update=True)
            button = context.ocr_text_in_shapes(
                827, ["点亮功法书"], crop=True, padding=0,
                frame_data_url=frame,
            )
            observed.append(button)
            if "点亮功法书" in button:
                break
            if time.monotonic() >= deadline:
                from backend.core.fanxiu.data_annotation.scene_diagnostics import save_scene_diagnostic_frame
                evidence = save_scene_diagnostic_frame(
                    context.runner, frame, kind='secret_legacy_response',
                    label='秘传点亮按钮未就绪', expected_scene_ids=[827], matched_scene_id=827)
                comparison = context.render_scene_comparison(evidence, 827)
                raise RuntimeError(f"秘传点亮按钮未就绪：OCR={observed!r}；"
                                   f"原始帧={evidence}；对比图={comparison}")
            yield from context.wait_action_settle(.4)
        yield from context.wait_click(827, "点亮功法书")
        yield from require_scene(context, 378)
        yield from context.wait_click(378, "继续")
        yield from context.wait_action_settle(1)
        # 点亮结果可能回到秘传或重置为功法书；都经已知页签回稳定入口。
        match = yield from context.wait_scene([BOOK, 826, 828], wait=12)
        if match.scene_id in (826, 828):
            yield from context.wait_click(match.scene_id, "功法书页签")
        yield from require_scene(context, BOOK)
        actions += 1
    raise RuntimeError("秘传点亮超过单次动作上限 30")


def find_secret_legacy_candidate(context):
    """在秘传连续列表中找一条真实可点亮提示，返回其原始帧。"""
    for direction in ("up", "down"):
        for _ in range(30):
            yield from require_scene(context, 826)
            frame = context.cur_frame(update=True)
            if context.find_ocr_text(
                826, "点亮功法书", in_shapes=["秘传列表"], crop=True,
                occurrence=0, frame_data_url=frame,
            ) is not None:
                return frame
            changed = yield from context.scroll_shape_content(
                826, "秘传列表", direction=direction,
            )
            if not changed:
                break
        else:
            raise RuntimeError("秘传列表滚动超过上限，未确认边界")
    return None


def quick_fusion(context, *, response_timeout=60.0):
    """Open the fusion batch, then observe its dedicated response despite queued tips.

    The tap only opens #782; fusion commits solely on its 确认, pressed once.
    Verify the book page and locate its Shape on a fresh frame before opening.
    Use the native tip baseline immediately before input so unrelated tips
    from prior stages cannot acknowledge the request. A timeout preserves
    uncertainty and its frame.
    """
    from backend.core.fanxiu.instrumentation.system_tips import read_system_tips_snapshot, new_system_tip_messages
    # The tab switch lands on #781 before the page accepts input.
    yield from context.wait_action_settle(1.0)
    before_tips = {}

    def capture_tip_baseline():
        before_tips.update(read_system_tips_snapshot())

    input_receipt = yield from context.wait_click(BOOK, "快速融合", before_click=capture_tip_baseline)
    deadline = time.monotonic() + response_timeout
    sampled_texts = []
    response_messages = set()
    feedback_frames = 0

    def empty_batch_response(current_tips):
        new_messages = new_system_tip_messages(before_tips, current_tips)
        response_messages.update(new_messages)
        marker = '暂无可融合功法'
        old_messages = [*before_tips.get('live_messages', []), *before_tips.get('queued_messages', [])]
        queued_response = (before_tips.get('complete') and current_tips.get('complete')
                           and before_tips.get('evidence') == current_tips.get('evidence')
                           and not any(marker in message for message in old_messages)
                           and any(marker in message for message in current_tips.get('queued_messages', [])))
        if not queued_response and not any(marker in message for message in new_messages):
            return None
        return {'outcome': 'nothing_to_fuse', 'submission_clicks': 1,
                'feedback_frames': feedback_frames, 'feedback_source': 'native_SystemTips_FIFO',
                'response_messages': [*new_messages, *current_tips.get('queued_messages', [])],
                'input_receipt': input_receipt}

    # OCR over multiple frames can outlive the transient SystemTips message.
    # Read the native queue as soon as the non-consuming opener returns, and
    # between early captures, before decoding any of those frames.
    early_frames = []
    for _ in range(4):
        if response := empty_batch_response(read_system_tips_snapshot()):
            return response
        early_frames.append(context.cur_frame(update=True))
    for frame in early_frames:
        feedback_frames += 1
        text = context.ocr_text_in_shapes(
            BOOK, ["操作反馈"], crop=True, padding=0, frame_data_url=frame)
        if "暂无可融合功法" in text:
            return {'outcome': 'nothing_to_fuse', 'submission_clicks': 1,
                    'feedback_frames': feedback_frames, 'feedback_source': 'immediate_frame'}
    while True:
        if response := empty_batch_response(read_system_tips_snapshot()):
            return response
        frame = context.cur_frame(update=True)
        matched, _, _ = context.match_view(782, frame_data_url=frame)
        if matched:
            break
        text = context.ocr_text_in_shapes(
            BOOK, ["操作反馈"], crop=True, padding=0, frame_data_url=frame)
        feedback_frames += 1
        sampled_texts.append(text)
        sampled_texts = sampled_texts[-16:]
        if "暂无可融合功法" in text:
            return {"outcome": "nothing_to_fuse", "submission_clicks": 1,
                    "feedback_frames": feedback_frames}
        if time.monotonic() >= deadline:
            from backend.core.fanxiu.data_annotation.scene_diagnostics import save_scene_diagnostic_frame
            evidence = save_scene_diagnostic_frame(
                context.runner, frame, kind='gongfa_fusion_response',
                label='快速融合响应未确认', expected_scene_ids=[BOOK, 782])
            raise RuntimeError(
                "快速融合提交 1 次未见空批次提示或确认框，禁止重放；"
                f"OCR={sampled_texts!r}；新提示={sorted(response_messages)!r}；响应帧={evidence}"
            )
        yield from context.wait_action_settle(0.25)
    yield from require_scene(context, 782)
    yield from context.wait_click(782, "确认")
    for _ in range(3):
        result = yield from context.wait_scene([FUSION_RESULT, SHARED_CONTINUE], wait=8, required=False)
        if result is not None and is_quick_fusion_result(context, result):
            context.click_shape(result.scene_id, "继续", frame_data_url=result.frame_data_url)
            break
        yield from context.wait_action_settle(0.5)
    else:
        raise RuntimeError("快速融合提交后未核验结果页，保留现场")
    yield from require_scene(context, BOOK)
    return {"outcome": "fused", "submission_clicks": 1,
            "feedback_frames": feedback_frames}


def quick_resonance(context):
    """只走藏书→快速共鸣→结果继续→返回，不进入各品质的单项共鸣。"""
    yield from context.wait_click(BOOK, "藏书")
    yield from context.wait_click(784, "快速共鸣")
    yield from context.wait_action_settle(1)
    match = yield from context.wait_scene_exact([785, 784], timeout=20)
    # 原生结果窗晚于藏书页的按钮回弹。首次见到 #784 不能立即判空，
    # 需在新帧上复核，否则结果窗稍后出现会让「返回」点错场景。
    for _ in range(3):
        if match.scene_id != 784:
            break
        yield from context.wait_action_settle(1)
        match = yield from context.wait_scene_exact([785, 784], timeout=20)
    if match.scene_id == 785:
        yield from context.wait_click(785, "继续")
        outcome = "resonated"
    elif match.scene_id == 784:
        # 原生批量入口在没有共鸣项时留在藏书；不扩展单项共鸣分支。
        outcome = "no_result_page"
    else:
        raise RuntimeError(f"快速共鸣出现未知页面 #{match.scene_id}")
    yield from require_scene(context, 784)
    yield from context.wait_click(784, "返回")
    yield from require_scene(context, BOOK)
    return {"outcome": outcome}


def active_book_tabs(context):
    frame = context.cur_frame(update=True)
    return [tab for tab in TABS if context.shape_matches(
        BOOK, tab + "激活点", frame_data_url=frame,
    )]


def visible_upgrade_candidate(context, *, names: set[str], frame_data_url=None, excluded=frozenset()):
    """在标注的左右列中解析重复 Shape；同屏多个提示时取一个完整实例。"""
    frame = frame_data_url or context.cur_frame(update=True)
    for title, scene in (("可悟境", ENLIGHTENMENT), ("可通玄", TRANSCENDENCE)):
        for column in ("左列", "右列"):
            container = "功法列表/" + column
            template = container + "/" + title
            items = context.find_floating_items_by_anchor_text(
                BOOK, template, "提示", title, container_shape=container,
                frame_data_url=frame, match_mode="contains", crop=True,
            )
            for item in items:
                if (context.floating_item_field_is_fully_inside(item, "提示", container)
                    and context.floating_item_field_is_fully_inside(item, "功法名称", container)):
                    if excluded:
                        name = _read_candidate_book_name(context, item, frame, names)
                        if (name, scene) in excluded:
                            continue
                    return item, scene
    return None


def find_upgrade_candidate(context, *, names: set[str], excluded=frozenset()):
    """使用连续列表的默认重叠滚动；先覆盖当前位置上方，再向下扫描。"""
    for direction in ("up", "down"):
        for _ in range(30):
            yield from require_scene(context, BOOK)
            candidate = visible_upgrade_candidate(context, excluded=excluded, names=names)
            if candidate is not None:
                return candidate
            changed = yield from context.scroll_shape_content(
                BOOK, "功法列表", direction=direction,
            )
            if not changed:
                break
        else:
            raise RuntimeError("功法列表滚动超过上限，未确认边界")
    return visible_upgrade_candidate(context, excluded=excluded, names=names)


def complete_book_tabs(context):
    from backend.core.fanxiu.catalog.gongfa import load_fanxiu_gongfa_runtime_index

    catalog = load_fanxiu_gongfa_runtime_index(rebuild_missing=False)
    names = {
        re.sub(r"\s+", "", card["name"]) for card in catalog["cards_by_id"].values()
        if card.get("name")
    }
    results = []
    restricted_tabs = set()
    for tab in TABS:
        excluded = set()
        if tab not in active_book_tabs(context):
            continue
        yield from context.wait_click(BOOK, tab)
        for _ in range(100):
            yield from require_scene(context, BOOK)
            if tab not in active_book_tabs(context):
                break
            candidate = yield from find_upgrade_candidate(context, excluded=excluded, names=names)
            if candidate is None:
                if excluded:
                    restricted_tabs.add(tab)
                    break
                raise RuntimeError(f"{tab}红点未消失，但列表未找到悟境/通玄候选")
            # Animated card highlights and scroll settling can hide the hint
            # in one frame. Reacquire from a fresh, confirmed book frame;
            # never click the stale instance found before this verification.
            for verification in range(3):
                yield from require_scene(context, BOOK)
                frame = context.cur_frame(update=True)
                candidate = visible_upgrade_candidate(
                    context, frame_data_url=frame, excluded=excluded, names=names)
                if candidate is not None:
                    break
                if verification < 2:
                    yield from context.wait_action_settle(.5)
            if candidate is None:
                # 重新观测可能已将唯一提示归入本轮融合不足名单。
                # 尚未点击，无副作用；回到有界完整搜索，不能复用旧候选。
                continue
            item, scene = candidate
            book_name = _read_candidate_book_name(context, item, frame, names)
            context.click_floating_item_field(item, "提示")
            yield from enter_candidate_upgrade(context, scene, book_name)
            result = yield from complete_current_upgrade(context, scene)
            if result.get("outcome") == "fusion_insufficient":
                excluded.add((book_name, scene))
            elif not result["actions"]:
                raise RuntimeError(f"{tab}可升级提示与材料数量不一致")
            results.append({"tab": tab, "book_name": book_name, **result})
            yield from context.wait_click(scene, "返回")
        else:
            raise RuntimeError(f"{tab}升级循环超过上限")
    if set(active_book_tabs(context)) - restricted_tabs:
        raise RuntimeError("功法分类仍有激活点")
    return results


def enter_taught_law_upgrade(context):
    """Select the taught law by its live title because its card can move."""
    from backend.core.fanxiu.data_annotation.ocr_spatial import find_text_matches

    match = yield from require_scene(context, 256)
    # Scene-scoped OCR only includes the old annotated card position.
    tokens = context.full_frame_ocr_tokens(match.frame_data_url)
    matches = find_text_matches(tokens, "鸿蒙时间法则")
    if len(matches) != 1:
        raise RuntimeError(f"功法法则：鸿蒙时间法则当前唯一命中数为 {len(matches)}")
    context.click_frame_point(256, *matches[0].point())
    return (yield from require_scene(context, LAW_UPGRADE))


def upgrade_law(context):
    """当前已教学的红点对应鸿蒙时间法则，消耗已有材料升级。"""
    yield from require_scene(context, BOOK)
    if not context.shape_matches(BOOK, "法则激活点", frame_data_url=context.cur_frame(update=True)):
        return {"outcome": "no_upgrade_indicator"}
    yield from context.wait_click(BOOK, "法则")
    yield from enter_taught_law_upgrade(context)
    result = yield from complete_current_upgrade(context, LAW_UPGRADE)
    yield from context.wait_click(LAW_UPGRADE, "返回")
    yield from context.wait_click(256, "功法书")
    yield from require_scene(context, BOOK)
    if context.shape_matches(BOOK, "法则激活点", frame_data_url=context.cur_frame(update=True)):
        raise RuntimeError("法则升级后仍有红点，保留现场")
    return result


def upgrade_gongfa_book(context):
    yield from enter_book(context)
    fusion = yield from quick_fusion(context)
    resonance = yield from quick_resonance(context)
    books = yield from complete_book_tabs(context)
    law = yield from upgrade_law(context)
    secret_art = yield from activate_secret_legacy(context)
    yield from context.wait_click(BOOK, "返回")
    world = yield from context.wait_scene([34, 661], wait=8)
    if world.scene_id not in (34, 661):
        raise RuntimeError(f"升级功法书结束未回世界：#{world.scene_id}")
    return {"result": "success", "outcome": "complete", "fusion": fusion,
            "resonance": resonance, "books": books, "law": law,
            "secret_art": secret_art, "final_scene": world.scene_id}


def enter_book(context):
    """进入功法书页并停在该页；从已知页面重入，书页停在其它页签时先切回。

    过渡帧上分层识别可能给出园区其它已知场景，点击前的场景守护会拒绝落点；
    这种情况按识别波动重试，只有持续无法识别才交由未匹配守护上报。
    """
    from backend.core.fanxiu.behavior_tree.errors import SceneClickMismatch

    known = [BOOK, BOOK_OTHER_TAB, 826, 828, 782, FUSION_RESULT, 784, 785, 786, 787, 788, 789,
             790, 256, 34, 661]
    for attempt in range(8):
        match = yield from context.wait_scene(known, wait=8, required=(attempt == 0))
        if match is None:
            yield from context.wait_action_settle(1.0)
            continue
        scene = int(match.scene_id)
        if scene == BOOK:
            return match
        if scene in {FUSION_RESULT, SHARED_CONTINUE} and is_quick_fusion_result(context, match):
            context.click_shape(scene, "继续", frame_data_url=match.frame_data_url)
            return (yield from require_scene(context, BOOK))
        if scene in (BOOK_OTHER_TAB, 826, 828):
            shape = "功法书页签"
        elif scene in (34, 661):
            shape = "功法书入口"
        elif scene in (785, 787, 789):
            shape = "继续"
        elif scene == 782:
            shape = "取消"
        elif scene in (784, 786, 788, 790, 256):
            shape = "返回"
        else:
            # Internalized Jobs may hand over the device on any recognized
            # page.  Delegate that cross-domain route to the scene navigator
            # instead of extending this business task's hardcoded page list.
            yield from context.go_scene(34)
            continue
        try:
            yield from context.wait_click(scene, shape)
        except SceneClickMismatch:
            yield from context.wait_action_settle(1.0)
    raise RuntimeError("未进入功法书")
