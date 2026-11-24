"""Optional local playback copies; imported metadata and archive paths stay independent."""
import json
import os
import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from filelock import FileLock

from backend.core.settings import get_settings
from backend.core.video.bilibili_import import write_asset
from backend.core.video.study import study_directory, study_media_path


def video_cache_root() -> Path:
    data_dir = get_settings().data_dir
    default = Path('D:/data/codeyun/video-cache') if data_dir.drive.casefold() == 'c:' else data_dir / 'video-cache'
    root = Path(os.getenv('CODEYUN_VIDEO_CACHE_DIR') or default).expanduser().resolve()
    if root.drive.casefold() == 'c:' or (os.name == 'nt' and not Path(root.anchor).is_dir()):
        raise ValueError('视频缓存需要可用的非 C 盘目录，请检查 CODEYUN_VIDEO_CACHE_DIR')
    return root


def require_cacheable_video(video_id: str) -> Path:
    directory = study_directory(video_id)
    if not video_id.startswith('BV') or not (directory / 'media.json').is_file():
        raise ValueError('仅已导入的 B 站视频可下载到本机')
    return directory


def cache_bilibili_video(video_id: str, *, progress=lambda message: None) -> dict:
    """Publish only a complete media file, without changing the user's playback source."""
    from backend.core.devices.dp_browser import connect_codeyun_dp_browser
    from backend.core.media_download import download_bilibili_media
    from backend.core.video.imports import probe_video

    directory = require_cacheable_video(video_id)
    with FileLock(str(directory / 'media-cache.lock')):
        try:
            study_media_path(video_id)
            return {'id': video_id, 'cached': True}
        except FileNotFoundError:
            pass
        root = video_cache_root()
        media = json.loads((directory / 'media.json').read_text(encoding='utf-8'))
        mid = str((media.get('owner') or {}).get('mid') or '')
        author = mid if mid.isascii() and mid.isdecimal() else 'unknown-author'
        stamp = media.get('published_at')
        year = str(datetime.fromtimestamp(stamp, timezone(timedelta(hours=8))).year) if stamp else 'unknown-year'
        target = (root / author / year / f'{video_id}.mp4').resolve()
        if not target.is_relative_to(root):
            raise ValueError('视频缓存路径超出数据盘目录')
        target.parent.mkdir(parents=True, exist_ok=True)

        def verify(path: Path) -> None:
            probe = probe_video(path)
            if not probe['has_audio'] or probe['duration'] < media['duration'] * .98:
                raise ValueError('未取得完整视频，未登记为本地副本')

        if target.is_file():
            verify(target)
        else:
            if shutil.disk_usage(root).free < 10 * 1024**3:
                raise OSError('视频缓存盘剩余空间不足 10GB')
            progress('正在下载到数据盘')
            with TemporaryDirectory(prefix='.download-', dir=root) as work:
                staging = Path(work).resolve()
                result = download_bilibili_media(f'https://www.bilibili.com/video/{video_id}/',
                    root_dir=staging, work_dir=staging / 'work', browser=connect_codeyun_dp_browser(),
                    log=lambda message: progress(re.sub(r'https?://\S+', '[媒体地址]', message)))
                downloaded = Path(result.video_path).resolve()
                if not downloaded.is_relative_to(staging):
                    raise ValueError('下载文件超出缓存工作目录')
                verify(downloaded)
                downloaded.replace(target)
        with FileLock(str(directory / 'import.lock'), timeout=30):
            latest = json.loads((directory / 'media.json').read_text(encoding='utf-8'))
            latest.update(cache_video_path=str(target), cache_media_root=str(root))
            write_asset(directory, 'media', latest)
        return {'id': video_id, 'cached': True}
