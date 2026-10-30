"""Gitee openharmony/docs 工单列表 JSON 续采（sd-b70266a40bc8）。

首轮（old-materials-cc/scripts/sd-b70266a40bc8.py 与 gitee_crawl.py）只取了
``GET /repos/openharmony/docs/issues?state=all&per_page=100`` 的第 1–356 页（35600 条去重工单，
接口 total_count=76617、total_page=767），原件在
``<root>/<mid>/pages/page-NNNNN.json``，清单与游标在同目录 ``source-manifest.json`` / ``cursor.json``。
本模块只续游标之后（及清单里缺失/损坏）的列表页：沿用同一目录、同一文件名与 10–20 秒请求间隔，
已落盘且哈希一致的页不重取；只保存列表 JSON，不含评论、不含 MindSpore 等其他仓库与其他来源，
因此结束始终登记 ``partial`` + ``scope.note``。

403/412/429 或限流文案立即 ``site_guard.trip`` 熔断并停（退出码 2）；验证码/登录页停止且不绕过
（退出码 3）；单素材 20GB 上限即停并在 ``scope.note`` 写明余量（退出码 4）；
5xx/网络超时短暂重试后停止并登记已有页。匿名配额（``X-RateLimit-Remaining`` ≤ 3）先按首轮做法
保守暂停一小时再继续，不把主动暂停当成 403 熔断。

``uv run python -m backend.core.skilldep_materials.sites.sd_b70266a40bc8`` 即可续跑。
试跑：``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与 ``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 同时给出时，
只把游标之后最多 2 页写到该目录，不写正式目录、不登记 CodeHub。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import random
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from filelock import FileLock, Timeout

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..page_set import CAPTCHA_TEXTS
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MID = 'sd-b70266a40bc8'
DEFAULT_ROOT = Path('F:/CodeYun/materials/m2610skilldependency/staging/gitee-issues-20261020')
SOURCE_URL = 'https://gitee.com/api/v5/repos/openharmony/docs/issues?state=all&per_page=100'
API = SOURCE_URL + '&page={}'
GAP_MIN, GAP_MAX = 10.0, 20.0
PAGE_CAP = 6 * 1024 ** 2
GB = 1024 ** 3
MAX_BYTES = 20 * GB
MIN_FREE = 5 * GB
BLOCK_PAUSE = 3600
QUOTA_FLOOR = 3
QUOTA_PAUSE = 3600
ERROR_PAUSE = 15 * 60
ATTEMPTS = 3
RETRY_WAIT = (10, 30)
INTERVAL_SECONDS = 10 * 60
STEP_BYTES = GB
NOTE_LIMIT = 2000
TRIAL_PAGES = 2
LOGIN_TEXTS = ('登录', '请登录', 'login', 'sign in')

log = logging.getLogger(MID)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec='seconds')


def _ts(value: str | None) -> float | None:
    return datetime.fromisoformat(value).timestamp() if value else None


def _rj(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default


def _wj(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


def _write_bytes(path: Path, body: bytes, sha: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + '.part')
    part.write_bytes(body)
    if sha256_file(part) != sha:
        part.unlink(missing_ok=True)
        raise OSError(f'hash mismatch after writing {path.name}')
    os.replace(part, path)


def _ranges(nums: Any) -> str:
    nums = sorted({int(n) for n in nums})
    if not nums:
        return '无'
    out, start, prev = [], nums[0], nums[0]
    for n in nums[1:]:
        if n == prev + 1:
            prev = n
            continue
        out.append(f'{start}' if start == prev else f'{start}–{prev}')
        start = prev = n
    out.append(f'{start}' if start == prev else f'{start}–{prev}')
    return '、'.join(out)


def quota_pause(headers: dict[str, str], now: float) -> tuple[float, str] | None:
    """Pause deadline and reason when the anonymous quota is nearly used up (Gitee sends no reset)."""
    h = {k.lower(): v for k, v in headers.items()}
    remaining = h.get('x-ratelimit-remaining', '')
    if not (remaining.lstrip('-').isdigit() and int(remaining) <= QUOTA_FLOOR):
        return None
    reset = h.get('x-ratelimit-reset', '')
    if reset.isdigit():
        at = float(reset) if int(reset) > 1e9 else now + float(reset)
        return at, f'X-RateLimit-Remaining={remaining}，按 X-RateLimit-Reset 暂停'
    return now + QUOTA_PAUSE, f'X-RateLimit-Remaining={remaining}，无 reset 头，保守暂停 {QUOTA_PAUSE}s'


class Stop(RuntimeError):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class Transient(RuntimeError):
    pass


class RetryLater(RuntimeError):
    """Window failure (5xx/timeout/bad JSON) after per-request retries; pause then continue."""


def _parse_ids(body: bytes) -> list:
    data = json.loads(body)
    if not isinstance(data, list):
        raise ValueError('不是 JSON 数组')
    if data and any(not isinstance(x, dict) or 'id' not in x for x in data):
        raise ValueError('不是工单对象数组')
    return [x['id'] for x in data]


class GiteeIssuesResume:
    def __init__(self, read_root: Path, write_root: Path, *, registry=None, max_bytes: int = MAX_BYTES,
                 max_requests: int | None = None, max_pages: int | None = None, trial: bool = False):
        self.read_base, self.write_base = Path(read_root), Path(write_root)
        self.src_read, self.src_write = self.read_base / MID, self.write_base / MID
        self.src_write.mkdir(parents=True, exist_ok=True)
        self.registry = registry
        self.max_bytes = int(max_bytes)
        self.max_requests, self.max_pages, self.trial = max_requests, max_pages, trial
        self.manifest = _rj(self.src_read / 'source-manifest.json', None) or {
            'schema': 'codeyun.skilldep.gitee-issues/1', 'material_id': MID,
            'name': 'Gitee 开源项目工单（OpenHarmony、MindSpore）', 'plan_url': SOURCE_URL,
            'repo': 'openharmony/docs', 'per_page': 100, 'content': 'issues list JSON only (no comments)',
            'pages': {}}
        self.manifest.setdefault('pages', {})
        self.cursor = _rj(self.src_read / 'cursor.json', None) or {
            'next_page': 1, 'exhausted': False, 'retry_at': None}
        self.trial_added: set[str] = set()
        self.new_pages: list[int] = []
        self.requests = 0
        self.cap_hit = False
        self.error_pauses = 0
        self.last_report = 0.0
        self.last_report_bytes = 0
        self.session = requests.Session()
        self.session.trust_env = False  # 直连；系统代理会让到 gitee 的 TLS 失败（与首轮一致）

    # -- state -------------------------------------------------------------
    def _refresh(self) -> None:
        pages = sorted(int(k) for k in self.manifest['pages'])
        ids: set = set()
        for n in pages:
            ids.update(self.manifest['pages'][str(n)].get('item_ids') or [])
        self.manifest.update(
            pages_done=pages, distinct_issues=len(ids),
            contiguous_through=next((i - 1 for i in range(1, len(pages) + 2) if i not in pages), 0),
            payload_bytes=sum(int(self.manifest['pages'][str(n)].get('bytes') or 0) for n in pages),
            updated_at=_now())

    def _meta(self, pages: dict[str, dict[str, Any]]) -> dict[str, Any]:
        nums = sorted(int(k) for k in pages)
        ids: set = set()
        for n in nums:
            ids.update(pages[str(n)].get('item_ids') or [])
        return {'pages_done': nums, 'distinct_issues': len(ids),
                'contiguous_through': next((i - 1 for i in range(1, len(nums) + 2) if i not in nums), 0),
                'payload_bytes': sum(int(pages[str(n)].get('bytes') or 0) for n in nums),
                'updated_at': _now()}

    def save(self) -> None:
        self._refresh()
        if self.trial:
            pages = {k: v for k, v in self.manifest['pages'].items() if k in self.trial_added}
            man = {k: self.manifest.get(k) for k in
                   ('schema', 'material_id', 'name', 'plan_url', 'repo', 'per_page', 'content')}
            man.update(self._meta(pages))
            man['pages'] = pages
            man['trial'] = {'read_root': self.read_base.as_posix(),
                            'existing_pages': len(self.manifest['pages']) - len(pages),
                            'existing_payload_bytes': self.manifest['payload_bytes']
                            - sum(int(v.get('bytes') or 0) for v in pages.values())}
            _wj(self.src_write / 'source-manifest.json', man)
            # 首轮的 last_block 正文含 “Forbidden”，带进试跑目录会被验收当成错误页；试跑游标只留续采状态。
            cur = {k: v for k, v in self.cursor.items() if k not in ('last_block', 'last_invalid')}
            _wj(self.src_write / 'cursor.json', {**cur, 'trial': True})
        else:
            _wj(self.src_write / 'source-manifest.json', self.manifest)
            _wj(self.src_write / 'cursor.json', self.cursor)

    def verify(self, *, full: bool = True) -> list[int]:
        """Drop manifest entries whose file is missing or differs; return the dropped pages."""
        bad = []
        for key, page in list(self.manifest['pages'].items()):
            f = self.read_base / page['path']
            ok = f.is_file() and f.stat().st_size == page.get('bytes')
            if ok and full:
                ok = sha256_file(f) == page.get('sha256')
            if not ok:
                self.manifest['pages'].pop(key)
                bad.append(int(key))
        return sorted(bad)

    def target(self) -> int | None:
        """Lowest missing page below the cursor (repair), else the cursor page; None when exhausted."""
        if self.cursor.get('exhausted'):
            return None
        nxt = int(self.cursor.get('next_page') or 1)
        for n in range(1, nxt):
            if str(n) not in self.manifest['pages']:
                return n
        return nxt

    # -- http --------------------------------------------------------------
    def _wait_gap(self) -> None:
        last = _ts(self.cursor.get('last_request_at'))
        if last:
            wait = random.uniform(GAP_MIN, GAP_MAX) - (time.time() - last)
            if wait > 0:
                time.sleep(wait)

    def _fetch(self, url: str) -> tuple[int, dict[str, str], bytes]:
        resp = self.session.get(url, timeout=60, stream=True,
                                headers={'User-Agent': USER_AGENT, 'Accept': 'application/json'})
        try:
            chunks, size = [], 0
            for chunk in resp.iter_content(256 * 1024):
                size += len(chunk)
                if size > PAGE_CAP:
                    raise Transient(f'单页超过 {PAGE_CAP} 字节')
                chunks.append(chunk)
            headers = {k: v for k, v in resp.headers.items() if k.lower() != 'set-cookie'}
            return resp.status_code, headers, b''.join(chunks)
        finally:
            resp.close()

    def _block(self, reason: str, url: str) -> None:
        self.cursor.update(retry_at=_iso(time.time() + BLOCK_PAUSE), pause_reason=f'{reason}（已熔断）',
                           last_block={'url': url, 'reason': reason, 'at': _now()})
        self.save()
        hit = trip(self.registry, url, reason) if self.registry is not None else None
        raise Stop(f'限流（{reason}）：{url} {hit or ""}'.strip(), 2)

    def fetch_page(self, n: int) -> tuple[str, dict[str, str], bytes, list] | None:
        url = API.format(n)
        err: str | None = None
        for attempt in range(ATTEMPTS):
            if attempt:
                time.sleep(random.uniform(*RETRY_WAIT))
            self._wait_gap()
            self.cursor['last_request_at'] = _iso(time.time())
            self.save()
            self.requests += 1
            try:
                status, headers, body = self._fetch(url)
            except (requests.RequestException, Transient) as exc:
                err = f'{type(exc).__name__}: {exc}'[:300]
                continue
            ctype = (headers.get('Content-Type') or '').lower()
            # 大型工单 JSON 的正文可能自带“限制访问”等词；只在非 200 或非 JSON 响应上按文案判限流。
            reason = throttle_reason(status, body) if status != 200 or 'json' not in ctype else None
            if reason:
                self._block(reason, url)
            if status == 401:
                raise Stop(f'需要登录/授权（HTTP 401），停止且不绕过：{url}', 3)
            if status != 200:
                err = f'HTTP {status}'
                if 500 <= status < 600:
                    continue
                if 400 <= status < 500:
                    continue
                continue
            if 'json' not in ctype and not body.lstrip().startswith((b'[', b'{')):
                low = body[:20000].decode('utf-8', errors='ignore').lower()
                hit = next((t for t in (*CAPTCHA_TEXTS, *LOGIN_TEXTS) if t.lower() in low), None)
                if hit:
                    raise Stop(f'页面出现验证码/登录（“{hit}”），停止且不绕过：{url}', 3)
                err = f'非 JSON 响应：{body[:80]!r}'
                continue
            try:
                ids = _parse_ids(body)
            except ValueError as exc:
                err = f'非法 JSON：{exc}'
                self.cursor['last_invalid'] = {'page': n, 'head': body[:200].decode('utf-8', 'replace'),
                                               'at': _now()}
                self.save()
                continue
            if not ids:
                if n == int(self.cursor.get('next_page') or 1):
                    self.cursor.update(exhausted=True, exhausted_at_page=n, last_headers=headers,
                                       retry_at=None, pause_reason=None)
                    self.save()
                    return None
                raise Stop(f'补漏第 {n} 页返回空数组，停止避免误判', 1)
            return url, headers, body, ids
        self.cursor.update(retry_at=_iso(time.time() + ERROR_PAUSE),
                           pause_reason=f'第 {n} 页连续 {ATTEMPTS} 次失败：{err}')
        self.save()
        raise RetryLater(f'第 {n} 页连续 {ATTEMPTS} 次失败：{err}')

    def _put_page(self, n: int, url: str, headers: dict[str, str], body: bytes, ids: list) -> None:
        sha = hashlib.sha256(body).hexdigest()
        rel = f'{MID}/pages/page-{n:05d}.json'
        _write_bytes(self.write_base / rel, body, sha)
        self.manifest['pages'][str(n)] = {
            'page': n, 'path': rel, 'bytes': len(body), 'sha256': sha, 'items': len(ids),
            'item_ids': ids, 'fetch_url': url, 'http_status': 200, 'headers': headers,
            'fetched_at': _now(), 'reused_from': None}
        self.trial_added.add(str(n))
        if n == int(self.cursor.get('next_page') or 1):
            self.cursor['next_page'] = n + 1
        self.cursor.update(retry_at=None, pause_reason=None, last_headers=headers)
        self.save()

    # -- reporting / registration -----------------------------------------
    def report(self, *, force: bool = False) -> None:
        if self.trial or self.registry is None:
            return
        size = int(self.manifest.get('payload_bytes') or 0)
        now = time.time()
        if not force and now - self.last_report < INTERVAL_SECONDS and size - self.last_report_bytes < STEP_BYTES:
            return
        from ..progress import report_downloading

        try:
            report_downloading(self.registry, MID, self.src_write, size, source_url=SOURCE_URL)
        except Exception as exc:  # noqa: BLE001 - an unreachable CodeHub only loses this report
            log.debug('progress report failed: %s', exc)
        self.last_report, self.last_report_bytes = now, size

    def note(self, out: dict[str, Any]) -> str:
        pages = self.manifest.get('pages_done') or []
        headers = self.cursor.get('last_headers') or {}
        total_page = int(headers.get('total_page') or 0)
        total_count = int(headers.get('total_count') or 0)
        have = set(pages)
        missing = [n for n in range(1, total_page + 1) if n not in have] if total_page else []
        parts = [f'OpenHarmony docs issues 列表 JSON（per_page=100,state=all）已取第 {_ranges(pages)} 页，'
                 f'共 {len(pages)} 页，去重 {self.manifest.get("distinct_issues") or 0} 条；'
                 f'接口 total_count={total_count}、total_page={total_page}']
        if self.new_pages:
            parts.append(f'本轮新增第 {_ranges(self.new_pages)} 页')
        if missing:
            parts.append(f'仍缺第 {_ranges(missing)} 页（约 {len(missing)} 页）')
        else:
            parts.append('该仓库 issues 列表页已全部取完')
        parts.append('未采集工单评论（列表接口不含评论），未含 MindSpore 等其他仓库与其他来源，故素材仍非完整')
        if self.cap_hit:
            avg = int(self.manifest.get('payload_bytes') or 0) / max(len(pages), 1)
            parts.append(f'已达单素材 {self.max_bytes // GB}GB 上限，余约 {len(missing)} 页未取'
                         f'（按当前均页约 {avg * len(missing) / GB:.1f}GB）')
        if out.get('exit') == 2:
            parts.append('本轮遇限流已熔断并停止')
        if out.get('exit') == 3:
            parts.append('本轮遇验证码/登录页已停止，未绕过')
        if out.get('error'):
            parts.append('本轮异常：' + str(out['error']))
        if out.get('stopped') and out.get('exit') not in (2, 3, 4):
            parts.append('本轮停止：' + str(out['stopped']))
        return '；'.join(parts)[:NOTE_LIMIT]

    def snapshot(self) -> tuple[Path, str]:
        keys = ('schema', 'material_id', 'name', 'plan_url', 'repo', 'per_page', 'content',
                'pages_done', 'distinct_issues', 'contiguous_through', 'payload_bytes')
        snap = {k: self.manifest.get(k) for k in keys}
        snap['pages'] = {k: {f: v.get(f) for f in
                             ('page', 'path', 'bytes', 'sha256', 'items', 'fetch_url', 'fetched_at')}
                         for k, v in sorted(self.manifest['pages'].items(), key=lambda kv: int(kv[0]))}
        data = json.dumps(snap, ensure_ascii=False, indent=1, sort_keys=True).encode('utf-8')
        sha = hashlib.sha256(data).hexdigest()
        path = self.src_write / 'snapshots' / f'manifest-{sha[:16]}.json'
        if not (path.is_file() and sha256_file(path) == sha):
            _write_bytes(path, data, sha)
        return path, sha

    def record(self, out: dict[str, Any]) -> dict[str, Any]:
        path, sha = self.snapshot()
        return {'status': 'partial', 'availability': 'windows_local', 'source_url': SOURCE_URL,
                'path': self.src_write.as_posix(), 'size_bytes': int(self.manifest.get('payload_bytes') or 0),
                'manifest_path': path.as_posix(), 'manifest_sha256': sha, 'finished_at': _now(),
                'scope': {'items': self.manifest.get('distinct_issues') or 0,
                          'pages': self.manifest.get('pages_done') or [],
                          'page_limit': len(self.manifest.get('pages_done') or []),
                          'note': self.note(out)}}

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        if self.registry is None:
            from ..codehub import CodeHubSkillDep

            self.registry = CodeHubSkillDep()
        rec = {'device_id': self.registry.device_id, 'device_name': self.registry.device_name,
               **self.record(out)}
        return register_and_verify(self.registry, MID, rec)

    # -- main loop ---------------------------------------------------------
    def _free(self) -> int:
        try:
            return shutil.disk_usage(self.write_base if self.write_base.exists()
                                     else self.write_base.parent).free
        except OSError:
            return MIN_FREE

    @staticmethod
    def _sleep_until(until: float) -> None:
        while True:
            left = until - time.time()
            if left <= 0:
                return
            time.sleep(min(30.0, max(1.0, left)))

    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            if self.registry is not None:
                assert_open(self.registry, SOURCE_URL)
            if not self.trial:
                self.verify(full=True)
            self._refresh()
            self.report(force=True)
            while True:
                if self.max_requests is not None and self.requests >= self.max_requests:
                    out['stopped'] = f'达到请求数上限 {self.max_requests}'
                    break
                if self.max_pages is not None and len(self.new_pages) >= self.max_pages:
                    out['stopped'] = f'达到页数上限 {self.max_pages}'
                    break
                n = self.target()
                if n is None:
                    out['complete'] = True
                    break
                total_page = int((self.cursor.get('last_headers') or {}).get('total_page') or 0)
                if total_page and n > total_page:
                    self.cursor.update(exhausted=True, exhausted_at_page=n)
                    self.save()
                    out['complete'] = True
                    break
                retry_at = _ts(self.cursor.get('retry_at'))
                if retry_at and retry_at > time.time():
                    if self.trial:
                        out['stopped'] = f'试跑遇到暂停：{self.cursor.get("pause_reason")}'
                        break
                    log.info('PAUSE until %s: %s', self.cursor.get('retry_at'),
                             self.cursor.get('pause_reason'))
                    self._sleep_until(retry_at)
                    self.cursor.update(retry_at=None, pause_reason=None)
                    self.save()
                elif retry_at:
                    self.cursor.update(retry_at=None, pause_reason=None)
                    self.save()
                used = int(self.manifest.get('payload_bytes') or 0)
                if used >= self.max_bytes:
                    self.cap_hit = True
                    out['stopped'] = f'已达单素材 {self.max_bytes // GB}GB 上限'
                    break
                free = self._free()
                if free < MIN_FREE:
                    out['stopped'] = f'磁盘剩余 {free // 1024 ** 2} MiB < 5GiB'
                    break
                try:
                    result = self.fetch_page(n)
                except RetryLater as exc:
                    self.error_pauses += 1
                    if self.trial or self.error_pauses > 3:
                        out['stopped'] = str(exc)
                        out['exit'] = 1
                        break
                    until = _ts(self.cursor.get('retry_at')) or (time.time() + ERROR_PAUSE)
                    log.info('ERROR PAUSE until %s (%s/%s): %s', self.cursor.get('retry_at'),
                             self.error_pauses, 3, exc)
                    self._sleep_until(until)
                    self.cursor.update(retry_at=None, pause_reason=None)
                    self.save()
                    continue
                if result is None:
                    out['complete'] = True
                    break
                url, headers, body, ids = result
                self.error_pauses = 0
                if used + len(body) > self.max_bytes:
                    self.cap_hit = True
                    out['stopped'] = f'已达单素材 {self.max_bytes // GB}GB 上限'
                    self.save()
                    break
                self._put_page(n, url, headers, body, ids)
                self.new_pages.append(n)
                log.info('PAGE %s %s bytes %s items', n, len(body), len(ids))
                self.report()
                pause = quota_pause(headers, time.time())
                if pause:
                    self.cursor.update(retry_at=_iso(pause[0]), pause_reason=pause[1])
                    self.save()
                    if self.trial:
                        out['stopped'] = f'试跑遇到配额暂停：{pause[1]}'
                        break
                    log.info('QUOTA PAUSE until %s: %s', self.cursor.get('retry_at'), pause[1])
                    self._sleep_until(pause[0])
                    self.cursor.update(retry_at=None, pause_reason=None)
                    self.save()
        except SiteBlocked as exc:
            out['refused'] = str(exc)
        except Stop as exc:
            out['stopped'] = str(exc)
            out['exit'] = exc.code
        except Exception as exc:  # noqa: BLE001
            out['error'] = f'{type(exc).__name__}: {exc}'[:500]
            out['exit'] = 1
            log.exception('failed')
        finally:
            self._refresh()
            self.save()
            out.update(requests=self.requests, pages=len(self.manifest['pages']),
                       distinct=self.manifest.get('distinct_issues') or 0,
                       bytes=int(self.manifest.get('payload_bytes') or 0),
                       new_count=len(self.new_pages), new_pages=self.new_pages[-20:],
                       cap_hit=self.cap_hit)
        return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog='python -m backend.core.skilldep_materials.sites.sd_b70266a40bc8',
        description='Gitee openharmony/docs 工单列表 JSON 续采（可续跑，熔断即停，始终 partial）')
    ap.add_argument('--root', type=Path, default=DEFAULT_ROOT,
                    help='首轮采集根目录（其下 sd-b70266a40bc8/pages 等）')
    ap.add_argument('--max-bytes', type=int, default=MAX_BYTES)
    ap.add_argument('--max-pages', type=int)
    ap.add_argument('--max-requests', type=int)
    args = ap.parse_args(argv)
    if sys.stdout is None:  # pythonw
        sys.stdout = open(os.devnull, 'w', encoding='utf-8')
    if sys.stderr is None:
        sys.stderr = sys.stdout
    sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
    sys.stderr.reconfigure(encoding='utf-8', line_buffering=True)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

    trial_n, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    trial = bool(trial_n and trial_dir)
    if trial:
        try:
            trial = int(trial_n) > 0
        except (TypeError, ValueError):
            trial = False
    if trial:
        write_root = Path(trial_dir)
        write_root.mkdir(parents=True, exist_ok=True)
        crawler = GiteeIssuesResume(args.root, write_root, registry=None, trial=True,
                                    max_bytes=args.max_bytes, max_requests=int(trial_n),
                                    max_pages=min(int(trial_n), TRIAL_PAGES))
        lock = FileLock(str(write_root / '.crawl.lock'))
    else:
        registry = None
        try:
            from ..codehub import CodeHubSkillDep

            registry = CodeHubSkillDep()
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({'error': f'CodeHub init failed: {type(exc).__name__}: {exc}'},
                             ensure_ascii=False))
            return 1
        crawler = GiteeIssuesResume(args.root, args.root, registry=registry,
                                    max_bytes=args.max_bytes,
                                    max_requests=args.max_requests, max_pages=args.max_pages)
        lock = FileLock(str(Path(args.root) / '.crawl.lock'))
    try:
        lock.acquire(timeout=0)
    except Timeout:
        print(json.dumps({'error': f'{args.root} 已被另一个 crawler 占用'}, ensure_ascii=False))
        return 1
    try:
        result = crawler.run()
    finally:
        lock.release()
    print(json.dumps({k: result.get(k) for k in ('complete', 'stopped', 'refused', 'error', 'exit',
                                                  'requests', 'pages', 'distinct', 'bytes',
                                                  'new_count', 'new_pages', 'cap_hit')},
                     ensure_ascii=False), flush=True)
    if trial:
        return 0 if crawler.new_pages else 1
    if result.get('refused'):
        return 0
    reg = crawler.register(result)
    print(json.dumps({'registered': reg.get('registered'), 'error': reg.get('register_error'),
                      'scope': (reg.get('remote_record') or {}).get('scope')}, ensure_ascii=False),
          flush=True)
    if not reg.get('registered'):
        return 1
    return int(result.get('exit') or 0)


if __name__ == '__main__':
    raise SystemExit(main())
