"""Resume the public TapTap 模拟经营 tag ranking and its public app/review pages."""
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

MID = 'sd-a6f24b5b877d'
SOURCE = 'https://www.taptap.cn/tag/%E6%A8%A1%E6%8B%9F%E7%BB%8F%E8%90%A5'
ROOT = Path('F:/data/m2610skilldep/游戏/电子模拟经营游戏/TapTap 标签榜（模拟经营等）_sd-a6f24b5b877d/originals/sd-a6f24b5b877d')
MAX_BYTES = 20 * 1024**3
FIRST_BYTES = 9618995
GAP = (120.0, 180.0)
LIMIT_TEXTS = ('访问过于频繁', '请求过于频繁', '操作过于频繁', '限制访问', 'rate limit', 'too many requests')
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')
LOGIN_TEXTS = ('请登录后查看', '登录后查看', '请先登录', '登录后继续', '扫码登录')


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


class Crawler:
    def __init__(self, root: Path, trial_limit: int | None = None):
        self.root, self.trial_limit = root, trial_limit
        self.root.mkdir(parents=True, exist_ok=True)
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update({'User-Agent': USER_AGENT, 'Accept-Language': 'zh-CN,zh;q=0.9'})
        self.last = 0.0
        self.nrequests = 0
        self.registry = None
        self.mpath = root / 'manifest.json'
        self.manifest = json.loads(self.mpath.read_text('utf-8')) if self.mpath.is_file() else {'material_id': MID, 'files': {}}
        if self.manifest.get('material_id') != MID:
            raise ValueError(f'目录 manifest 素材 ID 不匹配：{self.mpath}')
        self.manifest.setdefault('files', {})
        self.ids: set[str] = set()
        self.outcome: dict = {}

    def byte_count(self) -> int:
        return sum(int(e.get('size_bytes') or 0) for e in self.manifest['files'].values())

    def save_manifest(self) -> None:
        self.manifest.update(file_count=len(self.manifest['files']), payload_bytes=self.byte_count(), updated_at=now())
        tmp = self.mpath.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(self.manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(tmp, self.mpath)

    def valid(self, url: str) -> bool:
        # Legacy t2-2 list entries are keyed ``tag1``/``tag2``; match by source URL
        # so the first-run pages are genuinely reused instead of fetched again.
        e = self.manifest['files'].get(url)
        if e is None:
            e = next((v for v in self.manifest['files'].values() if v.get('source_url') == url), None)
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
        if not reason and any(t.encode() in body[:65536].lower() for t in LIMIT_TEXTS):
            reason = '正文出现限流提示'
        if reason:
            if self.registry:
                trip(self.registry, url, reason)
            raise Stop(f'限流熔断 {reason}: {url}', 2)
        if r.status_code in (401, 407):
            raise Stop(f'需要登录 HTTP {r.status_code}，停止且不绕过: {url}', 3)
        if r.status_code >= 400:
            raise Stop(f'HTTP {r.status_code}: {url}')
        head = body[:65536].decode(r.encoding or 'utf-8', errors='ignore').lower()
        if any(t.lower() in head for t in CAPTCHA_TEXTS):
            raise Stop(f'页面出现验证码/安全验证，停止且不绕过: {url}', 3)
        if any(t.lower() in head for t in LOGIN_TEXTS):
            raise Stop(f'页面要求登录，停止且不绕过: {url}', 3)
        if self.byte_count() + len(body) > MAX_BYTES:
            raise Stop(f'单素材 20GB 上限将被超出，余量 {max(0, MAX_BYTES-self.byte_count())} 字节', 4)
        return body, r.headers.get('Content-Type', '')

    @staticmethod
    def ids_from(body: bytes) -> list[str]:
        text = body.decode('utf-8', 'ignore').replace('\\u002F', '/')
        return list(dict.fromkeys(re.findall(r'/app/(\d+)', text)))

    def save_page(self, url: str, rel: str, name: str, kind: str) -> None:
        if self.valid(url):
            return
        body, ctype = self.request(url)
        low = body[:65536].lower()
        if b'<html' not in low and b'<!doctype' not in low:
            raise Stop(f'响应不是预期 HTML: {url}')
        if len(re.sub(rb'<[^>]+>', b' ', body[:65536]).split()) < 20:
            raise Stop(f'页面正文过空，拒绝保存: {url}')
        dest = self.root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + '.part')
        tmp.write_bytes(body)
        os.replace(tmp, dest)
        self.manifest['files'][url] = {'path': rel, 'source_url': url, 'name': name, 'kind': kind,
                                       'size_bytes': len(body), 'sha256': sha(dest), 'content_type': ctype,
                                       'fetched_at': now()}
        self.save_manifest()
        if self.registry:
            from ..progress import report_downloading
            report_downloading(self.registry, MID, self.root, self.byte_count(), source_url=SOURCE)

    def run(self) -> dict:
        for path in sorted((self.root / 'files' / 'list').glob('tag-*.html')):
            self.ids.update(self.ids_from(path.read_bytes()))
        page, listed = 1, set()
        try:
            if self.registry:
                assert_open(self.registry, SOURCE)
                from ..progress import report_downloading
                report_downloading(self.registry, MID, self.root, self.byte_count(), source_url=SOURCE)
            while True:
                url = SOURCE if page == 1 else f'{SOURCE}?page={page}'
                rel = f'files/list/tag-{page:02d}.html'
                self.save_page(url, rel, f'模拟经营榜第{page}页', 'list')
                ids = self.ids_from((self.root / rel).read_bytes())
                fresh = [i for i in ids if i not in listed]
                listed.update(ids)
                self.ids.update(ids)
                for app_id in ids:
                    self.save_page(f'https://www.taptap.cn/app/{app_id}', f'files/docs/app-{app_id}.html',
                                   f'TapTap 模拟经营 app{app_id}', 'detail')
                page += 1
                if not ids or not fresh:
                    break
            for key in self.manifest['files']:
                m = re.search(r'https?://www\.taptap\.cn/app/(\d+)(?:$|[/?#])', key)
                if m:
                    self.ids.add(m.group(1))
            for app_id in sorted(self.ids, key=int):
                self.save_page(f'https://www.taptap.cn/app/{app_id}/review', f'files/reviews/app-{app_id}.html',
                               f'TapTap 模拟经营 app{app_id} 玩家评价', 'reviews')
            self.outcome['finished'] = True
        except Stop as e:
            self.outcome.update(stopped=str(e), exit=e.code)
        except SiteBlocked as e:
            self.outcome.update(stopped=str(e), exit=2)
        except Exception as e:
            self.outcome.update(stopped=f'{type(e).__name__}: {e}', exit=1)
        self.outcome.update(requests=self.nrequests, bytes=self.byte_count(), page_cursor=page)
        self.save_manifest()
        return self.outcome

    def register(self) -> dict:
        remaining = max(0, MAX_BYTES - self.byte_count())
        note = ('TapTap 模拟经营标签榜：首轮已有榜单及前 40 款详情；续取榜单后续页、尚缺详情及全部已知榜单游戏公开 /app/{id}/review 默认评价页。'
                '评价页后续分页未纳入本轮。')
        if self.outcome.get('stopped'):
            note += f' 停止原因：{self.outcome["stopped"]}。'
        note += f' 素材上限 20 GiB，当前余量 {remaining} 字节。'
        rec = {'device_id': self.registry.device_id, 'device_name': self.registry.device_name,
               'status': 'partial', 'availability': 'windows_local', 'source_url': SOURCE,
               'path': self.root.as_posix(), 'size_bytes': self.byte_count(), 'manifest_path': self.mpath.as_posix(),
               'manifest_sha256': sha(self.mpath), 'finished_at': now(),
               'scope': {'items': len(self.manifest['files']), 'note': note[:1900]}}
        return register_and_verify(self.registry, MID, rec)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description='TapTap 模拟经营标签榜慢速续采')
    p.add_argument('--root', type=Path, default=ROOT)
    args = p.parse_args(argv)
    trial, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if trial is not None and trial_dir:
        try:
            limit = int(trial)
            if limit < 0:
                raise ValueError
        except ValueError:
            p.error('SKILLDEP_RESUME_TRIAL 必须为非负整数')
        crawler = Crawler(Path(trial_dir), limit)
        out = crawler.run()
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return out.get('exit', 0)
    from ..codehub import CodeHubSkillDep
    crawler = Crawler(args.root)
    crawler.registry = CodeHubSkillDep()
    out = crawler.run()
    out['registration'] = {k: v for k, v in crawler.register().items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out['registration'].get('registered') else 5


if __name__ == '__main__':
    raise SystemExit(main())
