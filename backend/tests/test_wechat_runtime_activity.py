"""Live preparation must be visible, without hiding delivery problems or replaying stale heartbeats."""
import json
import time
from types import SimpleNamespace

import pytest

from backend.core.messaging import wechat_agent as agent, wechat_bot_overview as overview
from backend.core.messaging.wechat_direct import config, runtime
from backend.core.messaging.wechat_direct.store import DirectStore
from backend.tests.test_wechat_direct_worker import make_chat


@pytest.fixture
def state(tmp_path, monkeypatch):
    chat = make_chat(tmp_path)
    monkeypatch.setattr(agent, 'agent_root', lambda: tmp_path)
    monkeypatch.setattr(config, 'load_config', lambda: {'chats': [chat]})
    store = DirectStore(tmp_path / 'direct.sqlite')
    store.ensure_chat(chat['key'], 0)
    turn = store.begin_turn(chat['key'], session_id='s', seqs=[1], through_seq=1, prompt='task')
    store.finish_turn(turn, status='failed', error='附件失败')
    at = time.time() + 1
    live = {chat['key']: {'phase': 'preparing', 'elapsed_seconds': 15, 'observed_at': at}}
    heartbeat = {'heartbeat': at, 'direct_activity': live}
    return SimpleNamespace(chat=chat, store=store, turn=turn, live=live, heartbeat=heartbeat, at=at, root=tmp_path)


def describe(state, **kwargs):
    return agent.describe_health({'running': True, 'external_worker': state.heartbeat, **kwargs}, {})


def test_missing_native_transport_is_degraded_even_with_successful_archive_poll(state):
    status = describe(state, native_transport={'state': 'absent'})
    assert status['health'] == 'degraded'
    assert any('归档可读但无法实时收发' in error for error in status['errors'])


def test_present_process_does_not_claim_account_identity_verified(state):
    status = describe(state, native_transport={'state': 'present_identity_unverified', 'pids': [42]})
    assert status['health'] == 'busy'
    assert status['native_transport']['state'] == 'present_identity_unverified'


def test_preparation_replaces_previous_failure_in_current_health(state):
    status = describe(state)
    assert status['health'] == 'busy' and not status['errors']
    assert status['chats'][0]['status'] == 'preparing'
    assert status['chats'][0]['runtime']['elapsed_seconds'] == 15


def test_new_listener_failure_degrades_and_later_success_clears_current_error(state):
    failed_at = time.time()
    failure = {'at': failed_at, 'error': 'account offline'}
    status = describe(state, listener={'last_poll_at': failed_at - 10}, listener_error=failure)
    assert status['health'] == 'degraded'
    assert any('account offline' in error for error in status['errors'])
    status = describe(state, listener={'last_poll_at': failed_at + 1}, listener_error=failure)
    assert status['listener_error'] is None and status['health'] == 'busy'


def test_stale_poll_degrades_even_if_native_account_and_threads_look_healthy(state):
    status = describe(state, listener={'last_poll_at': time.time() - 120})
    assert status['health'] == 'degraded'
    assert any('轮询成功记录已过期' in error for error in status['errors'])


@pytest.mark.parametrize('condition', ['stopped', 'stale', 'dead_thread', 'newer_turn'])
def test_stale_or_dead_preparation_does_not_mask_actual_state(state, condition):
    kwargs = {}
    if condition == 'stopped':
        kwargs['running'] = False
    elif condition == 'stale':
        state.heartbeat['heartbeat'] = time.time() - 76
    elif condition == 'dead_thread':
        state.heartbeat['worker_liveness'] = {'wechat-direct-' + state.chat['key']: False}
    else:
        state.live[state.chat['key']]['observed_at'] = 0
    status = describe(state, **kwargs)
    assert status['chats'][0]['status'] == 'failed'
    assert 'runtime' not in status['chats'][0]


def test_preparation_cannot_hide_uncertain_delivery(state):
    send = state.store.begin_send(state.chat['key'], 'maybe sent', kind='reply', turn_id=state.turn)
    state.store.finish_send(send, 'uncertain')
    status = describe(state)
    assert status['health'] == 'degraded' and status['chats'][0]['status'] == 'uncertain'


def test_management_rows_use_verified_live_state(state):
    (state.root / 'direct.json').write_text(json.dumps({'chats': [state.chat]}), encoding='utf-8')
    status = describe(state)
    rows = overview.build_rows(state.root, codex_config=state.root / 'missing', live_chats=status['chats'])
    assert rows[0]['status'] == '准备附件'


def test_runtime_heartbeat_contains_only_progress_not_session_or_prompt():
    import threading
    value = SimpleNamespace(lock=threading.RLock(), workers={'chat': SimpleNamespace(runtime_status=lambda: {
        'phase': 'preparing', 'elapsed_seconds': 20, 'session_id': 'private-session', 'prompt': 'private-message'})})
    status = runtime.DirectRuntime.activity_status(value)
    assert status['chat']['phase'] == 'preparing' and status['chat']['observed_at'] > 0
    assert 'private' not in json.dumps(status)


def test_management_configuration_survives_runtime_status_failure(state, monkeypatch):
    (state.root / 'direct.json').write_text(json.dumps({'chats': [state.chat]}), encoding='utf-8')
    def unavailable():
        raise OSError('heartbeat unavailable')
    monkeypatch.setattr(agent, 'wechat_agent_status', unavailable)
    rows = overview.default_rows()
    assert len(rows) == 1 and rows[0]['name'] == state.chat['title']
    assert rows[0]['status'].startswith('失败')
