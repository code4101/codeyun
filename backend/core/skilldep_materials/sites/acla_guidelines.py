"""中华全国律协律师业务操作指引（www.acla.org.cn，sd-98492662a99d）续采爬虫。

首轮（old-materials-cc/scripts/sd-98492662a99d.py，原件在 ``staging/acla-recovered-20261021``）只取到 6 篇指引正文，
“全国律协动态”栏目 29 页已翻完且无更多指引。官网没有指引专栏，本模块续扫尚未翻过的栏目列表页
（业务进阶 ``05fb…``、行业动态 ``70ac…``，``?pageNumber=N`` 翻页），标题含“操作指引”的文章才取正文
（原始 HTML + 抽出的 ``.txt``），首轮已取的 URL 跳过。目录页、出版/会议/培训类通知不计入。

全站串行，每次请求间隔 10–20 秒（同 listing_crawl 的首轮间隔，不调快）。403/412/429/限流文案立即
``site_guard.trip`` 熔断并停（退出码 2）；验证码页停且不熔断、不绕过（退出码 3）；单素材 20GB 达到即停（退出码 4）；
连续网络/5xx 失败停（退出码 5）。产出在 ``<首轮目录>/resume/``（``state.json`` 记各栏目已翻页数与候选篇目，
``files/`` 放正文，``catalog/`` 放列表页原件）。结束（非试跑）登记 ``partial`` + ``scope.note`` 并读回——
官方 72 项清单无从核对，故不登记 downloaded。

``uv run python -m backend.core.skilldep_materials.sites.acla_guidelines``，重跑同一命令即续。
试跑：环境变量 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与 ``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时只发不超过该数量的请求
（列表第 1 页 + 至多 2 篇正文；列表页无命中时用首轮已知的指引正文页验证抓取链路），产出写进试跑目录，不登记。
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
from urllib.parse import urljoin

import requests

from ..acquire import register_and_verify
from ..page_set import CAPTCHA_TEXTS
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-98492662a99d'
SITE = 'https://www.acla.org.cn/'
OUT = Path('F:/CodeYun/materials/m2610skilldependency/staging/acla-recovered-20261021')
CATALOGS = {
    '05fb418662344013b9fe273c025db721': '业务进阶',
    '70ac42d8ee6448a5a8ad1d0cd853ca29': '行业动态',
}
# 首轮已取的指引/通知正文页；试跑在列表无命中时拿它验证抓取链路
KNOWN = [
    'https://www.acla.org.cn/info/6ac4bfc62cdf427a8bb9822bfe3ce1f7',
    'https://www.acla.org.cn/info/505ba22a0d2d4b8fb8c30f63c1192ed7',
]
TITLE_RE = re.compile(r'操作指引')
NOT_BODY_RE = re.compile(r'出版|座谈|研讨|会议|培训|启动|召开|征求意见|通知|公告|宣讲|讲座|举办|发布会')
GAP = (10.0, 20.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
MAX_PAGES = 400
MIN_TEXT = 300
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36'

log = logging.getLogger('acla_guidelines')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def info_id(url: str) -> str:
    return url.rstrip('/').rsplit('/', 1)[-1]


def sha_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def list_articles(html: str, base: str) -> list[dict[str, str]]:
    """Distinct article links of one catalog page with their best (title-like) text."""
    from bs4 import BeautifulSoup
    seen: dict[str, dict[str, str]] = {}
    for item in BeautifulSoup(html, 'html.parser').select('.article-list-item'):
        for a in item.select('a[href*="/info/"]'):
            url = urljoin(base, a['href'].strip())
            text = a.get_text(' ', strip=True)
            rec = seen.setdefault(url, {'url': url, 'title': ''})
            if text and len(text) <= 100 and (TITLE_RE.search(text) or not rec['title']):
                rec['title'] = text
    return list(seen.values())


def extract_article(html: str) -> tuple[str, str, str]:
    """(title, published_at, text) of an article page; the first round used ``div.article-content``."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, 'html.parser')
    box = soup.select_one('div.article-content')
    if box is None:
        return '', '', ''
    for bad in box.select('script, style, iframe, .article-content-share'):
        bad.decompose()
    head = box.select_one('h1, .article-title')
    title = head.get_text(' ', strip=True) if head else (soup.title.get_text(strip=True) if soup.title else '')
    m = re.search(r'\d{4}-\d{2}-\d{2}(?: \d{2}:\d{2}:\d{2})?', box.get_text(' ', strip=True))
    return title, m.group(0) if m else '', box.get_text('\n', strip=True)


class Acla:
    def __init__(self, registry, *, out: Path = OUT, max_bytes: int = MAX_BYTES, max_requests: int | None = None,
                 trial: bool = False):
        self.reg, self.out, self.max_bytes, self.max_requests, self.trial = registry, Path(out), max_bytes, max_requests, trial
        self.root = self.out if trial else self.out / 'resume'
        self.state_path = self.root / 'state.json'
        self.st: dict[str, Any] = (json.loads(self.state_path.read_text('utf-8')) if self.state_path.is_file()
                                   else {})
        self.cats: dict[str, Any] = self.st.setdefault('catalogs', {})
        self.cands: dict[str, Any] = self.st.setdefault('candidates', {})
        self.known = self.first_round_urls()
        self.session = requests.Session()
        self.session.headers['User-Agent'] = UA
        self.last, self.n = 0.0, 0
        assert_open(registry, SITE)

    # ---- bookkeeping -------------------------------------------------------
    def first_round_urls(self) -> set[str]:
        urls: set[str] = set()
        for rel, key in (('manifest.json', 'items'), ('phase4/manifest.json', 'bodies')):
            p = OUT / rel
            if p.is_file():
                urls |= {x['url'] for x in json.loads(p.read_text('utf-8')).get(key, []) if x.get('url')}
        return urls

    def save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.st['updated'] = now()
        tmp = self.state_path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.st, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, self.state_path)

    def write(self, path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + '.part')
        part.write_bytes(data)
        os.replace(part, path)

    def used(self) -> int:
        return sum(p.stat().st_size for p in self.root.rglob('*') if p.is_file() and not p.name.endswith('.part'))

    # ---- network -----------------------------------------------------------
    def get(self, url: str) -> requests.Response:
        if self.max_requests is not None and self.n >= self.max_requests:
            raise Stop(f'达到请求数上限 {self.max_requests}', 0)
        if self.n % 40 == 0:
            try:
                assert_open(self.reg, url)
            except SiteBlocked as exc:
                raise Stop(str(exc)) from exc
        last_exc: Exception | None = None
        for attempt in range(4):
            if (d := self.last + random.uniform(*GAP) - time.time()) > 0:
                time.sleep(d)
            self.n += 1
            try:
                r = self.session.get(url, headers={'Referer': SITE}, timeout=(30, 120))
            except requests.RequestException as exc:
                last_exc = exc
                self.last = time.time()
                time.sleep(random.uniform(60, 180))
                continue
            self.last = time.time()
            if reason := throttle_reason(r.status_code, r.content):
                raise Stop(f'限流熔断 {reason}: {url} {trip(self.reg, url, reason)}')
            if r.status_code >= 500:
                time.sleep(random.uniform(60, 180))
                continue
            low = r.content[:60000].decode('utf-8', 'ignore').lower()
            if 'text/html' in r.headers.get('Content-Type', '') and any(t.lower() in low for t in CAPTCHA_TEXTS) \
                    and 'article-list-item' not in low and 'article-content' not in low:
                raise Stop(f'验证码页，停止且不绕过：{url}', 3)
            return r
        raise Stop(f'网络/5xx 连续失败 {url}: {last_exc}', 5)

    # ---- crawl -------------------------------------------------------------
    def scan_catalog(self, cid: str) -> None:
        c = self.cats.setdefault(cid, {'name': CATALOGS.get(cid, cid), 'next_page': 1, 'done': False})
        while not c['done'] and c['next_page'] <= MAX_PAGES:
            page = c['next_page']
            r = self.get(f'{SITE}catalog/{cid}?pageNumber={page}')
            if r.status_code != 200:
                raise Stop(f'列表页 HTTP {r.status_code}: {cid} p{page}', 5)
            arts = list_articles(r.content.decode('utf-8', 'replace'), SITE)
            if not arts:
                c['done'] = True
            elif page > 1 and arts[0]['url'] == c.get('first_url'):
                c['done'] = True  # 站点把超出末页的页号夹回末页
            else:
                self.write(self.root / 'catalog' / f'{cid}-{page}.html', r.content)
                c['first_url'] = arts[0]['url'] if page == 1 else c.get('first_url')
                c['last_first_url'] = arts[0]['url']
                for a in arts:
                    if TITLE_RE.search(a['title']) and not NOT_BODY_RE.search(a['title']) \
                            and a['url'] not in self.known:
                        self.cands.setdefault(info_id(a['url']), {**a, 'catalog': cid, 'page': page})
                c['next_page'] = page + 1
            self.save()
            if self.trial:
                return

    def do_article(self, cid_key: str) -> None:
        cand = self.cands[cid_key]
        if self.used() >= self.max_bytes:
            raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
        r = self.get(cand['url'])
        if r.status_code != 200:
            cand.update(outcome='failed', status=r.status_code, at=now())
            self.save()
            return
        html = r.content.decode('utf-8', 'replace')
        title, published, text = extract_article(html)
        if len(text) < MIN_TEXT:
            cand.update(outcome='no_content', size=len(r.content), at=now())
            self.save()
            return
        self.write(self.root / 'files' / f'{cid_key}.html', r.content)
        self.write(self.root / 'files' / f'{cid_key}.txt',
                   f'{title or cand["title"]}\n{published}\n{cand["url"]}\n\n{text}\n'.encode('utf-8'))
        cand.update(outcome='downloaded', title=title or cand['title'], published_at=published, size=len(r.content),
                    sha256=sha_of(r.content), at=now())
        self.save()

    def pending(self) -> list[str]:
        return [k for k, v in self.cands.items() if v.get('outcome') not in ('downloaded', 'no_content')]

    def scanning_left(self) -> bool:
        return any(not self.cats.get(cid, {}).get('done') for cid in CATALOGS)

    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            if self.trial:
                self.scan_catalog(next(iter(CATALOGS)))
                if len(self.pending()) < 2:
                    for u in KNOWN:
                        self.cands.setdefault(info_id(u), {'url': u, 'title': '', 'catalog': 'known'})
                for k in self.pending()[:2]:
                    self.do_article(k)
            else:
                for cid in CATALOGS:
                    self.scan_catalog(cid)
                    for k in self.pending():
                        self.do_article(k)
            out['finished'] = not self.scanning_left() and not self.pending()
        except Stop as exc:
            out['stopped'], out['exit'] = str(exc), exc.code
            log.error('停止：%s', exc)
        finally:
            self.save()
            out['requests'], out['pending'] = self.n, len(self.pending())
        return out

    # ---- register ----------------------------------------------------------
    def manifest(self) -> Path:
        files = {}
        for x in sorted(self.out.rglob('*')):
            if x.is_file() and not x.name.endswith('.part') and x.name != 'download-manifest.json':
                files[x.relative_to(self.out).as_posix()] = {'size': x.stat().st_size, 'sha256': sha_of(x.read_bytes())}
        mp = self.root / 'download-manifest.json'
        mp.write_text(json.dumps({'material_id': MATERIAL_ID, 'at': now(), 'root': self.out.as_posix(), 'files': files},
                                 ensure_ascii=False, indent=1), encoding='utf-8')
        return mp

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        got = [v for v in self.cands.values() if v.get('outcome') == 'downloaded']
        scanned = {c['name']: c['next_page'] - 1 for c in self.cats.values()}
        why = '（单素材 20GB 上限已达）' if out.get('exit') == 4 else ''
        mp = self.manifest()
        note = (f'官方指引全文 6 篇（首轮）+ 续采新增 {len(got)} 篇；官方 72 项清单无专栏可核对，故保持 partial。'
                f'续扫栏目已翻页数 {scanned}'
                + ('，栏目尚未翻完' if self.scanning_left() else '，所列栏目已翻完') + f'，待取候选 {len(self.pending())} 篇{why}。'
                + '“全国律协动态”29 页首轮已翻完且无其余指引；出版通知所列指引④ 13 篇无链接。')
        rec: dict[str, Any] = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
            'status': 'partial', 'path': self.out.as_posix(), 'size_bytes': sum(
                p.stat().st_size for p in self.out.rglob('*') if p.is_file() and not p.name.endswith('.part')),
            'manifest_path': mp.as_posix(), 'manifest_sha256': sha_of(mp.read_bytes()), 'source_url': SITE,
            'finished_at': now(), 'scope': {'items': 6 + len(got), 'note': note[-2000:]}}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.acla_guidelines',
                                 description='全国律协律师业务操作指引续采（可续跑，熔断即停）')
    ap.add_argument('--max-requests', type=int, help='本轮最多 HTTP 请求数（试跑用；不登记）')
    ap.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    ap.add_argument('--out', type=Path, default=OUT)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    trial_n, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    trial = bool(trial_n and trial_dir)
    from ..codehub import CodeHubSkillDep
    crawler = Acla(CodeHubSkillDep(), out=Path(trial_dir) if trial else args.out, max_bytes=args.max_bytes,
                   max_requests=int(trial_n) if trial else args.max_requests, trial=trial)
    out = crawler.run()
    if out.get('exit') in (2, 3, 5):
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out['exit']
    if not trial and args.max_requests is None:
        out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get('finished') or out.get('exit') == 0 or trial else out.get('exit', 1)


if __name__ == '__main__':
    raise SystemExit(main())
