"""Direct cx steering over app-server turn/steer; failures return supplements to the next turn."""
import json
import queue
import threading

import pytest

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


def write_rollout(root, session_id, provider):
    path = root / '2026' / '12' / '11' / f'rollout-2026-12-11T00-00-00-{session_id}.jsonl'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'type': 'session_meta',
                                'payload': {'model_provider': provider, 'session_id': session_id}}) + '\n',
                    encoding='utf-8')
    return path


def provider_runner(monkeypatch, tmp_path, client, sessions_root, provider='codeyun_ds_new'):
    monkeypatch.setattr(cx_runner, 'SUPPLEMENT_POLL_SECONDS', 0.01)
    runner = CxRunner(sessions_root=sessions_root, instructions_state=tmp_path / 's.json',
                      extra_args=['-c', f'model_provider="{provider}"'])
    monkeypatch.setattr(runner, 'app_client', lambda: client)
    return runner


def test_provider_change_starts_fresh_thread_before_resume(monkeypatch, tmp_path):
    root = tmp_path / 'sessions'
    write_rollout(root, 'old1', 'openai')
    client = FakeClient()
    runner = provider_runner(monkeypatch, tmp_path, client, root)
    events = []
    result = runner.run_turn(cwd=tmp_path, session_id='old1', text='问题', resume=True,
                             supplements=Supplements(), on_event=events.append)
    assert result.ok and result.session_id == 't1'
    assert [call[0] for call in client.calls] == ['thread/start', 'turn/start', 'turn/steer']
    turn = next(call[1] for call in client.calls if call[0] == 'turn/start')
    assert turn['input'][0]['text'].startswith(cx_runner.SESSION_PROVIDER_CHANGED.strip())
    assert {'type': 'thread.started', 'thread_id': 't1'} in events


def test_same_provider_resumes_original_thread(monkeypatch, tmp_path):
    root = tmp_path / 'sessions'
    write_rollout(root, 't1', 'codeyun_ds_new')
    client = FakeClient()
    runner = provider_runner(monkeypatch, tmp_path, client, root)
    result = runner.run_turn(cwd=tmp_path, session_id='t1', text='问题', resume=True,
                             supplements=Supplements())
    assert result.ok and client.calls[0][0] == 'thread/resume'


def test_session_provider_reads_compressed_rollout(tmp_path):
    zstandard = pytest.importorskip('zstandard')
    root = tmp_path / 'sessions'
    path = root / '2026' / '12' / '11' / 'rollout-2026-12-11T00-00-00-old2.jsonl.zst'
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({'type': 'session_meta', 'payload': {'model_provider': 'openai'}}) + '\n'
    path.write_bytes(zstandard.ZstdCompressor().compress(line.encode('utf-8')))
    assert CxRunner(sessions_root=root).session_provider('old2') == 'openai'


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


def test_app_client_refreshes_dynamic_provider_credentials(monkeypatch):
    from backend.core.codex import wechat_agent as transport
    seen = []

    class Client:
        def __init__(self, **kwargs):
            seen.append(kwargs)

    monkeypatch.setattr(transport, 'CodexWechatClient', Client)
    keys = iter(['key-go2', 'key-go1'])
    runner = CxRunner(extra_args=['-c', 'model_provider="opencode"'],
                      env={'CODEYUN_DS_API_KEY': 'stale'},
                      env_provider=lambda: {'CODEYUN_DS_API_KEY': next(keys)})
    runner.app_client()
    runner.app_client()

    assert [item['env']['CODEYUN_DS_API_KEY'] for item in seen] == ['key-go2', 'key-go1']
