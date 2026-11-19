"""One engineering round of managed Git maintenance.

The commit service owns repository selection, eligibility, prechecks and local
model generation. This module owns round exclusion and conservative GitHub
pushes. Callers only invoke run_git_maintenance() and inspect needs_attention;
they do not reproduce Git commands, thresholds or exception handling.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import time
import traceback
from typing import Any, Callable
from urllib.parse import urlparse

from filelock import FileLock, Timeout
from sqlmodel import Session

from backend.core.ai.auto_git_commit import (
    create_auto_git_commit_run, get_auto_git_commit_status,
    run_auto_git_commit_worker, select_auto_git_commit_candidates, serialize_auto_git_commit_run,
)
from backend.core.ai.git_commit import resolve_ai_git_commit_runtime_config
from backend.core.services.launcher import run_quiet_tree_safe
from backend.core.settings import get_settings
from backend.db import engine
from backend.models import AutoGitCommitRun, User

PUSH_MIN_COMMITS = 10
# Push includes local hooks, which may scan all reachable history before sending.
# Leave room for that scan to return its diagnostics under normal host load.
PUSH_TIMEOUT_SECONDS = 300


def _redact(value: str) -> str:
    return re.sub(r'(https?://)[^/\s@]+@', r'\1***@', value)


def _git(cwd: str, *args: str, timeout: int = 30) -> str:
    try:
        result = run_quiet_tree_safe(['git', *args], cwd=cwd,
            env={**os.environ, 'GIT_TERMINAL_PROMPT': '0', 'GCM_INTERACTIVE': 'Never'},
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding='utf-8', errors='replace', timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f'git {args[0]} 超过 {timeout} 秒，结果未确认') from exc
    if result.returncode:
        raise RuntimeError(f'git {args[0]}：{_redact((result.stderr or result.stdout).strip())}')
    return result.stdout.strip()


def _github_repository(url: str) -> str:
    if url.startswith('git@github.com:'):
        path = url.split(':', 1)[1]
    else:
        parsed = urlparse(url)
        if parsed.scheme not in {'https', 'ssh'} or parsed.hostname != 'github.com':
            raise ValueError('远端目标不是 GitHub 仓库')
        path = parsed.path.lstrip('/')
    path = path.removesuffix('.git').strip('/')
    if len(path.split('/')) != 2 or not all(path.split('/')):
        raise ValueError('GitHub 仓库路径无效')
    return path.lower()


def _push_plan(cwd: str) -> dict:
    branch = _git(cwd, 'symbolic-ref', '--quiet', '--short', 'HEAD')
    upstream = _git(cwd, 'rev-parse', '--symbolic-full-name', '@{upstream}')
    remote = _git(cwd, 'config', '--get', f'branch.{branch}.remote')
    target = _git(cwd, 'config', '--get', f'branch.{branch}.merge')
    if (remote == '.' or remote.startswith('-') or '\n' in remote
            or not target.startswith('refs/heads/') or '\n' in target):
        raise ValueError('远端或上游分支配置不符合推送条件')
    fetch_urls = _git(cwd, 'remote', 'get-url', '--all', remote).splitlines()
    push_urls = _git(cwd, 'remote', 'get-url', '--push', '--all', remote).splitlines()
    if not fetch_urls or not push_urls:
        raise ValueError('缺少 fetch 或 push URL')
    repositories = {_github_repository(url) for url in fetch_urls + push_urls}
    if len(repositories) != 1:
        raise ValueError('fetch 与 push 未指向同一个 GitHub 仓库')
    return dict(branch=branch, upstream=upstream, remote=remote,
                target_ref=target, github_repo=repositories.pop())


def _counts(cwd: str) -> dict:
    behind, ahead = map(int, _git(cwd, 'rev-list', '--left-right', '--count', '@{upstream}...HEAD').split())
    return dict(behind=behind, ahead=ahead)


def _publication_issues(cwd: str, error: str) -> list[dict]:
    """Describe hook evidence without printing policies or private blob contents."""
    issues = []
    if 'private filename in history' in error:
        issues.append(dict(path=None, issue_type='private_filename_in_history',
            message='历史路径命中本地发布策略', suggestion='审查历史发布策略及命中路径；不绕过 hook 或自动改写历史'))
    prefixes = set(re.findall(r'private blob ([0-9a-f]{12,40})', error))
    if prefixes:
        for line in _git(cwd, 'rev-list', '--objects', 'HEAD', timeout=90).splitlines():
            oid, _, path = line.partition(' ')
            if any(oid.startswith(prefix) for prefix in prefixes):
                issues.append(dict(path=path or None, object=oid, issue_type='private_blob_in_history',
                    message='历史内容命中本地发布策略', suggestion='审查该历史对象，另行确定净化方案；不绕过 hook 或自动改写历史'))
    return issues


def push_git_repository_if_eligible(cwd: str, *, min_commits: int = PUSH_MIN_COMMITS) -> dict:
    """Fetch and push only a verified current GitHub upstream, preserving worktree.

    No force, merge, rebase, reset, new upstream, other branches or tags. A failed
    push is rechecked rather than reported as success. Hook errors stay intact;
    diagnostic errors cannot replace the original failure.
    """
    if min_commits < 1:
        raise ValueError('推送阈值必须为正整数')
    row: dict[str, Any] = dict(cwd=cwd, threshold=min_commits, status='failed')
    attempted = False
    try:
        plan = _push_plan(cwd)
        row.update(plan)
        _git(cwd, 'fetch', '--no-tags', plan['remote'], timeout=90)
        before = _counts(cwd)
        row['before'] = before
        if before['behind']:
            return {**row, 'status': 'blocked', 'reason': '上游有新提交，需单独处理分叉'}
        if before['ahead'] < min_commits:
            return {**row, 'status': 'skipped', 'reason': '未达推送阈值', 'after': before}
        if _push_plan(cwd) != plan:
            raise RuntimeError('检查期间分支、上游或推送目标已改变，停止推送')
        head = _git(cwd, 'rev-parse', 'HEAD')
        row['pushed_head'] = head
        attempted = True
        row['push_output'] = _git(cwd, 'push', '--porcelain', plan['remote'],
                                  'HEAD:' + plan['target_ref'], timeout=PUSH_TIMEOUT_SECONDS)
        lines = _git(cwd, 'ls-remote', '--exit-code', plan['remote'], plan['target_ref'], timeout=90).splitlines()
        if len(lines) != 1 or lines[0].split()[0] != head:
            raise RuntimeError('push 返回后远端 HEAD 未核验为本次提交')
        row['remote_head'] = head
        _git(cwd, 'fetch', '--no-tags', plan['remote'], timeout=90)
        row.update(status='pushed', after=_counts(cwd), local_head_after=_git(cwd, 'rev-parse', 'HEAD'))
    except Exception as exc:
        row['error'] = _redact(str(exc))
        try:
            row['precheck_issues'] = _publication_issues(cwd, row['error'])
        except Exception as diagnostic:
            row['diagnostic_error'] = _redact(str(diagnostic))
        if attempted:
            try:
                _git(cwd, 'fetch', '--no-tags', row['remote'], timeout=90)
                row['after'] = _counts(cwd)
            except Exception as verification:
                row['verification_error'] = _redact(str(verification))
    return row


def get_git_maintenance_status() -> dict:
    """Latest durable round report; contains no credentials or private source text."""
    path = get_settings().data_dir / 'git-maintenance' / 'latest.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'status': 'never_run'}


def summarize_git_maintenance_report(report: dict) -> dict:
    """Compact caller response; full original errors remain in the durable report."""
    summary = {key: report[key] for key in ('status', 'needs_attention', 'run_id', 'reason',
        'error', 'commit_error', 'report_path') if key in report}
    repositories = {}
    for row in ((report.get('commit') or {}).get('result') or {}).get('repos', []):
        item = dict(name=row['name'], commit_status=row['status'])
        if row.get('commit'):
            item['commit_hash'] = row['commit'].get('short_hash')
        for key in ('error_message', 'precheck'):
            if row.get(key):
                item[key] = row[key]
        repositories[row['name']] = item
    for row in report.get('pushes', []):
        item = repositories.setdefault(row['name'], {'name': row['name']})
        item['push_status'] = row['status']
        for key in ('before', 'after', 'reason', 'error', 'precheck_issues', 'verification_error', 'diagnostic_error'):
            if row.get(key):
                item[key] = row[key]
    summary['repos'] = list(repositories.values())
    return summary


def run_git_maintenance(*, trigger_reason: str = 'lingnet_git_maintenance',
                        push_only: bool = False, progress: Callable[[str], None] | None = None) -> dict:
    """Run once and return structured results; only needs_attention requires AI.

    push_only verifies accumulated commits without starting another commit run.
    It retains all push checks and is useful when diagnosing a publication block.
    The cross-process lock covers the complete round; an existing formal commit
    run also causes an immediate skip. Reports overwrite one durable latest file.
    """
    directory = get_settings().data_dir / 'git-maintenance'
    directory.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(directory / 'round.lock'))
    try:
        lock.acquire(timeout=0)
    except Timeout:
        return dict(status='skipped', needs_attention=False, reason='已有 Git 维护轮次在运行')
    emit = progress or (lambda message: None)
    report: dict[str, Any] = dict(status='completed', needs_attention=False, started_at=time.time(),
        trigger_reason=trigger_reason, run_id=None, commit=None, pushes=[])
    try:
        with Session(engine) as session:
            status = get_auto_git_commit_status(session)
            if status.get('active_run'):
                report.update(status='skipped', reason='已有正式自动提交任务', active_run=status['active_run'])
                return report
            candidates = select_auto_git_commit_candidates(session)
            if not push_only:
                try:
                    # A configured paid source is an error, never a fallback.
                    for candidate in candidates:
                        config = resolve_ai_git_commit_runtime_config(session=session,
                            current_user=session.get(User, candidate.user_id), provider=None,
                            base_url=None, api_key=None, model=None)
                        if config[0] != 'ollama':
                            raise ValueError(f'{candidate.name} 提交信息来源不是已授权的本地模型')
                    run = create_auto_git_commit_run(session, trigger_reason=trigger_reason, enqueue=False)
                    report['run_id'] = run.id
                except Exception:
                    report['commit_error'] = _redact(traceback.format_exc())
        if report['run_id']:
            emit('正式提交任务：' + report['run_id'])
            try:
                run_auto_git_commit_worker(engine, report['run_id'], raise_on_failure=True)
            except Exception:
                report['commit_error'] = _redact(traceback.format_exc())
            with Session(engine) as session:
                report['commit'] = serialize_auto_git_commit_run(session.get(AutoGitCommitRun, report['run_id']))
                if (report['commit'] or {}).get('status') not in {'completed', 'skipped', 'failed'}:
                    report.setdefault('commit_error', '正式提交任务未形成可核验的终态')
                candidates = select_auto_git_commit_candidates(session)
        unique = {os.path.normcase(str(Path(c.cwd).resolve())): c for c in candidates}
        for candidate in unique.values():
            emit('核验推送：' + candidate.name)
            report['pushes'].append({'name': candidate.name, **push_git_repository_if_eligible(candidate.cwd)})
        commit_failed = report.get('commit_error') or (report.get('commit') or {}).get('status') == 'failed'
        report['needs_attention'] = bool(commit_failed or any(p['status'] in {'failed', 'blocked'} for p in report['pushes']))
        if report['needs_attention']:
            report['status'] = 'partial'
    except Exception:
        report.update(status='failed', needs_attention=True, error=_redact(traceback.format_exc()))
    finally:
        try:
            report['finished_at'] = time.time()
            path = directory / 'latest.json'
            report['report_path'] = str(path)
            temporary = path.with_suffix('.json.tmp')
            temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            temporary.replace(path)
        finally:
            lock.release()
    return report
