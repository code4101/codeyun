from __future__ import annotations

import threading

import pytest
from backend.core.devices.lingnet_directory import PeerError

from backend.core.agents.lingnet_relay import LingnetRelay
from backend.core.messaging.wechat_direct.worker import select_relay


class FakeClient:
    def __init__(self, turns, send_error=None):
        self.turns, self.send_error = list(turns), send_error
        self.sent, self.cancelled = [], []

    def send(self, body, session_id=None):
        self.sent.append((body, session_id))
        if self.send_error:
            raise self.send_error
        return self.turns.pop(0)

    def get_turn(self, turn_id, wait=0):
        return self.turns.pop(0)

    def cancel_turn(self, turn_id):
        self.cancelled.append(turn_id)


def relay(tmp_path, client):
    return LingnetRelay(root=tmp_path, client_factory=lambda peer: client,
                        requester=lambda: {'kind': 'device', 'id': 'mf'}, poll_seconds=0)


def done(text='好的', sid='remote-1'):
    return {'id': 't1', 'session_id': sid, 'status': 'completed', 'result_report': {'final_message': text}}


def test_first_turn_creates_remote_session_and_later_turns_continue(tmp_path):
    client = FakeClient([{'id': 't1', 'session_id': 'remote-1', 'status': 'running'}, done('你好')])
    bound = relay(tmp_path, client).bind('peer-a', 'cx')
    assert not bound.session_exists('', 'local-1')
    accepted = []
    result = bound.run(cwd='', session_id='local-1', text='hi', on_accepted=lambda: accepted.append(1))
    assert result.ok and result.text == '你好' and result.session_id == 'local-1' and accepted == [1]
    body, sid = client.sent[0]
    assert sid is None and body['runtime'] == 'codex' and body['request_type'] == 'ask'
    assert bound.session_exists('', 'local-1')
    client.turns = [done('二轮')]
    assert bound.run(cwd='', session_id='local-1', text='再来').text == '二轮'
    assert client.sent[1][1] == 'remote-1'


def test_writer_turn_is_delegate(tmp_path):
    client = FakeClient([done()])
    relay(tmp_path, client).bind('peer-a', 'cc').run(cwd='', session_id='s', text='改', allowed_tools=['Bash'])
    body = client.sent[0][0]
    assert body['request_type'] == 'delegate' and body['runtime'] == 'claude-code'


def test_unknown_send_outcome_is_accepted_but_definite_rejection_is_not(tmp_path):
    unknown = relay(tmp_path, FakeClient([], PeerError('断线'))).bind('p', 'cc').run(cwd='', session_id='s', text='x')
    assert unknown.status == 'fatal' and unknown.accepted
    rejected = relay(tmp_path, FakeClient([], PeerError('HTTP 403', status=403))).bind('p', 'cc').run(
        cwd='', session_id='s', text='x')
    assert rejected.status == 'fatal' and not rejected.accepted


def test_images_consumed_and_failed_turn_reported(tmp_path):
    assert relay(tmp_path, FakeClient([])).bind('p', 'cc').run(cwd='', session_id='s', text='', images=['a.png']).accepted
    failed = {'id': 't1', 'session_id': 'r', 'status': 'failed', 'error_message': '对端炸了'}
    result = relay(tmp_path, FakeClient([failed])).bind('p', 'cc').run(cwd='', session_id='s', text='x')
    assert result.status == 'fatal' and result.error == '对端炸了'


def test_stop_cancels_remote_turn(tmp_path):
    client = FakeClient([{'id': 't9', 'session_id': 'r', 'status': 'running'}])
    stop = threading.Event()
    result = relay(tmp_path, client).bind('p', 'cc').run(cwd='', session_id='s', text='x', stop_event=stop,
                                                         on_accepted=stop.set)
    assert result.status == 'stopped' and client.cancelled == ['t9']


def test_select_relay_routes_peer_chats():
    local = {'cc': 'cc-relay', 'cx': 'cx-relay', 'peer': LingnetRelay(root='.')}
    assert select_relay(local, {'agent': 'cx', 'peer': ''}) == 'cx-relay'
    bound = select_relay(local, {'agent': 'cx', 'peer': 'peer-a'})
    assert bound.peer_id == 'peer-a' and bound.runtime == 'codex'
    assert select_relay('single', {'agent': 'cx', 'peer': 'peer-a'}) == 'single'
