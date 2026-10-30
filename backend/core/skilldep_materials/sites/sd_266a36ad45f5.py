"""建标库 工程建设标准在线全文（sd-266a36ad45f5）续采。

首轮只保存了入口页；本适配器从建标库的书籍列表继续：
国家规范、施工验收、专业分类三组目录 -> 各专业书籍列表翻页 -> 每本书目录页
-> 每章正文页（原始 HTML + 提取文本）。清单按 URL 记录在 manifest.json，重跑时
跳过已校验文件；正式运行保持 10-20 秒请求间隔。403/412/429 或限流文案触发
site_guard 熔断并停止；验证码/登录/付费页停止且不绕过；单素材上限 20GB。

试跑：同时设置 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与
``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时，只发不超过该数量的请求，产出写到该目录，
不写正式目录，不登记 CodeHub。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-266a36ad45f5'
BASE = 'http://m.jianbiaoku.com'
SOURCE_URL = BASE + '/webarbs/book/170895/4850895.shtml'
OUT_DIR = Path('F:/data/m2610skilldep/设计/室内、空间设计(含展陈)/建标库 工程建设标准在线全文_sd-266a36ad45f5/originals/sd-266a36ad45f5')
CATALOG_GROUPS = ('115', '171', '182')
FALLBACK_ROOTS = ('115', '171', '182')
GAP = (10.0, 20.0)
TRIAL_GAP = (0.5, 1.5)
RETRY_WAITS = (60.0, 180.0)
TRIAL_RETRY_WAITS = (1.0, 2.0)
MAX_RETRIES = 2
GB = 1024 ** 3
MAX_BYTES = 20 * GB
TRIAL_LIST_ROOT = '117'
TRIAL_BOOKS = 2
TRIAL_CHAPTERS = 2
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')
LOGIN_TEXTS = ('请登录', '登录后', '账号登录', '扫码登录', '付费', '购买', '会员', '授权申请', '注册后')
TRANSIENT_STATUSES = {500, 502, 503, 504}
TRANSIENT_ERRORS = (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError)

log = logging.getLogger('sd_266a36ad45f5')


class Stop(RuntimeError):
    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


class BudgetExceeded(RuntimeError):
    pass


class CapReached(RuntimeError):
    pass


class NoContent(RuntimeError):
    pass


class HTTPFailure(RuntimeError):
    def __init__(self, url: str, status: int):
        super().__init__(f'HTTP {status}: {url}')
        self.url, self.status = url, status


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _wj(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


def _rj(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _decode(body: bytes) -> str:
    return body.decode('utf-8', errors='replace')


def _book_id(url: str) -> str:
    m = re.search(r'/webarbs/book/(\d+)', url)
    return m.group(1) if m else 'book'


def _chapter_id(url: str) -> str:
    m = re.search(r'/webarbs/book/\d+/(\d+)\.shtml', url)
    return m.group(1) if m else 'chapter'


def _list_id(href: str) -> str | None:
    m = re.search(r'/webarbs/list/(\d+)/1\.shtml', href)
    return m.group(1) if m else None


def _text(node) -> str:
    return node.get_text('\n', strip=True) if node is not None else ''


class Crawler:
    def __init__(self, root: Path, *, registry=None, max_bytes: int = MAX_BYTES,
                 trial: int | None = None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.registry = registry
        self.max_bytes = max(1, min(int(max_bytes or MAX_BYTES), MAX_BYTES))
        self.trial = trial
        self.requests = 0
        self._last_request = 0.0
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update({'User-Agent': USER_AGENT, 'Referer': BASE + '/',
                                     'Accept-Language': 'zh-CN,zh;q=0.9'})
        self.manifest_path = self.root / 'manifest.json'
        self.state_path = self.root / 'state.json'
        self.catalog_path = self.root / 'book_catalog.json'
        self.manifest = self._load_manifest()
        self.state: dict[str, Any] = _rj(self.state_path, {}) or {}
        self.catalog: dict[str, dict[str, Any]] = {}
        self.list_roots: list[str] = []
        self.list_done: set[str] = set()
        self.skipped: list[dict[str, Any]] = []
        self.stop_code = 0
        self._trial_books = TRIAL_BOOKS if trial else 10 ** 9
        self._trial_chapters = TRIAL_CHAPTERS if trial else 10 ** 9
        self.reporter = None
        if registry is not None:
            from ..progress import ProgressReporter
            self.reporter = ProgressReporter(registry, MATERIAL_ID, self.root, source_url=SOURCE_URL,
                                             announce=True)

    def _load_manifest(self) -> dict[str, Any]:
        manifest = _rj(self.manifest_path, None)
        if not isinstance(manifest, dict):
            manifest = {}
        manifest.setdefault('material_id', MATERIAL_ID)
        manifest.setdefault('name', '建标库 工程建设标准在线全文')
        manifest.setdefault('files', {})
        for key, entry in list(manifest['files'].items()):
            if not isinstance(entry, dict) or not self._entry_file_ok(entry):
                del manifest['files'][key]
        return manifest

    def _entry_file_ok(self, entry: dict[str, Any]) -> bool:
        path = entry.get('path')
        if not isinstance(path, str) or not path:
            return False
        target = self.root / path
        return target.is_file() and target.stat().st_size == int(entry.get('size_bytes') or -1)

    def _html_ok(self, url: str) -> bool:
        return self._entry_file_ok(self.manifest['files'].get(url) or {})

    def _chapter_verified(self, url: str) -> bool:
        entry = self.manifest['files'].get(url) or {}
        if not self._entry_file_ok(entry):
            return False
        text_path = entry.get('text_path')
        return bool(text_path) and (self.root / text_path).is_file()

    def _read_html(self, url: str) -> str:
        entry = self.manifest['files'][url]
        return (self.root / entry['path']).read_text(encoding='utf-8', errors='replace')

    def bytes(self) -> int:
        return sum(int(e.get('size_bytes') or 0) + int(e.get('text_bytes') or 0)
                   for e in self.manifest['files'].values())

    def _save_manifest(self) -> None:
        files = self.manifest['files']
        self.manifest.update(file_count=len(files),
                             payload_bytes=sum(int(e.get('size_bytes') or 0) +
                                               int(e.get('text_bytes') or 0) for e in files.values()),
                             updated_at=_now())
        _wj(self.manifest_path, self.manifest)

    def _save_state(self) -> None:
        self.state['skipped'] = self.skipped
        self.state['requests'] = self.requests
        self.state['bytes'] = self.bytes()
        _wj(self.state_path, self.state)

    def _pace(self) -> None:
        gap = TRIAL_GAP if self.trial is not None else GAP
        if self._last_request:
            wait = random.uniform(*gap) - (time.time() - self._last_request)
            if wait > 0:
                time.sleep(wait)
        self._last_request = time.time()

    def _before_request(self) -> None:
        if self.trial is not None and self.requests >= self.trial:
            raise BudgetExceeded()
        self._pace()
        self.requests += 1

    def _get(self, url: str) -> requests.Response:
        waits = TRIAL_RETRY_WAITS if self.trial is not None else RETRY_WAITS
        last: Exception | None = None
        for attempt in range(MAX_RETRIES + 1):
            self._before_request()
            try:
                resp = self.session.get(url, timeout=60)
            except TRANSIENT_ERRORS as exc:
                last = exc
                if attempt >= MAX_RETRIES:
                    raise Stop(f'网络错误 {type(exc).__name__}: {exc}（{url}）', 1) from exc
                wait = random.uniform(*waits)
                log.warning('RETRY %s/%s in %.0fs after %s: %s', attempt + 1, MAX_RETRIES, wait, exc, url)
                time.sleep(wait)
                continue
            body = resp.content
            reason = throttle_reason(resp.status_code, body[:65536], expect_body=True)
            if reason:
                record = trip(self.registry, url, reason) if self.registry is not None else {'tripped': False}
                raise Stop(f'站点限制（{reason}），已熔断并停止：{url}；{record}', 2)
            if resp.status_code in (401, 402):
                raise Stop(f'需要登录/付费（HTTP {resp.status_code}），停止且不绕过：{url}', 3)
            if resp.status_code in TRANSIENT_STATUSES and attempt < MAX_RETRIES:
                wait = random.uniform(*waits)
                log.warning('RETRY %s/%s in %.0fs after HTTP %s: %s', attempt + 1, MAX_RETRIES, wait,
                            resp.status_code, url)
                time.sleep(wait)
                continue
            if resp.status_code >= 400:
                raise HTTPFailure(url, resp.status_code)
            return resp
        raise Stop(f'请求失败：{last}（{url}）', 1)

    def _check_page(self, html: str, url: str) -> None:
        low = html.lower()
        if hit := next((t for t in CAPTCHA_TEXTS if t.lower() in low), None):
            raise Stop(f'页面出现验证码（“{hit}”），停止且不绕过：{url}', 3)

    def _save_body(self, rel: str, url: str, body: bytes, kind: str, text: bytes | None = None,
                   **extra: Any) -> None:
        target = self.root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
        entry: dict[str, Any] = {'path': rel, 'source_url': url, 'kind': kind,
                                 'size_bytes': len(body), 'sha256': _sha_bytes(body),
                                 'content_type': 'text/html', 'fetched_at': _now(), **extra}
        added = len(body)
        if text is not None:
            text_path = target.with_suffix('.txt')
            text_path.write_bytes(text)
            entry['text_path'] = text_path.relative_to(self.root).as_posix()
            entry['text_bytes'] = len(text)
            added += len(text)
        self.manifest['files'][url] = entry
        self._save_manifest()
        if self.reporter is not None:
            self.reporter.update(added)

    def _fetch_html(self, url: str, rel: str, kind: str) -> str:
        resp = self._get(url)
        body = resp.content
        html = _decode(body)
        self._check_page(html, url)
        self._save_body(rel, url, body, kind)
        return html

    def _fetch_cached(self, url: str, rel: str, kind: str) -> str:
        if self._html_ok(url):
            return self._read_html(url)
        return self._fetch_html(url, rel, kind)

    def _list_url(self, list_id: str, page: int) -> str:
        return f'{BASE}/webarbs/list/{list_id}/{page}.shtml'

    def _catalog_roots(self) -> list[str]:
        if self.trial is not None:
            return [TRIAL_LIST_ROOT]
        roots: list[str] = []
        for gid in CATALOG_GROUPS:
            url = f'{BASE}/webarbs/catalogs_{gid}.shtml'
            try:
                html = self._fetch_cached(url, f'files/catalogs/catalogs_{gid}.html', 'catalog')
            except HTTPFailure:
                roots.append(gid)
                continue
            soup = BeautifulSoup(html, 'html.parser')
            found = [x for a in soup.find_all('a', href=True)
                     if (x := _list_id(a['href']))]
            roots.extend(found or [gid])
        return list(dict.fromkeys(roots)) or list(FALLBACK_ROOTS)

    @staticmethod
    def _parse_list(html: str) -> list[dict[str, Any]]:
        soup = BeautifulSoup(html, 'html.parser')
        out: list[dict[str, Any]] = []
        for li in soup.select('li.book'):
            a = li.select_one('a[href*="/webarbs/book/"]')
            if a is None:
                continue
            href = (a.get('href') or '').strip()
            if not re.search(r'/webarbs/book/\d+\.shtml', href):
                continue
            labels = [x.get_text(' ', strip=True) for x in li.select('label')]
            out.append({'url': urljoin(BASE, href),
                        'title': (a.get('title') or a.get_text(' ', strip=True)).strip(),
                        'code': labels[0] if labels else '',
                        'date': labels[1] if len(labels) > 1 else ''})
        return out

    def _list_has_next(self, html: str, list_id: str, page: int) -> bool:
        return f'/webarbs/list/{list_id}/{page + 1}.shtml' in html

    def _crawl_lists(self) -> None:
        for list_id in self.list_roots:
            page = 1
            while page <= 2000:
                url = self._list_url(list_id, page)
                rel = f'files/lists/list-{list_id}-p{page}.html'
                try:
                    html = self._fetch_cached(url, rel, 'list')
                except HTTPFailure as exc:
                    if exc.status == 404:
                        self.list_done.add(list_id)
                    else:
                        self._skip(url, f'列表页 HTTP {exc.status}', exc.status)
                    break
                books = self._parse_list(html)
                for book in books:
                    self.catalog.setdefault(book['url'], {**book, 'source_list': list_id})
                if self.trial is not None:
                    break
                if not self._list_has_next(html, list_id, page):
                    self.list_done.add(list_id)
                    break
                page += 1
            if self.trial is not None:
                break
        self._write_catalog()

    def _write_catalog(self) -> None:
        _wj(self.catalog_path, {'material_id': MATERIAL_ID, 'source_url': SOURCE_URL,
                                'list_roots': self.list_roots, 'list_done': sorted(self.list_done),
                                'book_count': len(self.catalog), 'books': list(self.catalog.values()),
                                'updated_at': _now()})

    def _skip(self, url: str, reason: str, status: int | None = None) -> None:
        self.skipped.append({'url': url, 'status_code': status, 'reason': reason[:300], 'at': _now()})
        self._save_state()

    @staticmethod
    def _parse_toc(html: str, book_id: str) -> list[dict[str, str]]:
        soup = BeautifulSoup(html, 'html.parser')
        out: list[dict[str, str]] = []
        seen: set[str] = set()
        for a in soup.select('ul.list li.chapter a[href]'):
            href = (a.get('href') or '').strip()
            if f'/webarbs/book/{book_id}/' not in href:
                continue
            url = urljoin(BASE, href)
            if url in seen:
                continue
            seen.add(url)
            out.append({'url': url, 'title': (a.get('title') or a.get_text(' ', strip=True)).strip()})
        if out:
            return out
        for a in soup.select(f'a[href*="/webarbs/book/{book_id}/"]'):
            url = urljoin(BASE, (a.get('href') or '').strip())
            if url not in seen:
                seen.add(url)
                out.append({'url': url, 'title': a.get_text(' ', strip=True)})
        return out

    def _content_node(self, soup):
        for selector in ('.page.chapter .content', '.chapter .content', '.content',
                         '.page.chapter', '.chapter', '.page'):
            node = soup.select_one(selector)
            if node is not None and _text(node):
                return node
        return None

    def _chapter_text(self, html: str, book: dict[str, Any], chapter: dict[str, str],
                      url: str) -> bytes:
        soup = BeautifulSoup(html, 'html.parser')
        for tag in soup(['script', 'style', 'noscript']):
            tag.decompose()
        node = self._content_node(soup)
        body = _text(node)
        if not body:
            return b''
        head = (f"标题：{book.get('title') or ''} {chapter.get('title') or ''}\n"
                f"编号：{book.get('code') or ''}\n"
                f"来源：{url}\n\n")
        return (head + body + '\n').encode('utf-8')

    def _toc_text(self, html: str, book: dict[str, Any], chapters: list[dict[str, str]],
                  url: str) -> bytes:
        soup = BeautifulSoup(html, 'html.parser')
        page_title = (soup.title.get_text(strip=True) if soup.title else '').replace(' 建标库', '')
        lines = [f"标题：{book.get('title') or page_title}",
                 f"编号：{book.get('code') or ''}",
                 f"来源：{url}",
                 f"章节数：{len(chapters)}", '']
        lines.extend(f'{i}. {x["title"]}' for i, x in enumerate(chapters, 1))
        return ('\n'.join(lines) + '\n').encode('utf-8')

    def _ensure_text_from_local(self, url: str, html: str, book: dict[str, Any],
                                chapter: dict[str, str]) -> None:
        entry = self.manifest['files'].get(url)
        if not entry:
            return
        text_path = entry.get('text_path')
        if text_path and (self.root / text_path).is_file():
            return
        text = self._chapter_text(html, book, chapter, url)
        if not text:
            return
        target = self.root / entry['path']
        path = target.with_suffix('.txt')
        path.write_bytes(text)
        entry['text_path'] = path.relative_to(self.root).as_posix()
        entry['text_bytes'] = len(text)
        self._save_manifest()
        if self.reporter is not None:
            self.reporter.update(len(text))

    def _ensure_toc_text(self, url: str, html: str, book: dict[str, Any],
                         chapters: list[dict[str, str]]) -> None:
        entry = self.manifest['files'].get(url)
        if not entry:
            return
        text = self._toc_text(html, book, chapters, url)
        target = self.root / entry['path']
        path = target.with_suffix('.txt')
        old = len(path.read_bytes()) if path.is_file() else 0
        path.write_bytes(text)
        entry['text_path'] = path.relative_to(self.root).as_posix()
        entry['text_bytes'] = len(text)
        self._save_manifest()
        if self.reporter is not None and len(text) > old:
            self.reporter.update(len(text) - old)

    def _process_chapter(self, book: dict[str, Any], chapter: dict[str, str]) -> None:
        url = chapter['url']
        book_id, chapter_id = _book_id(url), _chapter_id(url)
        rel = f'files/book-{book_id}/{chapter_id}.html'
        if self._html_ok(url):
            self._ensure_text_from_local(url, self._read_html(url), book, chapter)
            return
        if self.bytes() >= self.max_bytes:
            raise CapReached()
        try:
            resp = self._get(url)
        except HTTPFailure as exc:
            if exc.status in (404, 410):
                self._skip(url, f'章节 HTTP {exc.status}', exc.status)
                return
            raise
        body = resp.content
        html = _decode(body)
        self._check_page(html, url)
        text = self._chapter_text(html, book, chapter, url)
        if not text:
            low = html.lower()
            if hit := next((t for t in LOGIN_TEXTS if t.lower() in low), None):
                raise Stop(f'页面需要登录/付费（“{hit}”），停止且不绕过：{url}', 3)
            raise NoContent(f'章节没有可提取正文：{url}')
        if self.bytes() + len(body) + len(text) > self.max_bytes:
            raise CapReached()
        self._save_body(rel, url, body, 'chapter', text=text)
        log.info('chapter %s %s B %s', chapter_id, len(body), url)

    def _process_book(self, book: dict[str, Any]) -> bool:
        url = book['url']
        book_id = _book_id(url)
        rel = f'files/book-{book_id}/index.html'
        try:
            html = self._fetch_cached(url, rel, 'toc')
        except HTTPFailure as exc:
            if exc.status in (404, 410):
                self._skip(url, f'书籍目录 HTTP {exc.status}', exc.status)
                return False
            raise
        chapters = self._parse_toc(html, book_id)
        if not chapters:
            self._ensure_text_from_local(url, html, book, {'title': book.get('title') or '', 'url': url})
            return True
        self._ensure_toc_text(url, html, book, chapters)
        done = 0
        for chapter in chapters:
            if done >= self._trial_chapters:
                return False
            try:
                self._process_chapter(book, chapter)
            except NoContent as exc:
                self._skip(chapter['url'], str(exc))
                continue
            except HTTPFailure as exc:
                self._skip(chapter['url'], f'章节 HTTP {exc.status}', exc.status)
                continue
            done += 1
        return True

    def run(self) -> dict[str, Any]:
        self.state.update(status='running', started_at=_now(), pid=os.getpid(), skipped=[])
        for key in ('finished_at', 'error', 'stopped_reason', 'trial'):
            self.state.pop(key, None)
        self._save_state()
        try:
            if self.registry is not None:
                assert_open(self.registry, SOURCE_URL)
            self.list_roots = self._catalog_roots()
            self._crawl_lists()
            processed = 0
            for book in list(self.catalog.values()):
                if processed >= self._trial_books:
                    break
                self._process_book(book)
                processed += 1
                self._save_state()
            self.state['status'] = 'done'
        except SiteBlocked as exc:
            self.state.update(status='refused', error=str(exc))
            log.error('REFUSED %s', exc)
        except BudgetExceeded:
            self.state['status'] = 'done' if self.trial is not None else 'partial'
            self.state['stopped_reason'] = 'trial_budget' if self.trial is not None else 'request_budget'
        except CapReached:
            self.state.update(status='partial', stopped_reason='max_bytes')
            log.warning('MAX_BYTES %s', self.max_bytes)
        except Stop as exc:
            self.stop_code = exc.code
            self.state.update(status='blocked' if exc.code == 2 else ('failed' if exc.code == 3 else 'partial'),
                              error=str(exc), stopped_reason=str(exc))
            log.error('STOP %s', exc)
        except Exception as exc:  # noqa: BLE001
            self.stop_code = 1
            self.state.update(status='failed', error=f'{type(exc).__name__}: {exc}'[:500])
            log.exception('FAILED')
        finally:
            self.state['finished_at'] = _now()
            if self.reporter is not None:
                self.reporter.close()
            self._write_catalog()
            self._save_state()
            self._save_manifest()
        return self.state

    def _book_chapters(self) -> dict[str, list[dict[str, str]]]:
        out: dict[str, list[dict[str, str]]] = {}
        for book in self.catalog.values():
            if not self._html_ok(book['url']):
                continue
            try:
                out[book['url']] = self._parse_toc(self._read_html(book['url']), _book_id(book['url']))
            except Exception:  # noqa: BLE001
                out[book['url']] = []
        return out

    def record(self) -> dict[str, Any]:
        books = list(self.catalog.values())
        toc_done = sum(1 for b in books if self._html_ok(b['url']))
        chapters = self._book_chapters()
        chapters_total = sum(len(v) for v in chapters.values())
        chapters_got = sum(1 for v in chapters.values() for ch in v if self._chapter_verified(ch['url']))
        list_pages = sum(1 for k in self.manifest['files'] if '/webarbs/list/' in k)
        lists_complete = bool(self.list_roots) and all(x in self.list_done for x in self.list_roots)
        complete = (lists_complete and toc_done == len(books) and chapters_got == chapters_total
                    and not self.skipped and not self.state.get('stopped_reason')
                    and self.state.get('status') == 'done' and self.bytes() < self.max_bytes)
        note = (f'范围：建标库 国家规范/施工验收/专业分类全部书籍列表（去重后 {len(books)} 本，'
                f'列表页 {list_pages} 个）；已取 {toc_done} 本书目录、{chapters_got}/{chapters_total} 章')
        if not lists_complete:
            missing = [x for x in self.list_roots if x not in self.list_done]
            note += f'；尚有 {len(missing)} 个列表未翻完（{",".join(missing[:8])}）'
        if self.state.get('stopped_reason') == 'max_bytes':
            note += (f'；已达单素材 {self.max_bytes} 字节上限，已用 {self.bytes()} 字节，'
                     f'剩余 {len(books) - toc_done} 本书未展开目录、已知 {chapters_total - chapters_got} 章未取，'
                     f'超出上限的部分未取')
        elif not complete:
            note += f'；本次余量 {max(0, self.max_bytes - self.bytes())} 字节'
        if self.skipped:
            note += f'；跳过 {len(self.skipped)} 项（明细见本地 state.json）'
        return {'device_id': getattr(self.registry, 'device_id', ''),
                'device_name': getattr(self.registry, 'device_name', ''),
                'status': 'downloaded' if complete else 'partial',
                'availability': 'windows_local', 'path': self.root.as_posix(),
                'size_bytes': self.bytes(), 'source_url': SOURCE_URL, 'finished_at': _now(),
                'manifest_path': self.manifest_path.as_posix(),
                'manifest_sha256': sha256_file(self.manifest_path),
                'scope': {'items': len(books), 'pages': chapters_got, 'note': note[:2000]}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='python -m backend.core.skilldep_materials.sites.sd_266a36ad45f5',
        description='建标库 工程建设标准在线全文续采（书籍列表 -> 目录 -> 章节正文）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES)
    parser.add_argument('--out', type=Path, help='输出目录；默认沿用首轮目录')
    parser.add_argument('--no-register', action='store_true')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s', stream=sys.stdout)

    trial_n = os.environ.get('SKILLDEP_RESUME_TRIAL')
    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    trial = int(trial_n) if trial_n and str(trial_n).isdigit() and int(trial_n) > 0 else None
    is_trial = bool(trial and trial_dir)
    root = Path(trial_dir) if is_trial else Path(args.out or OUT_DIR)
    max_bytes = min(int(args.max_bytes or MAX_BYTES), MAX_BYTES)

    registry = None
    if not is_trial and not args.no_register:
        try:
            from ..codehub import CodeHubSkillDep
            registry = CodeHubSkillDep()
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({'error': f'CodeHub 初始化失败：{type(exc).__name__}: {exc}'},
                             ensure_ascii=False), flush=True)
            return 1

    crawler = Crawler(root, registry=registry, max_bytes=max_bytes, trial=trial if is_trial else None)
    state = crawler.run()
    result: dict[str, Any] = {'status': state.get('status'), 'requests': state.get('requests'),
                              'bytes': state.get('bytes'), 'trial': is_trial,
                              'stopped_reason': state.get('stopped_reason'),
                              'out': root.as_posix(), 'error': state.get('error')}
    if registry is not None and state.get('status') != 'refused':
        rec = crawler.record()
        res = register_and_verify(registry, MATERIAL_ID, rec)
        result['record_status'] = rec['status']
        result['scope'] = rec['scope']
        result['register'] = {k: v for k, v in res.items() if k != 'remote_record'}
        print(json.dumps(result, ensure_ascii=False, indent=1), flush=True)
        return 0 if res.get('registered') else 1
    print(json.dumps(result, ensure_ascii=False, indent=1), flush=True)
    if is_trial:
        return 0 if crawler.manifest['files'] and state.get('status') in ('done', 'partial') else 1
    if state.get('status') == 'refused':
        return 2
    return crawler.stop_code or 0


if __name__ == '__main__':
    raise SystemExit(main())
