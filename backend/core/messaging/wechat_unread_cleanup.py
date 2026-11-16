"""Daily GUI maintenance, using the same configured accounts as the listener.

Each bounded batch owns its desktop lease. Completion requires screenshot readback;
partial progress never becomes a successful daily receipt.
"""
from __future__ import annotations

TASK_KEY = 'wechat_unread_cleanup'
JOB_TYPE = 'wechat.clear-unread'
RUN_TIME = '03:30'


def enqueue_unread_cleanup() -> str:
    from backend.core.jobs.local_runtime import find_active_local_job_run, submit_local_job
    active = find_active_local_job_run(JOB_TYPE)
    return active.id if active else submit_local_job(job_type=JOB_TYPE, payload={}).id


def run_unread_cleanup(*, cancel_check=lambda: None, report=lambda message: None) -> dict:
    from backend.core.messaging.wechat_agent import load_config
    from backend.core.messaging.wechat_media_delivery import clear_unread
    config = load_config()
    accounts = list(dict.fromkeys(config.get('accounts') or [])) if config.get('enabled') else []
    if not accounts:
        raise RuntimeError('微信机器人未启用或未配置主号，无法清理未读')
    results = {}
    for account in accounts:
        batches = []
        for _ in range(1):
            cancel_check()
            report(f'清理 {account} 未读，第 {len(batches) + 1} 批')
            result = clear_unread(sender_account_id=account, max_chats=10, lease_seconds=60,
                cancel_check=cancel_check,
                progress=lambda row: report(f'{row["name"]}：{row["status"]}，剩余未读 {row.get("unread_after", "未知")}'))
            batches.append(result)
            if not result['remaining_targets'] and result.get('visual_verified') is True:
                break
            if not any(row.get('status') == 'cleared' and row.get('unread', 1) > 0 for row in result['results']):
                verification = result.get('verification') or {}
                error = RuntimeError(f'微信未读清理未通过验收：{account}，界面剩余 {result["remaining_targets"]}；'
                                     f'界面 {verification.get("reason", "missing_visual_verification")}，'
                                     f'残留 {verification.get("remaining", [])}')
                error.diagnostics = {'account_id': account, 'verification': verification,
                                     'evidence_path': verification.get('screenshot_path')}
                raise error
        else:
            raise RuntimeError(f'微信未读清理达到批次上限：{account}，剩余 {result["remaining_targets"]}')
        results[account] = batches
    return {'status': 'completed', 'accounts': results}
