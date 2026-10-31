"""GitHub 中文棋牌/卡牌游戏仓库检索续采（sd-ea97de1fee5a）。

首轮只取了一次 GitHub REST search 按星数降序的前 10 个仓库（codeload zip 快照，
约 84MB），不是检索结果全集。本模块按同一查询逐页重放 search API，跳过首轮
已落盘的仓库，只补取剩余结果；请求间隔沿用首轮的 12 秒。单素材上限 20GB，
到顶或遇到单条超大仓库时在 scope.note 写明未取余量。

403/412/429 或限流文案经 ``site_guard.trip`` 熔断后停止；需要登录/付费/验证码
的响应不绕过。GitHub REST search 匿名接口最多返回前 1000 条（per_page=100 时
10 页），超出部分在 scope.note 说明。

试跑：``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与 ``SKILLDEP_RESUME_TRIAL_DIR=<目录>``
同时设置时，只取列表第 1 页和最多 2 条详情，写进该目录，不写正式目录、不登记
CodeHub。

``uv run python -m backend.core.skilldep_materials.sites.sd_ea97de1fee5a``
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import logging
import math
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

import requests
from filelock import FileLock, Timeout

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MID = 'sd-ea97de1fee5a'
NAME = 'GitHub Chinese game repos (action keywords)'
OUT_DIR = Path('F:/data/m2610skilldep/游戏/电子动作游戏/GitHub 中文游戏仓库（本类型关键词）_sd-ea97de1fee5a/originals/sd-ea97de1fee5a')
FIRST_MANIFEST = OUT_DIR / 'manifest.json'
STATE_NAME = 'resume-state.json'
SOURCE_PAGE = ('https://github.com/search?type=repositories&q=%22%E5%8A%A8%E4%BD%9C%E6%B8%B8%E6%88%8F%22%20OR%20'
               '%22%E6%A8%AA%E7%89%88%E5%8A%A8%E4%BD%9C%22%20OR%20%22%E5%B9%B3%E5%8F%B0%E8%B7%B3%E8%B7%83%22%20OR%20'
               '%22%E6%A0%BC%E6%96%97%E6%B8%B8%E6%88%8F%22%20OR%20%22%E6%A8%AA%E7%89%88%E8%BF%87%E5%85%B3%22%20in%3Aname%2Cdescription')
QUERY = '"动作游戏" OR "横版动作" OR "平台跳跃" OR "格斗游戏" OR "横版过关" in:name,description'
API = 'https://api.github.com/search/repositories'
PER_PAGE = 100
MAX_PAGES = 10
GAP = 12.0
GB = 1024 ** 3
MAX_BYTES = 20 * GB
TRIAL_PAGES = 1
TRIAL_DOWNLOADS = 2
TRIAL_MAX_BYTES = 200 * 1024 ** 2
TRIAL_ITEM_BYTES = 100 * 1024 ** 2
RETRY_WAIT = (30.0, 90.0)
ATTEMPTS = 3
NOTE_LIMIT = 2000
THROTTLE_TEXTS = ('访问过于频繁', '请求过于频繁', '操作过于频繁', '限制访问',
                  'rate limit', 'too many requests', 'abuse detection')
LOGIN_TEXTS = ('sign in', 'log in', 'login required', '验证码', 'captcha', '人机验证')
ZIP_MAGIC = (b'PK\x03\x04', b'PK\x05\x06', b'PK\x07\x08')

log = logging.getLogger(MID)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _rj(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default
    except (OSError, json.JSONDecodeError):
        return default


def _wj(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


def _full_name_from_url(url: str | None) -> str | None:
    m = re.search(r'codeload\.github\.com/([^/]+)/([^/]+)/zip/', url or '')
    return f'{unquote(m.group(1))}/{unquote(m.group(2))}' if m else None


def _full_name_from_file(name: str) -> str | None:
    stem = name[:-4] if name.lower().endswith('.zip') else name
    owner, sep, repo = stem.partition('__')
    return f'{owner}/{repo}' if sep and owner and repo else None


def _zip_name(full_name: str) -> str:
    return full_name.replace('/', '__') + '.zip'


def _zip_url(full_name: str) -> str:
    return f'https://codeload.github.com/{quote(full_name, safe="/")}/zip/HEAD'


class Stop(RuntimeError):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class Budget(RuntimeError):
    pass


class Transient(RuntimeError):
    pass


def _first_round_files() -> dict[str, dict[str, Any]]:
    doc = _rj(FIRST_MANIFEST, None)
    entries = doc.get('files') if isinstance(doc, dict) else None
    if isinstance(entries, dict):
        entries = list(entries.values())
    out: dict[str, dict[str, Any]] = {}
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        full = _full_name_from_url(entry.get('url') or entry.get('source_url'))
        if not full:
            continue
        out[full] = {'path': entry.get('path') or f'files/{_zip_name(full)}',
                     'source_url': entry.get('url') or entry.get('source_url'),
                     'size_bytes': int(entry.get('size_bytes') or 0),
                     'sha256': entry.get('sha256'), 'fetched_at': entry.get('fetched_at'),
                     'first_round': True}
    return out


class GithubSearchResume:
    def __init__(self, root: Path, *, read_root: Path | None = None, registry=None,
                 max_bytes: int = MAX_BYTES, max_requests: int | None = None,
                 max_pages: int | None = None, trial: bool = False):
        self.root = Path(root)
        self.read_root = Path(read_root or root)
        self.files_dir = self.root / 'files'
        self.files_dir.mkdir(parents=True, exist_ok=True)
        self.registry = registry
        self.max_bytes = int(max_bytes)
        self.max_requests = max_requests
        self.max_pages = max_pages or MAX_PAGES
        self.trial = trial
        self.state_path = self.root / STATE_NAME
        self.state = _rj(self.state_path, None) or {
            'schema': 'codeyun.skilldep.github-search/1', 'material_id': MID, 'name': NAME,
            'source_page': SOURCE_PAGE, 'api': API, 'query': QUERY,
            'per_page': PER_PAGE, 'max_pages': MAX_PAGES, 'files': {}, 'pages': {},
            'oversize': [], 'not_found': [], 'failed': []}
        for key, default in (('files', {}), ('pages', {}), ('oversize', []), ('not_found', []), ('failed', [])):
            self.state.setdefault(key, default)
        self.files: dict[str, dict[str, Any]] = {}
        first = _first_round_files()
        self.first_round_count = len(first)
        self.first_round_bytes = sum(int(e.get('size_bytes') or 0) for e in first.values())
        for full, entry in first.items():
            self.files[full] = dict(entry)
        for full, entry in (self.state.get('files') or {}).items():
            self.files.setdefault(full, dict(entry))
        for p in sorted(self.files_dir.glob('*.zip')):
            full = _full_name_from_file(p.name)
            if full and full not in self.files:
                self.files[full] = {'path': f'files/{p.name}', 'source_url': _zip_url(full),
                                    'size_bytes': p.stat().st_size, 'sha256': None,
                                    'fetched_at': None, 'first_round': None}
        self._verify_files()
        self.used = sum(int(e.get('size_bytes') or 0) for e in self.files.values())
        self.start_bytes = self.used
        self.requests = 0
        self.new_count = 0
        self.new_bytes = 0
        self.last_request = 0.0
        self.cap_hit = False
        self.api_cap = bool(self.state.get('api_cap'))
        prior_total = self.state.get('total_count')
        self.total_count: int | None = int(prior_total) if isinstance(prior_total, int) else None
        self.stopped: str | None = None
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': USER_AGENT, 'Accept': 'application/vnd.github+json'})

    def _verify_files(self) -> None:
        for full, entry in list(self.files.items()):
            p = self.root / entry['path']
            size = int(entry.get('size_bytes') or 0)
            if not p.is_file() or (size and p.stat().st_size != size):
                self.files.pop(full, None)

    def _save(self) -> None:
        self.state['files'] = {k: {kk: vv for kk, vv in v.items()} for k, v in self.files.items()}
        self.state.update(used_bytes=self.used, new_count=self.new_count, new_bytes=self.new_bytes,
                          total_count=self.total_count, cap_hit=self.cap_hit, api_cap=self.api_cap,
                          stopped=self.stopped, first_round={'repos': self.first_round_count,
                                                             'payload_bytes': self.first_round_bytes},
                          updated_at=_now())
        _wj(self.state_path, self.state)

    def _wait_gap(self) -> None:
        if self.last_request:
            wait = GAP - (time.time() - self.last_request)
            if wait > 0:
                time.sleep(wait)

    def _get(self, url: str, **kw) -> requests.Response:
        if self.trial and self.max_requests is not None and self.requests >= self.max_requests:
            raise Budget(f'达到试跑请求上限 {self.max_requests}')
        self._wait_gap()
        self.requests += 1
        try:
            return self.session.get(url, timeout=kw.pop('timeout', 120), **kw)
        except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
            raise Transient(f'{type(exc).__name__}: {exc}'[:300]) from exc
        finally:
            self.last_request = time.time()

    def _block(self, reason: str, url: str) -> None:
        self.stopped = f'{reason}：{url}'
        self._save()
        hit = trip(self.registry, url, reason) if self.registry is not None else None
        raise Stop(f'遇到限流（{reason}）已熔断并停止：{url} {hit or ""}'.strip(), 2)

    def _check_text(self, status: int, body: bytes, url: str) -> None:
        reason = throttle_reason(status, body, expect_body=False)
        if reason:
            self._block(reason, url)
        if status in (401, 402):
            raise Stop(f'HTTP {status} 需要登录/付费，未绕过：{url}', 3)
        low = body[:65536].decode('utf-8', errors='ignore').lower()
        if hit := next((t for t in THROTTLE_TEXTS if t.lower() in low), None):
            self._block(f'正文含“{hit}”', url)
        hit = next((t for t in LOGIN_TEXTS if t.lower() in low), None)
        if hit and (b'<html' in body[:2048].lower() or b'<!doctype' in body[:2048].lower()):
            raise Stop(f'页面出现登录/验证码（{hit}），未绕过：{url}', 3)

    def search_page(self, page: int) -> dict[str, Any] | None:
        params = {'q': QUERY, 'sort': 'stars', 'order': 'desc', 'per_page': PER_PAGE, 'page': page}
        err: str | None = None
        for attempt in range(ATTEMPTS):
            if attempt:
                time.sleep(RETRY_WAIT[0] + (RETRY_WAIT[1] - RETRY_WAIT[0]) * (attempt - 1))
            try:
                resp = self._get(API, params=params)
            except Transient as exc:
                err = str(exc)
                continue
            body = resp.content
            if resp.status_code != 200:
                self._check_text(resp.status_code, body, API)
            elif not body.lstrip().startswith((b'{', b'[')):
                self._check_text(200, body, API)
            if resp.status_code == 422:
                self.api_cap = True
                return None
            if 500 <= resp.status_code < 600:
                err = f'HTTP {resp.status_code}'
                continue
            if resp.status_code != 200:
                err = f'HTTP {resp.status_code}'
                if 400 <= resp.status_code < 500:
                    break
                continue
            try:
                data = json.loads(body.decode('utf-8'))
            except ValueError as exc:
                err = f'非 JSON 响应：{body[:120]!r}'
                continue
            remaining = resp.headers.get('X-RateLimit-Remaining')
            reset = resp.headers.get('X-RateLimit-Reset')
            if remaining and remaining.isdigit() and int(remaining) <= 1 and reset and reset.isdigit():
                wait = int(reset) - int(time.time())
                if 0 < wait <= 120 and not self.trial:
                    log.info('rate limit nearly used, wait %ss', wait)
                    time.sleep(wait)
            if 'items' not in data and data.get('message'):
                message = str(data['message'])
                if 'rate limit' in message.lower() or 'abuse' in message.lower():
                    self._block('GitHub API 限流：' + message[:200], API)
                raise Stop(f'GitHub API 返回错误：{message[:200]}', 1)
            items = data.get('items') or []
            total = data.get('total_count')
            self.state['pages'][str(page)] = {
                'page': page, 'fetched_at': _now(), 'items': [i.get('full_name') for i in items],
                'total_count': total, 'incomplete_results': data.get('incomplete_results'),
                'remaining': remaining}
            self._save()
            return {'items': items, 'total': total}
        self.stopped = f'搜索第 {page} 页重试后仍失败：{err}'
        self._save()
        return None

    def download(self, item: dict[str, Any]) -> bool:
        full = str(item.get('full_name') or '')
        if not full:
            return False
        rel = f'files/{_zip_name(full)}'
        target = self.root / rel
        part = target.with_name(target.name + '.part')
        url = _zip_url(full)
        remaining = self.max_bytes - self.used
        limit = min(remaining, TRIAL_ITEM_BYTES) if self.trial else remaining
        if limit <= 0:
            self.cap_hit = True
            return False
        err: str | None = None
        for attempt in range(ATTEMPTS):
            if attempt:
                time.sleep(RETRY_WAIT[0] + (RETRY_WAIT[1] - RETRY_WAIT[0]) * (attempt - 1))
            try:
                resp = self._get(url, stream=True)
            except Transient as exc:
                err = str(exc)
                continue
            try:
                status = resp.status_code
                if status in (403, 412, 429):
                    body = resp.raw.read(4096, decode_content=True) if resp.raw else b''
                    self._block(throttle_reason(status, body, expect_body=False) or f'HTTP {status}', url)
                if status == 404:
                    self.state['not_found'].append({'full_name': full, 'url': url, 'at': _now()})
                    self._save()
                    log.info('SKIP 404 %s', full)
                    return False
                if 500 <= status < 600 or status in (408, 425):
                    err = f'HTTP {status}'
                    continue
                if status != 200:
                    self.state['failed'].append({'full_name': full, 'url': url, 'reason': f'HTTP {status}',
                                                 'at': _now()})
                    self._save()
                    log.info('SKIP HTTP %s %s', status, full)
                    return False
                declared = resp.headers.get('Content-Length')
                if declared and declared.isdigit() and int(declared) > limit:
                    self.state['oversize'].append({'full_name': full, 'content_length': int(declared),
                                                   'remaining_bytes': remaining, 'at': _now()})
                    self._save()
                    log.info('SKIP declared oversize %s %s > %s', full, declared, limit)
                    return False
                chunks = resp.iter_content(1024 * 1024)
                first = next(chunks, b'')
                head = first[:65536]
                if not head.startswith(ZIP_MAGIC):
                    self._check_text(200, head, url)
                    self.state['failed'].append({'full_name': full, 'url': url,
                                                 'reason': f'非 zip 响应：{head[:80]!r}', 'at': _now()})
                    self._save()
                    log.info('SKIP non-zip %s', full)
                    return False
                digest = hashlib.sha256()
                size = 0
                part.parent.mkdir(parents=True, exist_ok=True)
                with part.open('wb') as fh:
                    for chunk in itertools.chain((first,), chunks):
                        if not chunk:
                            continue
                        size += len(chunk)
                        if size > limit:
                            part.unlink(missing_ok=True)
                            self.state['oversize'].append({'full_name': full, 'actual_bytes': size,
                                                           'remaining_bytes': remaining, 'at': _now()})
                            self._save()
                            log.info('ABORT oversize %s > %s', full, limit)
                            return False
                        digest.update(chunk)
                        fh.write(chunk)
                os.replace(part, target)
                sha = digest.hexdigest()
                entry = {'path': rel, 'source_url': url, 'size_bytes': size, 'sha256': sha,
                         'fetched_at': _now(), 'first_round': False}
                self.files[full] = entry
                self.used += size
                self.new_count += 1
                self.new_bytes += size
                for key in ('oversize', 'not_found', 'failed'):
                    self.state[key] = [x for x in self.state.get(key) or [] if x.get('full_name') != full]
                self._save()
                log.info('GOT %s %s B', full, size)
                return True
            except Transient as exc:
                err = str(exc)
                continue
            except requests.RequestException as exc:
                err = f'{type(exc).__name__}: {exc}'[:300]
                continue
            finally:
                resp.close()
                part.unlink(missing_ok=True)
        self.state['failed'].append({'full_name': full, 'url': url, 'reason': err or '重试失败', 'at': _now()})
        self._save()
        log.info('SKIP failed %s %s', full, err)
        return False

    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            if self.registry is not None:
                assert_open(self.registry, SOURCE_PAGE)
            self._save()
            if self.used >= self.max_bytes:
                self.cap_hit = True
                self.stopped = f'已用 {self.used} 字节，达到单素材 {self.max_bytes // GB}GB 上限'
                return out
            last_page = TRIAL_PAGES if self.trial else self.max_pages
            page = 1
            while page <= self.max_pages:
                if self.trial and page > last_page:
                    break
                result = self.search_page(page)
                if result is None:
                    break
                items = result['items']
                if self.total_count is None and result.get('total') is not None:
                    self.total_count = int(result['total'])
                if not items:
                    break
                for item in items:
                    full = str(item.get('full_name') or '')
                    if not full or full in self.files:
                        continue
                    if self.used >= self.max_bytes:
                        self.cap_hit = True
                        self.stopped = f'已用 {self.used} 字节，达到单素材 {self.max_bytes // GB}GB 上限'
                        break
                    if self.trial and self.new_count >= TRIAL_DOWNLOADS:
                        break
                    self.download(item)
                if self.cap_hit:
                    break
                if self.trial and self.new_count >= TRIAL_DOWNLOADS:
                    break
                total = self.total_count or 0
                if total and page >= math.ceil(total / PER_PAGE):
                    break
                page += 1
            if self.api_cap or (self.total_count or 0) > MAX_PAGES * PER_PAGE:
                self.api_cap = True
        except Budget as exc:
            self.stopped = str(exc)
        except SiteBlocked as exc:
            out['refused'] = str(exc)
        except Stop as exc:
            self.stopped = str(exc)
            out['exit'] = exc.code
        except Exception as exc:  # noqa: BLE001
            out['error'] = f'{type(exc).__name__}: {exc}'[:500]
            out['exit'] = 1
            log.exception('failed')
        finally:
            self._save()
            out.update(requests=self.requests, have=len(self.files), used_bytes=self.used,
                       new_count=self.new_count, new_bytes=self.new_bytes, total_count=self.total_count,
                       cap_hit=self.cap_hit, api_cap=self.api_cap, stopped=self.stopped)
        return out

    def _sha(self, entry: dict[str, Any]) -> str | None:
        if entry.get('sha256'):
            return entry['sha256']
        p = self.root / entry['path']
        if not p.is_file():
            return None
        entry['sha256'] = sha256_file(p)
        return entry['sha256']

    def note(self, out: dict[str, Any]) -> str:
        total = self.total_count or 0
        reachable = min(total, MAX_PAGES * PER_PAGE) if total else len(self.files)
        parts = [f'GitHub 中文棋牌/卡牌游戏仓库检索（in:name,description，按星数降序，per_page={PER_PAGE}）'
                 f'首轮已取 {self.first_round_count} 个（{self.first_round_bytes} 字节），'
                 f'本轮新增 {self.new_count} 个（{self.new_bytes} 字节），累计 {len(self.files)} 个'
                 f'（{self.used} 字节）；接口 total_count={total or "未知"}']
        if self.api_cap or (total and total > reachable):
            parts.append(f'GitHub REST search 匿名接口最多前 {MAX_PAGES * PER_PAGE} 条，'
                         f'另有约 {max(total - reachable, 0)} 个更靠后的搜索结果未取')
        if self.cap_hit:
            remaining = max(reachable - len(self.files), 0)
            parts.append(f'已达单素材 {self.max_bytes // GB}GB 上限，剩余约 {remaining} 个未取，'
                         f'余量约 {max(self.max_bytes - self.used, 0)} 字节')
        if self.state.get('oversize'):
            parts.append(f'{len(self.state["oversize"])} 个单条仓库超过剩余额度已跳过')
        if self.state.get('not_found'):
            parts.append(f'{len(self.state["not_found"])} 个仓库已不可访问（404）')
        if self.state.get('failed'):
            parts.append(f'{len(self.state["failed"])} 个仓库重试后失败')
        if self.stopped:
            parts.append('停止原因：' + self.stopped)
        if out.get('error'):
            parts.append('异常：' + str(out['error']))
        return '；'.join(parts)[:NOTE_LIMIT]

    def complete(self) -> bool:
        total = self.total_count
        if self.cap_hit or self.api_cap or self.stopped and not self.stopped.startswith('达到试跑'):
            return False
        if self.state.get('oversize') or self.state.get('not_found') or self.state.get('failed'):
            return False
        if total is None:
            return True
        if total > MAX_PAGES * PER_PAGE:
            return False
        return len(self.files) >= total

    def write_manifest(self, out: dict[str, Any]) -> tuple[Path, str, int]:
        files = {}
        for full, entry in sorted(self.files.items()):
            self._sha(entry)
            files[full] = {k: entry.get(k) for k in
                           ('path', 'source_url', 'size_bytes', 'sha256', 'fetched_at', 'first_round')}
        size = sum(int(e.get('size_bytes') or 0) for e in self.files.values())
        doc = {'schema': 'codeyun.skilldep.github-search-resume/1', 'material_id': MID, 'name': NAME,
               'source_page': SOURCE_PAGE, 'api': API, 'query': QUERY, 'per_page': PER_PAGE,
               'max_pages': MAX_PAGES, 'first_round': {'repos': self.first_round_count,
                                                       'payload_bytes': self.first_round_bytes},
               'new_this_run': {'repos': self.new_count, 'payload_bytes': self.new_bytes},
               'files': files, 'file_count': len(files), 'payload_bytes': size,
               'total_count': self.total_count, 'cap_hit': self.cap_hit, 'api_cap': self.api_cap,
               'stopped': self.stopped, 'oversize': self.state.get('oversize') or [],
               'not_found': self.state.get('not_found') or [], 'failed': self.state.get('failed') or [],
               'updated_at': _now()}
        path = self.root / 'resume-manifest.json'
        _wj(path, doc)
        return path, hashlib.sha256(path.read_bytes()).hexdigest(), size

    def record(self, out: dict[str, Any]) -> dict[str, Any]:
        manifest, sha, size = self.write_manifest(out)
        total = self.total_count or 0
        reachable = min(total, MAX_PAGES * PER_PAGE) if total else len(self.files)
        rec = {'status': 'downloaded' if self.complete() else 'partial', 'availability': 'windows_local',
               'source_url': SOURCE_PAGE, 'path': self.root.as_posix(), 'size_bytes': size,
               'manifest_path': manifest.as_posix(), 'manifest_sha256': sha, 'finished_at': _now(),
               'scope': {'items': len(self.files), 'total': total or None,
                         'pages': len(self.state.get('pages') or {}), 'page_limit': MAX_PAGES,
                         'note': self.note(out)}}
        if not self.files:
            return {'status': 'failed', 'availability': 'windows_local', 'source_url': SOURCE_PAGE,
                    'finished_at': _now(), 'error': ('下载失败：' + (self.stopped or out.get('error') or '没有取到任何文件'))[:500]}
        return rec

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        if self.registry is None:
            from ..codehub import CodeHubSkillDep
            self.registry = CodeHubSkillDep()
        rec = {'device_id': self.registry.device_id, 'device_name': self.registry.device_name,
               **self.record(out)}
        return register_and_verify(self.registry, MID, rec)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog='python -m backend.core.skilldep_materials.sites.sd_ea97de1fee5a',
        description='GitHub 中文棋牌/卡牌游戏仓库检索续采（只补首轮未取结果，20GB 上限，熔断即停）')
    ap.add_argument('--root', type=Path, default=OUT_DIR, help='正式产出目录（首轮 originals 目录）')
    ap.add_argument('--max-bytes', type=int, default=MAX_BYTES)
    ap.add_argument('--max-pages', type=int, default=MAX_PAGES)
    ap.add_argument('--max-requests', type=int)
    args = ap.parse_args(argv)
    if sys.stdout is None:
        sys.stdout = open(os.devnull, 'w', encoding='utf-8')
    if sys.stderr is None:
        sys.stderr = sys.stdout
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', line_buffering=True)
        except (AttributeError, ValueError):
            pass
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

    trial_n, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    trial = False
    if trial_n and trial_dir:
        try:
            trial = int(trial_n) > 0
        except (TypeError, ValueError):
            trial = False
    if trial:
        write_root = Path(trial_dir)
        write_root.mkdir(parents=True, exist_ok=True)
        crawler = GithubSearchResume(write_root, read_root=args.root, registry=None, trial=True,
                                     max_bytes=min(args.max_bytes, TRIAL_MAX_BYTES),
                                     max_requests=int(trial_n), max_pages=TRIAL_PAGES)
        lock = FileLock(str(write_root / '.crawl.lock'))
    else:
        try:
            from ..codehub import CodeHubSkillDep
            registry = CodeHubSkillDep()
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({'error': f'CodeHub init failed: {type(exc).__name__}: {exc}'},
                             ensure_ascii=False), flush=True)
            return 1
        crawler = GithubSearchResume(args.root, registry=registry, max_bytes=args.max_bytes,
                                     max_requests=args.max_requests, max_pages=args.max_pages)
        lock = FileLock(str(Path(args.root) / '.resume.lock'))
    try:
        lock.acquire(timeout=0)
    except Timeout:
        print(json.dumps({'error': f'{args.root} 已被另一个续采进程占用'}, ensure_ascii=False), flush=True)
        return 1
    try:
        result = crawler.run()
        if trial:
            search = crawler.state.get('pages') or {}
            if search:
                _wj(write_root / 'github-search-page-1.json',
                    {'query': QUERY, 'page': 1, 'per_page': PER_PAGE,
                     'total_count': crawler.total_count, 'page_meta': search.get('1')})
    finally:
        lock.release()
    print(json.dumps({k: result.get(k) for k in ('refused', 'error', 'exit', 'stopped', 'requests',
                                                  'have', 'used_bytes', 'new_count', 'new_bytes',
                                                  'total_count', 'cap_hit', 'api_cap')},
                     ensure_ascii=False), flush=True)
    if trial:
        return 0 if crawler.new_count or crawler.state.get('pages') else 1
    if result.get('refused'):
        return 0
    reg = crawler.register(result)
    print(json.dumps({'registered': reg.get('registered'), 'error': reg.get('register_error'),
                      'status': (reg.get('remote_record') or {}).get('status'),
                      'scope': (reg.get('remote_record') or {}).get('scope')}, ensure_ascii=False),
          flush=True)
    if not reg.get('registered'):
        return 1
    return int(result.get('exit') or 0)


if __name__ == '__main__':
    raise SystemExit(main())
