import json

import pytest

from backend.core.agents import native

SECRET = 'rm -rf C:/secret token=sk-live-123'


def test_claude_activity_and_retry_events_carry_no_tool_input_or_result():
    events = [
        {'type': 'system', 'subtype': 'api_retry', 'attempt': 3, 'max_retries': 10, 'error_status': 529,
         'error': SECRET},
        {'type': 'assistant', 'message': {'content': [
            {'type': 'text', 'text': 'thinking'},
            {'type': 'tool_use', 'id': 'tu1', 'name': 'Bash', 'input': {'command': SECRET}}]}},
        {'type': 'user', 'message': {'content': [
            {'type': 'tool_result', 'tool_use_id': 'tu1', 'is_error': True, 'content': SECRET}]}},
    ]
    out = [item for event in events for item in native.activity_events('claude', event)]
    assert out == [{'type': 'provider_retry', 'attempt': 3, 'status': 529},
                   {'type': 'activity', 'phase': 'tool-start', 'tool': 'Bash', 'id': 'tu1'},
                   {'type': 'activity', 'phase': 'tool-finish', 'id': 'tu1', 'error': True}]
    assert 'secret' not in json.dumps(out).lower()


def test_codex_activity_and_reconnect_events_are_sanitized():
    events = [
        {'type': 'item.started', 'item': {'id': 'i1', 'type': 'command_execution', 'command': SECRET}},
        {'type': 'item.completed', 'item': {'id': 'i1', 'type': 'command_execution', 'aggregated_output': SECRET}},
        {'type': 'item.completed', 'item': {'id': 'i2', 'type': 'agent_message', 'text': 'not a tool'}},
        {'type': 'error', 'message': 'Reconnecting... 2/5 ' + SECRET},
        {'type': 'assistant', 'message': 'malformed'},
    ]
    out = [item for event in events for item in native.activity_events('codex', event)]
    assert out == [{'type': 'activity', 'phase': 'tool-start', 'tool': 'command_execution', 'id': 'i1'},
                   {'type': 'activity', 'phase': 'tool-finish', 'tool': 'command_execution', 'id': 'i1'},
                   {'type': 'provider_retry', 'attempt': 2, 'status': None}]
    assert native.activity_events('claude', {'type': 'assistant', 'message': 'malformed'}) == []


class Fenced(RuntimeError):
    pass


def test_callback_exception_stops_owned_child_tree_before_propagating(tmp_path, monkeypatch):
    """A fencing callback (stale/cancelled attempt) must stop the live CLI, never let it keep working."""
    monkeypatch.setattr(native, 'native_command', lambda *args, **kwargs: (['fake'], {}))
    monkeypatch.setattr(native, 'process_identity', lambda pid: {'pid': pid, 'created': 1})
    killed = []

    class Process:
        pid, returncode = 4242, None

        def poll(self):
            return self.returncode

        def terminate(self):
            killed.append(('terminate', self.pid))
            self.returncode = -15

        def wait(self, timeout=None):
            return self.returncode

    process = Process()

    def launch(*args, **kwargs):
        stream = [{'type': 'system', 'subtype': 'init', 'session_id': 's1'},
                  {'type': 'assistant', 'session_id': 's1', 'message': {'content': [
                      {'type': 'tool_use', 'id': 't1', 'name': 'Edit', 'input': {}}]}}]
        kwargs['stdout'].write(b''.join(json.dumps(e).encode() + b'\n' for e in stream))
        kwargs['stdout'].flush()
        return process

    def taskkill(command, **kwargs):
        killed.append(('taskkill', command))
        process.returncode = 1

    monkeypatch.setattr(native, 'popen_service', launch)
    monkeypatch.setattr(native.subprocess, 'run', taskkill)
    seen = []

    def on_event(event):
        seen.append(event)
        if event.get('type') == 'activity':
            raise Fenced('attempt no longer owns the task')

    with pytest.raises(Fenced):
        native.run_native_agent('claude', 'work', directory=tmp_path, on_event=on_event,
                                log_directory=tmp_path / 'logs')
    assert process.poll() is not None
    assert killed and (killed[0][0] == 'terminate' or '/T' in killed[0][1] and str(process.pid) in killed[0][1])
    assert seen[-1] == {'type': 'process', 'identity': {}}
