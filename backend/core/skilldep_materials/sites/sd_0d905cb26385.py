"""GitHub 中文游戏仓库续采（sd-0d905cb26385）。

首轮只按星数取了检索结果前 10 个仓库（REST search 一次、codeload 快照，约 1069MB 估），
本地已取 454395172 字节。首轮 manifest 的 files 是列表格式，与 listing_crawl 的字典清单不兼容，
故用站点适配器直接续采。本适配器沿用首轮目录与 12 秒请求间隔，从检索第 1 页开始按星数
续取其余仓库，跳过首轮 manifest 中已校验的 ZIP；GitHub 检索 API 最多只返回前 1000 条。
单素材上限 20GB，超出的仓库不再取并在 scope.note 写明余量。403/412/429、限流文案或空白页
用 site_guard.trip 熔断并停止；需要登录/付费/验证码时停止且不绕过。试跑环境变量
SKILLDEP_RESUME_TRIAL / SKILLDEP_RESUME_TRIAL_DIR 生效时只发有限请求，写入试跑目录且不
登记 CodeHub。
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
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

import requests

try:
    import truststore

    truststore.inject_into_ssl()
except Exception:  # noqa: BLE001
    pass

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..progress import ProgressReporter
from ..site_guard import THROTTLE_TEXTS, SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-0d905cb26385'
SOURCE_URL = ('https://github.com/search?type=repositories&q=%22%E8%A7%86%E8%A7%89'
              '%E5%B0%8F%E8%AF%B4%22%20OR%20%22%E6%96%87%E5%AD%97%E5%86%92%E9%99%A9%22%20OR%20'
              '%22%E6%96%87%E5%AD%97%E6%B8%B8%E6%88%8F%22%20OR%20%22%E4%BA%92%E5%8A%A8%E5%B0%8F'
              '%E8%AF%B4%22%20OR%20%22%E5%89%A7%E6%83%85%E6%B8%B8%E6%88%8F%22%20OR%20%22galgame'
              '%E5%BC%95%E6%93%8E%22%20in%3Aname%2Cdescription')
ROOT = Path(r'F:/data/m2610skilldep/游戏/电子冒险与互动叙事游戏/GitHub 中文游戏仓库（本类型关键词）_sd-0d905cb26385')
ORIGINALS = ROOT / 'originals' / MATERIAL_ID
SEARCH_API = 'https://api.github.com/search/repositories'
CODELOAD = 'https://codeload.github.com/{full_name}/zip/HEAD'
PER_PAGE = 100
MAX_SEARCH_PAGES = 10
MAX_SEARCH_RESULTS = 1000
GAP = (12.0, 15.0)
RETRY_WAIT = (60.0, 180.0)
TRIAL_RETRY_WAIT = (1.0, 2.0)
MAX_RETRIES = 2
MAX_CONSECUTIVE_ERRORS = 3
TRIAL_DETAILS = 2
TRIAL_DETAIL_MAX_BYTES = 64 * 1024 * 1024
GB = 1024 ** 3
MAX_BYTES = 20 * GB
CHUNK = 1 << 18
LOGIN_STATUSES = (401, 407)
THROTTLE_STATUSES = (403, 412, 429)
TRANSIENT_STATUSES = (500, 502, 503, 504)
GONE_STATUSES = (404, 410, 451)
ZIP_MAGIC = (b'PK\x03\x04', b'PK\x05\x06')
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')
LOGIN_TEXTS = ('sign in', 'log in', 'access denied', 'forbidden', '登录', '注册')
THROTTLE_TEXTS_EXTRA = ('rate limit', 'too many requests', 'api rate limit exceeded', 'secondary rate limit')
log = logging.getLogger('sd_0d905cb26385')


class Stop(RuntimeError):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class Transient(RuntimeError):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def human(n: int) -> str:
    for unit, size in (('GB', GB), ('MB', 1024 ** 2), ('KB', 1024)):
        if abs(n) >= size:
            return f'{n / size:.2f}{unit}'
    return f'{n}B'


def _wj(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


def _rj(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default


def _repo_name(url: Any) -> str | None:
    match = re.match(r'^https?://codeload\.github\.com/([^/]+/[^/]+)/zip/', str(url or ''))
    return match.group(1) if match else None


def _safe_filename(full_name: str) -> str:
    text = str(full_name or '').replace('/', '__')
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', text)
    return (text.strip(' .')[:180] or 'repo') + '.zip'


def _query_from_source() -> str:
    values = parse_qs(urlparse(SOURCE_URL).query).get('q') or []
    if not values or not values[0].strip():
        raise ValueError('素材 URL 缺少检索查询 q')
    return values[0]


class Crawler:
    def __init__(self, registry, root: Path = ORIGINALS, *, max_bytes: int = MAX_BYTES,
                 trial: bool = False, max_requests: int | None = None):
        self.reg = registry
        self.root = Path(root)
        self.max_bytes = int(max_bytes)
        self.trial = trial
        self.max_requests = max_requests
        self.query = _query_from_source()
        self.requests = 0
        self.last = 0.0
        self.consecutive_errors = 0
        self.pages = 0
        self.total_count: int | None = None
        self.seen: set[str] = set()
        self.stopped: str | None = None
        self.exit_code = 0
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': USER_AGENT,
                                     'Accept': 'application/vnd.github+json',
                                     'X-GitHub-Api-Version': '2022-11-28'})
        self.root.mkdir(parents=True, exist_ok=True)
        self.mpath = self.root / 'manifest.json'
        raw = _rj(self.mpath, None)
        self.meta = {k: v for k, v in raw.items() if k != 'files'} if isinstance(raw, dict) else {}
        entries = raw.get('files') if isinstance(raw, dict) else raw
        if not isinstance(entries, list):
            entries = []
        self._entries: dict[str, dict[str, Any]] = {}
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            repo = _repo_name(entry.get('url') or entry.get('source_url'))
            if not repo or not entry.get('path') or not self._entry_ok(entry):
                continue
            self._entries[repo] = entry
        self.prior = dict(self._entries)
        self.prior_bytes = sum(int(e.get('size_bytes') or 0) for e in self.prior.values())
        self.total_count = self.meta.get('search_total') if isinstance(self.meta.get('search_total'), int) else None
        self.search = self.meta.get('search') if isinstance(self.meta.get('search'), dict) else {}
        self.failures: list[dict[str, Any]] = []
        self.over_cap: list[dict[str, Any]] = []
        self.stats: dict[str, Any] = {'search_incomplete': False, 'search_capped': False, 'pages_exhausted': False}
        if not self.trial:
            assert_open(registry, SOURCE_URL)
        self.reporter = None
        if registry is not None:
            self.reporter = ProgressReporter(
                registry, MATERIAL_ID, self.root, source_url=SOURCE_URL,
                baseline_bytes=self.prior_bytes, announce=True, scope=lambda: {'items': len(self.entries)})
        self._save_manifest()

    @property
    def entries(self) -> dict[str, dict[str, Any]]:
        return self._entries

    def _entry_path(self, entry: dict[str, Any]) -> Path:
        path = Path(str(entry.get('path') or ''))
        return path if path.is_absolute() else self.root / path

    def _entry_ok(self, entry: dict[str, Any] | None) -> bool:
        if not entry:
            return False
        path = self._entry_path(entry)
        try:
            return path.is_file() and path.stat().st_size == int(entry.get('size_bytes') or 0)
        except OSError:
            return False

    def have(self, repo: str) -> dict[str, Any] | None:
        entry = self.entries.get(repo)
        return entry if self._entry_ok(entry) else None

    def new_files(self) -> dict[str, dict[str, Any]]:
        return {repo: entry for repo, entry in self.entries.items()
                if repo not in self.prior and self._entry_ok(entry)}

    def new_bytes(self) -> int:
        return sum(int(e.get('size_bytes') or 0) for e in self.new_files().values())

    def total_payload(self) -> int:
        return sum(int(e.get('size_bytes') or 0) for e in self.entries.values() if self._entry_ok(e))

    def _save_manifest(self) -> None:
        self.meta.update(
            material_id=MATERIAL_ID, source_url=SOURCE_URL, source_page=SOURCE_URL,
            files=list(self.entries.values()), file_count=len(self.entries),
            payload_bytes=self.total_payload(), updated_at=now(),
            failed=self.failures, over_cap=self.over_cap, search=self.search,
            search_total=self.total_count, search_pages=self.pages,
            search_capped=self.stats['search_capped'], search_incomplete=self.stats['search_incomplete'],
            pages_exhausted=self.stats['pages_exhausted'],
            prior_repos={repo: {'path': e.get('path'), 'size_bytes': e.get('size_bytes')}
                         for repo, e in self.prior.items()},
            prior_bytes=self.prior_bytes, new_bytes=self.new_bytes(),
            requests=self.requests, stopped=self.stopped)
        _wj(self.mpath, self.meta)

    def _pace(self) -> None:
        wait = self.last + random.uniform(*GAP) - time.time()
        if wait > 0:
            time.sleep(wait)

    def _retry_wait(self) -> float:
        return random.uniform(*(TRIAL_RETRY_WAIT if self.trial else RETRY_WAIT))

    def _request(self, url: str, *, params: dict[str, Any] | None = None,
                 stream: bool = False, timeout: float = 90) -> requests.Response:
        if self.max_requests is not None and self.requests >= self.max_requests:
            raise Stop(f'达到试跑请求上限 {self.max_requests}', 0)
        self._pace()
        self.requests += 1
        try:
            resp = self.session.get(url, params=params, timeout=timeout, stream=stream, allow_redirects=True)
        except requests.RequestException as exc:
            self.last = time.time()
            raise Transient(f'{type(exc).__name__}: {exc}'[:300]) from exc
        self.last = time.time()
        return resp

    def _trip(self, url: str, reason: str) -> None:
        record = trip(self.reg, url, reason) if self.reg is not None else {'tripped': False, 'trial': True}
        raise Stop(f'触发站点熔断：{reason} {url} -> {record}', 2)

    @staticmethod
    def _throttle_text(body: bytes) -> str | None:
        head = body[:65536].decode('utf-8', errors='ignore')
        low = head.lower()
        hit = (next((t for t in THROTTLE_TEXTS if t in head), None)
               or next((t for t in THROTTLE_TEXTS_EXTRA if t in low), None))
        return f'正文含“{hit}”' if hit else None

    @staticmethod
    def _login_text(body: bytes) -> str | None:
        low = body[:65536].decode('utf-8', errors='ignore').lower()
        return next((t for t in LOGIN_TEXTS if t.lower() in low), None)

    def _store_search(self, page: int, body: bytes, url: str) -> None:
        rel = f'list/page-{page:05d}.json'
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + '.part')
        tmp.write_bytes(body)
        os.replace(tmp, path)
        self.search[f'page-{page:05d}'] = {
            'path': rel, 'source_url': url, 'size_bytes': len(body),
            'sha256': hashlib.sha256(body).hexdigest(), 'fetched_at': now()}
        self.pages = max(self.pages, page)
        self._save_manifest()

    def search_page(self, page: int) -> dict[str, Any]:
        params = {'q': self.query, 'sort': 'stars', 'order': 'desc', 'per_page': PER_PAGE, 'page': page}
        last_reason = '未完成'
        for attempt in range(MAX_RETRIES + 1):
            try:
                resp = self._request(SEARCH_API, params=params, timeout=60)
            except Transient as exc:
                last_reason = str(exc)[:300]
                if attempt >= MAX_RETRIES:
                    raise Stop(f'检索 API 重试后仍失败：{last_reason}', 5) from exc
                wait = self._retry_wait()
                log.info('检索第 %d 页等待重试 %d/%d %.0fs：%s', page, attempt + 1, MAX_RETRIES, wait, exc)
                time.sleep(wait)
                continue
            try:
                status = resp.status_code
                body = resp.content
                ctype = (resp.headers.get('Content-Type') or '').lower()
                if status in LOGIN_STATUSES:
                    raise Stop(f'{SEARCH_API} 需要登录（HTTP {status}），停止且不绕过', 3)
                if status in THROTTLE_STATUSES:
                    self._trip(SEARCH_API, f'HTTP {status}')
                if status in TRANSIENT_STATUSES:
                    raise Transient(f'HTTP {status}')
                if status != 200:
                    raise Stop(f'检索 API 返回 HTTP {status}：{body[:200]!r}', 1)
                if not body.strip():
                    self._trip(SEARCH_API, '检索 API 返回空白页')
                if 'html' in ctype:
                    low = body[:65536].decode('utf-8', errors='ignore').lower()
                    if hit := next((t for t in CAPTCHA_TEXTS if t.lower() in low), None):
                        raise Stop(f'{SEARCH_API} 返回验证码页面（{hit}），停止且不绕过', 3)
                    if hit := self._login_text(body):
                        raise Stop(f'{SEARCH_API} 返回登录/拒绝页面（{hit}），停止且不绕过', 3)
                    self._trip(SEARCH_API, '检索 API 返回 HTML')
                try:
                    obj = json.loads(body.decode('utf-8'))
                except ValueError as exc:
                    reason = self._throttle_text(body) or throttle_reason(200, body, expect_body=True)
                    if reason:
                        self._trip(SEARCH_API, reason)
                    raise Stop(f'检索 API 返回非 JSON：{body[:120]!r}', 1) from exc
                if not isinstance(obj, dict) or not isinstance(obj.get('items'), list) \
                        or not isinstance(obj.get('total_count'), int):
                    raise Stop(f'检索 API 返回结构异常：{str(obj)[:200]}', 1)
                self._store_search(page, body, resp.url or SEARCH_API)
                return obj
            except Transient as exc:
                last_reason = str(exc)[:300]
            finally:
                resp.close()
            if attempt >= MAX_RETRIES:
                raise Stop(f'检索 API 重试后仍失败：{last_reason}', 5)
            wait = self._retry_wait()
            log.info('检索第 %d 页等待重试 %d/%d %.0fs：%s', page, attempt + 1, MAX_RETRIES, wait, last_reason)
            time.sleep(wait)
        raise Stop(f'检索 API 失败：{last_reason}', 5)

    def download_repo(self, item: dict[str, Any]) -> dict[str, Any]:
        repo = str(item.get('full_name') or '')
        if not repo:
            return {'status': 'failed', 'reason': '缺少 full_name'}
        if self.have(repo):
            return {'status': 'ok', 'entry': self.entries[repo]}
        declared = int(item.get('size') or 0) * 1024
        remaining = max(0, self.max_bytes - self.total_payload())
        if declared and declared > remaining:
            return {'status': 'over_cap', 'declared': declared}
        rel = f'files/{_safe_filename(repo)}'
        dest = self.root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        url = CODELOAD.format(full_name=quote(repo, safe='/'))
        part = dest.with_name(dest.name + '.part')
        last_reason = '未完成'
        for attempt in range(MAX_RETRIES + 1):
            try:
                resp = self._request(url, stream=True, timeout=120)
            except Transient as exc:
                last_reason = str(exc)[:300]
                if attempt >= MAX_RETRIES:
                    break
                wait = self._retry_wait()
                log.info('下载 %s 等待重试 %d/%d %.0fs：%s', repo, attempt + 1, MAX_RETRIES, wait, last_reason)
                time.sleep(wait)
                continue
            try:
                status = resp.status_code
                ctype = resp.headers.get('Content-Type') or ''
                if status in LOGIN_STATUSES:
                    raise Stop(f'{url} 需要登录（HTTP {status}），停止且不绕过', 3)
                if status in THROTTLE_STATUSES:
                    self._trip(url, f'HTTP {status}')
                if status in TRANSIENT_STATUSES:
                    raise Transient(f'HTTP {status}')
                if status in GONE_STATUSES:
                    last_reason = f'HTTP {status}'
                    break
                if status != 200:
                    raise Transient(f'HTTP {status}')
                digest, size, head = hashlib.sha256(), 0, b''
                with part.open('wb') as fh:
                    for chunk in resp.iter_content(CHUNK):
                        if not chunk:
                            continue
                        if not head:
                            head = chunk[:65536]
                        size += len(chunk)
                        if self.total_payload() + size > self.max_bytes:
                            return {'status': 'over_cap', 'declared': size, 'aborted': True}
                        digest.update(chunk)
                        fh.write(chunk)
                if size == 0:
                    self._trip(url, '下载返回空白页')
                if head[:4] not in ZIP_MAGIC or not zipfile.is_zipfile(part):
                    low = head.decode('utf-8', errors='ignore').lower()
                    if hit := next((t for t in CAPTCHA_TEXTS if t.lower() in low), None):
                        raise Stop(f'{url} 返回验证码/拦截页面（{hit}），停止且不绕过', 3)
                    if hit := self._login_text(head):
                        raise Stop(f'{url} 返回登录/拒绝页面（{hit}），停止且不绕过', 3)
                    reason = self._throttle_text(head) or throttle_reason(200, head, expect_body=True)
                    if reason:
                        self._trip(url, reason)
                    last_reason = '返回非 ZIP（疑似错误页）'
                    break
                os.replace(part, dest)
                entry = {'url': url, 'final_url': resp.url, 'path': rel, 'size_bytes': size,
                         'sha256': digest.hexdigest(), 'content_type': ctype, 'fetched_at': now(),
                         'api_size_bytes': declared or None, 'stars': item.get('stargazers_count'),
                         'fork': bool(item.get('fork'))}
                self.entries[repo] = entry
                self._save_manifest()
                if self.reporter is not None:
                    self.reporter.update(self.new_bytes())
                log.info('已取 %s %s（累计 %s）', repo, human(size), human(self.total_payload()))
                return {'status': 'ok', 'entry': entry}
            except Transient as exc:
                last_reason = str(exc)[:300]
            finally:
                resp.close()
                part.unlink(missing_ok=True)
            if attempt < MAX_RETRIES:
                wait = self._retry_wait()
                log.info('下载 %s 等待重试 %d/%d %.0fs：%s', repo, attempt + 1, MAX_RETRIES, wait, last_reason)
                time.sleep(wait)
        self.failures.append({'repo': repo, 'reason': last_reason})
        self.consecutive_errors += 1
        log.warning('下载 %s 失败：%s', repo, last_reason)
        return {'status': 'failed', 'reason': last_reason}

    def _trial_items(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        picked: list[dict[str, Any]] = []
        for item in items:
            repo = str(item.get('full_name') or '')
            if not repo:
                continue
            if int(item.get('size') or 0) * 1024 > TRIAL_DETAIL_MAX_BYTES:
                continue
            picked.append(item)
            if len(picked) >= TRIAL_DETAILS:
                break
        if len(picked) < TRIAL_DETAILS:
            chosen = {str(x.get('full_name') or '') for x in picked}
            for item in items:
                repo = str(item.get('full_name') or '')
                if not repo or repo in chosen:
                    continue
                picked.append(item)
                chosen.add(repo)
                if len(picked) >= TRIAL_DETAILS:
                    break
        return picked

    def _run_trial(self) -> None:
        obj = self.search_page(1)
        self.total_count = int(obj.get('total_count') or 0)
        items = [item for item in (obj.get('items') or []) if isinstance(item, dict)]
        for item in items:
            repo = str(item.get('full_name') or '')
            if repo:
                self.seen.add(repo)
        for item in self._trial_items(items):
            if self.max_requests is not None and self.requests >= self.max_requests:
                self.stopped = f'达到试跑请求上限 {self.max_requests}'
                break
            result = self.download_repo(item)
            if result['status'] == 'ok':
                self.consecutive_errors = 0
            elif result['status'] == 'over_cap':
                self.over_cap.append({'repo': item.get('full_name'), 'declared': result.get('declared')})
                break
            elif self.consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                self.stopped = '连续下载失败'
                break

    def _run_full(self) -> None:
        page = 1
        while page <= MAX_SEARCH_PAGES:
            obj = self.search_page(page)
            self.stats['search_incomplete'] = (self.stats['search_incomplete']
                                               or bool(obj.get('incomplete_results')))
            if self.total_count is None:
                self.total_count = int(obj.get('total_count') or 0)
                if self.total_count > MAX_SEARCH_RESULTS:
                    self.stats['search_capped'] = True
            items = [item for item in (obj.get('items') or []) if isinstance(item, dict)]
            if not items:
                break
            for item in items:
                repo = str(item.get('full_name') or '')
                if not repo or repo in self.seen:
                    continue
                self.seen.add(repo)
                if self.have(repo):
                    continue
                result = self.download_repo(item)
                if result['status'] == 'ok':
                    self.consecutive_errors = 0
                elif result['status'] == 'over_cap':
                    self.over_cap.append({
                        'repo': repo, 'declared': result.get('declared') or 0,
                        'aborted': bool(result.get('aborted'))})
                    if result.get('aborted'):
                        raise Stop('下载过程中超出素材 20GB 上限，停止', 4)
                elif self.consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                    raise Stop(f'连续 {self.consecutive_errors} 个仓库下载失败，停止', 5)
            limit = min(self.total_count or MAX_SEARCH_RESULTS, MAX_SEARCH_RESULTS)
            if len(self.seen) >= limit:
                break
            page += 1
        else:
            if self.total_count and len(self.seen) < self.total_count:
                self.stats['pages_exhausted'] = True
        if self.total_count and len(self.seen) >= MAX_SEARCH_RESULTS and self.total_count > MAX_SEARCH_RESULTS:
            self.stats['search_capped'] = True

    def run(self) -> dict[str, Any]:
        try:
            if self.reporter is not None:
                self.reporter.update(self.new_bytes())
            if self.trial:
                self._run_trial()
            else:
                self._run_full()
        except SiteBlocked as exc:
            self.stopped, self.exit_code = str(exc), 2
            log.error('站点熔断：%s', exc)
        except Stop as exc:
            self.stopped, self.exit_code = str(exc), exc.code
            log.error('停止：%s', exc)
        except Exception as exc:  # noqa: BLE001
            self.stopped, self.exit_code = f'{type(exc).__name__}: {exc}', 1
            log.exception('失败：%s', exc)
        finally:
            try:
                self._save_manifest()
            except Exception as exc:  # noqa: BLE001
                log.exception('写 manifest 失败：%s', exc)
            if self.reporter is not None:
                self.reporter.close()
        return self.summary()

    def _complete(self) -> bool:
        if self.trial or not self.total_count or self.total_count <= 0:
            return False
        if self.stats['search_capped'] or self.stats['search_incomplete']:
            return False
        if self.over_cap or self.failures:
            return False
        return len(self.entries) >= self.total_count

    def note(self) -> str:
        acquired = len(self.entries)
        new_files = len(self.new_files())
        new_bytes = self.new_bytes()
        total_payload = self.total_payload()
        remaining = max(0, self.max_bytes - total_payload)
        text = (f'续采 GitHub 检索结果（sort=stars、order=desc、per_page=100）：'
                f'已有 {len(self.prior)} 个 / {self.prior_bytes} 字节；'
                f'本轮新增 {new_files} 个 / {new_bytes} 字节；合计 {acquired} 个 / {total_payload} 字节；'
                f'上限 20GB（{self.max_bytes} 字节），余量 {remaining} 字节（{human(remaining)}）。')
        if self.total_count:
            text += f'检索总数 {self.total_count}。'
        if self.stats['search_capped']:
            text += (f'GitHub 检索 API 只枚举前 {MAX_SEARCH_RESULTS} 条，'
                     f'其余 {max(0, (self.total_count or 0) - MAX_SEARCH_RESULTS)} 条未枚举。')
        if self.over_cap:
            declared = sum(int(x.get('declared') or 0) for x in self.over_cap)
            examples = '、'.join(str(x.get('repo')) for x in self.over_cap[:5])
            text += f'超上限未取 {len(self.over_cap)} 个仓库（声明约 {declared} 字节：{examples}）。'
        if self.failures:
            examples = '、'.join(f'{x.get("repo")}（{x.get("reason")}）' for x in self.failures[:5])
            text += f'失败 {len(self.failures)} 个：{examples}。'
        if self.stats['search_incomplete']:
            text += 'GitHub 检索结果标记为不完整（incomplete_results）。'
        if self.stats['pages_exhausted']:
            text += '检索页提前耗尽，未覆盖全部检索结果。'
        if self.stopped:
            text += f'停止原因：{self.stopped}。'
        if self.total_count and acquired < self.total_count:
            text += f'检索结果中仍有 {self.total_count - acquired} 个仓库未取。'
        return text[:2000]

    def summary(self) -> dict[str, Any]:
        return {
            'material_id': MATERIAL_ID, 'trial': self.trial, 'requests': self.requests,
            'pages': self.pages, 'total_count': self.total_count, 'seen': len(self.seen),
            'acquired': len(self.entries), 'prior_files': len(self.prior),
            'prior_bytes': self.prior_bytes, 'new_files': len(self.new_files()),
            'new_bytes': self.new_bytes(), 'payload_bytes': self.total_payload(),
            'remaining_bytes': max(0, self.max_bytes - self.total_payload()),
            'over_cap': self.over_cap[:20], 'failed': self.failures[:20],
            'search_incomplete': self.stats['search_incomplete'],
            'search_capped': self.stats['search_capped'],
            'pages_exhausted': self.stats['pages_exhausted'],
            'files_written': len(self.search) + len(self.entries),
            'stopped': self.stopped, 'exit': self.exit_code,
        }

    def record(self) -> dict[str, Any]:
        self._save_manifest()
        status = 'downloaded' if self._complete() else 'partial'
        return {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name,
            'availability': 'windows_local', 'status': status,
            'path': self.root.as_posix(), 'size_bytes': self.total_payload(),
            'manifest_path': self.mpath.as_posix(), 'manifest_sha256': sha256_file(self.mpath),
            'source_url': SOURCE_URL, 'finished_at': now(),
            'scope': {'items': len(self.entries), 'note': self.note()},
        }

    def register(self) -> dict[str, Any]:
        return register_and_verify(self.reg, MATERIAL_ID, self.record())


def _trial_limits() -> tuple[int | None, Path | None]:
    raw_n, raw_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if not raw_n or not raw_dir:
        return None, None
    try:
        limit = max(1, int(raw_n))
    except ValueError:
        limit = 1
    return limit, Path(raw_dir)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='python -m backend.core.skilldep_materials.sites.sd_0d905cb26385',
        description='GitHub 中文游戏仓库续采（机械、可续、20GB 上限）')
    parser.add_argument('--root', type=Path, default=ORIGINALS)
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='单素材字节上限，默认 20GB')
    parser.add_argument('--max-requests', type=int, help='最多 HTTP 请求数（试跑/调试用）')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

    trial_n, trial_dir = _trial_limits()
    if trial_n is not None and trial_dir is not None:
        trial_dir.mkdir(parents=True, exist_ok=True)
        crawler = Crawler(None, trial_dir, max_bytes=args.max_bytes, trial=True, max_requests=trial_n)
        out = crawler.run()
        out['trial'] = True
        print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
        return 0 if out.get('files_written') else 1

    from ..codehub import CodeHubSkillDep

    try:
        reg = CodeHubSkillDep()
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({'material_id': MATERIAL_ID, 'status': 'failed',
                          'error': f'CodeHub 连接失败：{type(exc).__name__}: {exc}', 'exit': 1},
                         ensure_ascii=False, indent=1), flush=True)
        return 1
    try:
        crawler = Crawler(reg, args.root, max_bytes=args.max_bytes, max_requests=args.max_requests)
    except SiteBlocked as exc:
        print(json.dumps({'material_id': MATERIAL_ID, 'status': 'blocked', 'error': str(exc), 'exit': 2},
                         ensure_ascii=False, indent=1), flush=True)
        return 2
    out = crawler.run()
    if crawler.total_payload() > 0:
        try:
            result = crawler.register()
            remote = result.get('remote_record') or {}
            out['status'] = 'downloaded' if crawler._complete() else 'partial'
            out['register'] = {k: v for k, v in result.items() if k != 'remote_record'}
            out['read_back'] = {'status': remote.get('status'), 'size_bytes': remote.get('size_bytes'),
                                'scope_items': (remote.get('scope') or {}).get('items'),
                                'scope_note': (remote.get('scope') or {}).get('note')}
            if not result.get('registered'):
                out['exit'] = 1
        except Exception as exc:  # noqa: BLE001
            out['register'] = {'registered': False, 'register_error': f'{type(exc).__name__}: {exc}'[:500]}
            out['exit'] = 1
    else:
        out['exit'] = 1
    print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
    return int(out.get('exit') or 0)


if __name__ == '__main__':
    raise SystemExit(main())
