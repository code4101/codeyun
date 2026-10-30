"""财政部中央预决算公开平台「中央部门预决算」续采（sd-4d7b731512b5）。

入口页只列了第一页，首轮 2,871,364 字节只包含入口页和 3 个直接 PDF；本模块继续抓取
「部门决算」「部门预算」两个栏目的全部静态分页（当前各 35 页），逐个进入各部门官网页面，
保存页面正文并下载页内 PDF/Office 附件。已有文件按首轮 manifest 与 ``resume-manifest.json``
跳过，中断后可继续。请求间隔沿用首轮的 10–16 秒；403/412/429 或限流文案通过
``site_guard.trip`` 熔断并停止；登录/验证码不绕过，以非零退出。单素材上限 20GB。

``uv run python -m backend.core.skilldep_materials.sites.sd_4d7b731512b5``

试跑契约：同时设置 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与
``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时，只抓第 1 个列表页和少量条目，产出写入该目录，
不写正式目录、不登记 CodeHub。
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
from typing import Any
from urllib.parse import quote, unquote, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..progress import bytes_on_disk, report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-4d7b731512b5'
ROOT = Path('F:/data/m2610skilldep/通用办公/建模与决策支持/财政部中央预决算公开平台 部门预决算_sd-4d7b731512b5/originals/sd-4d7b731512b5')
SOURCE_URL = 'https://www.mof.gov.cn/zyyjsgkpt/zybmyjs/'
SECTIONS = (
    ('决算', 'https://www.mof.gov.cn/zyyjsgkpt/zybmyjs/bmjs/bumenjuesuan/'),
    ('预算', 'https://www.mof.gov.cn/zyyjsgkpt/zybmyjs/bmys/bumenyusuan/'),
)
MANIFEST = 'resume-manifest.json'
FIRST_MANIFEST = 'manifest.json'
GAP = (10.0, 16.0)
RETRY_WAITS = (60.0, 180.0)
MAX_RETRIES = 2
MAX_PAGES = 40
TRIAL_ITEMS = 2
GB = 1024 ** 3
MAX_BYTES = 20 * GB
CHUNK = 1 << 18
TRANSIENT_STATUSES = {500, 502, 503, 504}
DOC_EXTS = {'.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.wps', '.et', '.ofd',
            '.zip', '.rar', '.7z', '.csv'}
DOC_RE = re.compile(r'\.(?:pdf|docx?|xlsx?|pptx?|wps|et|ofd|zip|rar|7z|csv)(?:$|[?#])', re.I)
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')
CONTENT_SELECTORS = ('.TRS_Editor', '#zoom', '#UCAP-CONTENT', '.article-content', '.article_content',
                     '.content_text', '#htmlContent', '.pages_content', '.detail_content', '.arti_content',
                     'article', '.content', '#content')
TRANSIENT_ERRORS = (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


class Stop(RuntimeError):
    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


class TrialLimit(RuntimeError):
    pass


class Transient(RuntimeError):
    pass


class NoContent(RuntimeError):
    pass


def _safe_name(name: str, limit: int = 70) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name or '')
    name = re.sub(r'\s+', ' ', name).strip(' .')
    return (name[:limit].rstrip(' .') or 'item')


def _hash(text: str, n: int = 8) -> str:
    return hashlib.md5(text.encode('utf-8')).hexdigest()[:n]


def _is_doc_url(url: str) -> bool:
    return bool(DOC_RE.search(url))


def _section_page(base: str, page: int) -> str:
    return base if page == 0 else urljoin(base, f'index_{page}.html')


def _encoding(resp: requests.Response) -> str:
    ctype = resp.headers.get('Content-Type') or ''
    if 'charset' in ctype.lower() and resp.encoding:
        return resp.encoding
    match = re.search(rb'<meta[^>]+charset=["\']?([\w-]+)', resp.content[:4096], re.I)
    return match.group(1).decode('ascii') if match else 'utf-8'


def _select_text(soup: BeautifulSoup, selector: str) -> str:
    el = soup.select_one(selector)
    if el is None:
        return ''
    return (el.get('content') or el.get('datetime') or el.get_text(' ', strip=True)).strip()


def _decode_jsonp(text: str) -> Any:
    text = text.strip()
    if text.startswith('?'):
        text = text[1:].strip()
    if text.startswith('(') and text.endswith(')'):
        text = text[1:-1].strip()
    elif text.startswith('(') and text.endswith(');'):
        text = text[1:-2].strip()
    return json.loads(text)


class ResumeCrawler:
    def __init__(self, registry, root: Path = ROOT, *, max_bytes: int = MAX_BYTES,
                 trial: int | None = None, trial_items: int = TRIAL_ITEMS):
        self.reg = registry
        self.root = Path(root)
        self.max_bytes = int(max_bytes)
        self.trial = trial
        self.trial_items = trial_items
        self.max_pages = MAX_PAGES
        self.mpath = self.root / MANIFEST
        self.m: dict[str, Any] = (json.loads(self.mpath.read_text('utf-8')) if self.mpath.is_file()
                                  else {'material_id': MATERIAL_ID, 'files': {}})
        self.m.setdefault('files', {})
        self.first = self._load_first()
        self.requests = 0
        self.last = 0.0
        self.session = requests.Session()
        self.session.headers['User-Agent'] = USER_AGENT
        self.items: list[dict[str, Any]] = []
        self.seen: set[str] = set()
        self.run_skipped: list[dict[str, Any]] = []
        self.stop_reason = ''
        self.exit_code = 0
        self.cap_hit = False
        self.discovery_complete = True
        self.list_pages_total = 0
        self.list_pages_fetched = 0
        self.last_report = 0.0

    def _load_first(self) -> dict[str, dict[str, Any]]:
        if self.trial is not None or self.root.resolve() != ROOT.resolve():
            return {}
        path = self.root / FIRST_MANIFEST
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text('utf-8'))
        except ValueError:
            return {}
        out = {}
        for key, entry in (data.get('files') or {}).items():
            url = key.split(':', 1)[-1]
            if entry.get('path'):
                out[url] = entry
        return out

    def log(self, message: str) -> None:
        print(f'{now()} {message}', flush=True)

    def save(self) -> None:
        self.m.update(material_id=MATERIAL_ID, file_count=len(self.m['files']),
                      payload_bytes=sum((e.get('size_bytes') or 0) + (e.get('text_bytes') or 0)
                                        for e in self.m['files'].values()),
                      requests=self.requests, stop_reason=self.stop_reason or None,
                      skipped=self.run_skipped[-100:], updated_at=now())
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.mpath.with_name(MANIFEST + '.tmp')
        tmp.write_text(json.dumps(self.m, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, self.mpath)

    def total_bytes(self) -> int:
        return bytes_on_disk(self.root) if self.root.exists() else 0

    def file_count(self) -> int:
        return sum(1 + bool(e.get('text_path')) for e in self.m['files'].values())

    def report_progress(self, force: bool = False) -> None:
        if self.reg is None:
            return
        if not force and time.time() - self.last_report < 600:
            return
        self.last_report = time.time()
        try:
            report_downloading(self.reg, MATERIAL_ID, self.root, self.total_bytes(), source_url=SOURCE_URL)
        except Exception as exc:  # noqa: BLE001 - a failed progress report never stops the crawl
            self.log(f'progress report failed: {type(exc).__name__}: {exc}')

    def have(self, url: str) -> bool:
        entry = self.m['files'].get(url)
        if entry and entry.get('path'):
            path = self.root / entry['path']
            text_path = self.root / entry['text_path'] if entry.get('text_path') else None
            if (path.is_file() and path.stat().st_size == entry.get('size_bytes')
                    and (text_path is None or text_path.is_file())):
                return True
        entry = self.first.get(url)
        if entry and entry.get('path'):
            path = self.root / entry['path']
            return path.is_file() and path.stat().st_size == entry.get('size_bytes')
        return False

    def _item_complete(self, item: dict[str, Any]) -> bool:
        url = item['url']
        if _is_doc_url(url):
            return self.have(url)
        entry = self.m['files'].get(url)
        if not entry or not self.have(url):
            return False
        return all(self.have(link) for link in entry.get('attachments') or [])

    def _pace(self) -> None:
        wait = self.last + random.uniform(*GAP) - time.time()
        if wait > 0:
            time.sleep(wait)

    def _http(self, url: str, *, stream: bool = False, headers: dict[str, str] | None = None) -> requests.Response:
        if self.trial is not None and self.requests >= self.trial:
            raise TrialLimit()
        if self.reg is not None and self.requests and self.requests % 50 == 0:
            assert_open(self.reg, url)
        self._pace()
        self.requests += 1
        try:
            resp = self.session.get(url, timeout=60, stream=stream, headers=headers)
        except TRANSIENT_ERRORS as exc:
            self.last = time.time()
            raise Transient(f'{type(exc).__name__}: {exc}'[:300]) from exc
        self.last = time.time()
        return resp

    def _block(self, reason: str, url: str) -> None:
        self.stop_reason = f'{reason}: {url}'
        if self.reg is not None:
            try:
                self.m['site_block'] = trip(self.reg, url, reason)
            except Exception as exc:  # noqa: BLE001 - local stop still holds
                self.m['site_block'] = {'tripped': False, 'error': f'{type(exc).__name__}: {exc}'[:300]}
        raise Stop(self.stop_reason, 2)

    def request(self, url: str, *, headers: dict[str, str] | None = None,
                expect_body: bool = True) -> tuple[requests.Response, bytes]:
        for attempt in range(MAX_RETRIES + 1):
            try:
                resp = self._http(url, headers=headers)
            except Transient as exc:
                if attempt >= MAX_RETRIES:
                    raise
                wait = random.uniform(*RETRY_WAITS)
                self.log(f'RETRY {attempt + 1}/{MAX_RETRIES} in {wait:.0f}s after {exc}: {url}')
                time.sleep(wait)
                continue
            body = resp.content
            reason = throttle_reason(resp.status_code, body, expect_body=expect_body)
            if reason:
                self._block(reason, url)
            if resp.status_code in (401, 407):
                raise Stop(f'{url} 需要登录（HTTP {resp.status_code}），停止且不绕过', 3)
            if resp.status_code in TRANSIENT_STATUSES:
                if attempt < MAX_RETRIES:
                    wait = random.uniform(*RETRY_WAITS)
                    self.log(f'RETRY {attempt + 1}/{MAX_RETRIES} in {wait:.0f}s after HTTP {resp.status_code}: {url}')
                    time.sleep(wait)
                    continue
                raise Transient(f'HTTP {resp.status_code}')
            resp.raise_for_status()
            return resp, body
        raise Transient('request retries exhausted')

    @staticmethod
    def _parse_list(html: str, base: str) -> tuple[list[dict[str, str]], int | None]:
        soup = BeautifulSoup(html, 'html.parser')
        match = (re.search(r'createPageHTML\(\s*(\d+)', html)
                 or re.search(r'var\s+countPage\s*=\s*(\d+)', html))
        count = int(match.group(1)) if match else None
        items: list[dict[str, str]] = []
        for ul in soup.select('ul.gl_right_list'):
            anchor = ul.find('a', href=True)
            if anchor is None:
                continue
            href = (anchor.get('href') or '').strip()
            if not href or href.lower().startswith('javascript:'):
                continue
            span = ul.find('span')
            items.append({'title': anchor.get_text(' ', strip=True), 'url': urljoin(base, href),
                          'date': span.get_text(' ', strip=True) if span else ''})
        return items, count

    @staticmethod
    def _extract_links(soup: BeautifulSoup, base: str) -> list[str]:
        links: list[str] = []
        for tag, attr in (('a', 'href'), ('iframe', 'src'), ('embed', 'src'), ('object', 'data')):
            for el in soup.find_all(tag):
                raw = (el.get(attr) or '').strip()
                if not raw or raw.lower().startswith(('javascript:', 'mailto:', '#')):
                    continue
                url = urljoin(base, raw)
                if _is_doc_url(url) and url not in links:
                    links.append(url)
        return links

    @staticmethod
    def _extract_text(soup: BeautifulSoup) -> str:
        for tag in soup(['script', 'style', 'noscript']):
            tag.decompose()
        best = ''
        for selector in CONTENT_SELECTORS:
            el = soup.select_one(selector)
            if el is not None:
                text = el.get_text('\n', strip=True)
                if len(text) > len(best):
                    best = text
        if len(best) >= 80:
            return best
        body = soup.body or soup
        return body.get_text('\n', strip=True)

    def _dynamic_content(self, page_url: str, html: str) -> dict[str, Any] | None:
        if 'searchIndex.jsp' not in html:
            return None
        id_match = re.search(r"var\s+id\s*=\s*['\"]([^'\"]+)", html)
        app_match = re.search(r"var\s+appName\s*=\s*['\"]([^'\"]+)", html)
        if not (id_match and app_match):
            return None
        params = {'goPage': 1, 'orderBy': [{'orderBy': 'orderTime', 'reverse': True}], 'pageSize': 20,
                  'queryParam': [{'shortName': 'id', 'value': id_match.group(1)}]}
        encoded = quote(quote(json.dumps(params, separators=(',', ':')), safe=''), safe='')
        api = urljoin(page_url, app_match.group(1) + '/searchIndex.jsp') + f'?params={encoded}&callback=?'
        try:
            resp, body = self.request(api, headers={'Referer': page_url})
            data = _decode_jsonp(body.decode(_encoding(resp), errors='replace'))
        except (Transient, requests.HTTPError, ValueError) as exc:
            self.log(f'dynamic api failed: {type(exc).__name__}: {exc}: {page_url}')
            return None
        content = (data.get('resultMap') or [None])[0]
        if not content:
            return None
        html_content = content.get('htmlContent') or ''
        if not html_content:
            return None
        csoup = BeautifulSoup(html_content, 'html.parser')
        return {'title': content.get('title') or '',
                'published': content.get('scrq') or content.get('publishTime') or '',
                'html': html_content, 'text': csoup.get_text('\n', strip=True),
                'links': self._extract_links(csoup, page_url)}

    def save_page(self, item: dict[str, Any], index: int) -> dict[str, Any]:
        url, title = item['url'], item['title']
        resp, body = self.request(url)
        final_url = resp.url
        if 'login' in final_url.lower() and 'login' not in url.lower():
            raise Stop(f'{url} 跳转到登录页，停止且不绕过', 3)
        ctype = resp.headers.get('Content-Type') or ''
        is_html = ('html' in ctype.lower()
                   or body.lstrip()[:15].lower().startswith((b'<!doctype', b'<html')))
        section = _safe_name(item.get('section') or '部门预决算', 10)
        stem = f'resume/files/{section}/{index:04d}_{_safe_name(title, 40)}_{_hash(url)}'
        if not is_html:
            ext = self._ext_from(final_url, ctype, body)
            if self.total_bytes() + len(body) > self.max_bytes:
                self.cap_hit = True
                raise Stop(f'达到单素材下载上限 {self.max_bytes} 字节', 0)
            path = self.root / (stem + ext)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
            return {'path': path.relative_to(self.root).as_posix(), 'source_url': url, 'final_url': final_url,
                    'size_bytes': len(body), 'sha256': hashlib.sha256(body).hexdigest(),
                    'content_type': ctype, 'title': title, 'attachments': [], 'fetched_at': now()}
        html = body.decode(_encoding(resp), errors='replace')
        soup = BeautifulSoup(html, 'html.parser')
        text = self._extract_text(soup)
        links = self._extract_links(soup, final_url)
        dynamic = None if links else self._dynamic_content(final_url, html)
        if dynamic:
            title = dynamic.get('title') or title
            text = dynamic.get('text') or text
            links = dynamic.get('links') or links
            published = dynamic.get('published') or ''
        else:
            published = (_select_text(soup, 'meta[name="PubDate"]')
                         or _select_text(soup, 'meta[name="pubdate"]')
                         or _select_text(soup, 'meta[property="article:published_time"]')
                         or _select_text(soup, 'meta[name="firstpublishedtime"]'))
        text = (text or '').strip()
        if not text and not links:
            low = html.lower()
            hit = next((t for t in CAPTCHA_TEXTS if t.lower() in low), None)
            if hit:
                raise Stop(f'页面出现验证码（“{hit}”），停止且不绕过：{url}', 3)
            raise NoContent('页面没有正文或附件')
        if len(text) < 80 and not links:
            raise NoContent('页面只有导航，没有正文或附件')
        html_bytes = html.encode('utf-8')
        text_bytes = f'标题：{title}\n发布日期：{published}\n原文：{final_url}\n\n{text}\n'.encode('utf-8')
        if self.total_bytes() + len(html_bytes) + len(text_bytes) > self.max_bytes:
            self.cap_hit = True
            raise Stop(f'达到单素材下载上限 {self.max_bytes} 字节', 0)
        html_path = self.root / (stem + '.html')
        text_path = self.root / (stem + '.txt')
        html_path.parent.mkdir(parents=True, exist_ok=True)
        html_path.write_bytes(html_bytes)
        text_path.write_bytes(text_bytes)
        return {'path': html_path.relative_to(self.root).as_posix(), 'source_url': url, 'final_url': final_url,
                'size_bytes': len(html_bytes), 'sha256': hashlib.sha256(html_bytes).hexdigest(),
                'text_path': text_path.relative_to(self.root).as_posix(), 'text_bytes': len(text_bytes),
                'title': title, 'published': published, 'attachments': links, 'fetched_at': now()}

    @staticmethod
    def _ext_from(url: str, ctype: str, first: bytes) -> str:
        path_ext = Path(urlsplit(url).path).suffix.lower()
        if path_ext in DOC_EXTS:
            return path_ext
        low = (ctype or '').lower()
        mapping = (('pdf', '.pdf'), ('wordprocessingml', '.docx'), ('spreadsheetml', '.xlsx'),
                   ('presentationml', '.pptx'), ('msword', '.doc'), ('ms-excel', '.xls'),
                   ('ms-powerpoint', '.ppt'), ('ofd', '.ofd'), ('zip', '.zip'), ('rar', '.rar'))
        for needle, ext in mapping:
            if needle in low:
                return ext
        if first.startswith(b'%PDF'):
            return '.pdf'
        if first.startswith(b'PK'):
            return '.zip'
        return '.bin'

    def _download_once(self, url: str, stem: Path) -> tuple[int, str, str, str, str]:
        part = stem.with_name(stem.name + '.part')
        resp = self._http(url, stream=True)
        try:
            if resp.status_code in (401, 407):
                raise Stop(f'{url} 需要登录（HTTP {resp.status_code}），停止且不绕过', 3)
            first = b''
            chunks = resp.iter_content(CHUNK)
            for chunk in chunks:
                first += chunk
                if len(first) >= 65536 or first.startswith(b'%PDF'):
                    break
            reason = throttle_reason(resp.status_code, first, expect_body=False)
            if reason:
                self._block(reason, url)
            if resp.status_code in TRANSIENT_STATUSES:
                raise Transient(f'HTTP {resp.status_code}')
            resp.raise_for_status()
            if 'login' in resp.url.lower() and 'login' not in url.lower():
                raise Stop(f'{url} 跳转到登录页，停止且不绕过', 3)
            ctype = resp.headers.get('Content-Type') or ''
            if 'html' in ctype.lower() and not first.startswith(b'%PDF'):
                low = first.decode('utf-8', errors='ignore').lower()
                hit = next((t for t in CAPTCHA_TEXTS if t.lower() in low), None)
                if hit:
                    raise Stop(f'页面出现验证码（“{hit}”），停止且不绕过：{url}', 3)
                raise NoContent('下载链接返回 HTML 页面而非文件')
            remaining = self.max_bytes - self.total_bytes()
            digest = hashlib.sha256()
            size = 0
            stem.parent.mkdir(parents=True, exist_ok=True)
            with part.open('wb') as fh:
                for chunk in self._chain(first, chunks):
                    size += len(chunk)
                    if size > remaining:
                        self.cap_hit = True
                        raise Stop(f'达到单素材下载上限 {self.max_bytes} 字节', 0)
                    digest.update(chunk)
                    fh.write(chunk)
            if not size:
                raise NoContent('空文件')
            ext = self._ext_from(url, ctype, first)
            final = stem.with_name(stem.name + ext)
            os.replace(part, final)
            return size, digest.hexdigest(), ctype, resp.url, ext
        except TRANSIENT_ERRORS as exc:
            raise Transient(f'{type(exc).__name__}: {exc}'[:300]) from exc
        finally:
            resp.close()
            part.unlink(missing_ok=True)

    @staticmethod
    def _chain(first: bytes, rest):
        if first:
            yield first
        for chunk in rest:
            if chunk:
                yield chunk

    def download_file(self, url: str, rel_stem: str, title: str,
                      parent: str | None = None) -> None:
        if self.have(url):
            return
        if self.total_bytes() >= self.max_bytes:
            self.cap_hit = True
            raise Stop(f'达到单素材下载上限 {self.max_bytes} 字节', 0)
        stem = self.root / rel_stem
        for attempt in range(MAX_RETRIES + 1):
            try:
                size, sha, ctype, final_url, ext = self._download_once(url, stem)
                break
            except Transient as exc:
                if attempt >= MAX_RETRIES:
                    raise
                wait = random.uniform(*RETRY_WAITS)
                self.log(f'RETRY {attempt + 1}/{MAX_RETRIES} in {wait:.0f}s after {exc}: {url}')
                time.sleep(wait)
        rel = (stem.parent / (stem.name + ext)).relative_to(self.root).as_posix()
        self.m['files'][url] = {'path': rel, 'source_url': url, 'final_url': final_url, 'name': title,
                                'size_bytes': size, 'sha256': sha, 'content_type': ctype,
                                'fetched_at': now(), **({'parent': parent} if parent else {})}
        self.save()
        self.log(f'{size} B {url}')
        self.report_progress()

    def _note_skip(self, url: str, title: str, reason: str) -> None:
        self.run_skipped.append({'url': url, 'title': title, 'reason': str(reason)[:300], 'at': now()})
        self.log(f'SKIP {reason}: {url}')

    def _attachment_stem(self, link: str, page_stem: str) -> str:
        base = unquote(Path(urlsplit(link).path).name) or 'attachment'
        stem = Path(base).stem or 'attachment'
        return f'{page_stem}_附件/{_safe_name(stem, 30)}_{_hash(link)}'

    def _fetch_attachments(self, item: dict[str, Any], entry: dict[str, Any], index: int) -> None:
        page_stem = str(Path(entry['path']).with_suffix('')).replace('\\', '/')
        for link in entry.get('attachments') or []:
            if self.have(link):
                continue
            if self.total_bytes() >= self.max_bytes:
                self.cap_hit = True
                raise Stop(f'达到单素材下载上限 {self.max_bytes} 字节', 0)
            try:
                self.download_file(link, self._attachment_stem(link, page_stem), item['title'], parent=item['url'])
            except Stop:
                raise
            except (Transient, NoContent, requests.HTTPError) as exc:
                self._note_skip(link, item['title'], str(exc))
                continue
        self.save()

    def process_item(self, item: dict[str, Any], index: int) -> None:
        url = item['url']
        if self._item_complete(item):
            return
        section = _safe_name(item.get('section') or '部门预决算', 10)
        if _is_doc_url(url):
            stem = f'resume/files/{section}/{index:04d}_{_safe_name(item["title"], 40)}_{_hash(url)}'
            self.download_file(url, stem, item['title'])
            return
        entry = self.m['files'].get(url)
        if entry and self.have(url):
            self._fetch_attachments(item, entry, index)
            return
        meta = self.save_page(item, index)
        links = meta.pop('attachments', [])
        self.m['files'][url] = {**meta, 'name': item['title'], 'section': item.get('section'),
                                'attachments': links}
        self.save()
        self.log(f'[{index}] {meta["size_bytes"]} B {url}')
        if links:
            self._fetch_attachments(item, self.m['files'][url], index)
        self.report_progress()

    def discover(self) -> None:
        sections = SECTIONS[:1] if self.trial is not None else SECTIONS
        for name, base in sections:
            page = 0
            max_pages = 1 if self.trial is not None else self.max_pages
            while page < max_pages:
                url = _section_page(base, page)
                try:
                    resp, body = self.request(url)
                except Stop:
                    raise
                except (Transient, requests.HTTPError) as exc:
                    status = getattr(getattr(exc, 'response', None), 'status_code', None)
                    if page == 0 or status not in (404, 410):
                        self.discovery_complete = False
                        self._note_skip(url, f'{name}列表', f'列表页失败：{exc}')
                    break
                html = body.decode(_encoding(resp), errors='replace')
                list_path = self.root / 'resume' / 'lists' / _safe_name(name, 10) / f'{page:02d}.html'
                list_path.parent.mkdir(parents=True, exist_ok=True)
                list_path.write_bytes(body)
                self.list_pages_fetched += 1
                items, count = self._parse_list(html, resp.url)
                if page == 0:
                    self.list_pages_total += count or 1
                    if self.trial is None and count:
                        max_pages = min(count, self.max_pages)
                for item in items:
                    if item['url'] in self.seen:
                        continue
                    self.seen.add(item['url'])
                    self.items.append({**item, 'section': name})
                if not items and page == 0:
                    self.discovery_complete = False
                    self._note_skip(url, f'{name}列表', '列表页没有条目')
                page += 1
        self.save()

    def process(self) -> None:
        attempted = 0
        for index, item in enumerate(self.items, 1):
            if self.trial is not None and attempted >= self.trial_items:
                break
            if self.trial is not None and self.requests >= self.trial:
                break
            if self._item_complete(item):
                continue
            if self.cap_hit or self.total_bytes() >= self.max_bytes:
                self.cap_hit = True
                break
            attempted += 1
            try:
                self.process_item(item, index)
            except TrialLimit:
                raise
            except Stop as exc:
                self.stop_reason = str(exc)
                self.exit_code = exc.code
                break
            except (Transient, NoContent, requests.HTTPError) as exc:
                self._note_skip(item['url'], item['title'], str(exc))
                continue
        self.save()

    def pending_items(self) -> list[dict[str, Any]]:
        return [item for item in self.items if not self._item_complete(item)]

    def run(self) -> dict[str, Any]:
        try:
            if self.reg is not None:
                assert_open(self.reg, SOURCE_URL)
                self.report_progress(force=True)
            self.discover()
            self.process()
        except SiteBlocked as exc:
            self.stop_reason = str(exc)
            self.exit_code = 2
            self.log(f'REFUSED {exc}')
        except TrialLimit:
            self.stop_reason = f'试跑达到请求上限 {self.trial}'
            self.exit_code = 0
        except Stop as exc:
            self.stop_reason = str(exc)
            self.exit_code = exc.code
            self.log(f'STOP {exc}')
        except Exception as exc:  # noqa: BLE001 - always persist what was fetched and register partial
            self.stop_reason = f'{type(exc).__name__}: {exc}'[:500]
            self.exit_code = 1
            self.log(f'FAILED {exc}')
        finally:
            self.save()
        pending = self.pending_items()
        complete = (not pending and not self.run_skipped and not self.stop_reason and not self.cap_hit
                    and self.discovery_complete)
        return {'material_id': MATERIAL_ID, 'status': 'downloaded' if complete else 'partial',
                'items': len(self.items), 'done': len(self.items) - len(pending), 'pending': len(pending),
                'bytes': self.total_bytes(), 'requests': self.requests, 'cap_hit': self.cap_hit,
                'list_pages': f'{self.list_pages_fetched}/{self.list_pages_total}',
                'stop_reason': self.stop_reason or None, 'exit': self.exit_code,
                'skipped': len(self.run_skipped)}

    def _note(self, pending: list[dict[str, Any]]) -> str:
        total = len(self.items)
        done = total - len(pending)
        note = f'续采「部门决算/部门预算」：清单 {total} 条，已取 {done} 条'
        if pending:
            names = '，'.join(f'{x["title"]}' for x in pending[:10])
            note += f'；余 {len(pending)} 条未取' + (f'（如 {names}）' if names else '')
        if self.cap_hit:
            note += f'；已达单素材 {self.max_bytes // GB}GB 上限，余 {len(pending)} 条待续'
        if not self.discovery_complete:
            note += '；部分列表页未展开'
        if self.stop_reason:
            note += f'；停止原因：{self.stop_reason}'
        if self.run_skipped:
            note += f'；本次跳过 {len(self.run_skipped)} 个页面/附件（明细见 {MANIFEST}）'
        note += f'；首轮已取 2871364 字节保留在 {self.root.as_posix()}'
        return note[:2000]

    def register(self) -> dict[str, Any]:
        self.save()
        pending = self.pending_items()
        complete = (not pending and not self.run_skipped and not self.stop_reason and not self.cap_hit
                    and self.discovery_complete)
        status = 'downloaded' if complete else 'partial'
        record = {'device_id': self.reg.device_id, 'device_name': self.reg.device_name,
                  'status': status, 'availability': 'windows_local', 'path': self.root.as_posix(),
                  'size_bytes': self.total_bytes(), 'manifest_path': self.mpath.as_posix(),
                  'manifest_sha256': sha256_file(self.mpath), 'source_url': SOURCE_URL,
                  'finished_at': now(),
                  'scope': {'items': len(self.items) - len(pending), 'note': self._note(pending)}}
        return register_and_verify(self.reg, MATERIAL_ID, record)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.sd_4d7b731512b5',
                                     description='财政部中央预决算公开平台 部门预决算续采（可中断续跑）')
    parser.add_argument('--root', type=Path, default=ROOT, help='首轮 originals 目录（默认沿用首轮目录）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='单素材字节上限，默认 20GB')
    parser.add_argument('--trial-items', type=int, default=TRIAL_ITEMS, help='试跑最多处理的条目数')
    args = parser.parse_args(argv)
    trial_n, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if trial_n and trial_dir:
        crawler = ResumeCrawler(None, Path(trial_dir), max_bytes=args.max_bytes, trial=int(trial_n),
                                trial_items=args.trial_items)
        out = crawler.run()
        out['files'] = crawler.file_count()
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0 if crawler.file_count() else 1
    from ..codehub import CodeHubSkillDep
    crawler = ResumeCrawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes)
    out = crawler.run()
    out['register'] = {k: v for k, v in crawler.register().items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if out['register'].get('registered') is False:
        return 1
    return crawler.exit_code


if __name__ == '__main__':
    raise SystemExit(main())
