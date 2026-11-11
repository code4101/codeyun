import pytest
from backend.core.messaging.wechat_vision.window import WeChatWindows
from backend.core.devices import desktop_input


@pytest.mark.parametrize('exists,actual,reason', [(False, None, 'target_window_closed'),
                                                (True, 99, 'target_window_reassigned')])
def test_capture_rejects_expired_or_recycled_main_handle_before_pixels(monkeypatch, exists, actual, reason):
    import win32gui
    import win32process
    from backend.core.devices import window_capture_preview
    snapshot = {'target_exists': exists, 'target_pid': 42, 'target_window_pid': actual}
    monkeypatch.setattr(win32gui, 'IsWindow', lambda hwnd: exists)
    monkeypatch.setattr(win32process, 'GetWindowThreadProcessId', lambda hwnd: (1, actual))
    monkeypatch.setattr(desktop_input, 'input_diagnostics', lambda **kw: {
        **snapshot, 'reason': desktop_input.input_failure_reason(snapshot)})
    monkeypatch.setattr(window_capture_preview, 'capture_by_printwindow',
                        lambda *a: pytest.fail('must not capture the wrong window'))
    windows = WeChatWindows('wxid_bot', 42, 7)
    with pytest.raises(desktop_input.NativeInputError) as captured:
        windows.capture()
    assert captured.value.diagnostics['reason'] == reason
    assert '重新核验' in str(captured.value)
