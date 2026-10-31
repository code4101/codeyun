"""Resume the public Steamworks store-review documentation crawl."""
from __future__ import annotations

import hashlib
import json
import os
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
from ..page_set import ATTACHMENT_EXTS
from ..site_guard import trip

MID = 'sd-75b5b566dbd0'
ENTRY = 'https://partner.steamgames.com/doc/store/review_process'
PREFIX = '/doc/store/'
ROOT = Path('F:/data/m2610skilldep/游戏/其他游戏/Steamworks 商店上架与审核文档_sd-75b5b566dbd0/originals/sd-75b5b566dbd0')
GAP = (10, 15)  # Same as the first-round crawler; never accelerate requests.
CAP_BYTES = 20 * 1024 ** 3
THROTTLE_TEXT = ('访问过于频繁', '请求过于频繁', '操作过于频繁', '限制访问', 'too many requests', 'rate limit')
LOGIN_TEXT = ('sign in to steam', 'log in to steam', 'steam login', '登录 steam', '登录steam')
CAPTCHA_TEXT = ('captcha', '验证码', 'human verification', '人机验证')


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def read_manifest(path: Path) -> dict:
    if not path.exists():
        return {'material_id': MID, 'files': {}}
    return json.loads(path.read_text(encoding='utf-8'))


def run() -> int:
    trial = os.environ.get('SKILLDEP_RESUME_TRIAL')
    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if bool(trial) != bool(trial_dir):
        print('试跑必须同时设置 SKILLDEP_RESUME_TRIAL 与 SKILLDEP_RESUME_TRIAL_DIR', file=sys.stderr)
        return 2
    out = Path(trial_dir) if trial else ROOT
    out.mkdir(parents=True, exist_ok=True)
    manifest_path = out / 'manifest.json'
    manifest = read_manifest(manifest_path)
    files = manifest.setdefault('files', {})
    # Source scope was entry plus the first 40 links; remaining pages are discovered
    # afresh and already acquired URLs are skipped by the existing first-round manifest.
    session = requests.Session()
    session.headers.update({'User-Agent': 'Mozilla/5.0 (compatible; SkillDep public documentation crawler)'})
    request_count = 0
    trial_limit = int(trial) if trial else None
    last_request = 0.0

    def get(url: str):
        nonlocal request_count, last_request
        if trial_limit is not None and request_count >= trial_limit:
            raise StopIteration
        if request_count:
            time.sleep(max(0, last_request + __import__('random').uniform(*GAP) - time.monotonic()))
        response = session.get(url, timeout=60)
        request_count += 1
        last_request = time.monotonic()
        body = response.content
        low = body[:65536].decode('utf-8', errors='ignore').lower()
        if response.status_code in (403, 412, 429) or any(t in low for t in THROTTLE_TEXT):
            trip(CodeHubSkillDep(), url, f'HTTP {response.status_code} / 限流文案')
            raise RuntimeError(f'站点限流，已熔断并停止：HTTP {response.status_code} {url}')
        if any(t in low for t in CAPTCHA_TEXT):
            raise PermissionError(f'检测到验证码/人机验证，停止且不绕过：{url}')
        if response.status_code in (401,):
            raise PermissionError(f'页面需要登录，停止且不绕过：{url}')
        response.raise_for_status()
        if any(t in low for t in LOGIN_TEXT) and ('password' in low or 'login' in low or 'signin' in low):
            raise PermissionError(f'检测到登录页，停止且不绕过：{url}')
        if not body.strip():
            raise RuntimeError(f'空响应，停止：{url}')
        if 'html' in response.headers.get('Content-Type', '').lower() or body.lstrip().lower().startswith((b'<!doctype html', b'<html')):
            soup = BeautifulSoup(body, 'html.parser')
            title = (soup.title.get_text(' ', strip=True) if soup.title else '').strip().lower()
            text = soup.get_text(' ', strip=True)
            if not text.strip() or any(marker in title for marker in ('404', 'not found', 'access denied', 'error')):
                raise RuntimeError(f'收到错误页或无正文 HTML，停止：{url}')
        return response

    try:
        page = get(ENTRY)
        soup = BeautifulSoup(page.content, 'html.parser')
        seen, links, attachments = set(), [], []
        host = urlsplit(page.url).netloc
        for a in soup.select('a[href]'):
            url = urljoin(page.url, a['href'].strip()).split('#', 1)[0]
            parts = urlsplit(url)
            if parts.scheme in ('http', 'https') and url not in seen and parts.path.lower().endswith(ATTACHMENT_EXTS):
                seen.add(url)
                attachments.append((url, a.get_text(' ', strip=True), 'att'))
            elif parts.scheme in ('http', 'https') and parts.netloc == host and parts.path.startswith(PREFIX) and url != ENTRY and url not in seen:
                seen.add(url)
                links.append((url, a.get_text(' ', strip=True), 'page'))
        if trial:
            # Trial output must contain target HTML as well as a valid manifest; the
            # formal directory already has the entry page from the first round.
            target = out / 'files' / 'entry.html'
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(page.content)
            files[ENTRY] = {'path': 'files/entry.html', 'source_url': ENTRY,
                            'size_bytes': len(page.content),
                            'sha256': hashlib.sha256(page.content).hexdigest(),
                            'content_type': page.headers.get('Content-Type', ''), 'fetched_at': now(), 'kind': 'page'}
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding='utf-8')
        # The entry itself is already present in the source manifest. Use stable URL keys
        # for pages so repeated queue runs resume without overwriting verified content.
        candidates = [item for item in [*attachments, *links] if item[0] not in files]
        if trial_limit is not None:
            candidates = candidates[:max(0, trial_limit - request_count)]
        for index, (url, link_title, kind) in enumerate(candidates, 1):
            try:
                response = get(url)
            except StopIteration:
                break
            body = response.content
            if len(body) + sum(int(e.get('size_bytes', 0)) for e in files.values()) > CAP_BYTES:
                break
            name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', unquote(urlsplit(url).path.rsplit('/', 1)[-1])).strip(' .') or f'page-{index}'
            if kind == 'page' and not name.lower().endswith(('.html', '.htm')):
                name += '.html'
            rel = f'files/{"att" if kind == "att" else "pages"}/resume_{index:03d}_{name}'
            target = out / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
            files[url] = {'path': rel, 'source_url': url, 'size_bytes': len(body),
                          'sha256': hashlib.sha256(body).hexdigest(), 'content_type': response.headers.get('Content-Type', ''),
                          'fetched_at': now(), 'kind': kind, 'link_title': link_title}
            manifest.update(file_count=len(files), payload_bytes=sum(int(e.get('size_bytes', 0)) for e in files.values()), updated_at=now())
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding='utf-8')
        manifest.update(file_count=len(files), payload_bytes=sum(int(e.get('size_bytes', 0)) for e in files.values()), updated_at=now())
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding='utf-8')
        if trial:
            print(json.dumps({'trial': True, 'requests': request_count, 'files': len(files), 'manifest': str(manifest_path)}, ensure_ascii=False))
            return 0 if any(int(e.get('size_bytes', 0)) for e in files.values()) else 1
        used = int(manifest['payload_bytes'])
        prior_bytes = 5_099_254
        remaining = max(0, CAP_BYTES - max(prior_bytes, used))
        note = (f'Steamworks 商店上架与审核文档：同前缀页面 64 个；首轮已采入口及前 40 个，续采余下页面，'
                f'已落盘 {used} 字节；单素材 20GB 上限，当前余量 {remaining} 字节。')
        registry = CodeHubSkillDep()
        record = {'device_id': registry.device_id, 'device_name': registry.device_name, 'status': 'partial',
                  'availability': 'windows_local', 'source_url': ENTRY, 'path': out.as_posix(), 'size_bytes': used,
                  'manifest_path': manifest_path.as_posix(),
                  'manifest_sha256': hashlib.sha256(manifest_path.read_bytes()).hexdigest(), 'finished_at': now(),
                  'scope': {'items': len(files), 'note': note}}
        result = register_and_verify(registry, MID, record)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get('registered') else 1
    except PermissionError as exc:
        print(str(exc), file=sys.stderr)
        return 3
    except Exception as exc:
        print(f'{type(exc).__name__}: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(run())
