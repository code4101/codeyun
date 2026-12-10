"""Direct cx steering over app-server turn/steer; failures return supplements to the next turn."""
import queue
import threading

from backend.core.agents import cx_runner
from backend.core.agents.cx_runner import CxRunner, project_app_event


def test_mcp_transport_compaction_error_is_retryable_without_stderr_pollution():
    error = ('Error running remote compact task: workspace routing discovery failed '
             'initialize request: Send message error Transport: HTTP request failed: '
             'http/request failed: error sending request for url (https://chatgpt.com/backend-api/ps/mcp)')
    status, detail = cx_runner.classify_cx(False, error, None, 'unrelated startup warning: 401 unauthorized')
    assert status == 'retryable' and detail == error
    assert cx_runner.classify_cx(False,
        'Error running remote compact task: workspace routing discovery failed', None, '')[0] == 'retryable'
    assert cx_runner.classify_cx(False, 'no access', None, '', error_info='unauthorized')[0] == 'fatal'
    assert cx_runner.classify_cx(False, 'upstream failed', None, '',
        error_info={'httpConnectionFailed': {'httpStatusCode': 503}})[0] == 'retryable'
    assert cx_runner.classify_cx(False, 'upstream failed', None, '',
        error_info={'httpConnectionFailed': {'httpStatusCode': 401}})[0] == 'fatal'


class FakeClient:
    def __init__(self, steer_error=None):
        self.lock, self.run_threads, self.events, self.stderr = threading.Lock(), {}, queue.Queue(), []
        self.calls, self.steer_error = [], steer_error

    def start(self):
        pass

    def close(self):
        self.closed = True

    def put(self, method, **params):
        self.events.put({'method': method, 'params': {'threadId': 't1', **params}})

    def rpc(self, method, params, timeout=45):
        self.calls.append((method, params))
        if method in {'thread/start', 'thread/resume'}:
            return {'thread': {'id': 't1'}}
        if method == 'turn/start':
            self.put('turn/started', turn={'id': 'u1', 'status': 'inProgress'})
            return {'turn': {'id': 'u1'}}
        if method == 'turn/steer':
            # 轮次结束：steer 报错时它恰好刚结束，成功时补充并入后结束
            self.put('item/completed', turnId='u1', item={'id': 'm', 'type': 'agentMessage', 'text': '完成 42'})
            self.put('turn/completed', turn={'id': 'u1', 'status': 'completed'})
            if self.steer_error:
                raise RuntimeError(self.steer_error)
        return {}


class Supplements:
    def __init__(self):
        self.given, self.ok, self.released = False, [], 0

    def take(self):
        if not self.given:
            self.given = True
            return '顺便说 42'

    def admitted(self, text):
        self.ok.append(text)

    def release(self):
        self.released += 1


def run(monkeypatch, tmp_path, client, **kw):
    monkeypatch.setattr(cx_runner, 'SUPPLEMENT_POLL_SECONDS', 0.01)
    runner = CxRunner(instructions_state=tmp_path / 's.json')
    monkeypatch.setattr(runner, 'app_client', lambda: client)
    sup, events = Supplements(), []
    result = runner.run_turn(cwd=tmp_path, session_id=kw.pop('session_id', 't1'), text='问题', resume=True, supplements=sup,
                             on_event=events.append, **kw)
    return result, sup, events


def test_steer_admitted_and_reply_merged(monkeypatch, tmp_path):
    client = FakeClient()
    result, sup, events = run(monkeypatch, tmp_path, client)
    assert result.ok and result.text == '完成 42' and result.session_id == 't1'
    assert sup.ok == ['顺便说 42'] and sup.released == 1
    assert [c[0] for c in client.calls] == ['thread/resume', 'turn/start', 'turn/steer']
    assert client.calls[1][1]['sandboxPolicy'] == {'type': 'readOnly'}
    assert {'type': 'item.completed', 'item': {'id': 'm', 'type': 'agent_message', 'text': '完成 42'}} in events


def test_steer_failure_returns_supplement(monkeypatch, tmp_path):
    client = FakeClient(steer_error='no active turn')
    result, sup, _ = run(monkeypatch, tmp_path, client)
    assert result.ok and sup.ok == [] and sup.released == 1


def test_missing_rollout_starts_new_thread_and_announces_lost_context(monkeypatch, tmp_path):
    class LostClient(FakeClient):
        def put(self, method, **params):
            self.events.put({'method': method, 'params': {'threadId': params.pop('threadId', 't1'), **params}})

        def rpc(self, method, params, timeout=45):
            if method == 'thread/resume':
                self.calls.append((method, params))
                raise RuntimeError("Codex thread/resume: {'code': -32600, "
                                   "'message': 'no rollout found for thread id t1'}")
            if method == 'thread/start':
                self.calls.append((method, params))
                return {'thread': {'id': 'new1'}}
            if method == 'turn/start':
                self.calls.append((method, params))
                self.put('turn/started', threadId=params['threadId'],
                         turn={'id': 'u1', 'status': 'inProgress'})
                return {'turn': {'id': 'u1'}}
            if method == 'turn/steer':
                self.calls.append((method, params))
                self.put('item/completed', threadId=params['threadId'], turnId='u1',
                         item={'id': 'm', 'type': 'agentMessage', 'text': '完成 42'})
                self.put('turn/completed', threadId=params['threadId'],
                         turn={'id': 'u1', 'status': 'completed'})
                return {}
            return super().rpc(method, params, timeout)

    client = LostClient()
    result, _, events = run(monkeypatch, tmp_path, client)
    assert result.ok and result.session_id == 'new1'
    assert [call[0] for call in client.calls[:2]] == ['thread/resume', 'thread/start']
    turn = next(call[1] for call in client.calls if call[0] == 'turn/start')
    assert turn['input'][0]['text'].startswith(cx_runner.SESSION_LOST.strip())
    assert {'type': 'thread.started', 'thread_id': 'new1'} in events


def test_archived_group_restored_before_turn_submission(monkeypatch, tmp_path):
    class ArchivedClient(FakeClient):
        archived = True

        def rpc(self, method, params, timeout=45):
            if method == 'thread/resume' and self.archived:
                self.calls.append((method, params))
                raise RuntimeError('session t1 is archived. Run codex unarchive')
            if method == 'thread/unarchive':
                self.calls.append((method, params))
                self.archived = False
                return {'thread': {'id': 't1'}}
            return super().rpc(method, params, timeout)

    client = ArchivedClient()
    result, _, _ = run(monkeypatch, tmp_path, client)
    assert result.ok and result.session_id == 't1'
    assert [c[0] for c in client.calls] == [
        'thread/resume', 'thread/unarchive', 'thread/resume', 'turn/start', 'turn/steer']
    assert client.calls[0][1] == client.calls[2][1]


def test_writer_turn_overrides_resumed_thread_policy(monkeypatch, tmp_path):
    client = FakeClient()
    result, _, _ = run(monkeypatch, tmp_path, client, allowed_tools=['Bash'])
    assert result.ok
    assert client.calls[1][1]['sandboxPolicy'] == {'type': 'dangerFullAccess'}


def test_scoped_turn_overrides_resumed_thread_cwd_and_policy(monkeypatch, tmp_path):
    client = FakeClient()
    result, _, _ = run(monkeypatch, tmp_path, client, workspace_write=True, allowed_tools=['Read'])
    assert result.ok
    assert client.calls[0][1]['sandbox'] == 'workspace-write'
    turn = client.calls[1][1]
    assert turn['cwd'] == str(tmp_path)
    assert turn['sandboxPolicy'] == {
        'type': 'workspaceWrite', 'writableRoots': [str(tmp_path.resolve())], 'networkAccess': False,
        'excludeTmpdirEnvVar': True, 'excludeSlashTmp': True,
    }


def test_fork_and_no_supplements_keep_exec_path(monkeypatch, tmp_path):
    runner = CxRunner(instructions_state=tmp_path / 's.json')
    monkeypatch.setattr(runner, '_run', lambda **kw: 'exec')
    monkeypatch.setattr(runner, 'copy_session', lambda sid: (tmp_path / 'x', 'copy'))
    assert runner.run_turn(cwd=tmp_path, session_id='s', text='q') == 'exec'
    assert runner.run_turn(cwd=tmp_path, session_id='s', text='q', fork=True, supplements=Supplements()) == 'exec'


def test_project_app_event_shapes_like_exec():
    assert project_app_event('item/started', {'item': {'type': 'commandExecution', 'command': 'ls'}}) == \
        {'type': 'item.started', 'item': {'type': 'command_execution', 'command': 'ls'}}
    assert project_app_event('thread/tokenUsage', {}) is None


def test_resume_refuses_different_thread_before_submitting(monkeypatch, tmp_path):
    client = FakeClient()
    result, sup, events = run(monkeypatch, tmp_path, client, session_id='original')
    assert not result.ok and 'different group session' in result.error
    assert [method for method, _ in client.calls] == ['thread/resume']
    assert events == [] and sup.released == 1


def test_app_server_turn_uses_default_ds_model(monkeypatch, tmp_path):
    client = FakeClient()
    monkeypatch.setattr(cx_runner, 'SUPPLEMENT_POLL_SECONDS', 0.01)
    runner = CxRunner(instructions_state=tmp_path / 's.json', default_model='deepseek-v4.1-flash',
                      models=['deepseek-v4.1-flash'])
    monkeypatch.setattr(runner, 'app_client', lambda: client)
    result = runner.run_turn(cwd=tmp_path, session_id='t1', text='问题', resume=True,
                             supplements=Supplements(), model='gpt-6.2-sol')
    assert result.ok
    turn = next(params for method, params in client.calls if method == 'turn/start')
    assert turn['model'] == 'deepseek-v4.1-flash'


def test_app_client_carries_provider_args_and_credentials(monkeypatch):
    from backend.core.codex import wechat_agent as transport
    seen = {}

    class Client:
        def __init__(self, **kwargs):
            seen.update(kwargs)

    monkeypatch.setattr(transport, 'CodexWechatClient', Client)
    runner = CxRunner(extra_args=['-c', 'model_provider="opencode"'],
                      env={'CODEYUN_DS_API_KEY': 'test-key'})
    runner.app_client()
    assert seen == {'extra_args': ['-c', 'model_provider="opencode"'],
                    'env': {'CODEYUN_DS_API_KEY': 'test-key'}}
