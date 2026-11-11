from backend.core.messaging.wechat_agent_doctor import build_diagnostics
import time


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
