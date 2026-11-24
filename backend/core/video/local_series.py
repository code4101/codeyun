"""Read the selected local series without moving or indexing unrelated files."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from filelock import FileLock

from backend.core.video.bilibili_import import write_asset
from backend.core.video.cache import video_cache_root
from backend.core.video.imports import probe_video
from backend.core.video.study import study_directory, study_media_path

SERIES_TITLE = '进击的巨人'
SERIES_ROOT = Path('D:/home/chenkunze/data/m2504视频')
SERIES_FOLDERS = {
    '进击的巨人第2季': '第 2 季',
    '进击的巨人 S03 part1': '第 3 季（上）',
    '进击的巨人 S03 part2': '第 3 季（下）',
    '进击的巨人 S04 part1': '第 4 季（上）',
    '进击的巨人 S04 part2': '第 4 季（下）',
    '进击的巨人 OAD': 'OAD',
}
PREPARE_JOB = 'video_study_prepare_local'
PREPARED_CACHE_LIMIT = 20 * 1024**3


def _identity(path: Path) -> str:
    return hashlib.sha256(str(path).casefold().encode()).hexdigest()[:24]


def _source_signature(path: Path) -> dict:
    stat = path.stat()
    return {'size': stat.st_size, 'mtime_ns': stat.st_mtime_ns}


def _reference_episode(path: Path, root: Path) -> dict:
    video_id = 'titan-' + _identity(path)
    directory = study_directory(video_id)
    directory.mkdir(parents=True, exist_ok=True)
    with FileLock(str(directory / 'metadata.lock'), timeout=10):
        media_file = directory / 'media.json'
        metadata = json.loads(media_file.read_text(encoding='utf-8')) if media_file.exists() else {}
        signature = _source_signature(path)
        if metadata.get('signature') != signature:
            info = probe_video(path)
            if info['duration'] <= 0 or not info['has_audio']:
                raise ValueError('视频没有可用时长或音轨')
            episode = re.fullmatch(r'(?:进击的巨人)?(\d+)', path.stem)
            title = f'第 {int(episode[1]):02d} 集' if episode else path.stem
            metadata = {'title': title, 'duration': info['duration'], 'video_path': str(path),
                        'source_root': str(root), 'signature': signature}
            write_asset(directory, 'media', metadata)
    return {'id': video_id, 'title': metadata['title'], 'duration': metadata['duration']}


def titan_resource_tree() -> dict:
    """Expose only the known source folders and their MP4/MKV episodes."""
    folders, items = [], []
    for name, label in SERIES_FOLDERS.items():
        try:
            folder = (SERIES_ROOT / name).resolve(strict=True)
        except FileNotFoundError:
            continue
        if not folder.is_dir() or folder.parent != SERIES_ROOT.resolve():
            continue
        folder_id = 'fs-titan-' + _identity(folder)
        folders.append({'id': folder_id, 'name': label, 'parent': None})
        for entry in folder.iterdir():
            if entry.suffix.lower() not in {'.mp4', '.mkv'} or not entry.is_file():
                continue
            path = entry.resolve()
            if path.parent != folder:
                continue
            items.append({**_reference_episode(path, folder), 'parent': folder_id})
    return {'source': 'filesystem', 'folders': folders, 'items': items}


def prepared_video_path(video_id: str, source: Path) -> Path:
    """Derive the browser copy from the original's current filesystem version."""
    signature = _source_signature(source)
    root = video_cache_root() / 'local-series'
    target = (root / f"{video_id}-{signature['size']}-{signature['mtime_ns']}.mp4").resolve()
    if not target.is_relative_to(root.resolve()):
        raise ValueError('视频兼容缓存路径无效')
    return target


def prepare_titan_video(video_id: str, *, progress=lambda message: None) -> dict:
    """Create a seekable AVC/AAC copy on the media cache drive when an MKV is opened."""
    if not video_id.startswith('titan-'):
        raise ValueError('视频不属于该本地片库')
    source = study_media_path(video_id)
    if source.suffix.casefold() != '.mkv':
        return {'id': video_id}
    target = prepared_video_path(video_id, source)
    root = target.parent
    root.mkdir(parents=True, exist_ok=True)
    progress('等待生成网页可播放的视频')
    with FileLock(str(root / 'prepare.lock')):
        if target.is_file():
            return {'id': video_id}
        if shutil.disk_usage(root).free < 4 * 1024**3:
            raise ValueError('视频缓存盘剩余空间不足 4 GB')
        progress('正在准备网页播放')
        with TemporaryDirectory(prefix='.prepare-', dir=root) as staging:
            output = Path(staging) / 'episode.mp4'
            command = ['ffmpeg', '-nostdin', '-v', 'error', '-y', '-threads', '4', '-i', str(source),
                       '-map', '0:V:0', '-map', '0:a:0', '-pix_fmt', 'yuv420p']
            tail = ['-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart', str(output)]
            flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            def convert(options):
                return subprocess.run(command + options + tail, capture_output=True, timeout=1800, creationflags=flags)
            result = convert(['-c:v', 'h264_amf', '-quality', 'speed', '-b:v', '3200k'])
            if result.returncode:
                result = convert(['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '22', '-threads', '4'])
            if result.returncode or not output.is_file():
                raise ValueError('无法生成网页播放版本')
            from backend.core.video.study import load_study
            duration = load_study(video_id, readable=False)['duration']
            if abs(probe_video(output)['duration'] - duration) > 1 or prepared_video_path(video_id, source) != target:
                raise ValueError('源视频已变更或转换不完整')
            if sum(p.stat().st_size for p in root.glob('*.mp4')) + output.stat().st_size > PREPARED_CACHE_LIMIT:
                raise ValueError('本地视频兼容缓存已达到 20 GB')
            output.replace(target)
    return {'id': video_id}
