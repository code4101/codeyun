from __future__ import annotations

import pytest

from backend.core.fanxiu.behavior_tree.errors import SceneClickMismatch
from backend.core.fanxiu.data_annotation.tasks import growth_fund


def _drain(generator):
    try:
        while True:
            next(generator)
    except StopIteration as stop:
        return stop.value


class _Match:
    def __init__(self, scene_id: int) -> None:
        self.scene_id = scene_id
        self.score = 100.0
        self.frame_data_url = "frame"


class _FakeContext:
    def __init__(self, scenes, *, dense_451=False) -> None:
        self._scenes = iter(scenes)
        self.calls: list[tuple] = []
        self.dense_451 = dense_451

    def wait_scene(self, scenes=None, wait=5.0, *, required=True, label=""):
        self.calls.append(("wait_scene", tuple(scenes or ())))
        scene = next(self._scenes)
        if False:  # pragma: no cover - generator marker
            yield None
        return _Match(scene) if scene is not None else None

    def wait_click(self, scene_id, shape, *, timeout=None):
        self.calls.append(("wait_click", scene_id, shape))
        if scene_id == 451 and self.dense_451:
            raise SceneClickMismatch("已自行消失", expected_scene_id=451, actual_scene_id=864)
        if False:  # pragma: no cover - generator marker
            yield None

    def wait_action_settle(self, seconds):
        self.calls.append(("settle", seconds))
        if False:  # pragma: no cover - generator marker
            yield None


def test_ready_closes_growth_fund_result_overlay_and_returns():
    context = _FakeContext([451, growth_fund.SCENE])

    _drain(growth_fund._ready(context))

    assert context.calls[0] == (
        "wait_scene", (689, growth_fund.SCENE, 578, 451),
    )
    assert ("wait_click", 451, "继续") in context.calls
    assert context.calls[-1][0] == "wait_scene"


def test_ready_tolerates_result_overlay_that_self_dismissed():
    context = _FakeContext([451, growth_fund.SCENE], dense_451=True)

    _drain(growth_fund._ready(context))

    assert ("wait_click", 451, "继续") in context.calls
    # The SceneClickMismatch was swallowed and the next observation was #864.
    assert context.calls[-1][0] == "wait_scene"


def test_ready_closes_trial_notice_by_return_and_continues():
    context = _FakeContext([689, growth_fund.SCENE])

    _drain(growth_fund._ready(context))

    assert ("wait_click", 689, "返回") in context.calls


def test_ready_fails_closed_on_unknown_scene():
    context = _FakeContext([480])

    with pytest.raises(RuntimeError, match="待补充弹窗或场景 #480"):
        _drain(growth_fund._ready(context))


def test_ready_fails_closed_when_overlays_never_clear():
    context = _FakeContext([578] * 8)

    with pytest.raises(RuntimeError, match="弹窗未收敛"):
        _drain(growth_fund._ready(context))
