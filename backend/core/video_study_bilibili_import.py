"""Import one Bilibili video, preferring platform subtitles over local ASR.

The local-job runtime owns lifecycle, progress and deduplication. The library owns
placement. No cookies/signed URLs are returned or written in study metadata.
"""
import json
from pathlib import Path
from filelock import FileLock
from backend.core.video_study import study_directory, load_study
from backend.core.video_study_library import library_group


def import_bilibili_study(video_id: str, *, parent: str | None = None, progress=lambda message: None) -> dict:
    directory = study_directory(video_id)
    if not video_id.startswith('BV'):
        raise ValueError('请提供 B 站视频链接或 BV 号')
    library_group('bilibili')
    directory.mkdir(parents=True, exist_ok=True)
    with FileLock(str(directory / 'import.lock'), timeout=1):
        if (directory / 'media.json').exists() and (directory / 'subtitles.json').exists():
            load_study(video_id)
        else:
            from backend.core.video_study_tools import read_bilibili_api
            from backend.core.dp_browser import connect_codeyun_dp_browser
            progress('正在读取视频信息和字幕')
            view = read_bilibili_api('/x/web-interface/view', {'bvid': video_id})
            if len(view.get('pages', [])) != 1:
                raise ValueError('当前仅支持单 P 视频，请选择独立视频')
            if not 0 < view['duration'] <= 7200:
                raise ValueError('单次导入支持两小时以内的视频')
            player = read_bilibili_api('/x/player/wbi/v2', {'aid': view['aid'], 'cid': view['cid']})
            choices = player.get('subtitle', {}).get('subtitles', [])
            chosen = next((s for lang in ('zh-CN', 'zh-Hans', 'ai-zh') for s in choices if s.get('lan') == lang), None)
            media = {'title': view['title'], 'duration': view['duration']}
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
                progress('没有现成中文字幕，正在下载并本机转写')
                result = download_bilibili_media(f'https://www.bilibili.com/video/{video_id}/', root_dir=directory,
                                                 browser=connect_codeyun_dp_browser())
                media['video_path'] = result.video_path
                transcript = transcribe_local_video(Path(result.video_path), get_settings().data_dir / 'models' / 'wechat-sensevoice-int8-20240717')
            if not transcript['segments']:
                raise ValueError('没有获得可用字幕，请稍后重试')
            for name, data in [('subtitles', transcript), ('media', media)]:
                temporary = directory / (name + '.tmp')
                temporary.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
                temporary.replace(directory / (name + '.json'))
        if parent:
            library_group('bilibili', action='move', item_id=video_id, parent=parent)
        return {'id': video_id, 'title': load_study(video_id)['title']}
