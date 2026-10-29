import io
import json
import threading
import time

from backend.core.agents import cc_relay
from backend.core.agents.cc_relay import CcRelay, CcRunner, classify, project_dir_name, transcript_path, write_handoff

OK = {'type': 'result', 'subtype': 'success', 'is_error': False, 'result': 'OK'}
REPLAY = {'type': 'user', 'isReplay': True, 'message': {'content': [{'type': 'text', 'text': 'x'}]}}
API_502 = {'type': 'result', 'subtype': 'success', 'is_error': True, 'result': 'API Error: 502 status code (no body)'}


class FakeProcess:
    def __init__(self, events, *, exit_code=0, stderr='', hang=False):
        self.pid = 4242
        self.stdin = io.StringIO()
        self.stdin.close = lambda: None
        body = ''.join(json.dumps(e) + '\n' for e in events)
        self.hang = threading.Event() if hang else None
        self.stdout = _Hanging(self.hang) if hang else io.StringIO(body)
        self.stderr = io.StringIO(stderr)
        self.exit_code = exit_code

    def wait(self, timeout=None):
        return self.exit_code


class _Hanging:
    def __init__(self, release):
        self.release = release

    def __iter__(self):
        self.release.wait(5)
        return iter(())


class Script:
    """按顺序返回的假进程；记录每次启动的参数和环境覆盖项。"""

    def __init__(self, *processes):
        self.processes, self.calls, self.done = list(processes), [], []

    def __call__(self, args, *, cwd, env):
        self.calls.append({'args': args, 'cwd': cwd, 'env': env})
        self.done.append(self.processes.pop(0))
        return self.done[-1]


def assistant(text, session='s1'):
    return {'type': 'assistant', 'session_id': session, 'message': {'content': [{'type': 'text', 'text': text}]}}


def test_classify_retryable_and_fatal():
    assert classify(OK, 0, '') == ('ok', '')
    assert classify(API_502, 0, '')[0] == 'retryable'
    assert classify({'subtype': 'error_during_execution', 'is_error': True}, 1, 'read ECONNRESET')[0] == 'retryable'
    assert classify({'is_error': True, 'result': 'Overloaded'}, 1, '')[0] == 'retryable'
    for text in ['Invalid API key · Please run /login', 'Credit balance is too low', 'usage limit reached',
                 'max_output_tokens exceeded', 'Permission denied', 'Request interrupted by user']:
        assert classify({'is_error': True, 'result': text}, 1, '')[0] == 'fatal', text
    assert classify(None, 1, 'socket hang up')[0] == 'retryable'
    assert classify(None, 1, 'weird')[0] == 'fatal'


def test_runner_args_env_and_last_assistant_text(tmp_path):
    spawn = Script(FakeProcess([{'type': 'system', 'session_id': 's1'}, assistant('first'), assistant('last'), OK]))
    runner = CcRunner(spawn=spawn, kill=lambda pid: None, max_retries=2)
    result = runner.run_turn(cwd=tmp_path, session_id='s1', text='hi', resume=False, allowed_tools=['Read'])
    assert result.ok and result.text == 'last' and result.session_id == 's1'
    call = spawn.calls[0]
    assert call['env'] == {'CLAUDE_CODE_MAX_RETRIES': '2'}
    assert call['args'][call['args'].index('--session-id') + 1] == 's1'
    assert call['args'][-2:] == ['--allowedTools', 'Read'] and 'CronCreate' in call['args']
    fork = CcRunner(spawn=Script(FakeProcess([assistant('x', 'f1'), OK])), kill=lambda pid: None)
    forked = fork.run_turn(cwd=tmp_path, session_id='s1', text='btw', fork=True)
    args = fork.spawn.calls[0]['args']
    assert '--fork-session' in args and args[args.index('--resume') + 1] == 's1' and forked.session_id == 'f1'


def test_runner_image_block_and_stop(tmp_path):
    image = tmp_path / 'a.png'
    image.write_bytes(b'\x89PNG')
    process = FakeProcess([OK])
    CcRunner(spawn=Script(process), kill=lambda pid: None).run_turn(cwd=tmp_path, session_id='s', text='t',
                                                                   images=[image])
    content = json.loads(process.stdin.getvalue())['message']['content']
    assert [b['type'] for b in content] == ['text', 'image'] and content[1]['source']['media_type'] == 'image/png'
    killed, stop = [], threading.Event()
    stop.set()
    hanging = FakeProcess([], hang=True)
    result = CcRunner(spawn=Script(hanging), kill=lambda pid: (killed.append(pid), hanging.hang.set())).run_turn(
        cwd=tmp_path, session_id='s', text='t', stop_event=stop)
    assert result.status == 'stopped' and killed == [4242]


def test_relay_continues_then_succeeds_and_resets(tmp_path):
    projects = tmp_path / 'projects'
    (projects / project_dir_name(tmp_path)).mkdir(parents=True)
    (projects / project_dir_name(tmp_path) / 's1.jsonl').write_text('', encoding='utf-8')
    spawn = Script(FakeProcess([REPLAY, API_502]), FakeProcess([REPLAY, assistant('done'), OK]))
    relays, accepted = [], []
    relay = CcRelay(CcRunner(spawn=spawn, kill=lambda pid: None), root=tmp_path / 'relay', retry_delay=0,
                    projects_root=projects)
    result = relay.run(cwd=tmp_path, session_id='s1', text='work', on_relay=lambda *a: relays.append(a[:2]),
                       on_accepted=lambda: accepted.append(1))
    assert result.ok and result.text == 'done' and result.relays == 1 and relays == [(1, 0)]
    assert accepted == [1] and result.accepted
    assert '--replay-user-messages' in spawn.calls[0]['args']
    sent = [json.loads(p.stdin.getvalue())['message']['content'][0]['text'] for p in spawn.done]
    assert sent == ['work', '继续']  # 已接收的输入只续发「继续」
    assert spawn.calls[1]['args'][spawn.calls[1]['args'].index('--resume') + 1] == 's1'
    assert '"event": "relay"' in (tmp_path / 'relay' / 'relay.log').read_text(encoding='utf-8')


def test_relay_resends_original_when_never_accepted(tmp_path):
    spawn = Script(FakeProcess([API_502]), FakeProcess([REPLAY, OK]))
    relay = CcRelay(CcRunner(spawn=spawn, kill=lambda pid: None), root=tmp_path, retry_delay=0,
                    projects_root=tmp_path / 'none')
    assert relay.run(cwd=tmp_path, session_id='s1', text='work', resume=False).ok
    assert all('--session-id' in c['args'] for c in spawn.calls)
    assert [json.loads(p.stdin.getvalue())['message']['content'][0]['text'] for p in spawn.done] == ['work', 'work']


def test_relay_never_hands_off_unaccepted_input(tmp_path):
    handoffs, accepted = [], []
    relay = CcRelay(CcRunner(spawn=Script(*[FakeProcess([API_502]) for _ in range(4)]), kill=lambda pid: None),
                    root=tmp_path, retry_delay=0)
    result = relay.run(cwd=tmp_path, session_id='s1', text='work', on_handoff=lambda *a: handoffs.append(a),
                       on_accepted=lambda: accepted.append(1))
    assert result.status == 'exhausted' and not result.accepted and handoffs == [] and accepted == []


def test_relay_hands_off_after_three_failures_and_caps_generations(tmp_path):
    projects = tmp_path / 'projects'
    folder = projects / project_dir_name(tmp_path)
    folder.mkdir(parents=True)
    lines = [{'type': 'user', 'message': {'content': [{'type': 'text', 'text': '首个任务'}]}},
             {'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': 'Bash'}]}},
             {'type': 'assistant', 'isApiErrorMessage': True, 'message': {'content': [{'type': 'text', 'text': 'API Error'}]}},
             {'type': 'user', 'message': {'content': [{'type': 'text', 'text': '继续'}]}},
             {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': '做到第二步'}]}}]
    (folder / 's1.jsonl').write_text('\n'.join(json.dumps(x, ensure_ascii=False) for x in lines), encoding='utf-8')
    handoffs, relays = [], []
    spawn = Script(*[FakeProcess([REPLAY, API_502]) for _ in range(8)])
    relay = CcRelay(CcRunner(spawn=spawn, kill=lambda pid: None), root=tmp_path / 'relay', retry_delay=0,
                    max_generations=1, projects_root=projects)
    result = relay.run(cwd=tmp_path, session_id='s1', text='work', on_relay=lambda *a: relays.append(a[:2]),
                       on_handoff=lambda *a: handoffs.append(a))
    assert result.status == 'exhausted' and result.generation == 1 and len(spawn.calls) == 8
    assert relays == [(1, 0), (2, 0), (3, 0), (1, 1), (2, 1), (3, 1)]
    old, new, path, generation = handoffs[0]
    assert old == 's1' and new != 's1' and generation == 1
    text = path.read_text(encoding='utf-8')
    assert '首个任务' in text and '做到第二步' in text and 'API Error' not in text and '### 用户\n\n继续' not in text
    first_new = spawn.calls[4]['args']
    assert first_new[first_new.index('--session-id') + 1] == new


def test_handoff_prompt_is_sent_to_new_session(tmp_path):
    processes = [FakeProcess([REPLAY, API_502]) for _ in range(4)] + [FakeProcess([OK])]
    relay = CcRelay(CcRunner(spawn=Script(*processes), kill=lambda pid: None), root=tmp_path, retry_delay=0,
                    projects_root=tmp_path / 'none')
    result = relay.run(cwd=tmp_path, session_id='s1', text='work', resume=False)
    assert result.ok and result.generation == 1
    sent = json.loads(processes[4].stdin.getvalue())['message']['content'][0]['text']
    assert sent.startswith('接替会话 s1：它连续 3 次因 API 报错中断。') and 'handoff' in sent


def test_btw_mode_never_hands_off_and_stop_interrupts_wait(tmp_path):
    relay = CcRelay(CcRunner(spawn=Script(*[FakeProcess([API_502]) for _ in range(4)]), kill=lambda pid: None),
                    root=tmp_path, retry_delay=0)
    assert relay.run(cwd=tmp_path, session_id='s1', text='q', fork=True, handoff=False).status == 'exhausted'
    stop = threading.Event()
    slow = CcRelay(CcRunner(spawn=Script(FakeProcess([API_502])), kill=lambda pid: None), root=tmp_path,
                   retry_delay=3600)
    result = slow.run(cwd=tmp_path, session_id='s1', text='q', stop_event=stop, on_relay=lambda *a: stop.set())
    assert result.status == 'stopped'


def test_transcript_path_encoding(tmp_path):
    assert project_dir_name(r'C:\Users\kzche\AppData\Local\Temp\codeyun\cc_relay probe.v1') == \
        'C--Users-kzche-AppData-Local-Temp-codeyun-cc-relay-probe-v1'
    assert transcript_path(tmp_path, 'abc', projects_root=tmp_path).name == 'abc.jsonl'
    assert write_handoff(tmp_path / 'missing.jsonl', tmp_path / 'h.md', cwd=tmp_path).exists()
    assert cc_relay.DENIED_TOOLS == ['CronCreate', 'CronDelete', 'ScheduleWakeup']


def test_stalled_stream_is_killed_and_relayed_with_continue(tmp_path):
    killed = []
    hanging = FakeProcess([], hang=True)
    runner = CcRunner(spawn=Script(hanging), kill=lambda pid: (killed.append(pid), hanging.hang.set()))
    result = runner.run_turn(cwd=tmp_path, session_id='s', text='t', idle_timeout=0.2)
    assert result.status == 'retryable' and result.error.startswith('stalled') and killed == [4242]

    class Stalling(CcRunner):
        def __init__(self):
            super().__init__(spawn=None, kill=lambda pid: None)
            self.calls = []

        def run_turn(self, **kwargs):
            self.calls.append(kwargs)
            kwargs['on_accepted']()
            if len(self.calls) == 1:
                return cc_relay.TurnResult('retryable', error='stalled: no events for 900s', accepted=True)
            return cc_relay.TurnResult('ok', text='done', accepted=True)
    stalling, relays = Stalling(), []
    out = CcRelay(stalling, root=tmp_path, retry_delay=0).run(cwd=tmp_path, session_id='s', text='work',
                                                              on_relay=lambda *a: relays.append(a[0]))
    assert out.ok and out.relays == 1 and relays == [1] and stalling.calls[1]['text'] == '继续'
    assert 'timeout' not in stalling.calls[0]


def test_on_event_sees_every_event(tmp_path):
    seen = []
    CcRunner(spawn=Script(FakeProcess([REPLAY, assistant('a'), OK])), kill=lambda pid: None).run_turn(
        cwd=tmp_path, session_id='s', text='t', on_event=lambda e: seen.append(e['type']))
    assert seen == ['user', 'assistant', 'result']


class _EmitThenHang:
    """先输出若干事件，然后不再输出，直到被杀。"""

    def __init__(self, events, release):
        self.events, self.release = events, release

    def __iter__(self):
        for event in self.events:
            yield json.dumps(event) + '\n'
        self.release.wait(5)


def _stall_seconds(tmp_path, events):
    process = FakeProcess([])
    process.hang = threading.Event()
    process.stdout = _EmitThenHang(events, process.hang)
    runner = CcRunner(spawn=Script(process), kill=lambda pid: process.hang.set())
    started = time.monotonic()
    result = runner.run_turn(cwd=tmp_path, session_id='s', text='t', idle_timeout=0.2, tool_idle_timeout=1.0)
    assert result.status == 'retryable' and result.error.startswith('stalled')
    return time.monotonic() - started


def test_running_tool_relaxes_stall_threshold(tmp_path):
    tool_use = {'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'id': 't1', 'name': 'Agent'}]}}
    tool_result = {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'tool_use_id': 't1'}]}}
    assert _stall_seconds(tmp_path, [tool_use]) >= 0.9  # 工具执行中：用放宽的阈值
    assert _stall_seconds(tmp_path, [tool_use, tool_result]) < 0.8  # 工具已返回：回到普通阈值
    assert cc_relay.TOOL_IDLE_TIMEOUT_SECONDS == 2700 and cc_relay.IDLE_TIMEOUT_SECONDS == 900
