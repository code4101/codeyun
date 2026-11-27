"""Free fund only for the independently verified Lingxiao Dongtian season."""
from backend.core.fanxiu.activity.theme_collection import (
    LINGXIAO_DONGTIAN_ACTIVITY_ID,
    LINGXIAO_DONGTIAN_FUND_KIND,
)

from .activity_fund import collect_activity_fund


HOME = 987
FUND = 904
FUND_ACTIVITY_ID = 7008161


def collect_lingxiao_dongtian_free_fund(context, stage):
    """Use the new home and the shared fund page; never enter other modes."""
    if (stage.get('activity_id') != LINGXIAO_DONGTIAN_ACTIVITY_ID
            or stage.get('kind') != LINGXIAO_DONGTIAN_FUND_KIND):
        raise RuntimeError('凌霄洞天阶段不属于已核验的免费基金活动')

    frame = context.cur_frame(update=True)
    if not context.match_view(FUND, frame_data_url=frame)[0]:
        if not context.match_view(HOME, frame_data_url=frame)[0]:
            yield from context.go_scene(34)
            yield from context.wait_click_ocr_text(
                34, '凌霄庆典', in_shapes=['左侧菜单'], max_scrolls_per_direction=0,
            )
        yield from context.wait_scene_exact([HOME], timeout=15)
        yield from context.wait_click(HOME, '基金入口')

    result = yield from collect_activity_fund(
        context, scene_id=FUND, return_scene_id=HOME,
        expected_activity_id=FUND_ACTIVITY_ID, free_only=True,
    )
    yield from context.wait_click_then_scene(HOME, '返回', 34, max_clicks=1)
    return {**result, 'final_scene': 34}
