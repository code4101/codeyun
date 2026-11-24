"""Read the account-visible Bilibili catalogue and add missing video references."""
from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from filelock import FileLock
from pydantic import BaseModel, Field, model_validator

from backend.core.video.study import study_directory

BV_ID = r'BV[0-9A-Za-z]{10}'
BATCH_JOB = 'video_study_batch_import'


class BilibiliImportScope(BaseModel):
    parent: str | None = Field(None, max_length=80)
    mid: int | None = Field(None, gt=0, le=2**53 - 1)
    year: int | None = Field(None, ge=1900, le=9999)
    month: int | None = Field(None, ge=1, le=12)
    collection_id: str | None = Field(None, pattern=r'^[1-9][0-9]{0,19}$')
    collection_seed: str | None = Field(None, pattern=rf'^{BV_ID}$')

    @model_validator(mode='after')
    def check_scope(self):
        if bool(self.collection_id) != bool(self.collection_seed) or not (self.mid or self.collection_id):
            raise ValueError('请选择有明确 UP 主或 B 站合集的目录')
        if self.month is not None and self.year is None:
            raise ValueError('按月导入需要指定年份')
        return self


def list_bilibili_uploader_videos(mid: int, *, progress=lambda message: None) -> list[dict]:
    """Read the official upload page's real responses, including publication time.

    The site generates its own requests when the page loads or advances. Check
    page numbers, total and distinct BV IDs before handing any rows to import.
    """
    from backend.core.devices.dp_browser import connect_codeyun_dp_browser

    tab = connect_codeyun_dp_browser().new_tab('about:blank', background=True)
    entries, expected = {}, None
    try:
        tab.set.load_mode.none()
        tab.listen.start('api.bilibili.com/x/space/wbi/arc/search')
        tab.get(f'https://space.bilibili.com/{int(mid)}/upload/video', timeout=15)
        for number in range(1, 501):
            packet = tab.listen.wait(timeout=25, raise_err=False)
            body = packet.response.body if packet else None
            if not isinstance(body, dict) or body.get('code') != 0:
                raise ValueError(f'B 站投稿列表第 {number} 页暂不可用，请稍后重试')
            data = body.get('data') or {}
            page = data.get('page') or {}
            rows = (data.get('list') or {}).get('vlist')
            total, size = page.get('count'), page.get('ps')
            if (page.get('pn') != number or not isinstance(rows, list) or type(total) is not int
                    or type(size) is not int or size <= 0 or total < 0
                    or (expected is not None and total != expected)):
                raise ValueError('B 站投稿列表分页发生变化，请重新导入')
            expected = total
            for row in rows:
                video_id, title, stamp = row.get('bvid', ''), row.get('title'), row.get('created')
                clock = row.get('length') or ''
                if (not re.fullmatch(BV_ID, video_id) or not title or row.get('mid') != mid
                        or type(stamp) is not int or stamp <= 0 or not re.fullmatch(r'\d+(?::\d{2}){1,2}', clock)):
                    raise ValueError('B 站投稿缺少有效的作者、日期或视频资料')
                duration = 0
                for part in clock.split(':'):
                    duration = duration * 60 + int(part)
                entries[video_id] = dict(id=video_id, title=title, duration=duration, published_at=stamp,
                                         exclusive=bool(row.get('is_charging_arc')))
            progress(f'已读取 {len(entries)}/{total} 个 B 站投稿')
            if number * size >= total:
                if len(entries) != total:
                    raise ValueError(f'B 站投稿数不一致，读取 {len(entries)} 个，预期 {total} 个')
                return list(entries.values())
            button = tab.ele('xpath://button[normalize-space(.)="下一页"]', timeout=10)
            if not button:
                raise ValueError('B 站投稿列表无法翻页，请稍后重试')
            button.click(by_js=True)
        raise ValueError('B 站投稿列表超过分页上限，请稍后重试')
    finally:
        tab.close()


def register_bilibili_catalog_entry(entry: dict, *, owner: dict, parent: str | None) -> bool:
    """Commit a new reference with its initial folder in a single metadata write."""
    from backend.core.video.bilibili_import import write_asset

    directory = study_directory(entry['id'])
    directory.mkdir(parents=True, exist_ok=True)
    with FileLock(str(directory / 'import.lock'), timeout=30):
        if (directory / 'media.json').is_file():
            return False
        write_asset(directory, 'subtitle-status', {'status': 'catalog'})
        write_asset(directory, 'media', {k: v for k, v in entry.items() if k != 'id'} | {'owner': owner, 'parent': parent})
        return True


def _read_collection(scope: BilibiliImportScope) -> tuple[str, dict, list[dict]]:
    from backend.core.video.tools import read_bilibili_api

    view = read_bilibili_api('/x/web-interface/view', {'bvid': scope.collection_seed})
    season = view.get('ugc_season') or {}
    name = season.get('title') or ''
    if str(season.get('id')) != scope.collection_id or not name:
        raise ValueError('B 站视频已不属于该合集，请同步合集后重试')
    owner = view.get('owner') or {}
    rows = {}
    for section in season.get('sections') or []:
        for episode in section.get('episodes') or []:
            arc = episode.get('arc') or {}
            video_id, title = episode.get('bvid', ''), episode.get('title')
            duration, stamp = arc.get('duration'), arc.get('pubdate')
            if (not re.fullmatch(BV_ID, video_id) or not title or type(duration) is not int
                    or type(stamp) is not int or stamp <= 0):
                raise ValueError('B 站合集缺少完整的成员资料')
            rows[video_id] = dict(id=video_id, title=title, duration=duration, published_at=stamp)
    if not rows or len(rows) != season.get('ep_count') or scope.collection_seed not in rows:
        raise ValueError('B 站未返回完整的合集成员，请稍后重试')
    return name, owner, list(rows.values())


def import_bilibili_scope(scope: BilibiliImportScope, *, progress=lambda message: None) -> dict:
    """Backfill the selected source and calendar filters, retaining all prior placements."""
    from backend.core.video.library import library_group, record_bilibili_collection
    from backend.core.video.tools import read_bilibili_api

    tree = library_group('bilibili')
    if scope.parent is not None and scope.parent not in {folder['id'] for folder in tree['folders']}:
        raise ValueError('目标目录不存在')
    known = {row['id'] for row in tree['items']}
    owner, collection_name = {}, ''
    if scope.collection_id:
        progress('正在读取 B 站合集')
        collection_name, owner, rows = _read_collection(scope)
        if scope.mid is not None and owner.get('mid') != scope.mid:
            raise ValueError('B 站合集与所选作者不一致')
    else:
        progress('正在读取 B 站投稿')
        rows = list_bilibili_uploader_videos(scope.mid, progress=progress)

    matches = []
    timezone = ZoneInfo('Asia/Shanghai')
    for row in rows:
        published = datetime.fromtimestamp(row['published_at'], timezone)
        if (scope.year is None or published.year == scope.year) and (scope.month is None or published.month == scope.month):
            matches.append(row)
    pending = [row for row in matches if row['id'] not in known]
    if pending and not scope.collection_id:
        owner = read_bilibili_api('/x/web-interface/view', {'bvid': pending[0]['id']}).get('owner') or {}
        if owner.get('mid') != scope.mid:
            raise ValueError('B 站投稿与所选作者不一致')
    if scope.collection_id and matches:
        record_bilibili_collection(scope.collection_id, collection_name, {row['id'] for row in rows}, complete=True)
    created = 0
    for index, row in enumerate(pending, 1):
        if index == 1 or index % 10 == 0:
            progress(f'正在导入视频 {index}/{len(pending)}')
        created += register_bilibili_catalog_entry(row, owner=owner, parent=scope.parent)
    return {'total': len(matches), 'created': created, 'existing': len(matches) - created}
