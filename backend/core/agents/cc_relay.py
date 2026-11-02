"""cc 续流：无界面 ``claude -p`` 一轮因 API 报错中断时，由工程层自动续上。

规则见 docs/领域/集成/微信直连机器人.md「cc 续流」：可续流错误等待后在同一会话发「继续」；
连续 3 次续流失败则写交接文件、新建会话接替，最多 3 代。与业务无关，调用方通过回调得知续流/接替。
"""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
import json
import mimetypes
import os
from pathlib import Path
import queue
import re
import subprocess
import threading
import time
import uuid

CONTINUE_TEXT = '继续'
IDLE_TIMEOUT_SECONDS = 900  # 连续无事件多久判为卡死
TOOL_IDLE_TIMEOUT_SECONDS = 2700  # 有工具（含 Agent 子任务）在执行、尚无 tool_result 时放宽
READ_ONLY_TOOLS = ['Read', 'Grep', 'Glob', 'WebSearch', 'WebFetch']
DENIED_TOOLS = ['CronCreate', 'CronDelete', 'ScheduleWakeup']
HANDOFF_PROMPT = ('接替会话 {old}：它连续 3 次因 API 报错中断。先读交接文件 {path} 了解任务背景和进度'
                  '（需要细节再查原始记录），然后接着做完未完成的工作，不用向我确认背景。')
# 先排除不可续流的：认证、计费/额度、输出超长、权限、主动打断。
FATAL_PATTERN = re.compile(r'401|403|authenticat|invalid api key|oauth|log ?in|credit|billing|usage limit|quota|'
                           r'rate limit reached for|max_output_tokens|output token maximum|permission|denied|'
                           r'interrupt|aborted by user|cancel', re.I)
RETRYABLE_PATTERN = re.compile(r'\b(499|5\d\d)\b|overloaded|econnreset|econnrefused|enotfound|etimedout|timeout|'
                               r'timed out|socket|network|fetch failed|connection|api error|unable to connect', re.I)


def project_dir_name(cwd: str | Path) -> str:
    """cc 把 cwd 的每个非字母数字字符换成 '-' 作为 ~/.claude/projects 下的目录名。"""
    return re.sub(r'[^A-Za-z0-9]', '-', str(Path(cwd).resolve()))


def transcript_path(cwd: str | Path, session_id: str, *, projects_root: Path | None = None) -> Path:
    root = projects_root or Path.home() / '.claude' / 'projects'
    path = root / project_dir_name(cwd) / f'{session_id}.jsonl'
    if not path.exists():  # 超长路径等编码差异：按会话 id 兜底查找
        found = next(iter(root.glob(f'*/{session_id}.jsonl')), None) if root.exists() else None
        return found or path
    return path


@dataclass
class TurnResult:
    status: str  # ok | retryable | fatal | stopped | timeout
    text: str = ''
    error: str = ''
    session_id: str = ''
    exit_code: int | None = None
    summary: dict = field(default_factory=dict)
    accepted: bool = False  # cc 已回放本轮 user message：输入已进入会话

    @property
    def ok(self) -> bool:
        return self.status == 'ok'


def classify(result_event: dict | None, exit_code: int | None, stderr: str) -> tuple[str, str]:
    if result_event and not result_event.get('is_error') and result_event.get('subtype') == 'success' \
            and exit_code in (0, None):
        return 'ok', ''
    parts = [str((result_event or {}).get(k) or '') for k in ('subtype', 'result', 'error')]
    parts += [json.dumps((result_event or {}).get('errors') or '', ensure_ascii=False), stderr[-2000:]]
    text = ' '.join(p for p in parts if p).strip() or f'exit {exit_code}'
    if FATAL_PATTERN.search(text):
        return 'fatal', text[:2000]
    if RETRYABLE_PATTERN.search(text):
        return 'retryable', text[:2000]
    return 'fatal', text[:2000]


def user_message(text: str, images=()) -> str:
    content = [{'type': 'text', 'text': text}]
    for image in images:
        path = Path(image)
        media = mimetypes.guess_type(path.name)[0] or 'image/png'
        content.append({'type': 'image', 'source': {'type': 'base64', 'media_type': media,
                                                     'data': base64.b64encode(path.read_bytes()).decode('ascii')}})
    return json.dumps({'type': 'user', 'message': {'role': 'user', 'content': content}}, ensure_ascii=False) + '\n'


def _assistant_text(event: dict) -> str:
    content = (event.get('message') or {}).get('content')
    if isinstance(content, str):
        return content
    return ''.join(b.get('text', '') for b in content or [] if isinstance(b, dict) and b.get('type') == 'text')


def _track_tools(event: dict, running: set) -> None:
    content = (event.get('message') or {}).get('content')
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        if block.get('type') == 'tool_use' and block.get('id'):
            running.add(block['id'])
        elif block.get('type') == 'tool_result':
            running.discard(block.get('tool_use_id'))


def default_spawn(args: list[str], *, cwd: str, env: dict):
    """经 agents 公共入口启动 cc（Windows npm shim 用参数数组，不经 shell）；env 只含覆盖项。"""
    from backend.core.agents.cli import bootstrap, cli_command
    from backend.core.agents.policy import load_config
    from backend.core.services.launcher import popen_service
    config = load_config()
    bootstrap(config)  # 先加载公共环境，再叠加本轮覆盖项
    command, env = cli_command(config['resources']['cc']['driver'], args, {**os.environ, **env})
    return popen_service(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding='utf-8', errors='replace', bufsize=1, cwd=cwd, env=env, close_fds=True)


def default_kill(pid: int) -> None:
    import psutil
    try:
        root = psutil.Process(pid)
        processes = [*root.children(recursive=True), root]
    except psutil.NoSuchProcess:
        return
    for process in processes:
        try:
            process.kill()
        except psutil.NoSuchProcess:
            pass



SUPPLEMENT_POLL_SECONDS = 2.0
SUPPLEMENT_ADMIT_SECONDS = 20.0

class CcRunner:
    """跑一轮 stream-json cc：写入一条 user message 后关闭 stdin，读到 result 事件或进程结束为止。"""

    agent = 'cc'
    ephemeral_fork = False  # cc 的 --fork-session 产生独立的新会话，续流可在分叉上继续

    def transcript_path(self, cwd, session_id: str, *, projects_root: Path | None = None) -> Path:
        return transcript_path(cwd, session_id, projects_root=projects_root)

    def transcript_segments(self, path: Path) -> list[tuple[str, str]]:
        return cc_segments(path)

    def __init__(self, *, spawn=default_spawn, kill=default_kill, max_retries: int | None = 2,
                 extra_env: dict | None = None, extra_args=()):
        self.spawn, self.kill = spawn, kill
        self.extra_args = list(extra_args)  # 例如 --settings <file>；用户 settings.json 的 env 优先于进程环境
        self.max_retries = max_retries
        self.extra_env = dict(extra_env or {})

    def args(self, *, session_id: str, resume: bool, fork: bool, allowed_tools, disallowed_tools,
             system_prompt_file: str | None, model: str | None) -> list[str]:
        args = ['-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose',
                '--replay-user-messages']
        args += ['--resume', session_id] if resume or fork else ['--session-id', session_id]
        if fork:
            args.append('--fork-session')
        if model:
            args += ['--model', model]
        if system_prompt_file:
            args += ['--append-system-prompt-file', str(system_prompt_file)]
        args += self.extra_args
        # 可变参数放最后（与 wechat_claude 一致）
        args += ['--disallowedTools', *DENIED_TOOLS, *(disallowed_tools or [])]
        if allowed_tools:  # CLI 不接受空的 --allowedTools
            args += ['--allowedTools', *allowed_tools]
        return args

    def env(self) -> dict:
        env = dict(self.extra_env)
        if self.max_retries is not None:
            env['CLAUDE_CODE_MAX_RETRIES'] = str(self.max_retries)
        return env

    def run_turn(self, *, cwd: str | Path, session_id: str, text: str, images=(), resume: bool = True,
                 fork: bool = False, allowed_tools=None, disallowed_tools=None, timeout: float | None = None,
                 idle_timeout: float | None = IDLE_TIMEOUT_SECONDS,
                 tool_idle_timeout: float | None = TOOL_IDLE_TIMEOUT_SECONDS,
                 stop_event: threading.Event | None = None,
                 system_prompt_file: str | None = None, model: str | None = None, on_accepted=None,
                 on_event=None, supplements=None) -> TurnResult:
        """on_accepted() 在 cc 回放本轮 user message 时立即调用一次（调用方据此推进提交游标）。

        没有整轮超时：事件流持续有新事件就一直跑；连续 idle_timeout 秒无事件判为卡死，杀进程并按
        可续流错误返回。timeout 是可选的硬上限（如 /btw），到点返回 timeout、不续流。
        on_event(event) 对每个事件调用，供调用方展示进度。
        supplements（可选）提供 take() -> str | None、admitted(text)、release()：本轮输入被接收后，
        stdin 保持打开，约每 SUPPLEMENT_POLL_SECONDS 秒取一条补充写入；cc 回显该 user message 才算
        插话成功并调用 admitted(text)；未回显的在本轮结束时 release()，由调用方退回下一轮。
        """
        stop_event = stop_event or threading.Event()
        args = self.args(session_id=session_id, resume=resume, fork=fork, allowed_tools=allowed_tools,
                         disallowed_tools=disallowed_tools, system_prompt_file=system_prompt_file, model=model)
        process = self.spawn(args, cwd=str(cwd), env=self.env())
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
        steers: set = set()  # 已写入、尚未回显的补充
        try:
            process.stdin.write(user_message(text, images))
            if supplements is None:
                process.stdin.close()
            else:
                process.stdin.flush()
        except OSError:
            pass  # 进程已退出：由下面的事件/退出码分类
        started = last_event = time.monotonic()
        next_supplement_at = started + SUPPLEMENT_POLL_SECONDS
        result_seen_at = None

        def offer():
            if supplements is None or steers or not accepted or process.stdin.closed:
                return
            extra = supplements.take()
            if not extra:
                return
            steers.add(extra)
            try:
                process.stdin.write(user_message(extra))
                process.stdin.flush()
            except (OSError, ValueError):
                steers.discard(extra)  # 写入失败：本轮不含它，release 后退回下一轮

        running_tools: set = set()  # 已发出 tool_use、尚未收到 tool_result 的 id
        last_text, result_event, current, counts = '', None, session_id, {}
        status, accepted = None, False
        while True:
            if stop_event.is_set():
                status = 'stopped'
                break
            now = time.monotonic()
            if timeout is not None and now - started > timeout:
                status = 'timeout'
                break
            limit = (tool_idle_timeout if running_tools and tool_idle_timeout is not None else idle_timeout)
            if limit is not None and now - last_event > limit:
                status = 'stalled'
                break
            if result_seen_at and now - result_seen_at > SUPPLEMENT_ADMIT_SECONDS:
                break  # 补充始终未被接收：按已有结果结束，补充退回下一轮
            if supplements is not None and not result_seen_at and now >= next_supplement_at:
                next_supplement_at = now + SUPPLEMENT_POLL_SECONDS
                offer()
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
            current = event.get('session_id') or current
            _track_tools(event, running_tools)
            if kind == 'user' and event.get('isReplay') and not accepted:
                accepted = True
                if on_accepted:
                    on_accepted()
            elif kind == 'user' and event.get('isReplay') and steers:
                echoed = _assistant_text(event)
                if echoed in steers:
                    steers.discard(echoed)
                    result_seen_at = None  # 补充作为后续一轮运行，等它的 result
                    supplements.admitted(echoed)
            if kind == 'assistant' and _assistant_text(event).strip():
                last_text = _assistant_text(event)
            if kind == 'result':
                result_event = event
                if supplements is not None and not steers and accepted:
                    offer()  # 纯文本轮没有工具边界：收尾前再给一次插话机会
                if steers:
                    result_seen_at = result_seen_at or time.monotonic()
                    continue
                break
        if supplements is not None:
            try:
                process.stdin.close()
            except OSError:
                pass
            supplements.release()
        if status in {'stopped', 'timeout', 'stalled'}:
            self.kill(process.pid)
        try:
            exit_code = process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.kill(process.pid)
            exit_code = process.wait(timeout=10)
        summary = {'events': counts, 'result': {k: (result_event or {}).get(k) for k in
                                                ('subtype', 'is_error', 'num_turns', 'duration_ms', 'stop_reason')}}
        if status == 'stalled':
            return TurnResult('retryable', last_text, f'stalled: no events for {limit:.0f}s', current,
                              exit_code, summary, accepted)
        if status:
            return TurnResult(status, last_text, status, current, exit_code, summary, accepted)
        time.sleep(0.05)  # 让 stderr 读完
        status, error = classify(result_event, exit_code, ''.join(stderr))
        text = (result_event or {}).get('result') if status == 'ok' and not last_text else last_text
        return TurnResult(status, text or '', error, current, exit_code, summary, accepted)


@dataclass
class RelayResult:
    status: str  # ok | fatal | stopped | timeout | exhausted
    text: str = ''
    error: str = ''
    session_id: str = ''
    relays: int = 0
    generation: int = 0
    attempts: list = field(default_factory=list)
    accepted: bool = False  # 原始输入（或接替提示）是否已进入某个会话

    @property
    def ok(self) -> bool:
        return self.status == 'ok'


def cc_segments(transcript: Path) -> list[tuple[str, str]]:
    """cc transcript 中的 (user|assistant, 文本)；跳过工具调用/结果、API 报错、meta 和续流输入。"""
    segments = []
    for line in transcript.read_text(encoding='utf-8', errors='replace').splitlines() if transcript.exists() else []:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get('type') not in {'user', 'assistant'} or entry.get('isApiErrorMessage') or entry.get('isMeta'):
            continue
        text = _assistant_text(entry).strip()
        if text and text != CONTINUE_TEXT:
            segments.append((entry['type'], text))
    return segments


def write_handoff(transcript: Path, handoff: Path, *, cwd: str | Path, keep: int = 60, limit: int = 4000,
                  segments: list[tuple[str, str]] | None = None, agent: str = 'cc') -> Path:
    """首条提问 + 最近 keep 段 user/assistant 文本（每段最多 limit 字）。segments 由 provider 从原始记录解析。"""
    segments = [(role, text[:limit]) for role, text in (cc_segments(transcript) if segments is None else segments)]
    first = next((s for s in segments if s[0] == 'user'), None)
    recent = segments[-keep:]
    lines = [f'# {agent} 会话交接', '', f'- 原始记录：{transcript}', f'- 工作目录：{Path(cwd).resolve()}', '']
    if first and first not in recent:
        lines += ['## 首条提问', '', first[1], '']
    lines += [f'## 最近 {len(recent)} 段对话', '']
    for role, text in recent:
        lines += [f"### {'用户' if role == 'user' else '助手'}", '', text, '']
    handoff.parent.mkdir(parents=True, exist_ok=True)
    handoff.write_text('\n'.join(lines), encoding='utf-8')
    return handoff


class CcRelay:
    def __init__(self, runner: CcRunner | None = None, *, root: Path, retry_delay: float = 60, max_relays: int = 3,
                 max_generations: int = 3, projects_root: Path | None = None):
        self.runner = runner or CcRunner()
        self.root = Path(root)  # <data_dir>/cc-relay
        self.retry_delay, self.max_relays, self.max_generations = retry_delay, max_relays, max_generations
        self.projects_root = projects_root

    def session_exists(self, cwd, session_id: str) -> bool:
        return bool(session_id) and self.runner.transcript_path(cwd, session_id, projects_root=self.projects_root).exists()

    def log(self, **record):
        path = self.root / 'relay.log'
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps({'at': time.time(), **record}, ensure_ascii=False) + '\n')

    def run(self, *, cwd: str | Path, session_id: str, text: str, images=(), resume: bool = True, fork: bool = False,
            handoff: bool = True, stop_event: threading.Event | None = None, on_relay=None, on_handoff=None,
            on_accepted=None, **turn_options) -> RelayResult:
        """on_relay(relays, generation, error)；on_handoff(old_id, new_id, handoff_path, generation)；
        on_accepted() 在原始输入首次被 cc 接收时调用一次。

        已接收的输入只续发「继续」，绝不重发；未接收的原样重发。超时（整轮）不续流。
        """
        stop_event = stop_event or threading.Event()
        state = {'accepted': False}

        def accepted():
            if not state['accepted']:
                state['accepted'] = True
                if on_accepted:
                    on_accepted()
        current, relays, generation, attempts = session_id, 0, 0, []
        prompt, prompt_images, prompt_resume, prompt_fork = text, list(images), resume, fork
        while True:
            result = self.runner.run_turn(cwd=cwd, session_id=current, text=prompt, images=prompt_images,
                                          resume=prompt_resume, fork=prompt_fork, stop_event=stop_event,
                                          on_accepted=accepted, **turn_options)
            attempts.append({'session_id': result.session_id or current, 'status': result.status,
                             'error': result.error[:300], 'relays': relays, 'generation': generation})
            self.log(event='turn', session_id=result.session_id or current, status=result.status,
                     error=result.error[:500], relays=relays, generation=generation)
            if result.ok or result.status != 'retryable':
                return RelayResult(result.status, result.text, result.error, result.session_id or current,
                                   relays, generation, attempts, state['accepted'])
            started = result.session_id or current
            if relays < self.max_relays:
                relays += 1
                self.log(event='relay', session_id=started, relays=relays, generation=generation)
                if on_relay:
                    on_relay(relays, generation, result.error)
                if stop_event.wait(self.retry_delay):
                    return RelayResult('stopped', '', 'stopped', started, relays, generation, attempts,
                                       state['accepted'])
                if result.accepted and not (prompt_fork and getattr(self.runner, 'ephemeral_fork', False)):
                    current, prompt, prompt_images, prompt_resume, prompt_fork = started, CONTINUE_TEXT, [], True, False
                # 未被接收（或临时分叉已丢弃）：原样重发同一输入，绝不把「继续」写进主会话
                continue
            # 原始输入从未进入会话时不接替：交接文件里没有它，调用方保留消息下次再提交
            if not handoff or generation >= self.max_generations or not state['accepted']:
                self.log(event='exhausted', session_id=started, relays=relays, generation=generation)
                return RelayResult('exhausted', '', result.error, started, relays, generation, attempts,
                                   state['accepted'])
            generation += 1
            old = started
            transcript = self.runner.transcript_path(cwd, old, projects_root=self.projects_root)
            path = write_handoff(transcript, self.root / 'handoff' / f'{old}.md', cwd=cwd,
                                 segments=self.runner.transcript_segments(transcript),
                                 agent=getattr(self.runner, 'agent', 'cc'))
            current = str(uuid.uuid4())
            self.log(event='handoff', old=old, new=current, path=str(path), generation=generation)
            if on_handoff:
                on_handoff(old, current, path, generation)
            relays = 0
            prompt, prompt_images, prompt_resume, prompt_fork = (HANDOFF_PROMPT.format(old=old, path=path), [],
                                                                 False, False)
