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
from pathlib import Path
from uuid import uuid4

from backend.core.agents.cli import cli_command
from backend.core.agents.background import process_identity
from backend.core.services.launcher import popen_service
from backend.core.temp_paths import codeyun_temp_root

APPLICATIONS = ('claude', 'codex', 'opencode')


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
        env.pop('CODEX_THREAD_ID', None)
        args = ['exec', '--json'] + (['resume', session_id] if resume else []) + ['-']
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
                     on_event=None) -> dict:
    """Stream session/progress/child ownership and return one bounded turn.

    A live child is always terminated before returning a timeout/error. A final
    text alone cannot turn a failed transport or denied tool into completion.
    """
    if application not in APPLICATIONS:
        raise ValueError('Unknown native application')
    emit = on_event or (lambda event: None)
    if application == 'claude' and not session_id:
        session_id = str(uuid4())
        emit({'type': 'session', 'session_id': session_id})
    final, failure, completed, process = '', '', False, None
    with tempfile.TemporaryDirectory(dir=codeyun_temp_root('native-agents')) as temporary:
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
                    pending = b''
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
                            if sid and sid != session_id:
                                if resume and session_id:
                                    failure = 'session_identity_mismatch'
                                session_id = str(sid)
                                emit({'type': 'session', 'session_id': session_id})
                            if application == 'claude':
                                if event.get('type') == 'assistant':
                                    chunks = (event.get('message') or {}).get('content', [])
                                    text = '\n'.join(str(x.get('text', '')) for x in chunks if x.get('type') == 'text')
                                    if text:
                                        emit({'type': 'progress', 'text': text[-8000:]})
                                if event.get('type') == 'result':
                                    final = str(event.get('result') or '')
                                    completed = not event.get('is_error')
                                    if event.get('permission_denials'):
                                        failure = 'permission_denied'
                                    elif event.get('is_error'):
                                        failure = 'api_error'
                            elif application == 'codex':
                                item = event.get('item') or {}
                                if event.get('type') == 'item.completed' and item.get('type') == 'agent_message':
                                    final = str(item.get('text') or '')
                                    emit({'type': 'progress', 'text': final[-8000:]})
                                if event.get('type') == 'turn.completed':
                                    completed = True
                                if event.get('type') == 'turn.failed':
                                    failure = 'api_error'
                            else:
                                if part.get('type') == 'text' and part.get('text'):
                                    final += str(part['text']) + '\n'
                                    emit({'type': 'progress', 'text': final[-8000:]})
                                if event.get('type') == 'error':
                                    failure = 'api_error'
                                completed = bool(final)
                        if process.poll() is not None:
                            break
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
        except FileNotFoundError:
            failure = 'missing_cli'
        finally:
            if process and process.poll() is None:
                process.kill()
                process.wait(timeout=10)
            emit({'type': 'process', 'identity': {}})
    return {'ok': completed and bool(final.strip()) and not failure, 'text': final.strip(),
            'session_id': session_id, 'error': failure or ('' if completed else 'missing_final')}
