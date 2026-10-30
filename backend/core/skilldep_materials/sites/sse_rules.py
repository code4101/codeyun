"""上交所本所业务规则（www.sse.com.cn/lawandrules/sselawsrules/，sd-7135c205ddb7）续采爬虫。

首轮只取了入口页 ``entry.html``，且它是 2023 年的旧壳；现行规则库在 ``/lawandrules/sselawsrules2025/``：每个栏目页把
全部条目写在隐藏的 ``#sourceHtml`` 里（``标题层级@memo@日期@memo@/sse/<路径>.shtml@memo@标题@doc@`` 重复），由前端
分页，所以不需要翻页接口。流程：先逐栏目取列表页（栏目路径取自站点菜单 ``sse_full.js``），再逐条取详情页
``.shtml``（正文 ``.allZoom``）及正文里的 pdf/doc/docx/xls/zip 等附件，沿用首轮 ``manifest.json``（``files`` 键为 URL）。

全站串行，每次请求间隔 10–15 秒，不调快。403/412/429/限流文案立即 ``site_guard.trip`` 熔断并停（退出码 2）；
验证码页停且不熔断（退出码 3）；单素材 20GB（``--max-bytes``）达到即停（退出码 4）。5xx/网络错误稍候重试，
仍失败的记入 ``errors`` 后跳过。全部条目取完登记 ``downloaded``，有缺口登记 ``partial`` + ``scope.note`` 并读回。

``uv run python -m backend.core.skilldep_materials.sites.sse_rules [--max-items N]``，重跑同一命令即续。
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
from ..page_set import CAPTCHA_TEXTS
from ..progress import report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-7135c205ddb7'
ROOT = Path('F:/data/m2610skilldep/金融/零售证券投资/上交所本所业务规则_sd-7135c205ddb7/originals/sd-7135c205ddb7')
SOURCE_URL = 'https://www.sse.com.cn/lawandrules/sselawsrules/'
SITE = 'https://www.sse.com.cn'
BASE = SITE + '/lawandrules/sselawsrules2025/'
GAP = (10.0, 15.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0 Safari/537.36')
ATT_EXTS = ('.pdf', '.doc', '.docx', '.xls', '.xlsx', '.csv', '.zip', '.rar', '.7z', '.txt', '.ppt', '.pptx', '.wps')
RETRY_WAITS = (60, 120)
# 栏目页路径（相对 BASE），取自站点菜单 sse_full.js；latest/（最新规则汇总）条目都在各栏目内，overview/ 只有两张总览图，不取
SECTIONS = (
    'stocks/exchange/', 'stocks/innovative/', 'stocks/issue/', 'stocks/mainipo/',
    'stocks/reform/', 'stocks/staripo/', 'stocks/review/firstepisode/', 'stocks/review/flap/',
    'stocks/review/recombination/', 'stocks/review/refinancing/',
    'bond/convertible/', 'bond/convertible/issue/', 'bond/convertible/listing/', 'bond/convertible/trading/',
    'bond/issue/', 'bond/listing/', 'bond/listing/assets/', 'bond/listing/corporatebond/', 'bond/review/',
    'bond/trading/cdx/', 'bond/trading/currency/', 'bond/trading/outrightrepo/', 'bond/trading/repurchase/',
    'bond/trading/tbondp/', 'bond/trading/tripartyrepo/',
    'fund/listing/', 'fund/trading/', 'reits/', 'option/', 'global/hkexsc/', 'global/slsc/',
    'trade/universal/', 'trade/specific/margin/', 'trade/specific/others/', 'trade/specific/pricerepo/',
    'trade/specific/promise/', 'trade/specific/refinancing/', 'trade/specific/repo/', 'trade/specific/xyzr/',
    'member/adequacy/', 'member/personnel/', 'charge/', 'disciplinary/', 'other/',
    'repeal/announcement/', 'repeal/rules/',
)
ROW = re.compile(r'(?P<level>[^\n@]*)\n?\s*@memo@\s*(?P<date>[^@\n]*?)\s*@memo@\s*(?P<url>[^@\s]+)\s*@memo@\s*'
                 r'(?P<title>[^@]*?)\s*@doc@', re.S)

log = logging.getLogger('sse_rules')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def hname(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:16]


def ext_of(url: str) -> str:
    name = unquote(urlsplit(url).path).rsplit('/', 1)[-1]
    return ('.' + name.rsplit('.', 1)[1].lower()) if '.' in name else ''


def parse_list(html: str, page_url: str) -> list[dict[str, str]]:
    """栏目页 ``#sourceHtml`` 里的全部条目；服务端分页的栏目（``dl > dd``）取当前页。"""
    soup = BeautifulSoup(html, 'lxml')
    node = soup.select_one('#sourceHtml')
    rows = []
    if node is not None:
        for m in ROW.finditer(node.get_text()):
            href = m.group('url').strip()
            href = href[4:] if href.startswith('/sse/') else href
            rows.append({'url': urljoin(page_url, href), 'title': m.group('title').strip(),
                         'date': m.group('date').strip(), 'level': m.group('level').strip()})
        return rows
    for dd in soup.select('dl dd'):
        a = dd.find('a', href=True)
        if a is not None:
            span = dd.find('span')
            rows.append({'url': urljoin(page_url, a['href'].strip()), 'title': a.get_text(' ', strip=True),
                         'date': span.get_text(strip=True) if span else '', 'level': ''})
    return rows


def paged_url(html: str, section_url: str, page: int) -> str | None:
    """服务端分页栏目的第 ``page`` 页（``s_list_N.shtml``）；非分页栏目返回 None。"""
    tag = BeautifulSoup(html, 'lxml').select_one('#pageParam')
    if tag is None or 'js_listPage' not in html:
        return None
    return urljoin(section_url, f's_list_{page}.shtml')


def body_attachments(html: bytes, base: str) -> list[tuple[str, str]]:
    body = BeautifulSoup(html, 'lxml').select_one('.allZoom')
    if body is None:
        return []
    atts = []
    for a in body.find_all('a', href=True):
        u = urljoin(base, a['href'].strip()).split('#')[0]
        if urlsplit(u).scheme in ('http', 'https') and ext_of(u) in ATT_EXTS:
            atts.append((u, a.get_text(' ', strip=True)))
    return list(dict.fromkeys(atts))


class SseCrawler:
    def __init__(self, registry, root: Path = ROOT, *, max_bytes: int = MAX_BYTES, progress: bool = True):
        self.reg, self.root, self.max_bytes, self.progress = registry, Path(root), max_bytes, progress
        self.mpath = self.root / 'manifest.json'
        self.m: dict[str, Any] = json.loads(self.mpath.read_text('utf-8'))
        for k, d in (('files', {}), ('errors', {}), ('meta', {}), ('items', []), ('lists', {})):
            self.m.setdefault(k, d)
        self.http = requests.Session()
        self.http.headers['User-Agent'] = UA
        self.last = 0.0
        self.n = 0
        self.stored = 0
        self.stats = {'lists': 0, 'pages': 0, 'failed': 0}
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

    def fetch(self, url: str, rel: str, *, is_page: bool = True, referer: str | None = None) -> Path | None:
        if p := self.path(url):
            return p
        r = self.get(url, expect_body=is_page, headers={'Referer': referer} if referer else None)
        if r is None:
            return None
        body, ctype = r.content, r.headers.get('Content-Type', '')
        if not body:
            self.m['errors'][url] = f'HTTP {r.status_code} 空内容'
            self.save()
            return None
        if 'html' in ctype and len(body) < 20000:
            low = body.decode('utf-8', 'ignore').lower()
            if any(t.lower() in low for t in CAPTCHA_TEXTS):
                soup = BeautifulSoup(body, 'lxml')
                for t in soup(['script', 'style', 'noscript']):
                    t.decompose()
                if len(''.join(soup.get_text().split())) < 600:
                    raise Stop(f'验证码页，停止且不绕过：{url}', 3)
        if r.status_code >= 400:
            self.m['errors'][url] = f'HTTP {r.status_code}'
            self.save()
            return None
        p = self.root / 'files' / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        part = p.with_name(p.name + '.part')
        part.write_bytes(body)
        os.replace(part, p)
        self.m['files'][url] = {'path': f'files/{rel}', 'source_url': url, 'final_url': r.url, 'size_bytes': len(body),
                                'sha256': hashlib.sha256(body).hexdigest(), 'content_type': ctype, 'fetched_at': now()}
        self.m['errors'].pop(url, None)
        self.save()
        self.stored += 1
        self.report()
        return p

    # ---- lists / details ---------------------------------------------------
    def fetch_list(self, section: str) -> bool:
        url = BASE + section
        if section in self.m['lists']:
            return True
        slug = section.strip('/').replace('/', '_')
        p = self.fetch(url, f'lists/{slug}.html', referer=SOURCE_URL)
        if p is None:
            return False
        html = p.read_text('utf-8', errors='replace')
        rows = parse_list(html, url)
        known = {r['url'] for r in self.m['items']}
        paged = paged_url(html, url, 2) is not None
        page = 2
        while paged and rows and page <= 300:  # 服务端分页：翻到空页或没有新条目为止
            purl = paged_url(html, url, page)
            pp = self.fetch(purl, f'lists/{slug}_p{page}.html', referer=url)
            more = parse_list(pp.read_text('utf-8', errors='replace'), url) if pp else []
            if not {r['url'] for r in more} - {r['url'] for r in rows}:
                break
            rows += [r for r in more if r['url'] not in {x['url'] for x in rows}]
            page += 1
        self.m['items'] += [{**r, 'section': section} for r in rows if r['url'] not in known]
        self.m['lists'][section] = {'rows': len(rows), 'pages': page - 1 if paged else 1}
        self.save()
        return True

    def fetch_article(self, row: dict[str, Any]) -> bool:
        url = row['url']
        if ext_of(url) in ATT_EXTS:  # 条目本身就是文件
            ok = self.fetch(url, f'att/{hname(url)}{ext_of(url)}', is_page=False, referer=BASE) is not None
            if ok:
                self.m['meta'][url] = {'page': url, 'attachments': []}
                self.save()
            return ok
        mm = re.search(r'/(c_\d+_\d+)\.shtml', url)
        rel = f'pages/{mm.group(1) if mm else hname(url)}.html'
        p = self.fetch(url, rel, referer=BASE + row.get('section', ''))
        if p is None:
            return False
        final = self.m['files'][url].get('final_url') or url
        meta = {'page': url, 'rel': rel, 'title': row.get('title'), 'date': row.get('date'), 'attachments': []}
        for u, text in body_attachments(p.read_bytes(), final):
            ap = self.fetch(u, f'att/{hname(u)}{ext_of(u) or ".bin"}', is_page=False, referer=url)
            meta['attachments'].append({'url': u, 'text': text, 'path': self.m['files'][u]['path'] if ap else None})
        self.m['meta'][url] = meta
        self.save()
        return True

    # ---- run / register ----------------------------------------------------
    def pending(self) -> list[dict[str, Any]]:
        return [r for r in self.m['items'] if r['url'] not in self.m['meta']]

    def pending_lists(self) -> list[str]:
        return [s for s in SECTIONS if s not in self.m['lists']]

    def run(self, max_items: int | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {'sections': len(SECTIONS), 'lists_pending_at_start': len(self.pending_lists())}
        done = 0
        try:
            for section in self.pending_lists():
                if max_items is not None and done >= max_items:
                    out['stopped'] = f'达到 --max-items {max_items}'
                    return out
                if self.bytes() >= self.max_bytes:
                    raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
                self.stats['lists' if self.fetch_list(section) else 'failed'] += 1
                done += 1
            for row in self.pending():
                if self.bytes() >= self.max_bytes:
                    raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
                if max_items is not None and done >= max_items:
                    out['stopped'] = f'达到 --max-items {max_items}'
                    return out
                self.stats['pages' if self.fetch_article(row) else 'failed'] += 1
                done += 1
                if done % 20 == 0:
                    log.info('已处理 %d（失败 %d），剩 %d 篇', done, self.stats['failed'], len(self.pending()))
            out['finished'] = not self.pending_lists()
        except Stop as exc:
            out['stopped'], out['exit'] = str(exc), exc.code
            log.error('停止：%s', exc)
        finally:
            self.save()
            out['stats'] = self.stats
            out['items'], out['pending'] = len(self.m['items']), len(self.pending())
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        left, lists_left = len(self.pending()), len(self.pending_lists())
        items = len(self.m['items']) - left
        rec: dict[str, Any] = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
            'status': 'downloaded' if not left and not lists_left else 'partial', 'path': self.root.as_posix(),
            'size_bytes': self.bytes(), 'manifest_path': self.mpath.as_posix(),
            'manifest_sha256': hashlib.sha256(self.mpath.read_bytes()).hexdigest(),
            'source_url': SOURCE_URL, 'finished_at': now()}
        if left or lists_left:
            why = '（单素材 20GB 上限已达）' if out.get('exit') == 4 else ''
            rec['scope'] = {'items': items, 'note': f'{len(SECTIONS)} 个栏目页已取 {len(SECTIONS) - lists_left} 个，规则详情页'
                                                    f'共 {len(self.m["items"])} 条，已取 {items} 条，余 {left} 条{why}，'
                                                    '重跑 sse_rules 续采。'}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.sse_rules',
                                     description='上交所本所业务规则续采（可续跑，熔断即停）')
    parser.add_argument('--max-items', type=int, help='本轮最多处理的请求单元数（试跑用；试跑不登记）')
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
    crawler = SseCrawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes, progress=not args.no_progress)
    out = crawler.run(args.max_items)
    if out.get('exit') in (2, 3):
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out['exit']
    if args.max_items is None:
        out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get('finished') or 'max-items' in str(out.get('stopped')) else out.get('exit', 1)


if __name__ == '__main__':
    raise SystemExit(main())
