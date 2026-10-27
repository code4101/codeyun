import json

import pytest

from backend.core.agents import native


@pytest.fixture(autouse=True)
def raw_cli_args(monkeypatch):
    # Inspect the argv handed to the CLI, not the Windows npm-shim transport.
    monkeypatch.setattr(native, 'cli_command', lambda driver, args, env: (args, env))


def _args(application, **kwargs):
    command, _ = native.native_command(application, session_id='s1', resume=False,
                                       prompt_path=native.Path('task.md'), directory=native.Path('.'), **kwargs)
    return command


def test_default_profile_keeps_existing_claude_tools():
    command = _args('claude')
    assert '--tools' not in command
    allowed = command[command.index('--allowedTools') + 1:command.index('--disallowedTools')]
    assert {'Bash', 'Edit', 'Write'} <= set(allowed)


def test_read_only_claude_exposes_only_read_glob_grep():
    command = _args('claude', tool_profile='read_only')
    assert command[command.index('--tools') + 1] == 'Read,Glob,Grep'
    allowed = command[command.index('--allowedTools') + 1:command.index('--disallowedTools')]
    assert allowed == ['Read', 'Glob', 'Grep']
    denied = command[command.index('--disallowedTools') + 1:]
    assert {'Bash', 'Edit', 'Write', 'NotebookEdit', 'PowerShell'} <= set(denied)
    assert not any('bypass' in part.lower() or 'dangerously' in part.lower() for part in command)


@pytest.mark.parametrize('resume', [False, True])
def test_read_only_codex_uses_cli_read_only_sandbox(monkeypatch, resume):
    import backend.core.codex.escalation as escalation
    monkeypatch.setattr(escalation, 'resolve_codex_executable', lambda **kwargs: 'codex')
    command, _ = native.native_command('codex', session_id='s1', resume=resume, prompt_path=native.Path('t'),
                                       directory=native.Path('.'), tool_profile='read_only')
    assert command[-3:] == ['-c', 'sandbox_mode="read-only"', '-']
    default, _ = native.native_command('codex', session_id='s1', resume=resume, prompt_path=native.Path('t'),
                                       directory=native.Path('.'))
    assert 'sandbox_mode="read-only"' not in default


def test_unknown_or_unsupported_profiles_are_refused():
    with pytest.raises(ValueError):
        _args('claude', tool_profile='write_less')
    with pytest.raises(ValueError):
        _args('opencode', tool_profile='read_only')


def test_resume_session_mismatch_stops_child_tree_immediately(tmp_path, monkeypatch):
    monkeypatch.setattr(native, 'native_command', lambda *args, **kwargs: (['fake'], {}))
    monkeypatch.setattr(native, 'process_identity', lambda pid: {'pid': pid, 'created': 1})
    killed = []

    class Process:
        pid, returncode, alive = 42, None, True

        def poll(self):
            return None if self.alive else 1

        def terminate(self):
            killed.append('terminate')
            self.alive = False

        def wait(self, timeout=None):
            self.alive = False
            return 1

    process = Process()

    def launch(*args, **kwargs):
        # The wrong session keeps running (never exits on its own).
        kwargs['stdout'].write(json.dumps({'type': 'system', 'session_id': 'other'}).encode() + b'\n')
        kwargs['stdout'].flush()
        return process

    def taskkill(command, **kwargs):
        killed.append(command)
        process.alive = False

    monkeypatch.setattr(native, 'popen_service', launch)
    monkeypatch.setattr(native.subprocess, 'run', taskkill)
    events = []
    started = native.time.monotonic()
    result = native.run_native_agent('claude', 'resume', directory=tmp_path, session_id='original', resume=True,
                                     timeout=30, on_event=events.append, log_directory=tmp_path / 'logs')
    assert native.time.monotonic() - started < 5
    assert not result['ok'] and result['error'] == 'session_identity_mismatch'
    assert result['session_id'] == 'original'
    assert killed and (killed[0] == 'terminate' or killed[0][:2] == ['taskkill', '/PID'] and '/T' in killed[0])
    assert {'type': 'session_mismatch', 'expected': 'original', 'observed': 'other'} in events


def test_read_dirs_only_extend_read_only_claude_access():
    command = _args('claude', tool_profile='read_only', read_dirs=('C:/snap', 'C:/ws2'))
    assert command[command.index('--add-dir') + 1:command.index('--tools')] == ['C:/snap', 'C:/ws2']
    with pytest.raises(ValueError):
        _args('claude', read_dirs=('C:/snap',))
