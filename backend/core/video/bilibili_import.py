"""Register playable Bilibili resources first; subtitles are an optional durable job."""
import json
import re
import time
import uuid
from collections.abc import Iterable
from pathlib import Path
from filelock import FileLock
from backend.core.video.study import study_directory, list_studies, load_study, study_media_path
from backend.core.video.library import library_group, record_bilibili_collection


def sync_bilibili_collection(video_id: str, view: dict) -> dict | None:
    """Use the source's member list, never title similarity, to classify videos."""
    season = view.get('ugc_season')
    if not isinstance(season, dict):
        return None
    collection_id = str(season.get('id', ''))
    name = str(season.get('title') or '').strip()
    if not collection_id.isascii() or not collection_id.isdecimal() or not name:
        return None
    members = {episode['bvid'] for section in season.get('sections') or []
               for episode in section.get('episodes') or []
               if isinstance(episode.get('bvid'), str) and re.fullmatch(r'BV[0-9A-Za-z]+', episode['bvid'])}
    complete = bool(members) and season.get('ep_count') == len(members)
    members.add(video_id)
    record_bilibili_collection(collection_id, name, members, complete=complete)
    return {'id': collection_id, 'name': name, 'member_count': len(members)}


def refresh_bilibili_collection(video_id: str) -> dict | None:
    """Refresh collection membership for an imported video without changing its placement."""
    from backend.core.video.tools import read_bilibili_api
    directory = study_directory(video_id)
    if not video_id.startswith('BV') or not (directory / 'media.json').is_file():
        raise ValueError('视频未导入')
    return sync_bilibili_collection(video_id, read_bilibili_api('/x/web-interface/view', {'bvid': video_id}))


def write_asset(directory: Path, name: str, data: dict) -> None:
    """Publish one asset atomically so readers never see half a transcript."""
    temporary = directory / (name + '.' + uuid.uuid4().hex + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    temporary.replace(directory / (name + '.json'))


def backfill_bilibili_publication_dates(video_ids: Iterable[str] | None = None, *, progress=lambda message: None) -> dict:
    """Fill missing dates from Bilibili's pubdate without moving or downloading videos.

    Reuse the official collection dates only when its date for the queried video
    agrees with that video's own detail response. Persist per video so runs can resume.
    """
    from backend.core.video.tools import read_bilibili_api

    requested = None if video_ids is None else set(video_ids)
    missing = {row['id'] for row in list_studies() if row['id'].startswith('BV') and not row['published_at']
               and (requested is None or row['id'] in requested)}
    initial = len(missing)
    errors = []
    consecutive_errors = 0
    for video_id in sorted(missing):
        if video_id not in missing:
            continue
        try:
            view = read_bilibili_api('/x/web-interface/view', {'bvid': video_id})
        except ValueError:
            errors.append(video_id)
            consecutive_errors += 1
            if consecutive_errors >= 3:
                break
            continue
        consecutive_errors = 0
        stamp = view.get('pubdate')
        if type(stamp) is not int or stamp <= 0:
            continue
        episodes = (episode for section in (view.get('ugc_season') or {}).get('sections') or []
                    for episode in section.get('episodes') or [])
        dates = {episode.get('bvid'): (episode.get('arc') or {}).get('pubdate') for episode in episodes
                 if episode.get('bvid') in missing}
        if dates.get(video_id) != stamp:
            dates.clear()
        dates[video_id] = stamp
        for candidate, published_at in dates.items():
            if type(published_at) is not int or published_at <= 0:
                continue
            directory = study_directory(candidate)
            with FileLock(str(directory / 'import.lock'), timeout=30):
                media = json.loads((directory / 'media.json').read_text(encoding='utf-8'))
                current = media.get('published_at')
                if type(current) not in (int, float) or not current > 0:
                    media['published_at'] = published_at
                    write_asset(directory, 'media', media)
            missing.remove(candidate)
        progress(f'已补齐投稿日期 {initial - len(missing)}/{initial}')
        if missing:
            time.sleep(0.5)
    return {'covered': initial - len(missing), 'missing': sorted(missing), 'errors': errors}


def queue_readable_subtitles(video_id: str) -> None:
    """Punctuation failure must never roll back an available source transcript."""
    try:
        from backend.core.video.punctuation import enqueue_subtitle_punctuation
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
            from backend.core.video.tools import read_bilibili_api
            progress('正在读取视频信息')
            view = read_bilibili_api('/x/web-interface/view', {'bvid': video_id})
            if len(view.get('pages', [])) != 1:
                raise ValueError('当前仅支持单 P 视频，请选择独立视频')
            if not 0 < view['duration'] <= 7200:
                raise ValueError('单次导入支持两小时以内的视频')
            sync_bilibili_collection(video_id, view)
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
    from backend.core.video.tools import read_bilibili_api
    directory = study_directory(video_id)
    if not video_id.startswith('BV'):
        raise ValueError('仅 B 站视频有 UP 主信息')
    view = read_bilibili_api('/x/web-interface/view', {'bvid': video_id})
    owner = view['owner']
    sync_bilibili_collection(video_id, view)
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
            from backend.core.video.tools import read_bilibili_api
            from backend.core.devices.dp_browser import connect_codeyun_dp_browser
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
                from backend.core.video.imports import transcribe_local_video
                from backend.core.settings import get_settings
                progress('后台补齐字幕：正在下载并本机转写')
                try:
                    path = study_media_path(video_id)
                except FileNotFoundError:
                    archive = Path(media['archive_root']) if media.get('archive_root') else None
                    options = {'work_dir': archive / '.subtitle-work'} if archive else {}
                    result = download_bilibili_media(f'https://www.bilibili.com/video/{video_id}/',
                        root_dir=archive or directory, browser=connect_codeyun_dp_browser(), **options)
                    path = Path(result.video_path)
                    with FileLock(str(directory / 'import.lock'), timeout=30):
                        latest = json.loads((directory / 'media.json').read_text(encoding='utf-8'))
                        latest['video_path'] = str(path)
                        if archive:
                            latest['media_root'] = str(archive)
                        write_asset(directory, 'media', latest)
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
    from backend.core.devices.dp_browser import connect_codeyun_dp_browser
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
    from backend.core.video.tools import read_bilibili_api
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
