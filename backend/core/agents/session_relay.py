"""Fixed-session retry orchestration shared by current chat transports.

The runner owns transport and thread creation. Retries preserve its assigned ID;
exhaustion returns a failure and never creates another conversation.
"""
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import threading
import time

CONTINUE_TEXT = '继续'
IDLE_TIMEOUT_SECONDS = 900  # 连续无事件多久判为卡死
TOOL_IDLE_TIMEOUT_SECONDS = 2700  # 有工具（含 Agent 子任务）在执行、尚无 tool_result 时放宽
READ_ONLY_TOOLS = ['Read', 'Grep', 'Glob', 'WebSearch', 'WebFetch']
DENIED_TOOLS = ['CronCreate', 'CronDelete', 'ScheduleWakeup']
FATAL_PATTERN = re.compile(r'401|403|authenticat|invalid api key|oauth|log ?in|credit|billing|usage limit|quota|'
                           r'rate limit reached for|max_output_tokens|output token maximum|permission|denied|'
                           r'interrupt|aborted by user|cancel', re.I)
RETRYABLE_PATTERN = re.compile(r'\b(499|5\d\d)\b|overloaded|econnreset|econnrefused|enotfound|etimedout|timeout|'
                               r'timed out|socket|network|fetch failed|connection|api error|unable to connect|'
                               r'http(?:/| )request failed|error sending request|send message error transport|'
                               r'workspace routing discovery failed|app-server exited|serverShuttingDown', re.I)


@dataclass
class TurnResult:
    status: str  # ok | retryable | fatal | stopped | timeout
    text: str = ''
    error: str = ''
    session_id: str = ''
    exit_code: int | None = None
    summary: dict = field(default_factory=dict)
    accepted: bool = False  # 运行时已接收本轮输入：输入已进入会话

    @property
    def ok(self) -> bool:
        return self.status == 'ok'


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



@dataclass
class RelayResult:
    status: str  # ok | fatal | stopped | timeout | exhausted
    text: str = ''
    error: str = ''
    session_id: str = ''
    relays: int = 0
    generation: int = 0
    attempts: list = field(default_factory=list)
    accepted: bool = False  # 原始输入是否已进入固定会话

    @property
    def ok(self) -> bool:
        return self.status == 'ok'


class SessionRelay:
    def __init__(self, runner, *, root: Path, retry_delay: float = 60, max_relays: int = 3,
                 projects_root: Path | None = None):
        self.runner = runner
        self.root = Path(root)
        self.retry_delay, self.max_relays = retry_delay, max_relays
        self.projects_root = projects_root

    def session_exists(self, cwd, session_id: str) -> bool:
        return bool(session_id) and self.runner.transcript_path(cwd, session_id, projects_root=self.projects_root).exists()

    def log(self, **record):
        path = self.root / 'relay.log'
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps({'at': time.time(), **record}, ensure_ascii=False) + '\n')

    def run(self, *, cwd: str | Path, session_id: str, text: str, images=(), resume: bool = True, fork: bool = False,
            stop_event: threading.Event | None = None, on_relay=None,
            on_accepted=None, continuation_text: str = CONTINUE_TEXT, **turn_options) -> RelayResult:
        """Accepted inputs continue; unaccepted inputs retry in the assigned thread."""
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
                    current, prompt, prompt_images, prompt_resume, prompt_fork = started, continuation_text, [], True, False
                elif getattr(self.runner, 'agent', None) == 'cx' and result.session_id and not prompt_fork:
                    # thread/start 成功但 turn/start 尚未确认：重试也必须沿用已分配的 thread。
                    current, prompt_resume = started, True
                # 未被接收（或临时分叉已丢弃）：原样重发同一输入，绝不把「继续」写进主会话
                continue
            self.log(event='exhausted', session_id=started, relays=relays)
            return RelayResult('exhausted', '', result.error, started, relays, 0, attempts, state['accepted'])
