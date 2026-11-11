"""Failure evidence must preserve the first error and avoid speculative causes."""
from backend.core.devices import desktop_input as api


def test_failure_reason_requires_positive_evidence():
    assert api.input_failure_reason({}) == 'native_input_failed'
    assert api.input_failure_reason({'target_minimized': True}) == 'native_input_failed'
    assert api.input_failure_reason({'thread_desktop': 'Default', 'input_desktop': 'Winlogon'}) == 'different_input_desktop'
    assert api.input_failure_reason({'session_id': 0, 'target_session_id': 2}) == 'different_windows_session'
    assert api.input_failure_reason({'target_exists': False}) == 'target_window_closed'
    assert api.input_failure_reason({'target_pid': 1, 'target_window_pid': 2}) == 'target_window_reassigned'
    assert api.input_failure_reason({'errors': {'input_desktop': 'Access denied'}}) == 'input_desktop_unavailable'


def test_diagnostic_failure_preserves_original_native_error(monkeypatch):
    def unavailable(**kwargs):
        raise OSError('observation unavailable')
    monkeypatch.setattr(api, 'input_diagnostics', unavailable)
    error = api.NativeInputError('定位鼠标', OSError('SetCursorPos failed'), target_pid=42)
    assert 'SetCursorPos failed' in str(error)
    assert error.diagnostics['reason'] == 'diagnostics_unavailable'


def test_native_snapshot_is_serializable_and_observes_own_session():
    import json
    import os
    result = api.input_diagnostics(target_pid=os.getpid())
    json.dumps(result)
    assert result['process_id'] == os.getpid()
    if os.name == 'nt':
        assert result['target_session_id'] == result['session_id']
