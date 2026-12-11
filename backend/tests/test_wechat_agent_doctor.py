from backend.core.messaging.wechat_agent_doctor import build_diagnostics
import time
import pytest


def healthy(tmp_path):
    chats = [{'key': 'one', 'agent': 'cx', 'cwd': str(tmp_path), 'enabled': True}]
    state = {'running': True, 'health': 'ready', 'native_transport': {'state': 'present'},
             'worker_liveness': {'wechat-direct-one': True}, 'listener': {'last_poll_at': time.time()}}
    return state, chats


def test_healthy_diagnostics_omit_roles_sessions_and_message_content(tmp_path):
    state, chats = healthy(tmp_path)
    chats[0].update(role='private role', session_id='secret session')
    result = build_diagnostics(state, chats)
    assert result['ok'] and not result['findings']
    assert 'secret session' not in str(result) and 'private role' not in str(result)


def test_live_archive_cannot_hide_missing_identity_and_worker(tmp_path):
    state, chats = healthy(tmp_path)
    state['native_transport'] = {'state': 'present_identity_unverified', 'unverified_accounts': ['bot']}
    state['worker_liveness'] = {}
    result = build_diagnostics(state, chats)
    assert not result['ok']
    assert {x['code'] for x in result['findings']} == {'account_identity_unverified', 'direct_worker_unverified'}


def test_disabled_chat_does_not_require_worker_but_active_route_and_cwd_are_checked(tmp_path):
    state, chats = healthy(tmp_path)
    chats[0].update(agent='dot', cwd=str(tmp_path / 'missing'))
    chats.append({'key': 'disabled', 'enabled': False})
    result = build_diagnostics(state, chats)
    assert {x['code'] for x in result['findings']} == {'non_codex_route', 'working_directory_missing'}


def test_alive_thread_with_stale_poll_is_not_healthy(tmp_path):
    state, chats = healthy(tmp_path)
    state['listener']['last_poll_at'] = time.time() - 120
    result = build_diagnostics(state, chats)
    assert not result['ok']
    assert [x['code'] for x in result['findings']] == ['archive_poll_stale']


def test_fresh_listener_failure_does_not_produce_ok_report(tmp_path):
    state, chats = healthy(tmp_path)
    state.update(health='degraded', listener_error={'at': time.time() + 1, 'error': 'archive read failed'})
    result = build_diagnostics(state, chats)
    assert not result['ok'] and result['findings'][0]['code'] == 'listener_failed'


def test_pending_wake_judgment_is_actionable_even_if_no_model_turn_exists(tmp_path):
    state, chats = healthy(tmp_path)
    state['chats'] = [{'key': 'one', 'status': 'preparing', 'runtime': {
        'phase': 'judging', 'latest': '3 条候选消息等待重试'}}]
    result = build_diagnostics(state, chats)
    assert not result['ok'] and result['findings'][0]['code'] == 'wake_judge_unavailable'


def test_unrecognized_health_failure_never_becomes_false_healthy(tmp_path):
    state, chats = healthy(tmp_path)
    state.update(health='degraded', errors=['new provider failure'])
    result = build_diagnostics(state, chats)
    assert not result['ok'] and 'new provider failure' in result['findings'][0]['detail']


def test_normal_wake_queue_is_not_reported_as_classifier_outage(tmp_path):
    state, chats = healthy(tmp_path)
    state['chats'] = [{'key': 'one', 'runtime': {'phase': 'judging', 'judge_unavailable': False,
                                               'pending_count': 1, 'latest': '1 条候选消息等待唤醒判断'}}]
    result = build_diagnostics(state, chats)
    assert [item['code'] for item in result['findings']] == ['wake_judge_pending']


def test_durable_pending_candidates_remain_visible_without_runtime_heartbeat(tmp_path):
    state, chats = healthy(tmp_path)
    state['chats'] = [{'key': 'one', 'pending_wake': {'count': 3, 'seqs': [10, 11, 12],
                                                    'oldest_at': 123.0, 'truncated': False}}]
    result = build_diagnostics(state, chats)
    assert result['findings'] == [{'code': 'wake_judge_pending',
        'detail': '持久化候选尚未完成判断；不依赖工作线程心跳', 'chat_key': 'one',
        'pending_count': 3, 'seqs': [10, 11, 12], 'oldest_at': 123.0, 'truncated': False}]


def test_desktop_observation_reports_blocker_without_masking_account_evidence(tmp_path, monkeypatch):
    from backend.core.messaging import wechat_agent, wechat_agent_doctor as api
    from backend.core.messaging.wechat_direct import config
    from backend.core.devices import desktop_input
    from backend.core.messaging.wechat_vision import window
    state, chats = healthy(tmp_path)
    state['native_transport'].update(pids=[12, 13], unverified_accounts=['bot'])
    monkeypatch.setattr(wechat_agent, 'wechat_agent_status', lambda: state)
    monkeypatch.setattr(config, 'load_config', lambda: {'chats': chats})
    def observe(*, target_pid):
        if target_pid == 13:
            raise OSError('diagnostics unavailable')
        return {'target_pid': target_pid, 'state': 'blocked', 'reason': 'different_windows_session'}
    monkeypatch.setattr(desktop_input, 'desktop_input_status', observe)
    monkeypatch.setattr(window, 'observe_process_windows', lambda pid: {'target_pid': pid, 'windows': [], 'errors': []})
    result = api.diagnose_wechat_agent()
    assert {item['code'] for item in result['findings']} == {'account_identity_unverified', 'desktop_input_blocked'}
    assert result['desktop_observations'][1] == {'target_pid': 13, 'state': 'unknown', 'error_type': 'OSError'}


def test_replied_turn_with_unconfirmed_attachment_remains_actionable(tmp_path):
    state, chats = healthy(tmp_path)
    state['chats'] = [{'key': 'one', 'status': 'replied', 'turn_id': 12,
                       'uncertain_send_ids': [34], 'failed_send_ids': []}]
    result = build_diagnostics(state, chats)
    assert not result['ok']
    assert result['findings'] == [{'code': 'delivery_unconfirmed',
        'detail': '存在送达未确认的消息或附件；需核验回执，不能直接重发',
        'chat_key': 'one', 'turn_id': 12, 'uncertain_send_ids': [34]}]


def test_failed_delivery_identifies_receipts_without_requiring_turn_status(tmp_path):
    state, chats = healthy(tmp_path)
    state['chats'] = [{'key': 'one', 'turn_id': 12, 'failed_send_ids': [35]}]
    result = build_diagnostics(state, chats)
    assert not result['ok']
    assert result['findings'][0]['failed_send_ids'] == [35]


@pytest.mark.parametrize('executor_session, expected', [(0, 'different_session'), (2, 'same_session'), (None, 'unknown')])
def test_executor_session_is_not_inferred_from_diagnostic_caller(tmp_path, monkeypatch, executor_session, expected):
    from backend.core.messaging import wechat_agent, wechat_agent_doctor as api
    from backend.core.messaging.wechat_direct import config
    from backend.core.devices import desktop_input
    from backend.core.messaging.wechat_vision import window
    state, chats = healthy(tmp_path)
    state['external_worker'] = {'pid': 42}
    state['native_transport']['pids'] = [12]
    monkeypatch.setattr(wechat_agent, 'wechat_agent_status', lambda: state)
    monkeypatch.setattr(config, 'load_config', lambda: {'chats': chats})
    monkeypatch.setattr(desktop_input, 'desktop_input_status', lambda **kw: {
        'process_id': 99, 'session_id': 2, 'target_pid': 12, 'target_session_id': 2,
        'state': 'no_blocker_observed'})
    def executor(pid):
        assert pid == 42
        return {'process_id': pid, 'session_id': executor_session}
    monkeypatch.setattr(desktop_input, 'process_session_status', executor)
    monkeypatch.setattr(window, 'observe_process_windows', lambda pid: {})
    result = api.diagnose_wechat_agent()
    assert result['executor_session']['process_id'] == 42
    assert result['desktop_observations'][0]['executor_session_state'] == expected
    assert result['desktop_observations'][0]['scope'] == 'diagnostic_caller'
    assert [x['code'] for x in result['findings']] == (['executor_session_mismatch'] if executor_session == 0 else [])


def _chat_watch_fixture(monkeypatch, tmp_path, **overrides):
    import backend.core.messaging.wechat_agent as agent_mod
    import backend.core.messaging.wechat_direct.config as config_mod
    from backend.core.messaging.wechat_agent_doctor import diagnose_wechat_chat

    chat = {'key': 'direct-one', 'chat_id': '1@chatroom', 'account_id': 'bot',
            'agent': 'cx', 'cwd': str(tmp_path), 'enabled': True}
    state = {
        'running': True, 'health': 'ready', 'native_transport': {'state': 'present'},
        'worker_liveness': {'wechat-direct-direct-one': True},
        'listener': {'last_poll_at': time.time()},
        'external_worker': {'pid': 1, 'heartbeat': time.time(), 'stopped': False,
                            'worker_liveness': {'wechat-direct-direct-one': True}},
        'chats': [{'key': 'direct-one', 'status': 'replied', 'turn_id': 1,
                   'turn_started_at': time.time() - 5, 'turn_finished_at': time.time()}],
    }
    state['chats'][0].update(overrides)
    monkeypatch.setattr(agent_mod, 'wechat_agent_status', lambda: state)
    monkeypatch.setattr(config_mod, 'find_chat', lambda account, chat_id: chat)
    monkeypatch.setattr(config_mod, 'load_config', lambda: {'chats': [chat]})
    return lambda: diagnose_wechat_chat('1@chatroom', account_id='bot')


def test_chat_watch_is_ok_for_a_healthy_replied_chat(monkeypatch, tmp_path):
    result = _chat_watch_fixture(monkeypatch, tmp_path)()
    assert result['ok'] and result['chat_key'] == 'direct-one' and not result['findings']


def test_chat_watch_flags_running_turn_past_expected_duration(monkeypatch, tmp_path):
    result = _chat_watch_fixture(monkeypatch, tmp_path, status='running',
                                 turn_started_at=time.time() - 4000)()
    assert not result['ok']
    assert [item['code'] for item in result['findings']] == ['turn_stuck']


def test_chat_watch_flags_stale_heartbeat_and_keeps_global_failures(monkeypatch, tmp_path):
    result = _chat_watch_fixture(monkeypatch, tmp_path)()
    assert result['worker']['heartbeat_age_seconds'] is not None
    import backend.core.messaging.wechat_agent as agent_mod
    state_holder = agent_mod.wechat_agent_status()
    state_holder['external_worker']['heartbeat'] = time.time() - 600
    stale = result
    assert stale['ok']
    from backend.core.messaging.wechat_agent_doctor import diagnose_wechat_chat
    stale = diagnose_wechat_chat('1@chatroom', account_id='bot', max_heartbeat_age=120)
    assert not stale['ok']
    assert [item['code'] for item in stale['findings']] == ['worker_heartbeat_stale']