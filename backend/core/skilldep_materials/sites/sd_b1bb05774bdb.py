"""国务院政策文件库（sd-b1bb05774bdb）续采：接首轮 crawl-state，只取未取正文页及其附件/正文图片。

首轮脚本：old-materials-cc/scripts/dl3/dl_www.py。列表为 sousuo.www.gov.cn 搜索接口
（t=zhengcelibrary_gw，n=100，pubtime desc，totalCount=6224），首轮已取完全部 63 页列表与
3172 篇正文；本模块沿用首轮目录和 crawl-state.json，跳过已取文件，只补齐剩余正文页及
#UCAP-CONTENT/.pages_content 内的附件链接和图片。请求间隔沿用首轮的 10-14 秒（同 host），
403/412/429/限流文案用 site_guard.trip 熔断并停；验证码/登录页停止且不绕过；单素材上限 20GB。

试跑：存在 SKILLDEP_RESUME_TRIAL 与 SKILLDEP_RESUME_TRIAL_DIR 时只访问第 1 页列表和少量详情，
产出写入试跑目录，不碰正式目录、不登记 CodeHub。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import os
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

import requests

from ..acquire import register_and_verify
from ..download import USER_AGENT
from ..progress import report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-b1bb05774bdb'
OUT = Path('F:/data/m2610skilldep/法律/立法与政策研究/国务院政策文件库_sd-b1bb05774bdb/originals')
SOURCE_URL = 'https://www.gov.cn/zhengce/zhengceku/'
API = 'https://sousuo.www.gov.cn/search-gov/data'
LIST_CFG = {'t': 'zhengcelibrary_gw', 'q': '', 'searchfield': '', 'type': 'gwyzcwjk'}
PAGE_N = 100
GAP = (10.0, 14.0)
RETRY_WAIT = (60.0, 180.0)
MAX_RETRIES = 2
MAX_BYTES = 20 * 1024 ** 3
CHUNK = 256 * 1024
SAVE_INTERVAL = 15.0
REPORT_INTERVAL = 600.0
REPORT_STEP = 1024 ** 3
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')
LOGIN_TEXTS = ('请登录', '登录后查看', '会员专享', '付费下载', '购买后')
ATT = ('.pdf', '.doc', '.docx', '.xls', '.xlsx', '.wps', '.et', '.zip', '.rar', '.ofd',
       '.ppt', '.pptx', '.txt', '.csv')
TRANSIENT_ERRORS = (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError)
TRANSIENT_STATUSES = {500, 502, 503, 504}

log = logging.getLogger('sd_b1bb05774bdb')


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + '.part')
    part.write_bytes(data)
    os.replace(part, path)


def atomic_json(path: Path, data: Any) -> None:
    atomic_bytes(path, json.dumps(data, ensure_ascii=False, indent=1).encode('utf-8'))


def path_bytes(root: Path) -> int:
    total = 0
    for base, _dirs, files in os.walk(root):
        for name in files:
            if name.endswith(('.part', '.tmp')):
                continue
            try:
                total += os.stat(os.path.join(base, name)).st_size
            except OSError:
                pass
    return total


class Stop(RuntimeError):
    def __init__(self, message: str, code: int = 1, throttle: bool = False):
        super().__init__(message)
        self.code = code
        self.throttle = throttle


class SkipUrl(RuntimeError):
    pass


class CapExceeded(RuntimeError):
    pass


class BudgetExceeded(RuntimeError):
    pass


def name_of(url: str) -> str:
    name = unquote(urlsplit(url).path.rsplit('/', 1)[-1]) or 'file'
    return re.sub(r'[\\/:*?"<>|]', '_', name)[:120]


def page_id(url: str, item: dict[str, Any]) -> str:
    stem = urlsplit(url).path.rsplit('/', 1)[-1].rsplit('.', 1)[0]
    return re.sub(r'\W', '_', stem) + '_' + str(item.get('id', ''))


def list_url(page: int) -> str:
    params = {'t': LIST_CFG['t'], 'q': LIST_CFG['q'], 'timetype': '', 'mintime': '', 'maxtime': '',
              'sort': 'pubtime', 'sortType': '1', 'searchfield': LIST_CFG['searchfield'],
              'p': str(page), 'n': str(PAGE_N), 'type': LIST_CFG['type']}
    return API + '?' + '&'.join(f'{k}={v}' for k, v in params.items())


def list_items_from(data: dict[str, Any]) -> tuple[list[dict[str, Any]], int | None]:
    sv = data.get('searchVO') or {}
    total = sv.get('totalCount')
    items = sv.get('listVO') or next(iter((sv.get('catMap') or {}).values()), {}).get('listVO') or []
    return list(items), (int(total) if total is not None else None)


class ResumeCrawler:
    def __init__(self, root: Path, *, max_bytes: int = MAX_BYTES, registry=None,
                 max_requests: int | None = None, trial: bool = False):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_bytes = min(int(max_bytes or MAX_BYTES), MAX_BYTES)
        self.registry = registry
        self.max_requests = max_requests
        self.trial = trial
        self.requests = 0
        self.last: dict[str, float] = {}
        self.last_save = 0.0
        self.last_report = 0.0
        self.last_report_bytes = 0
        self.stopped_reason: str | None = None
        self.stop_code = 1
        self.extra_bytes = 0
        self.total_items: int | None = None
        self.items: list[dict[str, Any]] = []
        self.state_path = self.root / 'crawl-state.json'
        self.state: dict[str, Any] = {'material_id': MATERIAL_ID, 'files': {}, 'skipped': {}}
        if not trial:
            if self.state_path.is_file():
                try:
                    self.state = json.loads(self.state_path.read_text(encoding='utf-8'))
                except Exception as exc:  # noqa: BLE001
                    raise SystemExit(f'crawl-state.json 无法解析：{exc}')
            self.state.setdefault('material_id', MATERIAL_ID)
            self.state.setdefault('files', {})
            self.state.setdefault('skipped', {})
            self.files = self.state['files']
            self.skipped = self.state['skipped']
            self.state.pop('blocked_at', None)
            self.state.pop('blocked_reason', None)
            self.state.pop('blocked_url', None)
            self.state.pop('throttle', None)
            if not self.state.get('resume_refs_backfilled'):
                for key, entry in self.files.items():
                    rel = str(entry.get('path') or '')
                    if not rel.startswith('pages/'):
                        continue
                    path = self.root / rel
                    if path.is_file() and path.stat().st_size == entry.get('size_bytes'):
                        entry.setdefault('refs_done', True)
                self.state['resume_refs_backfilled'] = now()
            disk = path_bytes(self.root)
            self.extra_bytes = max(0, disk - sum(e.get('size_bytes', 0) for e in self.files.values()))
            atomic_json(self.state_path, self.state)
        else:
            self.files = {}
            self.skipped = {}
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': USER_AGENT})

    def used(self) -> int:
        return sum(e.get('size_bytes', 0) for e in self.files.values()) + self.extra_bytes

    def remaining(self) -> int:
        return self.max_bytes - self.used()

    def verified(self, key: str) -> dict[str, Any] | None:
        entry = self.files.get(key)
        if not entry:
            return None
        path = self.root / str(entry.get('path') or '')
        if path.is_file() and path.stat().st_size == entry.get('size_bytes'):
            return entry
        return None

    def save(self, force: bool = False) -> None:
        if self.trial:
            return
        current = time.time()
        if not force and current - self.last_save < SAVE_INTERVAL:
            return
        self.state['updated_at'] = now()
        self.state['file_count'] = len(self.files)
        self.state['payload_bytes'] = sum(e.get('size_bytes', 0) for e in self.files.values())
        atomic_json(self.state_path, self.state)
        self.last_save = current
        self.report()

    def report(self, force: bool = False) -> None:
        if self.trial or self.registry is None:
            return
        current = time.time()
        used = self.used()
        if not force and current - self.last_report < REPORT_INTERVAL and used - self.last_report_bytes < REPORT_STEP:
            return
        self.last_report, self.last_report_bytes = current, used
        try:
            report_downloading(self.registry, MATERIAL_ID, self.root, used, source_url=SOURCE_URL)
        except Exception as exc:  # noqa: BLE001
            log.warning('进度上报失败：%s', exc)

    def block(self, reason: str, url: str) -> None:
        self.stopped_reason = reason
        self.stop_code = 2
        self.state.update(blocked_at=now(), blocked_reason=reason, blocked_url=url, throttle=True)
        if self.registry is not None:
            self.state['site_block'] = trip(self.registry, url, reason)
        self.save(force=True)
        raise Stop(f'熔断 {reason}: {url}', 2, throttle=True)

    def wait_gap(self, host: str) -> None:
        last = self.last.get(host)
        if last is not None:
            delay = random.uniform(*GAP) - (time.time() - last)
            if delay > 0:
                time.sleep(delay)

    def request(self, url: str, *, check_captcha: bool = False) -> requests.Response:
        if self.max_requests is not None and self.requests >= self.max_requests:
            raise BudgetExceeded(f'达到试跑请求上限 {self.max_requests}')
        host = (urlsplit(url).hostname or '').lower()
        self.wait_gap(host)
        self.requests += 1
        last_error = ''
        for attempt in range(MAX_RETRIES + 1):
            try:
                resp = self.session.get(url, timeout=(30, 120), stream=False)
            except TRANSIENT_ERRORS as exc:
                self.last[host] = time.time()
                last_error = f'{type(exc).__name__}: {exc}'
                if attempt >= MAX_RETRIES:
                    raise SkipUrl(last_error[:300]) from exc
                wait = random.uniform(*RETRY_WAIT)
                log.warning('重试 %s：%s，等待 %.0fs', url, last_error, wait)
                time.sleep(wait)
                continue
            self.last[host] = time.time()
            body = resp.content
            if reason := throttle_reason(resp.status_code, body):
                resp.close()
                self.block(reason, url)
            if resp.status_code in TRANSIENT_STATUSES:
                resp.close()
                last_error = f'HTTP {resp.status_code}'
                if attempt >= MAX_RETRIES:
                    raise SkipUrl(last_error)
                wait = random.uniform(*RETRY_WAIT)
                log.warning('重试 %s：%s，等待 %.0fs', url, last_error, wait)
                time.sleep(wait)
                continue
            if resp.status_code >= 400:
                resp.close()
                raise SkipUrl(f'HTTP {resp.status_code}')
            if check_captcha and 'html' in (resp.headers.get('Content-Type') or '').lower() and len(body) < 20000:
                low = body.decode('utf-8', errors='ignore').lower()
                hit = next((t for t in CAPTCHA_TEXTS if t.lower() in low), None)
                if hit:
                    resp.close()
                    raise Stop(f'页面出现验证码（“{hit}”），停止且不绕过：{url}', 3)
            return resp
        raise SkipUrl(last_error[:300])

    def download(self, url: str, target: Path, limit: int) -> tuple[int, str, str]:
        if self.max_requests is not None and self.requests >= self.max_requests:
            raise BudgetExceeded(f'达到试跑请求上限 {self.max_requests}')
        host = (urlsplit(url).hostname or '').lower()
        self.wait_gap(host)
        self.requests += 1
        last_error = ''
        for attempt in range(MAX_RETRIES + 1):
            resp = None
            part = target.with_name(target.name + '.part')
            try:
                try:
                    resp = self.session.get(url, timeout=(30, 120), stream=True)
                except TRANSIENT_ERRORS as exc:
                    self.last[host] = time.time()
                    last_error = f'{type(exc).__name__}: {exc}'
                    if attempt >= MAX_RETRIES:
                        raise SkipUrl(last_error[:300]) from exc
                    wait = random.uniform(*RETRY_WAIT)
                    log.warning('重试 %s：%s，等待 %.0fs', url, last_error, wait)
                    time.sleep(wait)
                    continue
                self.last[host] = time.time()
                chunks = resp.iter_content(CHUNK)
                first = b''
                for chunk in chunks:
                    first += chunk
                    if len(first) >= 65536 or first.startswith(b'%PDF'):
                        break
                head = b'' if first.startswith(b'%PDF') else first
                if reason := throttle_reason(resp.status_code, head):
                    self.block(reason, url)
                if resp.status_code in TRANSIENT_STATUSES:
                    last_error = f'HTTP {resp.status_code}'
                    if attempt >= MAX_RETRIES:
                        raise SkipUrl(last_error)
                    wait = random.uniform(*RETRY_WAIT)
                    log.warning('重试 %s：%s，等待 %.0fs', url, last_error, wait)
                    time.sleep(wait)
                    continue
                if resp.status_code >= 400:
                    raise SkipUrl(f'HTTP {resp.status_code}')
                ctype = resp.headers.get('Content-Type') or ''
                if 'html' in ctype.lower() and len(head) < 20000:
                    low = head.decode('utf-8', errors='ignore').lower()
                    hit = next((t for t in CAPTCHA_TEXTS if t.lower() in low), None)
                    if hit:
                        raise Stop(f'页面出现验证码（“{hit}”），停止且不绕过：{url}', 3)
                target.parent.mkdir(parents=True, exist_ok=True)
                digest = hashlib.sha256()
                size = 0
                with part.open('wb') as fh:
                    for chunk in self._chain(first, chunks):
                        size += len(chunk)
                        if size > limit:
                            raise CapExceeded(f'超过单素材剩余额度：{url}')
                        digest.update(chunk)
                        fh.write(chunk)
                if size == 0:
                    raise SkipUrl('空响应')
                os.replace(part, target)
                return size, digest.hexdigest(), ctype
            finally:
                if resp is not None:
                    resp.close()
                part.unlink(missing_ok=True)
        raise SkipUrl(last_error[:300])

    @staticmethod
    def _chain(first: bytes, rest):
        if first:
            yield first
        for chunk in rest:
            if chunk:
                yield chunk

    def fetch_list_page(self, page: int) -> dict[str, Any]:
        url = list_url(page)
        resp = self.request(url)
        body = resp.content
        try:
            data = json.loads(body.decode(resp.encoding or 'utf-8'))
        except ValueError as exc:
            raise SkipUrl(f'列表页非 JSON：{body[:80]!r}') from exc
        rel = f'list/p{page:03d}.json'
        atomic_bytes(self.root / rel, body)
        if not self.trial:
            self.files[f'list:{page}'] = {
                'path': rel, 'source_url': url, 'final_url': resp.url, 'size_bytes': len(body),
                'sha256': sha256_bytes(body), 'content_type': resp.headers.get('Content-Type') or '',
                'fetched_at': now()}
            self.save(force=True)
        return data

    def load_items(self) -> tuple[list[dict[str, Any]], int | None]:
        first = self.root / 'list' / 'p001.json'
        data = None
        if not self.trial and first.is_file():
            try:
                data = json.loads(first.read_bytes())
            except Exception:  # noqa: BLE001
                data = None
        if data is None:
            data = self.fetch_list_page(1)
        items, total = list_items_from(data)
        pages = math.ceil(total / PAGE_N) if total else 1
        for page in range(2, pages + 1):
            path = self.root / 'list' / f'p{page:03d}.json'
            cached = None
            if path.is_file():
                try:
                    cached = json.loads(path.read_bytes())
                except Exception:  # noqa: BLE001
                    cached = None
            if cached is None:
                cached = self.fetch_list_page(page)
            page_items, _ = list_items_from(cached)
            if not page_items:
                break
            items += page_items
        uniq = {item['url']: item for item in items if item.get('url')}
        self.total_items = total if total is not None else len(uniq)
        self.items = list(uniq.values())
        return self.items, total

    def parse_page(self, html: bytes, base_url: str) -> tuple[Any, list[tuple[str, str]], list[str]]:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, 'html.parser')
        body = soup.select_one('#UCAP-CONTENT') or soup.select_one('.pages_content')
        if body is None:
            return None, [], []
        attachments: list[tuple[str, str]] = []
        images: list[str] = []
        for a in body.find_all('a', href=True):
            url = urljoin(base_url, a['href'].strip())
            if urlsplit(url).path.lower().endswith(ATT) and urlsplit(url).scheme in ('http', 'https'):
                attachments.append((url, a.get_text(strip=True)[:200]))
        for im in body.find_all('img'):
            src = im.get('src') or ''
            if not src or src.startswith('data:'):
                continue
            url = urljoin(base_url, src)
            if urlsplit(url).scheme in ('http', 'https'):
                images.append(url)
        return body, attachments, images

    def ensure_refs(self, entry: dict[str, Any], item: dict[str, Any]) -> None:
        path = self.root / str(entry.get('path') or '')
        if not path.is_file():
            return
        page_url = str(entry.get('source_url') or item.get('url') or '')
        base_url = str(entry.get('final_url') or page_url)
        html = path.read_bytes()
        body, attachments, images = self.parse_page(html, base_url)
        if body is None:
            low = html[:20000].decode('utf-8', errors='ignore')
            if hit := next((t for t in LOGIN_TEXTS if t in low), None):
                raise Stop(f'页面需要登录/付费（“{hit}”），停止且不绕过：{page_url}', 3)
            entry['refs_done'] = True
            return
        pid = page_id(item['url'], item)
        seen: set[str] = set()
        for url, label in attachments:
            if url in seen:
                continue
            seen.add(url)
            if self.verified(url):
                continue
            self.fetch_ref(url, f'files/{pid}/{name_of(url)}', {'page': page_url, 'label': label})
        for url in images:
            if url in seen:
                continue
            seen.add(url)
            if self.verified(url):
                continue
            self.fetch_ref(url, f'img/{pid}/{name_of(url)}', {'page': page_url, 'image': True})
        entry['refs_done'] = True

    def fetch_ref(self, url: str, rel: str, meta: dict[str, Any]) -> None:
        if self.remaining() <= 0:
            raise CapExceeded(f'达到单素材上限：{url}')
        target = self.root / rel
        try:
            size, sha, ctype = self.download(url, target, self.remaining())
        except CapExceeded:
            raise
        except (SkipUrl, OSError) as exc:
            self.skipped[url] = str(exc)[:300]
            self.save(force=True)
            log.warning('跳过 %s：%s', url, exc)
            return
        self.files[url] = {'path': rel, 'source_url': url, 'size_bytes': size, 'sha256': sha,
                           'content_type': ctype, 'fetched_at': now(), **meta}
        self.save()
        log.info('取到 %d B %s', size, url)

    def crawl_item(self, item: dict[str, Any]) -> str:
        url = item['url']
        if 'gov.cn' not in (urlsplit(url).hostname or ''):
            self.skipped[url] = 'offsite'
            return 'skipped'
        entry = self.verified(url)
        if entry is not None:
            if not entry.get('refs_done'):
                self.ensure_refs(entry, item)
                self.save(force=True)
            return 'have'
        if self.remaining() <= 0:
            raise CapExceeded('达到单素材上限')
        resp = self.request(url, check_captcha=True)
        body = resp.content
        if len(body) > self.remaining():
            raise CapExceeded(f'超过单素材剩余额度：{url}')
        pid = page_id(url, item)
        rel = f'pages/{pid}.htm'
        atomic_bytes(self.root / rel, body)
        entry = {'path': rel, 'source_url': url, 'final_url': resp.url, 'size_bytes': len(body),
                 'sha256': sha256_bytes(body), 'content_type': resp.headers.get('Content-Type') or '',
                 'fetched_at': now(), 'title': re.sub(r'<[^>]+>', '', str(item.get('title') or '')),
                 'pubtime': item.get('pubtimeStr'), 'pcode': item.get('pcode'),
                 'puborg': item.get('puborg'), 'search_id': item.get('id'), 'refs_done': False}
        self.files[url] = entry
        self.save(force=True)
        self.ensure_refs(entry, item)
        self.save(force=True)
        log.info('正文 %d B %s', len(body), url)
        return 'new'

    def run(self) -> dict[str, Any]:
        if not self.trial and self.registry is not None:
            try:
                assert_open(self.registry, SOURCE_URL)
            except SiteBlocked as exc:
                return {'status': 'refused', 'error': str(exc), 'exit': 2}
            self.report(force=True)
        new = have = skipped = 0
        consecutive = 0
        try:
            self.load_items()
            log.info('列表 %s 项，已取正文 %d，待续 %d', self.total_items, self.done_items(), len(self.items) - self.done_items())
            for item in self.items:
                if self.stopped_reason:
                    break
                if self.max_requests is not None and self.requests >= self.max_requests:
                    self.stopped_reason = f'达到请求上限 {self.max_requests}'
                    self.stop_code = 0
                    break
                try:
                    result = self.crawl_item(item)
                except CapExceeded as exc:
                    self.stopped_reason = 'max_bytes'
                    self.stop_code = 0
                    self.state['cap_hit'] = str(exc)[:300]
                    self.save(force=True)
                    log.error('达到单素材上限：%s', exc)
                    break
                except BudgetExceeded as exc:
                    self.stopped_reason = str(exc)
                    self.stop_code = 0
                    break
                except Stop as exc:
                    self.stopped_reason = str(exc)
                    self.stop_code = exc.code
                    self.save(force=True)
                    log.error('停止：%s', exc)
                    break
                except SkipUrl as exc:
                    self.skipped[item['url']] = str(exc)[:300]
                    self.save(force=True)
                    log.warning('跳过正文 %s：%s', item['url'], exc)
                    skipped += 1
                    consecutive += 1
                    if consecutive >= 3:
                        self.stopped_reason = f'连续 {consecutive} 篇正文失败，站点异常：{exc}'
                        self.stop_code = 1
                        break
                    continue
                consecutive = 0
                if result == 'new':
                    new += 1
                elif result == 'have':
                    have += 1
                else:
                    skipped += 1
                if (new + have + skipped) % 20 == 0:
                    self.save(force=True)
                    log.info('进度 新取 %d，已有 %d，跳过 %d，已用 %d 字节', new, have, skipped, self.used())
        except SiteBlocked as exc:
            self.stopped_reason = str(exc)
            self.stop_code = 2
        except Stop as exc:
            self.stopped_reason = str(exc)
            self.stop_code = exc.code
        except Exception as exc:  # noqa: BLE001
            self.stopped_reason = f'{type(exc).__name__}: {exc}'
            self.stop_code = 1
            log.exception('失败')
        finally:
            self.save(force=True)
        done = self.done_items()
        complete = (self.total_items is not None and done >= self.total_items and not self.skipped
                    and not self.stopped_reason)
        return {'status': 'done' if complete else 'partial',
                'exit': self.stop_code if self.stopped_reason else 0,
                'requests': self.requests, 'new': new, 'have': have, 'skipped_new': skipped,
                'items_done': done, 'items_total': self.total_items,
                'size_bytes': self.used(), 'stopped_reason': self.stopped_reason}

    def done_items(self) -> int:
        return sum(1 for item in self.items if (self.verified(item['url']) or {}).get('refs_done'))

    def write_manifest(self) -> Path:
        entries = []
        for key, entry in self.files.items():
            path = self.root / str(entry.get('path') or '')
            if not path.is_file():
                continue
            entries.append({'path': entry.get('path'), 'size_bytes': entry.get('size_bytes'),
                            'sha256': entry.get('sha256'),
                            'source_url': entry.get('source_url') or (key if key.startswith('http') else None)})
        manifest = {'material_id': MATERIAL_ID, 'root': self.root.as_posix(), 'generated_at': now(),
                    'source_url': SOURCE_URL, 'file_count': len(entries),
                    'total_bytes': sum(e['size_bytes'] or 0 for e in entries), 'files': entries}
        path = self.root / 'resume-manifest.json'
        atomic_json(path, manifest)
        return path

    def record(self, out: dict[str, Any]) -> dict[str, Any]:
        manifest = self.write_manifest()
        used = path_bytes(self.root)
        done = self.done_items()
        total = self.total_items or len(self.items)
        attachments = sum(1 for e in self.files.values() if str(e.get('path') or '').startswith('files/'))
        images = sum(1 for e in self.files.values() if e.get('image'))
        new = int(out.get('new') or 0)
        note = (f'国务院政策文件库：正文 {done}/{total} 篇（首轮 {max(0, done - new)} 篇，本轮续取 {new} 篇），'
                f'附件 {attachments} 个、正文图片 {images} 张；单素材上限 20GB，已用 {used} 字节，余量 '
                f'{max(0, self.max_bytes - used)} 字节')
        if self.stopped_reason == 'max_bytes':
            note += f'；已达上限，余下 {max(0, total - done)} 篇正文未取'
        elif self.stopped_reason:
            note += f'；停止：{self.stopped_reason[:300]}'
        if self.skipped:
            note += f'；跳过 {len(self.skipped)} 个 URL（明细见本地 crawl-state.json）'
        complete = (total is not None and done >= total and not self.skipped and not self.stopped_reason)
        return {'device_id': self.registry.device_id, 'device_name': self.registry.device_name,
                'status': 'downloaded' if complete else 'partial', 'availability': 'windows_local',
                'source_url': SOURCE_URL, 'path': self.root.as_posix(), 'size_bytes': used,
                'manifest_path': manifest.as_posix(), 'manifest_sha256': sha256_bytes(manifest.read_bytes()),
                'finished_at': now(), 'scope': {'items': done, 'total': total, 'note': note[-2000:]}}

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        if out.get('status') == 'refused':
            return {'registered': False, 'register_error': out.get('error')}
        return register_and_verify(self.registry, MATERIAL_ID, self.record(out))


def run_trial(max_requests: int, root: Path) -> int:
    root.mkdir(parents=True, exist_ok=True)
    crawler = ResumeCrawler(root, trial=True, max_requests=max_requests)
    saved = 0
    try:
        data = crawler.fetch_list_page(1)
        saved += 1
        items, total = list_items_from(data)
        log.info('试跑列表 total=%s 本页 %d 项', total, len(items))
        picked = [x for x in items if x.get('url') and 'gov.cn' in (urlsplit(x['url']).hostname or '')][:2]
        for item in picked:
            if crawler.requests >= max_requests:
                break
            try:
                resp = crawler.request(item['url'], check_captcha=True)
            except Stop as exc:
                print(json.dumps({'trial': 'stopped', 'error': str(exc)}, ensure_ascii=False))
                return 3
            except (SkipUrl, BudgetExceeded) as exc:
                log.warning('试跑详情跳过 %s：%s', item['url'], exc)
                continue
            body = resp.content
            rel = f"pages/{page_id(item['url'], item)}.htm"
            atomic_bytes(root / rel, body)
            saved += 1
            log.info('试跑正文 %d B %s', len(body), item['url'])
    except Stop as exc:
        print(json.dumps({'trial': 'stopped', 'error': str(exc)}, ensure_ascii=False))
        return exc.code or 2
    except (SkipUrl, BudgetExceeded) as exc:
        log.warning('试跑提前结束：%s', exc)
    print(json.dumps({'trial': 'ok', 'requests': crawler.requests, 'files': saved,
                      'dir': root.as_posix()}, ensure_ascii=False))
    return 0 if saved else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.sd_b1bb05774bdb',
                                 description='国务院政策文件库（sd-b1bb05774bdb）续采')
    ap.add_argument('--max-bytes', type=int, default=MAX_BYTES)
    ap.add_argument('--out', type=Path, default=OUT)
    ap.add_argument('--max-requests', type=int)
    ap.add_argument('--no-register', action='store_true')
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    trial_n, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if trial_n and trial_dir:
        return run_trial(int(trial_n), Path(trial_dir))
    try:
        from ..codehub import CodeHubSkillDep
        registry = CodeHubSkillDep()
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({'error': f'CodeHub 连接失败：{type(exc).__name__}: {exc}'}, ensure_ascii=False))
        return 1
    try:
        assert_open(registry, SOURCE_URL)
    except SiteBlocked as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False))
        return 2
    crawler = ResumeCrawler(Path(args.out), max_bytes=args.max_bytes, registry=registry,
                            max_requests=args.max_requests)
    out = crawler.run()
    if not args.no_register and args.max_requests is None and out.get('status') != 'refused':
        try:
            res = crawler.register(out)
            out['register'] = {k: v for k, v in res.items() if k != 'remote_record'}
        except Exception as exc:  # noqa: BLE001
            out['register'] = {'registered': False, 'error': f'{type(exc).__name__}: {exc}'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if out.get('status') == 'refused':
        return 2
    if out.get('register') and not out['register'].get('registered', True):
        return 1
    if out.get('exit') == 3:
        return 3
    if out.get('exit') == 2:
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
