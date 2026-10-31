"""Resumable crawl of PBC annual statistics pages and their linked data files.

Scope is restricted to the official 2015–2026 annual-statistics tree
``/diaochatongjisi/116219/116319/``. Requests are serial at the original 10–20 s
interval. A throttle trips the shared site breaker and stops; challenge/login pages
stop without bypass. ``SKILLDEP_RESUME_TRIAL`` redirects all output and disables
registration while strictly limiting HTTP requests.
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
from urllib.parse import urldefrag, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..codehub import CodeHubSkillDep
from ..download import USER_AGENT, sha256_file
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-e52fcd896b79'
ENTRY = 'https://www.pbc.gov.cn/diaochatongjisi/116219/index.html'
TREE_PREFIX = '/diaochatongjisi/116219/116319/'
ORIGINALS = Path('F:/data/m2610skilldep/数据分析/金融/人民银行调查统计司 年度统计数据_sd-e52fcd896b79/originals/sd-e52fcd896b79')
OLD_MANIFEST = ORIGINALS / 'manifest.json'
CAP = 20 * 1024 ** 3
BLOCK_TEXTS = ('访问过于频繁', '请求过于频繁', '操作过于频繁', '限制访问', 'rate limit exceeded')
CHALLENGE_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证', '登录后继续', '请先登录')
FILE_RE = re.compile(r'\.(?:xlsx?|xlsm|pdf|csv|zip|docx?|pptx?|ofd)$', re.I)


class Stop(RuntimeError):
    def __init__(self, message: str, code: int):
        super().__init__(message)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, path)


def safe_name(url: str, suffix: str) -> str:
    stem = Path(urlsplit(url).path).stem or 'page'
    stem = re.sub(r'[^\w.-]+', '_', stem, flags=re.UNICODE)[:100]
    return f'{stem}-{hashlib.sha256(url.encode()).hexdigest()[:12]}{suffix}'


def main() -> int:
    trial_value, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    trial = trial_value is not None and bool(trial_dir)
    limit = int(trial_value) if trial else None
    if limit is not None and limit < 0:
        print('SKILLDEP_RESUME_TRIAL 必须为非负整数', file=sys.stderr)
        return 2
    out = Path(trial_dir) if trial else ORIGINALS
    out.mkdir(parents=True, exist_ok=True)
    registry = None if trial else CodeHubSkillDep()
    manifest_path = out / 'manifest.json'
    manifest = {'material_id': MATERIAL_ID, 'files': {}}
    if not trial and OLD_MANIFEST.is_file():
        old = json.loads(OLD_MANIFEST.read_text(encoding='utf-8'))
        if old.get('material_id') != MATERIAL_ID:
            raise ValueError('首轮 manifest material_id 不符')
        manifest = old
    files = manifest.setdefault('files', {})
    # Only adopt complete, hash-verified original entries; malformed/missing files fail closed.
    if not trial:
        for entry in files.values():
            target = out / entry['path']
            if not target.is_file() or target.stat().st_size != int(entry['size_bytes']) or sha256_file(target) != entry['sha256']:
                raise ValueError(f'首轮文件未通过大小/SHA-256 校验：{target}')
    used = sum(int(e.get('size_bytes', 0)) for e in files.values())
    session = requests.Session()
    session.headers.update({'User-Agent': USER_AGENT})
    pending = [ENTRY]
    seen: set[str] = set()
    request_count = 0
    requested = False
    stopped = None
    rows = []

    def fetch(url: str) -> bytes:
        nonlocal requested, request_count
        if limit is not None and request_count >= limit:
            raise Stop(f'验收试跑请求上限 {limit} 已用尽', 5)
        if requested:
            time.sleep(random.uniform(10, 20))
        requested = True
        request_count += 1
        response = session.get(url, timeout=60)
        body = response.content
        reason = throttle_reason(response.status_code, body)
        head = body[:65536].decode('utf-8', errors='ignore')
        if reason is None and (hit := next((t for t in BLOCK_TEXTS if t in head), None)):
            reason = f'正文含限流文案“{hit}”'
        if reason:
            if registry is not None:
                trip(registry, url, reason)
            raise Stop(f'{reason}；已熔断并停止：{url}', 2)
        if response.status_code in (401, 402, 407):
            raise Stop(f'需要登录/付费，停止：HTTP {response.status_code} {url}', 3)
        response.raise_for_status()
        lower_head = head.lower()
        if hit := next((t for t in CHALLENGE_TEXTS if t.lower() in lower_head), None):
            raise Stop(f'发现登录/验证码提示“{hit}”，未绕过：{url}', 3)
        return body

    try:
        if registry is not None:
            assert_open(registry, ENTRY)
        while pending:
            url = pending.pop(0)
            url = urldefrag(url)[0]
            parsed_url = urlsplit(url)
            is_official = parsed_url.scheme == 'https' and parsed_url.netloc in ('www.pbc.gov.cn', 'pbc.gov.cn')
            is_scoped_page = parsed_url.path.startswith(TREE_PREFIX) or url == ENTRY
            is_linked_file = bool(FILE_RE.search(parsed_url.path)) and is_official and url != ENTRY
            if url in seen:
                continue
            seen.add(url)
            if not (is_official and (is_scoped_page or is_linked_file)):
                continue
            if url in {e.get('source_url') for e in files.values()}:
                continue
            body = fetch(url)
            suffix = Path(urlsplit(url).path).suffix.lower()
            is_page = not FILE_RE.search(urlsplit(url).path)
            if is_page:
                text_head = body[:4096].lower()
                if b'<html' not in text_head and b'<!doctype' not in text_head:
                    raise Stop(f'目标页面不是 HTML，停止：{url}', 4)
                soup = BeautifulSoup(body, 'html.parser')
                page_text = soup.get_text(' ', strip=True)
                if not page_text or not any(k in page_text for k in ('统计数据', '统计表', '金融', '货币')):
                    raise Stop(f'页面不是可识别的目标统计数据内容，停止：{url}', 4)
                content = soup.select_one('.TRS_Editor, #zoom, .article-content, .content, #content') or soup.body or soup
                title = soup.title.get_text(' ', strip=True) if soup.title else url
                raw = body
                txt = f'标题：{title}\n原文：{url}\n\n{content.get_text(chr(10), strip=True)}\n'.encode('utf-8')
                entries = [(f'p:{url}', safe_name(url, '.html'), raw, 'page'),
                           (f't:{url}', safe_name(url, '.txt'), txt, 'text')]
                for a in soup.select('a[href]'):
                    target = urldefrag(urljoin(url, a.get('href', '').strip()))[0]
                    parsed = urlsplit(target)
                    target_official = parsed.scheme == 'https' and parsed.netloc in ('www.pbc.gov.cn', 'pbc.gov.cn')
                    if target_official and parsed.path.startswith(TREE_PREFIX):
                        pending.append(target)
                    elif url != ENTRY and target_official and FILE_RE.search(parsed.path):
                        # Attachment URLs often live in /eportal/fileDir/, outside the annual-pages path.
                        pending.append(target)
            else:
                if not FILE_RE.search(urlsplit(url).path):
                    continue
                entries = [(f'a:{url}', safe_name(url, suffix or '.bin'), body, 'attachment')]
            new_size = sum(len(payload) for _, _, payload, _ in entries)
            if used + new_size > CAP:
                stopped = f'达到单素材20GiB上限；当前累计 {used} 字节，未保存本批 {new_size} 字节，余量 {max(0, CAP-used)} 字节；待续采队列重跑。'
                break
            for key, name, payload, kind in entries:
                rel = f'files/{"pages" if kind != "attachment" else "attachments"}/{name}'
                target = out / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(payload)
                entry = {'path': rel, 'source_url': url, 'size_bytes': len(payload),
                         'sha256': hashlib.sha256(payload).hexdigest(), 'fetched_at': now(), 'kind': kind}
                files[key] = entry
                used += len(payload)
                rows.append({'url': url, 'kind': kind, 'bytes': len(payload), 'path': rel})
            manifest.update(file_count=len(files), payload_bytes=used, updated_at=now())
            write_json(manifest_path, manifest)
            write_json(out / 'listing.json', rows)
            print(f'[{request_count}] {url}', flush=True)
    except Stop as exc:
        stopped = str(exc)
        print(stopped, file=sys.stderr, flush=True)
        stop_code = exc.code
    except SiteBlocked as exc:
        stopped = str(exc)
        stop_code = 3
    except Exception as exc:
        stopped = f'{type(exc).__name__}: {exc}'
        stop_code = 1
        print(stopped, file=sys.stderr, flush=True)
    else:
        stop_code = 0

    note = ('续采调查统计司统计数据区2015–2026年度栏目页、子栏目/分页及其官方表格与报告附件；首轮已校验复用493857字节、跳过不重复请求。' 
            f'本轮累计 {used} 字节（含复用）；20GiB 上限余量 {max(0, CAP-used)} 字节。'
            + (f'未完成原因/余量：{stopped}' if stopped else '仍需验收栏目列表/分页是否已穷尽，故保持partial。'))
    state = {'status': 'partial', 'requests': request_count, 'size_bytes': used, 'stopped_reason': stopped,
             'scope_note': note, 'updated_at': now()}
    write_json(out / 'state.json', state)
    if registry is not None:
        record = {'device_id': registry.device_id, 'device_name': registry.device_name, 'status': 'partial',
                  'availability': 'windows_local', 'source_url': ENTRY, 'path': out.as_posix(),
                  'size_bytes': used, 'manifest_path': manifest_path.as_posix(),
                  'manifest_sha256': sha256_file(manifest_path), 'finished_at': now(),
                  'scope': {'items': len(files), 'note': note}}
        verified = register_and_verify(registry, MATERIAL_ID, record)
        write_json(out / 'registration.json', verified)
        if not verified.get('registered'):
            print(json.dumps(verified, ensure_ascii=False), file=sys.stderr)
            return 6
    print(json.dumps(state, ensure_ascii=False))
    return stop_code


if __name__ == '__main__':
    raise SystemExit(main())
