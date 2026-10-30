"""法答网精选答问（sd-e913a4f72f42）续采：补首轮只取到第一批的缺口。

各批页面无上下篇导航，但最高法官网站内搜索 ``/search.html?content=法答网&page=N`` 是服务端渲染的公开列表，
按标题 ``法答网精选答问（第N批）…`` 筛出各批详情页（xiangqing/<id>.html）后逐批取。
每批存原始 HTML（``files/pages/fada-<id>.html``）与正文 txt（``#zoom``），写入首轮 ``manifest.json``（键 ``p:<url>``），
首轮已取的第一批跳过，已核验的文件重跑即跳过。

请求间隔 10–16 秒（首轮 dl3 的间隔，不调快）。403/412/429/限流文案 → ``site_guard.trip`` 熔断并停（退出码 2）；
验证码/登录页 → 停且不熔断（退出码 3）；单素材 20GB 达到即停（退出码 4）；内容不是预期文章 → 退出码 1。

``uv run python -m backend.core.skilldep_materials.sites.court_fadawang``

验收试跑：环境变量 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与 ``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 同时给出时，
只发不超过该数量的请求（搜索第 1 页 + 若干详情），产出写进该目录，不写正式目录、不登记 CodeHub。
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
from urllib.parse import quote, urljoin

import requests
from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..download import USER_AGENT
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-e913a4f72f42'
ROOT = Path('F:/data/m2610skilldep/法律/诉讼律师/法答网精选答问 32 批_sd-e913a4f72f42/originals/sd-e913a4f72f42')
SOURCE_URL = 'https://www.court.gov.cn/zixun/xiangqing/426272.html'
SEARCH_URL = 'https://www.court.gov.cn/search.html?content=' + quote('法答网') + '&page={page}'
MAX_SEARCH_PAGES = 10
GAP = (10.0, 16.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
RETRY_WAITS = (60, 120)
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')
TITLE_RE = re.compile(r'^法答网精选答问（第[〇零一二三四五六七八九十百]+批）')
ARTICLE_RE = re.compile(r'/zixun/xiangqing/(\d+)\.html')
FIRST_URL = SOURCE_URL

log = logging.getLogger('court_fadawang')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def parse_search(html: str, base: str) -> list[tuple[str, str]]:
    """搜索结果页 → [(详情页 URL, 标题)]，只留各批答问。"""
    out = []
    for a in BeautifulSoup(html, 'lxml').find_all('a', href=True):
        title = re.sub(r'\s+', '', a.get_text())
        if ARTICLE_RE.search(a['href']) and TITLE_RE.match(title):
            out.append((urljoin(base, a['href']), title))
    return out


def parse_article(html: str) -> tuple[str, str]:
    s = BeautifulSoup(html, 'lxml')
    title = s.title.get_text(strip=True).split(' - ')[0] if s.title else ''
    body = s.select_one('#zoom')
    return title, body.get_text('\n', strip=True) if body else ''


class Crawler:
    def __init__(self, registry, root: Path, *, max_bytes: int = MAX_BYTES, trial: int | None = None):
        self.reg, self.root, self.max_bytes, self.trial = registry, Path(root), max_bytes, trial
        self.mpath = self.root / 'manifest.json'
        self.m: dict[str, Any] = (json.loads(self.mpath.read_text('utf-8')) if self.mpath.is_file()
                                  else {'material_id': MATERIAL_ID, 'files': {}})
        self.requests = 0
        self.last = 0.0
        self.session = requests.Session()
        self.session.headers['User-Agent'] = USER_AGENT
        if self.reg:
            assert_open(self.reg, SOURCE_URL)

    def bytes(self) -> int:
        return sum(e['size_bytes'] for e in self.m['files'].values())

    def save(self) -> None:
        self.m.update(file_count=len(self.m['files']), payload_bytes=self.bytes(), updated_at=now())
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.mpath.with_name('manifest.json.tmp')
        tmp.write_text(json.dumps(self.m, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, self.mpath)

    def have(self, url: str) -> bool:
        e = self.m['files'].get('p:' + url)
        p = self.root / e['path'] if e else None
        return bool(p and p.is_file() and p.stat().st_size == e['size_bytes'] and sha256_of(p) == e['sha256'])

    def get(self, url: str) -> bytes:
        if self.trial is not None and self.requests >= self.trial:
            raise Stop(f'达到试跑请求上限 {self.trial}', 0)
        for wait in (*RETRY_WAITS, None):
            if (d := self.last + random.uniform(*GAP) - time.time()) > 0:
                time.sleep(d)
            self.requests += 1
            try:
                r = self.session.get(url, timeout=60)
                status, body = r.status_code, r.content
            except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
                status, body = 0, str(exc).encode('utf-8', 'ignore')
            self.last = time.time()
            if reason := throttle_reason(status, body[:65536], expect_body=status == 200):
                tripped = trip(self.reg, url, reason) if self.reg else {'tripped': False, 'trial': True}
                raise Stop(f'限流熔断 {reason}: {tripped}')
            if status == 200:
                low = body.decode('utf-8', 'ignore').lower()
                if any(t in low for t in CAPTCHA_TEXTS) and 'id="zoom"' not in low and 'search_list' not in low:
                    raise Stop(f'{url} 出现验证码，停止且不绕过', 3)
                return body
            if status in (401, 407):
                raise Stop(f'{url} 需要登录（HTTP {status}），停止且不绕过', 3)
            if wait is None or (status and status not in (500, 502, 503, 504)):
                raise Stop(f'{url} 失败（HTTP {status}）', 1)
            time.sleep(wait)
        raise Stop(f'{url} 失败', 1)

    def store(self, key: str, url: str, rel: str, data: bytes, **meta: Any) -> None:
        dest = self.root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + '.part')
        part.write_bytes(data)
        os.replace(part, dest)
        self.m['files'][key] = {
            'path': rel, 'source_url': url, 'size_bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
            'fetched_at': now(), **meta}

    def discover(self) -> list[tuple[str, str]]:
        found: dict[str, str] = {}
        for page in range(1, MAX_SEARCH_PAGES + 1):
            url = SEARCH_URL.format(page=page)
            html = self.get(url).decode('utf-8', 'ignore')
            if 'search_list' not in html:
                raise Stop(f'{url} 不是搜索结果页，疑似错误页', 1)
            for u, t in parse_search(html, url):
                found.setdefault(u, t)
            log.info('搜索第 %d 页，累计 %d 批', page, len(found))
            if self.trial is not None or 'class="next"' not in html:
                break
        return list(found.items())

    def fetch_article(self, url: str) -> None:
        body = self.get(url)
        t, text = parse_article(body.decode('utf-8', 'ignore'))
        if not TITLE_RE.match(t) or len(text) < 500:
            raise Stop(f'{url} 内容不是预期的答问正文（标题 {t!r}，正文 {len(text)} 字），疑似错误页', 1)
        if self.bytes() + len(body) > self.max_bytes:
            raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
        aid = ARTICLE_RE.search(url).group(1)
        self.store('p:' + url, url, f'files/pages/fada-{aid}.html', body, kind='article', title=t)
        self.store('t:' + url, url, f'files/pages/fada-{aid}.txt', f'{t}\n{url}\n\n{text}\n'.encode('utf-8'),
                   kind='text', title=t)
        self.save()

    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        items: list[tuple[str, str]] = []
        try:
            items = self.discover()
            out['discovered'] = len(items)
            for url, title in items:
                if url == FIRST_URL or self.have(url):
                    continue
                self.fetch_article(url)
                log.info('完成 %s %s，累计 %d 字节', title, url, self.bytes())
            out['finished'] = True
        except Stop as exc:
            out['stopped'] = str(exc)
            if exc.code:
                out['exit'] = exc.code
        except SiteBlocked as exc:
            out['stopped'], out['exit'] = str(exc), 2
        finally:
            out['pending'] = [u for u, _ in items if u != FIRST_URL and not self.have(u)]
            out['bytes'] = self.bytes()
            if self.m['files']:
                self.save()
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        batches = len({e['source_url'] for e in self.m['files'].values() if e.get('kind') != 'text'
                       and e['source_url'] != FIRST_URL}) + 1
        note = (f'已取法答网精选答问 {batches} 批正文页（HTML+txt），经最高法官网站内搜索“法答网”逐批发现'
                '（各批页面无互链，搜索结果为唯一公开索引）。')
        if out['pending'] or not out.get('finished'):
            note += f' 另有 {len(out["pending"])} 批未取。'
        rec = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
            'status': 'partial' if out['pending'] or not out.get('finished') else 'downloaded',
            'path': self.root.as_posix(), 'size_bytes': self.bytes(), 'manifest_path': self.mpath.as_posix(),
            'manifest_sha256': hashlib.sha256(self.mpath.read_bytes()).hexdigest(),
            'source_url': SOURCE_URL, 'finished_at': now()}
        if rec['status'] == 'partial':
            rec['scope'] = {'items': batches, 'note': note[:2000]}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.court_fadawang',
                                     description='法答网精选答问续采（可续跑，熔断即停）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    trial_n, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if trial_n and trial_dir:
        crawler = Crawler(None, Path(trial_dir), max_bytes=args.max_bytes, trial=int(trial_n))
        out = crawler.run()
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out.get('exit', 0)
    from ..codehub import CodeHubSkillDep
    crawler = Crawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes)
    out = crawler.run()
    if out.get('exit') in (1, 2, 3):
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out['exit']
    out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return out.get('exit', 0)


if __name__ == '__main__':
    raise SystemExit(main())
