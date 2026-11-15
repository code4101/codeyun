from contextlib import contextmanager
import json
from pathlib import Path
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from backend.core.messaging.wechat_vision import actions, operation, window


def test_callback_cancellation_interrupts_wait_without_an_event_thread():
    from backend.core.jobs.local_runtime import LocalJobCancelledError
    error = LocalJobCancelledError('cancelled during wait')
    waiting = []
    class Event:
        def is_set(self):
            return False
        def wait(self, seconds):
            waiting.append(seconds)
    def check():
        if waiting:
            raise error
    signal = operation.OperationSignal(Event(), check)
    with pytest.raises(LocalJobCancelledError) as captured:
        signal.wait(30)
    assert captured.value is error and waiting == [0.1]


def test_expired_operation_stops_at_input_gate(monkeypatch):
    windows = window.WeChatWindows('bot', 42, 7)
    windows.stop_event = operation.OperationSignal(threading.Event(), deadline=0)
    monkeypatch.setattr(window, 'require_gui_lease', lambda: None)
    monkeypatch.setattr(windows, 'guard_appex', lambda: pytest.fail('deadline must stop input'))
    with pytest.raises(TimeoutError, match='总时限'):
        windows._input_gate()


def test_attachment_executor_cancels_after_navigation_before_send(monkeypatch):
    from backend.core.messaging import wechat_media_delivery as api
    from backend.core.messaging.wechat_vision import context
    stop = threading.Event()
    windows = window.WeChatWindows('bot', 42, 7)
    @contextmanager
    def opened(account, *, pid, stop_event):
        windows.stop_event = stop_event
        yield windows
    monkeypatch.setattr(window.WeChatWindows, 'open', opened)
    monkeypatch.setattr(window, 'require_gui_lease', lambda: None)
    monkeypatch.setattr(windows, 'guard_appex', lambda: pytest.fail('must stop before input'))
    monkeypatch.setattr(context, 'WeChatContext', lambda w: SimpleNamespace(windows=w))
    def send(ctx, *args, **kwargs):
        stop.set()  # Cancellation arrives after entering the executor.
        ctx.windows._input_gate()
        pytest.fail('must never reach send')
    monkeypatch.setattr(actions, 'send_attachment', send)
    with pytest.raises(InterruptedError):
        api._vision_send('bot', 42, '文件传输助手', None, 'file', stop)


def test_cleanup_keeps_original_error_and_commit_receipt():
    primary = TimeoutError('delivery unconfirmed')
    primary.committed = True
    with pytest.raises(TimeoutError) as captured:
        try:
            raise primary
        finally:
            with operation.preserve_action_failure():
                raise RuntimeError('cleanup failed')
    assert captured.value is primary and captured.value.committed is True
    assert 'cleanup failed' in primary.__notes__[0]
    with pytest.raises(RuntimeError, match='cleanup failed'):
        with operation.preserve_action_failure():
            raise RuntimeError('cleanup failed')


def test_action_failure_retains_first_cached_scene_once(monkeypatch, tmp_path):
    from backend.core import temp_paths
    monkeypatch.setattr(temp_paths, 'codeyun_temp_root', lambda *args: tmp_path)
    frame = window.WindowFrame(1, 'test', '微信', True, (0, 0, 120, 100),
                               np.zeros((100, 120, 3), dtype=np.uint8))
    ctx = SimpleNamespace(windows=None, frames=[frame],
                          observe=lambda: pytest.fail('diagnosis must not capture new GUI'))
    error = RuntimeError('failed during navigation')
    @actions.gui_entry
    def inner(context):
        raise error
    @actions.gui_entry
    def outer(context):
        inner(context)
    with pytest.raises(RuntimeError) as captured:
        outer(ctx)
    assert captured.value is error and error.gui_action == 'inner'
    data = json.loads(Path(error.gui_diagnostics).read_text(encoding='utf-8'))
    assert data['owner'] == 'inner' and data['error_type'] == 'RuntimeError'
    assert len(list(tmp_path.rglob('failure.json'))) == 1
    assert len(error.__notes__) == 1


def test_video_download_wait_stops_before_checking_files_on_cancellation(tmp_path):
    error = InterruptedError('cancelled during video download')
    def cancel():
        raise error
    with pytest.raises(InterruptedError) as captured:
        actions.wait_file_stable(tmp_path / 'not-downloaded.mp4', timeout=30, cancel_check=cancel)
    assert captured.value is error
