from __future__ import annotations

import pytest

from backend.core.fanxiu.data_annotation.ocr_spatial import OcrTextMatch
from backend.core.fanxiu.data_annotation.tasks import daily_xuanhuang


def _drain(generator):
    try:
        while True:
            next(generator)
    except StopIteration as stop:
        return stop.value


class _Scene(int):
    frame_data_url = "frame"

    @property
    def scene_id(self) -> int:
        return int(self)


class _Ctx:
    def __init__(self) -> None:
        self.clicks: list[tuple] = []
        self.waits: list[tuple] = []

    def wait_scene_exact(self, scenes, *, timeout, label="", observation_scenes=None):
        self.waits.append((tuple(scenes), tuple(observation_scenes or ())))
        if False:  # pragma: no cover - generator marker
            yield None
        return _Scene(417 if tuple(scenes) == (417,) else 418)

    def find_ocr_text(self, scene, text, *, in_shapes, frame_data_url, match_mode):
        assert (scene, text, tuple(in_shapes), match_mode) == (417, "推荐", ("窗口",), "exact")
        return OcrTextMatch(
            target=text,
            text="推荐",
            x=786.0,
            y=862.0,
            w=114.0,
            h=83.0,
            tokens=(),
        )

    def view(self, scene):
        assert scene == 417

        class _View:
            raw = {"width": 900, "height": 1600}

        return _View()

    def click_frame_point(self, scene, x, y):
        self.clicks.append((scene, x, y))

    def wait_action_settle(self, seconds):
        if False:  # pragma: no cover - generator marker
            yield None


def test_open_recommended_boss_clicks_portrait_centre_not_below_hit_area():
    context = _Ctx()

    landed = _drain(daily_xuanhuang.open_xuanhuang_recommended_boss(context, view_timeout=10.0))

    assert int(landed) == 418
    assert len(context.clicks) == 1
    scene, click_x, click_y = context.clicks[0]
    assert scene == 417
    assert click_x == pytest.approx(718.5)
    assert click_y == pytest.approx(986.5)
    assert context.waits[-1] == ((418,), (417,))
