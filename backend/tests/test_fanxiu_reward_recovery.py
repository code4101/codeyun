from types import SimpleNamespace

import pytest

from backend.core.fanxiu.data_annotation.tasks.reward_recovery import finish_submitted_free_recovery


@pytest.mark.parametrize("badge_present", [False, True])
def test_submitted_free_recovery_closes_reward_overlay_and_checks_daily_badge(badge_present):
    class RewardOverlayContext:
        scene_id = 227
        clicks = []

        def wait_scene_exact(self, targets, **options):
            assert self.scene_id in targets
            yield None
            return SimpleNamespace(scene_id=self.scene_id)

        def wait_click_then_scene(self, source, shape, target, **options):
            assert self.scene_id == source
            assert (source, shape, target) in {(227, "继续", 794), (794, "返回", 69)}
            self.clicks.append((source, shape))
            self.scene_id = target
            yield None
            return SimpleNamespace(scene_id=target)

        wait_scene = wait_scene_exact

        def cur_frame(self):
            assert self.scene_id == 69
            return "daily-frame"

        def shape_score(self, *args, **kwargs):
            return 100

        def find_ocr_text(self, *args, **kwargs):
            return "领" if badge_present else None

    context = RewardOverlayContext()
    if badge_present:
        with pytest.raises(RuntimeError, match="入口仍有领"):
            list(finish_submitted_free_recovery(context))
    else:
        list(finish_submitted_free_recovery(context))
    assert context.clicks == [(227, "继续"), (794, "返回")]
