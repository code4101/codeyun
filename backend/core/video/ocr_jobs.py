"""Persistent idle OCR auditing for playable video resources.

Visual evidence is collected for every playable video, even before a transcript
becomes available. Reconciliation is evaluated separately from frame coverage.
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
from functools import lru_cache
from pathlib import Path

from filelock import FileLock

from backend.core.ocr.preview import OcrServiceUnavailableError
from backend.core.video.chan_transcription import CHAN_ROOT, idle_resources
from backend.core.video.study import list_studies, load_study, study_directory, study_media_path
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
                              'reviewed-preserved', 'user-revision-preserved', 'awaiting-transcript'})
FINISHED_OCR_STATUSES = frozenset({'corrected', 'no-burned-subtitles', 'reviewed-preserved'})


def _read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError):
        return default


def _source_signature(video_id: str, directory: Path, media_path: Path | None) -> dict:
    try:
        subtitle_sha = hashlib.sha256((directory / 'subtitles.json').read_bytes()).hexdigest()
    except FileNotFoundError:
        subtitle_sha = None
    stat = media_path.stat() if media_path else None
    result = {
        'video_id': video_id,
        'video_size': stat.st_size if stat else None,
        'video_mtime_ns': stat.st_mtime_ns if stat else None,
        'subtitle_sha256': subtitle_sha,
        'algorithm': ALGORITHM,
    }
    if media_path is None:
        media = _read_json(directory / 'media.json', {}) or {}
        result['remote_source'] = {'provider': 'bilibili', 'cid': media.get('cid')}
    return result


def _current_audit(directory: Path, signature: dict, stored: dict) -> tuple[str, bool]:
    reviewed = _read_json(directory / 'reviewed-subtitles.json', {}) or {}
    same_source = stored.get('source_signature') == signature
    if signature['subtitle_sha256'] and reviewed.get('segments') and reviewed.get('base_sha256') == signature['subtitle_sha256']:
        return 'reviewed-preserved', True
    status = stored.get('status', 'pending') if same_source else 'pending'
    return ('review-required' if status == 'reviewed-preserved' else status), same_source


def _processing_stage(video_id: str, directory: Path, status: str = '', base_sha: str | None = None) -> str:
    discovery = _read_json(directory / 'subtitle-discovery.json', {}) or {}
    if status == 'no-burned-subtitles':
        # A blank visual track settles OCR. A source with a separate transcript
        # still in discovery or transcription remains provisional.
        return ('complete' if base_sha or video_id.startswith('titan-') or discovery.get('status') == 'missing'
                else 'provisional')
    if status == 'reviewed-preserved':
        return 'complete'
    if status == 'corrected':
        corrected = _read_json(directory / 'ocr-corrected-subtitles.json', {}) or {}
        if base_sha and corrected.get('base_sha256') == base_sha and corrected.get('segments'):
            return 'complete'
    if status == 'awaiting-transcript' or (directory / 'subtitles.json').is_file() or video_id.startswith('titan-'):
        return 'provisional'
    return 'provisional' if discovery.get('status') in {'available', 'missing'} else 'unprocessed'


def subtitle_processing_stage(video_id: str) -> str:
    """Derive the display stage from current subtitle and video evidence."""
    directory = study_directory(video_id)
    stored = _read_json(directory / 'ocr-status.json', {}) or {}
    if (stored.get('status') in FINISHED_OCR_STATUSES | {'awaiting-transcript'}
            or (directory / 'reviewed-subtitles.json').is_file()):
        try:
            media = study_media_path(video_id)
        except FileNotFoundError:
            if not video_id.startswith('BV'):
                return _processing_stage(video_id, directory)
            media = None
        signature = _source_signature(video_id, directory, media)
        status, same_source = _current_audit(directory, signature, stored)
        if same_source:
            return _processing_stage(video_id, directory, status, signature['subtitle_sha256'])
    return _processing_stage(video_id, directory)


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


def _legacy_service_failure(stored: dict) -> bool:
    """Old workers charged a shared OCR outage to each individual video's retry limit."""
    return (stored.get('status') == 'failed'
            and 'OCR batch 服务请求失败：503 Server Error' in stored.get('error', ''))


@lru_cache(maxsize=4096)
def _checkpoint_counts(path: Path, modified_ns: int, size: int) -> tuple[int, int, int]:
    # Cache only counters. Reading every full frame track on each scheduler tick
    # would eventually cost as much I/O as resuming the active video.
    state = _read_json(path, {}) or {}
    return len(state.get('observations', [])), int(state.get('total_frames', 0)), int(state.get('ocr_frames', 0))


def ocr_candidate_rows(group: str | None = None, *, studies: list[dict] | None = None) -> list[dict]:
    """Project every registered playable video into one durable audit queue."""
    if group is not None and group not in GROUPS:
        raise ValueError('分组不存在')
    rows = []
    for item in list_studies() if studies is None else studies:
        item_group = study_group(item['id'])
        if group is not None and item_group != group:
            continue
        directory = study_directory(item['id'])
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
        status, same_source = _current_audit(directory, signature, stored)
        checkpoint = directory / 'ocr-observations-gated.json'
        try:
            stat = checkpoint.stat()
        except FileNotFoundError:
            sampled_frames, total_frames, ocr_frames = 0, 0, 0
        else:
            sampled_frames, total_frames, ocr_frames = _checkpoint_counts(checkpoint, stat.st_mtime_ns, stat.st_size)
        total_frames = total_frames or math.ceil(item['duration'] * 2)
        legacy_failure = same_source and _legacy_service_failure(stored)
        attempts = int(stored.get('attempts', 0)) if same_source and not legacy_failure else 0
        retry_at = float(stored.get('retry_at', 0)) if same_source and not legacy_failure else 0
        if status == 'failed' and attempts < 3 and retry_at <= time.time():
            status = 'pending'
        if status in CHECKED_STATUSES and same_source:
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
            'sampled_frames': min(total_frames, sampled_frames),
            'total_frames': total_frames,
            'ocr_frames': ocr_frames,
            'attempts': attempts,
            'retry_at': retry_at,
            'updated_at': float(stored.get('updated_at') or 0) if same_source else 0,
            'source_signature': signature,
        })
    rows.sort(key=lambda row: (row['group'] != 'bilibili',
                               row['source_signature']['subtitle_sha256'] is None,
                               _natural_key(row['path'])))
    return rows


def _next_pending(rows: list[dict], video_id: str | None = None) -> dict | None:
    """Resume each collection in order while giving every collection idle slices."""
    heads = {}
    last_work = {}
    for row in rows:
        if row['lifecycle'] == 'pending' and video_id is not None and row['id'] == video_id:
            return row
        group = row.get('group', '')
        if row['lifecycle'] == 'pending':
            heads.setdefault(group, row)
        last_work[group] = max(last_work.get(group, 0), row.get('updated_at', 0))
    if video_id is not None or not heads:
        return None
    return heads[min(heads, key=last_work.__getitem__)]


def ocr_progress(group: str | None = None, *, include_stages: bool = False) -> dict:
    studies = [item for item in list_studies() if group is None or study_group(item['id']) == group] if include_stages else None
    rows = ocr_candidate_rows(group) if studies is None else ocr_candidate_rows(group, studies=studies)
    current = _next_pending(rows)
    result = {
        'group': group or 'all',
        'order': '轮流检查各来源，同一来源优先校对有底稿的视频',
        'total': len(rows),
        'checked': sum(row['lifecycle'] == 'checked' for row in rows),
        'subtitle_ready_ids': [row['id'] for row in rows
                               if row['lifecycle'] == 'checked' and row['status'] in FINISHED_OCR_STATUSES],
        'corrected': sum(row['status'] == 'corrected' for row in rows),
        'no_burned_subtitles': sum(row['status'] == 'no-burned-subtitles' for row in rows),
        'review_required': sum(row['status'] == 'review-required' for row in rows),
        'awaiting_transcript': sum(row['status'] == 'awaiting-transcript' for row in rows),
        'failed': sum(row['lifecycle'] == 'failed' for row in rows),
        'retry': sum(row['lifecycle'] == 'retry' for row in rows),
        'pending': sum(row['lifecycle'] == 'pending' for row in rows),
        'sampled_frames': sum(row['sampled_frames'] for row in rows),
        'total_frames': sum(row['total_frames'] for row in rows),
        'ocr_frames': sum(row['ocr_frames'] for row in rows),
        'current': current,
    }
    if studies is not None:
        audits = {row['id']: row for row in rows if row['lifecycle'] == 'checked'}
        stages = {}
        for item in studies:
            video_id = item['id']
            row = audits.get(video_id, {})
            stages[video_id] = _processing_stage(video_id, study_directory(video_id), row.get('status', ''),
                                                   row.get('source_signature', {}).get('subtitle_sha256', ''))
        result['subtitle_stages'] = stages
        result['subtitle_ready_ids'] = [video_id for video_id, stage in stages.items() if stage == 'complete']
    return result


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


def audit_completed_ocr(video_id: str, signature: dict, observations: dict, *,
                        previous_reading: list[dict] | None = None) -> dict:
    """Classify a finished scan and publish only corrections that pass all gates."""
    directory = study_directory(video_id)
    raw = _read_json(directory / 'subtitles.json', {}) or {}
    media = _read_json(directory / 'media.json', {}) or {}
    fps = float(observations.get('fps', 2))
    rows = observations.get('observations', [])
    total = observations.get('total_frames')
    if not total or len(rows) < total:
        raise ValueError('画面取样未完成，无法判定字幕状态')
    track = subtitle_track(rows, fps)
    text_chars = sum(len(re.sub(r'\s+', '', cue['text'])) for cue in track)
    evidence = dict(cues=len(track), text_chars=text_chars, sampled_frames=len(rows),
                    total_frames=total, ocr_frames=observations.get('ocr_frames', 0),
                    attempts=0, retry_at=0, error='')
    if not track or text_chars == 0:
        return _write_status(directory, signature, 'no-burned-subtitles', **evidence)
    if not raw.get('segments'):
        # A text run may be a caption, watermark, or slide. Retain the complete
        # frame evidence and wait for a transcript before publishing anything.
        return _write_status(directory, signature, 'awaiting-transcript', **evidence)
    candidate, metrics = reconcile_burned_subtitles(
        raw, rows, fps=fps, duration=float(media['duration']))
    if previous_reading and len(previous_reading) == len(candidate['segments']):
        from backend.core.video.punctuation import preserve_source_punctuation, punctuated_segment

        for index, (previous, segment) in enumerate(zip(previous_reading, candidate['segments'])):
            if (previous['start'], previous['end']) == (segment['start'], segment['end']):
                text = preserve_source_punctuation(previous['text'], segment['text'])
                candidate['segments'][index] = punctuated_segment(segment, text)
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
        directory, signature, status, metrics=metrics, **evidence,
    )


def reaudit_completed_video(video_id: str) -> dict:
    """Reconcile an unchanged video's complete frame scan without decoding again."""
    row = next((row for row in ocr_candidate_rows(study_group(video_id)) if row['id'] == video_id), None)
    if not row:
        raise ValueError('视频未登记或原始画面不可用')
    directory = study_directory(video_id)
    with FileLock(str(directory / 'ocr-audit.lock'), timeout=10):
        previous = _read_json(directory / 'ocr-status.json', {}) or {}
        scan = _read_json(directory / 'ocr-observations-gated.json', {}) or {}
        if (previous.get('source_signature') != row['source_signature'] or
                not scan.get('complete') or not scan.get('total_frames') or
                len(scan.get('observations', [])) < scan['total_frames']):
            raise ValueError('当前视频没有完整且匹配的 OCR 取样')
        reading = load_study(video_id)['segments']
        return audit_completed_ocr(video_id, row['source_signature'], scan, previous_reading=reading)


def run_video_study_ocr_slice(*, budget_seconds: float = 90, video_id: str | None = None) -> dict:
    """Scan a pending video for one bounded idle slice, resuming its checkpoint."""
    from backend.core.jobs.local_runtime import find_active_local_job_run
    if not idle_resources() or find_active_local_job_run(
            'video_study_subtitles', 'video_study_import', 'video_study_timing',
            'chan_transcription') is not None:
        return {'status': 'deferred', 'reason': 'resources-busy'}
    rows = ocr_candidate_rows()
    current = _next_pending(rows, video_id)
    if current is None:
        return {'status': 'idle', 'remaining': 0}
    remaining = sum(row['lifecycle'] == 'pending' for row in rows)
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
        source_matches = previous.get('source_signature') == signature
        attempts = int(previous.get('attempts', 0)) if source_matches and not _legacy_service_failure(previous) else 0
        if source_matches and previous.get('status') in CHECKED_STATUSES:
            return {'status': previous['status'], 'video_id': video_id}
        if attempts >= 3:
            return {'status': 'failed', 'reason': 'retry-limit', 'video_id': video_id}
        _write_status(directory, signature, 'scanning', attempts=attempts, error='', retry_at=0,
                      video_id=video_id, started_at=time.time())
        next_resource_check = time.monotonic() + 8

        def resources_became_busy() -> bool:
            nonlocal next_resource_check
            if time.monotonic() < next_resource_check:
                return False
            next_resource_check = time.monotonic() + 8
            return not idle_resources()

        try:
            observations = scan_burned_subtitles(
                video_id, fps=2, skip_unchanged=True, budget_seconds=budget_seconds,
                should_pause=resources_became_busy,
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
                        'remaining': remaining}
            status = audit_completed_ocr(video_id, signature, observations)
            return {'status': status['status'], 'video_id': video_id,
                    'metrics': status.get('metrics'), 'remaining': remaining - 1}
        except OcrServiceUnavailableError as exc:
            _write_status(directory, signature, 'failed', attempts=attempts, error=str(exc),
                          retry_at=time.time() + 600)
            return {'status': 'deferred', 'reason': 'ocr-service-unavailable', 'video_id': video_id,
                    'error': str(exc), 'remaining': remaining}
        except Exception as exc:
            attempts += 1
            _write_status(
                directory, signature, 'failed', attempts=attempts,
                retry_at=time.time() + 3600, error=str(exc), video_id=video_id,
            )
            return {'status': 'failed', 'video_id': video_id, 'error': str(exc),
                    'attempts': attempts, 'remaining': remaining}


def enqueue_video_study_ocr() -> str:
    """Submit at most one OCR worker while visual audit work remains."""
    progress = ocr_progress()
    if progress['pending'] == 0:
        return ''
    from backend.core.jobs.local_runtime import submit_local_job_once
    run, _ = submit_local_job_once(job_type=TASK_KEY, payload={},
                                   dedup_key='video-study-ocr:automatic')
    return run.id
