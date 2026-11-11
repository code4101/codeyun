"""Register playable Bilibili resources first; subtitles are an optional durable job."""
import json
import uuid
from pathlib import Path
from filelock import FileLock
from backend.core.video_study import study_directory, load_study
from backend.core.video_study_library import library_group


def write_asset(directory: Path, name: str, data: dict) -> None:
    """Publish one asset atomically so readers never see half a transcript."""
    temporary = directory / (name + '.' + uuid.uuid4().hex + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    temporary.replace(directory / (name + '.json'))


def import_bilibili_study(video_id: str, *, parent: str | None = None, progress=lambda message: None) -> dict:
    """Import metadata and placement without waiting for subtitles or downloads.

    Re-importing an existing video also retries an absent transcript. Subtitle job
    failure never rolls back the playable resource or its folder placement.
    """
    from backend.core.jobs.local_runtime import submit_local_job_once
    directory = study_directory(video_id)
    if not video_id.startswith('BV'):
        raise ValueError('请提供 B 站视频链接或 BV 号')
    library_group('bilibili')
    directory.mkdir(parents=True, exist_ok=True)
    with FileLock(str(directory / 'import.lock'), timeout=30):
        if not (directory / 'media.json').exists():
            from backend.core.video_study_tools import read_bilibili_api
            progress('正在读取视频信息')
            view = read_bilibili_api('/x/web-interface/view', {'bvid': video_id})
            if len(view.get('pages', [])) != 1:
                raise ValueError('当前仅支持单 P 视频，请选择独立视频')
            if not 0 < view['duration'] <= 7200:
                raise ValueError('单次导入支持两小时以内的视频')
            write_asset(directory, 'media', {'title': view['title'], 'duration': view['duration'],
                                           'aid': view['aid'], 'cid': view['cid'], 'owner': view.get('owner', {})})
        if parent:
            library_group('bilibili', action='move', item_id=video_id, parent=parent)
        if not (directory / 'subtitles.json').exists():
            write_asset(directory, 'subtitle-status', {'status': 'pending'})
            submit_local_job_once(job_type='video_study_subtitles', payload={'video_id': video_id},
                                  dedup_key='video-subtitles:' + video_id)
        return {'id': video_id, 'title': load_study(video_id)['title']}


def refresh_bilibili_owner(video_id: str) -> dict:
    """Backfill or refresh uploader identity without changing media, subtitles or placement."""
    from backend.core.video_study_tools import read_bilibili_api
    directory = study_directory(video_id)
    if not video_id.startswith('BV'):
        raise ValueError('仅 B 站视频有 UP 主信息')
    owner = read_bilibili_api('/x/web-interface/view', {'bvid': video_id})['owner']
    with FileLock(str(directory / 'import.lock'), timeout=30):
        media = json.loads((directory / 'media.json').read_text(encoding='utf-8'))
        media['owner'] = {k: owner[k] for k in ('mid', 'name', 'face')}
        write_asset(directory, 'media', media)
    return media['owner']


def prepare_bilibili_subtitles(video_id: str, *, progress=lambda message: None) -> dict:
    """Fill an existing resource, preserving any published source and user edits.

    The per-video job key deduplicates requests; this shared file lock limits all
    Bilibili download/ASR jobs to one worker without blocking metadata imports.
    """
    directory = study_directory(video_id)
    with FileLock(str(directory.parent / 'bilibili-subtitles.lock')), FileLock(str(directory / 'subtitle.lock')):
        if (directory / 'subtitles.json').exists():
            return {'id': video_id}
        try:
            from backend.core.video_study_tools import read_bilibili_api
            from backend.core.dp_browser import connect_codeyun_dp_browser
            progress('后台补齐字幕：正在读取平台字幕')
            media = json.loads((directory / 'media.json').read_text(encoding='utf-8'))
            if not media.get('cid'):
                view = read_bilibili_api('/x/web-interface/view', {'bvid': video_id})
                media.update(aid=view['aid'], cid=view['cid'])
            player = read_bilibili_api('/x/player/wbi/v2', {'aid': media['aid'], 'cid': media['cid']})
            # Match the official player's endpoint. The legacy /x/player/v2 can
            # return unrelated subtitle text even when aid/cid match (BV1x2WT6tEfY).
            # An empty list must not be "repaired" by trusting those legacy tracks.
            choices = player.get('subtitle', {}).get('subtitles', [])
            chosen = next((s for lang in ('zh-CN', 'zh-Hans', 'ai-zh') for s in choices if s.get('lan') == lang), None)
            if chosen:
                browser = connect_codeyun_dp_browser()
                tab = browser.new_tab('https://www.bilibili.com/', background=True)
                try:
                    url = chosen['subtitle_url']
                    raw = tab.run_js("return fetch(arguments[0],{credentials:'omit'}).then(r=>r.json())", 'https:' + url if url.startswith('//') else url, timeout=30)
                finally:
                    tab.close()
                transcript = {'source': 'bilibili:' + chosen['lan'], 'segments': [
                    {'start': s['from'], 'end': s['to'], 'text': s['content']} for s in raw.get('body', [])]}
            else:
                from backend.core.media_download import download_bilibili_media
                from backend.core.video_study_import import transcribe_local_video
                from backend.core.settings import get_settings
                progress('后台补齐字幕：正在下载并本机转写')
                result = download_bilibili_media(f'https://www.bilibili.com/video/{video_id}/', root_dir=directory,
                                                 browser=connect_codeyun_dp_browser())
                media['video_path'] = result.video_path
                write_asset(directory, 'media', media)
                transcript = transcribe_local_video(Path(result.video_path), get_settings().data_dir / 'models' / 'wechat-sensevoice-int8-20240717')
            if not transcript['segments']:
                raise ValueError('没有获得可用字幕')
            write_asset(directory, 'subtitles', transcript)
        except Exception:
            write_asset(directory, 'subtitle-status', {'status': 'failed'})
            raise
        return {'id': video_id}
