"""Failure evidence must preserve the first error and avoid speculative causes."""
from backend.core.devices import desktop_input as api


def test_readonly_status_never_labels_unattempted_input_as_failure(monkeypatch):
    snapshot = {'reason': 'native_input_failed', 'target_pid': 12, 'session_id': 2,
                'target_session_id': 2, 'errors': {}, 'cursor': [1, 2], 'foreground': 9}
    monkeypatch.setattr(api, 'input_diagnostics', lambda **kw: snapshot)
    status = api.desktop_input_status(target_pid=12)
    assert status['state'] == 'no_blocker_observed' and 'reason' not in status
    assert 'cursor' not in status and 'foreground' not in status
    snapshot.update(reason='different_windows_session', target_session_id=0)
    assert api.desktop_input_status(target_pid=12)['state'] == 'blocked'
    snapshot.update(reason='native_input_failed', errors={'session_id': 'denied'})
    assert api.desktop_input_status(target_pid=12)['state'] == 'unknown'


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


def test_executor_session_missing_or_stale_pid_stays_unknown(monkeypatch):
    import os
    assert api.process_session_status(None)['reason'] == 'process_unobserved'
    if os.name == 'nt':
        import win32ts
        def gone(pid):
            raise OSError('process exited')
        monkeypatch.setattr(win32ts, 'ProcessIdToSessionId', gone)
        result = api.process_session_status(42)
        assert result == {'process_id': 42, 'state': 'unknown', 'error_type': 'OSError'}
