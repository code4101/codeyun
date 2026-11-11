import pytest
from backend.core.messaging.wechat_vision.window import WeChatWindows
from backend.core.devices import desktop_input


@pytest.mark.parametrize('still_exists', [False, True])
def test_window_enumeration_skips_closed_popup_but_retains_existing_window_error(monkeypatch, still_exists):
    import win32gui
    import win32process
    from backend.core.messaging.wechat_vision.window import process_windows
    cause = OSError('PID query failed')
    def enumerate_windows(callback, data):
        for hwnd in (7, 8):
            callback(hwnd, data)
    def owner(hwnd):
        if hwnd == 7:
            raise cause
        return (1, 42)
    monkeypatch.setattr(win32gui, 'EnumWindows', enumerate_windows)
    monkeypatch.setattr(win32gui, 'IsWindowVisible', lambda hwnd: True)
    monkeypatch.setattr(win32gui, 'IsWindow', lambda hwnd: still_exists)
    monkeypatch.setattr(win32process, 'GetWindowThreadProcessId', owner)
    monkeypatch.setattr(desktop_input, 'input_diagnostics', lambda **kw: {'reason': 'test', **kw})
    if still_exists:
        with pytest.raises(desktop_input.NativeInputError) as captured:
            process_windows(42)
        assert captured.value.__cause__ is cause
        assert captured.value.diagnostics['target_hwnd'] == 7
    else:
        assert process_windows(42) == [8]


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


def test_identity_query_race_retains_native_cause(monkeypatch):
    import win32gui
    import win32process
    cause = OSError('handle vanished between IsWindow and PID query')
    monkeypatch.setattr(win32gui, 'IsWindow', lambda hwnd: True)
    def vanished(hwnd):
        raise cause
    monkeypatch.setattr(win32process, 'GetWindowThreadProcessId', vanished)
    monkeypatch.setattr(desktop_input, 'input_diagnostics', lambda **kw: {
        'target_exists': False, 'reason': 'target_window_closed', **kw})
    with pytest.raises(desktop_input.NativeInputError) as captured:
        WeChatWindows('wxid_bot', 42, 7)._require_owned(7)
    assert captured.value.__cause__ is cause
    assert captured.value.diagnostics['reason'] == 'target_window_closed'


@pytest.mark.parametrize('popup_exists', [False, True])
def test_capture_rechecks_enumerated_popup_before_reading_pixels(monkeypatch, popup_exists):
    import win32gui
    import win32process
    import numpy as np
    from backend.core.messaging.wechat_vision import window
    from backend.core.devices import window_capture_preview as preview
    monkeypatch.setattr(window, 'process_windows', lambda pid: [7, 8])
    monkeypatch.setattr(win32gui, 'IsWindow', lambda hwnd: hwnd == 7 or popup_exists)
    monkeypatch.setattr(win32process, 'GetWindowThreadProcessId', lambda hwnd: (1, 42 if hwnd == 7 else 99))
    monkeypatch.setattr(win32gui, 'IsIconic', lambda hwnd: False)
    monkeypatch.setattr(win32gui, 'GetClassName', lambda hwnd: 'fake')
    monkeypatch.setattr(win32gui, 'GetWindowText', lambda hwnd: '微信')
    monkeypatch.setattr(preview, 'get_capture_rect', lambda *a: (0, 0, 2, 2))
    monkeypatch.setattr(preview, 'looks_blank', lambda image: False)
    calls = []
    def capture(hwnd, mode):
        calls.append(hwnd)
        assert hwnd == 7, 'must not capture a recycled popup'
        return np.zeros((2, 2, 3), dtype=np.uint8)
    monkeypatch.setattr(preview, 'capture_by_printwindow', capture)
    monkeypatch.setattr(desktop_input, 'input_diagnostics', lambda **kw: {'reason': 'test', **kw})
    windows = WeChatWindows('wxid_bot', 42, 7)
    if popup_exists:
        with pytest.raises(desktop_input.NativeInputError):
            windows.capture()
    else:
        assert len(windows.capture()) == 1
    assert calls == [7]
def test_readonly_window_inventory_preserves_races_and_omits_captions(monkeypatch):
    import win32gui
    from backend.core.messaging.wechat_vision import window as api
    monkeypatch.setattr(api, 'find_main_window', lambda *a, **kw: 17)
    monkeypatch.setattr(api, 'process_windows', lambda *a, **kw: [17, 18])
    def rect(hwnd):
        if hwnd == 18:
            raise OSError('closed during observation')
        return (10, 20, 310, 420)
    monkeypatch.setattr(win32gui, 'GetWindowRect', rect)
    monkeypatch.setattr(win32gui, 'GetClassName', lambda hwnd: 'test class')
    monkeypatch.setattr(win32gui, 'IsWindowVisible', lambda hwnd: True)
    monkeypatch.setattr(win32gui, 'IsIconic', lambda hwnd: False)
    monkeypatch.setattr(win32gui, 'GetWindowText', lambda hwnd: (_ for _ in ()).throw(AssertionError('no caption reads')))
    result = api.observe_process_windows(12)
    assert result['windows'] == [{'hwnd': 17, 'class_name': 'test class', 'visible': True,
        'minimized': False, 'width': 300, 'height': 400, 'main_candidate': True}]
    assert result['errors'] == [{'hwnd': 18, 'phase': 'window_observation', 'error_type': 'OSError'}]
