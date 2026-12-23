import threading
from types import SimpleNamespace

from backend.core.fanxiu.data_annotation.behavior_tree_executor import (
    BehaviorTreeExecutor,
)
import backend.core.fanxiu.data_annotation.tasks.mail as mail_module
from backend.core.fanxiu.data_annotation.tasks.mail import MailTaskMixin


def _mail(mail_id: str, *, execution_status: str, action_policy: str) -> dict:
    return {
        "id": mail_id,
        "execution_status": execution_status,
        "present_in_runtime": True,
        "locked": False,
        "action_policy": action_policy,
    }


def test_absent_claim_action_is_complete_only_after_exact_runtime_id_resolves() -> None:
    refreshed = {
        "items": [
            _mail("already-claimed", execution_status="claimed", action_policy=""),
            _mail("still-unclaimed", execution_status="unclaimed", action_policy="claim"),
        ]
    }

    assert (
        BehaviorTreeExecutor._runtime_mail_target_still_requires_claim(
            refreshed, "already-claimed"
        )
        is False
    )
    assert (
        BehaviorTreeExecutor._runtime_mail_target_still_requires_claim(
            refreshed, "still-unclaimed"
        )
        is True
    )


def test_absent_claim_action_does_not_resolve_by_same_title_or_neighbor_state() -> None:
    refreshed = {
        "items": [
            {
                **_mail("claimed-neighbor", execution_status="claimed", action_policy=""),
                "title": "香车馈赠",
            },
            {
                **_mail("intended", execution_status="unclaimed", action_policy="claim"),
                "title": "香车馈赠",
            },
        ]
    }

    assert (
        BehaviorTreeExecutor._runtime_mail_target_still_requires_claim(
            refreshed, "intended"
        )
        is True
    )


def test_complete_runtime_snapshot_retries_one_transient_empty_decode(monkeypatch) -> None:
    refresh_results = iter((False, True))
    snapshot = {"complete": True, "decoded_count": 1, "items": [_mail("1", execution_status="claimed", action_policy="")]}
    runner = SimpleNamespace(
        _MAIL_RUNTIME_READ_ATTEMPTS=3,
        _raise_if_stopped=lambda _event: None,
        _refresh_runtime_mail_snapshot=lambda *_args, **_kwargs: next(refresh_results),
        _log=lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(mail_module, "current_runtime_mail_sequence_snapshot", lambda _engine: snapshot)
    monkeypatch.setattr(mail_module, "_db_engine", lambda: object())
    monkeypatch.setattr(mail_module.time, "sleep", lambda _seconds: None)

    result = MailTaskMixin._read_complete_precise_mail_snapshot(
        runner,
        threading.Event(),
        reason="#11 领取后只读复验",
    )

    assert result is snapshot


def _drain(generator):
    while True:
        try:
            next(generator)
        except StopIteration as stop:
            return stop.value


def test_detail_back_fallback_confirms_claim_return_closure() -> None:
    class DetailView:
        id = 122

        def get_shape(self, title):
            return SimpleNamespace(title=title)

    class TitleShape:
        def __init__(self):
            self.clicks = 0

        def click(self, _context):
            self.clicks += 1

    class Context:
        def __init__(self):
            self.clicks = []
            self.waits = []

        def click_frame_point(self, scene_id, x, y):
            self.clicks.append((scene_id, x, y))

        def wait_click_then_scene(self, frame, shape, *targets, **kwargs):
            self.waits.append((frame, shape, targets, kwargs))
            if False:
                yield None
            return SimpleNamespace(id=targets[0])

    class Runner:
        _MAIL_DETAIL_READY_TIMEOUT_SECONDS = 30.0

        def __init__(self):
            self._lock = threading.RLock()
            self.logs = []

        def _set_status_locked(self, *_args, **_kwargs):
            pass

        def _log_locked(self, *_args, **_kwargs):
            pass

        def _log(self, kind, message):
            self.logs.append((kind, message))

        def _wait_precise_mail_detail(self, _context, _title, *, timeout):
            if False:
                yield None
            return DetailView(), (456.0, 1311.0)

        def _wait_mail_list_or_reopen_from_world_after_action(
            self, _context, _detail_view, *, timeout, label,
        ):
            if False:
                yield None
            return "detail_still_open"

    context = Context()
    title_shape = TitleShape()
    mail = SimpleNamespace(title="异火每日奖励补发", title_shape=title_shape)

    outcome = _drain(
        MailTaskMixin._claim_runtime_mail_row(
            Runner(),
            context,
            mail,
            delete_after_reward=False,
            require_claim=True,
        )
    )

    assert title_shape.clicks == 1
    assert context.clicks == [(122, 456.0, 1311.0)]
    assert context.waits == [
        (
            122,
            "空白-返回",
            (121,),
            {"timeout": 12.0, "label": "邮件_选择性领取：详情页返回邮件 #121"},
        )
    ]
    assert outcome.policy == "claim"
    assert outcome.wait_result == "list_after_detail_back"
    assert outcome.visual_confirmed is True


def test_detail_open_wait_respects_full_timeout_before_back_fallback(monkeypatch) -> None:
    clock = {"now": 0.0, "polls": 0}

    def monotonic():
        clock["now"] += 2.0
        return clock["now"]

    monkeypatch.setattr(mail_module.time, "monotonic", monotonic)

    class Context:
        ctx = {"images": {}}
        stop_event = threading.Event()

        def clear_frame(self):
            pass

        def wait_action_settle(self, seconds=1.0):
            if False:
                yield None

    class Runner:
        def __init__(self):
            self._lock = threading.RLock()
            self._status = {}
            self.logs = []

        def _raise_if_stopped(self, _event):
            pass

        def _find_shape(self, _image, _title):
            return None

        def _log(self, kind, message):
            self.logs.append((kind, message))

        def _mail_continue_hint_text_matches(self, _text):
            return False

        def _mail_reward_transition_text_matches(self, _text):
            return False

        def _behavior_tree_context_scene_text(self, _ctx, _context, _candidates, update=True):
            clock["polls"] += 1
            if False:
                yield None
            return 122, 100.0, "", "领取"

    runner = Runner()
    result = _drain(
        MailTaskMixin._wait_mail_list_or_reopen_from_world_after_action(
            runner,
            Context(),
            SimpleNamespace(id=122),
            timeout=30.0,
            label="测试邮件返回",
        )
    )

    assert result == "detail_still_open"
    assert clock["polls"] >= 6
    assert clock["now"] - 2.0 >= 30.0
    assert any("仍停留 #122" in message for _kind, message in runner.logs)
