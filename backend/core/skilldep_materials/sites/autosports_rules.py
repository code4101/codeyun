"""中汽摩联 运动规则栏目（www.autosports.org.cn/fasc/rules/，sd-f64a66148004）续采。

首轮（t2_2_run ``pages`` 模式）只取了入口、列表页 1-4 和 44 个页面，且没有跟进详情页里的附件（规则 PDF 在
``public-video-oss.sports.cn``），另有 ``2019/0323/245909.html`` HTTP 502。本模块按首轮落地目录的 ``manifest.json``
（page_set 格式，键为 URL）续采 scope 内未取部分：

1. 从本地列表页 1-4 取全部详情页链接（``/fasc/rules/YYYY/MMDD/N.html``，约 149 个）；
2. 逐个补取 manifest 里没有的详情页（``files/pages/``）；
3. 从每个详情页（本地或新取）解析附件链接并下载（``files/att/``），已在 manifest 且大小一致的跳过。

串行，沿用首轮间隔 10-15 秒，不调快。502 等瞬时错误等 60-180 秒重试至多 2 次，仍失败记入缺口继续。
403/412/429/限流文案/空白页立即 ``site_guard.trip`` 并停（退出码 2）；验证码页停且不熔断（退出码 3）；
单素材 20GB 上限（退出码 4）。结束登记：无缺口为 ``downloaded``，否则 ``partial`` + ``scope.note``，并读回核对。

``uv run python -m backend.core.skilldep_materials.sites.autosports_rules [--limit N] [--no-register]``，可重复运行；
``--limit N`` 只发 N 次请求且不登记（试跑）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..page_set import ATTACHMENT_EXTS, CAPTCHA_TEXTS
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-f64a66148004'
ROOT = Path('F:/data/m2610skilldep/游戏/电子体育与竞速游戏/中汽摩联 运动规则栏目_sd-f64a66148004/originals/sd-f64a66148004')
SOURCE_URL = 'https://www.autosports.org.cn/fasc/rules/'
GAP = (10, 15)  # 首轮 t2_2_run JOBS['autosports'] gap
RETRY_WAIT = (60, 180)
MAX_RETRIES = 2
TIMEOUT = (30, 900)  # 规则 PDF 可达百余 MB
GB = 1024 ** 3
MAX_BYTES = 20 * GB
DETAIL_RE = re.compile(r'/fasc/rules/\d{4}/\d{4}/\d+\.html')
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0 Safari/537.36')
NOTE_LIMIT = 2000

log = logging.getLogger('autosports_rules')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def safe(text: str, n: int = 100) -> str:
    return re.sub(r'\s+', ' ', re.sub(r'[\\/:*?"<>|\r\n\t]+', ' ', text or '')).strip().strip('.')[:n].rstrip() or 'untitled'


def detail_key(url: str) -> str:
    """首轮 manifest 的详情页键：http://www.autosports.org.cn/...。"""
    return 'http://www.autosports.org.cn' + urlsplit(url).path


class AutosportsResume:
    def __init__(self, registry, root: Path = ROOT, *, max_bytes: int = MAX_BYTES, limit: int | None = None):
        self.reg, self.root, self.max_bytes, self.limit = registry, Path(root), max_bytes, limit
        self.mpath = self.root / 'manifest.json'
        self.m = json.loads(self.mpath.read_text('utf-8'))
        self.http = requests.Session()
        self.http.headers.update({'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9'})
        self.last = 0.0
        self.requests = 0
        self.fetched = 0
        self.gaps: dict[str, str] = {}
        self.checked: set[str] = set()
        assert_open(registry, SOURCE_URL)

    # ---- manifest ----
    def has(self, key: str) -> bool:
        e = self.m['files'].get(key)
        if not e or e.get('empty'):
            return False
        p = self.root / e['path']
        return p.is_file() and p.stat().st_size == e['size_bytes']

    def total_bytes(self) -> int:
        return sum(e['size_bytes'] for e in self.m['files'].values())

    def save(self) -> None:
        self.m.update(file_count=len(self.m['files']), payload_bytes=self.total_bytes(), updated_at=now())
        tmp = self.mpath.with_name('manifest.json.tmp')
        tmp.write_text(json.dumps(self.m, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, self.mpath)

    def put(self, key: str, rel: str, body: bytes, ctype: str, **meta: Any) -> None:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        part = p.with_name(p.name + '.part')
        part.write_bytes(body)
        os.replace(part, p)
        self.m['files'][key] = {'path': rel, 'source_url': key, 'size_bytes': len(body),
                                'sha256': hashlib.sha256(body).hexdigest(), 'content_type': ctype,
                                'fetched_at': now(), **meta}
        self.fetched += 1
        self.save()

    # ---- http ----
    def get(self, url: str) -> requests.Response | None:
        """串行 GET；瞬时错误重试后返回 None（记缺口由调用方做）。限流/验证码抛 Stop。"""
        host = urlsplit(url).hostname or ''
        if host not in self.checked:
            assert_open(self.reg, url)
            self.checked.add(host)
        if self.limit is not None and self.requests >= self.limit:
            raise Stop('达到 --limit 请求数，试跑结束', 0)
        for attempt in range(MAX_RETRIES + 1):
            if (d := self.last + random.uniform(*GAP) - time.time()) > 0:
                time.sleep(d)
            self.requests += 1
            try:
                resp = self.http.get(url, timeout=TIMEOUT)
            except requests.RequestException as exc:
                self.last = time.time()
                err = f'{type(exc).__name__}'
            else:
                self.last = time.time()
                if reason := throttle_reason(resp.status_code, resp.content, expect_body=resp.status_code == 200):
                    raise Stop(f'限流熔断 {reason}: {url} {trip(self.reg, url, reason)}')
                if 'html' in resp.headers.get('Content-Type', ''):
                    low = resp.content[:20000].decode('utf-8', 'ignore').lower()
                    if any(t.lower() in low for t in CAPTCHA_TEXTS):
                        raise Stop(f'验证码页，停止且不绕过：{url}', 3)
                if resp.status_code == 200:
                    return resp
                err = f'HTTP {resp.status_code}'
                if resp.status_code not in (500, 502, 503, 504):
                    self.gaps[url] = err
                    return None
            if attempt == MAX_RETRIES:
                self.gaps[url] = err
                return None
            wait = random.uniform(*RETRY_WAIT)
            log.warning('%s %s，%.0f 秒后重试', url, err, wait)
            time.sleep(wait)
        return None

    # ---- discovery ----
    def list_pages(self) -> list[Path]:
        files = self.m['files']
        paths = [self.root / files['https://www.autosports.org.cn/fasc/rules/']['path']]
        for n in range(2, 5):
            e = files.get(f'https://www.autosports.org.cn/fasc/rules/list_2276_{n}.html')
            if e:
                paths.append(self.root / e['path'])
        return paths

    def detail_urls(self) -> list[str]:
        seen: dict[str, None] = {}
        for p in self.list_pages():
            for href in re.findall(r'href="([^"]+)"', p.read_text('utf-8', errors='ignore')):
                path = urlsplit(urljoin(SOURCE_URL, href)).path
                if DETAIL_RE.fullmatch(path):
                    seen[detail_key(path)] = None
        return list(seen)

    def attachments(self, page_url: str, body: bytes) -> list[tuple[str, str]]:
        out: dict[str, str] = {}
        for a in BeautifulSoup(body, 'html.parser').find_all('a', href=True):
            u = urljoin(page_url, a['href'].strip()).split('#')[0]
            if urlsplit(u).scheme in ('http', 'https') and urlsplit(u).path.lower().endswith(ATTACHMENT_EXTS):
                out.setdefault(u, safe(a.get_text(' ', strip=True), 60))
        return list(out.items())

    # ---- run ----
    def fetch_attachment(self, page_key: str, url: str, title: str) -> None:
        if self.has(url):
            return
        if self.total_bytes() >= self.max_bytes:
            raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
        resp = self.get(url)
        if resp is None:
            return
        name = safe(unquote(urlsplit(url).path.rsplit('/', 1)[-1]))
        if url.lower().split('?')[0].endswith('.pdf') and not resp.content.startswith(b'%PDF'):
            self.gaps[url] = f'HTTP 200 但不是 PDF（{resp.headers.get("Content-Type", "")}）'
            return
        did = page_key.rsplit('/', 1)[-1].removesuffix('.html')
        self.put(url, f'files/att/{did}_{name}', resp.content, resp.headers.get('Content-Type', ''),
                 kind='att', link_title=title, page=page_key)
        self.gaps.pop(url, None)

    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            details = self.detail_urls()
            out['details_total'] = len(details)
            for key in details:
                if not self.has(key):
                    if self.total_bytes() >= self.max_bytes:
                        raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
                    resp = self.get(key)
                    if resp is None:
                        continue
                    rel = f'files/pages/{key.rsplit("/", 1)[-1]}'
                    self.put(key, rel, resp.content, resp.headers.get('Content-Type', ''), kind='page', link_title='')
                    self.gaps.pop(key, None)
                    log.info('页面 %s', key)
                body = (self.root / self.m['files'][key]['path']).read_bytes()
                for url, title in self.attachments(key, body):
                    self.fetch_attachment(key, url, title)
        except Stop as exc:
            out['stopped'], out['exit'] = str(exc), exc.code
            log.error('停止：%s', exc)
        # 缺口以当前 manifest 为准：已补取的不再算
        self.gaps = {u: g for u, g in self.gaps.items() if not self.has(u)}
        out['fetched'] = self.fetched
        out['gaps'] = dict(self.gaps)
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        details = self.detail_urls()
        missing_pages = [u for u in details if not self.has(u)]
        atts = [e for e in self.m['files'].values() if e.get('kind') == 'att']
        left = dict(self.gaps)
        sha = hashlib.sha256(self.mpath.read_bytes()).hexdigest()
        rec: dict[str, Any] = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
            'status': 'partial' if (left or missing_pages or out.get('stopped')) else 'downloaded',
            'path': self.root.as_posix(), 'size_bytes': self.total_bytes(), 'manifest_path': self.mpath.as_posix(),
            'manifest_sha256': sha, 'source_url': SOURCE_URL, 'finished_at': now()}
        base = (f'列表页 1-4、详情页 {len(details) - len(missing_pages)}/{len(details)}、详情页附件 PDF {len(atts)} 个已取'
                f'（{len(self.m["files"])} 个文件已核验）')
        if rec['status'] == 'partial':
            miss = '；'.join(f'{u} {left.get(u, "未取")}' for u in (missing_pages + [u for u in left if u not in missing_pages]))
            stop = f'；中途停止：{out["stopped"]}' if out.get('stopped') else ''
            rec['scope'] = {'items': len(self.m['files']), 'note': f'{base}。缺口：{miss}{stop}'[:NOTE_LIMIT]}
        else:
            rec['scope'] = {'items': len(self.m['files']), 'note': base}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.autosports_rules',
                                     description='中汽摩联运动规则续采：补详情页与附件（可续跑，熔断即停）')
    parser.add_argument('--limit', type=int, metavar='N', help='最多发 N 次请求（试跑；试跑不登记）')
    parser.add_argument('--no-register', action='store_true')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    from ..codehub import CodeHubSkillDep
    try:
        crawler = AutosportsResume(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes, limit=args.limit)
    except SiteBlocked as exc:
        print(str(exc))
        return 2
    out = crawler.run()
    code = out.get('exit', 0)
    if code in (2, 3):
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return code
    if args.limit is None and not args.no_register:
        out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return code if code != 0 or not out.get('stopped') else 0


if __name__ == '__main__':
    raise SystemExit(main())
