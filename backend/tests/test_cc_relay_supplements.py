"""Direct cc steering: supplements are written into the live stream-json turn and confirmed by echo."""
import json
import queue

import pytest

from backend.core.agents import cc_relay
from backend.core.agents.cc_relay import CcRunner


def replay(text):
    return {'type': 'user', 'isReplay': True, 'message': {'content': [{'type': 'text', 'text': text}]}}


def assistant(text):
    return {'type': 'assistant', 'session_id': 's1', 'message': {'content': [{'type': 'text', 'text': text}]}}


RESULT = {'type': 'result', 'subtype': 'success', 'is_error': False, 'result': 'done'}


class Stdin:
    def __init__(self, process, fail=False):
        self.process, self.fail, self.closed, self.lines = process, fail, False, []

    def write(self, line):
        if self.lines and self.fail:
            raise OSError('broken pipe')
        self.lines.append(line)
        self.process.on_input(json.loads(line))

    def flush(self):
        pass

    def close(self):
        self.closed = True


class LiveProcess:
    """首条输入：回显、思考、（admit_supplement 时）等补充；补充：回显并给出合并后的结果。"""

    def __init__(self, *, fail_write=False, echo_supplement=True):
        self.pid, self.out = 1, queue.Queue()
        self.stdin = Stdin(self, fail_write)
        self.stderr = iter(())
        self.echo_supplement, self.inputs = echo_supplement, []

    @property
    def stdout(self):
        return iter(self.out.get, None)

    def on_input(self, message):
        text = message['message']['content'][0]['text']
        self.inputs.append(text)
        if len(self.inputs) == 1:
            self.out.put(json.dumps(replay(text)) + '\n')
            self.out.put(json.dumps(assistant('working')) + '\n')
            self.out.put(json.dumps({**RESULT, 'result': 'first'}) + '\n')  # 纯文本轮：result 前没有工具边界
            if not self.echo_supplement:
                return
        elif self.echo_supplement:
            self.out.put(json.dumps(replay(text)) + '\n')
            self.out.put(json.dumps(assistant('合并回复')) + '\n')
            self.out.put(json.dumps(RESULT) + '\n')

    def wait(self, timeout=None):
        self.out.put(None)
        return 0


class Supplements:
    def __init__(self, texts):
        self.texts, self.admitted_texts, self.released = list(texts), [], 0

    def take(self):
        return self.texts.pop(0) if self.texts else None

    def admitted(self, text):
        self.admitted_texts.append(text)

    def release(self):
        self.released += 1


def run(process, supplements, monkeypatch):
    monkeypatch.setattr(cc_relay, 'SUPPLEMENT_POLL_SECONDS', 0.05)
    monkeypatch.setattr(cc_relay, 'SUPPLEMENT_ADMIT_SECONDS', 0.3)
    runner = CcRunner(spawn=lambda args, **kw: process, kill=lambda pid: None)
    return runner.run_turn(cwd='.', session_id='s1', text='问题', resume=True, supplements=supplements)


def test_supplement_admitted_by_echo_joins_turn(monkeypatch):
    process, supplements = LiveProcess(), Supplements(['补充：再加一点'])
    result = run(process, supplements, monkeypatch)
    assert result.ok and result.text == '合并回复'
    assert process.inputs == ['问题', '补充：再加一点']
    assert supplements.admitted_texts == ['补充：再加一点'] and supplements.released == 1
    assert process.stdin.closed


def test_write_failure_returns_supplement_to_next_turn(monkeypatch):
    process, supplements = LiveProcess(fail_write=True), Supplements(['补充'])
    result = run(process, supplements, monkeypatch)
    assert result.ok and result.text == 'working'
    assert supplements.admitted_texts == [] and supplements.released == 1


def test_turn_ended_without_echo_returns_supplement(monkeypatch):
    process, supplements = LiveProcess(echo_supplement=False), Supplements(['补充'])
    result = run(process, supplements, monkeypatch)
    assert result.ok and result.text == 'working'
    assert process.inputs == ['问题', '补充']
    assert supplements.admitted_texts == [] and supplements.released == 1


def test_steer_turn_advances_cursor_only_on_admit(tmp_path):
    from backend.core.messaging.wechat_direct.store import DirectStore
    store = DirectStore(tmp_path / 'direct.sqlite')
    store.ensure_chat('c', 0)
    turn = store.begin_turn('c', session_id='s', seqs=[1], through_seq=1, prompt='p')
    store.accept_turn(turn)
    assert store.cursor('c') == 1
    assert store.steer_turn(turn, seqs=[3], through_seq=3)
    assert store.cursor('c') == 3 and store.turn(turn)['seqs'] == [1, 3]
    assert not store.steer_turn(turn, seqs=[2], through_seq=2)
