"""Bounded local-video imports: reference originals, cache local speech recognition.

This is speech transcription, not semantic summarization. Silence boundaries give
approximate phrase bounds; CTC character timestamps additionally drive finer seeks.
Nothing is uploaded, and no LLM is called. One process and two inference threads
are intentional limits; use a small plan before increasing the budget.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import time
import wave
from pathlib import Path

from filelock import FileLock

from backend.core.settings import get_settings
from backend.core.temp_paths import codeyun_temp_root
from backend.core.video.segmentation import (
    LOCAL_TRANSCRIPT_SOURCE, LOCAL_TRANSCRIPT_TIMING, WINDOW_CONTEXT_SECONDS,
    merge_recognized_windows, split_recognized_segments,
)
from backend.core.video.study import study_directory


def probe_video(path: Path) -> dict:
    result = subprocess.run(
        ['ffprobe', '-v', 'error', '-show_format', '-show_streams', '-of', 'json', str(path)],
        check=True, capture_output=True, text=True, timeout=30,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    data = json.loads(result.stdout)
    return {'duration': float(data['format']['duration']),
            'has_audio': any(s['codec_type'] == 'audio' for s in data['streams']),
            'has_subtitles': any(s['codec_type'] == 'subtitle' for s in data['streams'])}


def plan_local_import(root: Path, *, max_videos: int = 3, max_video_seconds: float = 120,
                      max_total_seconds: float = 300) -> dict:
    """Inspect file metadata, then probe only candidates until the bounded plan fills.

    MP4 is the initial browser-playable format. Old/auxiliary directories are not
    implicitly included: callers choose the actual media root. No speech inference.
    """
    root = root.resolve(strict=True)
    if not root.is_dir() or not 1 <= max_videos <= 20 or not 0 < max_video_seconds <= 3600 or not 0 < max_total_seconds <= 7200:
        raise ValueError('导入预算或目录无效')
    files = sorted(root.rglob('*.mp4'), key=lambda p: (p.stat().st_size, str(p)))
    selected, duration = [], 0.0
    titles = set()
    for path in files:
        # Downloads contain date-prefixed copies of the same lesson. Avoid such
        # obvious repeats within the pilot without hashing hundreds of GiB.
        title = path.stem.split('_', 2)[-1]
        if title in titles:
            continue
        info = probe_video(path)
        if not info['has_audio'] or info['duration'] > min(max_video_seconds, max_total_seconds - duration):
            continue
        if info['has_subtitles'] or path.with_suffix('.srt').exists() or path.with_suffix('.vtt').exists():
            # Never overwrite an available transcript with recognition. Subtitle
            # extraction can be added as a separate provider when encountered.
            continue
        selected.append({'path': str(path), 'title': title, **info})
        titles.add(title)
        duration += info['duration']
        if len(selected) >= max_videos:
            break
    return {'root': str(root), 'video_count': len(files), 'total_bytes': sum(p.stat().st_size for p in files),
            'selected': selected, 'selected_seconds': duration,
            'limits': {'max_videos': max_videos, 'max_video_seconds': max_video_seconds,
                       'max_total_seconds': max_total_seconds}}


def speech_ranges(samples, sample_rate: int = 16000) -> list[tuple[float, float]]:
    """Energy silence >= 0.30s divides phrases; cap each at 15s for bounded inference.

    Return source offsets, preserving pauses for grouping in the existing UI.
    Returned speech ranges never overlap; decoding adds a separate left-context
    overlap per window so a word crossing the 15s cap is not cut in half. Cues
    are later split at token punctuation and pauses.
    """
    import numpy as np
    hop = sample_rate // 50
    quiet = 0
    start = None
    previous_end = 0
    ranges = []
    for offset in range(0, len(samples), hop):
        frame = samples[offset:offset + hop]
        voiced = float(np.sqrt(np.mean(frame * frame))) >= 0.008
        if voiced:
            if start is None:
                start = max(previous_end, offset - hop * 5)
            quiet = 0
        elif start is not None:
            quiet += hop
        if start is not None and (quiet >= sample_rate * 0.30 or offset + hop - start >= sample_rate * 15):
            end = min(len(samples), offset + hop - max(0, quiet - hop * 5))
            if end - start >= sample_rate * 0.15:
                ranges.append((start / sample_rate, end / sample_rate))
            previous_end = max(previous_end, end)
            start, quiet = None, 0
    if start is not None:
        end = max(start, len(samples))
        ranges.append((start / sample_rate, end / sample_rate))
    return ranges


def transcribe_local_video(path: Path, model_dir: Path, *, start_seconds: float = 0, duration_seconds: float | None = None) -> dict:
    """Local SenseVoice CPU only. RAM is bounded by the admitted clip duration."""
    import sys
    if sys.platform == 'win32':
        import ctypes
        import importlib.util
        # Parent shells may put another venv's old onnxruntime.dll on PATH.
        # Load this interpreter's provider before Sherpa resolves that DLL name.
        runtime = Path(importlib.util.find_spec('onnxruntime').origin).parent
        runtime_library = ctypes.WinDLL(str(runtime / 'capi' / 'onnxruntime.dll'))
    import numpy as np
    import sherpa_onnx
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(dir=codeyun_temp_root('video-study-import')) as temp:
        wav_path = Path(temp) / 'audio.wav'
        window = ['-ss', str(start_seconds)] if start_seconds else []
        limit = ['-t', str(duration_seconds)] if duration_seconds is not None else []
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', *window, '-i', str(path), *limit, '-vn', '-ac', '1',
                        '-ar', '16000', '-c:a', 'pcm_s16le', str(wav_path)],
                       check=True, capture_output=True, timeout=300,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        with wave.open(str(wav_path), 'rb') as wav:
            samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype='<i2').astype(np.float32) / 32768
    recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=str(model_dir / 'model.int8.onnx'), tokens=str(model_dir / 'tokens.txt'),
        num_threads=2, language='zh', use_itn=True, provider='cpu')
    windows = []
    for start, end in speech_ranges(samples):
        context_start = max(0.0, start - WINDOW_CONTEXT_SECONDS)
        stream = recognizer.create_stream()
        stream.accept_waveform(16000, samples[round(context_start * 16000):round(end * 16000)])
        recognizer.decode_stream(stream)
        text = stream.result.text.strip()
        if text:
            tokens = list(stream.result.tokens)
            timestamps = [float(t) + context_start + start_seconds for t in stream.result.timestamps]
            windows.append({'start': start + start_seconds, 'end': end + start_seconds,
                            'context_start': context_start + start_seconds, 'text': text,
                            'tokens': tokens, 'timestamps': timestamps})
    segments = split_recognized_segments(merge_recognized_windows(windows))
    if not segments and duration_seconds is None:
        raise ValueError('没有识别出语音，不发布空字幕资源')
    return {'source': LOCAL_TRANSCRIPT_SOURCE,
            'timing': LOCAL_TRANSCRIPT_TIMING, 'segments': segments,
            'processing_seconds': time.perf_counter() - started}


def import_local_video(path: Path, *, root: Path, max_seconds: float = 120) -> dict:
    """Publish one trusted local reference after successful bounded transcription.

    Source identity uses resolved path + size + mtime (not a costly full video
    hash). A shared lock serializes processes; unchanged source/model reuses cache.
    Metadata is the commit marker; readers never see unfinished new imports.
    """
    root, path = root.resolve(strict=True), path.resolve(strict=True)
    if not path.is_relative_to(root) or path.suffix.lower() != '.mp4':
        raise ValueError('视频不在指定目录中或格式不支持')
    info = probe_video(path)
    if not info['has_audio'] or not 0 < info['duration'] <= max_seconds <= 3600:
        raise ValueError('视频超过本次时长预算或没有音轨')
    if info['has_subtitles'] or path.with_suffix('.srt').exists() or path.with_suffix('.vtt').exists():
        raise ValueError('视频已有字幕，应优先导入原字幕')
    stat = path.stat()
    video_id = 'local-' + hashlib.sha256(str(path).casefold().encode()).hexdigest()[:24]
    directory = study_directory(video_id)
    directory.parent.mkdir(parents=True, exist_ok=True)
    model_dir = get_settings().data_dir / 'models' / 'wechat-sensevoice-int8-20240717'
    manifest = json.loads((model_dir / 'manifest.json').read_text(encoding='utf-8'))
    signature = {'path': str(path), 'size': stat.st_size, 'mtime_ns': stat.st_mtime_ns,
                 'model': manifest['files']['model.int8.onnx'], 'algorithm': 'energy-phrases-v1'}
    with FileLock(str(directory.parent / 'local-import.lock'), timeout=1):
        directory.mkdir(exist_ok=True)
        media_path = directory / 'media.json'
        if media_path.exists() and (directory / 'subtitles.json').exists():
            old = json.loads(media_path.read_text(encoding='utf-8'))
            if old.get('signature') == signature:
                return {'id': video_id, 'title': old['title'], 'cached': True}
            # Existing readers/personal edits must not silently map to new timing.
            raise ValueError('已有资源的来源或模型已改变，需要显式迁移')
        transcript = transcribe_local_video(path, model_dir)
        after = path.stat()
        if (after.st_size, after.st_mtime_ns) != (stat.st_size, stat.st_mtime_ns):
            raise ValueError('识别过程中原视频改变，请稍后重试')
        media = {'title': path.stem.split('_', 2)[-1], 'duration': info['duration'],
                 'video_path': str(path), 'source_root': str(root), 'signature': signature}
        for name, value in [('subtitles', transcript), ('media', media)]:
            temporary = directory / f'{name}.tmp'
            temporary.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
            temporary.replace(directory / f'{name}.json')
        return {'id': video_id, 'title': media['title'], 'cached': False,
                'duration': info['duration'], 'segments': len(transcript['segments']),
                'processing_seconds': transcript['processing_seconds']}
