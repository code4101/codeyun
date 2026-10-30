"""GitHub 中文游戏仓库检索结果续采（sd-4b90707899cd）。

首轮只取检索页按星数排序的前 10 个仓库（REST search 一次，codeload HEAD zip 快照，
396,392,535 字节），不是检索结果全集。本适配器沿用同一查询调用 GitHub REST search
（``sort=stars``、``order=desc``、``per_page=100``）逐页续取尚未下载的仓库默认分支 zip。

* 首轮 ``manifest.json``（files 为列表）只读沿用；续采用 ``resume-manifest.json``，
  两者中路径存在且大小一致的文件都跳过。
* 请求串行，间隔 12–20 秒，不调快首轮 codeload 的 12 秒间隔。
* 403/412/429 或限流文案立即 ``site_guard.trip`` 熔断并停（退出码 2）；
  登录/付费/验证码停且不熔断（退出码 3）。
* 单素材上限 20GB；因余量不足跳过的仓库和最终余量写入 ``scope.note``。
* 结束用 ``register_and_verify`` 登记 ``downloaded`` 或 ``partial`` + ``scope.note`` 并读回。

试跑：同时设置 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与
``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时，只发列表第 1 页 + 最多 2 条仓库 zip，
产出写入该目录，不写正式目录、不登记 CodeHub。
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

MATERIAL_ID = 'sd-4b90707899cd'
SOURCE_URL = ('https://github.com/search?type=repositories&q=%22%E6%A8%A1%E6%8B%9F%E7%BB%8F%E8%90%A5%22'
              '%20OR%20%22%E7%BB%8F%E8%90%A5%E6%B8%B8%E6%88%8F%22%20OR%20%22%E6%A8%A1%E6%8B%9F%E6%B8%B8%E6%88%8F%22'
              '%20OR%20%22%E5%85%BB%E6%88%90%E6%B8%B8%E6%88%8F%22%20OR%20%22%E5%86%9C%E5%9C%BA%E6%B8%B8%E6%88%8F%22'
              '%20in%3Aname%2Cdescription')
PACKAGE_DIR = Path('F:/data/m2610skilldep/游戏/电子模拟经营游戏/'
                   'GitHub 中文游戏仓库（本类型关键词）_sd-4b90707899cd')
ROOT = PACKAGE_DIR / 'originals' / MATERIAL_ID
SEARCH_API = 'https://api.github.com/search/repositories'
CODELOAD = 'https://codeload.github.com/{full_name}/zip/HEAD'
LEGACY_MANIFEST = 'manifest.json'
RESUME_MANIFEST = 'resume-manifest.json'
PER_PAGE = 100
MAX_SEARCH_PAGES = 10
MAX_SEARCH_RESULTS = 1000
GAP = (12.0, 20.0)
RETRY_WAIT = (60.0, 180.0)
TRIAL_RETRY_WAIT = (1.0, 2.0)
MAX_RETRIES = 2
MAX_CONSECUTIVE_ERRORS = 3
TRIAL_DETAILS = 2
TRIAL_DETAIL_MAX_BYTES = 64 * 1024 * 1024
GB = 1024 ** 3
MAX_BYTES = 20 * GB
CHUNK = 1 << 18
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')
LOGIN_TEXTS = ('登录', 'sign in', 'log in', 'access denied', 'forbidden')
THROTTLE_TEXTS_EXTRA = ('rate limit', 'too many requests', 'api rate limit exceeded')
LOGIN_STATUSES = (401, 407)
THROTTLE_STATUSES = (403, 412, 429)
TRANSIENT_STATUSES = (500, 502, 503, 504)
GONE_STATUSES = (404, 410, 451)
ZIP_MAGIC = (b'PK\x03\x04', b'PK\x05\x06')
log = logging.getLogger('sd_4b90707899cd')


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
        if n >= size:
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
        raise ValueError('素材 URL 缺少搜索查询 q')
    return values[0]


class Crawler:
    def __init__(self, registry, root: Path = ROOT, *, max_bytes: int = MAX_BYTES,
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
        self.mpath = self.root / RESUME_MANIFEST
        self.manifest: dict[str, Any] = _rj(self.mpath, {}) or {}
        if not isinstance(self.manifest.get('files'), dict):
            self.manifest['files'] = {}
        if not isinstance(self.manifest.get('search'), dict):
            self.manifest['search'] = {}
        self.manifest.setdefault('material_id', MATERIAL_ID)
        self.manifest.setdefault('source_url', SOURCE_URL)
        self.prior = self._load_prior()
        self.prior_bytes = sum(int(e.get('size_bytes') or 0) for e in self.prior.values())
        if self.prior:
            self.manifest['prior_files'] = {
                repo: {'path': entry['path'], 'size_bytes': entry['size_bytes']}
                for repo, entry in sorted(self.prior.items())}
        self.stats: dict[str, Any] = {
            'over_cap': [], 'failures': [], 'search_incomplete': False,
            'search_capped': False, 'pages_exhausted': False,
        }
        if self.reg is not None:
            assert_open(self.reg, SOURCE_URL)
        self.reporter = None
        if self.reg is not None:
            self.reporter = ProgressReporter(
                self.reg, MATERIAL_ID, self.root, source_url=SOURCE_URL,
                baseline_bytes=self.prior_bytes, announce=True, scope=self._progress_scope())

    def _progress_scope(self):
        def scope() -> dict[str, Any]:
            return {'items': len(self.acquired_repos())}
        return scope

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

    def _load_prior(self) -> dict[str, dict[str, Any]]:
        legacy = _rj(self.root / LEGACY_MANIFEST, None)
        if not isinstance(legacy, dict):
            return {}
        files = legacy.get('files')
        entries = list(files.values()) if isinstance(files, dict) else files if isinstance(files, list) else []
        out: dict[str, dict[str, Any]] = {}
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            repo = _repo_name(entry.get('url') or entry.get('source_url'))
            if not repo or not entry.get('path'):
                continue
            path = self._entry_path(entry)
            if not path.is_file() or path.stat().st_size != int(entry.get('size_bytes') or 0):
                continue
            rel = path.relative_to(self.root).as_posix() if path.is_relative_to(self.root) else path.as_posix()
            out[repo] = {'path': rel, 'size_bytes': int(entry.get('size_bytes') or 0),
                         'sha256': entry.get('sha256'), 'source_url': entry.get('url') or entry.get('source_url')}
        return out

    def have(self, repo: str) -> dict[str, Any] | None:
        for source in (self.manifest['files'], self.prior):
            entry = source.get(repo)
            if self._entry_ok(entry):
                return entry
        return None

    def acquired_repos(self) -> set[str]:
        out = {repo for repo, entry in self.prior.items() if self._entry_ok(entry)}
        out |= {repo for repo, entry in self.manifest['files'].items() if self._entry_ok(entry)}
        return out

    def new_files(self) -> dict[str, dict[str, Any]]:
        return {repo: entry for repo, entry in self.manifest['files'].items() if self._entry_ok(entry)}

    def new_bytes(self) -> int:
        return sum(int(e.get('size_bytes') or 0) for e in self.new_files().values())

    def total_payload(self) -> int:
        return self.prior_bytes + self.new_bytes()

    def _save_manifest(self) -> None:
        self.manifest.update(
            file_count=len(self.manifest['files']), search_pages=len(self.manifest['search']),
            payload_bytes=self.total_payload(), prior_bytes=self.prior_bytes, new_bytes=self.new_bytes(),
            total_count=self.total_count, pages=self.pages, updated_at=now())
        _wj(self.mpath, self.manifest)

    def _pace(self) -> None:
        wait = self.last + random.uniform(*GAP) - time.time()
        if wait > 0:
            time.sleep(wait)

    def retry_wait(self) -> float:
        return random.uniform(*(TRIAL_RETRY_WAIT if self.trial else RETRY_WAIT))

    def _request(self, url: str, *, params: dict[str, Any] | None = None,
                 stream: bool = False, timeout: float = 90) -> requests.Response:
        if self.max_requests is not None and self.requests >= self.max_requests:
            raise Stop(f'达到请求数上限 {self.max_requests}', 0)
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
        return f'正文含「{hit}」' if hit else None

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
        self.manifest['search'][f'page-{page:05d}'] = {
            'path': rel, 'source_url': url, 'size_bytes': len(body),
            'sha256': hashlib.sha256(body).hexdigest(), 'fetched_at': now()}
        self._save_manifest()

    def search_page(self, page: int) -> dict[str, Any]:
        url = SEARCH_API
        params = {'q': self.query, 'sort': 'stars', 'order': 'desc',
                  'per_page': PER_PAGE, 'page': page}
        last_reason = '未完成'
        for attempt in range(MAX_RETRIES + 1):
            try:
                resp = self._request(url, params=params, timeout=60)
            except Transient as exc:
                last_reason = str(exc)[:300]
                if attempt >= MAX_RETRIES:
                    raise Stop(f'搜索 API 重试后仍失败：{last_reason}', 5) from exc
                wait = self.retry_wait()
                log.info('重试搜索第 %d 页 %d/%d %.0fs 后：%s', page, attempt + 1, MAX_RETRIES, wait, exc)
                time.sleep(wait)
                continue
            try:
                status = resp.status_code
                body = resp.content
                ctype = (resp.headers.get('Content-Type') or '').lower()
                if status in LOGIN_STATUSES:
                    raise Stop(f'{url} 需要登录（HTTP {status}），停止且不绕过', 3)
                if status in THROTTLE_STATUSES:
                    self._trip(url, f'HTTP {status}')
                if status in TRANSIENT_STATUSES:
                    raise Transient(f'HTTP {status}')
                if status != 200:
                    raise Stop(f'搜索 API 返回 HTTP {status}：{body[:200]!r}', 1)
                if not body.strip():
                    self._trip(url, '返回无提示空白页')
                if 'html' in ctype:
                    low = body[:65536].decode('utf-8', errors='ignore').lower()
                    if hit := next((t for t in CAPTCHA_TEXTS if t.lower() in low), None):
                        raise Stop(f'{url} 返回验证码页（{hit}），停止且不绕过', 3)
                    if hit := self._login_text(body):
                        raise Stop(f'{url} 返回登录/拒绝页（{hit}），停止且不绕过', 3)
                    self._trip(url, '搜索 API 返回 HTML')
                try:
                    obj = json.loads(body.decode('utf-8'))
                except ValueError as exc:
                    reason = self._throttle_text(body) or throttle_reason(200, body, expect_body=True)
                    if reason:
                        self._trip(url, reason)
                    raise Stop(f'搜索 API 返回非 JSON：{body[:120]!r}', 1) from exc
                if not isinstance(obj, dict) or not isinstance(obj.get('items'), list) \
                        or not isinstance(obj.get('total_count'), int):
                    raise Stop(f'搜索 API 返回结构不符：{str(obj)[:200]}', 1)
                self._store_search(page, body, url)
                self.pages = max(self.pages, page)
                return obj
            except Transient as exc:
                last_reason = str(exc)[:300]
            finally:
                resp.close()
            if attempt >= MAX_RETRIES:
                raise Stop(f'搜索 API 重试后仍失败：{last_reason}', 5)
            wait = self.retry_wait()
            log.info('重试搜索第 %d 页 %d/%d %.0fs 后：%s', page, attempt + 1, MAX_RETRIES, wait, last_reason)
            time.sleep(wait)
        raise Stop(f'搜索 API 失败：{last_reason}', 5)

    def download_repo(self, item: dict[str, Any]) -> dict[str, Any]:
        repo = str(item.get('full_name') or '')
        if not repo:
            return {'status': 'failed', 'reason': '缺少 full_name'}
        declared = int(item.get('size') or 0) * 1024
        if declared and self.total_payload() + declared > self.max_bytes:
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
                wait = self.retry_wait()
                log.info('重试 %s %d/%d %.0fs 后：%s', repo, attempt + 1, MAX_RETRIES, wait, last_reason)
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
                    self._trip(url, '返回无提示空白页')
                if head[:4] not in ZIP_MAGIC:
                    low = head.decode('utf-8', errors='ignore').lower()
                    if hit := next((t for t in CAPTCHA_TEXTS if t.lower() in low), None):
                        raise Stop(f'{url} 返回验证码页（{hit}），停止且不绕过', 3)
                    if hit := self._login_text(head):
                        raise Stop(f'{url} 返回登录/拒绝页（{hit}），停止且不绕过', 3)
                    reason = self._throttle_text(head) or throttle_reason(200, head, expect_body=True)
                    if reason:
                        self._trip(url, reason)
                    last_reason = '返回非 ZIP（疑似错误页）'
                    break
                if not zipfile.is_zipfile(part):
                    last_reason = 'ZIP 校验失败'
                    break
                os.replace(part, dest)
                entry = {'path': rel, 'source_url': url, 'size_bytes': size, 'sha256': digest.hexdigest(),
                         'content_type': ctype, 'fetched_at': now(),
                         'api_size_bytes': declared or None, 'stars': item.get('stargazers_count'),
                         'fork': bool(item.get('fork'))}
                self.manifest['files'][repo] = entry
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
                wait = self.retry_wait()
                log.info('重试 %s %d/%d %.0fs 后：%s', repo, attempt + 1, MAX_RETRIES, wait, last_reason)
                time.sleep(wait)
        self.stats['failures'].append({'repo': repo, 'reason': last_reason})
        self.consecutive_errors += 1
        log.warning('跳过 %s：%s', repo, last_reason)
        return {'status': 'failed', 'reason': last_reason}

    def _run_trial(self) -> None:
        obj = self.search_page(1)
        self.total_count = int(obj.get('total_count') or 0)
        items = [item for item in (obj.get('items') or []) if isinstance(item, dict)]
        for item in items:
            repo = str(item.get('full_name') or '')
            if repo:
                self.seen.add(repo)
        picked: list[dict[str, Any]] = []
        for item in items:
            repo = str(item.get('full_name') or '')
            if not repo:
                continue
            declared = int(item.get('size') or 0) * 1024
            if declared > TRIAL_DETAIL_MAX_BYTES:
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
        for item in picked:
            if self.max_requests is not None and self.requests >= self.max_requests:
                self.stopped = f'达到试跑请求上限 {self.max_requests}'
                break
            result = self.download_repo(item)
            if result['status'] == 'ok':
                self.consecutive_errors = 0
            elif result['status'] == 'over_cap':
                self.stats['over_cap'].append({'repo': item.get('full_name'), 'declared': result.get('declared')})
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
                    self.stats['over_cap'].append({
                        'repo': repo, 'declared': result.get('declared') or 0,
                        'aborted': bool(result.get('aborted'))})
                    if result.get('aborted'):
                        raise Stop('下载中超过单素材 20GB 上限，停止', 4)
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
                log.exception('保存 manifest 失败：%s', exc)
            if self.reporter is not None:
                self.reporter.close()
        return self.summary()

    def _complete(self) -> bool:
        if self.trial or not self.total_count or self.total_count <= 0:
            return False
        if self.stats['search_capped'] or self.stats['search_incomplete']:
            return False
        if self.stats['over_cap'] or self.stats['failures']:
            return False
        return len(self.acquired_repos()) >= self.total_count

    def note(self) -> str:
        acquired = len(self.acquired_repos())
        new_files = len(self.new_files())
        new_bytes = self.new_bytes()
        total_payload = self.total_payload()
        remaining = max(0, self.max_bytes - total_payload)
        text = (f'首轮：GitHub 检索页按星数前 10 个仓库（REST search 一次，codeload 快照，'
                f'{self.prior_bytes} 字节），非检索结果全集。本适配器续取同一查询的 REST search 结果'
                f'（sort=stars，order=desc，per_page=100）：检索结果 {self.total_count or "未知"} 个仓库；'
                f'已取得 {acquired} 个（首轮 {len(self.prior)} 个 {self.prior_bytes} 字节，'
                f'本轮新增 {new_files} 个 {new_bytes} 字节，合计 {total_payload} 字节）；'
                f'单素材上限 20GB（{self.max_bytes} 字节），余量 {remaining} 字节。')
        if self.stats['over_cap']:
            declared = sum(int(x.get('declared') or 0) for x in self.stats['over_cap'])
            examples = '、'.join(str(x.get('repo')) for x in self.stats['over_cap'][:5])
            text += (f'因超出余量未取 {len(self.stats["over_cap"])} 个仓库'
                     f'（涉及体积合计约 {declared} 字节）：{examples}。')
        if self.stats['failures']:
            examples = '；'.join(f'{x.get("repo")}（{x.get("reason")}）' for x in self.stats['failures'][:5])
            text += f'失败/跳过 {len(self.stats["failures"])} 个：{examples}。'
        if self.stats['search_capped']:
            text += 'GitHub 搜索 API 最多返回前 1000 条，超出部分未枚举。'
        if self.stats['search_incomplete']:
            text += 'GitHub 搜索结果为不完整结果（incomplete_results）。'
        if self.stats['pages_exhausted']:
            text += '搜索分页提前结束，未能枚举全部检索结果。'
        if self.stopped:
            text += f'停止原因：{self.stopped}。'
        if self.total_count and acquired < self.total_count:
            text += f'检索结果中仍有 {self.total_count - acquired} 个仓库未取得。'
        return text[:2000]

    def summary(self) -> dict[str, Any]:
        acquired = len(self.acquired_repos())
        return {
            'material_id': MATERIAL_ID, 'trial': self.trial, 'requests': self.requests,
            'pages': self.pages, 'total_count': self.total_count, 'seen': len(self.seen),
            'acquired': acquired, 'prior_files': len(self.prior), 'prior_bytes': self.prior_bytes,
            'new_files': len(self.new_files()), 'new_bytes': self.new_bytes(),
            'payload_bytes': self.total_payload(),
            'remaining_bytes': max(0, self.max_bytes - self.total_payload()),
            'over_cap': self.stats['over_cap'][:20], 'failed': self.stats['failures'][:20],
            'search_incomplete': self.stats['search_incomplete'],
            'search_capped': self.stats['search_capped'],
            'pages_exhausted': self.stats['pages_exhausted'],
            'files_written': len(self.manifest['search']) + len(self.new_files()),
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
            'scope': {'items': len(self.acquired_repos()), 'note': self.note()},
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
        prog='python -m backend.core.skilldep_materials.sites.sd_4b90707899cd',
        description='GitHub 中文游戏仓库检索结果续采（可续、熔断、20GB 上限）')
    parser.add_argument('--material', default=MATERIAL_ID, help='素材 ID（固定）')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='单素材字节上限，默认 20GB')
    parser.add_argument('--max-requests', type=int, help='最多 HTTP 请求数（手工试跑用）')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

    trial_n, trial_dir = _trial_limits()
    if trial_n is not None and trial_dir is not None:
        crawler = Crawler(None, trial_dir, max_bytes=args.max_bytes, trial=True, max_requests=trial_n)
        out = crawler.run()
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
        assert_open(reg, SOURCE_URL)
    except SiteBlocked as exc:
        print(json.dumps({'material_id': MATERIAL_ID, 'status': 'blocked', 'error': str(exc), 'exit': 2},
                         ensure_ascii=False, indent=1), flush=True)
        return 2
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
            out['status'] = ('downloaded' if crawler._complete() else 'partial')
            out['register'] = {k: v for k, v in result.items() if k != 'remote_record'}
            out['read_back'] = {'status': remote.get('status'), 'size_bytes': remote.get('size_bytes'),
                                'scope_items': (remote.get('scope') or {}).get('items'),
                                'scope_note': (remote.get('scope') or {}).get('note')}
            if not result.get('registered'):
                out['exit'] = 1
        except Exception as exc:  # noqa: BLE001
            out['register'] = {'registered': False, 'register_error': f'{type(exc).__name__}: {exc}'[:500]}
            out['exit'] = 1
    print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
    return int(out.get('exit') or 0)


if __name__ == '__main__':
    raise SystemExit(main())
