"""Persistent idle OCR auditing for playable video resources.

OCR is mandatory after either ASR or a platform transcript becomes available.
Raw speech recognition is never overwritten. Stable burned-in cues may publish a
base-bound corrected derivative; uncertain evidence stays visible for review.
The queue is path ordered, checkpointed per sample group and resource-aware.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
from pathlib import Path

from filelock import FileLock

from backend.core.video.chan_transcription import CHAN_ROOT, idle_resources
from backend.core.video.study import list_studies, study_directory, study_media_path
from backend.core.video.bilibili_import import write_asset
from backend.core.video.library import GROUPS, study_group
from backend.core.video.ocr import (
    publish_ocr_correction,
    reconcile_burned_subtitles,
    scan_burned_subtitles,
    subtitle_track,
)

TASK_KEY = 'video_study_ocr'
ALGORITHM = 'burned-cue-reconcile-v1'
CHECKED_STATUSES = frozenset({'corrected', 'no-burned-subtitles', 'review-required',
                              'reviewed-preserved', 'user-revision-preserved'})


def _read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return default


def _source_signature(video_id: str, directory: Path, media_path: Path | None) -> dict:
    subtitle_path = directory / 'subtitles.json'
    stat = media_path.stat() if media_path else None
    result = {
        'video_id': video_id,
        'video_size': stat.st_size if stat else None,
        'video_mtime_ns': stat.st_mtime_ns if stat else None,
        'subtitle_sha256': hashlib.sha256(subtitle_path.read_bytes()).hexdigest(),
        'algorithm': ALGORITHM,
    }
    if media_path is None:
        media = _read_json(directory / 'media.json', {}) or {}
        result['remote_source'] = {'provider': 'bilibili', 'cid': media.get('cid')}
    return result


def _natural_key(value: str):
    return tuple((1, int(part)) if part.isdigit() else (0, part.casefold())
                 for part in re.split(r'(\d+)', value))


def _row_path_label(video_id: str, title: str, media_path: Path | None) -> str:
    if video_id.startswith('local-') and media_path is not None:
        try:
            return media_path.relative_to(CHAN_ROOT).as_posix()
        except ValueError:
            return str(media_path)
    return title


def ocr_candidate_rows(group: str | None = None) -> list[dict]:
    """Project every playable transcript-bearing video into one durable audit queue."""
    if group is not None and group not in GROUPS:
        raise ValueError('分组不存在')
    rows = []
    for item in list_studies():
        item_group = study_group(item['id'])
        if group is not None and item_group != group:
            continue
        directory = study_directory(item['id'])
        subtitle_path = directory / 'subtitles.json'
        if not subtitle_path.exists():
            continue
        try:
            media_path = study_media_path(item['id'])
        except FileNotFoundError:
            if not item['id'].startswith('BV'):
                continue
            media_path = None  # Signed playback URLs resolve only in the worker.
        except ValueError:
            continue
        signature = _source_signature(item['id'], directory, media_path)
        stored = _read_json(directory / 'ocr-status.json', {}) or {}
        reviewed = _read_json(directory / 'reviewed-subtitles.json', {}) or {}
        reviewed_current = bool(reviewed.get('segments')) and \
            reviewed.get('base_sha256') == signature.get('subtitle_sha256')
        same_source = stored.get('source_signature') == signature
        status = ('reviewed-preserved' if reviewed_current else
                  stored.get('status', 'pending') if same_source else 'pending')
        observations = _read_json(directory / 'ocr-observations-gated.json', {}) or {}
        total_frames = int(observations.get('total_frames') or
                           stored.get('total_frames') or math.ceil(item['duration'] * 2))
        sampled_frames = min(total_frames, len(observations.get('observations', [])))
        attempts = int(stored.get('attempts', 0)) if same_source else 0
        retry_at = float(stored.get('retry_at', 0)) if same_source else 0
        if status == 'failed' and attempts < 3 and retry_at <= time.time():
            status = 'pending'
        if reviewed_current or status in CHECKED_STATUSES and same_source:
            lifecycle = 'checked'
        elif status == 'failed' and attempts >= 3:
            lifecycle = 'failed'
        elif status == 'failed' and retry_at > time.time():
            lifecycle = 'retry'
        else:
            lifecycle = 'pending'
        rows.append({
            **item,
            'group': item_group,
            'media_source': 'local' if media_path else 'bilibili-stream',
            'path': _row_path_label(item['id'], item['title'], media_path),
            'status': status,
            'lifecycle': lifecycle,
            'sampled_frames': sampled_frames,
            'total_frames': total_frames,
            'ocr_frames': int(observations.get('ocr_frames', 0)),
            'attempts': attempts,
            'retry_at': retry_at,
            'source_signature': signature,
        })
    rows.sort(key=lambda row: (row['group'] != 'bilibili', _natural_key(row['path'])))
    return rows


def ocr_progress(group: str | None = None) -> dict:
    rows = ocr_candidate_rows(group)
    pending = [row for row in rows if row['lifecycle'] == 'pending']
    current = pending[0] if pending else None
    return {
        'group': group or 'all',
        'order': 'B 站待校对视频优先，其余按真实路径和文件名自然顺序扫描',
        'total': len(rows),
        'checked': sum(row['lifecycle'] == 'checked' for row in rows),
        'subtitle_ready_ids': [row['id'] for row in rows
                               if row['lifecycle'] == 'checked' and row['status'] != 'review-required'],
        'corrected': sum(row['status'] == 'corrected' for row in rows),
        'no_burned_subtitles': sum(row['status'] == 'no-burned-subtitles' for row in rows),
        'review_required': sum(row['status'] == 'review-required' for row in rows),
        'failed': sum(row['lifecycle'] == 'failed' for row in rows),
        'retry': sum(row['lifecycle'] == 'retry' for row in rows),
        'pending': len(pending),
        'sampled_frames': sum(row['sampled_frames'] for row in rows),
        'total_frames': sum(row['total_frames'] for row in rows),
        'ocr_frames': sum(row['ocr_frames'] for row in rows),
        'current': current,
    }


def _write_status(directory: Path, signature: dict, status: str, **values) -> dict:
    previous = _read_json(directory / 'ocr-status.json', {}) or {}
    attempts = int(values.pop('attempts', previous.get('attempts', 0)))
    data = {
        **previous,
        **values,
        'version': 1,
        'algorithm': ALGORITHM,
        'source_signature': signature,
        'status': status,
        'attempts': attempts,
        'updated_at': time.time(),
    }
    write_asset(directory, 'ocr-status', data)
    return data


def audit_completed_ocr(video_id: str, signature: dict, observations: dict) -> dict:
    """Classify a finished scan and publish only corrections that pass all gates."""
    directory = study_directory(video_id)
    raw = _read_json(directory / 'subtitles.json', {}) or {}
    media = _read_json(directory / 'media.json', {}) or {}
    fps = float(observations.get('fps', 2))
    rows = observations.get('observations', [])
    track = subtitle_track(rows, fps)
    text_chars = sum(len(re.sub(r'\s+', '', cue['text'])) for cue in track)
    # Short clips may contain only one burned cue. Absence of any recognized
    # course text is the only condition that proves the band has no subtitles.
    if not track or text_chars == 0:
        return _write_status(
            directory, signature, 'no-burned-subtitles',
            cues=len(track), text_chars=text_chars,
            sampled_frames=len(rows), total_frames=observations.get('total_frames'),
            ocr_frames=observations.get('ocr_frames', 0),
        )
    candidate, metrics = reconcile_burned_subtitles(
        raw, rows, fps=fps, duration=float(media['duration']))
    candidate['base_sha256'] = hashlib.sha256((directory / 'subtitles.json').read_bytes()).hexdigest()
    write_asset(directory, 'ocr-candidate-subtitles', candidate)
    diffs = [
        {'index': index, 'start': segment['start'], 'end': segment['end'],
         'before': raw.get('segments', [])[index].get('text', ''), 'after': segment.get('text', '')}
        for index, segment in enumerate(candidate.get('segments', []))
        if raw.get('segments', [])[index].get('text', '') != segment.get('text', '')
    ]
    write_asset(directory, 'ocr-review-diffs', {'algorithm': ALGORITHM, 'metrics': metrics, 'items': diffs})
    if (directory / 'reviewed-subtitles.json').exists():
        status = 'reviewed-preserved'
    elif metrics.get('auto_publish'):
        published = publish_ocr_correction(video_id, candidate, metrics)
        status = published['status']
    else:
        status = 'review-required'
    return _write_status(
        directory, signature, status, metrics=metrics, cues=len(track),
        text_chars=text_chars, sampled_frames=len(rows),
        total_frames=observations.get('total_frames'), ocr_frames=observations.get('ocr_frames', 0),
        attempts=0, retry_at=0, error='',
    )


def run_video_study_ocr_slice(*, budget_seconds: float = 45) -> dict:
    """Scan the first missing transcript video for a bounded idle slice."""
    from backend.core.jobs.local_runtime import find_active_local_job_run
    if not idle_resources() or find_active_local_job_run(
            'video_study_subtitles', 'video_study_import', 'video_study_timing',
            'chan_transcription') is not None:
        return {'status': 'deferred', 'reason': 'resources-busy'}
    progress = ocr_progress()
    current = progress.get('current')
    if current is None:
        return {'status': 'idle', 'remaining': 0}
    try:
        import psutil
    except ImportError:
        psutil = None
    if psutil is not None:
        try:
            psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        except (AttributeError, OSError, psutil.Error):
            pass
    video_id = current['id']
    directory = study_directory(video_id)
    signature = current['source_signature']
    with FileLock(str(directory / 'ocr-audit.lock'), timeout=1):
        previous = _read_json(directory / 'ocr-status.json', {}) or {}
        attempts = int(previous.get('attempts', 0)) if previous.get('source_signature') == signature else 0
        if attempts >= 3:
            return {'status': 'failed', 'reason': 'retry-limit', 'video_id': video_id}
        _write_status(directory, signature, 'scanning', attempts=attempts, error='', retry_at=0,
                      video_id=video_id, started_at=time.time())
        try:
            observations = scan_burned_subtitles(
                video_id, fps=2, skip_unchanged=True, budget_seconds=budget_seconds,
                should_pause=lambda: not idle_resources(),
                progress=lambda message: None,
            )
            sampled = len(observations.get('observations', []))
            total = int(observations.get('total_frames', current['total_frames']))
            if not observations.get('complete') or sampled < total:
                _write_status(
                    directory, signature, 'pending', attempts=attempts,
                    sampled_frames=sampled, total_frames=total,
                    ocr_frames=observations.get('ocr_frames', 0),
                    error='', retry_at=0,
                )
                return {'status': 'yielded', 'video_id': video_id,
                        'sampled_frames': sampled, 'total_frames': total,
                        'remaining': progress['pending']}
            status = audit_completed_ocr(video_id, signature, observations)
            return {'status': status['status'], 'video_id': video_id,
                    'metrics': status.get('metrics'), 'remaining': max(0, progress['pending'] - 1)}
        except Exception as exc:
            attempts += 1
            _write_status(
                directory, signature, 'failed', attempts=attempts,
                retry_at=time.time() + 3600, error=str(exc), video_id=video_id,
            )
            return {'status': 'failed', 'video_id': video_id, 'error': str(exc),
                    'attempts': attempts, 'remaining': progress['pending']}


def enqueue_video_study_ocr() -> str:
    """Submit at most one OCR worker while transcript-bearing work remains."""
    progress = ocr_progress()
    if progress['pending'] == 0:
        return ''
    from backend.core.jobs.local_runtime import submit_local_job_once
    run, _ = submit_local_job_once(job_type=TASK_KEY, payload={},
                                   dedup_key='video-study-ocr:automatic')
    return run.id
