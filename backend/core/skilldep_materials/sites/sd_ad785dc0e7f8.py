"""深交所创业板/主板发行上市审核项目续采：sd-ad785dc0e7f8。

首轮（old-materials-cc/scripts/dl_t2_szse.py 的 ``ras``，bizType=1）只翻了第 0 页、取了 19 个项目的详情与部分附件，
在 2048MB 处截断。本模块从同一列表接口继续翻页（pageIndex=0..totalPage-1），按 URL 跳过首轮
``originals/sd-ad785dc0e7f8/manifest.json`` 里已核验的文件，继续写入同一目录；请求间隔沿用首轮 10–15 秒。

全站串行，403/412/429 或限流文案立即 ``site_guard.trip`` 熔断并停（退出码 2）；验证码/登录页停且不熔断
（退出码 3）；单素材 20GB（``--max-bytes``）达到即停（退出码 4）；附件 404 记入 skipped。结束（非试跑）
用 ``register_and_verify`` 登记 ``downloaded`` 或 ``partial``+``scope.note``（含余量）并读回。

试跑：设置 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与 ``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时只取列表第 1 页和
若干详情/附件，写入该目录（不碰正式目录、不登记 CodeHub）。

``uv run python -m backend.core.skilldep_materials.sites.sd_ad785dc0e7f8 [--max-bytes N] [--out DIR] [--no-register]``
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

import requests

from ..acquire import register_and_verify
from ..listing_crawl import CAPTCHA_TEXTS
from ..progress import bytes_on_disk, report_downloading
from ..site_guard import THROTTLE_TEXTS, SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-ad785dc0e7f8'
PKG = Path('F:/data/m2610skilldep/金融/投资银行/深交所创业板、主板发行上市审核项目_sd-ad785dc0e7f8')
OUT_DIR = PKG / 'originals' / MATERIAL_ID
SOURCE_URL = 'https://listing.szse.cn/api/ras/projectrends/query?bizType=1&pageIndex=0&pageSize=20'
API = 'https://listing.szse.cn/api/ras/projectrends/query?bizType=1&pageIndex={page}&pageSize=20'
DETAIL_API = 'https://listing.szse.cn/api/ras/projectrends/details?id={pid}'
DOCS = 'https://reportdocs.static.szse.cn'
GUARD_URL = 'https://listing.szse.cn/'
REFERER = 'https://listing.szse.cn/'
ATT_KEYS = ('disclosureMaterials', 'enquiryResponseAttachment', 'meetingConclusionAttachment',
            'terminationNoticeAttachment', 'registrationResultAttachment', 'cashReorganizationResultAttachment',
            'ntbListedResultAttachment', 'others')
GAP = (10.0, 15.0)
RETRY_WAITS = (60.0, 180.0)
MAX_RETRIES = 2
GB = 1024 ** 3
MAX_BYTES = 20 * GB
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36'

TRIAL_N = int(os.environ.get('SKILLDEP_RESUME_TRIAL') or 0)
TRIAL_DIR = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
IS_TRIAL = bool(TRIAL_N and TRIAL_DIR)

log = logging.getLogger('sd_ad785dc0e7f8')


class StopRun(RuntimeError):
    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


class BudgetExceeded(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _safe(text: str, limit: int = 90) -> str:
    text = str(text or '')
    text = re.sub(r'<[^>]+>', '', text)
    text = re.sub(r'[\\/:*?"<>|\r\n\t]+', ' ', text).strip().strip('.').strip()
    return re.sub(r'\s+', ' ', text)[:limit].rstrip() or 'untitled'


def attachments(detail: dict[str, Any]) -> dict[str, dict[str, Any]]:
    atts = []
    for k in ATT_KEYS:
        for a in detail.get(k) or []:
            if a.get('dfpth'):
                atts.append({'cat': k, 'name': a.get('dfnm'), 'path': a['dfpth'], 'date': a.get('ddt'),
                             'ext': a.get('dfext')})
            for sub in a.get('subInfoDisclosureList') or []:
                if sub.get('dfpth'):
                    atts.append({'cat': k, 'name': sub.get('dfnm'), 'path': sub['dfpth'], 'date': sub.get('ddt'),
                                 'ext': sub.get('dfext')})
    return {a['path']: a for a in atts}


def _load_manifest(base: Path) -> dict[str, Any]:
    path = base / 'manifest.json'
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(data, dict) and isinstance(data.get('files'), dict):
                return data
        except (OSError, ValueError):
            pass
    return {'material_id': MATERIAL_ID, 'files': {}}


def _save_manifest(base: Path, manifest: dict[str, Any]) -> None:
    base.mkdir(parents=True, exist_ok=True)
    files = manifest['files']
    manifest['material_id'] = manifest.get('material_id') or MATERIAL_ID
    manifest['file_count'] = len(files)
    manifest['payload_bytes'] = sum(int(e.get('size_bytes') or 0) for e in files.values())
    manifest['updated_at'] = _now()
    path = base / 'manifest.json'
    tmp = path.with_name('manifest.json.tmp')
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


def _has(manifest: dict[str, Any], base: Path, key: str) -> bool:
    entry = manifest['files'].get(key)
    if not entry or not entry.get('path'):
        return False
    path = base / entry['path']
    return path.is_file() and path.stat().st_size == entry.get('size_bytes', -1)


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding='utf-8'))


class Crawler:
    def __init__(self, *, base: Path, max_bytes: int, registry=None, seed_manifest: bool = True):
        self.base, self.max_bytes, self.reg = base, max_bytes, registry
        self.manifest = _load_manifest(base) if seed_manifest else {'material_id': MATERIAL_ID, 'files': {}}
        self.manifest.setdefault('files', {})
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9'})
        self.last_request = 0.0
        self.requests_made = 0
        self.added = 0
        self.skipped: list[dict[str, Any]] = []
        self.stop_reason = ''
        self.stop_code = 0
        self.scanned_all = False
        self.total_pages = 0
        self.pages_fetched = 0
        self.projects_total = 0
        self.used = bytes_on_disk(base) if base.exists() else 0
        self.next_doc_index = self._next_doc_index()
        self._saved = 0
        self._last_report_at = time.time()
        self._last_report_bytes = self.used

    # ---- bookkeeping -----------------------------------------------------
    def _next_doc_index(self) -> int:
        top = 0
        for entry in self.manifest['files'].values():
            m = re.search(r'/docs/(\d+)\.\w+$', str(entry.get('path') or ''))
            if m:
                top = max(top, int(m.group(1)))
        if self.base.exists():
            for p in self.base.rglob('files/docs/*'):
                if p.is_file():
                    m = re.search(r'/docs/(\d+)\.\w+$', p.as_posix())
                    if m:
                        top = max(top, int(m.group(1)))
        return top + 1

    def _doc_count(self) -> int:
        return sum(1 for e in self.manifest['files'].values() if e.get('kind') == 'doc')

    def save(self, force: bool = False) -> None:
        self._saved += 1
        if force or self._saved >= 10:
            _save_manifest(self.base, self.manifest)
            self._saved = 0

    def report(self, force: bool = False) -> None:
        if not self.reg:
            return
        now = time.time()
        if not force and now - self._last_report_at < 600 and self.used - self._last_report_bytes < GB:
            return
        self._last_report_at, self._last_report_bytes = now, self.used
        try:
            report_downloading(self.reg, MATERIAL_ID, self.base, self.used, source_url=SOURCE_URL)
        except Exception as exc:  # noqa: BLE001
            log.warning('progress failed: %s', exc)

    # ---- network ---------------------------------------------------------
    def _pace(self) -> None:
        if self.last_request:
            wait = random.uniform(*GAP) - (time.time() - self.last_request)
            if wait > 0:
                time.sleep(wait)
        self.last_request = time.time()

    def _request(self, url: str, *, expect_body: bool = True) -> requests.Response:
        if IS_TRIAL and self.requests_made >= TRIAL_N:
            raise BudgetExceeded()
        if self.reg and self.requests_made and self.requests_made % 40 == 0:
            try:
                assert_open(self.reg, GUARD_URL)
            except SiteBlocked as exc:
                raise StopRun(str(exc), 2) from exc
        last_error: Exception | None = None
        for attempt in range(MAX_RETRIES + 1):
            if IS_TRIAL and self.requests_made >= TRIAL_N:
                raise BudgetExceeded()
            self._pace()
            self.requests_made += 1
            try:
                resp = self.session.get(url, headers={'Referer': REFERER}, timeout=(30, 120))
            except requests.RequestException as exc:
                last_error = exc
                if attempt >= MAX_RETRIES:
                    raise StopRun(f'网络错误 {type(exc).__name__}: {exc}'[:300], 5) from exc
                time.sleep(random.uniform(*RETRY_WAITS))
                continue
            self.last_request = time.time()
            body = resp.content
            reason = throttle_reason(resp.status_code, body, expect_body=expect_body)
            if reason:
                info = trip(self.reg, GUARD_URL, reason) if self.reg else {'tripped': False}
                raise StopRun(f'限流/熔断 {reason}: {url} {info}', 2)
            ctype = (resp.headers.get('Content-Type') or '').lower()
            if 'html' in ctype and len(body) < 20000:
                low = body.decode('utf-8', errors='ignore').lower()
                if hit := next((t for t in CAPTCHA_TEXTS if t.lower() in low), None):
                    raise StopRun(f'出现验证码/登录页（{hit}），停止且不绕过: {url}', 3)
                if hit := next((t for t in THROTTLE_TEXTS if t in body.decode('utf-8', errors='ignore')), None):
                    info = trip(self.reg, GUARD_URL, f'正文含{hit}') if self.reg else {'tripped': False}
                    raise StopRun(f'限流/熔断 正文含{hit}: {url} {info}', 2)
            if resp.status_code in (500, 502, 503, 504):
                last_error = RuntimeError(f'HTTP {resp.status_code}')
                if attempt >= MAX_RETRIES:
                    raise StopRun(f'站点连续 5xx: {url} {last_error}', 5)
                time.sleep(random.uniform(*RETRY_WAITS))
                continue
            return resp
        raise StopRun(f'请求失败 {url}: {last_error}', 5)

    # ---- listing ---------------------------------------------------------
    def list_page(self, page: int) -> tuple[list[dict[str, Any]], int, int, bytes]:
        url = API.format(page=page)
        resp = self._request(url, expect_body=True)
        if resp.status_code != 200:
            raise StopRun(f'列表页 HTTP {resp.status_code}: {url}', 5)
        low = resp.content[:65536].decode('utf-8', errors='ignore').lower()
        if hit := next((t for t in CAPTCHA_TEXTS if t.lower() in low), None):
            raise StopRun(f'列表页是验证码/登录页（{hit}）: {url}', 3)
        try:
            data = resp.json()
        except ValueError as exc:
            raise StopRun(f'列表页不是 JSON（可能被拦截）: {url}', 5) from exc
        items = list(data.get('data') or [])
        total_pages = int(data.get('totalPage') or 0)
        total_size = int(data.get('totalSize') or 0)
        return items, total_pages, total_size, resp.content

    def save_list(self, page: int, body: bytes) -> None:
        key = f'ras{page}'
        rel = f'files/list/ras-{page:04d}.json'
        old = self.manifest['files'].get(key) or {}
        old_size = int(old.get('size_bytes') or 0) if old else 0
        path = self.base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + '.part')
        part.write_bytes(body)
        os.replace(part, path)
        self.manifest['files'][key] = {
            'path': rel, 'source_url': API.format(page=page), 'size_bytes': len(body),
            'sha256': hashlib.sha256(body).hexdigest(), 'content_type': 'application/json',
            'fetched_at': _now(), 'kind': 'list'}
        self.used += len(body) - old_size
        self.save()

    def fetch_detail(self, pid: Any) -> dict[str, Any]:
        key = f'det{pid}'
        rel = f'files/list/details/{pid}.json'
        path = self.base / rel
        if _has(self.manifest, self.base, key):
            try:
                return _read_json(path)
            except (OSError, ValueError):
                pass
        url = DETAIL_API.format(pid=pid)
        resp = self._request(url, expect_body=True)
        if resp.status_code != 200:
            raise StopRun(f'详情 HTTP {resp.status_code}: {url}', 5)
        body = resp.content
        low = body[:65536].decode('utf-8', errors='ignore').lower()
        if hit := next((t for t in CAPTCHA_TEXTS if t.lower() in low), None):
            raise StopRun(f'详情页是验证码/登录页（{hit}）: {url}', 3)
        try:
            data = resp.json()
        except ValueError as exc:
            raise StopRun(f'详情页不是 JSON: {url}', 5) from exc
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + '.part')
        part.write_bytes(body)
        os.replace(part, path)
        old = self.manifest['files'].get(key) or {}
        old_size = int(old.get('size_bytes') or 0) if old else 0
        self.manifest['files'][key] = {
            'path': rel, 'source_url': url, 'size_bytes': len(body),
            'sha256': hashlib.sha256(body).hexdigest(), 'content_type': 'application/json',
            'fetched_at': _now(), 'kind': 'list'}
        self.used += len(body) - old_size
        self.save()
        return data

    def download(self, url: str, a: dict[str, Any]) -> None:
        if _has(self.manifest, self.base, url):
            return
        if self.used >= self.max_bytes:
            self.stop_reason, self.stop_code = 'max_bytes', 0
            return
        ext = (a.get('ext') or '').strip().lower() or 'pdf'
        if not ext:
            ext = 'pdf'
        if '.' in ext:
            ext = ext.rsplit('.', 1)[-1]
        while True:
            rel = f'files/docs/{self.next_doc_index:06d}.{ext}'
            if not (self.base / rel).exists():
                break
            self.next_doc_index += 1
        try:
            resp = self._request(url, expect_body=False)
        except BudgetExceeded:
            raise
        if resp.status_code in (404, 410):
            self.skipped.append({'url': url, 'status_code': resp.status_code, 'reason': f'HTTP {resp.status_code}',
                                 'title': a.get('name') or '', 'at': _now()})
            log.warning('SKIPPED %s %s', resp.status_code, url)
            return
        if resp.status_code != 200:
            self.skipped.append({'url': url, 'status_code': resp.status_code, 'reason': f'HTTP {resp.status_code}',
                                 'title': a.get('name') or '', 'at': _now()})
            log.warning('SKIPPED %s %s', resp.status_code, url)
            return
        body = resp.content
        ctype = (resp.headers.get('Content-Type') or '').lower()
        if not body:
            self.skipped.append({'url': url, 'status_code': resp.status_code, 'reason': '空响应',
                                 'title': a.get('name') or '', 'at': _now()})
            log.warning('SKIPPED empty %s', url)
            return
        if 'html' in ctype or body.lstrip()[:15].lower().startswith((b'<!doctype', b'<html')):
            low = body[:65536].decode('utf-8', errors='ignore')
            low_lower = low.lower()
            if hit := next((t for t in CAPTCHA_TEXTS if t.lower() in low_lower), None):
                raise StopRun(f'文件响应是验证码/登录页（{hit}）: {url}', 3)
            if hit := next((t for t in THROTTLE_TEXTS if t in low), None):
                info = trip(self.reg, GUARD_URL, f'正文含{hit}') if self.reg else {'tripped': False}
                raise StopRun(f'限流/熔断 正文含{hit}: {url} {info}', 2)
            self.skipped.append({'url': url, 'status_code': resp.status_code, 'reason': f'非文件响应（{len(body)} 字节）',
                                 'title': a.get('name') or '', 'at': _now()})
            log.warning('SKIPPED non-file %s', url)
            return
        if self.used + len(body) > self.max_bytes:
            self.stop_reason, self.stop_code = 'max_bytes', 0
            return
        target = self.base / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + '.part')
        part.write_bytes(body)
        os.replace(part, target)
        title = (a.get('name') or '').strip() or Path(url).name
        self.manifest['files'][url] = {
            'path': rel, 'source_url': url, 'size_bytes': len(body),
            'sha256': hashlib.sha256(body).hexdigest(),
            'content_type': resp.headers.get('Content-Type') or 'application/octet-stream',
            'fetched_at': _now(), 'kind': 'doc', 'title': title,
            'sub': _safe(a.get('cmpsnm') or '', 40), 'ext': ext}
        self.next_doc_index += 1
        self.added += 1
        self.used += len(body)
        self.save()
        self.report()
        log.info('[%d] %d B %s', self.added, len(body), url)

    # ---- main loop -------------------------------------------------------
    def run(self) -> None:
        self.report(force=True)
        page = 0
        total_pages = 0
        try:
            while True:
                if IS_TRIAL and page > 0:
                    break
                if total_pages and page >= total_pages:
                    break
                if self.stop_reason:
                    break
                # list page
                key = f'ras{page}'
                if _has(self.manifest, self.base, key):
                    try:
                        data = _read_json(self.base / self.manifest['files'][key]['path'])
                        items = list(data.get('data') or [])
                        tp = int(data.get('totalPage') or 0)
                        ts = int(data.get('totalSize') or 0)
                        body = None
                    except (OSError, ValueError, KeyError):
                        items, tp, ts, body = self.list_page(page)
                        self.save_list(page, body)
                else:
                    items, tp, ts, body = self.list_page(page)
                    self.save_list(page, body)
                if tp:
                    total_pages = max(total_pages, tp)
                if ts:
                    self.projects_total = max(self.projects_total, ts)
                self.total_pages = total_pages
                if not items:
                    self.pages_fetched = page
                    break
                self.pages_fetched = page + 1
                for item in items:
                    if self.stop_reason:
                        break
                    pid = item.get('prjid')
                    if pid is None:
                        continue
                    if IS_TRIAL and self.requests_made >= TRIAL_N:
                        self.stop_reason = 'trial_requests'
                        break
                    try:
                        detail = self.fetch_detail(pid)
                    except BudgetExceeded:
                        self.stop_reason = 'trial_requests'
                        break
                    data_detail = detail.get('data') if isinstance(detail, dict) else None
                    if not isinstance(data_detail, dict):
                        data_detail = {}
                    atts = attachments(data_detail)
                    for path, a in atts.items():
                        if self.stop_reason:
                            break
                        if IS_TRIAL and self.requests_made >= TRIAL_N:
                            self.stop_reason = 'trial_requests'
                            break
                        url = DOCS + path
                        if _has(self.manifest, self.base, url):
                            continue
                        try:
                            self.download(url, {**a, 'cmpsnm': data_detail.get('cmpsnm')})
                        except BudgetExceeded:
                            self.stop_reason = 'trial_requests'
                            break
                        except StopRun:
                            raise
                page += 1
                if total_pages and page >= total_pages:
                    break
            else:
                self.scanned_all = True
        except BudgetExceeded:
            self.stop_reason = 'trial_requests'
        if self.stop_reason == 'trial_requests':
            self.stop_reason = '' if IS_TRIAL else self.stop_reason
        # scanned_all: all pages fetched without stop
        if not self.stop_reason and total_pages and self.pages_fetched >= total_pages:
            self.scanned_all = True
        _save_manifest(self.base, self.manifest)

    # ---- registration ----------------------------------------------------
    def record(self) -> dict[str, Any]:
        docs = self._doc_count()
        note = (f'深交所创业板/主板发行上市审核项目：列表 {self.pages_fetched}/{self.total_pages or "?"} 页，'
                f'共 {self.projects_total or "?"} 个项目，累计 {docs} 份文件（{self.used} 字节），本次新增 {self.added} 份。')
        if self.stop_reason == 'max_bytes':
            left = max(0, self.max_bytes - self.used)
            note += f'未取全：达到单素材 20GB 上限，已取 {self.used} 字节，剩余约 {left} 字节及后续项目未取。'
        elif self.stop_reason:
            note += f'未取全：{self.stop_reason[:300]}'
        if self.skipped:
            note += f'另有 {len(self.skipped)} 个文件下载失败/源站缺失。'
        complete = self.scanned_all and not self.stop_reason and not self.skipped
        rec = {'device_id': self.reg.device_id, 'device_name': self.reg.device_name,
               'availability': 'windows_local', 'status': 'downloaded' if complete else 'partial',
               'path': self.base.as_posix(), 'size_bytes': self.used, 'source_url': SOURCE_URL,
               'manifest_path': (self.base / 'manifest.json').as_posix(),
               'manifest_sha256': hashlib.sha256((self.base / 'manifest.json').read_bytes()).hexdigest(),
               'finished_at': _now(), 'scope': {'items': docs, 'pages': self.pages_fetched,
                                                'page_limit': self.total_pages, 'note': note[:2000]}}
        return rec


def _log_setup() -> Path:
    from backend.core.temp_paths import codeyun_temp_root
    log_dir = codeyun_temp_root('skilldep-resume', MATERIAL_ID)
    path = log_dir / ('trial.log' if IS_TRIAL else 'resume.log')
    handler = logging.FileHandler(path, encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
    log.handlers[:] = [handler]
    log.setLevel(logging.INFO)
    log.propagate = False
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.sd_ad785dc0e7f8',
                                     description='深交所创业板/主板发行上市审核项目续采（可续采，熔断即停）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES)
    parser.add_argument('--out', type=Path, help='输出目录（默认首轮 originals 目录）')
    parser.add_argument('--no-register', action='store_true')
    args = parser.parse_args(argv)
    _log_setup()
    max_bytes = min(int(args.max_bytes or MAX_BYTES), MAX_BYTES)

    if IS_TRIAL:
        base = Path(str(TRIAL_DIR)).parent
        registry = None
    else:
        base = args.out or OUT_DIR
        registry = None
        if not args.no_register:
            try:
                from ..codehub import CodeHubSkillDep
                registry = CodeHubSkillDep()
                assert_open(registry, GUARD_URL)
            except SiteBlocked as exc:
                log.error('站点熔断中，停止：%s', exc)
                return 2
            except Exception as exc:  # noqa: BLE001
                log.error('CodeHub 初始化失败：%s', exc)
                return 1

    crawler = Crawler(base=base, max_bytes=max_bytes, registry=registry, seed_manifest=not IS_TRIAL)
    try:
        crawler.run()
    except StopRun as exc:
        crawler.stop_reason, crawler.stop_code = str(exc), exc.code
        log.error('停止：%s', exc)
        try:
            _save_manifest(base, crawler.manifest)
        except Exception:  # noqa: BLE001
            pass
    except Exception as exc:  # noqa: BLE001
        crawler.stop_code = 1
        log.exception('异常：%s', exc)
        try:
            _save_manifest(base, crawler.manifest)
        except Exception:  # noqa: BLE001
            pass
        return 1

    if IS_TRIAL or args.no_register or registry is None:
        log.info('完成（未登记）：新增 %d，文档 %d，字节 %d，停止 %s',
                 crawler.added, crawler._doc_count(), crawler.used, crawler.stop_reason or '-')
        return 0

    rec = crawler.record()
    try:
        res = register_and_verify(registry, MATERIAL_ID, rec)
    except Exception as exc:  # noqa: BLE001
        log.error('登记失败：%s', exc)
        return 1
    log.info('REGISTER %s items=%s registered=%s error=%s', rec['status'], rec['scope']['items'],
             res.get('registered'), res.get('register_error'))
    if not res.get('registered'):
        return 1
    return 0 if crawler.stop_code == 0 else crawler.stop_code


if __name__ == '__main__':
    raise SystemExit(main())
