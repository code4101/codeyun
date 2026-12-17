"""cx（Codex CLI）的直连 runner：`codex exec --json` 跑一轮，实现会话运行契约，供共享重试组件在同一会话续流。

原生用法（见 docs/领域/集成/微信直连机器人.md「cx 接入」）：
- 新会话 `codex exec --json -s <sandbox> -`，会话 id 由 codex 分配（thread.started.thread_id），调用方需写回；
- 续接 `codex exec resume --json <id> -`；resume 不接受 -s，沙箱用 `-c sandbox_mode=...`；
- 系统背景用 `-c developer_instructions=...`：只在新会话生效，resume 时沿用会话里持久化的旧背景（实测）。
  因此背景变化（/bot role、/bot name）后的第一次 resume，把新背景以「背景更新」前缀写进本轮输入；
- /btw 分叉：复制主会话 rollout 为新 id 的副本，在副本上 resume，用完删除；主会话 rollout 不变。
  （实测 `resume --ephemeral` 仍会把这一轮追加进原 rollout，不能当分叉用。）
- 原始记录在 $CODEX_HOME/sessions/YYYY/MM/DD/rollout-<时间>-<id>.jsonl。
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time
import uuid

from backend.core.agents.session_relay import (CONTINUE_TEXT, FATAL_PATTERN, IDLE_TIMEOUT_SECONDS, RETRYABLE_PATTERN,
                                          TOOL_IDLE_TIMEOUT_SECONDS, TurnResult, default_kill)

SESSION_LOST = ('（工程提示：原会话记录已丢失，已开新会话。不要假设记得旧对话，'
                '仍按本群职责预设与当前消息处理。）\n\n')
SESSION_PROVIDER_CHANGED = ('（工程提示：原会话属于旧模型服务，无法续接，已开新会话。'
                            '不要假设记得旧对话，仍按本群职责预设与当前消息处理。）\n\n')
BACKGROUND_UPDATE = '（背景更新：以下设定取代此前的系统背景）\n{instructions}\n\n'
WRITE_TOOLS = {'Bash', 'Edit', 'Write', 'NotebookEdit'}
RECONNECT_LIMIT_SECONDS = 300  # codex 断网时无限「Reconnecting...」，持续这么久只有重连错误就判为可续流失败
TOOL_ITEMS = {'command_execution', 'mcp_tool_call', 'file_change', 'web_search', 'collab_tool_call'}



def codex_home() -> Path:
    return Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')


def rollout_path(session_id: str, *, sessions_root: Path | None = None) -> Path:
    root = sessions_root or codex_home() / 'sessions'
    found = next(iter(sorted(root.glob(f'*/*/*/rollout-*-{session_id}.jsonl*'))), None) if root.exists() else None
    return found or root / f'rollout-missing-{session_id}.jsonl'


def toml_string(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)  # JSON 字符串即合法的 TOML basic string


def default_executable() -> str:
    from backend.core.codex.escalation import resolve_codex_executable
    return resolve_codex_executable(prefer_desktop=True)


def default_spawn(args: list[str], *, cwd: str, env: dict):
    from backend.core.services.launcher import popen_service
    return popen_service([default_executable(), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='replace', bufsize=1, cwd=cwd,
                         env={**os.environ, **env}, close_fds=True)


SUPPLEMENT_POLL_SECONDS = 2.0


def _snake(name) -> str:
    return ''.join('_' + c.lower() if c.isupper() else c for c in str(name or ''))


def project_app_event(method: str, params: dict) -> dict | None:
    """app-server 通知投影成 exec --json 的事件形状，进度展示等调用方不感知传输差异。"""
    names = {'turn/started': 'turn.started', 'turn/completed': 'turn.completed',
             'item/started': 'item.started', 'item/completed': 'item.completed'}
    if method not in names:
        return None
    item = dict(params.get('item') or {})
    if item:
        item['type'] = _snake(item.get('type'))
    return {'type': names[method], 'item': item}


def classify_cx(completed: bool, failure: str, exit_code: int | None, stderr: str, *, error_info=None) -> tuple[str, str]:
    if completed and not failure and exit_code in (0, None):
        return 'ok', ''
    # A terminal protocol error is authoritative. Startup stderr can contain
    # unrelated auth warnings, URLs and timestamps; do not let them reclassify
    # an actual transport failure or leak a raw log into the user response.
    text = failure.strip() or stderr[-2000:].strip() or f'exit {exit_code}'
    if error_info in ('unauthorized', 'usageLimitExceeded', 'badRequest', 'sandboxError', 'contextWindowExceeded'):
        return 'fatal', text[:2000]
    if isinstance(error_info, dict) and 'httpConnectionFailed' in error_info:
        code = (error_info['httpConnectionFailed'] or {}).get('httpStatusCode')
        if code in (400, 401, 403):
            return 'fatal', text[:2000]
        if code is None or code == 429 or isinstance(code, int) and code >= 500:
            return 'retryable', text[:2000]
    if FATAL_PATTERN.search(text):
        return 'fatal', text[:2000]
    if RETRYABLE_PATTERN.search(text):
        return 'retryable', text[:2000]
    return 'fatal', text[:2000]


class CxRunner:
    agent = 'cx'
    ephemeral_fork = True  # /btw 分叉副本用完即删：续流必须重跑分叉，不能续写主会话

    def __init__(self, *, spawn=default_spawn, kill=default_kill, extra_args=(), sessions_root: Path | None = None,
                 instructions_state: Path | None = None, env: dict | None = None,
                 env_provider=None, default_model: str | None = None, models=()):
        self.spawn, self.kill = spawn, kill
        self._instructions_state = instructions_state  # {session_id: 已生效背景的摘要}
        self.extra_args = list(extra_args)  # 例如 -c model_providers... 用于故障注入
        self.sessions_root = sessions_root
        self.env = dict(env or {})
        self.env_provider = env_provider
        self.default_model = default_model
        self.models = set(models or ())
        self._provider_cache: dict[str, str] = {}

    def current_env(self) -> dict:
        env = dict(self.env)
        if self.env_provider is not None:
            env.update(self.env_provider() or {})
        return env

    # ---- provider ----
    def transcript_path(self, cwd, session_id: str, *, projects_root: Path | None = None) -> Path:
        return rollout_path(session_id, sessions_root=self.sessions_root)

    def current_session_provider(self) -> str:
        """本次启动绑定的 model provider id；空串表示调用方未显式绑定。"""
        args = self.extra_args
        for index, arg in enumerate(args[:-1]):
            if arg == '-c' and args[index + 1].startswith('model_provider='):
                return args[index + 1].split('=', 1)[1].strip().strip('"\'')
        return ''

    def session_provider(self, session_id: str) -> str | None:
        """读取 Codex 会话首行记录的 provider，判断该 thread 能否在当前服务下续接。"""
        if not session_id:
            return None
        if session_id in self._provider_cache:
            return self._provider_cache[session_id]
        path = self.transcript_path(None, session_id)
        provider = None
        if path.exists():
            try:
                if path.suffix == '.zst':
                    import zstandard
                    with path.open('rb') as raw, zstandard.ZstdDecompressor().stream_reader(raw) as stream:
                        line = stream.read(2 << 20).split(b'\n', 1)[0]
                else:
                    with path.open('rb') as stream:
                        line = stream.readline()
                meta = json.loads(line.decode('utf-8'))
                provider = str((meta.get('payload') or {}).get('model_provider') or '').strip() or None
            except Exception:
                provider = None
        if provider:
            self._provider_cache[session_id] = provider
        return provider

    def compatible_resume(self, session_id: str, text: str, resume: bool) -> tuple[str, str, bool, bool]:
        """provider 切换后旧 thread 必然拒绝 resume，直接改走新会话，别浪费一轮失败。"""
        if not resume or not session_id:
            return session_id, text, resume, False
        current = self.current_session_provider()
        stored = self.session_provider(session_id)
        if not current or not stored or stored == current:
            return session_id, text, resume, False
        return str(uuid.uuid4()), SESSION_PROVIDER_CHANGED + text, False, True

    @staticmethod
    def sandbox(allowed_tools) -> str:
        """已授予写工具的轮次使用完全访问，以运行仓库外的本机业务环境。"""
        return 'danger-full-access' if WRITE_TOOLS & set(allowed_tools or []) else 'read-only'

    def effective_model(self, model: str | None) -> str | None:
        """Keep a caller-selected model only when this runner can bill it.

        The exec and app-server transports must resolve the same fallback;
        otherwise a queued turn silently bills the desktop default provider.
        """
        if self.default_model and (not model or (self.models and model not in self.models)):
            return self.default_model
        return model

    def args(self, *, session_id: str, resume: bool, fork: bool, allowed_tools, images, system_prompt_file,
             model: str | None) -> list[str]:
        common = ['--json', '--skip-git-repo-check', '-c', f'sandbox_mode="{self.sandbox(allowed_tools)}"',
                  '-c', 'approval_policy="never"']
        model = self.effective_model(model)
        if model:
            common += ['-m', model]
        if system_prompt_file:
            instructions = Path(system_prompt_file).read_text(encoding='utf-8')
            common += ['-c', 'developer_instructions=' + toml_string(instructions)]
        for image in images:
            common += ['-i', str(image)]
        common += self.extra_args
        if resume or fork:
            return ['exec', 'resume', *common, session_id, '-']
        return ['exec', *common, '-']

    def run_turn(self, *, cwd, session_id: str, text: str, images=(), resume: bool = True, fork: bool = False,
                 allowed_tools=None, disallowed_tools=None, timeout: float | None = None,
                 idle_timeout: float | None = IDLE_TIMEOUT_SECONDS,
                 tool_idle_timeout: float | None = TOOL_IDLE_TIMEOUT_SECONDS, stop_event=None,
                 system_prompt_file: str | None = None, model: str | None = None, on_accepted=None,
                 on_event=None, reconnect_limit: float | None = RECONNECT_LIMIT_SECONDS,
                 supplements=None, workspace_write: bool = False) -> TurnResult:
        """运行一轮并保留原始会话身份。turn.started 视为输入已被接收。

        传入 supplements时改走 codex app-server：turn/steer 插话，
        RPC 确认即 admitted；失败或轮次已结束的补充 release 后退回下一轮。分叉仍走 exec。
        """
        stop_event = stop_event or threading.Event()
        session_id, text, resume, rotated = self.compatible_resume(session_id, text, resume)
        if rotated:
            fork = False  # 旧 rollout 属于别的 provider，不能复制后续接
        if workspace_write and fork:
            raise ValueError('Scoped workspace writes cannot use the exec fork path')
        if workspace_write or (supplements is not None and not fork):
            return self._run_app_server(cwd=cwd, session_id=session_id, text=text, images=images, resume=resume,
                                        allowed_tools=allowed_tools, timeout=timeout, idle_timeout=idle_timeout,
                                        tool_idle_timeout=tool_idle_timeout, stop_event=stop_event,
                                        system_prompt_file=system_prompt_file, model=model,
                                        on_accepted=on_accepted, on_event=on_event, supplements=supplements,
                                        workspace_write=workspace_write)
        fork_copy = None
        if fork:  # 在主会话 rollout 的副本上续接，主会话不受影响
            fork_copy, session_id = self.copy_session(session_id)
        try:
            return self._run(cwd=cwd, session_id=session_id, text=text, images=images, resume=resume or fork,
                             fork=fork, allowed_tools=allowed_tools, timeout=timeout, idle_timeout=idle_timeout,
                             tool_idle_timeout=tool_idle_timeout, stop_event=stop_event,
                             system_prompt_file=system_prompt_file, model=model, on_accepted=on_accepted,
                             on_event=on_event, reconnect_limit=reconnect_limit)
        finally:
            if fork_copy is not None:
                fork_copy.unlink(missing_ok=True)

    def app_client(self):
        """每轮一个 app-server 进程，复用旧版微信 Agent 的公共传输（start/rpc/events）。"""
        from backend.core.codex.wechat_agent import CodexWechatClient
        return CodexWechatClient(extra_args=self.extra_args, env=self.current_env())

    def _run_app_server(self, *, cwd, session_id, text, images, resume, allowed_tools, timeout, idle_timeout,
                        tool_idle_timeout, stop_event, system_prompt_file, model, on_accepted, on_event,
                        supplements, workspace_write: bool = False) -> TurnResult:
        instructions = Path(system_prompt_file).read_text(encoding='utf-8') if system_prompt_file else ''
        digest = hashlib.sha256(instructions.encode('utf-8')).hexdigest()[:16] if instructions else ''
        if resume and instructions and self._applied().get(session_id) != digest:
            text = BACKGROUND_UPDATE.format(instructions=instructions) + text
        client = self.app_client()
        model = self.effective_model(model)
        counts: dict = {}
        current = session_id if resume else ''
        accepted, completed, last_text, failure, status, steers = False, False, '', '', None, []
        failure_info = None
        try:
            client.start()
            sandbox = 'workspace-write' if workspace_write else self.sandbox(allowed_tools)
            params = {'cwd': str(cwd), 'approvalPolicy': 'never', 'sandbox': sandbox}
            config = {'config': {'developer_instructions': instructions}} if instructions else {}
            resumed = False
            if resume:
                from backend.core.codex.wechat_agent import resume_codex_thread
                try:
                    thread = resume_codex_thread(client, session_id, params)['thread']
                    resumed = True
                except RuntimeError as exc:
                    detail = str(exc)
                    if 'no rollout found' not in detail and 'modelProviderMismatch' not in detail:
                        raise
                    # The stored rollout was purged or belongs to another model
                    # provider. A bot chat must keep serving instead of failing
                    # every turn; start fresh and tell the model its memory is gone.
                    thread = client.rpc('thread/start', {**params, **config})['thread']
                    text = (SESSION_PROVIDER_CHANGED if 'modelProviderMismatch' in detail else SESSION_LOST) + text
            else:
                thread = client.rpc('thread/start', {**params, **config})['thread']
            current = thread['id']
            if resumed and current != session_id:
                raise RuntimeError('Codex resumed a different group session; refusing to continue')
            if on_event:
                on_event({'type': 'thread.started', 'thread_id': current})
            with client.lock:
                client.run_threads[current] = client.run_threads.get(current, 0) + 1
            inputs = [{'type': 'text', 'text': text}] + [{'type': 'localImage', 'path': str(i)} for i in images]
            # A resumed thread may have persisted a different per-turn policy.
            # Set the policy for this request before any tools can run.
            turn_policy = {'type': 'dangerFullAccess' if sandbox == 'danger-full-access' else 'readOnly'}
            if workspace_write:
                turn_policy = {'type': 'workspaceWrite', 'writableRoots': [str(Path(cwd).resolve())],
                               'networkAccess': False, 'excludeTmpdirEnvVar': True, 'excludeSlashTmp': True}
            turn_id = client.rpc('turn/start', {'threadId': current, 'input': inputs,
                                                'approvalPolicy': 'never', 'sandboxPolicy': turn_policy,
                                                **({'cwd': str(cwd)} if workspace_write else {}),
                                                **({'model': model} if model else {})})['turn']['id']
            started = last_event = next_offer = time.monotonic()
            running: set = set()
            while True:
                now = time.monotonic()
                if stop_event.is_set():
                    status = 'stopped'
                    break
                if timeout is not None and now - started > timeout:
                    status = 'timeout'
                    break
                limit = tool_idle_timeout if running and tool_idle_timeout is not None else idle_timeout
                if limit is not None and now - last_event > limit:
                    status = 'stalled'
                    break
                if supplements is not None and accepted and now >= next_offer:
                    next_offer = now + SUPPLEMENT_POLL_SECONDS
                    extra = supplements.take()
                    if extra:
                        try:
                            client.rpc('turn/steer', {'threadId': current, 'expectedTurnId': turn_id,
                                                      'input': [{'type': 'text', 'text': extra}]})
                        except RuntimeError:
                            pass  # 轮次已结束或被拒：release 后退回下一轮
                        else:
                            steers.append(extra)
                            supplements.admitted(extra)
                try:
                    event = client.events.get(timeout=0.2)
                except queue.Empty:
                    continue
                method = event.get('method', '')
                if method == 'transport/exited':
                    failure = 'codex app-server exited: ' + ' | '.join(client.stderr[-3:])
                    break
                ev = event.get('params') or {}
                if ev.get('threadId') != current:
                    continue
                if (ev.get('turnId') or (ev.get('turn') or {}).get('id')) not in (None, turn_id):
                    continue
                last_event = time.monotonic()
                projected = project_app_event(method, ev)
                if projected:
                    counts[projected['type']] = counts.get(projected['type'], 0) + 1
                    if on_event:
                        on_event(projected)
                item = ev.get('item') or {}
                if method == 'turn/started' and not accepted:
                    accepted = True
                    if on_accepted:
                        on_accepted()
                elif method == 'item/started' and _snake(item.get('type')) in TOOL_ITEMS:
                    running.add(item.get('id'))
                elif method == 'item/completed':
                    running.discard(item.get('id'))
                    if item.get('type') == 'agentMessage' and str(item.get('text') or '').strip():
                        last_text = item['text']
                elif method == 'turn/completed':
                    turn = ev.get('turn') or {}
                    if turn.get('status') == 'completed':
                        completed = True
                    else:
                        failure = str((turn.get('error') or {}).get('message') or turn.get('status'))
                        failure_info = (turn.get('error') or {}).get('codexErrorInfo')
                    break
                elif method == 'error' and not ev.get('willRetry'):
                    failure = str((ev.get('error') or {}).get('message') or 'error')
                    failure_info = (ev.get('error') or {}).get('codexErrorInfo')
            if status in {'stopped', 'timeout', 'stalled'}:
                try:
                    client.rpc('turn/interrupt', {'threadId': current, 'turnId': turn_id}, timeout=10)
                except RuntimeError:
                    pass
        except (RuntimeError, KeyError, OSError) as exc:
            failure = failure or str(exc)
        finally:
            if supplements is not None:
                supplements.release()
            client.close()
        if accepted and digest and current:
            self._record(current, digest)
        summary = {'events': counts, 'steers': len(steers), 'transport': 'app-server'}
        if status == 'stalled':
            return TurnResult('retryable', last_text, 'stalled: no events', current, None, summary, accepted)
        if status:
            return TurnResult(status, last_text, status, current, None, summary, accepted)
        result, error = classify_cx(completed, failure, None, ''.join(client.stderr[-20:]), error_info=failure_info)
        if result == 'ok' and not last_text.strip():
            result, error = 'retryable', 'empty reply: turn completed without agent_message'
        return TurnResult(result, last_text, error, current, None, summary, accepted)

    def instructions_state(self) -> Path:
        if self._instructions_state is None:
            from backend.core.settings import get_settings
            self._instructions_state = get_settings().data_dir / 'cc-relay' / 'cx-instructions.json'
        return self._instructions_state

    def _applied(self) -> dict:
        path = self.instructions_state()
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}

    def _record(self, session_id: str, digest: str):
        path = self.instructions_state()
        state = self._applied()
        state[session_id] = digest
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')

    def copy_session(self, session_id: str) -> tuple[Path, str]:
        source = self.transcript_path(None, session_id)
        if not source.exists():
            raise FileNotFoundError(f'codex 会话不存在：{session_id}')
        new_id = str(uuid.uuid4())
        target = source.with_name(source.name.replace(session_id, new_id))
        target.write_text(source.read_text(encoding='utf-8').replace(session_id, new_id), encoding='utf-8')
        return target, new_id

    def _run(self, *, cwd, session_id, text, images, resume, fork, allowed_tools, timeout, idle_timeout,
             tool_idle_timeout, stop_event, system_prompt_file, model, on_accepted, on_event,
             reconnect_limit) -> TurnResult:
        instructions = Path(system_prompt_file).read_text(encoding='utf-8') if system_prompt_file else ''
        digest = hashlib.sha256(instructions.encode('utf-8')).hexdigest()[:16] if instructions else ''
        if resume and not fork and instructions and self._applied().get(session_id) != digest:
            text = BACKGROUND_UPDATE.format(instructions=instructions) + text
        args = self.args(session_id=session_id, resume=resume, fork=fork, allowed_tools=allowed_tools,
                         images=list(images), system_prompt_file=system_prompt_file, model=model)
        process = self.spawn(args, cwd=str(cwd), env=self.current_env())
        lines: queue.Queue = queue.Queue()
        stderr: list[str] = []

        def pump(stream, sink, done=None):
            try:
                for line in stream:
                    sink(line)
            finally:
                if done:
                    done(None)

        threading.Thread(target=pump, args=(process.stdout, lines.put, lines.put), daemon=True).start()
        threading.Thread(target=pump, args=(process.stderr, stderr.append), daemon=True).start()
        try:
            process.stdin.write(text)
            process.stdin.close()
        except OSError:
            pass
        started = last_event = time.monotonic()
        running: set = set()
        current = session_id if resume else ''
        last_text, failure, last_error, completed, accepted, status, counts = '', '', '', False, False, None, {}
        reconnecting_since = None
        while True:
            if stop_event.is_set():
                status = 'stopped'
                break
            now = time.monotonic()
            if timeout is not None and now - started > timeout:
                status = 'timeout'
                break
            limit = tool_idle_timeout if running and tool_idle_timeout is not None else idle_timeout
            if limit is not None and now - last_event > limit:
                status = 'stalled'
                break
            if reconnecting_since is not None and reconnect_limit is not None and now - reconnecting_since > reconnect_limit:
                status = 'reconnecting'
                break
            try:
                line = lines.get(timeout=min(0.5, idle_timeout or 0.5))
            except queue.Empty:
                continue
            if line is None:
                break
            last_event = time.monotonic()
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if on_event:
                on_event(event)
            kind = event.get('type', '?')
            counts[kind] = counts.get(kind, 0) + 1
            item = event.get('item') or {}
            if kind == 'thread.started':
                current = event.get('thread_id') or current
            elif kind == 'turn.started' and not accepted:
                accepted = True
                if on_accepted:
                    on_accepted()
            elif kind == 'item.started' and item.get('type') in TOOL_ITEMS:
                running.add(item.get('id'))
            elif kind == 'item.completed':
                running.discard(item.get('id'))
                if item.get('type') == 'agent_message' and str(item.get('text') or '').strip():
                    last_text = item['text']
            elif kind == 'turn.completed':
                completed = True
                break  # Native completion owns the result; a lingering CLI pipe must not turn it into a timeout.
            elif kind == 'turn.failed':
                failure = str((event.get('error') or {}).get('message') or kind)
                break
            if kind == 'error':  # 可能是瞬时重连；只有轮次没完成时才作为失败原因
                last_error = str(event.get('message') or kind)
                reconnecting_since = reconnecting_since or time.monotonic()
            else:
                reconnecting_since = None
        if accepted and digest and not fork and current:
            self._record(current, digest)
        if status in {'stopped', 'timeout', 'stalled', 'reconnecting'}:
            self.kill(process.pid)
        terminal_cleanup = False
        try:
            exit_code = process.wait(timeout=5 if completed else 30)
        except subprocess.TimeoutExpired:
            self.kill(process.pid)
            exit_code = process.wait(timeout=10)
            terminal_cleanup = completed and not failure
        summary = {'events': counts}
        if terminal_cleanup:
            summary['terminal_process_cleanup'] = True
        if status == 'stalled':
            return TurnResult('retryable', last_text, f'stalled: no events for {limit:.0f}s', current, exit_code,
                              summary, accepted)
        if status == 'reconnecting':
            return TurnResult('retryable', last_text, f'reconnecting over {reconnect_limit:.0f}s: {last_error}'[:2000],
                              current, exit_code, summary, accepted)
        if status:
            return TurnResult(status, last_text, status, current, exit_code, summary, accepted)
        time.sleep(0.05)
        status, error = classify_cx(completed, failure or ('' if completed else last_error), 0 if terminal_cleanup else exit_code,
                                    ''.join(stderr))
        if status == 'ok' and not last_text.strip():
            # 实测偶发：turn.completed 但没有任何 agent_message。按可续流处理，绝不发空回复
            status, error = 'retryable', 'empty reply: turn completed without agent_message'
        return TurnResult(status, last_text, error, current, exit_code, summary, accepted)
