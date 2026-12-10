"""Run Git maintenance in the Local Worker and notify Lingnet on new failures."""
from __future__ import annotations

import hashlib
import json
from typing import Callable
from urllib.parse import quote

from backend.core.maintenance.git_maintenance import (
    get_git_maintenance_status,
    run_git_maintenance,
    summarize_git_maintenance_report,
)
from backend.core.settings import get_settings

JOB_TYPE = 'git.maintenance'
TRIGGER_NAME = 'git-maintenance'
DEFAULT_NOTIFICATION_MESSAGE = (
    '处理 Git 维护报告。读取本轮 latest.json，核验失败原因，'
    '采取不绕过发布检查、不改写历史的修复；无法安全处理时说明原因。'
)
GIT_MAINTENANCE_EVENT_TEMPLATE = '{message}\n\n{reason}'


def _signature(label: str, detail: object) -> str:
    return hashlib.sha256(json.dumps([label, detail], sort_keys=True).encode()).hexdigest()


def _publication_failure(row: dict) -> list[tuple[str, str, str]]:
    return sorted(
        (issue['issue_type'], issue.get('path') or '', issue.get('object') or '')
        for issue in row.get('precheck_issues') or []
    )


def _failures(report: dict) -> dict[str, str]:
    signatures = {}

    def add(label: str, detail: object) -> None:
        signatures[_signature(label, detail)] = label

    commit_rows = ((report.get('commit') or {}).get('result') or {}).get('repos', [])
    for row in commit_rows:
        if row['status'] == 'failed':
            add(f"{row['name']} 提交失败", [row.get('error_message'), row.get('precheck')])
    if report.get('commit_error') and not any(row['status'] == 'failed' for row in commit_rows):
        add('提交流程异常', str(report['commit_error']).strip().splitlines()[-1])
    for row in report.get('pushes', []):
        if row['status'] not in {'failed', 'blocked'}:
            continue
        issues = _publication_failure(row)
        add(f"{row['name']} 推送受阻", issues or (row.get('error') or row.get('reason')))
    if report.get('error'):
        add('维护流程异常', str(report['error']).strip().splitlines()[-1])
    if report.get('needs_attention') and not signatures:
        add('维护报告需要处理', report.get('status'))
    return signatures


def _ensure_git_maintenance_rule(client, endpoint: str, config: dict, rule: dict | None) -> dict:
    """Restore a missing event rule from the durable notification target.

    Older workspaces kept the session and owner separately from the trigger
    rule. A migration could therefore leave the session intact while silently
    losing the event subscription. Recreate only that missing rule; existing
    user configuration is never overwritten here.
    """
    if rule is not None:
        return rule
    ai = str(config.get('ai') or 'codex').strip()
    session_id = str(config.get('session_id') or '').strip()
    if not session_id:
        raise RuntimeError('Git 维护会话须配置为启用的事件规则，notification.json 缺少 session_id')
    body = {
        'label': str(config.get('label') or 'Git 维护'),
        'message': str(config.get('message') or DEFAULT_NOTIFICATION_MESSAGE),
        'event_template': GIT_MAINTENANCE_EVENT_TEMPLATE,
        'enabled': True,
        'schedule': {'kind': 'event'},
    }
    path = 'sessions/{ai}/{sid}/triggers/{name}'.format(
        ai=quote(ai, safe=''), sid=quote(session_id, safe=''), name=quote(TRIGGER_NAME, safe=''))
    response = client.put(endpoint + path, json=body)
    response.raise_for_status()
    created = response.json()
    if not isinstance(created, dict) or created.get('name') != TRIGGER_NAME:
        raise RuntimeError('灵网未返回 Git 维护事件规则')
    return created


def _wake_git_maintenance(reason: str) -> None:
    import httpx
    from backend.core.access.auth import create_local_owner_session
    from backend.core.runtime.lingnet_service import MOUNT, ORIGIN

    data = get_settings().data_dir
    config_path = data / 'git-maintenance' / 'notification.json'
    config = json.loads(config_path.read_text(encoding='utf-8')) if config_path.exists() else {}
    grant = create_local_owner_session(username=config.get('owner_username'), expires_minutes=5)
    headers = {'Authorization': 'Bearer ' + grant['access_token']}
    endpoint = ORIGIN + MOUNT + '/api/'
    with httpx.Client(headers=headers, timeout=10, trust_env=False) as client:
        response = client.get(endpoint + 'session-triggers')
        response.raise_for_status()
        rule = next((rule for rule in response.json() if rule['name'] == TRIGGER_NAME), None)
        rule = _ensure_git_maintenance_rule(client, endpoint, config, rule)
        if not rule['enabled'] or rule['schedule']['kind'] != 'event':
            raise RuntimeError('Git 维护会话须配置为启用的事件规则')
        session = 'sessions/{ai}/{sid}'.format(ai=quote(rule['ai'], safe=''), sid=quote(rule['session_id'], safe=''))
        response = client.post(f'{endpoint}{session}/triggers/{TRIGGER_NAME}/wake', json={'reason': reason})
        response.raise_for_status()
        if response.json().get('state') not in {'queued', 'already_queued'}:
            raise RuntimeError('灵网未接收 Git 维护事件')


def run_scheduled_git_maintenance(*, progress: Callable[[str], None] | None = None) -> dict:
    """Save each round and deduplicate alerts by fault, independent of commit count.

    This entry runs under the Local Job resource lock. On migration the last
    publication block has already been reported by the old Lingnet timer.
    """
    directory = get_settings().data_dir / 'git-maintenance'
    directory.mkdir(parents=True, exist_ok=True)
    state_path = directory / 'scheduled-alerts.json'

    def save(keys: set[str], publication: dict[str, str]) -> None:
        temporary = state_path.with_suffix('.tmp')
        temporary.write_text(json.dumps(dict(active=sorted(keys), publication=publication)), encoding='utf-8')
        temporary.replace(state_path)

    previous = get_git_maintenance_status()
    if state_path.exists():
        state = json.loads(state_path.read_text(encoding='utf-8'))
        delivered = set(state if isinstance(state, list) else state['active'])
        publication = {} if isinstance(state, list) else state['publication']
    else:
        publication_blocks = [
            row for row in previous.get('pushes', []) if row.get('precheck_issues')
        ]
        delivered = set(_failures({'pushes': publication_blocks}))
        publication = {}
    # Recover known publication evidence when upgrading the old flat state.
    for row in previous.get('pushes', []):
        issues = _publication_failure(row)
        if issues:
            key = _signature(f"{row['name']} 推送受阻", issues)
            if key in delivered:
                publication.setdefault(row['name'], key)
    save(delivered, publication)

    report = run_git_maintenance(trigger_reason='scheduled_git_maintenance', progress=progress)
    summary = summarize_git_maintenance_report(report)
    if report['status'] == 'skipped':
        return {**summary, 'alert': 'skipped'}
    current = _failures(report)
    pending = current.keys() - delivered - set(publication.values())
    if pending:
        labels = '、'.join(sorted({current[key] for key in pending}))
        _wake_git_maintenance(f"{labels}。读取本轮报告 {report['report_path']}。")
    for row in report.get('pushes', []):
        issues = _publication_failure(row)
        if issues:
            publication[row['name']] = _signature(f"{row['name']} 推送受阻", issues)
        elif row['status'] == 'pushed' or (row['status'] == 'skipped' and row.get('after', {}).get('ahead') == 0):
            publication.pop(row['name'], None)
    save(set(current), publication)
    return {**summary, 'alert': 'queued' if pending else 'unchanged' if current else 'none'}
