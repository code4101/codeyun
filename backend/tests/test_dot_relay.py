import threading

from backend.core.agents.dot_relay import DotRelay
from backend.core.codex.dot import CurrentDotClient, DotConnectionError


class DotClient:
    request_id = staticmethod(CurrentDotClient.request_id)

    def __init__(self):
        self.sent = []
        self.polls = 0

    def current(self):
        return {'paused': False, 'room_id': 'room', 'member_id': 'dot'}

    def send(self, dot, *, request_id, text):
        self.sent.append((request_id, text))
        return {'id': 'submitted'}

    def reply(self, dot, request_id):
        self.polls += 1
        return {'text': f'CODEYUN_DOT_RESULT {request_id}\n测试回复\nCODEYUN_DOT_END {request_id}'}


def test_only_complete_matching_envelope_is_returned_and_accepted_once(tmp_path):
    client = DotClient()
    original = client.reply
    def reply(dot, request_id):
        if client.polls == 0:
            client.polls += 1
            return {'text': f'working on {request_id}'}
        return original(dot, request_id)
    client.reply = reply
    accepted = []
    relay = DotRelay(root=tmp_path, client=client, poll_seconds=0)
    result = relay.run(cwd=tmp_path, session_id='chat', text='你好',
                       request_identity='turn-1', on_accepted=lambda: accepted.append(True))
    assert result.ok and result.accepted and result.text == '测试回复'
    assert len(client.sent) == 1 and len(accepted) == 1 and client.polls == 2
    assert client.sent[0][0] == client.request_id('turn-1')


def test_ambiguous_submission_is_consumed_without_automatic_resend(tmp_path):
    client = DotClient()
    def send(*args, **kwargs):
        client.sent.append(kwargs)
        raise DotConnectionError('Dot request outcome is unknown; reconcile the same request id')
    client.send = send
    accepted = []
    result = DotRelay(root=tmp_path, client=client).run(cwd=tmp_path, session_id='chat', text='hello',
        on_accepted=lambda: accepted.append(True))
    assert not result.ok and result.accepted and len(accepted) == 1 and len(client.sent) == 1


def test_observation_failure_retries_read_not_send(tmp_path):
    client = DotClient()
    original = client.reply
    def reply(dot, request_id):
        if client.polls == 0:
            client.polls += 1
            raise DotConnectionError('temporary connection failure')
        return original(dot, request_id)
    client.reply = reply
    result = DotRelay(root=tmp_path, client=client, poll_seconds=0).run(
        cwd=tmp_path, session_id='chat', text='hello')
    assert result.ok and len(client.sent) == 1


def test_unsupported_attachments_and_fork_do_not_submit(tmp_path):
    client = DotClient()
    relay = DotRelay(root=tmp_path, client=client)
    for options in ({'images': ['image.png']}, {'fork': True}):
        result = relay.run(cwd=tmp_path, session_id='chat', text='hello', **options)
        assert not result.ok and result.accepted == bool(options.get('images'))
    assert not client.sent


def test_stopping_does_not_resubmit_or_claim_to_cancel_dot(tmp_path):
    client = DotClient()
    stop = threading.Event()
    client.reply = lambda *args: stop.set()
    result = DotRelay(root=tmp_path, client=client, poll_seconds=0).run(
        cwd=tmp_path, session_id='chat', text='hello', stop_event=stop)
    assert result.status == 'stopped' and result.accepted
    assert '单独停止' in result.error and len(client.sent) == 1


def test_dot_reply_passes_through_real_wechat_worker_state_machine(tmp_path):
    from backend.tests.test_wechat_direct_worker import build, make_chat
    client = DotClient()
    relay = DotRelay(root=tmp_path / 'dot', client=client, poll_seconds=0)
    worker, inbox, clock, store, sent, _, chat = build(
        tmp_path, {'dot': relay}, chat=make_chat(tmp_path, agent='dot', debounce_seconds=0, qwen_rewrite=False))
    inbox.add('@管家 测试', mention=True)
    assert worker.step() == 'replied'
    turn = store.latest_turn(chat['key'])
    assert turn['status'] == 'replied' and turn['raw_text'] == '测试回复'
    assert sent == ['测试回复'] and worker.step() == 'idle'
    assert client.sent[0][0] == client.request_id(f"wechat:{chat['key']}:turn:{turn['id']}")
