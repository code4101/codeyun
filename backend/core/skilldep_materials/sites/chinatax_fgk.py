"""国家税务总局政策法规库（fgk.chinatax.gov.cn，sd-0b0428dcaebf）全文页续采爬虫。

首轮（dl-3 chinatax 线）已把 8 个栏目的列表接口走完（``manifest.json`` 的 ``items`` 共 5023 条），全文页取到一半
就中断；本模块只补 ``items`` 里还没有 ``meta[url]`` 的全文页，连同正文图片与正文附件，沿用首轮 manifest 格式
（``files`` / ``meta`` / ``redirect_stubs``），所以首轮的整理脚本（``fin_fgk.py``）可直接接着用。

首轮节奏不调快：全站（fgk / www.chinatax.gov.cn）串行，每次请求间隔 10–12.5 秒。403/412/429/限流文案立即
``site_guard.trip`` 熔断并停（退出码 2）；验证码页停且不熔断（退出码 3）；单素材 20GB（``--max-bytes``）达到即停
（退出码 4）并登记 partial 写明余量。5xx/网络错误稍候重试，仍失败的记入 ``errors`` 后跳过。全部条目有全文页后登记
``downloaded``（有缺口则 ``partial`` + ``scope.note``）并读回。

``uv run python -m backend.core.skilldep_materials.sites.chinatax_fgk [--max-items N]``，重跑同一命令即续。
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
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..page_set import CAPTCHA_TEXTS, empty_reason
from ..progress import report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-0b0428dcaebf'
ROOT = Path('F:/data/m2610skilldep/金融/个人税务与社保/国家税务总局政策法规库_sd-0b0428dcaebf/originals/sd-0b0428dcaebf')
SOURCE_URL = 'https://fgk.chinatax.gov.cn/zcfgk/c100009/listflfg.html'
ENTRY = SOURCE_URL
SELECTOR = '.arctips'
GAP = (10.0, 12.5)  # 首轮间隔，全站串行
GB = 1024 ** 3
MAX_BYTES = 20 * GB
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0 Safari/537.36')
ATT_EXTS = ('.pdf', '.doc', '.docx', '.xls', '.xlsx', '.csv', '.zip', '.rar', '.7z', '.txt', '.ppt', '.pptx',
            '.wps', '.et', '.ofd')
IMG_EXTS = ('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp')
JS_REDIRECT = re.compile(rb"window\.open\(\s*['\"]([^'\"]+)['\"]")
RETRY_WAITS = (60, 120)

log = logging.getLogger('chinatax_fgk')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def ext_of(url: str) -> str:
    path = unquote(urlsplit(url).path).lower()
    for v in parse_qs(urlsplit(url).query).get('filename', []) + parse_qs(urlsplit(url).query).get('fileName', []):
        if '.' in v:
            return '.' + v.rsplit('.', 1)[1].lower()
    return ('.' + path.rsplit('.', 1)[1]) if '.' in path.rsplit('/', 1)[-1] else ''


def hname(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:16]


def body_parts(html: bytes, base: str) -> tuple[int | None, list[str], list[tuple[str, str]]]:
    """(正文字数, 正文图片 URL, [(附件 URL, 链接文字)])，与首轮 ctlib.body_parts 一致。"""
    body = BeautifulSoup(html, 'lxml').select_one(SELECTOR)
    if body is None:
        return None, [], []
    for t in body(['script', 'style', 'noscript']):
        t.decompose()
    imgs = []
    for im in body.find_all('img'):
        src = (im.get('src') or '').strip()
        if not src or src.startswith('data:'):
            continue
        u = urljoin(base, src)
        if '/module/jslib/icons/' in u or '/images/' in urlsplit(u).path[:8]:
            continue
        imgs.append(u)
    atts = []
    for a in body.find_all('a', href=True):
        u = urljoin(base, a['href'].strip()).split('#')[0]
        if urlsplit(u).scheme in ('http', 'https') and (ext_of(u) in ATT_EXTS or 'downfile.jsp' in u):
            atts.append((u, a.get_text(' ', strip=True)))
    return len(''.join(body.get_text().split())), list(dict.fromkeys(imgs)), list(dict.fromkeys(atts))


class FgkCrawler:
    def __init__(self, registry, root: Path = ROOT, *, max_bytes: int = MAX_BYTES, progress: bool = True):
        self.reg, self.root, self.max_bytes, self.progress = registry, Path(root), max_bytes, progress
        self.mpath = self.root / 'manifest.json'
        self.m: dict[str, Any] = json.loads(self.mpath.read_text('utf-8'))
        for k in ('files', 'errors', 'meta'):
            self.m.setdefault(k, {})
        self.http = requests.Session()
        self.http.headers['User-Agent'] = UA
        self.last = 0.0
        self.n = 0
        self.stored = 0
        self.stats = {'pages': 0, 'failed': 0}
        assert_open(registry, SOURCE_URL)

    # ---- bookkeeping -------------------------------------------------------
    def bytes(self) -> int:
        return sum(e['size_bytes'] for e in self.m['files'].values())

    def save(self) -> None:
        self.m.update(file_count=len(self.m['files']), payload_bytes=self.bytes(), updated_at=now())
        tmp = self.mpath.with_name('manifest.json.tmp')
        tmp.write_text(json.dumps(self.m, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, self.mpath)

    def path(self, key: str) -> Path | None:
        e = self.m['files'].get(key)
        p = self.root / e['path'] if e else None
        return p if p and p.is_file() and p.stat().st_size == e['size_bytes'] else None

    def report(self, force: bool = False) -> None:
        if self.progress and (force or self.stored % 25 == 0):
            report_downloading(self.reg, MATERIAL_ID, self.root, self.bytes(), source_url=SOURCE_URL)

    # ---- network -----------------------------------------------------------
    def get(self, url: str, *, expect_body: bool = True, **kw) -> requests.Response | None:
        self.n += 1
        if self.n % 40 == 1:
            try:
                assert_open(self.reg, url)
            except SiteBlocked as exc:
                raise Stop(str(exc)) from exc
        resp = None
        for wait in (*RETRY_WAITS, None):
            if (d := self.last + random.uniform(*GAP) - time.time()) > 0:
                time.sleep(d)
            try:
                resp = self.http.get(url, timeout=60, **kw)
            except requests.RequestException as exc:
                self.last = time.time()
                if wait is None:
                    self.m['errors'][url] = f'{type(exc).__name__}: {exc}'[:200]
                    return None
                time.sleep(wait)
                continue
            self.last = time.time()
            if resp.status_code < 500 or wait is None:
                break
            time.sleep(wait)
        assert resp is not None
        if reason := throttle_reason(resp.status_code, resp.content, expect_body=expect_body):
            raise Stop(f'限流熔断 {reason}: {url} {trip(self.reg, url, reason)}')
        return resp

    def fetch(self, url: str, rel: str, *, key: str | None = None, check_empty: bool = True,
              referer: str | None = None) -> Path | None:
        key = key or url
        if p := self.path(key):
            return p
        # 空白页才算静默限流；图片/附件是二进制，空 200 只是文件本身坏了，记入 errors 跳过
        r = self.get(url, expect_body=check_empty, headers={'Referer': referer} if referer else None)
        if r is None:
            return None
        if not r.content:
            self.m['errors'][key] = f'HTTP {r.status_code} 空内容'
            self.save()
            return None
        body, ctype = r.content, r.headers.get('Content-Type', '')
        if 'html' in ctype and len(body) < 20000:
            low = body.decode('utf-8', 'ignore').lower()
            if any(t.lower() in low for t in CAPTCHA_TEXTS):
                soup = BeautifulSoup(body, 'lxml')
                for t in soup(['script', 'style', 'noscript']):
                    t.decompose()
                if len(''.join(soup.get_text().split())) < 600:  # 真验证码页是近乎空的壳
                    raise Stop(f'验证码页，停止且不绕过：{url}', 3)
        if r.status_code >= 400:
            self.m['errors'][key] = f'HTTP {r.status_code}'
            self.save()
            return None
        p = self.root / 'files' / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        part = p.with_name(p.name + '.part')
        part.write_bytes(body)
        os.replace(part, p)
        e = {'path': f'files/{rel}', 'source_url': url, 'final_url': r.url, 'size_bytes': len(body),
             'sha256': hashlib.sha256(body).hexdigest(), 'content_type': ctype, 'fetched_at': now()}
        if check_empty and (em := empty_reason(body, ctype, url)):
            e['empty'] = em
        if 'content-disposition' in {k.lower() for k in r.headers}:
            e['content_disposition'] = r.headers.get('Content-Disposition')
        self.m['files'][key] = e
        self.m['errors'].pop(key, None)
        self.save()
        self.stored += 1
        self.report()
        return p

    # ---- one article -------------------------------------------------------
    def fetch_article(self, row: dict[str, Any]) -> bool:
        url = row['url']
        mm = re.search(r'/zcfgk/(c\d+)/(c\d+)/content', url)
        rel = f'pages/{mm.group(1)}/{mm.group(2)}.html' if mm else f'pages/x/{hname(url)}.html'
        p = self.fetch(url, rel, referer=ENTRY)
        if p is None:
            return False
        chars, imgs, atts = body_parts(p.read_bytes(), self.m['files'][url].get('final_url') or url)
        meta = {'page': url, 'rel': rel, 'body_chars': chars, 'images': {}, 'attachments': []}
        for u in imgs:
            ext = ext_of(u) if ext_of(u) in IMG_EXTS else '.img'
            if self.fetch(u, f'img/{hname(u)}{ext}', check_empty=False, referer=url) is not None:
                meta['images'][u] = self.m['files'][u]['path']
        for u, text in atts:
            arel = f'att/{hname(u)}{ext_of(u) or ".bin"}'
            ap = self.fetch(u, arel, check_empty=False, referer=url)
            if ap is not None and u in self.m['files'] and ap.stat().st_size < 2048 and (m := JS_REDIRECT.search(ap.read_bytes())):
                # hanweb downfile.jsp 回一段 <script>window.open('真文件')</script>：跟过去
                real = urljoin(u, m.group(1).decode('utf-8', 'ignore'))
                stub = self.m['files'].pop(u)
                self.m.setdefault('redirect_stubs', {})[u] = {'to': real, **stub}
                ap.unlink()
                ap = self.fetch(real, f'att/{hname(u)}{ext_of(u) or ext_of(real) or ".bin"}', key=u, check_empty=False,
                                referer=url)
                if ap is not None:
                    self.m['files'][u]['redirected_to'] = real
            meta['attachments'].append({'url': u, 'text': text, 'path': self.m['files'][u]['path'] if ap else None})
        self.m['meta'][url] = meta
        self.save()
        return True

    # ---- run / register ----------------------------------------------------
    def pending(self) -> list[dict[str, Any]]:
        return [r for r in self.m['items'] if r['url'] not in self.m['meta']]

    def run(self, max_items: int | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {'total': len(self.m['items']), 'pending_at_start': len(self.pending())}
        try:
            for row in self.pending():
                if self.bytes() >= self.max_bytes:
                    raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
                if max_items is not None and self.stats['pages'] + self.stats['failed'] >= max_items:
                    out['stopped'] = f'达到 --max-items {max_items}'
                    break
                self.stats['pages' if self.fetch_article(row) else 'failed'] += 1
                if (self.stats['pages'] + self.stats['failed']) % 20 == 0:
                    log.info('已处理 %d 篇（失败 %d），剩 %d', self.stats['pages'], self.stats['failed'], len(self.pending()))
            else:
                out['finished'] = True
        except Stop as exc:
            out['stopped'], out['exit'] = str(exc), exc.code
            log.error('停止：%s', exc)
        finally:
            self.save()
            out['stats'] = self.stats
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        left = len(self.pending())
        items = len(self.m['items']) - left
        rec: dict[str, Any] = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
            'status': 'downloaded' if left == 0 else 'partial', 'path': self.root.as_posix(), 'size_bytes': self.bytes(),
            'manifest_path': self.mpath.as_posix(), 'manifest_sha256': hashlib.sha256(self.mpath.read_bytes()).hexdigest(),
            'source_url': SOURCE_URL, 'finished_at': now()}
        if left:
            why = '（单素材 20GB 上限已达）' if out.get('exit') == 4 else ''
            rec['scope'] = {'items': items, 'note': f'8 栏目共 {len(self.m["items"])} 篇，已取全文页 {items} 篇，余 {left} 篇{why}，'
                                                    '重跑 chinatax_fgk 续采。'}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.chinatax_fgk',
                                     description='国家税务总局政策法规库全文页续采（可续跑，熔断即停）')
    parser.add_argument('--max-items', type=int, help='本轮最多处理的篇数（试跑用；试跑不登记）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--no-progress', action='store_true', help='不上报 downloading 进度')
    parser.add_argument('--log', type=Path)
    args = parser.parse_args(argv)
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if args.log:
        args.log.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(args.log, encoding='utf-8'))
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s', handlers=handlers)
    from ..codehub import CodeHubSkillDep
    crawler = FgkCrawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes, progress=not args.no_progress)
    out = crawler.run(args.max_items)
    if out.get('exit') in (2, 3):  # 熔断/验证码：不登记，原样退出
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out['exit']
    if args.max_items is None:
        out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get('finished') or 'max-items' in str(out.get('stopped')) else out.get('exit', 1)


if __name__ == '__main__':
    raise SystemExit(main())
