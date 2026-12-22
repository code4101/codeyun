"""Register media independently of ASR; fill transcripts in resumable idle slices.

Original files are references. Each 120-second audio window commits a checkpoint;
restart repeats at most the current window. User corrections are never rewritten.
A busy machine leaves the checkpoint alone.
"""
from collections.abc import Callable
import hashlib
import json
import time
from pathlib import Path
from filelock import FileLock
from backend.core.settings import get_settings
from backend.core.video.study import study_directory, list_studies, study_media_path
from backend.core.video.activity import activity_priority, read_activities
from backend.core.video.imports import probe_video, transcribe_local_video
from backend.core.video.segmentation import LOCAL_TRANSCRIPT_SOURCE, LOCAL_TRANSCRIPT_TIMING

CHAN_ROOT = Path('D:/data/m2311禅课合辑/视频')


def reference_chan_video(path: Path, *, root: Path = CHAN_ROOT) -> str:
    """Attach a study identity to a real file; the filesystem remains authoritative."""
    root, path = root.resolve(strict=True), path.resolve(strict=True)
    if not path.is_relative_to(root) or path.suffix.lower() != '.mp4':
        raise ValueError('视频不在禅课目录中')
    video_id = 'local-' + hashlib.sha256(str(path).casefold().encode()).hexdigest()[:24]
    directory = study_directory(video_id)
    stat = path.stat()
    filesystem_id = [stat.st_dev, stat.st_ino]
    if (directory / 'media.json').exists():
        metadata = json.loads((directory / 'media.json').read_text(encoding='utf-8'))
        if ('filesystem_id' not in metadata or
                (metadata.get('filesystem_id') == filesystem_id and metadata['video_path'] != str(path))):
            with FileLock(str(directory / 'metadata.lock'), timeout=10):
                metadata = json.loads((directory / 'media.json').read_text(encoding='utf-8'))
                metadata['filesystem_id'] = filesystem_id
                metadata.update(video_path=str(path), source_root=str(root), title=path.stem.split('_', 2)[-1])
                save_json(directory / 'media.json', metadata)
        return video_id
    # Same NTFS file moved/renamed in the shared browser: retain subtitles and
    # user edits by reusing its original study ID. Never infer identity by title.
    if stat.st_ino:
        for candidate in directory.parent.glob('local-*/media.json'):
            metadata = json.loads(candidate.read_text(encoding='utf-8'))
            if metadata.get('filesystem_id') == filesystem_id:
                old_path = Path(metadata['video_path'])
                if old_path != path and not old_path.exists():
                    with FileLock(str(candidate.parent / 'transcription.lock'), timeout=10):
                        metadata.update(video_path=str(path), source_root=str(root), title=path.stem.split('_', 2)[-1])
                        save_json(candidate, metadata)
                    return candidate.parent.name
    directory.mkdir(parents=True, exist_ok=True)
    with FileLock(str(directory / 'transcription.lock'), timeout=10):
        if not (directory / 'media.json').exists():
            stat = path.stat()
            if not stat.st_size or time.time() - stat.st_mtime < 600:
                raise ValueError('视频尚在写入')
            info = probe_video(path)
            if not info['has_audio'] or info['duration'] <= 0:
                raise ValueError('没有可识别音轨')
            if 'has_subtitles' in info:
                embedded = info['has_subtitles']
                sidecar = any(path.with_suffix(ext).is_file() for ext in ('.srt', '.vtt', '.ass'))
                save_json(directory / 'subtitle-discovery.json', {'status': 'available' if embedded or sidecar else 'missing'})
            save_json(directory / 'media.json', {
                'title': path.stem.split('_', 2)[-1], 'duration': info['duration'],
                'video_path': str(path), 'source_root': str(root),
                'filesystem_id': filesystem_id,
                'signature': {'size': stat.st_size, 'mtime_ns': stat.st_mtime_ns}})
    return video_id


def save_json(path: Path, data: dict):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)


def register_chan_videos(root: Path = CHAN_ROOT) -> dict:
    """Index every MP4 in the chosen primary directory, without speech inference.

    Path identity is preserved: similarly named lessons aren't assumed identical.
    Existing media, transcripts, corrections and manual grouping are left intact.
    Bad/in-progress files are reported and retried by a later registration run.
    """
    root = root.resolve(strict=True)
    registered, existing, errors = 0, 0, []
    known = {v['id'] for v in list_studies()}
    for path in sorted(root.rglob('*.mp4')):
        try:
            video_id = reference_chan_video(path, root=root)
            if video_id in known:
                existing += 1
            else:
                registered += 1
                known.add(video_id)
        except Exception as exc:
            errors.append({'path': str(path), 'error': str(exc)})
    return {'registered': registered, 'existing': existing, 'errors': errors}


def chan_transcription_progress() -> dict:
    """One ordered queue projection shared by the worker and progress display.

    Traverse real relative paths in natural numeric order (year, directory,
    filename), regardless of existing checkpoints. Failures remain visible.
    """
    import re
    rows = []
    for item in list_studies():
        if not item['id'].startswith('local-'):
            continue
        directory = study_directory(item['id'])
        media = json.loads((directory / 'media.json').read_text(encoding='utf-8'))
        path = Path(media.get('video_path', item['title']))
        if not path.is_file():
            continue
        try: label = path.relative_to(CHAN_ROOT).as_posix()
        except ValueError: label = path.name
        checkpoint = directory / 'transcription.json'
        state = json.loads(checkpoint.read_text(encoding='utf-8')) if checkpoint.exists() else {}
        done = (directory / 'subtitles.json').exists()
        rows.append({**item, 'path': label, 'offset': item['duration'] if done else state.get('offset', 0),
                     'status': 'completed' if done else 'failed' if state.get('attempts', 0) >= 3
                     else 'retry' if state.get('retry_at', 0) > time.time() else 'pending'})
    def natural(row):
        return tuple((1, int(t)) if t.isdigit() else (0, t.casefold()) for t in re.split(r'(\d+)', row['path']))
    rows.sort(key=natural)
    activities = read_activities()
    now = time.time()
    for row in rows:
        activity = activities.get(row['id'])
        priority = activity_priority(activity, now)
        row['activity_rank'] = priority[0]
        row['activity_at'] = float(activity.get('last_active_at') or 0) if isinstance(activity, dict) else 0.0
    pending = [r for r in rows if r['status'] == 'pending']
    # Checkpoints affect where recognition resumes, never the lesson order.
    pending.sort(key=lambda row: (row.get('activity_rank', 2), -row.get('activity_at', 0.0)
                                  if row.get('activity_rank', 2) < 2 else 0.0))
    queue = pending
    folders = []
    for name in dict.fromkeys(r['path'].split('/')[0] for r in rows):
        group = [r for r in rows if r['path'].split('/')[0] == name]
        folders.append({'name': name, 'total': len(group), 'completed': sum(r['status']=='completed' for r in group)})
    return {'folders': folders, 'order': '当前播放/最近使用优先，其余按年份、真实目录和文件名自然顺序逐课补齐',
            'total': len(rows), 'completed': sum(r['status']=='completed' for r in rows),
            'failed': sum(r['status'] in ('failed','retry') for r in rows),
            'processed_seconds': sum(r['offset'] for r in rows), 'total_seconds': sum(r['duration'] for r in rows),
            'current': queue[0] if queue else None, 'next': queue[1] if len(queue)>1 else None,
            'items': rows, 'queue': queue}


def idle_resources() -> bool:
    """Conservative admission: sampled CPU <35%, >=4 GiB RAM and >=5 GiB temp disk.

    A non-idle input session alone does not forbid work; resource pressure does.
    Check again before every window.
    """
    import psutil
    import shutil
    import tempfile
    return (psutil.cpu_percent(interval=1) < 35 and psutil.virtual_memory().available >= 4 * 2**30
            and shutil.disk_usage(tempfile.gettempdir()).free >= 5 * 2**30)


def _active_queue_delay() -> float | None:
    """Short retry while a playing/recent local video still lacks a transcript."""
    activities = read_activities()
    now = time.time()
    for video_id, activity in activities.items():
        if not video_id.startswith('local-'):
            continue
        rank = activity_priority(activity, now)[0]
        if rank >= 2:
            continue
        try:
            directory = study_directory(video_id)
        except ValueError:
            continue
        if (directory / 'media.json').is_file() and not (directory / 'subtitles.json').exists():
            return 2.0 if rank == 0 else 5.0
    return None


def run_chan_transcription_slice(
    *, budget_seconds: float = 30, should_stop: Callable[[], bool] = lambda: False,
) -> dict:
    """Run a slice with a checkpoint after each audio window.

    Retry individual failures at most three times, with one-hour backoff, allowing
    the rest of the queue to proceed.
    """
    from backend.core.jobs.local_runtime import find_active_local_job_run

    def resources_busy() -> bool:
        return should_stop() or not idle_resources() or find_active_local_job_run(
            'video_study_subtitles', 'video_study_import', 'video_study_timing') is not None

    if resources_busy():
        result = {'status': 'deferred', 'reason': 'resources-busy'}
        delay = _active_queue_delay()
        if delay is not None:
            result['next_delay'] = delay
        return result
    started = time.monotonic()
    windows, completed = 0, 0
    queue = chan_transcription_progress()['queue']
    if not queue:
        return {'status': 'idle', 'windows': windows, 'completed': completed}
    priority_delay = 2.0 if queue[0].get('activity_rank') == 0 else 5.0 if queue[0].get('activity_rank') == 1 else None
    model = get_settings().data_dir / 'models' / 'wechat-sensevoice-int8-20240717'
    model_hash = json.loads((model / 'manifest.json').read_text(encoding='utf-8'))['files']['model.int8.onnx']
    for item in queue:
        directory = study_directory(item['id'])
        if (directory / 'subtitles.json').exists():
            continue
        with FileLock(str(directory / 'transcription.lock'), timeout=1):
            checkpoint = directory / 'transcription.json'
            state = json.loads(checkpoint.read_text(encoding='utf-8')) if checkpoint.exists() else {
                'offset': 0, 'segments': [], 'attempts': 0, 'model': model_hash}
            if state.get('retry_at', 0) > time.time() or state.get('attempts', 0) >= 3:
                continue
            if state['model'] != model_hash:
                continue  # Don't mix model versions within a transcript.
            try:
                path = study_media_path(item['id'])
                while state['offset'] < item['duration']:
                    if time.monotonic() - started >= budget_seconds or resources_busy():
                        result = {'status': 'yielded', 'windows': windows, 'completed': completed}
                        if priority_delay is not None:
                            result['next_delay'] = priority_delay
                        return result
                    length = min(120, item['duration'] - state['offset'])
                    result = transcribe_local_video(path, model, start_seconds=state['offset'], duration_seconds=length)
                    # Revalidate original before committing timing-bound data.
                    study_media_path(item['id'])
                    state['segments'].extend(result['segments'])
                    state['offset'] += length
                    save_json(checkpoint, state)
                    windows += 1
                if not state['segments']:
                    raise ValueError('未识别出可用语音')
                save_json(directory / 'subtitles.json', {'source': LOCAL_TRANSCRIPT_SOURCE,
                          'timing': LOCAL_TRANSCRIPT_TIMING, 'model': model_hash, 'segments': state['segments']})
                completed += 1
            except Exception as exc:
                state.update(attempts=state.get('attempts', 0) + 1, retry_at=time.time() + 3600, error=str(exc))
                save_json(checkpoint, state)
    result = {'status': 'idle', 'windows': windows, 'completed': completed}
    if priority_delay is not None:
        result['next_delay'] = priority_delay
    return result
