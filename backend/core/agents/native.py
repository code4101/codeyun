"""Run the named local application with its own saved model/login/policy.

The caller owns durable tasks and recovery. Events expose the real session and
process identity immediately, rather than hiding them until final completion.
No model, provider or permission-policy overrides are introduced here.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import time
from contextlib import nullcontext
from pathlib import Path
from uuid import uuid4

from backend.core.agents.cli import cli_command
from backend.core.agents.background import process_identity
from backend.core.services.launcher import popen_service
from backend.core.temp_paths import codeyun_temp_root

APPLICATIONS = ('claude', 'codex', 'opencode')
TOOL_PROFILES = ('default', 'read_only')
# Read-only planners: the only built-in tools CC exposes; codex uses its own sandbox.
READ_ONLY_CLAUDE_TOOLS = ('Read', 'Glob', 'Grep')
MUTATING_CLAUDE_TOOLS = ('Bash', 'PowerShell', 'Edit', 'Write', 'NotebookEdit', 'WebFetch', 'WebSearch',
                         'Task', 'CronCreate', 'CronDelete', 'ScheduleWakeup')


def native_error_code(value) -> str:
    """Classify provider diagnostics without exposing credentials/raw stderr."""
    message = json.dumps(value, ensure_ascii=False).lower()
    if any(x in message for x in ['api key has expired', 'unauthorized', 'authentication failed', 'not logged in', 'invalid api key']):
        return 'authentication_error'
    if any(x in message for x in ['permission denied', 'permission request rejected', 'permission_denials']):
        return 'permission_denied'
    if any(x in message for x in ['error loading config', 'unknown variant', 'modelnotfound', 'providermodelnotfound']):
        return 'configuration_error'
    return 'api_error'


CODEX_TOOL_ITEMS = {'command_execution', 'mcp_tool_call', 'file_change', 'web_search'}
_RETRY = re.compile(r'(\d+)\s*/\s*\d+')


def _status(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def activity_events(application: str, event: dict) -> list[dict]:
    """Sanitized liveness events: tool name/id/error flag and provider retry count/status only.

    Never includes tool inputs, results, commands or provider messages, so a
    supervisor can tell a long live tool or an API retry loop from no progress.
    """
    out = []
    if application == 'claude':
        if event.get('type') == 'system' and event.get('subtype') == 'api_retry':
            out.append({'type': 'provider_retry', 'attempt': _status(event.get('attempt')),
                        'status': _status(event.get('error_status'))})
        if event.get('type') in {'assistant', 'user'}:
            content = (event.get('message') or {}).get('content') if isinstance(event.get('message'), dict) else None
            for item in content if isinstance(content, list) else []:
                if not isinstance(item, dict):
                    continue
                if item.get('type') == 'tool_use':
                    out.append({'type': 'activity', 'phase': 'tool-start', 'tool': str(item.get('name', ''))[:80],
                                'id': str(item.get('id', ''))[:120]})
                elif item.get('type') == 'tool_result':
                    out.append({'type': 'activity', 'phase': 'tool-finish', 'id': str(item.get('tool_use_id', ''))[:120],
                                'error': bool(item.get('is_error'))})
    elif application == 'codex':
        item = event.get('item') if isinstance(event.get('item'), dict) else {}
        if event.get('type') in {'item.started', 'item.completed'} and item.get('type') in CODEX_TOOL_ITEMS:
            out.append({'type': 'activity', 'phase': 'tool-start' if event['type'] == 'item.started' else 'tool-finish',
                        'tool': item['type'], 'id': str(item.get('id', ''))[:120]})
        if event.get('type') == 'error' and str(event.get('message', '')).startswith('Reconnecting'):
            match = _RETRY.search(str(event.get('message')))
            out.append({'type': 'provider_retry', 'attempt': int(match.group(1)) if match else None, 'status': None})
    return out


def native_command(application: str, *, session_id: str, resume: bool, prompt_path: Path,
                   directory: Path, tool_profile: str = 'default',
                   read_dirs: tuple = ()) -> tuple[list[str], dict]:
    """Native CLI argv; opencode intentionally does not use the DS resource route.

    ``tool_profile='read_only'`` limits CC to Read/Glob/Grep (``--tools`` removes
    every other built-in tool) and runs codex in its ``read-only`` sandbox.
    opencode has no read-only profile and is refused rather than guessed.
    ``read_dirs`` (read-only CC only) are extra directories CC may read via
    ``--add-dir``; codex's read-only sandbox already reads outside its cwd.
    """
    if tool_profile not in TOOL_PROFILES:
        raise ValueError('Unknown tool profile')
    env = os.environ.copy()
    read_only = tool_profile == 'read_only'
    if read_dirs and not read_only:
        raise ValueError('read_dirs requires the read_only tool profile')
    if application == 'claude' and read_only:
        args = ['-p', '--output-format', 'stream-json', '--verbose',
                '--resume' if resume else '--session-id', session_id,
                *(['--add-dir', *map(str, read_dirs)] if read_dirs else []),
                '--tools', ','.join(READ_ONLY_CLAUDE_TOOLS),
                '--allowedTools', *READ_ONLY_CLAUDE_TOOLS,
                '--disallowedTools', *MUTATING_CLAUDE_TOOLS]
    elif application == 'claude':
        args = ['-p', '--output-format', 'stream-json', '--verbose',
                '--resume' if resume else '--session-id', session_id,
                '--allowedTools', 'Bash', 'Read', 'Edit', 'Write', 'Glob', 'Grep', 'WebFetch', 'WebSearch',
                '--disallowedTools', 'Task', 'CronCreate', 'CronDelete', 'ScheduleWakeup']
    elif application == 'codex':
        from backend.core.codex.escalation import resolve_codex_executable
        env.pop('CODEX_THREAD_ID', None)
        sandbox = ['-c', 'sandbox_mode="read-only"'] if read_only else []
        args = ['exec', '--json'] + (['resume', session_id] if resume else []) + sandbox + ['-']
        return [resolve_codex_executable(prefer_desktop=True), *args], env
    elif application == 'opencode':
        if read_only:
            raise ValueError('opencode has no read-only tool profile')
        args = ['run', 'Read the attached task and return the requested final JSON.',
                '--format', 'json', '--dir', str(directory)]
        if resume:
            args += ['--session', session_id]
        args += ['--file', str(prompt_path)]
    else:
        raise ValueError('Unknown native application')
    return cli_command(application, args, env)


def run_native_agent(application: str, prompt: str, *, directory: str | Path,
                     session_id: str = '', resume: bool = False, timeout: int = 3600,
                     on_event=None, log_directory: Path | None = None, tool_profile: str = 'default',
                     read_dirs: tuple = ()) -> dict:
    """Stream session/progress/child ownership and return one bounded turn.

    A live child is always terminated before returning a timeout/error. A final
    text alone cannot turn a failed transport into completion.
    ``permission_denials`` lists denied tool names even on an ok turn; callers
    must not treat it as success unless the structured report says completed.
    A resumed turn reporting another session stops at once (whole child tree)
    with ``session_identity_mismatch``; the wrong session never keeps working.
    Events: ``session``, ``process`` (identity, ``{}`` once stopped),
    ``progress`` (text tail), ``session_mismatch`` and the sanitized
    ``activity``/``provider_retry`` of ``activity_events``. An exception raised
    by ``on_event`` stops the whole child tree before propagating.
    """
    if application not in APPLICATIONS:
        raise ValueError('Unknown native application')
    emit = on_event or (lambda event: None)
    if application == 'claude' and not session_id:
        session_id = str(uuid4())
        emit({'type': 'session', 'session_id': session_id})
    final, failure, completed, process, confirmed, message_id = '', '', False, None, False, ''
    denied: list[str] = []
    if log_directory:
        log_directory.mkdir(parents=True, exist_ok=True)
    context = nullcontext(str(log_directory)) if log_directory else tempfile.TemporaryDirectory(dir=codeyun_temp_root('native-agents'))
    with context as temporary:
        root = Path(temporary)
        prompt_path = root / 'task.md'
        prompt_path.write_text(prompt, encoding='utf-8')
        command, env = native_command(application, session_id=session_id, resume=resume,
                                      prompt_path=prompt_path, directory=Path(directory),
                                      tool_profile=tool_profile, read_dirs=tuple(read_dirs))
        try:
            with prompt_path.open('rb') as incoming, (root / 'out.jsonl').open('wb') as out, (root / 'err.log').open('wb') as err:
                process = popen_service(command, cwd=str(directory), env=env, stdin=incoming,
                                        stdout=out, stderr=err, close_fds=True)
                emit({'type': 'process', 'identity': process_identity(process.pid)})
                deadline = time.monotonic() + timeout
                with (root / 'out.jsonl').open('rb') as reader:
                    pending, exited = b'', False
                    while failure != 'session_identity_mismatch':
                        pending += reader.read()
                        while b'\n' in pending:
                            line, pending = pending.split(b'\n', 1)
                            try:
                                event = json.loads(line)
                            except (ValueError, UnicodeDecodeError):
                                continue
                            if not isinstance(event, dict):
                                continue
                            sid = event.get('session_id') or event.get('sessionID')
                            if event.get('type') == 'thread.started':
                                sid = event.get('thread_id')
                            part = event.get('part') or {}
                            if not isinstance(part, dict):
                                part = {}
                            sid = sid or part.get('sessionID')
                            if sid and (sid != session_id or not confirmed):
                                if resume and session_id and sid != session_id:
                                    failure = 'session_identity_mismatch'
                                    emit({'type': 'session_mismatch', 'expected': session_id, 'observed': str(sid)})
                                    break
                                session_id = str(sid)
                                confirmed = True
                                emit({'type': 'session', 'session_id': session_id, 'confirmed': True})
                            for item in activity_events(application, event):
                                emit(item)
                            if application == 'claude':
                                if event.get('type') == 'assistant':
                                    chunks = (event.get('message') or {}).get('content', [])
                                    text = '\n'.join(str(x.get('text', '')) for x in chunks if x.get('type') == 'text')
                                    if text:
                                        emit({'type': 'progress', 'text': text[-8000:]})
                                if event.get('type') == 'result':
                                    final = str(event.get('result') or '')
                                    completed = not event.get('is_error')
                                    # A successful turn may list earlier denied
                                    # calls it worked around. Report them (tool
                                    # names only); the caller decides with the
                                    # structured outcome. Failed turns stay denied.
                                    denials = event.get('permission_denials') or []
                                    denied = sorted({str(x.get('tool_name', '')) if isinstance(x, dict) else ''
                                                     for x in denials} - {''}) or (['unknown'] if denials else [])
                                    if denials and (event.get('is_error') or not final.strip()):
                                        failure = 'permission_denied'
                                    elif event.get('is_error'):
                                        failure = native_error_code(event.get('errors') or event.get('result') or '')
                            elif application == 'codex':
                                item = event.get('item') or {}
                                if event.get('type') == 'item.completed' and item.get('type') == 'agent_message':
                                    final = str(item.get('text') or '')
                                    emit({'type': 'progress', 'text': final[-8000:]})
                                if event.get('type') == 'turn.completed':
                                    completed = True
                                if event.get('type') == 'turn.failed':
                                    failure = native_error_code(event.get('error') or event)
                                if event.get('type') == 'error' and not str(event.get('message', '')).startswith('Reconnecting'):
                                    failure = native_error_code(event.get('message') or event)
                            else:
                                if part.get('type') == 'text' and part.get('text'):
                                    current_message = part.get('messageID', '')
                                    if current_message and message_id and current_message != message_id:
                                        final = ''
                                    message_id = current_message or message_id
                                    final += str(part['text']) + '\n'
                                    emit({'type': 'progress', 'text': final[-8000:]})
                                if event.get('type') == 'error':
                                    failure = native_error_code(event.get('error') or event)
                                completed = bool(final)
                        if process.poll() is not None:
                            if exited:
                                break
                            # The child can write between read() and poll().
                            # Drain once more after exit, including a final line
                            # without a trailing newline.
                            exited = True
                            pending += reader.read()
                            if pending and not pending.endswith(b'\n'):
                                pending += b'\n'
                            continue
                        if time.monotonic() >= deadline:
                            failure = 'timeout'
                            break
                        time.sleep(.15)
                if process.poll() is None:
                    if os.name == 'nt':
                        subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                                       capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
                    else:
                        process.terminate()
                    process.wait(timeout=10)
                if process.returncode and not failure:
                    failure = 'api_error'
                diagnostic = (root / 'err.log').read_text(encoding='utf-8', errors='replace').lower()
                if failure and any(word in diagnostic for word in ['error loading config', 'unknown variant', 'modelnotfound', 'provider not found']):
                    failure = 'configuration_error'
                elif failure and any(word in diagnostic for word in ['unauthorized', 'authentication failed', 'not logged in']):
                    failure = 'authentication_error'
        except FileNotFoundError:
            failure = 'missing_cli'
        finally:
            if process and process.poll() is None:
                if os.name == 'nt':
                    subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True,
                                   timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
                else:
                    process.terminate()
                process.wait(timeout=10)
            emit({'type': 'process', 'identity': {}})
    return {'ok': completed and bool(final.strip()) and not failure, 'text': final.strip(),
            'session_id': session_id, 'error': failure or ('' if completed and final.strip() else 'missing_final'),
            'permission_denials': denied}
