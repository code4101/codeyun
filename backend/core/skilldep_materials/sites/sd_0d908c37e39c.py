"""ILPA 模板与示范文件（sd-0d908c37e39c）续采适配器。

首轮只取了 11 份示范文件原件（LPA WOF/Deal-by-Deal、LPA 概览、认购协议、
NDA、业绩模板更新摘要），其余 Templates Hub（Reporting / Performance /
Capital Call & Distribution / Portfolio Company）、DDQ 及对应资源页附件未覆盖。
本适配器从 ILPA 官方模板页面机械续采：

* 先取 Templates Hub 四个子页、DDQ 与 LPA/NDA/认购协议等官方页面；
* 从这些页面取 ``/resource/`` 与 ``/resources-tools/resource-library/`` 资源页；
* 资源页里的显式 PDF/DOCX/XLSX 链接及 ``go.ilpa.org`` 下载短链直接落盘；
* 首轮 ``state.json`` 与本次 ``files/manifest.json`` 中已核验的 URL 跳过；
* 请求间隔沿用首轮的 3 秒下限（本适配器 3-5 秒），不调快；
* 403/412/429 或限流文案调用 ``site_guard.trip`` 后停止；
* 登录/付费/验证码页不绕过，非零退出并说明；
* 单素材上限 20GB，超出时写入 ``scope.note`` 余量；
* 结束用 ``acquire.register_and_verify`` 登记 ``downloaded`` 或 ``partial``。

验收试跑：同时设置 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与
``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时，只发不超过该数量的请求，产出写入该目录，
不写正式目录，不登记 CodeHub。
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
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup
from curl_cffi import requests

from ..acquire import register_and_verify
from ..download import sha256_file
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-0d908c37e39c'
SOURCE_URL = 'https://ilpa.org/industry-guidance/templates-standards-model-documents/'
DEFAULT_ROOT = Path('F:/CodeYun/materials/m2610skilldependency/staging/public-documents-20261021/sd-0d908c37e39c')
MANIFEST_REL = 'files/manifest.json'
STATE_REL = 'resume-state.json'
PAGES_REL = 'resume/pages'
GAP = (3.0, 5.0)
MAX_BYTES = 20 * 1024 ** 3
IMPERSONATE = 'chrome'
DOC_EXTS = {'.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.zip'}
DOC_RE = re.compile(r'\.(pdf|docx?|xlsx?|pptx?|zip)$', re.I)
FILE_HOSTS = {'ilpa.org', 'www.ilpa.org', 'go.ilpa.org'}
RESOURCE_HOSTS = {'ilpa.org', 'www.ilpa.org'}
RESOURCE_PREFIXES = ('/resource/', '/resources-tools/resource-library/')
INCLUDE_TEXT = re.compile(
    r'template|overview|definition|guidance|guide|redline|sample|capital|distribution|ddq|'
    r'due-diligence|diversity|portfolio|reporting|performance|methodology|questionnaire|'
    r'subscription|partnership|nda|non-disclosure|cover-letter|example|mapping|best-practice|'
    r'combined-overview', re.I)
EXCLUDE_TEXT = re.compile(
    r'webcast|video|podcast|event|conference|session|jumpstart|q\+a|deep-dive|walkthrough|'
    r'endorse|endorsement|faq|interest|about-the-template', re.I)

CATEGORY_PAGES = (
    'https://ilpa.org/industry-guidance/templates-standards-model-documents/ilpa-templates-hub/',
    'https://ilpa.org/industry-guidance/templates-standards-model-documents/ilpa-templates-hub/ilpa-reporting-template/',
    'https://ilpa.org/industry-guidance/templates-standards-model-documents/ilpa-templates-hub/ilpa-performance-template/',
    'https://ilpa.org/industry-guidance/templates-standards-model-documents/ilpa-templates-hub/ilpa-capital-call-distribution-template/',
    'https://ilpa.org/industry-guidance/templates-standards-model-documents/ilpa-templates-hub/ilpa-portfolio-company-template/',
    'https://ilpa.org/industry-guidance/templates-standards-model-documents/due-diligence-questionnaire-and-diversity-metrics-template/',
    'https://ilpa.org/industry-guidance/templates-standards-model-documents/model-limited-partnership-agreement/',
    'https://ilpa.org/industry-guidance/templates-standards-model-documents/model-non-disclosure-agreement/',
    'https://ilpa.org/industry-guidance/templates-standards-model-documents/model-subscription-agreement/',
)
DDQ_RESOURCE_PAGE = 'https://ilpa.org/resources-tools/resource-library/due-diligence-questionnaire/'
SEEDS = (DDQ_RESOURCE_PAGE, *CATEGORY_PAGES)


class Stop(Exception):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _wj(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


def _rj(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return default


def _host(url: str) -> str:
    return (urlsplit(url).hostname or '').lower()


def _path(url: str) -> str:
    return urlsplit(url).path or ''


def _is_file(url: str) -> bool:
    return _host(url) in FILE_HOSTS and bool(DOC_RE.search(_path(url)))


def _is_go(url: str) -> bool:
    return _host(url) == 'go.ilpa.org'


def _is_resource(url: str) -> bool:
    if _host(url) not in RESOURCE_HOSTS:
        return False
    path = _path(url)
    if path.rstrip('/') in ('/resource', '/resources-tools/resource-library'):
        return False
    return any(path.startswith(prefix) for prefix in RESOURCE_PREFIXES)


def _clean_name(name: str) -> str:
    name = unquote(name or '')
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .')
    return name[:160] or 'attachment'


def _page_links(html: bytes, page_url: str) -> tuple[list[dict[str, str]], list[str]]:
    soup = BeautifulSoup(html, 'html.parser')
    files: list[dict[str, str]] = []
    resources: list[str] = []
    seen_files: set[str] = set()
    seen_res: set[str] = set()
    for a in soup.select('a[href]'):
        href = (a.get('href') or '').strip()
        if not href:
            continue
        url = urljoin(page_url, href)
        text = a.get_text(' ', strip=True)
        if _is_file(url) or _is_go(url):
            if url not in seen_files:
                seen_files.add(url)
                files.append({'url': url, 'text': text})
        elif _is_resource(url) and url not in seen_res:
            blob = f'{text} {url}'
            if INCLUDE_TEXT.search(blob) and not EXCLUDE_TEXT.search(blob):
                seen_res.add(url)
                resources.append(url)
    return files, resources


class Crawler:
    def __init__(self, root: Path, *, max_bytes: int = MAX_BYTES, trial: int | None = None, registry=None):
        self.root = Path(root)
        self.max_bytes = int(max_bytes)
        self.trial = trial
        self.registry = registry
        self.requests = 0
        self.last = 0.0
        self.state_path = self.root / STATE_REL
        self.manifest_path = self.root / MANIFEST_REL
        self.state = _rj(self.state_path, {}) or {}
        self.state.setdefault('pages', {})
        self.state.setdefault('files', {})
        self.state.setdefault('failed', {})
        self.state.setdefault('skipped', {})
        self.manifest = _rj(self.manifest_path, {}) or {
            'material_id': MATERIAL_ID, 'source_url': SOURCE_URL, 'files': {}}
        self.manifest.setdefault('files', {})
        self.base_bytes, self.known_urls, self.first_pages, self.base_count = self._first_round()
        self.used_bytes = self.base_bytes + sum(e.get('size_bytes', 0) for e in self.manifest['files'].values())
        self.saved = 0
        self.stopped: str | None = None

    def _first_round(self) -> tuple[int, set[str], dict[str, str], int]:
        first = _rj(self.root / 'state.json', {}) or {}
        parts = first.get('parts') or {}
        urls: set[str] = set()
        pages: dict[str, str] = {}
        total = count = 0
        for entry in parts.values():
            if not entry.get('verified'):
                continue
            if entry.get('format') != 'html':
                count += 1
                total += int(entry.get('bytes') or 0)
            if entry.get('url'):
                urls.add(entry['url'])
                if entry.get('format') == 'html' and entry.get('path'):
                    pages[entry['url']] = entry['path']
        return total, urls, pages, count

    def _save(self) -> None:
        _wj(self.state_path, self.state)
        self.manifest['file_count'] = len(self.manifest['files'])
        self.manifest['payload_bytes'] = sum(e.get('size_bytes', 0) for e in self.manifest['files'].values())
        self.manifest['updated_at'] = now()
        _wj(self.manifest_path, self.manifest)

    def _request(self, url: str, *, expect_body: bool = True):
        if self.trial is not None and self.requests >= self.trial:
            raise Stop(f'已达到试跑请求上限 {self.trial}', 0)
        if self.requests:
            wait = random.uniform(*GAP) - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
        self.requests += 1
        self.last = time.time()
        try:
            resp = requests.get(url, impersonate=IMPERSONATE, timeout=60, allow_redirects=True)
        except Exception as exc:  # noqa: BLE001
            raise Stop(f'网络错误 {type(exc).__name__}: {exc}', 1) from exc
        body = resp.content
        reason = throttle_reason(resp.status_code, body, expect_body=expect_body)
        if reason:
            if self.registry is not None:
                try:
                    trip(self.registry, resp.url or url, reason)
                except Exception:  # noqa: BLE001
                    pass
            raise Stop(f'站点限流熔断 {reason}：{url}', 2)
        if resp.status_code in (401, 402):
            raise Stop(f'HTTP {resp.status_code}，需要登录/付费：{url}', 3)
        low = body[:65536].decode('utf-8', errors='ignore').lower()
        if 'just a moment' in low or 'cf-chl-' in low:
            raise Stop(f'Cloudflare 验证页，未绕过：{url}', 3)
        if resp.status_code >= 400:
            raise Stop(f'HTTP {resp.status_code}：{url}', 1)
        return resp

    def _page(self, url: str) -> bytes:
        first = self.first_pages.get(url)
        if first and (self.root / first).is_file():
            return (self.root / first).read_bytes()
        cached = self.state['pages'].get(url)
        if cached:
            path = self.root / cached.get('path', '')
            if path.is_file():
                return path.read_bytes()
        resp = self._request(url, expect_body=True)
        body = resp.content
        if self.trial is None:
            digest = hashlib.sha256(url.encode('utf-8')).hexdigest()[:16]
            rel = f'{PAGES_REL}/{digest}.html'
            target = self.root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
            self.state['pages'][url] = {'path': rel, 'sha256': hashlib.sha256(body).hexdigest(),
                                        'size_bytes': len(body), 'at': now()}
            self._save()
        return body

    def _existing(self, url: str) -> bool:
        if url in self.known_urls or url in self.manifest['files']:
            return True
        entry = self.state['files'].get(url)
        if entry and (self.root / entry.get('path', '')).is_file():
            return True
        return False

    def _file(self, item: dict[str, str], *, page: str) -> bool:
        url = item['url']
        if self._existing(url):
            self.state['skipped'][url] = {'reason': '首轮或此前已取', 'at': now()}
            return False
        resp = self._request(url, expect_body=False)
        body = resp.content
        final = resp.url or url
        if final in self.known_urls or final in self.manifest['files']:
            self.state['skipped'][url] = {'reason': f'重定向到已取文件 {final}', 'at': now()}
            self._save()
            return False
        suffix = Path(urlsplit(final).path).suffix.lower()
        if suffix not in DOC_EXTS:
            final_suffix = Path(urlsplit(url).path).suffix.lower()
            suffix = final_suffix if final_suffix in DOC_EXTS else '.bin'
        ok = (body[:4] == b'%PDF') if suffix == '.pdf' else (
            body[:2] == b'PK' if suffix in {'.docx', '.xlsx', '.pptx', '.zip'} else bool(body))
        if not body or not ok:
            self.state['failed'][url] = {'reason': f'不是有效 {suffix} 文件（{len(body)} 字节）',
                                         'content_type': resp.headers.get('content-type'), 'at': now()}
            self._save()
            return False
        if self.used_bytes + len(body) > self.max_bytes:
            self.state['failed'][url] = {'reason': '超过单素材 20GB 上限', 'bytes': len(body), 'at': now()}
            self._save()
            raise Stop(f'超过单素材上限 {self.max_bytes} 字节，剩余文件未取', 0)
        name = Path(unquote(urlsplit(final).path)).name or Path(unquote(urlsplit(url).path)).name
        name = _clean_name(name)
        if not Path(name).suffix:
            name += suffix
        rel = f'files/{name}'
        target = self.root / rel
        if target.is_file() and target.stat().st_size == len(body):
            digest = hashlib.sha256(body).hexdigest()
            if sha256_file(target) == digest:
                self.manifest['files'][url] = {'path': rel, 'source_url': url, 'final_url': final,
                                               'size_bytes': len(body), 'sha256': digest,
                                               'fetched_at': now(), 'page': page}
                self._save()
                return False
        if target.is_file():
            rel = f'files/{Path(name).stem}-{hashlib.sha256(body).hexdigest()[:8]}{Path(name).suffix}'
            target = self.root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + '.part')
        tmp.write_bytes(body)
        os.replace(tmp, target)
        digest = hashlib.sha256(body).hexdigest()
        self.manifest['files'][url] = {'path': rel, 'source_url': url, 'final_url': final,
                                       'size_bytes': len(body), 'sha256': digest,
                                       'fetched_at': now(), 'page': page}
        self.state['files'][url] = {'path': rel, 'size_bytes': len(body), 'sha256': digest, 'at': now()}
        self.used_bytes += len(body)
        self.saved += 1
        self._save()
        print(f'[{self.saved}] {len(body)} B {final}', flush=True)
        return True

    def _crawl_page(self, url: str) -> list[str]:
        body = self._page(url)
        files, resources = _page_links(body, url)
        for item in files:
            try:
                self._file(item, page=url)
            except Stop as exc:
                if exc.code in (0, 2, 3):
                    raise
                self.state['failed'][item['url']] = {'reason': str(exc), 'at': now()}
                self._save()
        return resources

    def run(self, seeds: tuple[str, ...] = SEEDS) -> None:
        if self.registry is not None:
            assert_open(self.registry, SOURCE_URL)
        resource_queue: list[str] = []
        for url in seeds:
            try:
                resource_queue.extend(self._crawl_page(url))
            except Stop as exc:
                if exc.code in (2, 3):
                    raise
                self.stopped = str(exc)
                break
            if self.trial is not None and self.requests >= self.trial:
                self.stopped = f'达到试跑请求上限 {self.trial}'
                break
        seen: set[str] = set(seeds)
        for url in resource_queue:
            if url in seen:
                continue
            seen.add(url)
            if self.trial is not None and self.requests >= self.trial:
                self.stopped = f'达到试跑请求上限 {self.trial}'
                break
            try:
                self._crawl_page(url)
            except Stop as exc:
                if exc.code in (2, 3):
                    raise
                self.stopped = str(exc)
                break
        self.state['status'] = 'done' if not self.stopped and not self.state['failed'] else 'partial'
        if self.stopped:
            self.state['stopped_reason'] = self.stopped
        self._save()

    def record(self) -> dict[str, Any]:
        files = self.manifest['files']
        new_count = len(files)
        total_count = self.base_count + new_count
        total_bytes = self.base_bytes + sum(e.get('size_bytes', 0) for e in files.values())
        complete = (not self.stopped and not self.state['failed']
                    and bool(files) and self.used_bytes < self.max_bytes)
        note = (f'ILPA 模板与示范文件续采：本轮新增 {new_count} 份，累计 {total_count} 份、{total_bytes} 字节；'
                f'覆盖 Templates Hub（Reporting/Performance/Capital Call & Distribution/Portfolio Company）、'
                f'DDQ 与 LPA/NDA/认购协议资源页附件；跳过首轮已取 {len(self.state["skipped"])} 项')
        if self.stopped:
            note += f'；停止：{self.stopped}'
        if self.state['failed']:
            note += f'；{len(self.state["failed"])} 项失败（明细见本地 {STATE_REL}）'
        if self.used_bytes >= self.max_bytes:
            note += '；单素材上限 20GB，剩余文件未取'
        note = note[:2000]
        return {
            'device_id': self.registry.device_id,
            'device_name': self.registry.device_name,
            'status': 'downloaded' if complete else 'partial',
            'availability': 'windows_local',
            'source_url': SOURCE_URL,
            'path': str(self.root),
            'size_bytes': total_bytes,
            'finished_at': now(),
            'manifest_path': str(self.manifest_path),
            'manifest_sha256': sha256_file(self.manifest_path) if self.manifest_path.is_file() else None,
            'scope': {'items': total_count, 'note': note},
        }

    def register(self) -> dict[str, Any]:
        return register_and_verify(self.registry, MATERIAL_ID, self.record())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='python -m backend.core.skilldep_materials.sites.sd_0d908c37e39c',
        description='ILPA 模板与示范文件（sd-0d908c37e39c）续采')
    parser.add_argument('--root', type=Path, default=DEFAULT_ROOT, help='首轮 out_dir（默认沿用）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='单素材字节上限，默认 20GB')
    args = parser.parse_args(argv)

    trial_n = os.environ.get('SKILLDEP_RESUME_TRIAL')
    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    is_trial = bool(trial_n and trial_dir)
    root = Path(trial_dir) if is_trial else Path(args.root)
    crawler = Crawler(root, max_bytes=args.max_bytes,
                      trial=int(trial_n) if is_trial else None, registry=None)

    if is_trial:
        try:
            crawler.run()
        except Stop as exc:
            crawler.stopped = str(exc)
            crawler.state['stopped_reason'] = crawler.stopped
            crawler._save()
            if exc.code in (2, 3):
                print(json.dumps({'error': str(exc)}, ensure_ascii=False))
                return exc.code
        files = [f for f in root.rglob('*') if f.is_file() and f.name != STATE_REL]
        print(json.dumps({'trial': True, 'requests': crawler.requests, 'saved': crawler.saved,
                          'files': len(files), 'bytes': crawler.used_bytes}, ensure_ascii=False))
        return 0 if crawler.saved or files else 1

    try:
        from ..codehub import CodeHubSkillDep
        registry = CodeHubSkillDep()
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({'error': f'CodeHub 连接失败：{type(exc).__name__}: {exc}'}, ensure_ascii=False))
        return 1
    crawler.registry = registry
    try:
        crawler.run()
    except SiteBlocked as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False))
        return 2
    except Stop as exc:
        crawler.stopped = str(exc)
        crawler.state['stopped_reason'] = crawler.stopped
        crawler._save()
        if exc.code in (2, 3):
            print(json.dumps({'error': str(exc)}, ensure_ascii=False))
            return exc.code
    try:
        result = crawler.register()
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({'register_error': f'{type(exc).__name__}: {exc}'}, ensure_ascii=False))
        return 1
    print(json.dumps({'registered': result.get('registered'), 'error': result.get('register_error'),
                      'requests': crawler.requests, 'saved': crawler.saved,
                      'status': crawler.record()['status']}, ensure_ascii=False))
    return 0 if result.get('registered') else 1


if __name__ == '__main__':
    raise SystemExit(main())
