"""续采上交所债券项目信息平台（sd-d1535ecae919）。

门户 ``https://bond.sse.com.cn/bridge/home/`` 只是入口；实际数据来自两个公开接口：

* ``commonSoaQuery.do?sqlId=ZQ_XMLB`` 按 ``pageHelp.pageNo`` 分页列出全部项目
  （实测 total 28440），每行带 ``BOND_NUM``（项目详情键）与审核状态、日期等元数据。
* ``commonSoaQuery.do?sqlId=ZQ_GGJG&audit_id=<BOND_NUM>`` 返回该项目的披露文件清单，
  其中 ``FILE_TYPE`` 11/12 为募集说明书及其摘要，``MAIN_TYPE`` 与 ``FILE_TYPE``
  都为空的记录为审核反馈意见及回复。文件正文在 ``https://static.sse.com.cn/bond`` +
  ``FILE_PATH``。

首轮只取了入口页和同页 2 个通知附件（总计 161,978 字节），没有进入项目列表。因此
listing_crawl 的单附件模板不适用（每个项目要再调一次文件清单接口、且文件数不定），
这里写成 sites 适配器：

* 输出沿用首轮目录 ``originals/sd-d1535ecae919``；``manifest.json`` 原样保留首轮条目，
  重新运行时按 URL + 本地文件存在性跳过已下文件。
* 只续 scope 未取部分：募集说明书/摘要（FILE_TYPE 11、12）与反馈意见及回复
  （MAIN_TYPE、FILE_TYPE 均为空）。
* 请求严格串行，沿用首轮的 10–20 秒随机间隔（不调快）。403/412/429 或限流文案调用
  ``site_guard.trip`` 熔断并停止；401/402/407、验证码或登录页视为需要登录/付费，
  以非零退出且不绕过。
* 单素材上限 20GB（含首轮快照）。到上限时保留已完成文件，停止并在
  ``scope.note`` 写明按 204800MB 预估的剩余量。
* 结束用 ``register_and_verify`` 登记 ``downloaded`` 或 ``partial`` + ``scope.note``
  并读回。

试跑：同时设置 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与
``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时，只发不超过该数量的请求（列表第 1 页 +
若干项目详情），把列表页与项目文件清单 JSON 写入试跑目录，不写正式目录、不登记
CodeHub；试跑不下载正文文件，也不做 10–20 秒等待。

CLI: ``uv run python -m backend.core.skilldep_materials.sites.sd_d1535ecae919``
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from itertools import chain
from pathlib import Path
from typing import Any

import requests

from ..acquire import register_and_verify
from ..download import filename_for
from ..progress import report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MID = 'sd-d1535ecae919'
SOURCE = 'https://bond.sse.com.cn/bridge2/information/'
API = 'https://query.sse.com.cn/commonSoaQuery.do'
STATIC = 'https://static.sse.com.cn/bond'
ROOT = Path('F:/data/m2610skilldep/金融/投资银行/上交所债券项目信息平台_sd-d1535ecae919/originals/sd-d1535ecae919')
GB = 1024 ** 3
MB = 1024 ** 2
CAP = 20 * GB
EST_TOTAL_MB = 204800.0
PAGE_SIZE = 100
GAP = (10.0, 20.0)
RETRY_WAITS = (60.0, 180.0)
MAX_RETRIES = 2
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')
LOGIN_TEXTS = ('请先登录', '登录后继续', '登录后查看', '请登录', 'sign in', 'log in', 'you must be signed in')
EXTRA_THROTTLE_TEXTS = ('rate limit', 'too many requests', '访问频率', '请求频率', '频繁访问', '访问过于频繁', '请求过于频繁')
LOGIN_STATUSES = (401, 402, 407)
TRANSIENT_STATUSES = (500, 502, 503, 504)
TRANSIENT_ERRORS = (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError)
SCOPE_FILE_TYPES = {'11': '募集说明书', '12': '募集说明书摘要'}
CHUNK = 256 * 1024
MANIFEST_SAVE_SECONDS = 120.0
REPORT_SECONDS = 600.0
REPORT_BYTES = GB


class CrawlStop(RuntimeError):
    """Non-zero exit: 1 unexpected, 2 throttled/blocked, 3 login/captcha/payment."""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class TrialLimitReached(RuntimeError):
    """The acceptance-run request budget is exhausted; not an error."""


class CapReached(RuntimeError):
    """The 20GB per-material cap is reached; the run is a valid partial."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def dump(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


def load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def page_rows(data: dict) -> list[dict]:
    rows = data.get('result')
    if not isinstance(rows, list):
        rows = (data.get('pageHelp') or {}).get('data') or []
    return [row for row in rows if isinstance(row, dict)]


def file_url(file_path: str) -> str:
    path = (file_path or '').strip()
    if path.startswith(('http://', 'https://')):
        return path
    if path.startswith('//'):
        return 'https:' + path
    return STATIC + (path if path.startswith('/') else '/' + path)


def throttle_hit(status: int, body: bytes | None, *, expect_body: bool = True) -> str | None:
    """``site_guard.throttle_reason`` plus English/Chinese rate-limit wording."""
    if reason := throttle_reason(status, body, expect_body=expect_body):
        return reason
    head = (body or b'')[:65536].decode('utf-8', errors='ignore').lower()
    if hit := next((text for text in EXTRA_THROTTLE_TEXTS if text in head), None):
        return f'正文含“{hit}”'
    return None


def scope_documents(rows: list[dict]) -> list[dict]:
    """Prospectus/summary and audit feedback/reply records only."""
    docs: dict[str, dict] = {}
    for row in rows:
        main_type = str(row.get('MAIN_TYPE') or '').strip()
        file_type = str(row.get('FILE_TYPE') or '').strip()
        if file_type in SCOPE_FILE_TYPES:
            category = SCOPE_FILE_TYPES[file_type]
        elif main_type == '' and file_type == '':
            category = '反馈意见及回复'
        else:
            continue
        path = str(row.get('FILE_PATH') or '').strip()
        if not path:
            continue
        url = file_url(path)
        docs[url] = {'url': url, 'path': path, 'category': category,
                     'title': str(row.get('FILE_TITLE') or '').strip(),
                     'version': str(row.get('FILE_VERSION') or '').strip(),
                     'file_time': str(row.get('FILE_TIME') or '').strip()}
    return list(docs.values())


class Crawler:
    def __init__(self, root: Path, *, trial: bool = False, request_limit: int | None = None,
                 max_bytes: int = CAP):
        self.root = Path(root)
        self.trial = trial
        self.request_limit = request_limit
        self.max_bytes = min(int(max_bytes), CAP)
        self.manifest_path = self.root / 'manifest.json'
        if not trial and self.manifest_path.is_file():
            self.manifest = load_json(self.manifest_path, {'material_id': MID, 'files': {}})
        else:
            self.manifest = {'material_id': MID, 'files': {}}
        self.manifest.setdefault('files', {})
        self.used = sum(int(entry.get('size_bytes') or 0) for entry in self.manifest['files'].values())
        self.registry = None
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                          '(KHTML, like Gecko) Chrome/129.0 Safari/537.36',
            'Accept': 'application/json, text/javascript, */*; q=0.01',
            'Accept-Language': 'zh-CN,zh;q=0.9',
            'Referer': SOURCE,
        })
        self.n = 0
        self.last_request = 0.0
        self.last_manifest_save = time.monotonic()
        self.last_report = time.monotonic()
        self.last_report_bytes = self.used
        self.total: int | None = None
        self.page_count = 1
        self.projects_processed = 0
        self.projects_done = 0
        self.scope_files = 0
        self.docs_done = 0
        self.trial_stopped = False
        self.list_cache_hit = False

    # ----- HTTP ---------------------------------------------------------
    def _wait_for_slot(self, retry: bool = False) -> None:
        if self.trial:
            return
        if retry:
            wait = random.uniform(*RETRY_WAITS)
        elif self.n:
            wait = random.uniform(*GAP)
        else:
            return
        time.sleep(max(0.0, self.last_request + wait - time.monotonic()))

    def _budget(self) -> None:
        if self.request_limit is not None and self.n >= self.request_limit:
            raise TrialLimitReached(f'达到试跑请求数上限 {self.request_limit}')

    def request(self, params: dict[str, Any], label: str) -> dict[str, Any]:
        last_error = ''
        for attempt in range(MAX_RETRIES + 1):
            self._budget()
            self._wait_for_slot(retry=attempt > 0)
            self.n += 1
            try:
                response = self.session.get(API, params=params, timeout=60)
            except TRANSIENT_ERRORS as exc:
                self.last_request = time.monotonic()
                last_error = f'{type(exc).__name__}: {exc}'
                if attempt < MAX_RETRIES:
                    continue
                raise CrawlStop(f'网络请求失败（{label}）：{last_error}') from exc
            self.last_request = time.monotonic()
            if response.status_code in LOGIN_STATUSES:
                raise CrawlStop(f'接口要求登录/付费（HTTP {response.status_code}），停止且不绕过：{label}', 3)
            if reason := throttle_hit(response.status_code, response.content):
                if self.registry:
                    trip(self.registry, API, reason)
                raise CrawlStop(f'限流熔断 {reason}：{label}', 2)
            if response.status_code in TRANSIENT_STATUSES:
                last_error = f'HTTP {response.status_code}'
                response.close()
                if attempt < MAX_RETRIES:
                    continue
                raise CrawlStop(f'接口持续返回 {response.status_code}：{label}')
            if response.status_code != 200:
                raise CrawlStop(f'接口返回 HTTP {response.status_code}：{label}')
            text = response.text.strip()
            lowered = text[:65536].lower()
            if any(token.lower() in lowered for token in CAPTCHA_TEXTS):
                raise CrawlStop(f'接口要求验证码/人机验证，停止且不绕过：{label}', 3)
            if any(token.lower() in lowered for token in LOGIN_TEXTS):
                raise CrawlStop(f'接口返回登录页，停止且不绕过：{label}', 3)
            data = self._parse_json(text, label)
            if data.get('success') is False:
                raise CrawlStop(f'接口返回失败：{label}')
            if 'result' not in data and 'pageHelp' not in data:
                raise CrawlStop(f'接口未返回项目数据：{label}')
            return data
        raise CrawlStop(f'接口请求失败：{label}；{last_error}')

    @staticmethod
    def _parse_json(text: str, label: str) -> dict[str, Any]:
        body = text
        if not body.startswith(('{', '[')):
            match = re.fullmatch(r'\s*[\w$.]+\s*\((.*)\)\s*;?\s*', body, re.S)
            if not match:
                raise CrawlStop(f'{label} 不是有效 JSON/JSONP：{body[:160]}')
            body = match.group(1)
        try:
            data = json.loads(body)
        except json.JSONDecodeError as exc:
            raise CrawlStop(f'{label} 返回的 JSON 无效：{body[:160]}') from exc
        if not isinstance(data, dict):
            raise CrawlStop(f'{label} 返回的 JSON 不是对象')
        return data

    # ----- manifest / metadata -----------------------------------------
    def save_manifest(self, force: bool = False) -> None:
        if self.trial:
            return
        if not force and time.monotonic() - self.last_manifest_save < MANIFEST_SAVE_SECONDS:
            return
        self.manifest.update(file_count=len(self.manifest['files']),
                             payload_bytes=sum(int(e.get('size_bytes') or 0)
                                               for e in self.manifest['files'].values()),
                             updated_at=now())
        dump(self.manifest_path, self.manifest)
        self.last_manifest_save = time.monotonic()

    def report(self) -> None:
        if self.trial or not self.registry:
            return
        if (time.monotonic() - self.last_report < REPORT_SECONDS
                and self.used - self.last_report_bytes < REPORT_BYTES):
            return
        try:
            report_downloading(self.registry, MID, self.root, self.used, source_url=SOURCE)
        except Exception:  # noqa: BLE001 - progress reports never stop the crawl
            pass
        self.last_report, self.last_report_bytes = time.monotonic(), self.used

    def list_page_path(self, page: int) -> Path:
        return self.root / 'files' / 'list' / f'page-{page:05d}.json'

    def docs_path(self, bond_num: str) -> Path:
        safe = re.sub(r'[^A-Za-z0-9_.-]', '_', bond_num)[:80] or 'project'
        return self.root / 'files' / 'projects' / safe / 'documents.json'

    def project_done(self, bond_num: str) -> bool:
        path = self.docs_path(bond_num)
        data = load_json(path, None)
        if not isinstance(data, dict):
            return False
        for doc in scope_documents(page_rows(data)):
            entry = self.manifest['files'].get(doc['url'])
            if not entry or not (self.root / str(entry.get('path') or '')).is_file():
                return False
        return True

    # ----- listing ------------------------------------------------------
    def fetch_list(self) -> list[dict]:
        data = self.request({'isPagination': 'true', 'sqlId': 'ZQ_XMLB',
                             'pageHelp.pageSize': str(PAGE_SIZE), 'pageHelp.pageNo': '1',
                             'pageHelp.beginPage': '1', 'pageHelp.endPage': '1',
                             'pageHelp.cacheSize': '1'}, '项目列表第 1 页')
        rows = page_rows(data)
        page_help = data.get('pageHelp') or {}
        try:
            self.total = int(page_help.get('total'))
        except (TypeError, ValueError):
            self.total = None
        try:
            self.page_count = max(1, int(page_help.get('pageCount') or 1))
        except (TypeError, ValueError):
            self.page_count = 1
        if not rows:
            raise CrawlStop('项目列表第 1 页为空，疑似限流或改版')
        if self.trial:
            self.page_count = 1
            dump(self.list_page_path(1), data)
            return rows

        signature = sha256_bytes(json.dumps(
            {'total': self.total, 'page_size': PAGE_SIZE,
             'rows': [str(row.get('BOND_NUM') or '') for row in rows]},
            ensure_ascii=False, sort_keys=True).encode('utf-8'))
        meta_path = self.root / 'list_meta.json'
        meta = load_json(meta_path, {})
        cache_ok = (meta.get('signature') == signature
                    and all(self.list_page_path(page).is_file()
                            for page in range(1, self.page_count + 1)))
        if cache_ok:
            cached_rows: list[dict] = []
            valid = True
            for page in range(1, self.page_count + 1):
                cached = load_json(self.list_page_path(page), {})
                page_cached = page_rows(cached)
                if not page_cached:
                    valid = False
                    break
                cached_rows.extend(page_cached)
            if valid and cached_rows:
                self.list_cache_hit = True
                return cached_rows

        dump(self.list_page_path(1), data)
        all_rows = list(rows)
        for page in range(2, self.page_count + 1):
            page_data = self.request({'isPagination': 'true', 'sqlId': 'ZQ_XMLB',
                                      'pageHelp.pageSize': str(PAGE_SIZE),
                                      'pageHelp.pageNo': str(page),
                                      'pageHelp.beginPage': str(page),
                                      'pageHelp.endPage': str(page),
                                      'pageHelp.cacheSize': '1'},
                                     f'项目列表第 {page}/{self.page_count} 页')
            page_rows_here = page_rows(page_data)
            if not page_rows_here:
                raise CrawlStop(f'项目列表第 {page} 页为空，分页可能提前结束')
            dump(self.list_page_path(page), page_data)
            all_rows.extend(page_rows_here)
        dump(meta_path, {'signature': signature, 'total': self.total,
                         'page_count': self.page_count, 'page_size': PAGE_SIZE,
                         'updated_at': now()})
        return all_rows

    # ----- files --------------------------------------------------------
    def _download(self, doc: dict, target: Path, remaining: int) -> tuple[int, str, str]:
        url = doc['url']
        last_error = ''
        for attempt in range(MAX_RETRIES + 1):
            self._budget()
            self._wait_for_slot(retry=attempt > 0)
            self.n += 1
            part = target.with_name(target.name + '.part')
            try:
                response = self.session.get(url, stream=True, timeout=90)
            except TRANSIENT_ERRORS as exc:
                self.last_request = time.monotonic()
                last_error = f'{type(exc).__name__}: {exc}'
                if attempt < MAX_RETRIES:
                    continue
                raise CrawlStop(f'文件请求失败：{url}；{last_error}') from exc
            self.last_request = time.monotonic()
            try:
                if response.status_code in LOGIN_STATUSES:
                    raise CrawlStop(f'文件要求登录/付费（HTTP {response.status_code}），停止且不绕过：{url}', 3)
                if reason := throttle_hit(response.status_code, b'', expect_body=False):
                    if self.registry:
                        trip(self.registry, url, reason)
                    raise CrawlStop(f'限流熔断 {reason}：{url}', 2)
                if response.status_code in TRANSIENT_STATUSES:
                    last_error = f'HTTP {response.status_code}'
                    if attempt < MAX_RETRIES:
                        continue
                    raise CrawlStop(f'文件持续返回 HTTP {response.status_code}：{url}')
                if response.status_code != 200:
                    raise CrawlStop(f'文件返回 HTTP {response.status_code}：{url}')
                content_type = response.headers.get('Content-Type', '')
                declared = response.headers.get('Content-Length')
                if declared and declared.isdigit() and int(declared) > remaining:
                    raise CapReached(f'文件声明大小 {declared} 超过剩余额度 {remaining}：{url}')
                chunks = response.iter_content(CHUNK)
                try:
                    first = next(chunks, b'')
                except TRANSIENT_ERRORS as exc:
                    last_error = f'{type(exc).__name__}: {exc}'
                    if attempt < MAX_RETRIES:
                        continue
                    raise CrawlStop(f'文件传输中断：{url}；{last_error}') from exc
                head = first[:65536].decode('utf-8', errors='ignore')
                if reason := throttle_hit(response.status_code, first, expect_body=False):
                    if self.registry:
                        trip(self.registry, url, reason)
                    raise CrawlStop(f'限流熔断 {reason}：{url}', 2)
                if any(token.lower() in head.lower() for token in CAPTCHA_TEXTS):
                    raise CrawlStop(f'文件响应要求验证码/人机验证，停止且不绕过：{url}', 3)
                if any(token.lower() in head.lower() for token in LOGIN_TEXTS):
                    raise CrawlStop(f'文件响应是登录页，停止且不绕过：{url}', 3)
                if ('text/html' in content_type.lower()
                        or head.lstrip().startswith(('<', '<!DOCTYPE', '<!doctype'))):
                    raise CrawlStop(f'文件链接返回 HTML 页面而非目标文件：{url}')
                size = 0
                digest = hashlib.sha256()
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with part.open('wb') as stream:
                        for chunk in chain((first,), chunks):
                            if not chunk:
                                continue
                            size += len(chunk)
                            if size > remaining:
                                raise CapReached(f'文件实际大小超过剩余额度 {remaining}：{url}')
                            digest.update(chunk)
                            stream.write(chunk)
                except TRANSIENT_ERRORS as exc:
                    last_error = f'{type(exc).__name__}: {exc}'
                    if attempt < MAX_RETRIES:
                        continue
                    raise CrawlStop(f'文件传输中断：{url}；{last_error}') from exc
                if size == 0:
                    raise CrawlStop(f'文件内容为空：{url}')
                os.replace(part, target)
                return size, digest.hexdigest(), content_type
            finally:
                part.unlink(missing_ok=True)
                response.close()
        raise CrawlStop(f'文件下载失败：{url}；{last_error}')

    def _store_document(self, bond_num: str, audit_name: str, doc: dict, entry: dict) -> None:
        self.manifest['files'][doc['url']] = {
            'path': entry['path'], 'source_url': doc['url'],
            'size_bytes': entry['size'], 'sha256': entry['sha256'],
            'content_type': entry['content_type'], 'fetched_at': now(),
            'bond_num': bond_num, 'audit_name': audit_name,
            'category': doc['category'], 'title': doc['title'],
            'file_version': doc['version'], 'file_time': doc['file_time'],
        }

    def process_project(self, row: dict) -> None:
        bond_num = str(row.get('BOND_NUM') or '').strip()
        if not bond_num:
            return
        self.projects_processed += 1
        if not self.trial and self.project_done(bond_num):
            self.projects_done += 1
            return

        self._budget()
        detail = self.request({'isPagination': 'false', 'sqlId': 'ZQ_GGJG',
                               'audit_id': bond_num}, f'项目 {bond_num} 文件清单')
        dump(self.docs_path(bond_num), detail)
        docs = scope_documents(page_rows(detail))
        self.scope_files += len(docs)
        if self.trial:
            self.projects_done += 1
            return

        audit_name = str(row.get('AUDIT_NAME') or '')
        for doc in docs:
            entry = self.manifest['files'].get(doc['url'])
            if entry and (self.root / str(entry.get('path') or '')).is_file():
                self.docs_done += 1
                continue
            remaining = self.max_bytes - self.used
            if remaining <= 0:
                raise CapReached(f'达到单素材 20GB 上限（已取 {self.used} 字节）')
            safe_bond = re.sub(r'[^A-Za-z0-9_.-]', '_', bond_num)[:80] or 'project'
            name = filename_for(doc['url'], 'document.pdf')
            target = self.root / 'files' / 'projects' / safe_bond / name
            if target.is_file() and doc['url'] not in self.manifest['files'] and target.stat().st_size > 0:
                size = target.stat().st_size
                if self.used + size > self.max_bytes:
                    raise CapReached(f'已下文件 {size} 字节将使累计量超过单素材上限 {self.max_bytes}：{doc["url"]}')
                self._store_document(bond_num, audit_name, doc,
                                     {'path': target.relative_to(self.root).as_posix(),
                                      'size': size, 'sha256': sha256_file(target),
                                      'content_type': ''})
                self.used += size
                self.docs_done += 1
                self.save_manifest()
                continue
            if target.exists() and doc['url'] not in self.manifest['files']:
                suffix = Path(name).suffix
                target = target.with_name(f'{Path(name).stem}-{hashlib.sha256(doc["url"].encode()).hexdigest()[:8]}{suffix}')
            size, digest, content_type = self._download(doc, target, remaining)
            rel = target.relative_to(self.root).as_posix()
            self._store_document(bond_num, audit_name, doc,
                                 {'path': rel, 'size': size, 'sha256': digest,
                                  'content_type': content_type})
            self.used += size
            self.docs_done += 1
            self.save_manifest()
            self.report()
        self.projects_done += 1
        self.save_manifest()

    # ----- run / register ----------------------------------------------
    def run(self) -> dict[str, Any]:
        state: dict[str, Any] = {'material_id': MID, 'trial': self.trial, 'started_at': now(),
                                 'status': 'running', 'stopped_reason': None, 'error': None}
        exit_code = 0
        cap_reached = False
        if not self.trial:
            from ..codehub import CodeHubSkillDep
            self.registry = CodeHubSkillDep()
            try:
                assert_open(self.registry, SOURCE)
            except SiteBlocked as exc:
                state.update(status='stopped', stopped_reason=str(exc), finished_at=now(),
                             requests=0, exit=2)
                return state
            try:
                report_downloading(self.registry, MID, self.root, self.used, source_url=SOURCE)
            except Exception:  # noqa: BLE001
                pass
            if self.used >= self.max_bytes:
                previous = load_json(self.root / 'state.json', {})
                self.total = previous.get('total')
                self.projects_done = int(previous.get('projects_done') or 0)
                state.update(status='partial', stopped_reason=f'已达单素材上限 {self.max_bytes} 字节',
                             cap_reached=True, requests=0, total=self.total,
                             projects_processed=0, projects_done=self.projects_done,
                             size_bytes=self.used, finished_at=now(), exit=0)
                state['register'] = self.register(state)
                self.save_state(state)
                return state
        try:
            rows = self.fetch_list()
            for row in rows:
                if self.request_limit is not None and self.n >= self.request_limit:
                    self.trial_stopped = True
                    break
                self.process_project(row)
            if self.trial_stopped:
                state['status'] = 'trial'
            else:
                state['status'] = 'done'
        except TrialLimitReached:
            state['status'] = 'trial'
            self.trial_stopped = True
        except CapReached as exc:
            state.update(status='partial', stopped_reason=str(exc))
            cap_reached = True
        except CrawlStop as exc:
            state.update(status='stopped', stopped_reason=str(exc))
            exit_code = exc.code
        except SiteBlocked as exc:
            state.update(status='stopped', stopped_reason=str(exc))
            exit_code = 2
        except Exception as exc:  # noqa: BLE001
            state.update(status='failed', error=f'{type(exc).__name__}: {exc}')
            exit_code = 1
        finally:
            if not self.trial:
                self.save_manifest(force=True)
        state.update(requests=self.n, total=self.total, page_count=self.page_count,
                     list_cache_hit=self.list_cache_hit,
                     projects_processed=self.projects_processed,
                     projects_done=self.projects_done,
                     scope_files=self.scope_files, docs_done=self.docs_done,
                     size_bytes=self.used, cap_reached=cap_reached,
                     finished_at=now(), exit=exit_code)
        if self.trial:
            dump(self.root / 'state.json', state)
            return state
        state['register'] = self.register(state)
        self.save_state(state)
        return state

    def register(self, state: dict[str, Any]) -> dict[str, Any]:
        complete = (state.get('status') == 'done' and self.total is not None
                    and self.projects_done >= self.total and not state.get('cap_reached'))
        docs = [entry for entry in self.manifest['files'].values()
                if entry.get('bond_num') and entry.get('category')]
        remaining_mb = max(0.0, EST_TOTAL_MB - self.used / MB)
        note = (f'上交所债券项目信息平台续采：ZQ_XMLB 列表 {self.total if self.total is not None else "未知"} 个项目；'
                f'本次处理 {self.projects_processed} 个，累计完成 {self.projects_done} 个；'
                f'已取募集说明书/摘要与反馈意见及回复 {len(docs)} 个文件，累计 {self.used} 字节'
                f'（含首轮入口页与 2 个通知附件 161978 字节）。')
        if not complete:
            cap_mb = self.max_bytes / MB
            note += (f' 单素材上限 {cap_mb:.0f}MB，按预估总量 {int(EST_TOTAL_MB)}MB 计，'
                     f'剩余约 {remaining_mb:.0f}MB 未取')
            if state.get('cap_reached'):
                note += f'；本次达到 {cap_mb:.0f}MB 上限停止，余量不再下载'
            elif state.get('stopped_reason'):
                note += f'；本次停止：{state["stopped_reason"]}，重跑可继续'
            elif state.get('error'):
                note += f'；本次错误：{state["error"]}，重跑可继续'
            elif self.projects_done < (self.total or 0):
                note += '；列表/项目尚未全部处理，重跑可继续'
        self.save_manifest(force=True)
        record = {
            'device_id': self.registry.device_id, 'device_name': self.registry.device_name,
            'status': 'downloaded' if complete else 'partial',
            'availability': 'windows_local', 'path': self.root.as_posix(),
            'size_bytes': self.used, 'source_url': SOURCE, 'finished_at': now(),
            'manifest_path': self.manifest_path.as_posix(),
            'manifest_sha256': sha256_file(self.manifest_path),
            'scope': {'items': len(docs), 'note': note[:2000]},
        }
        result = register_and_verify(self.registry, MID, record)
        return {k: v for k, v in result.items() if k != 'remote_record'}

    def save_state(self, state: dict[str, Any]) -> None:
        if not self.trial:
            dump(self.root / 'state.json',
                 {**state, 'register': {k: v for k, v in (state.get('register') or {}).items()
                                        if k != 'remote_record'}})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='上交所债券项目信息平台续采（募集说明书/反馈回复）')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--max-bytes', type=int, default=CAP)
    args = parser.parse_args(argv)

    trial_n = os.environ.get('SKILLDEP_RESUME_TRIAL')
    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    trial = bool(trial_n and trial_dir)
    limit: int | None = None
    if trial:
        try:
            limit = int(trial_n)
        except (TypeError, ValueError):
            print('SKILLDEP_RESUME_TRIAL 必须是正整数', file=sys.stderr)
            return 2
        if limit < 1:
            print('SKILLDEP_RESUME_TRIAL 必须是正整数', file=sys.stderr)
            return 2
    root = Path(trial_dir) if trial else args.root
    root.mkdir(parents=True, exist_ok=True)
    out = Crawler(root, trial=trial, request_limit=limit, max_bytes=args.max_bytes).run()
    print(json.dumps(out, ensure_ascii=False, indent=2), flush=True)
    return int(out.get('exit') or 0)


if __name__ == '__main__':
    raise SystemExit(main())
