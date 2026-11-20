"""Half-hour delivery audit with bounded, evidence-preserving recovery.

Packing is judged by completed archive receipts and partial-file growth, not
heartbeat alone. Upload progress comes from the official client's visible own
domain rows. Desktop/account contention defers that probe; it is not a fault.
Only a dead/failed worker with unambiguous transfer receipts is restarted.
Uncertain submissions, changed source content and persistent stalls fail this
short job so Scheduler's configured Codex maintenance escalation can diagnose
the first scene. Nothing resets acceptance, overwrites remote files or uses
the client's global resume/delete controls.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from filelock import FileLock

from .delivery_export import read_json, write_json

TASK_KEY = 'skilldep_delivery_watch'
JOB_TYPE = 'skilldep.delivery-watch'
STALL_SECONDS = 30 * 60
SUBMITTED = {'submitted', 'already_submitted', 'remote_present', 'already_remote_present'}


def transfer_progress(texts: list[str], domains: list[str]) -> dict:
    """Keep exact own domain names and rounded byte ratios; speed is diagnostic only."""
    rows = {}
    ratio = re.compile(r'\d+(?:\.\d+)?\s*(?:[KMGT]?B)\s*/\s*\d+(?:\.\d+)?\s*(?:[KMGT]?B)', re.I)
    # OCR reads the client's underscores as spaces. Accept only a unique
    # canonical name after that substitution; never guess between collisions.
    keys: dict[str, list[str]] = {}
    for domain in domains:
        keys.setdefault(re.sub(r'[\s_]', '', domain), []).append(domain)
    for i, text in enumerate(texts):
        candidates = keys.get(re.sub(r'[\s_]', '', text), [])
        if len(candidates) != 1:
            continue
        tail = texts[i+1:i+5]
        rows[candidates[0]] = {'bytes_label': next((ratio.search(t).group() for t in tail if ratio.search(t)), None),
                      'queued': any('正在排队' in t for t in tail),
                      'paused': any('已暂停' in t for t in tail),
                      'failure': any(any(k in t for k in ('上传失败', '上传出错', '文件不存在')) for t in tail)}
    return {'status': 'observed', 'rows': rows,
            # A queued batch can legitimately wait behind an earlier upload.
            # Its progress clock follows visible preceding byte growth, not speed.
            'queue_bytes': [m.group() for t in texts if (m := ratio.search(t))]
                if any(r['queued'] for r in rows.values()) else [],
            'speed_label': next((t for t in texts if '当前进度' in t and '/S' in t.upper()), None),
            'scope': 'visible_own_upload_rows'}


def probe_transfers(domains: list[str]) -> dict:
    """One leased official-client observation. Never pause/resubmit any transfer."""
    from backend.core.baidu_netdisk.automation import NetdiskAutomation, AutomationFailure
    from backend.core.baidu_netdisk.automation_config import load_automation_config
    cli = [sys.executable, 'scripts/runtime/resource_lease.py']
    flags = {'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0)}
    lease = subprocess.run([*cli, 'acquire', '--owner', 'skilldep-delivery-watch'],
                           capture_output=True, text=True, encoding='utf-8', **flags)
    if lease.returncode:
        return {'status': 'deferred', 'reason': 'desktop_busy'}
    token = json.loads(lease.stdout)['token']
    try:
        service = NetdiskAutomation(load_automation_config())
        # Remote verification briefly owns the same account. A fail-fast probe
        # can repeatedly collide with it on the fixed half-hour cadence.
        with service.native('skilldep-delivery-watch', lease_token=token, account_wait_seconds=30) as session:
            session.client.prepare_window('main')
            main, screen = session.client.observe_transfers()
            if not any(re.match(r'^上传中(?:[（(]|$)', t) for t in screen.texts()):
                session.action('transfer-list', 'upload-nav', discovery=True)
                main, screen = session.client.observe_transfers()
            return transfer_progress(screen.texts(), domains)
    except AutomationFailure as exc:
        receipt = exc.receipt
        if receipt.get('operation') == 'native_open' and receipt.get('error_type') in {'NativeAccountBusy', 'LeaseError'}:
            return {'status': 'deferred', 'reason': 'account_busy'}
        return {'status': 'failed', 'receipt': receipt}
    except Exception as exc:
        return {'status': 'failed', 'error_type': type(exc).__name__,
                'code': getattr(exc, 'code', 'transfer_observation_failed')}
    finally:
        subprocess.run([*cli, 'release', '--token', token], capture_output=True, check=True, **flags)


def classify(snapshot: dict, previous: dict, now: float) -> dict:
    """Advance clocks only on real build/transfer changes; bounded probes may defer."""
    build = snapshot['build_signature']
    build_advanced = not previous or build != previous.get('build_signature')
    build_at = now if build_advanced else previous.get('build_progress_at', now)
    old_probe = previous.get('transfer', {})
    probe = snapshot['transfer']
    advanced = probe.get('status') == 'observed' and (
        old_probe.get('status') != 'observed' or probe.get('rows') != old_probe.get('rows')
        or (any(r.get('queued') for r in probe.get('rows', {}).values())
            and probe.get('queue_bytes') != old_probe.get('queue_bytes')))
    transfer_at = now if advanced else previous.get('transfer_progress_at', now)
    verification = snapshot.get('verification_signature')
    verify_advanced = verification != previous.get('verification_signature')
    verify_at = now if (verify_advanced or previous.get('stage') not in {'verifying', 'transmitting'}) else previous.get('verification_progress_at', now)
    faults = []
    if snapshot['job_status'] in {'queued', 'running'}:
        if now - snapshot.get('heartbeat_at', now) > 300:
            faults.append('交付 Worker 超过5分钟没有心跳')
        if snapshot['stage'] == 'building' and now-build_at >= STALL_SECONDS:
            faults.append('压缩输出连续30分钟没有实际增长')
    if probe.get('status') == 'failed':
        faults.append('官方客户端观察失败，需要维护窗口或浏览器状态')
    if probe.get('status') == 'observed':
        own = probe.get('rows', {})
        if any(r.get('paused') or r.get('failure') for r in own.values()):
            faults.append('本批上传任务出现暂停或失败')
        if own and now-transfer_at >= STALL_SECONDS:
            faults.append('本批可见上传任务连续30分钟没有字节进展')
        if (snapshot['stage'] in {'verifying', 'transmitting'} and not own
                and now-verify_at >= STALL_SECONDS):
            faults.append('上传队列已空，但远端完整性核对连续30分钟没有进展')
    return {'build_progress_at': build_at, 'transfer_progress_at': transfer_at,
            'verification_progress_at': verify_at,
            'build_advanced': build_advanced, 'transfer_advanced': advanced, 'faults': faults}


def quarantine_partials(output: Path, state: Path, run_id: str) -> list[str]:
    """Move only this stopped build's partial ZIPs outside its upload tree; keep evidence.

    PowerShell owns resolution, boundary checks and nonrecursive moves end to
    end. Final archives, receipts and accepted originals are never moved.
    Caller must hold the delivery run.lock and prove its worker is terminal.
    """
    files = list(output.rglob('*.zip.partial')) if output.exists() else []
    if not files:
        return []
    target = output.parent/'interrupted'/run_id
    request = state/'watch'/'quarantine-request.json'
    write_json(request, {'output': str(output.resolve()), 'target': str(target.resolve()),
                         'files': [str(p.resolve()) for p in files]})
    # Paths are read as structured JSON, never interpolated into shell code.
    script = r'''
param([string]$RequestFile)
$req = Get-Content -LiteralPath $RequestFile -Raw -Encoding utf8 | ConvertFrom-Json
$outRoot = [IO.Path]::GetFullPath($req.output).TrimEnd('\')
$targetRoot = [IO.Path]::GetFullPath($req.target).TrimEnd('\')
$allowedParent = [IO.Directory]::GetParent($outRoot).FullName
if (-not $targetRoot.StartsWith(($allowedParent+'\interrupted\'), [StringComparison]::OrdinalIgnoreCase)) { throw 'Invalid quarantine root' }
foreach ($sourceName in $req.files) {
 $sourcePath = [IO.Path]::GetFullPath($sourceName)
 if (-not $sourcePath.StartsWith(($outRoot+'\'), [StringComparison]::OrdinalIgnoreCase) -or -not $sourcePath.EndsWith('.zip.partial')) { throw 'Invalid partial path' }
 $item = Get-Item -LiteralPath $sourcePath
 if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Not a plain partial file' }
 $relative = $sourcePath.Substring($outRoot.Length+1)
 $destination = [IO.Path]::GetFullPath([IO.Path]::Combine($targetRoot,$relative))
 if (-not $destination.StartsWith(($targetRoot+'\'), [StringComparison]::OrdinalIgnoreCase)) { throw 'Invalid destination' }
 if (Test-Path -LiteralPath $destination) { throw 'Quarantine destination exists' }
 New-Item -ItemType Directory -Force -Path ([IO.Path]::GetDirectoryName($destination)) | Out-Null
 Move-Item -LiteralPath $sourcePath -Destination $destination
}
'''
    script_path = state/'watch'/'quarantine.ps1'
    script_path.write_text(script, encoding='utf-8-sig')
    subprocess.run(['pwsh', '-NoProfile', '-File', str(script_path), '-RequestFile', str(request)],
                   check=True, capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return [str(p.relative_to(output)) for p in files]


def run_check(*, data_dir: Path | None = None, observe=probe_transfers) -> dict:
    """Audit every frozen delivery plan, recover an unambiguously stopped worker once.

    Unexpected/stalled/data-integrity failures raise with durable evidence for
    Scheduler's maintenance escalation. Explicit user cancellations stay stopped.
    """
    from backend.core.settings import get_settings
    from backend.core.jobs.local_runtime import list_local_job_runs, submit_local_job_once
    root = data_dir or get_settings().data_dir
    results, faults = [], []
    for plan_path in sorted((root/'skilldep-delivery').glob('*/plan.json')):
        state = plan_path.parent
        with FileLock(str(state/'watch.lock'), timeout=0):
            plan = read_json(plan_path); output = Path(plan['output'])
            status = read_json(state/'status.json') if (state/'status.json').exists() else {}
            previous = read_json(state/'watch/latest.json') if (state/'watch/latest.json').exists() else {}
            jobs = [j for j in list_local_job_runs(job_type='skilldep.delivery-export', limit=100)
                    if Path(j.input_json.get('state', '')).resolve() == state.resolve()]
            job = jobs[0] if jobs else None
            now = time.time()
            if job and job.status == 'succeeded' and status.get('stage') == 'verified':
                current = {'at': now, 'state': str(state), 'complete': True, 'job_id': job.id,
                           'materials': status.get('built_materials'), 'archives': status.get('built_archives')}
                write_json(state/'watch/latest.json', current); results.append(current); continue
            partials = [(p.relative_to(output).as_posix(), p.stat().st_size, p.stat().st_mtime_ns)
                        for p in output.rglob('*.zip.partial')] if output.exists() else []
            transfer = observe(list(status.get('domains', {})))
            current = {'at': now, 'state': str(state), 'complete': False, 'job_id': job.id if job else None,
                       'job_status': job.status if job else 'missing', 'stage': status.get('stage'),
                       'heartbeat_at': (job.heartbeat_at or job.queued_at) if job else now,
                       'materials': status.get('built_materials', 0), 'archives': status.get('built_archives', 0),
                       'submitted_domains': sum(bool(d.get('submission')) for d in status.get('domains', {}).values()),
                       'build_signature': [status.get('built_archives', 0), partials], 'transfer': transfer}
            verified = dict(previous.get('verified_matches', {}))
            match = re.match(r'(.+) 远端核对 (\d+)/(\d+)', status.get('message', ''))
            if match and int(match[2]):
                verified[match[1]] = max(verified.get(match[1], 0), int(match[2]))
            current['verified_matches'] = verified
            current['verification_signature'] = [
                sorted(name for name, d in status.get('domains', {}).items() if d.get('verified')), verified]
            # JSON round trips turn tuples into lists; compare a canonical shape.
            current['build_signature'] = json.loads(json.dumps(current['build_signature']))
            current.update(classify(current, previous, now))
            if job and job.status == 'cancelled':
                current['action'] = 'respect_user_cancellation'
            elif not job or job.status in {'failed', 'interrupted'}:
                error = job.error_message or '' if job else ''
                uncertain = [name for name, d in status.get('domains', {}).items()
                             if d.get('submission') and d['submission']['status'] not in SUBMITTED | {'not_submitted'}]
                unsafe = any(s in error.lower() for s in ('source differs', 'archive changed', 'unsafe', 'source missing', 'source_not'))
                if uncertain or unsafe:
                    current['faults'].append(f'不能机械重启：上传结果不确定或正文校验异常；{error}')
                elif previous.get('restart_error') == error and previous.get('restarted_job_id') == current['job_id']:
                    current['faults'].append(f'续跑后同一故障再次发生，需要维护根因：{error}')
                else:
                    with FileLock(str(state/'run.lock'), timeout=0):
                        current['quarantined'] = quarantine_partials(output, state, job.id if job else 'missing-worker')
                    new, created = submit_local_job_once(job_type='skilldep.delivery-export', payload={'state': str(state)},
                        user_id=job.user_id if job else None, dedup_key='skilldep-delivery-'+state.name)
                    current.update(action='restarted' if created else 'already_running', restarted_job_id=new.id, restart_error=error)
            else:
                current['action'] = 'healthy' if not current['faults'] else 'needs_maintenance'
            write_json(state/'watch/latest.json', current)
            with (state/'watch/checks.jsonl').open('a', encoding='utf-8') as f:
                f.write(json.dumps(current, ensure_ascii=False)+'\n')
            results.append(current); faults.extend(current['faults'])
    summary = {'checked_at': time.time(), 'deliveries': results,
               'complete': bool(results) and all(r.get('complete') for r in results)}
    write_json(root/'skilldep-delivery/watch-latest.json', summary)
    if faults:
        raise RuntimeError('SkillDep 交付巡检需要维护：'+'；'.join(faults)+f'。证据：{root / "skilldep-delivery/watch-latest.json"}')
    return summary
