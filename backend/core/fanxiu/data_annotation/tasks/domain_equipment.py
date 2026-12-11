"""镇物详情组件：固定祭炼；换装后普通重铸取得更高评分即结束。

由活动_每日清单同步聚合。祭炼以画面分子/分母为准；普通重铸以当前
页签的原生消耗配置和精确库存为准。未知场景、读数不确定或无进展保留现场。
"""
import re
from decimal import Decimal


def _scene(context, scenes):
    match = yield from context.wait_scene(scenes, wait=15)
    if match is None or match.scene_id not in scenes:
        raise RuntimeError(f"镇物预期 {scenes}，实际 {match}")
    return match.scene_id


def _text(context, scene, shape, *, crop=True):
    rows = context.ocr_fragments_in_shapes(
        scene, [shape], padding=0, crop=crop,
        frame_data_url=context.cur_frame(update=True),
    )
    return ''.join(r.get('text', '') for r in rows).replace(' ', '')


def _quantity(context, scene, shape, *, expected_have=None):
    # 祭炼结果会先落回 #817，再渲染材料数字。只对读数不完整重取新帧；
    # 连续读不到合法分子/分母时仍失败关闭，避免凭旧数量再次点击。
    raw = ''
    for attempt in range(4):
        # 真机 #817 的小数字在局部裁剪 OCR 中为空；全帧 OCR 后按 Shape
        # 空间筛选能稳定读到「89/11」，仍只接受完整分子/分母。
        for crop in (False, True):
            raw = _text(context, scene, shape, crop=crop)
            match = re.fullmatch(r'(\d+)/(\d+)', raw)
            if (match and int(match[2]) > 0
                    and (expected_have is None or int(match[1]) == expected_have)):
                return int(match[1]), int(match[2])
        if attempt < 3:
            yield from context.wait_action_settle(0.7)
    raise RuntimeError(f"镇物材料读数不确定：{raw!r}，预期剩余 {expected_have}")


def _score(context, scene, shape, *, expected=None):
    # 场景身份先于新评分渲染；全帧空间筛选也避免小型裁剪漏字。
    raw = ''
    for attempt in range(4):
        for crop in (False, True):
            raw = _text(context, scene, shape, crop=crop)
            match = re.fullmatch(r'重铸评分[:：](\d+)', raw)
            if match and (expected is None or int(match[1]) == expected):
                return int(match[1])
        if attempt < 3:
            yield from context.wait_action_settle(0.7)
    raise RuntimeError(f"镇物评分读数不确定：{raw!r}")


def finish_domain_equipment(context, *, equipped: bool, recast_required=False,
                            cast_soul=False, log=lambda text: None):
    """从详情/祭炼/重铸页闭环当前镇物并返回 #814。

    equipped 仅由本次真实装配动作决定，不能从历史步骤推测；重入由
    总览当前重铸提示决定 recast_required。重铸直到首次评分提升或材料
    不足；随机未提升不是执行故障。每次核对材料确实减少，初始材料
    限定本次最多消耗，避免补给或错误读数造成无限循环。祭炼最多 500 次。
    已有候选时先按当前/最新评分裁决，不重放上一动作。
    """
    from backend.core.fanxiu.instrumentation.domain_equipment import read_domain_equipment_recast_material

    scene = yield from _scene(context, [815, 817, 818, 819, 977])
    if scene == 977:
        # 孤立确认页没有跨 Cell 的点击意图。先取消，重新比较当前候选。
        context.click_ocr_text(977, '取消', in_shapes=['取消区域'], match_mode='exact')
        yield from context.wait_action_settle(0.8)
        scene = yield from _scene(context, [819])
    pending_recast = scene == 819
    if scene not in (817, 819):
        context.click_shape_center(scene, '祭炼' if scene == 815 else '祭炼页签')
        yield from _scene(context, [817])
    expected_have = None
    clicks = 0
    for _ in range(0 if pending_recast else 501):
        have, need = yield from _quantity(context, 817, '材料数量', expected_have=expected_have)
        if have < need:
            log(f'祭炼完成：{have}/{need}，点击 {clicks} 次')
            break
        if clicks == 500:
            raise RuntimeError('祭炼达到单次执行界限')
        expected_have = have - need
        log(f'祭炼：材料 {have}/{need}，点击后核对剩余 {expected_have}')
        context.click_shape_center(817, '祭炼')
        clicks += 1
        yield from _scene(context, [817])
    recasts = 0
    recast_outcome = 'not_required'
    recast_material = None
    if equipped or recast_required or pending_recast:
        if not pending_recast:
            context.click_shape_center(817, '重铸页签')
            scene = yield from _scene(context, [818, 819])
        expected_material = None
        remaining_recasts = None
        while True:
            material = None
            if expected_material is not None:
                slot_id, item_id, need, expected_count = expected_material
                for observation in range(4):
                    material = read_domain_equipment_recast_material()
                    if (material['slot_id'], material['item_id'], material['cost']) != (slot_id, item_id, need):
                        raise RuntimeError('重铸后镇物或消耗配置已变化，保留现场')
                    if material['count'] == expected_count:
                        recast_material['after'] = expected_count
                        break
                    if material['count'] != expected_count + need or observation == 3:
                        raise RuntimeError(
                            f"重铸后材料实际 {material['count']}、预期 {expected_count}，保留现场"
                        )
                    yield from context.wait_action_settle(0.7)
                expected_material = None
            if scene == 819:
                old = yield from _score(context, 819, '当前评分')
                new = yield from _score(context, 819, '最新评分')
                log(f'重铸比较：{old} → {new}')
                if new > old:
                    context.click_shape_center(819, '保留新属性')
                    scene = yield from _scene(context, [818])
                    kept = yield from _score(context, 818, '重铸评分', expected=new)
                    if kept != new:
                        raise RuntimeError('重铸保留后评分未核实')
                    recast_outcome = 'improved'
                    log(f'重铸完成：{old} → {kept}，点击 {recasts} 次')
                    break
            if material is None:
                material = read_domain_equipment_recast_material()
            have, need = material['count'], material['cost']
            if have < need:
                recast_outcome = 'material_insufficient'
                log(f'重铸材料不足：{have}/{need}，保留原属性，点击 {recasts} 次')
                break
            if remaining_recasts is None:
                remaining_recasts = have // need
                recast_material = {'item_id': material['item_id'], 'slot_id': material['slot_id'],
                                   'before': have, 'after': have, 'cost': need}
            if remaining_recasts <= 0:
                raise RuntimeError('重铸超过初始材料预算，保留现场')
            expected_material = (material['slot_id'], material['item_id'], need, have - need)
            log(f'重铸：材料 {have}/{need}，点击后核对剩余 {have - need}')
            # 高品质/含满值属性候选（即使总分更低）会触发丢弃确认。这个提示
            # 属于当前重铸事务，不能交给通用守护点击空白取消。
            with context.expect_views(47, 977):
                context.click_shape_center(scene, '重铸')
                yield from context.wait_action_settle(0.8)
                seen_prompts = set()
                for _ in range(3):
                    match = yield from context.wait_scene([47, 977, 819], wait=15)
                    if match.scene_id == 819:
                        break
                    if match.scene_id not in (47, 977):
                        raise RuntimeError(f'重铸落点不明，保留现场：{match}')
                    prompt_scene = match.scene_id
                    text = context.ocr_text_in_shapes(
                        prompt_scene, ['重铸提示' if prompt_scene == 977 else '提示正文'],
                        frame_data_url=match.frame_data_url,
                    ).replace(' ', '').replace('\n', '')
                    quality_prompt = all(word in text for word in ('未保存', '高品质属性', '继续重铸'))
                    max_prompt = all(word in text for word in ('当前重铸结果', '满值属性', '确定重铸'))
                    if not (quality_prompt or max_prompt):
                        raise RuntimeError(f'重铸确认语义不明，保留现场：{text!r}')
                    if text in seen_prompts:
                        raise RuntimeError(f'重铸确认未退出，保留现场：{text!r}')
                    seen_prompts.add(text)
                    context.click_ocr_text(
                        prompt_scene, '确认', in_shapes=['确认区域'],
                        frame_data_url=match.frame_data_url, match_mode='exact',
                    )
                    log(f'确认丢弃较低评分候选：{text}')
                    yield from context.wait_action_settle(0.8)
                else:
                    raise RuntimeError('重铸确认链超过上限，保留现场')
            recasts += 1
            remaining_recasts -= 1
            scene = yield from _scene(context, [819])
    else:
        scene = 817
    soul_clicks = 0
    if cast_soul:
        context.click_shape_center(scene, '铸魂页签')
        yield from _scene(context, [820])
        soul_clicks = yield from upgrade_domain_equipment_soul(context, log=log)
        scene = 820
    context.click_shape_center(scene, '返回')
    yield from _scene(context, [814])
    return {'sacrifice_clicks': clicks, 'recast_clicks': recasts,
            'recast_outcome': recast_outcome, 'recast_material': recast_material,
            'soul_clicks': soul_clicks, 'scene': 814}


def upgrade_domain_equipment_soul(context, *, log=lambda text: None):
    """在 #820 逐次神铸，局部材料 OCR 分子小于分母即停，保留当前页。"""
    yield from _scene(context, [820])
    previous = None
    for clicks in range(501):
        have, need = yield from _quantity(context, 820, '材料数量')
        if have < need:
            log(f'铸魂完成：{have}/{need}，点击 {clicks} 次')
            return clicks
        if previous is not None and have >= previous:
            raise RuntimeError('铸魂材料未减少，保留现场')
        if clicks == 500:
            raise RuntimeError('铸魂达到单次执行界限')
        previous = have
        context.click_shape_center(820, '神铸')
        # The underlying panel updates before the delayed result animation.
        # Do not recognize through that overlay and click its background.
        match = yield from context.wait_scene([821], wait=60)
        if match is None or match.scene_id != 821:
            raise RuntimeError('铸魂结果未出现，保留现场')
        context.click_shape_center(821, '点击屏幕继续')
        yield from _scene(context, [820])


def run_domain_equipment_overview(context, *, log=lambda text: None):
    """每轮重新获取总览状态，按几何顺序处理下一件；不保存半成品游标。"""
    from backend.core.fanxiu.instrumentation.domain_equipment import read_domain_equipment_activation
    results = []
    previous = None
    for _ in range(33):
        yield from _scene(context, [814])
        snapshot = read_domain_equipment_activation()
        active = [slot for slot in snapshot['slots'] if slot['active']]
        if not active:
            return {'status': 'completed', 'items': results, 'scene': 814}
        selected = active[0]
        identity = (selected['native_index'], tuple(selected['reasons']))
        if identity == previous:
            raise RuntimeError(f"镇物操作后激活态未改变：{selected['shape']}")
        previous = identity
        log(f"镇物：{selected['shape']}，{selected['reasons']}")
        context.click_shape_center(814, selected['shape'])
        yield from _scene(context, [815])
        equipped = bool({'装配', '空位'} & set(selected['reasons']))
        if equipped:
            context.click_shape_center(815, '道具替换')
            yield from _scene(context, [816])
            context.click_shape_center(816, '首行装配')
            yield from _scene(context, [815])
        result = yield from finish_domain_equipment(
            context, equipped=equipped, recast_required='重铸' in selected['reasons'],
            cast_soul='铸魂' in selected['reasons'], log=log)
        results.append({'slot': selected['shape'], **result})
    raise RuntimeError('镇物总览处理达到单次执行界限')


def _domain_fraction(text):
    """Parse the displayed available/required pair, including compact units."""
    match = re.search(r'(\d+(?:\.\d+)?)([万亿]?)/(\d+(?:\.\d+)?)([万亿]?)', text)
    if not match:
        return None
    factors = {'': 1, '万': 10000, '亿': 100000000}
    return (Decimal(match[1]) * factors[match[2]],
            Decimal(match[3]) * factors[match[4]])


def read_domain_material_action(context):
    """在 #812 等待材料控件就绪，不以场景身份命中代替数字渲染完成。

    凝道到巅峰后会切换为破境，原凝道数字消失。两种布局必须读取同一
    新帧；仅对两者均缺失有界重读，期间不点击，也不猜测材料不足。
    """
    observed = {}
    for attempt in range(4):
        frame = context.cur_frame(update=True)
        observed = {}
        for action, title in (('破境', '破境数量'), ('凝道', '凝道修为')):
            observed[action] = []
            for crop in (True, False):
                rows = context.ocr_fragments_in_shapes(
                    812, [title], padding=0, crop=crop, frame_data_url=frame,
                )
                raw = ''.join(row.get('text', '') for row in rows).replace(' ', '')
                observed[action].append(raw)
                fraction = _domain_fraction(raw)
                if fraction is not None:
                    have, need = fraction
                    if need <= 0:
                        raise RuntimeError(f'领域所需材料无效：{action} {raw!r}')
                    return action, have, need
        if attempt < 3:
            yield from context.wait_action_settle(0.7)
    raise RuntimeError(f'领域凝道/破境材料未识别，保留现场：{observed!r}')


def run_domain_daily_flow(context):
    """从稳定入口处理凝道/破境、镇物；仅在真实返回 #34 后成功。

    法身由养成集的 field_transform_upgrade 独立组件处理。每次从实时页面重新判定资源，不持久化
    中途步骤。动画最多等待一分钟；未知材料读数有界复核后报错保留现场。
    """
    scene = yield from _scene(context, [34, 20, 812, 813, 814, 815, 817, 818, 819, 977])
    if scene == 813:
        # A completed breakthrough may precede a failed result recognition.
        # Consume its own verified continuation before reading current material;
        # never repeat the already submitted breakthrough from an old cursor.
        yield from context.wait_click(813, '点击屏幕继续', timeout=8.0)
        scene = yield from _scene(context, [812])
    if scene in (815, 817, 818, 819, 977):
        yield from finish_domain_equipment(
            context, equipped=False, recast_required=True,
        )
        scene = 814
    if scene == 34:
        yield from context.go_scene(20, known_paths_only=True)
        scene = yield from _scene(context, [20])
    if scene == 20:
        yield from context.wait_click_ocr_text(
            20, '领域', in_shapes=['菜单'], match_mode='exact',
            crop_fallback=True, timeout_seconds=120,
            max_scrolls_per_direction=12,
        )
        scene = yield from _scene(context, [812])
    progress_clicks = 0
    terminal_material = None
    if scene == 812:
        for _ in range(501):
            action, have, need = yield from read_domain_material_action(context)
            if have < need:
                terminal_material = {'action': action, 'have': str(have), 'need': str(need)}
                break
            if progress_clicks >= 500:
                raise RuntimeError('领域升级达到单次执行界限')
            context.click_shape_center(812, action)
            progress_clicks += 1
            if action == '破境':
                match = yield from context.wait_scene([813], wait=60)
                if match is None or match.scene_id != 813:
                    raise RuntimeError('领域破境结果未出现，保留现场')
                context.click_shape_center(813, '点击屏幕继续')
            yield from _scene(context, [812])
        context.click_shape_center(812, '镇物')
        yield from _scene(context, [814])
    equipment = yield from run_domain_equipment_overview(context)
    context.click_shape_center(814, '返回')
    yield from _scene(context, [812])
    context.click_shape_center(812, '返回')
    scene = yield from _scene(context, [20, 34])
    if scene == 20:
        yield from context.go_scene(34, known_paths_only=True)
    yield from _scene(context, [34])
    return {'status': 'completed', 'current_scene': 34,
            'progress_clicks': progress_clicks, 'terminal_material': terminal_material,
            'equipment': equipment}
