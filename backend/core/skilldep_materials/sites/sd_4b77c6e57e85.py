"""深交所上市公司监管函件（问询函、关注函及回复）续采：sd-4b77c6e57e85。

首轮（old-materials-cc/scripts/dl_t2_szse.py 的 ``wxhj``）只翻了主板列表前 113 页并在
2048MB 处截断；本模块从同一列表接口重新分页（主板 tab1 → tab2、创业板 tab3），按文件 URL
跳过首轮 manifest 里已核验的文件，继续写入同一目录
``.../originals/sd-4b77c6e57e85/files/docs/<序号>.pdf``，请求间隔沿用首轮的 10–15 秒。
每行可取两份：``ck``（函件）与 ``hfck``（公司回复），文件名/标题沿用首轮格式。

全站限速：403/412/429 或限流文案立即 ``site_guard.trip`` 熔断并停；验证码/登录页停（不绕）。
5xx/超时按 60–180 秒重试两次，仍失败则跳过该文件并继续。达到单素材 20GB 上限即停，
在 ``scope.note`` 写明剩余页数/未取余量。结束用 ``register_and_verify`` 登记
``downloaded`` 或 ``partial``+``scope.note`` 并读回。

试跑：设置 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与 ``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时
只取列表第 1 页和 2 个详情，写入该目录（不碰正式目录、不登记 CodeHub）。

``uv run python -m backend.core.skilldep_materials.sites.sd_4b77c6e57e85 [--max-bytes N]``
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

MATERIAL_ID = 'sd-4b77c6e57e85'
OUT_DIR = Path('F:/data/m2610skilldep/金融/投资银行/深交所上市公司监管函件（问询函、关注函及回复）_sd-4b77c6e57e85/originals/sd-4b77c6e57e85')
SOURCE_URL = 'https://www.szse.cn/api/report/ShowReport/data?SHOWTYPE=JSON&CATALOGID=main_wxhj&loading=first'
API = 'https://www.szse.cn/api/report/ShowReport/data?SHOWTYPE=JSON&CATALOGID=main_wxhj&TABKEY={tab}&PAGENO={page}'
DOCS = 'https://reportdocs.static.szse.cn'
REFERER = 'https://www.szse.cn/'
GUARD_URL = REFERER  # site_guard 按 www.szse.cn 归档，列表与 reportdocs 共用该站点熔断
# (请求用的 TABKEY, 展示名, 响应里对应的 metadata.tabkey)
TABS = (('tab1', '主板', 'tab2'), ('tab3', '创业板', 'tab3'))
GAP = (10.0, 15.0)
RETRY_WAITS = (60.0, 180.0)
MAX_RETRIES = 2
GB = 1024 ** 3
MAX_BYTES = 20 * GB
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36'

TRIAL_N = int(os.environ.get('SKILLDEP_RESUME_TRIAL') or 0)
TRIAL_DIR = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
IS_TRIAL = bool(TRIAL_N and TRIAL_DIR)
TRIAL_DOCS = 2

log = logging.getLogger('sd_4b77c6e57e85')


class StopRun(RuntimeError):
    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


class BudgetExceeded(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _safe(text: str, limit: int = 90) -> str:
    text = re.sub(r'<[^>]+>', '', text or '')
    text = re.sub(r'[\\/:*?"<>|\r\n\t]+', ' ', text).strip().strip('.').strip()
    return re.sub(r'\s+', ' ', text)[:limit].rstrip() or 'untitled'


def _encode_open(html: str) -> str | None:
    m = re.search(r"encode-open=(['\"])([^'\"]+)", html or '')
    return m.group(2) if m else None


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


class Crawler:
    def __init__(self, *, base: Path, max_bytes: int, registry=None, seed_manifest: bool = True):
        self.base, self.max_bytes, self.reg = base, max_bytes, registry
        self.manifest = _load_manifest(base) if seed_manifest else {'material_id': MATERIAL_ID, 'files': {}}
        self.manifest.setdefault('files', {})
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update({'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9'})
        self.last_request = 0.0
        self.requests_made = 0
        self.added = 0
        self.skipped: list[dict[str, Any]] = []
        self.attempted: set[str] = set()
        self.stop_reason = ''
        self.stop_code = 0
        self.tab_progress: dict[str, tuple[int, int]] = {}
        self.scanned_all = False
        self.used = bytes_on_disk(base) if base.exists() else 0
        self.next_index = self._next_doc_index()
        self._last_report_at = time.time()
        self._last_report_bytes = self.used
        self._saved = 0

    # ---- bookkeeping -----------------------------------------------------
    def _next_doc_index(self) -> int:
        top = 0
        for entry in self.manifest['files'].values():
            m = re.search(r'/docs/(\d+)\.\w+$', str(entry.get('path') or ''))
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
        except Exception as exc:  # noqa: BLE001 - a failed progress report must not stop the crawl
            log.warning('progress failed: %s', exc)

    # ---- network ---------------------------------------------------------
    def _pace(self) -> None:
        if self.last_request:
            wait = random.uniform(*GAP) - (time.time() - self.last_request)
            if wait > 0:
                time.sleep(wait)
        self.last_request = time.time()

    def _request(self, url: str, *, check_body: bool = True) -> requests.Response:
        if IS_TRIAL and self.requests_made >= TRIAL_N:
            raise BudgetExceeded()
        if self.reg and self.requests_made and self.requests_made % 40 == 0:
            try:
                assert_open(self.reg, GUARD_URL)
            except SiteBlocked as exc:
                raise StopRun(str(exc), 2) from exc
        last_error: Exception | None = None
        for attempt in range(MAX_RETRIES + 1):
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
            body = resp.content[:65536] if check_body else None
            reason = throttle_reason(resp.status_code, body, expect_body=False)
            if reason:
                info = trip(self.reg, GUARD_URL, reason) if self.reg else {'tripped': False}
                raise StopRun(f'限流/熔断 {reason}: {url} {info}', 2)
            if resp.status_code in (500, 502, 503, 504):
                last_error = RuntimeError(f'HTTP {resp.status_code}')
                if attempt >= MAX_RETRIES:
                    raise StopRun(f'站点连续 5xx: {url} {last_error}', 5)
                time.sleep(random.uniform(*RETRY_WAITS))
                continue
            return resp
        raise StopRun(f'请求失败 {url}: {last_error}', 5)

    # ---- listing ---------------------------------------------------------
    def list_page(self, tab: str, page: int, expected_tabkey: str) -> tuple[list[dict[str, Any]], int, bytes]:
        url = API.format(tab=tab, page=page)
        resp = self._request(url)
        body = resp.content
        if resp.status_code != 200:
            raise StopRun(f'列表页 HTTP {resp.status_code}: {url}', 5)
        low = body[:65536].decode('utf-8', errors='ignore').lower()
        if hit := next((t for t in CAPTCHA_TEXTS if t.lower() in low), None):
            raise StopRun(f'出现登录/验证码页面（{hit}），停止且不绕过: {url}', 3)
        try:
            data = resp.json()
        except ValueError as exc:
            raise StopRun(f'列表页不是 JSON（可能被拦截）: {url}', 5) from exc
        chunks = data if isinstance(data, list) else [data]
        chunk = next((c for c in chunks if (c.get('metadata') or {}).get('tabkey') == expected_tabkey
                      and c.get('data')), None)
        if chunk is None:
            chunk = next((c for c in chunks if c.get('data')), None)
        if chunk is None:
            return [], 0, body
        meta = chunk.get('metadata') or {}
        return list(chunk.get('data') or []), int(meta.get('pagecount') or 0), body

    def save_list(self, tab: str, page: int, body: bytes) -> None:
        key = f'list:{tab}:{page}'
        rel = f'files/list/resume-{tab}-{page:04d}.json'
        old = self.manifest['files'].get(key) or {}
        old_size = int(old.get('size_bytes') or 0) if old else 0
        path = self.base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + '.part')
        part.write_bytes(body)
        os.replace(part, path)
        self.manifest['files'][key] = {
            'path': rel, 'source_url': API.format(tab=tab, page=page), 'size_bytes': len(body),
            'sha256': hashlib.sha256(body).hexdigest(), 'content_type': 'application/json',
            'fetched_at': _now(), 'kind': 'list'}
        self.used += len(body) - old_size

    # ---- documents -------------------------------------------------------
    def download(self, url: str, row: dict[str, Any], tag: str) -> None:
        if url in self.attempted or _has(self.manifest, self.base, url):
            return
        self.attempted.add(url)
        if self.used >= self.max_bytes:
            self.stop_reason, self.stop_code = 'max_bytes', 0
            return
        while True:
            rel = f'files/docs/{self.next_index:06d}.pdf'
            if not (self.base / rel).exists():
                break
            self.next_index += 1
        try:
            resp = self._request(url, check_body=False)
        except BudgetExceeded:
            raise
        if resp.status_code in (404, 410):
            self._skip(url, row, tag, resp.status_code, f'HTTP {resp.status_code}')
            return
        if resp.status_code != 200:
            self._skip(url, row, tag, resp.status_code, f'HTTP {resp.status_code}')
            return
        body = resp.content
        ctype = (resp.headers.get('Content-Type') or '').lower()
        if not body or ('pdf' not in ctype and not body.startswith(b'%PDF')):
            low = body[:65536].decode('utf-8', errors='ignore')
            low_lower = low.lower()
            if hit := next((t for t in CAPTCHA_TEXTS if t.lower() in low_lower), None):
                raise StopRun(f'文件响应是登录/验证码页（{hit}），停止且不绕过: {url}', 3)
            if hit := next((t for t in THROTTLE_TEXTS if t in low), None):
                info = trip(self.reg, GUARD_URL, f'正文含{hit}') if self.reg else {'tripped': False}
                raise StopRun(f'限流/熔断 正文含{hit}: {url} {info}', 2)
            self._skip(url, row, tag, resp.status_code, f'非 PDF 响应（{len(body)} 字节）')
            return
        if self.used + len(body) > self.max_bytes:
            self.stop_reason, self.stop_code = 'max_bytes', 0
            return
        target = self.base / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + '.part')
        part.write_bytes(body)
        os.replace(part, target)
        title = f"{row.get('fhrq') or ''} {row.get('gsjc') or ''}{row.get('gsdm') or ''} {row.get('hjlb') or ''}（{tag}）".strip()
        self.manifest['files'][url] = {
            'path': rel, 'source_url': url, 'size_bytes': len(body),
            'sha256': hashlib.sha256(body).hexdigest(),
            'content_type': resp.headers.get('Content-Type') or 'application/pdf',
            'fetched_at': _now(), 'kind': 'doc', 'title': title,
            'sub': _safe(row.get('hjlb') or '', 20), 'ext': 'pdf'}
        self.next_index += 1
        self.added += 1
        self.used += len(body)
        self.save()
        self.report()
        log.info('[%d] %d B %s', self.added, len(body), url)

    def _skip(self, url: str, row: dict[str, Any], tag: str, status: int | None, reason: str) -> None:
        self.skipped.append({'url': url, 'status_code': status, 'reason': reason,
                             'title': f"{row.get('fhrq') or ''} {row.get('gsjc') or ''}（{tag}）".strip(),
                             'at': _now()})
        log.warning('SKIPPED %s %s', reason, url)

    # ---- main loop -------------------------------------------------------
    def run(self) -> None:
        self.report(force=True)
        tabs = TABS[:1] if IS_TRIAL else TABS
        trial_docs = 0
        for tab, name, expected in tabs:
            page, pages = 1, 0
            while not pages or page <= pages:
                if IS_TRIAL and page > 1:
                    break
                try:
                    rows, count, body = self.list_page(tab, page, expected)
                except BudgetExceeded:
                    self.stop_reason = 'trial_requests'
                    break
                if not rows:
                    if pages and page <= pages:
                        self.stop_reason = f'{name} 第 {page} 页无数据，列表可能被截断'
                        self.stop_code = 5
                    self.tab_progress[name] = (page, pages or page)
                    break
                pages = max(pages, count)
                self.tab_progress[name] = (page, pages)
                self.save_list(tab, page, body)
                self.save(force=True)
                for row in rows:
                    if IS_TRIAL and trial_docs >= min(TRIAL_DOCS, max(0, TRIAL_N - self.requests_made - 1)):
                        self.stop_reason = 'trial_requests'
                        break
                    for tag, field in (('函件', 'ck'), ('回复', 'hfck')):
                        path = _encode_open(str(row.get(field) or ''))
                        if not path:
                            continue
                        url = DOCS + path
                        if _has(self.manifest, self.base, url):
                            continue
                        if IS_TRIAL and trial_docs >= min(TRIAL_DOCS, max(0, TRIAL_N - self.requests_made - 1)):
                            self.stop_reason = 'trial_requests'
                            break
                        if self.used >= self.max_bytes:
                            self.stop_reason, self.stop_code = 'max_bytes', 0
                            break
                        try:
                            self.download(url, row, tag)
                        except BudgetExceeded:
                            self.stop_reason = 'trial_requests'
                            break
                        if _has(self.manifest, self.base, url):
                            trial_docs += 1
                    if self.stop_reason:
                        break
                if self.stop_reason:
                    break
                page += 1
                if page > pages:
                    self.tab_progress[name] = (pages, pages)
            if self.stop_reason:
                break
        else:
            self.scanned_all = True
        if self.stop_reason == 'trial_requests':
            self.stop_reason = ''  # trial budget is not a crawl stop
        _save_manifest(self.base, self.manifest)

    # ---- registration ----------------------------------------------------
    def record(self) -> dict[str, Any]:
        docs = self._doc_count()
        done = ', '.join(f'{name} {p}/{total} 页' for name, (p, total) in self.tab_progress.items())
        note = (f'深交所监管函件（问询函、关注函及回复）全量列表：{done or "尚未开始"}；'
                f'累计 {docs} 份文件（{self.used} 字节）。本次续采新增 {self.added} 份。')
        if self.stop_reason == 'max_bytes':
            left = max(0, self.max_bytes - self.used)
            note += f'未取全：达到单素材 20GB 上限，已取 {self.used} 字节，剩余约 {left} 字节及后续页未取。'
        elif self.stop_reason:
            note += f'未取全：{self.stop_reason[:300]}'
        if self.skipped:
            note += f'另有 {len(self.skipped)} 个文件下载失败/源站缺失（' + '；'.join(
                f'{s["url"]}：{s["status_code"] or s["reason"]}' for s in self.skipped[:5]) + '）。'
        complete = self.scanned_all and not self.stop_reason and not self.skipped
        return {'device_id': self.reg.device_id, 'device_name': self.reg.device_name,
                'availability': 'windows_local', 'status': 'downloaded' if complete else 'partial',
                'path': self.base.as_posix(), 'size_bytes': self.used, 'source_url': SOURCE_URL,
                'manifest_path': (self.base / 'manifest.json').as_posix(),
                'manifest_sha256': hashlib.sha256((self.base / 'manifest.json').read_bytes()).hexdigest(),
                'finished_at': _now(), 'scope': {'items': docs, 'note': note[:2000]}}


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
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.sd_4b77c6e57e85',
                                     description='深交所监管函件续采（可续采，熔断即停）')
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
        _save_manifest(base, crawler.manifest)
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
