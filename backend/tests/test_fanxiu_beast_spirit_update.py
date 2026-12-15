from __future__ import annotations

import pytest

from backend.core.fanxiu.data_annotation.tasks import beast_spirit_update as task


def _drain(generator):
    try:
        while True:
            next(generator)
    except StopIteration as stop:
        return stop.value


class _Match:
    def __init__(self, scene_id: int) -> None:
        self.scene_id = scene_id


class _FakeContext:
    def __init__(self, scenes) -> None:
        self._scenes = iter(scenes)
        self.calls: list[tuple] = []

    def wait_scene(self, scenes=None, wait=5.0, *, required=True, label=""):
        self.calls.append(("wait_scene", tuple(scenes or ()), required, label))
        scene = next(self._scenes)
        if False:  # pragma: no cover - generator marker
            yield None
        return _Match(scene) if scene is not None else None

    def wait_click(self, scene_id, shape):
        self.calls.append(("wait_click", scene_id, shape))
        if False:  # pragma: no cover - generator marker
            yield None

    def wait_action_settle(self, seconds):
        self.calls.append(("settle", seconds))
        if False:  # pragma: no cover - generator marker
            yield None


def test_wait_main_scene_dismisses_resonance_continue_overlay():
    context = _FakeContext([task.BEAST_SOUL_RESULT_CONTINUE_SCENE, task.BEAST_SOUL_MAIN_SCENE])

    assert _drain(task._wait_main_scene_after_layout_action(context, label="等待镶嵌完成")) is None

    assert context.calls[0] == (
        "wait_scene",
        (task.BEAST_SOUL_MAIN_SCENE, task.BEAST_SOUL_RESULT_CONTINUE_SCENE),
        False,
        "等待镶嵌完成",
    )
    assert ("wait_click", task.BEAST_SOUL_RESULT_CONTINUE_SCENE, "继续") in context.calls
    assert context.calls[-1][0] == "wait_scene"


def test_wait_main_scene_dismisses_multiple_continue_overlays():
    context = _FakeContext([
        task.BEAST_SOUL_RESULT_CONTINUE_SCENE,
        task.BEAST_SOUL_RESULT_CONTINUE_SCENE,
        task.BEAST_SOUL_MAIN_SCENE,
    ])

    _drain(task._wait_main_scene_after_layout_action(context, label="等待镶嵌完成"))

    continue_clicks = [call for call in context.calls if call[:3] == (
        "wait_click", task.BEAST_SOUL_RESULT_CONTINUE_SCENE, "继续",
    )]
    assert len(continue_clicks) == 2


def test_wait_main_scene_fails_closed_on_unexpected_scene():
    context = _FakeContext([480])

    with pytest.raises(RuntimeError, match="落在未支持场景 #480"):
        _drain(task._wait_main_scene_after_layout_action(context, label="等待镶嵌完成"))


def test_wait_main_scene_fails_closed_when_overlay_never_clears():
    context = _FakeContext([task.BEAST_SOUL_RESULT_CONTINUE_SCENE] * 4)

    with pytest.raises(RuntimeError, match="仍未回到魂晶主页"):
        _drain(task._wait_main_scene_after_layout_action(context, label="等待镶嵌完成"))
