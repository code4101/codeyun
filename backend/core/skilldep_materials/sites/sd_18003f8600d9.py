"""Resume the public TapTap text-adventure ranking, app pages, and review pages.

Reuses verified first-round list/detail files, continues the tag pagination and fetches
missing details plus the publicly available default review page for each listed app.
Requests retain the first-round 120–180 second interval; no private API or login is used.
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

import requests

from ..acquire import register_and_verify
from ..download import USER_AGENT
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MID = 'sd-18003f8600d9'
SOURCE = 'https://www.taptap.cn/tag/%E6%96%87%E5%AD%97%E5%86%92%E9%99%A9'
ROOT = Path('F:/data/m2610skilldep/游戏/电子冒险与互动叙事游戏/TapTap 标签榜（文字冒险等）_sd-18003f8600d9/originals/sd-18003f8600d9')
MAX_BYTES = 20 * 1024**3
GAP = (120.0, 180.0)
THROTTLE_TEXTS = ('访问过于频繁', '请求过于频繁', '操作过于频繁', '限制访问', 'rate limit', 'too many requests')
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')
LOGIN_TEXTS = ('请登录后查看', '登录后查看', '请先登录', '登录后继续', '扫码登录')
PAYWALL_TEXTS = ('购买后查看', '付费后查看', '开通会员后查看', '付费内容')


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
        self.progress_at = 0.0
        self.progress_bytes = 0
        self.mpath = root / 'manifest.json'
        self.manifest = json.loads(self.mpath.read_text('utf-8')) if self.mpath.is_file() else {
            'material_id': MID, 'files': {}}
        if self.manifest.get('material_id') != MID:
            raise ValueError(f'目录 manifest 素材 ID 不匹配：{self.mpath}')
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

    def _cached_source(self, url: str) -> Path | None:
        """Find first-round files keyed by labels (tag1/tag2) rather than source URL."""
        for entry in self.manifest['files'].values():
            if entry.get('source_url') != url or not entry.get('path'):
                continue
            path = self.root / entry['path']
            if (path.is_file() and path.stat().st_size == entry.get('size_bytes')
                    and sha(path) == entry.get('sha256')):
                return path
        return None

    def report_progress(self, *, force: bool = False) -> None:
        if self.registry is None:
            return
        size, current = self.existing_bytes(), time.monotonic()
        if force or current - self.progress_at >= 600 or size - self.progress_bytes >= 1024**3:
            from ..progress import report_downloading
            report_downloading(self.registry, MID, self.root, size, source_url=SOURCE)
            self.progress_at, self.progress_bytes = current, size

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
        if any(t.lower() in head for t in LOGIN_TEXTS):
            raise Stop(f'页面要求登录，停止且不绕过: {url}', 3)
        if any(t.lower() in head for t in PAYWALL_TEXTS):
            raise Stop(f'页面要求付费，停止且不绕过: {url}', 3)
        remaining = MAX_BYTES - self.existing_bytes()
        if len(body) > remaining:
            raise Stop(f'单素材 20GB 上限将被超出，剩余 {remaining} 字节', 4)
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
        self.report_progress()

    @staticmethod
    def ids_from(body: bytes) -> list[str]:
        txt = body.decode('utf-8', 'ignore').replace('\\u002F', '/')
        return list(dict.fromkeys(re.findall(r'/app/(\d+)', txt)))

    def collect_prior_ids(self) -> None:
        for p in sorted((self.root / 'files' / 'list').glob('tag-*.html')):
            self.seen_ids.update(self.ids_from(p.read_bytes()))

    def run(self) -> dict:
        self.collect_prior_ids()
        page, found_new, listed = 1, 0, set()
        try:
            if self.registry:
                assert_open(self.registry, SOURCE)
                self.report_progress(force=True)
            while True:
                url = SOURCE if page == 1 else f'{SOURCE}?page={page}'
                rel = f'files/list/tag-{page:02d}.html'
                cached = self._cached_source(url)
                if cached is None:
                    self.save_page(url, rel, name=f'文字冒险榜第{page}页', kind='list')
                    cached = self.root / rel
                ids = self.ids_from(cached.read_bytes())
                new_ids = [app_id for app_id in ids if app_id not in listed]
                listed.update(ids)
                self.seen_ids.update(ids)
                self.all_ids.update(ids)
                for app_id in ids:
                    detail_url = f'https://www.taptap.cn/app/{app_id}'
                    if not self._existing_ok(detail_url):
                        self.save_page(detail_url, f'files/docs/app-{app_id}.html',
                                       name=f'TapTap 文字冒险 app{app_id}', kind='detail')
                        found_new += 1
                page += 1
                if not ids or not new_ids:
                    break
            for key in self.manifest['files']:
                match = re.search(r'https?://www\.taptap\.cn/app/(\d+)(?:$|[/?#])', key)
                if match:
                    self.all_ids.add(match.group(1))
            for app_id in sorted(self.all_ids, key=int):
                review_url = f'https://www.taptap.cn/app/{app_id}/review'
                if not self._existing_ok(review_url):
                    self.save_page(review_url, f'files/reviews/app-{app_id}.html',
                                   name=f'TapTap 文字冒险 app{app_id} 玩家评价', kind='reviews')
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
        note = ('TapTap 文字冒险标签榜：首轮已取榜单第 1–3 页和前 40 款详情；本轮续取其余榜单页、尚缺详情及所有榜单游戏公开 /app/{id}/review 默认评价页。'
                '评价页后续分页未纳入本轮。')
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
    parser = argparse.ArgumentParser(description='TapTap 文字冒险标签榜续采（慢速、可续跑）')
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
