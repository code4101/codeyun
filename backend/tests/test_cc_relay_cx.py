import io
import json
import threading
import time
import subprocess

from backend.core.agents.cc_relay import CcRelay
from backend.core.agents.cx_runner import BACKGROUND_UPDATE, CxRunner, rollout_path, rollout_segments

THREAD = '01a185aa-a9cd-7362-b2f0-d250229883bd'


def ev(kind, **extra):
    return {'type': kind, **extra}


STARTED = [ev('thread.started', thread_id=THREAD), ev('turn.started')]
DONE = [ev('item.completed', item={'id': 'item_0', 'type': 'agent_message', 'text': '先看看'}),
        ev('item.completed', item={'id': 'item_1', 'type': 'agent_message', 'text': 'OK'}),
        ev('turn.completed', usage={})]


class Stream:
    """按顺序输出事件（每条之间可停顿），然后可选地挂起直到被杀。"""

    def __init__(self, events, *, gap=0.0, hang=None):
        self.events, self.gap, self.hang = events, gap, hang

    def __iter__(self):
        for event in self.events:
            if self.gap:
                time.sleep(self.gap)
            yield json.dumps(event, ensure_ascii=False) + '\n'
        if self.hang is not None:
            self.hang.wait(5)


class Proc:
    def __init__(self, events, *, exit_code=0, stderr='', gap=0.0, hang=False):
        self.pid = 777
        self.stdin = io.StringIO()
        self.stdin.close = lambda: None
        self.hang = threading.Event() if hang else None
        self.stdout = Stream(events, gap=gap, hang=self.hang)
        self.stderr = io.StringIO(stderr)
        self.exit_code = exit_code

    def wait(self, timeout=None):
        return self.exit_code


def test_native_completion_wins_over_a_lingering_cli_process(tmp_path):
    class Lingering(Proc):
        killed = False
        def wait(self, timeout=None):
            if not self.killed:
                raise subprocess.TimeoutExpired('codex', timeout)
            return -9
    process = Lingering(STARTED + DONE, hang=True)
    def kill(pid):
        process.killed = True
        process.hang.set()
    runner = CxRunner(spawn=lambda *a, **kw: process, kill=kill)
    result = runner.run_turn(cwd=tmp_path, session_id=THREAD, text='hi', resume=False, allowed_tools=[])
    assert result.ok and result.text == 'OK' and process.killed
    assert result.summary['terminal_process_cleanup'] is True


class Script:
    def __init__(self, *procs):
        self.procs, self.calls, self.done = list(procs), [], []

    def __call__(self, args, *, cwd, env):
        self.calls.append(args)
        self.done.append(self.procs.pop(0))
        return self.done[-1]


def runner(tmp_path, *procs, **kw):
    spawn = Script(*procs)
    killed = []

    def kill(pid):
        killed.append(pid)
        for p in spawn.done:
            if p.hang is not None:
                p.hang.set()
    r = CxRunner(spawn=spawn, kill=kill, sessions_root=tmp_path / 'sessions',
                 instructions_state=tmp_path / 'cx-instructions.json', **kw)
    return r, spawn, killed


def write_rollout(tmp_path, session_id=THREAD, texts=(('user', '只回复 OK'), ('assistant', 'OK'))):
    folder = tmp_path / 'sessions' / '2026' / '10' / '29'
    folder.mkdir(parents=True, exist_ok=True)
    lines = [{'type': 'session_meta', 'payload': {'id': session_id, 'session_id': session_id}},
             {'type': 'response_item', 'payload': {'type': 'message', 'role': 'user',
                                                    'content': [{'type': 'input_text', 'text': '# AGENTS.md instructions\n...'}]}},
             {'type': 'response_item', 'payload': {'type': 'message', 'role': 'developer',
                                                    'content': [{'type': 'input_text', 'text': '背景'}]}}]
    for role, text in texts:
        kind = 'input_text' if role == 'user' else 'output_text'
        lines.append({'type': 'response_item', 'payload': {'type': 'message', 'role': role,
                                                            'content': [{'type': kind, 'text': text}]}})
    path = folder / f'rollout-2026-10-29T11-18-36-{session_id}.jsonl'
    path.write_text('\n'.join(json.dumps(x, ensure_ascii=False) for x in lines), encoding='utf-8')
    return path


def test_new_session_args_thread_id_and_last_agent_message(tmp_path):
    prompt = tmp_path / 'sys.md'
    prompt.write_text('这是微信群「测试群」，你在群里叫管家。', encoding='utf-8')
    image = tmp_path / 'a.png'
    image.write_bytes(b'png')
    r, spawn, _ = runner(tmp_path, Proc(STARTED + DONE))
    accepted = []
    result = r.run_turn(cwd=tmp_path, session_id='placeholder', text='只回复 OK', resume=False,
                        allowed_tools=['Read', 'Grep'], images=[image], system_prompt_file=str(prompt),
                        on_accepted=lambda: accepted.append(1))
    assert result.ok and result.text == 'OK' and result.session_id == THREAD and result.accepted and accepted == [1]
    args = spawn.calls[0]
    assert args[:2] == ['exec', '--json'] and args[-1] == '-' and 'resume' not in args
    assert 'sandbox_mode="read-only"' in args and 'approval_policy="never"' in args
    assert 'developer_instructions="这是微信群「测试群」，你在群里叫管家。"' in args
    assert args[args.index('-i') + 1] == str(image)
    assert spawn.done[0].stdin.getvalue() == '只回复 OK'


def test_resume_args_and_writer_sandbox(tmp_path):
    r, spawn, _ = runner(tmp_path, Proc(STARTED + DONE))
    assert r.run_turn(cwd=tmp_path, session_id=THREAD, text='继续', resume=True, allowed_tools=['Bash', 'Read']).ok
    args = spawn.calls[0]
    assert args[:3] == ['exec', 'resume', '--json'] and args[-2:] == [THREAD, '-']
    assert 'sandbox_mode="danger-full-access"' in args and '-s' not in args  # resume 不接受 -s


def test_error_classification(tmp_path):
    cases = [([*STARTED, ev('turn.failed', error={'message': 'stream error: 502 Bad Gateway'})], 1, 'retryable'),
             ([*STARTED, ev('turn.failed', error={'message': '401 Unauthorized: please log in'})], 1, 'fatal'),
             ([*STARTED, ev('error', message='Reconnecting... 1/5'), *DONE], 0, 'ok'),  # 瞬时重连后完成
             ([], 1, 'fatal')]
    for events, code, expected in cases:
        r, _, _ = runner(tmp_path, Proc(events, exit_code=code, stderr='boom'))
        assert r.run_turn(cwd=tmp_path, session_id=THREAD, text='t').status == expected, events
    r, _, _ = runner(tmp_path, Proc([ev('thread.started', thread_id=THREAD)], exit_code=1, stderr='connection reset'))
    result = r.run_turn(cwd=tmp_path, session_id='p', text='t', resume=False)
    assert result.status == 'retryable' and not result.accepted  # 没有 turn.started：输入未被接收


def test_endless_reconnect_becomes_retryable(tmp_path):
    reconnects = [ev('error', message='Reconnecting... waiting for network (Connection failed)')] * 20
    r, _, killed = runner(tmp_path, Proc(STARTED + reconnects, gap=0.05, hang=True))
    result = r.run_turn(cwd=tmp_path, session_id=THREAD, text='t', reconnect_limit=0.3)
    assert result.status == 'retryable' and result.error.startswith('reconnecting') and result.accepted
    assert killed == [777]


def test_running_tool_relaxes_stall_threshold(tmp_path):
    tool = ev('item.started', item={'id': 'item_3', 'type': 'command_execution', 'command': 'sleep 99'})
    r, _, _ = runner(tmp_path, Proc(STARTED + [tool], hang=True))
    begun = time.monotonic()
    result = r.run_turn(cwd=tmp_path, session_id=THREAD, text='t', idle_timeout=0.2, tool_idle_timeout=0.8)
    assert result.status == 'retryable' and result.error.startswith('stalled') and time.monotonic() - begun >= 0.7


def test_fork_runs_on_a_copy_and_leaves_main_rollout_untouched(tmp_path):
    main = write_rollout(tmp_path)
    before = main.read_bytes()
    r, spawn, _ = runner(tmp_path, Proc(STARTED + DONE))
    result = r.run_turn(cwd=tmp_path, session_id=THREAD, text='我们聊过几个问题', fork=True)
    args = spawn.calls[0]
    fork_id = args[-2]
    assert result.ok and fork_id != THREAD and args[:2] == ['exec', 'resume']
    assert main.read_bytes() == before
    assert sorted(p.name for p in main.parent.iterdir()) == [main.name]  # 副本用完即删


def test_background_update_prefixed_only_when_instructions_change(tmp_path):
    prompt = tmp_path / 'sys.md'
    prompt.write_text('你叫管家。', encoding='utf-8')
    r, spawn, _ = runner(tmp_path, Proc(STARTED + DONE), Proc(STARTED + DONE), Proc(STARTED + DONE))
    r.run_turn(cwd=tmp_path, session_id='p', text='一', resume=False, system_prompt_file=str(prompt))
    r.run_turn(cwd=tmp_path, session_id=THREAD, text='二', system_prompt_file=str(prompt))
    prompt.write_text('你叫小管。\n本群职责：考勤', encoding='utf-8')
    r.run_turn(cwd=tmp_path, session_id=THREAD, text='三', system_prompt_file=str(prompt))
    sent = [p.stdin.getvalue() for p in spawn.done]
    assert sent[:2] == ['一', '二']
    assert sent[2] == BACKGROUND_UPDATE.format(instructions='你叫小管。\n本群职责：考勤') + '三'


def test_rollout_segments_skip_injected_and_continue(tmp_path):
    path = write_rollout(tmp_path, texts=[('user', '只回复 OK'), ('assistant', 'OK'), ('user', '继续'),
                                          ('assistant', '做完了')])
    assert rollout_segments(path) == [('user', '只回复 OK'), ('assistant', 'OK'), ('assistant', '做完了')]
    assert rollout_path(THREAD, sessions_root=tmp_path / 'sessions') == path


def test_relay_with_cx_continues_on_thread_and_hands_off_from_rollout(tmp_path):
    write_rollout(tmp_path)
    failed = [*STARTED, ev('turn.failed', error={'message': '503 overloaded'})]
    r, spawn, _ = runner(tmp_path, Proc(failed), Proc(STARTED + DONE))
    relay = CcRelay(r, root=tmp_path / 'relay', retry_delay=0)
    result = relay.run(cwd=tmp_path, session_id='placeholder', text='干活', resume=False)
    assert result.ok and result.session_id == THREAD and result.relays == 1
    assert spawn.calls[1][-2:] == [THREAD, '-'] and spawn.done[1].stdin.getvalue() == '继续'
    assert relay.session_exists(tmp_path, THREAD) and not relay.session_exists(tmp_path, 'nope')
    # 3 次续流都失败 → 交接文件来自 rollout
    r2, spawn2, _ = runner(tmp_path, *[Proc(failed) for _ in range(4)], Proc(STARTED + DONE))
    handoffs = []
    out = CcRelay(r2, root=tmp_path / 'relay2', retry_delay=0).run(
        cwd=tmp_path, session_id=THREAD, text='干活', on_handoff=lambda *a: handoffs.append(a))
    assert out.ok and out.generation == 1
    text = handoffs[0][2].read_text(encoding='utf-8')
    assert text.startswith('# cx 会话交接') and '只回复 OK' in text and 'AGENTS.md' not in text
    assert 'resume' not in spawn2.calls[4]  # 接替：新会话


def test_cx_fork_retry_reruns_fork_instead_of_continuing_main(tmp_path):
    write_rollout(tmp_path)
    failed = [*STARTED, ev('turn.failed', error={'message': '502'})]
    r, spawn, _ = runner(tmp_path, Proc(failed), Proc(STARTED + DONE))
    out = CcRelay(r, root=tmp_path / 'relay', retry_delay=0).run(cwd=tmp_path, session_id=THREAD, text='插话',
                                                                 fork=True, handoff=False)
    assert out.ok
    assert [p.stdin.getvalue() for p in spawn.done] == ['插话', '插话']  # 绝不在主会话发「继续」
    assert all(call[-2] != THREAD for call in spawn.calls)


def test_completed_turn_without_agent_message_is_retryable_and_fork_reruns(tmp_path):
    write_rollout(tmp_path)
    empty = [*STARTED, ev('turn.completed', usage={})]
    r, spawn, _ = runner(tmp_path, Proc(empty), Proc(STARTED + DONE))
    single = CxRunner(spawn=Script(Proc(empty)), kill=lambda pid: None, sessions_root=tmp_path / 'sessions',
                      instructions_state=tmp_path / 's.json')
    first = single.run_turn(cwd=tmp_path, session_id=THREAD, text='插话', fork=True)
    assert first.status == 'retryable' and first.error.startswith('empty reply')
    out = CcRelay(r, root=tmp_path / 'relay', retry_delay=0).run(cwd=tmp_path, session_id=THREAD, text='插话',
                                                                 fork=True, handoff=False)
    assert out.ok and out.text == 'OK' and [p.stdin.getvalue() for p in spawn.done] == ['插话', '插话']
