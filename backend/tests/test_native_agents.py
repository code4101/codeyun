import json

import pytest

from backend.core.agents import native


@pytest.mark.parametrize('application', native.APPLICATIONS)
def test_native_commands_inherit_models_and_native_opencode_route(application, tmp_path, monkeypatch):
    monkeypatch.setattr(native, 'cli_command', lambda driver, args, env: ([driver, *args], env))
    import backend.core.codex.escalation as codex
    monkeypatch.setattr(codex, 'resolve_codex_executable', lambda **kwargs: 'desktop-codex')
    command, env = native.native_command(application, session_id='known-session', resume=True,
        prompt_path=tmp_path / 'task.md', directory=tmp_path)
    assert '--model' not in command and '-m' not in command
    assert '--dangerously-bypass-approvals-and-sandbox' not in command
    assert '--auto' not in command
    assert 'known-session' in command
    if application == 'codex':
        assert command[0] == 'desktop-codex'
        assert 'CODEX_THREAD_ID' not in env
    if application == 'opencode':
        assert command[0] == 'opencode'
        assert '--file' in command
        # Does not create a DS-specific inline provider or choose its model.
        assert 'deepseek-official/deepseek-flash' not in command


def test_stream_reports_confirmed_session_before_final_result(tmp_path, monkeypatch):
    events = []
    monkeypatch.setattr(native, 'native_command', lambda *args, **kwargs: (['fake'], {}))
    monkeypatch.setattr(native, 'process_identity', lambda pid: {'pid': pid, 'created': 1})
    class Process:
        pid, returncode = 42, 0
        def poll(self):
            return 0
    def launch(*args, **kwargs):
        for event in [{'type': 'system', 'subtype': 'init', 'session_id': 'session-confirmed'},
                      {'type': 'result', 'session_id': 'session-confirmed', 'result': 'hello', 'is_error': False}]:
            kwargs['stdout'].write(json.dumps(event).encode() + b'\n')
        kwargs['stdout'].flush()
        return Process()
    monkeypatch.setattr(native, 'popen_service', launch)
    result = native.run_native_agent('claude', 'hello', directory=tmp_path, on_event=events.append,
                                     log_directory=tmp_path / 'logs')
    assert result['ok'] and result['text'] == 'hello'
    assert any(e.get('session_id') == 'session-confirmed' and e.get('confirmed') for e in events)
    assert events[-1] == {'type': 'process', 'identity': {}}


def test_zero_exit_with_opencode_error_is_still_a_failed_turn(tmp_path, monkeypatch):
    monkeypatch.setattr(native, 'native_command', lambda *args, **kwargs: (['fake'], {}))
    monkeypatch.setattr(native, 'process_identity', lambda pid: {'pid': pid, 'created': 1})
    class Process:
        pid, returncode = 42, 0
        def poll(self):
            return 0
    def launch(*args, **kwargs):
        events = [{'type': 'text', 'sessionID': 'session', 'part': {'type': 'text', 'text': 'partial'}},
                  {'type': 'error', 'sessionID': 'session', 'error': {'name': 'APIError'}}]
        kwargs['stdout'].write(('\n'.join(json.dumps(e) for e in events) + '\n').encode())
        kwargs['stdout'].flush()
        return Process()
    monkeypatch.setattr(native, 'popen_service', launch)
    result = native.run_native_agent('opencode', 'hello', directory=tmp_path, log_directory=tmp_path / 'logs')
    assert not result['ok'] and result['error'] == 'api_error'


def test_resume_accepts_same_identity_and_drains_final_output_written_during_exit(tmp_path, monkeypatch):
    monkeypatch.setattr(native, 'native_command', lambda *args, **kwargs: (['fake'], {}))
    monkeypatch.setattr(native, 'process_identity', lambda pid: {'pid': pid, 'created': 1})
    class Process:
        pid, returncode, written = 42, 0, False
        def poll(self):
            if not self.written:
                self.written = True
                # No newline, and written after reader.read() but before the
                # process-exit check: a real race that formerly lost replies.
                self.output.write(json.dumps({'type': 'result', 'session_id': 'original',
                                              'result': 'resumed', 'is_error': False}).encode())
                self.output.flush()
            return 0
    def launch(*args, **kwargs):
        process = Process()
        process.output = kwargs['stdout']
        return process
    monkeypatch.setattr(native, 'popen_service', launch)
    result = native.run_native_agent('claude', 'resume', directory=tmp_path,
        session_id='original', resume=True, log_directory=tmp_path / 'logs')
    assert result['ok'] and result['session_id'] == 'original' and result['text'] == 'resumed'


def test_expired_provider_key_is_not_treated_as_retryable_api_outage():
    assert native.native_error_code({'data': {'message': 'This API key has expired.'}}) == 'authentication_error'


def test_opencode_final_message_does_not_include_previous_tool_step_text(tmp_path, monkeypatch):
    monkeypatch.setattr(native, 'native_command', lambda *args, **kwargs: (['fake'], {}))
    monkeypatch.setattr(native, 'process_identity', lambda pid: {'pid': pid, 'created': 1})
    class Process:
        pid, returncode = 42, 0
        def poll(self):
            return 0
    def launch(*args, **kwargs):
        events = [{'type': 'text', 'sessionID': 'session', 'part': {'type': 'text', 'messageID': 'first', 'text': 'Reading context...'}},
                  {'type': 'text', 'sessionID': 'session', 'part': {'type': 'text', 'messageID': 'final',
                   'text': '{"outcome":"completed","summary":"hello"}'}}]
        kwargs['stdout'].write(('\n'.join(json.dumps(e) for e in events) + '\n').encode())
        kwargs['stdout'].flush()
        return Process()
    monkeypatch.setattr(native, 'popen_service', launch)
    result = native.run_native_agent('opencode', 'hello', directory=tmp_path, log_directory=tmp_path / 'logs')
    assert result['ok']
    assert json.loads(result['text'])['summary'] == 'hello'
