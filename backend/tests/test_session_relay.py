from backend.core.agents import session_relay
from backend.core.agents.session_relay import SessionRelay

def test_codex_retry_exhaustion_preserves_group_thread(tmp_path):
    class Runner:
        agent = 'cx'
        def __init__(self):
            self.calls = []
        def run_turn(self, **kwargs):
            self.calls.append(kwargs)
            kwargs['on_accepted']()
            return session_relay.TurnResult('retryable', error='502', session_id='fixed', accepted=True)
    runner = Runner()
    relay = SessionRelay(runner, root=tmp_path, retry_delay=0, max_relays=2)
    result = relay.run(cwd=tmp_path, session_id='fixed', text='处理考勤')
    assert result.status == 'exhausted' and result.session_id == 'fixed'
    assert len(runner.calls) == 3 and all(c['session_id'] == 'fixed' for c in runner.calls)
    assert not (tmp_path / 'handoff').exists()


def test_codex_thread_created_before_input_acceptance_is_reused(tmp_path):
    class Runner:
        agent = 'cx'
        def __init__(self): self.calls = []
        def run_turn(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                return session_relay.TurnResult('retryable', error='502', session_id='assigned')
            return session_relay.TurnResult('ok', text='done', session_id='assigned', accepted=True)
    runner = Runner()
    result = SessionRelay(runner, root=tmp_path, retry_delay=0).run(
        cwd=tmp_path, session_id='placeholder', text='question', resume=False)
    assert result.ok and len(runner.calls) == 2
    assert runner.calls[1]['session_id'] == 'assigned' and runner.calls[1]['resume'] is True
    assert runner.calls[1]['text'] == 'question'
