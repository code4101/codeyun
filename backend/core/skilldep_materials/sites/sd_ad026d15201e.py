"""TapTap 音游标签榜续采（公开榜单页与尚未采集的游戏详情页）。

首轮路径下已有 tag-01..03 与前 40 个详情页。本适配器从缓存榜单页恢复并继续翻页，
跳过首轮已校验文件；请求间隔沿用首轮 120–180 秒。详情页给出的公开评价路由为
``/app/<id>/review``，每款抓取默认评价页；不猜测或调用未确认的私有接口。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import requests

from ..acquire import register_and_verify
from ..download import USER_AGENT
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MID = 'sd-ad026d15201e'
SOURCE = 'https://www.taptap.cn/tag/%E9%9F%B3%E6%B8%B8'
ROOT = Path('F:/data/m2610skilldep/游戏/电子音乐与节奏游戏/TapTap 标签榜（音游等）_sd-ad026d15201e/originals/sd-ad026d15201e')
MAX_BYTES = 20 * 1024**3
GAP = (120.0, 180.0)
THROTTLE_TEXTS = ('访问过于频繁', '请求过于频繁', '操作过于频繁', '限制访问', 'rate limit', 'too many requests')
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')


class Stop(RuntimeError):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


class TapTapResume:
    def __init__(self, root: Path, *, trial_limit: int | None = None):
        self.root, self.trial_limit = root, trial_limit
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update({'User-Agent': USER_AGENT, 'Accept-Language': 'zh-CN,zh;q=0.9'})
        self.last = 0.0
        self.nrequests = 0
        self.registry = None
        self.mpath = root / 'manifest.json'
        self.manifest = json.loads(self.mpath.read_text('utf-8')) if self.mpath.is_file() else {'material_id': MID, 'files': {}}
        self.manifest.setdefault('files', {})
        self.seen_ids: set[str] = set()
        self.all_ids: set[str] = set()
        self.outcome: dict = {}

    def existing_bytes(self) -> int:
        return sum(int(e.get('size_bytes') or 0) for e in self.manifest['files'].values())

    def _save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest.update(file_count=len(self.manifest['files']), payload_bytes=self.existing_bytes(), updated_at=now())
        tmp = self.mpath.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(self.manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(tmp, self.mpath)

    def _existing_ok(self, key: str) -> bool:
        e = self.manifest['files'].get(key)
        p = self.root / e['path'] if e and e.get('path') else None
        return bool(p and p.is_file() and p.stat().st_size == e.get('size_bytes') and sha(p) == e.get('sha256'))

    def request(self, url: str) -> tuple[bytes, str]:
        if self.trial_limit is not None and self.nrequests >= self.trial_limit:
            raise Stop(f'验收试跑请求上限 {self.trial_limit} 已用尽', 0)
        if self.last:
            time.sleep(max(0, self.last + random.uniform(*GAP) - time.time()))
        if self.registry:
            assert_open(self.registry, url)
        self.nrequests += 1
        try:
            r = self.session.get(url, timeout=90)
        except requests.RequestException as e:
            self.last = time.time()
            raise Stop(f'请求失败 {type(e).__name__}: {e}') from e
        self.last = time.time()
        body = r.content
        reason = throttle_reason(r.status_code, body, expect_body=True)
        if not reason and any(t.lower().encode() in body[:65536].lower() for t in THROTTLE_TEXTS):
            reason = '正文出现限流提示'
        if reason:
            if self.registry:
                trip(self.registry, url, reason)
            raise Stop(f'限流熔断 {reason}: {url}', 2)
        if r.status_code in (401, 407):
            raise Stop(f'需要登录（HTTP {r.status_code}），停止且不绕过: {url}', 3)
        if r.status_code >= 400:
            raise Stop(f'HTTP {r.status_code}: {url}')
        head = body[:65536].decode(r.encoding or 'utf-8', errors='ignore').lower()
        if any(t.lower() in head for t in CAPTCHA_TEXTS):
            raise Stop(f'页面出现验证码/安全验证，停止且不绕过: {url}', 3)
        if len(body) > MAX_BYTES - self.existing_bytes():
            raise Stop(f'单素材 20GB 上限将被超出，剩余 {MAX_BYTES - self.existing_bytes()} 字节', 4)
        return body, r.headers.get('Content-Type', '')

    def save_page(self, url: str, rel: str, *, name: str, kind: str) -> None:
        if self._existing_ok(url):
            return
        body, ctype = self.request(url)
        low = body[:65536].lower()
        if b'<html' not in low and b'<!doctype' not in low:
            raise Stop(f'响应不是预期 HTML: {url}')
        text = re.sub(rb'<[^>]+>', b' ', body[:65536]).decode('utf-8', 'ignore')
        if len(text.split()) < 20:
            raise Stop(f'页面正文过空，拒绝保存: {url}')
        dest = self.root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + '.part')
        tmp.write_bytes(body)
        os.replace(tmp, dest)
        self.manifest['files'][url] = {'path': rel, 'source_url': url, 'name': name, 'kind': kind,
                                       'size_bytes': len(body), 'sha256': sha(dest), 'content_type': ctype,
                                       'fetched_at': now()}
        self._save()

    def ids_from(self, body: bytes) -> list[str]:
        # The page's SSR Nuxt payload carries app IDs; retain the established first-round
        # /app/<id> extraction as a fallback and de-duplicate in source order.
        txt = body.decode('utf-8', 'ignore').replace('\\u002F', '/')
        return list(dict.fromkeys(re.findall(r'/app/(\d+)', txt)))

    def collect_prior_ids(self) -> None:
        for p in sorted((self.root / 'files' / 'list').glob('tag-*.html')):
            self.seen_ids.update(self.ids_from(p.read_bytes()))

    def run(self) -> dict:
        self.collect_prior_ids()
        # Re-read cached first-round list pages, so apps beyond the first 40 on those pages
        # are not lost. Trial output starts empty and naturally requests page 1 then details.
        page = 1
        found_new = 0
        listed: set[str] = set()
        try:
            while True:
                url = SOURCE if page == 1 else f'{SOURCE}?page={page}'
                rel = f'files/list/tag-{page:02d}.html'
                before = self.nrequests
                self.save_page(url, rel, name=f'音游榜第{page}页', kind='list')
                # Include newly downloaded / pre-existing page contents as the item source.
                body = (self.root / rel).read_bytes()
                ids = self.ids_from(body)
                new_ids = [i for i in ids if i not in listed]
                listed.update(ids)
                self.seen_ids.update(ids)
                self.all_ids.update(ids)
                for app_id in ids:
                    detail_url = f'https://www.taptap.cn/app/{app_id}'
                    if not self._existing_ok(detail_url):
                        self.save_page(detail_url, f'files/docs/app-{app_id}.html',
                                       name=f'TapTap 音游 app{app_id}', kind='detail')
                        found_new += 1
                page += 1
                if not ids or not new_ids:
                    break
                if self.trial_limit is not None and self.nrequests >= self.trial_limit:
                    raise Stop(f'验收试跑请求上限 {self.trial_limit} 已用尽', 0)
                if self.nrequests == before:
                    continue
            # The previously collected detail HTML establishes TapTap's public
            # per-app review route (`/app/<id>/review`). Save its server-rendered page
            # once per app; this never attempts private APIs or authentication.
            for key in self.manifest['files']:
                m = re.search(r'https?://www\.taptap\.cn/app/(\d+)(?:$|[/?#])', key)
                if m:
                    self.all_ids.add(m.group(1))
            for app_id in sorted(self.all_ids, key=int):
                review_url = f'https://www.taptap.cn/app/{app_id}/review'
                if not self._existing_ok(review_url):
                    self.save_page(review_url, f'files/reviews/app-{app_id}.html',
                                   name=f'TapTap 音游 app{app_id} 玩家评价', kind='reviews')
            self.outcome['finished'] = True
        except Stop as e:
            self.outcome.update(stopped=str(e), exit=e.code)
        except SiteBlocked as e:
            self.outcome.update(stopped=str(e), exit=2)
        except Exception as e:
            self.outcome.update(stopped=f'{type(e).__name__}: {e}', exit=1)
        self.outcome.update(requests=self.nrequests, new_app_ids=found_new, page_cursor=page,
                            bytes=self.existing_bytes(), prior_seen_app_ids=len(self.seen_ids))
        self._save()
        return self.outcome

    def register(self, out: dict) -> dict:
        note = ('TapTap 音游标签榜：首轮已取 3 个榜单页和前 40 款详情；本轮续取其余榜单页、未采详情及各款公开 /app/{id}/review 默认评价页。'
                '评价页如有后续分页，本轮只取默认页，余页待续采。')
        if out.get('stopped'):
            note += f' 本轮停止：{out["stopped"]}。'
        remaining = max(0, MAX_BYTES - self.existing_bytes())
        note += f' 单素材 20GB 上限，当前剩余 {remaining} 字节。'
        rec = {'device_id': self.registry.device_id, 'device_name': self.registry.device_name,
               'status': 'partial', 'availability': 'windows_local', 'source_url': SOURCE,
               'path': self.root.as_posix(), 'size_bytes': self.existing_bytes(),
               'manifest_path': self.mpath.as_posix(), 'manifest_sha256': sha(self.mpath), 'finished_at': now(),
               'scope': {'items': len(self.manifest['files']), 'note': note[:1900]}}
        return register_and_verify(self.registry, MID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='TapTap 音游标签榜续采（慢速、可续跑）')
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args(argv)
    trial_n, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if trial_n is not None and trial_dir:
        try:
            limit = int(trial_n)
            if limit < 0:
                raise ValueError
        except ValueError:
            parser.error('SKILLDEP_RESUME_TRIAL 必须为非负整数')
        crawler = TapTapResume(Path(trial_dir), trial_limit=limit)
        out = crawler.run()
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return out.get('exit', 0)
    from ..codehub import CodeHubSkillDep
    crawler = TapTapResume(args.root)
    crawler.registry = CodeHubSkillDep()
    out = crawler.run()
    out['registration'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    if not out['registration'].get('registered'):
        return 5
    return out.get('exit', 0)


if __name__ == '__main__':
    raise SystemExit(main())
