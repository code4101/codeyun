"""Resumable public-PDF crawl for the Bank of China wealth-product list.

The first round already archived the list pages and a capped sample of PDFs in
the originals directory. This continuation reuses those pages and files, then
walks only the uncovered links, serially at the first-round 10-16 second pace.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..codehub import CodeHubSkillDep
from ..progress import ProgressReporter
from ..site_guard import assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-453687512ca8'
SOURCE = 'https://www.boc.cn/fimarkets/bocwm/fp83/'
OUT = Path('F:/data/m2610skilldep/金融/财富管理/中银理财产品说明书列表_sd-453687512ca8/originals/sd-453687512ca8')
CAP = 20 * 1024 ** 3
GAP = (10, 16)
THROTTLE_TEXT = ('访问过于频繁', '请求过于频繁', '操作过于频繁', '限制访问', '限流',
                 'api rate limit exceeded', 'secondary rate limit', 'rate limit exceeded',
                 'abuse detection mechanism')
AUTH_TEXT = ('验证码', 'captcha', '登录后查看', '请登录', '付费后查看', '安全验证', '人机验证')


class Stop(RuntimeError):
    pass


class NeedsAccess(RuntimeError):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def main() -> int:
    trial = os.environ.get('SKILLDEP_RESUME_TRIAL') is not None and bool(os.environ.get('SKILLDEP_RESUME_TRIAL_DIR'))
    out = Path(os.environ['SKILLDEP_RESUME_TRIAL_DIR']) if trial else OUT
    request_limit = int(os.environ['SKILLDEP_RESUME_TRIAL']) if trial else None
    if request_limit is not None and request_limit < 0:
        raise ValueError('SKILLDEP_RESUME_TRIAL 必须为非负整数')
    out.mkdir(parents=True, exist_ok=True)
    files_dir = out / 'files'
    files_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out / 'manifest.json'
    manifest = _read_manifest(manifest_path)
    entries = manifest.setdefault('files', {})
    used = sum(int(e.get('size_bytes') or 0) for e in entries.values())
    if used > CAP:
        raise RuntimeError(f'首轮及现有文件已超过 20GB 上限：{used} 字节')

    hub = None if trial else CodeHubSkillDep()
    if hub:
        assert_open(hub, SOURCE)
    session = requests.Session()
    session.headers['User-Agent'] = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                                     '(KHTML, like Gecko) Chrome/130.0 Safari/537.36')
    last_request = 0.0
    request_count = 0
    downloaded = 0
    blocked_note = ''
    reporter = None

    def request(url: str, *, pdf: bool = False) -> requests.Response:
        nonlocal last_request, request_count
        if request_limit is not None and request_count >= request_limit:
            raise Stop(f'验收试跑请求上限 {request_limit} 已用尽')
        if last_request:
            time.sleep(max(0, last_request + random.uniform(*GAP) - time.time()))
        request_count += 1
        if hub and request_count % 50 == 1:
            assert_open(hub, url)
        try:
            resp = session.get(url, timeout=90)
        except requests.RequestException as exc:
            raise Stop(f'网络请求失败，停止以便续采：{type(exc).__name__}: {exc}') from exc
        last_request = time.time()
        reason = throttle_reason(resp.status_code, resp.content)
        if not reason and any(t.lower() in resp.text[:65536].lower() for t in THROTTLE_TEXT):
            reason = '正文含限流文案'
        if reason:
            rec = trip(hub, url, reason) if hub else {'site': 'boc', 'tripped': False, 'trial': True}
            raise Stop(f'限流 {reason}，已停止；熔断记录：{rec}')
        if resp.status_code in (401, 407) or any(t.lower() in resp.text[:65536].lower() for t in AUTH_TEXT):
            raise NeedsAccess(f'页面要求登录/付费/验证码或安全验证：{url}')
        resp.raise_for_status()
        if not pdf and ('html' not in (resp.headers.get('Content-Type') or '').lower()
                        and not resp.content.lstrip().lower().startswith((b'<!doctype', b'<html'))):
            raise Stop(f'列表响应不是 HTML，停止：{url}')
        return resp

    def save_manifest() -> None:
        manifest.update(file_count=len(entries), payload_bytes=sum(int(e.get('size_bytes') or 0) for e in entries.values()),
                        updated_at=now())
        tmp = manifest_path.with_name(manifest_path.name + '.tmp')
        tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, manifest_path)

    def cached_page(url: str) -> bytes | None:
        item = entries.get('p:' + url)
        if not item:
            return None
        path = out / item['path']
        if not path.is_file() or path.stat().st_size != item.get('size_bytes'):
            return None
        if hashlib.sha256(path.read_bytes()).hexdigest() != item.get('sha256'):
            raise RuntimeError(f'首轮页面校验失败，拒绝覆盖：{path}')
        return path.read_bytes()

    try:
        urls = [SOURCE, *(urljoin(SOURCE, f'index_{n}.html') for n in range(1, 31))]
        candidates: list[tuple[str, str, str]] = []
        for page_no, page_url in enumerate(urls):
            raw = cached_page(page_url)
            if raw is None:
                resp = request(page_url)
                raw = resp.content
                rel = f'files/pages/{page_no:04d}.html'
                target = out / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw)
                entries['p:' + page_url] = {'path': rel, 'source_url': page_url, 'size_bytes': len(raw),
                    'sha256': hashlib.sha256(raw).hexdigest(), 'content_type': resp.headers.get('Content-Type', ''),
                    'fetched_at': now(), 'kind': 'entry' if page_no == 0 else 'list'}
                save_manifest()
            soup = BeautifulSoup(raw, 'html.parser')
            visible = soup.get_text(' ', strip=True)
            if any(t.lower() in visible.lower() for t in AUTH_TEXT):
                raise NeedsAccess(f'列表出现登录/付费/验证码提示：{page_url}')
            for a in soup.select('a[href]'):
                href = a.get('href', '').strip()
                absolute = urljoin(page_url, href)
                if urlsplit(absolute).path.lower().endswith('.pdf'):
                    label = a.get('title') or a.get_text(' ', strip=True) or unquote(Path(urlsplit(absolute).path).stem)
                    candidates.append((absolute, label, page_url))
            if trial:
                # Queue acceptance convention: one list page followed by a few linked payloads.
                break
        unique = {}
        for candidate in candidates:
            unique.setdefault(candidate[0], candidate)
        if not unique:
            raise Stop('列表页未发现任何产品说明书 PDF 链接，拒绝将错误/空页面标记为完成')
        missing = [(u, title, page) for u, title, page in unique.values()
                   if not (entry := entries.get('a:' + u)) or not _verified(out, entry)]
        if trial and request_limit is not None:
            missing = missing[:max(0, request_limit - request_count)]
        if hub and missing:
            reporter = ProgressReporter(hub, MATERIAL_ID, out, source_url=SOURCE, baseline_bytes=used,
                                        announce=True)
            reporter.update(0)
        for url, label, page_url in missing:
            used = sum(int(e.get('size_bytes') or 0) for e in entries.values())
            remaining = CAP - used
            if remaining <= 0:
                blocked_note = f'达到单素材 20GB 上限；首轮及本次已取 {used} 字节，余量 0 字节；未取 {len(missing) - downloaded} 份。'
                break
            resp = request(url, pdf=True)
            body = resp.content
            if not body.startswith(b'%PDF-'):
                if any(t.lower() in body[:65536].decode('utf-8', 'ignore').lower() for t in AUTH_TEXT):
                    raise NeedsAccess(f'附件要求登录/付费/验证码：{url}')
                raise Stop(f'附件响应不是 PDF（疑似错误页），停止：{url}')
            if len(body) > remaining:
                blocked_note = (f'单素材 20GB 上限；当前累计 {used} 字节，余量 {remaining} 字节；'
                                f'下一文件 {len(body)} 字节及后续 {len(missing) - downloaded} 份未取。')
                break
            old = max((int(re.match(r'files/att/(\d+)_', e.get('path', '')).group(1))
                       for e in entries.values() if re.match(r'files/att/(\d+)_', e.get('path', ''))), default=0)
            filename = unquote(Path(urlsplit(url).path).name) or f'product-{old + 1}.pdf'
            rel = f'files/att/{old + 1:04d}_{filename}'
            target = out / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
            entries['a:' + url] = {'path': rel, 'source_url': url, 'size_bytes': len(body),
                'sha256': hashlib.sha256(body).hexdigest(), 'content_type': resp.headers.get('Content-Type', ''),
                'fetched_at': now(), 'page': page_url, 'text': label}
            downloaded += 1
            save_manifest()
            if reporter:
                reporter.update(sum(int(e.get('size_bytes') or 0) for e in entries.values()) - used)
            print(f'[{downloaded}] {len(body)} B {url}', flush=True)
    except NeedsAccess as exc:
        if reporter:
            reporter.close()
        print(f'NEEDS_ACCESS: {exc}', file=sys.stderr, flush=True)
        return 3
    except Stop as exc:
        if reporter:
            reporter.close()
        blocked_note = str(exc)
        print(f'STOP: {exc}', flush=True)
    if reporter:
        reporter.close()

    save_manifest()
    total_bytes = sum(int(e.get('size_bytes') or 0) for e in entries.values())
    actual_pdf_count = sum(1 for key in entries if key.startswith('a:'))
    complete = not blocked_note
    note = ('全部 30 个公开列表页及其中直接发布的产品说明书 PDF。' if complete else
            f'已遍历公开列表；{blocked_note}')
    if not complete and total_bytes < CAP:
        note += f'；单素材 20GB 余量 {CAP - total_bytes} 字节。'
    if not trial:
        assert hub is not None
        record = {'device_id': hub.device_id, 'device_name': hub.device_name,
                  'status': 'downloaded' if complete else 'partial', 'availability': 'windows_local',
                  'source_url': SOURCE, 'path': out.as_posix(), 'size_bytes': total_bytes,
                  'manifest_path': manifest_path.as_posix(),
                  'manifest_sha256': hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
                  'finished_at': now()}
        if not complete:
            record['scope'] = {'items': actual_pdf_count, 'note': note[:1000]}
        result = register_and_verify(hub, MATERIAL_ID, record)
        print(json.dumps({'registered': result.get('registered'), 'error': result.get('register_error'),
                          'read_back': result.get('remote_record')}, ensure_ascii=False), flush=True)
        if not result.get('registered'):
            return 1
    else:
        print(json.dumps({'trial': True, 'request_count': request_count, 'files': len(entries),
                          'pdfs': actual_pdf_count, 'bytes': total_bytes}, ensure_ascii=False), flush=True)
    return 0 if complete else 1


def _read_manifest(path: Path) -> dict:
    if not path.is_file():
        return {'material_id': MATERIAL_ID, 'files': {}}
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('material_id') != MATERIAL_ID or not isinstance(data.get('files'), dict):
        raise ValueError(f'素材 manifest 格式或 ID 不匹配：{path}')
    return data


def _verified(out: Path, entry: dict) -> bool:
    path = out / entry['path']
    return (path.is_file() and path.stat().st_size == int(entry.get('size_bytes') or -1)
            and hashlib.sha256(path.read_bytes()).hexdigest() == entry.get('sha256'))


if __name__ == '__main__':
    raise SystemExit(main())
