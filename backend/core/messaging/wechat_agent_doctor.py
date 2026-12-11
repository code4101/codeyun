"""Read-only operational checks: explicit findings, no model, message or GUI action."""
from pathlib import Path
import time


def build_diagnostics(status: dict, chats: list[dict]) -> dict:
    findings = []
    def issue(code, detail, **scope):
        findings.append({'code': code, 'detail': detail, **scope})
    if not status.get('running'):
        issue('service_stopped', '微信机器人服务未运行')
    if status.get('running'):
        polled = (status.get('listener') or {}).get('last_poll_at', 0) or 0
        if time.time() - polled > 75:
            issue('archive_poll_stale', '归档轮询成功记录超过 75 秒；线程存活不能证明仍在收消息',
                  last_poll_at=polled or None)
    transport = status.get('native_transport') or {}
    if transport.get('state') in {'absent', 'unknown'}:
        issue('native_transport_unavailable', '原生微信进程不可用或未能核验')
    for account in transport.get('unverified_accounts', []):
        issue('account_identity_unverified', '尚未核验到唯一在线账号；先检查登录状态', account_id=account)
    if not transport:
        issue('native_transport_unobserved', '尚无原生账号观测，不能据归档成功判定在线')
    workers = status.get('worker_liveness') or (status.get('external_worker') or {}).get('worker_liveness', {})
    for name, alive in workers.items():
        if not alive:
            issue('worker_exited', '工作线程已退出', worker=name)
    active = [chat for chat in chats if chat.get('enabled', True)]
    for chat in active:
        key = chat['key']
        if workers.get('wechat-direct-' + key) is not True:
            issue('direct_worker_unverified', '未核验到对应聊天线程存活', chat_key=key)
        if chat.get('agent', 'cx') != 'cx':
            issue('non_codex_route', '当前聊天未使用 Codex', chat_key=key)
        if not chat.get('cwd') or not Path(chat['cwd']).is_dir():
            issue('working_directory_missing', '工作目录不存在', chat_key=key)
    for chat in status.get('chats', []):
        if not chat.get('enabled', True):
            continue
        if chat.get('status') in {'failed', 'uncertain'} or chat.get('failed_send_ids'):
            issue('task_or_delivery_failed', chat.get('last_error') or chat.get('status') or '附件发送失败',
                  chat_key=chat['key'], turn_id=chat.get('turn_id'),
                  failed_send_ids=chat.get('failed_send_ids') or [])
        if chat.get('uncertain_send_ids'):
            issue('delivery_unconfirmed', '存在送达未确认的消息或附件；需核验回执，不能直接重发',
                  chat_key=chat['key'], turn_id=chat.get('turn_id'),
                  uncertain_send_ids=chat['uncertain_send_ids'])
        if (chat.get('runtime') or {}).get('phase') == 'judging':
            issue('wake_judge_unavailable' if chat['runtime'].get('judge_unavailable', True) else 'wake_judge_pending',
                  chat['runtime'].get('latest') or '唤醒判断等待重试',
                  chat_key=chat['key'])
        elif (pending := chat.get('pending_wake') or {}).get('count'):
            issue('wake_judge_pending', '持久化候选尚未完成判断；不依赖工作线程心跳',
                  chat_key=chat['key'], pending_count=pending['count'], seqs=pending.get('seqs', []),
                  oldest_at=pending.get('oldest_at'), truncated=pending.get('truncated', False))
    # Preserve provider/service failures that do not belong to a specific chat.
    if status.get('last_error'):
        issue('service_error', status['last_error'])
    listener_error = status.get('listener_error') or {}
    polled = status.get('last_poll_at') or (status.get('listener') or {}).get('last_poll_at') or 0
    if listener_error.get('at', 0) > polled and listener_error.get('error'):
        issue('listener_failed', listener_error['error'])
    if status.get('health') in {'degraded', 'stopped'} and not findings:
        issue('service_unhealthy', '；'.join(status.get('errors') or []) or '服务健康检查未通过')
    return {'ok': not findings, 'observed_at': time.time(), 'health': status.get('health'),
            'configured_chats': len(chats), 'enabled_chats': len(active),
            'native_transport': transport, 'findings': findings}


def diagnose_wechat_agent() -> dict:
    from backend.core.messaging.wechat_agent import wechat_agent_status
    from backend.core.messaging.wechat_direct.config import load_config
    status = wechat_agent_status()
    result = build_diagnostics(status, load_config()['chats'])
    from backend.core.devices.desktop_input import desktop_input_status, process_session_status
    from backend.core.messaging.wechat_vision.window import observe_process_windows
    observations = []
    executor = process_session_status((status.get('external_worker') or {}).get('pid'))
    result['executor_session'] = executor
    for pid in result['native_transport'].get('pids', []):
        try:
            observation = desktop_input_status(target_pid=pid)
            # Desktop fields belong to the diagnostic caller. Only this separate
            # comparison describes the real worker, whose thread desktop is unknown.
            observation['scope'] = 'diagnostic_caller'
            if executor.get('session_id') is not None and observation.get('target_session_id') is not None:
                same = executor['session_id'] == observation['target_session_id']
                observation['executor_session_state'] = 'same_session' if same else 'different_session'
                if not same:
                    result['findings'].append({'code': 'executor_session_mismatch',
                        'detail': '机器人服务与微信处于不同 Windows 会话',
                        'executor_pid': executor['process_id'], 'target_pid': pid})
                    result['ok'] = False
            else:
                observation['executor_session_state'] = 'unknown'
            try:
                observation['window_inventory'] = observe_process_windows(pid)
            except Exception as exc:
                observation['window_inventory'] = {'error_type': type(exc).__name__, 'state': 'unknown'}
            observations.append(observation)
        except Exception as exc:
            observations.append({'target_pid': pid, 'state': 'unknown', 'error_type': type(exc).__name__})
    result['desktop_observations'] = observations
    for observation in observations:
        if observation['state'] == 'blocked':
            result['findings'].append({'code': 'desktop_input_blocked', 'detail': observation['reason'],
                                       'target_pid': observation['target_pid']})
            result['ok'] = False
    return result

def diagnose_wechat_chat(chat_id: str, *, account_id: str | None = None,
                         max_heartbeat_age: float = 120,
                         max_turn_seconds: float = 1800) -> dict:
    """One chat's operational health, read-only.

    Reuses the account-wide doctor findings, then narrows them to this chat.
    Global liveness failures (service stopped, poll stale, listener error) are
    kept because they stop every chat. No model call, message or GUI action.
    """
    from backend.core.messaging.wechat_agent import wechat_agent_status
    from backend.core.messaging.wechat_direct.config import find_chat, load_config

    status = wechat_agent_status()
    account = account_id or 'wxid_gxgjjgft1oj722'
    config_chat = find_chat(account, chat_id)
    key = config_chat['key'] if config_chat else None
    whole = build_diagnostics(status, load_config()['chats'])
    findings = []
    if config_chat is None:
        findings.append({'code': 'chat_not_configured', 'detail': '该聊天不是已启用机器人',
                         'chat_id': chat_id})
    global_codes = {'service_stopped', 'service_unhealthy', 'service_error',
                    'archive_poll_stale', 'listener_failed', 'native_transport_unavailable',
                    'account_identity_unverified', 'native_transport_unobserved'}
    for finding in whole['findings']:
        if (finding.get('code') in global_codes or finding.get('chat_key') == key
                or (key and finding.get('worker') == 'wechat-direct-' + key)):
            findings.append(finding)

    worker = status.get('external_worker') or {}
    heartbeat = worker.get('heartbeat') or 0
    heartbeat_age = time.time() - heartbeat if heartbeat else None
    if not worker.get('pid') or worker.get('stopped'):
        findings.append({'code': 'worker_missing', 'detail': '机器人执行进程未运行',
                         'chat_key': key})
    elif heartbeat_age is not None and heartbeat_age > max_heartbeat_age:
        findings.append({'code': 'worker_heartbeat_stale', 'detail': '机器人执行进程心跳过期',
                         'chat_key': key, 'heartbeat_age_seconds': round(heartbeat_age, 1)})

    row = next((item for item in status.get('chats') or [] if item.get('key') == key), None)
    if row is None and key:
        findings.append({'code': 'chat_state_missing', 'detail': '状态中缺少该聊天',
                         'chat_key': key})
    if row:
        if row.get('status') == 'running' and row.get('turn_started_at'):
            running_for = time.time() - row['turn_started_at']
            if running_for > max_turn_seconds:
                findings.append({'code': 'turn_stuck', 'detail': '轮次运行超过预期时长仍无结果',
                                 'chat_key': key, 'turn_id': row.get('turn_id'),
                                 'running_seconds': round(running_for, 1)})
        if row.get('status') in {'failed', 'interrupted'} and not any(
                item.get('code') == 'task_or_delivery_failed' for item in findings):
            findings.append({'code': 'task_or_delivery_failed',
                             'detail': row.get('last_error') or row.get('status'),
                             'chat_key': key, 'turn_id': row.get('turn_id')})
    return {'ok': not findings, 'observed_at': time.time(), 'chat_id': chat_id,
            'chat_key': key, 'health': whole.get('health'),
            'turn': ({'id': row.get('turn_id'), 'status': row.get('status'),
                      'started_at': row.get('turn_started_at'),
                      'finished_at': row.get('turn_finished_at')} if row else None),
            'worker': {'pid': worker.get('pid'), 'heartbeat_age_seconds':
                       round(heartbeat_age, 1) if heartbeat_age is not None else None},
            'findings': findings}