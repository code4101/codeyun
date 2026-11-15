from contextlib import contextmanager, nullcontext
import threading
from types import SimpleNamespace
import pytest


def test_social_gui_forwards_stop_to_per_input_gate(monkeypatch):
    from backend.core.messaging import wechat_social as api
    from backend.core.messaging.wechat_vision import window, context, actions
    from backend.core.devices import ui_automation
    from pyxllib.autogui import wechat_accounts
    stop = threading.Event()
    windows = window.WeChatWindows('bot', 42, 7)
    seen = []
    @contextmanager
    def opened(account, *, pid, stop_event):
        assert account == 'bot' and pid == 42 and stop_event.event is stop
        windows.stop_event = stop_event
        yield windows
    monkeypatch.setattr(window.WeChatWindows, 'open', opened)
    monkeypatch.setattr(window, 'require_gui_lease', lambda: None)
    monkeypatch.setattr(window.WeChatWindows, 'guard_appex', lambda self: seen.append('input permitted'))
    monkeypatch.setattr(api, 'hold_resource', lambda *a, **k: nullcontext(SimpleNamespace(check=lambda: None)))
    monkeypatch.setattr(wechat_accounts, 'check_account', lambda *a: {'sender': {'pid': 42}})
    monkeypatch.setattr(ui_automation, 'ensure_ui_automation_thread_context', nullcontext)
    monkeypatch.setattr(context, 'WeChatContext', lambda w: SimpleNamespace(windows=w))
    monkeypatch.setattr(actions, 'leave_moments', lambda ctx: None)
    monkeypatch.setattr(api, 'retain_scene_failure', lambda *a: None)
    def action(ctx):
        stop.set()
        ctx.windows._input_gate()
        pytest.fail('cancelled action must never proceed to input')
    with pytest.raises(InterruptedError, match='已取消'):
        api._run_gui('bot', 'test', action, stop_event=stop)
    assert seen == []


def test_job_callback_signal_preserves_exception_during_resource_wait():
    from backend.core.messaging.wechat_social import _CancellationSignal
    from backend.core.jobs.local_runtime import LocalJobCancelledError
    error = LocalJobCancelledError('owner cancelled')
    def check():
        raise error
    signal = _CancellationSignal(threading.Event(), check)
    with pytest.raises(LocalJobCancelledError) as captured:
        signal.wait(0)
    assert captured.value is error


def test_job_callback_signal_is_checked_by_native_input_gate(monkeypatch):
    from backend.core.messaging.wechat_social import _CancellationSignal
    from backend.core.messaging.wechat_vision import window
    from backend.core.jobs.local_runtime import LocalJobCancelledError
    event = threading.Event()
    def check():
        if event.is_set():
            raise LocalJobCancelledError('cancelled before input')
    windows = window.WeChatWindows('bot', 42, 7)
    windows.stop_event = _CancellationSignal(threading.Event(), check)
    monkeypatch.setattr(window, 'require_gui_lease', lambda: None)
    monkeypatch.setattr(window.WeChatWindows, 'guard_appex', lambda self: pytest.fail('must stop before input'))
    event.set()
    with pytest.raises(LocalJobCancelledError, match='before input'):
        windows._input_gate()


@pytest.mark.parametrize('kind', ['profile', 'article', 'capture'])
def test_cancelled_observation_does_not_read_gui_or_wait_for_timeout(monkeypatch, kind):
    from backend.core.messaging.wechat_vision import official, window
    stop = threading.Event()
    stop.set()
    windows = window.WeChatWindows('bot', 42, 7)
    windows.stop_event = stop
    monkeypatch.setattr(window.WeChatWindows, 'appex_opened',
                        lambda self: pytest.fail('must cancel before observation'))
    monkeypatch.setattr(official, 'page_document', lambda *a: pytest.fail('must not read UIA'))
    with pytest.raises(InterruptedError, match='已取消'):
        if kind == 'profile':
            official.wait_profile_page(windows, 'profile', timeout=0)
        elif kind == 'article':
            official.wait_article(windows, 7, 'article', timeout=0)
        else:
            windows.capture()


def test_cancelled_public_action_stops_before_cached_result_or_observation(monkeypatch):
    from backend.core.messaging.wechat_vision import actions, window
    windows = window.WeChatWindows('bot', 42, 7)
    windows.stop_event = threading.Event()
    windows.stop_event.set()
    monkeypatch.setattr(actions, 'require_gui_lease', lambda: None)
    @actions.gui_entry
    def action(context):
        pytest.fail('cancelled public action must not run its body')
    with pytest.raises(InterruptedError, match='已取消'):
        action(SimpleNamespace(windows=windows))
