"""Half-hour progress audit and queue nudges; fixed program, no model or agent.

Snapshots record per-material bytes and content-cache growth, so a live process
alone never counts as progress. Queue providers own locks, retry budgets and
accepted-material protection. This audit never resets failure/access limits.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
import json
from pathlib import Path

from filelock import FileLock

TASK_KEY = 'skilldep_maintenance'
JOB_TYPE = 'skilldep.maintenance'


def progress_delta(previous: dict, current: dict) -> dict:
    """Compare stable material IDs, excluding removed bytes from gained bytes."""
    old = previous.get('materials', {})
    gained = {mid: row['have_bytes'] - old.get(mid, {}).get('have_bytes', row['have_bytes'])
              for mid, row in current['materials'].items()
              if row['have_bytes'] > old.get(mid, {}).get('have_bytes', row['have_bytes'])}
    organized = [mid for mid, row in current['materials'].items()
                 if row['organized'] and mid in old and not old[mid].get('organized')]
    return {'baseline': not bool(previous), 'download_bytes_gained': sum(gained.values()),
            'growing_materials': gained, 'newly_organized': organized,
            'new_content_judgments': max(0, current['content_judgments'] - previous.get(
                'content_judgments', current['content_judgments']))}


def run_check(*, hub=None, data_dir: Path | None = None) -> dict:
    """Persist an audit and ensure both queues have an active job.

    The half-hour scheduler invokes this short job independently from long
    finalizers. Stalled progress is reported after 90 minutes, allowing slow
    downloads and the bounded 60-call content batches time to finish.
    """
    from backend.core.settings import get_settings
    from backend.core.jobs.local_runtime import find_active_local_job_run, submit_local_job
    from .codehub import CodeHubSkillDep
    root = data_dir or get_settings().data_dir
    audit = root / 'skilldep-maintenance'
    audit.mkdir(parents=True, exist_ok=True)
    with FileLock(str(audit / 'check.lock'), timeout=0):
        path = audit / 'latest.json'
        previous = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        progress = (hub or CodeHubSkillDep(timeout=20, retries=2)).progress()
        now = datetime.now().astimezone()
        cache = root / 'skilldep-content-api' / 'cache'
        cached = list(cache.glob('*.json'))
        current = {'at': now.isoformat(timespec='seconds'),
                   'stages': dict(Counter(row.get('stage') for row in progress.values())),
                   'materials': {mid: {'have_bytes': int(row.get('have_bytes') or 0),
                                       'organized': bool(row.get('organized'))}
                                 for mid, row in progress.items()},
                   'content_judgments': len(cached)}
        delta = progress_delta(previous, current)
        alerts = []
        for lane, advancing, pending in (
            ('download', delta['download_bytes_gained'], current['stages'].get('downloading')),
            ('organize', delta['new_content_judgments'] or delta['newly_organized'],
             current['stages'].get('organize')),
        ):
            key = f'{lane}_last_progress_at'
            current[key] = (current['at'] if advancing or not previous or not pending
                            else previous.get(key, previous['at']))
            if pending and (now - datetime.fromisoformat(current[key])).total_seconds() >= 5400:
                alerts.append(f'{lane}: 90 分钟未检测到实际增量')
        state_path = root / 'skilldep-resume' / 'state.json'
        state = json.loads(state_path.read_text(encoding='utf-8')) if state_path.exists() else {}
        blocked = [mid for mid, st in state.get('materials', {}).items()
                   if st.get('failures', 0) >= 3 and mid in progress
                   and progress[mid].get('stage') == 'downloading']
        actions = []
        from .resume_queue import load_config
        (root / 'skilldep-resume').mkdir(parents=True, exist_ok=True)
        downloads_closed = load_config(root / 'skilldep-resume').get('closed', False)
        current['downloads_closed'] = downloads_closed
        for job_type in (('skilldep.auto-finalize',) if downloads_closed else
                         ('skilldep.resume', 'skilldep.auto-finalize')):
            active = find_active_local_job_run(job_type)
            run = active or submit_local_job(job_type=job_type, payload={})
            actions.append({'job_type': job_type, 'job_id': run.id,
                            'action': 'already_active' if active else 'submitted'})
        current.update(delta=delta, alerts=alerts, retry_limit_materials=blocked, actions=actions)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding='utf-8')
        tmp.replace(path)
        result = {k: v for k, v in current.items() if k != 'materials'}
        with (audit / 'checks.jsonl').open('a', encoding='utf-8') as fh:
            fh.write(json.dumps(result, ensure_ascii=False) + '\n')
        return result
