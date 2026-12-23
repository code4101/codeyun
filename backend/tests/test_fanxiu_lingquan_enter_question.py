from __future__ import annotations

from datetime import datetime

from backend.core.fanxiu.data_annotation.tasks import lingquan as lingquan_module
from backend.core.fanxiu.data_annotation.tasks.lingquan import LingquanTaskMixin


class _FakeContext:
    def __init__(self):
        self.calls = []

    def wait_click(self, scene_id, shape, **options):
        self.calls.append(("wait_click", scene_id, shape, options))
        if False:
            yield

    def wait_action_settle(self, seconds):
        self.calls.append(("wait_action_settle", seconds))
        if False:
            yield

    def wait_scene_exact(self, scenes, **options):
        self.calls.append(("wait_scene_exact", list(scenes), options))
        if False:
            yield


def _finish(flow):
    while True:
        try:
            next(flow)
        except StopIteration as exc:
            return exc.value


def test_lingquan_enter_question_shares_pre_question_timeout_with_shape_wait(monkeypatch):
    now = datetime(2026, 12, 23, 20, 31, 20)
    monkeypatch.setattr(lingquan_module, "_now", lambda: now)
    context = _FakeContext()
    _finish(LingquanTaskMixin()._click_lingquan_enter_question(
        context,
        deadline=datetime(2026, 12, 23, 20, 41, 0),
        transition_timeout=20.0,
    ))
    assert context.calls == [
        ("wait_click", 388, "进入问答", {"timeout": 120.0}),
        ("wait_action_settle", 1.0),
        ("wait_scene_exact", [389], {
            "timeout": 20.0,
            "label": "日常_灵泉：进入问答后等待 #389",
        }),
    ]
