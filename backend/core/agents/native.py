"""Run the named local application with its own saved model/login/policy.

The caller owns durable tasks and recovery. Events expose the real session and
process identity immediately, rather than hiding them until final completion.
No model, provider or permission-policy overrides are introduced here.
"""
from __future__ import annotations

import json
import os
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


def native_command(application: str, *, session_id: str, resume: bool, prompt_path: Path,
                   directory: Path) -> tuple[list[str], dict]:
    """Native CLI argv; opencode intentionally does not use the DS resource route."""
    env = os.environ.copy()
    if application == 'claude':
        args = ['-p', '--output-format', 'stream-json', '--verbose',
                '--resume' if resume else '--session-id', session_id,
                '--allowedTools', 'Bash', 'Read', 'Edit', 'Write', 'Glob', 'Grep', 'WebFetch', 'WebSearch',
                '--disallowedTools', 'Task', 'CronCreate', 'CronDelete', 'ScheduleWakeup']
    elif application == 'codex':
        from backend.core.codex.escalation import resolve_codex_executable
        env.pop('CODEX_THREAD_ID', None)
        args = ['exec', '--json'] + (['resume', session_id] if resume else []) + ['-']
        return [resolve_codex_executable(prefer_desktop=True), *args], env
    elif application == 'opencode':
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
                     on_event=None, log_directory: Path | None = None) -> dict:
    """Stream session/progress/child ownership and return one bounded turn.

    A live child is always terminated before returning a timeout/error. A final
    text alone cannot turn a failed transport into completion.
    ``permission_denials`` lists denied tool names even on an ok turn; callers
    must not treat it as success unless the structured report says completed.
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
                                      prompt_path=prompt_path, directory=Path(directory))
        try:
            with prompt_path.open('rb') as incoming, (root / 'out.jsonl').open('wb') as out, (root / 'err.log').open('wb') as err:
                process = popen_service(command, cwd=str(directory), env=env, stdin=incoming,
                                        stdout=out, stderr=err, close_fds=True)
                emit({'type': 'process', 'identity': process_identity(process.pid)})
                deadline = time.monotonic() + timeout
                with (root / 'out.jsonl').open('rb') as reader:
                    pending, exited = b'', False
                    while True:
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
                                session_id = str(sid)
                                confirmed = True
                                emit({'type': 'session', 'session_id': session_id, 'confirmed': True})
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
