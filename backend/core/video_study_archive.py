"""Durable collection downloads. All large artifacts stay under the chosen non-C root."""
import json
import re
import shutil
from pathlib import Path
from filelock import FileLock
from backend.core.video_study import study_directory
from backend.core.video_study_library import library_group
from backend.core.video_study_bilibili_import import write_asset


def archive_video_collection(folder_id: str, root_dir: str, *, progress=lambda message: None) -> dict:
    from backend.core.dp_browser import connect_codeyun_dp_browser
    from backend.core.media_download import download_bilibili_media
    root = Path(root_dir).expanduser().resolve()
    if root.drive.lower() == 'c:' or not root.is_absolute():
        raise ValueError('视频归档必须使用非 C 盘绝对路径')
    root.mkdir(parents=True, exist_ok=True)
    tree = library_group('bilibili')
    if folder_id not in {f['id'] for f in tree['folders']}:
        raise ValueError('目录不存在')
    videos = [v for v in tree['items'] if v['parent'] == folder_id]
    state = {'folder_id': folder_id, 'root': str(root), 'total': len(videos), 'done': [], 'failed': []}
    with FileLock(str(root / 'archive.lock'), timeout=1):
        browser = connect_codeyun_dp_browser()
        for index, video in enumerate(videos, 1):
            video_id = video['id']; directory = study_directory(video_id)
            try:
                if shutil.disk_usage(root).free < 10 * 1024**3:
                    raise OSError('归档盘剩余空间不足 10GB')
                media = json.loads((directory / 'media.json').read_text(encoding='utf-8'))
                existing = Path(media['video_path']).resolve() if media.get('video_path') else None
                if existing and existing.is_file() and existing.is_relative_to(root):
                    path = existing
                elif existing and existing.is_file():
                    # Reuse prior downloads; do not fetch a second copy from B站.
                    target_dir = root / '3、video'; target_dir.mkdir(exist_ok=True)
                    path = target_dir / f"{video_id}{existing.suffix}"
                    if not path.exists() or path.stat().st_size != existing.stat().st_size:
                        partial = path.with_suffix(path.suffix + '.partial')
                        shutil.copy2(existing, partial); partial.replace(path)
                else:
                    progress(f'{index}/{len(videos)} 下载 {video_id} {video["title"]}')
                    result = download_bilibili_media(f'https://www.bilibili.com/video/{video_id}/',
                        root_dir=root, work_dir=root / '.work', browser=browser, log=lambda message: None)
                    path = Path(result.video_path).resolve()
                if not path.is_relative_to(root) or not path.is_file():
                    raise ValueError('归档文件不在指定目录')
                with FileLock(str(directory / 'import.lock'), timeout=30):
                    media = json.loads((directory / 'media.json').read_text(encoding='utf-8'))
                    media.update(video_path=str(path), media_root=str(root))
                    write_asset(directory, 'media', media)
                state['done'].append({'id': video_id, 'path': str(path), 'bytes': path.stat().st_size})
                progress(f'{index}/{len(videos)} 已保存 {video_id}')
            except Exception as exc:
                error = re.sub(r'https?://\S+', '[媒体地址]', str(exc))
                state['failed'].append({'id': video_id, 'title': video['title'], 'error': error[:500]})
                progress(f'{index}/{len(videos)} 未完成 {video_id}: {error[:180]}')
            write_asset(root, 'archive-status', state)
    return state
