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


def _wake_git_maintenance(reason: str) -> None:
    import httpx
    from backend.core.access.auth import create_local_owner_session
    from backend.core.runtime.lingnet_service import BASE, runtime_health
    from backend.core.runtime.lingnet_cutover import read_takeover_selection
    from backend.core.runtime.lingnet2_service import CANDIDATE_ORIGIN, MOUNT, ORIGIN, release_mode

    data = get_settings().data_dir
    mode, selection = release_mode(), read_takeover_selection(data)
    legacy = (BASE + '/api/lingnet/admin/', 'chat/{ai}/sessions/{sid}')
    native_path = 'sessions/{ai}/{sid}'
    if selection:
        if mode != 'primary' or selection['state'] != 'live':
            raise RuntimeError('灵网正在切换，Git 维护事件仍待派发')
        endpoints = ((CANDIDATE_ORIGIN + MOUNT + '/api/', native_path),)
    elif mode == 'primary':
        # The original rule can still belong to legacy while the native slot is a preview.
        endpoints = ((ORIGIN + MOUNT + '/api/', native_path), legacy)
    else:
        endpoints = (legacy,)
    config_path = data / 'git-maintenance' / 'notification.json'
    config = json.loads(config_path.read_text(encoding='utf-8')) if config_path.exists() else {}
    grant = create_local_owner_session(username=config.get('owner_username'), expires_minutes=5)
    headers = {'Authorization': 'Bearer ' + grant['access_token']}
    with httpx.Client(headers=headers, timeout=10, trust_env=False) as client:
        for endpoint, path in endpoints:
            if endpoint == legacy[0] and not runtime_health(require_identity=True):
                raise RuntimeError('本机灵网维护入口未就绪')
            response = client.get(endpoint + 'session-triggers')
            response.raise_for_status()
            rule = next((rule for rule in response.json() if rule['name'] == TRIGGER_NAME), None)
            if rule is None:
                continue
            if not rule['enabled'] or rule['schedule']['kind'] != 'event':
                break
            if release_mode() != mode or read_takeover_selection(data) != selection:
                raise RuntimeError('灵网正在切换，Git 维护事件仍待派发')
            session = path.format(ai=quote(rule['ai'], safe=''), sid=quote(rule['session_id'], safe=''))
            response = client.post(f'{endpoint}{session}/triggers/{TRIGGER_NAME}/wake', json={'reason': reason})
            response.raise_for_status()
            if response.json().get('state') not in {'queued', 'already_queued'}:
                raise RuntimeError('灵网未接收 Git 维护事件')
            return
        raise RuntimeError('Git 维护会话须配置为启用的事件规则')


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
