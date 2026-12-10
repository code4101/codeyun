"""New admitted inputs join the active Codex turn via turn/steer; failures fall back."""
import threading
import time

import pytest

from backend.core.codex import wechat_agent as codex
from backend.core.codex.wechat_agent import CodexWechatClient


def completed(status='completed'):
    return {'method': 'turn/completed', 'params': {'threadId': 'daily', 'turn': {'id': 'owned', 'status': status}}}


def run_turn(monkeypatch, *, hard, steer_error=None):
    monkeypatch.setattr(codex, 'STEER_POLL_SECONDS', 0.05)
    client = CodexWechatClient()
    monkeypatch.setattr(client, 'current_defaults', lambda: {})
    calls, state = [], {'pending': True, 'accepted': 0}
    def rpc(method, params):
        calls.append(method)
        if method == 'turn/start':
            return {'turn': {'id': 'owned'}}
        if method == 'turn/steer':
            assert params['expectedTurnId'] == 'owned'
            if steer_error:
                raise RuntimeError(steer_error)
            threading.Timer(0.1, client.events.put, [completed()]).start()
        if method == 'turn/interrupt':
            client.events.put(completed('interrupted'))
        return {}
    monkeypatch.setattr(client, 'rpc', rpc)
    def soft_updates(accepted):
        if accepted:
            state['pending'] = False
            state['accepted'] += 1
            return None
        return '补充消息' if state['pending'] else []
    if steer_error and not hard:
        threading.Timer(0.4, client.events.put, [completed()]).start()
    result = client.run('daily', 'question', lambda: hard and state['pending'], threading.Event(),
                        lambda _: None, raw_text=True, timeout=5, soft_updates=soft_updates)
    return result, calls, state


def test_idle_gap_steers_without_tool_boundary(monkeypatch):
    result, calls, state = run_turn(monkeypatch, hard=False)
    assert calls.count('turn/steer') == 1 and 'turn/interrupt' not in calls
    assert state['accepted'] == 1 and not result.get('interrupted')


def test_mention_steers_instead_of_interrupting(monkeypatch):
    result, calls, state = run_turn(monkeypatch, hard=True)
    assert calls[:2] == ['turn/start', 'turn/steer'] and 'turn/interrupt' not in calls
    assert state['accepted'] == 1 and not result.get('interrupted')


def test_failed_steer_keeps_ordinary_input_pending_for_next_turn(monkeypatch):
    result, calls, state = run_turn(monkeypatch, hard=False, steer_error='steer rejected')
    assert 'turn/steer' in calls and 'turn/interrupt' not in calls
    assert state['accepted'] == 0 and state['pending']  # submitted_seq never advanced


def test_mention_falls_back_to_interrupt_when_turn_just_ended(monkeypatch):
    result, calls, state = run_turn(monkeypatch, hard=True, steer_error='no active turn')
    assert calls[:3] == ['turn/start', 'turn/steer', 'turn/interrupt']
    assert result == {'interrupted': True} and state['accepted'] == 0


def test_transport_launches_with_runner_flags_and_env(monkeypatch):
    seen = {}

    class Stdin:
        def write(self, text):
            pass

        def flush(self):
            pass

    class Proc:
        def poll(self):
            return None

        stdout = ()
        stderr = ()
        stdin = Stdin()

    monkeypatch.setattr(codex, 'popen_service',
                        lambda command, **kw: seen.update(command=command, **kw) or Proc())
    monkeypatch.setattr(codex.threading, 'Thread',
                        lambda *a, **k: type('Thread', (), {'start': lambda self: None})())
    client = CodexWechatClient(extra_args=['-c', 'model_provider="opencode"'],
                               env={'CODEYUN_DS_API_KEY': 'test-key'})
    monkeypatch.setattr(client, 'rpc', lambda *a, **kw: {})
    client.start()
    assert seen['command'][1:3] == ['-c', 'model_provider="opencode"']
    assert seen['command'][-3:] == ['app-server', '--listen', 'stdio://']
    assert seen['env']['CODEYUN_DS_API_KEY'] == 'test-key'
