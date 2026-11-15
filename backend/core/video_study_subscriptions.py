"""Incremental UP subscriptions; a midnight job imports references, then existing
subtitle workers do the expensive work. Checkpoints and pending IDs survive restart.
First check imports only the latest upload; subsequent checks catch up since follow.
"""
from __future__ import annotations

import json
import re
import time
from filelock import FileLock

from backend.core.settings import get_settings
from backend.core.video_study_bilibili_import import import_bilibili_study, write_asset
from backend.core.video_study_tools import read_bilibili_api

TASK_KEY = 'video_study_subscriptions'


def _root():
    root = get_settings().data_dir / 'video-study'
    root.mkdir(parents=True, exist_ok=True)
    return root


def subscriptions(*, mid: int | None = None, enabled: bool = True,
                  remove: bool = False) -> list[dict]:
    """List or configure shared workshop subscriptions by Bilibili UID.

    Disabling preserves the checkpoint: re-enabling catches up missed uploads.
    Removing and following again establishes a new baseline. No Bilibili follow
    action is performed, and existing curated resource placement is preserved.
    """
    root = _root()
    with FileLock(str(root / 'subscriptions.lock'), timeout=10):
        rows = _read(root)
        if mid is not None:
            if isinstance(mid, bool) or int(mid) <= 0:
                raise ValueError('UP 主 UID 必须为正整数')
            key = str(int(mid))
            if remove:
                rows.pop(key, None)
            else:
                row = rows.setdefault(key, {'mid': int(mid), 'subscribed_at': time.time(),
                                           'initialized': False, 'pending': {}})
                row['enabled'] = bool(enabled)
            write_asset(root, 'subscriptions', rows)
        return list(rows.values())


def _read(root):
    path = root / 'subscriptions.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def _update(mid, changes):
    root = _root()
    with FileLock(str(root / 'subscriptions.lock'), timeout=10):
        rows = _read(root)
        if str(mid) in rows:
            rows[str(mid)].update(changes)
            write_asset(root, 'subscriptions', rows)


def uploader_uploads(mid: int, *, since: float, latest_only: bool = False) -> list[dict]:
    """Read original video dynamics, excluding reposts and pinned stop markers.

    Scan full pages before stopping at an older non-pinned dynamic. Repeated
    cursors, malformed video records and safety-limit exhaustion fail explicitly
    so a partial fetch never advances the durable checkpoint.
    """
    offset, offsets, videos = '', set(), {}
    for _ in range(100):
        params = {'host_mid': mid}
        if offset:
            params['offset'] = offset
        data = read_bilibili_api('/x/polymer/web-dynamic/v1/feed/space', params)
        if not isinstance(data.get('items'), list):
            raise ValueError('B 站动态列表格式异常')
        older = False
        for raw in data['items']:
            modules = raw.get('modules') or {}
            author = modules.get('module_author') or {}
            stamp = int(author.get('pub_ts') or 0)
            pinned = author.get('is_top') or (modules.get('module_tag') or {}).get('text') == '置顶'
            if stamp and stamp < since and not pinned:
                older = True
            if raw.get('type') != 'DYNAMIC_TYPE_AV' or int(author.get('mid') or 0) != mid:
                continue
            archive = ((modules.get('module_dynamic') or {}).get('major') or {}).get('archive') or {}
            bvid = archive.get('bvid', '')
            if not re.fullmatch(r'BV[0-9A-Za-z]{10}', bvid) or not stamp:
                raise ValueError('B 站视频动态缺少 ID 或发布时间')
            if latest_only or stamp >= since:
                videos[bvid] = {'id': bvid, 'title': archive.get('title', ''),
                                'published_at': stamp, 'owner_name': author.get('name', '')}
        # A pinned old video must not win over the current newest upload.
        if (latest_only and videos) or older or not data.get('has_more'):
            result = sorted(videos.values(), key=lambda v: v['published_at'], reverse=True)
            return result[:1] if latest_only else result
        following = str(data.get('offset') or '')
        if not following or following in offsets:
            raise ValueError('B 站动态分页未前进')
        offsets.add(following)
        offset = following
    raise ValueError('B 站动态分页超过安全上限，保留检查点等待重试')


def check_subscriptions(*, progress=lambda message: None) -> dict:
    """Check all enabled UPs independently; save pending IDs before importing.

    Two-day overlap tolerates delayed visibility; subscribed_at prevents importing
    historical uploads. Failed IDs stay pending even after later checks succeed.
    Existing videos are skipped, so manual folder assignments never change.
    """
    from backend.core.video_study import list_studies
    with FileLock(str(_root() / 'subscription-check.lock'), timeout=1):
        existing = {v['id'] for v in list_studies()}
        results, errors = [], []
        for row in subscriptions():
            if not row.get('enabled'):
                continue
            mid, started = row['mid'], time.time()
            pending = dict(row.get('pending') or {})
            imported = []
            try:
                progress(f"检查 UP 主 {row.get('name') or mid}")
                since = max(row['subscribed_at'], row.get('checked_at', 0) - 2 * 86400)
                uploads = uploader_uploads(mid, since=since, latest_only=not row['initialized'])
                pending.update({v['id']: v for v in uploads if v['id'] not in existing})
                changes = {'pending': pending, 'initialized': True, 'checked_at': started,
                           'error': '', 'name': uploads[0]['owner_name'] if uploads else row.get('name', '')}
                _update(mid, changes)
                for video_id in list(pending):
                    if not any(s['mid'] == mid and s.get('enabled') for s in subscriptions()):
                        break
                    if video_id not in existing:
                        progress(f"导入 {pending[video_id]['title']}")
                        import_bilibili_study(video_id, progress=progress)
                        existing.add(video_id)
                        imported.append(video_id)
                    pending.pop(video_id)
                    _update(mid, {'pending': pending})
                _update(mid, {'completed_at': time.time()})
            except Exception as exc:
                _update(mid, {'error': str(exc), 'attempted_at': started})
                errors.append({'mid': mid, 'error': str(exc)})
            results.append({'mid': mid, 'imported': imported, 'pending': list(pending)})
        if errors:
            raise RuntimeError('部分 UP 主检查或导入失败：' + json.dumps(errors, ensure_ascii=False))
        return {'items': results}


def enqueue_subscription_check() -> str:
    from backend.core.jobs.local_runtime import submit_local_job_once
    if not any(row.get('enabled') for row in subscriptions()):
        return ''
    run, _ = submit_local_job_once(job_type=TASK_KEY, payload={}, dedup_key=TASK_KEY)
    return run.id
