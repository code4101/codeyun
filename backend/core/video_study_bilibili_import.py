"""Register playable Bilibili resources first; subtitles are an optional durable job."""
import json
import time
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


def queue_readable_subtitles(video_id: str) -> None:
    """Punctuation failure must never roll back an available source transcript."""
    try:
        from backend.core.video_study_punctuation import enqueue_subtitle_punctuation
        enqueue_subtitle_punctuation(video_id)
    except Exception:
        import logging
        logging.getLogger(__name__).exception('Unable to queue punctuation for %s', video_id)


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
            write_asset(directory, 'media', {
                'title': view['title'],
                'duration': view['duration'],
                'aid': view['aid'],
                'cid': view['cid'],
                'owner': view.get('owner', {}),
                'published_at': int(view['pubdate']) if view.get('pubdate') else None,
                'imported_at': int(time.time()),
            })
        if parent:
            library_group('bilibili', action='move', item_id=video_id, parent=parent)
        if not (directory / 'subtitles.json').exists():
            write_asset(directory, 'subtitle-status', {'status': 'pending'})
            try:
                submit_local_job_once(job_type='video_study_subtitles', payload={'video_id': video_id},
                                      dedup_key='video-subtitles:' + video_id)
            except Exception:
                import logging
                logging.getLogger(__name__).exception('Unable to queue subtitles for %s', video_id)
                write_asset(directory, 'subtitle-status', {'status': 'failed'})
        if (directory / 'subtitles.json').exists():
            queue_readable_subtitles(video_id)
        return {'id': video_id, 'title': load_study(video_id)['title']}


def refresh_bilibili_owner(video_id: str) -> dict:
    """Backfill or refresh uploader identity without changing media, subtitles or placement."""
    from backend.core.video_study_tools import read_bilibili_api
    directory = study_directory(video_id)
    if not video_id.startswith('BV'):
        raise ValueError('仅 B 站视频有 UP 主信息')
    view = read_bilibili_api('/x/web-interface/view', {'bvid': video_id})
    owner = view['owner']
    with FileLock(str(directory / 'import.lock'), timeout=30):
        media = json.loads((directory / 'media.json').read_text(encoding='utf-8'))
        media['owner'] = {k: owner[k] for k in ('mid', 'name', 'face')}
        if view.get('pubdate'):
            media['published_at'] = int(view['pubdate'])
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
            queue_readable_subtitles(video_id)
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
                path = Path(media['video_path']) if media.get('video_path') else None
                if path is None or not path.is_file():
                    archive = Path(media['archive_root']) if media.get('archive_root') else None
                    options = {'work_dir': archive / '.subtitle-work'} if archive else {}
                    result = download_bilibili_media(f'https://www.bilibili.com/video/{video_id}/',
                        root_dir=archive or directory, browser=connect_codeyun_dp_browser(), **options)
                    path = Path(result.video_path)
                    media['video_path'] = str(path)
                    if archive:
                        media['media_root'] = str(archive)
                    write_asset(directory, 'media', media)
                transcript = transcribe_local_video(path, get_settings().data_dir / 'models' / 'wechat-sensevoice-int8-20240717')
            if not transcript['segments']:
                raise ValueError('没有获得可用字幕')
            write_asset(directory, 'subtitles', transcript)
        except Exception:
            write_asset(directory, 'subtitle-status', {'status': 'failed'})
            raise
        queue_readable_subtitles(video_id)
        return {'id': video_id}


def sync_bilibili_uploader(mid: int, *, parent: str, progress=lambda message: None) -> dict:
    """Collect every visible upload page and register references without mass downloads.

    Official space pagination supplies BV IDs, titles and durations; requests use
    the existing logged-in browser. Completion is checked against the displayed
    count. Existing assets/edits survive; absent uploads are never deleted.
    """
    import re
    import time
    from backend.core.dp_browser import connect_codeyun_dp_browser
    tree = library_group('bilibili')
    if parent not in {f['id'] for f in tree['folders']}:
        raise ValueError('目标目录不存在')
    browser = connect_codeyun_dp_browser()
    tab = browser.new_tab(f'https://space.bilibili.com/{int(mid)}/upload/video', background=True)
    placements = {v['id']: v['parent'] for v in tree['items']}
    collected, total = {}, None
    try:
        for page in range(1, 501):
            deadline = time.monotonic() + 40
            while time.monotonic() < deadline:
                data = tab.run_js("""const cards=[...document.querySelectorAll('.bili-video-card')];
                return {text:document.body.innerText.slice(-500),active:document.querySelector('.vui_pagenation--btn-num.vui_button--active')?.textContent,
                items:cards.map(c=>({url:c.querySelector('a[href*=BV]')?.href,title:c.querySelector('img')?.alt,
                duration:[...c.querySelectorAll('.bili-cover-card__stat')].at(-1)?.textContent,exclusive:c.textContent.includes('充电专属')}))}""")
                if data['items'] and str(data['active']).strip() == str(page) and any((re.search(r'BV[0-9A-Za-z]{10}', row.get('url') or '') or [''])[0] not in collected for row in data['items']):
                    break
                time.sleep(.3)
            else:
                raise ValueError(f'第 {page} 页未加载完成')
            match = re.search(r'共\s*(\d+)\s*页\s*/\s*(\d+)\s*个', data['text'])
            if not match:
                raise ValueError('无法核验投稿总数')
            pages, total = map(int, match.groups())
            fresh = 0
            for row in data['items']:
                bvid = re.search(r'BV[0-9A-Za-z]{10}', row.get('url') or '')
                clock = (row.get('duration') or '').strip()
                if not bvid or not row.get('title') or not re.fullmatch(r'\d+(?::\d{2}){1,2}', clock):
                    raise ValueError('视频卡片缺少 ID、标题或时长')
                duration = 0
                for part in clock.split(':'):
                    duration = duration * 60 + int(part)
                if bvid[0] not in collected:
                    fresh += 1
                    collected[bvid[0]] = dict(id=bvid[0], title=row['title'], duration=duration, exclusive=row['exclusive'])
            progress(f'第 {page}/{pages} 页，已读取 {len(collected)}/{total} 个视频')
            if page == pages:
                break
            if not fresh:
                raise ValueError('分页返回重复内容，停止以免误报完整')
            tab.run_js("[...document.querySelectorAll('button')].find(b=>b.textContent.trim()==='下一页').click()")
        if len(collected) != total:
            raise ValueError(f'投稿数不一致：读取 {len(collected)}，主页显示 {total}')
    finally:
        tab.close()
    # Fetch one authoritative owner record instead of resolving every video.
    from backend.core.video_study_tools import read_bilibili_api
    owner = read_bilibili_api('/x/web-interface/view', {'bvid': next(iter(collected))})['owner']
    if int(owner['mid']) != int(mid):
        raise ValueError('UP 主身份不一致')
    created = 0
    for entry in collected.values():
        directory = study_directory(entry['id'])
        directory.mkdir(parents=True, exist_ok=True)
        with FileLock(str(directory / 'import.lock'), timeout=30):
            if not (directory / 'media.json').exists():
                write_asset(directory, 'media', {k: entry[k] for k in ('title', 'duration', 'exclusive')} | {'owner': owner})
                write_asset(directory, 'subtitle-status', {'status': 'catalog'})
                created += 1
        # Refreshing an uploader must not flatten the user's curated subfolders.
        if placements.get(entry['id']) is None:
            library_group('bilibili', action='move', item_id=entry['id'], parent=parent)
    return {'mid': mid, 'total': total, 'created': created, 'existing': total - created, 'parent': parent}
