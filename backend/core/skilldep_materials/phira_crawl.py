"""Resume the public Phira chart listing and its public chart-file links."""
from __future__ import annotations

import hashlib
import json
import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests

from .acquire import register_and_verify
from .download import USER_AGENT, sha256_file
from .site_guard import assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-0f08214c29e9'
SOURCE = 'https://phira.5wyxi.com/chart?pageNum=1'
BASE = 'https://phira.5wyxi.com'
MAX_BYTES = 20 * 1024 ** 3
GAP = (10, 20)  # Same conservative serial request interval as listing_crawl.
TRIAL_ENV = 'SKILLDEP_RESUME_TRIAL'
THROTTLE_TEXTS = ('访问过于频繁', '请求过于频繁', '操作过于频繁', '限制访问',
                  'API rate limit exceeded', 'secondary rate limit', 'rate limit exceeded',
                  'too many requests', 'abuse detection mechanism')
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


class Crawler:
    def __init__(self, out: Path, trial: bool):
        self.out = out
        self.trial = trial
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': USER_AGENT, 'Accept': 'application/json'})
        self.session.trust_env = True
        self.count = 0
        self.last_request = 0.0
        self.limit = int(os.environ[TRIAL_ENV]) if trial else None
        self.manifest_path = out / 'manifest.json'
        self.manifest = json.loads(self.manifest_path.read_text(encoding='utf-8')) if self.manifest_path.is_file() else {
            'material_id': MATERIAL_ID, 'files': {}}
        self.used = sum(int(e.get('size_bytes', 0)) for e in self.manifest['files'].values())

    def request(self, url: str) -> requests.Response:
        if self.limit is not None and self.count >= self.limit:
            raise StopIteration('验收试跑请求数上限已用尽')
        if self.count:
            time.sleep(max(0, self.last_request + random.uniform(*GAP) - time.monotonic()))
        self.count += 1
        self.last_request = time.monotonic()
        response = self.session.get(url, timeout=60, stream=True)
        # Read modestly; the response is consumed by caller after status/body checks.
        return response

    def checked_response(self, response: requests.Response, url: str) -> bytes:
        head = response.raw.read(65536, decode_content=True)
        lower = head.decode('utf-8', errors='ignore').lower()
        text_reason = next((x for x in THROTTLE_TEXTS if x.lower() in lower), None)
        reason = throttle_reason(response.status_code, head, expect_body=False) or (
            f'正文含限流文案“{text_reason}”' if text_reason else None)
        if reason:
            trip(self.hub, url, reason) if self.hub else None
            raise RuntimeError(f'站点限流，已熔断停止：{reason}')
        if response.status_code in (401, 402, 407):
            raise RuntimeError(f'接口要求登录/认证（HTTP {response.status_code}），停止')
        if hit := next((x for x in CAPTCHA_TEXTS if x.lower() in lower), None):
            raise RuntimeError(f'响应出现验证码/人机验证（{hit}），停止且不绕过')
        response.raise_for_status()
        return head

    def save_json(self, page: int, url: str) -> dict:
        response = self.request(url)
        try:
            head = self.checked_response(response, url)
            body = head + response.content
        finally:
            response.close()
        content_type = (response.headers.get('Content-Type') or '').lower()
        if 'json' not in content_type and not body.lstrip().startswith((b'{', b'[')):
            low = body[:4096].lower()
            if any(x in low for x in (b'login', b'captcha', b'verification', '登录'.encode(), '验证码'.encode())):
                raise RuntimeError('响应为登录/验证码页面，停止且不绕过')
            raise RuntimeError(f'列表响应不是 JSON（Content-Type={content_type!r}）')
        data = json.loads(body.decode(response.encoding or 'utf-8'))
        if not isinstance(data, dict) or not isinstance(data.get('results'), list) or 'count' not in data:
            raise RuntimeError('响应 JSON 不符合 Phira 谱面列表结构')
        path = self.out / 'pages' / f'page-{page:05d}.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        self.manifest['files'][url] = {'path': path.relative_to(self.out).as_posix(), 'source_url': url,
                                       'size_bytes': len(body), 'sha256': hashlib.sha256(body).hexdigest(),
                                       'fetched_at': _now(), 'kind': 'listing'}
        self.used += len(body)
        return data

    def save_chart(self, item: dict) -> bool:
        url = item.get('file')
        if not isinstance(url, str) or urlparse(url).hostname != 'phira.5wyxi.com':
            return False
        key = url
        entry = self.manifest['files'].get(key)
        if entry:
            path = self.out / entry['path']
            if path.is_file() and path.stat().st_size == entry['size_bytes'] and sha256_file(path) == entry['sha256']:
                return True
        if self.used >= MAX_BYTES:
            return False
        response = self.request(url)
        target = self.out / 'charts' / f'{item.get("id", "unknown")}.zip'
        part = target.with_suffix('.zip.part')
        try:
            first = self.checked_response(response, url)
            if first.lstrip().startswith((b'{', b'<')):
                raise RuntimeError('谱面文件 URL 返回 JSON/HTML 而非文件，停止')
            target.parent.mkdir(parents=True, exist_ok=True)
            digest, size = hashlib.sha256(), 0
            with part.open('wb') as stream:
                for chunk in (first, *()):
                    if chunk:
                        size += len(chunk)
                        if self.used + size > MAX_BYTES:
                            raise StopIteration('达到单素材 20GB 上限')
                        digest.update(chunk)
                        stream.write(chunk)
                for chunk in response.iter_content(256 * 1024):
                    if not chunk:
                        continue
                    size += len(chunk)
                    if self.used + size > MAX_BYTES:
                        raise StopIteration('达到单素材 20GB 上限')
                    digest.update(chunk)
                    stream.write(chunk)
            os.replace(part, target)
        finally:
            response.close()
            part.unlink(missing_ok=True)
        self.used += size
        self.manifest['files'][key] = {'path': target.relative_to(self.out).as_posix(), 'source_url': url,
                                       'name': item.get('name'), 'chart_id': item.get('id'), 'kind': 'chart',
                                       'size_bytes': size, 'sha256': digest.hexdigest(), 'fetched_at': _now()}
        return True

    def save_manifest(self) -> None:
        self.manifest.update(file_count=len(self.manifest['files']), payload_bytes=self.used, updated_at=_now())
        self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.manifest_path.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(self.manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(tmp, self.manifest_path)

    def run(self) -> int:
        from .codehub import CodeHubSkillDep
        self.hub = None if self.trial else CodeHubSkillDep()
        if self.hub:
            self.hub.verify_peer()
            assert_open(self.hub, SOURCE)
        seed_path = self.out / 'files' / 'entry.bin'
        if not self.trial and seed_path.is_file():
            # First-round page 1 was already fetched and is intentionally never requested again.
            seed = json.loads(seed_path.read_text(encoding='utf-8'))
            self.manifest['files'].setdefault(SOURCE, {'path': 'files/entry.bin', 'source_url': SOURCE,
                'size_bytes': seed_path.stat().st_size, 'sha256': sha256_file(seed_path),
                'kind': 'listing', 'fetched_at': 'first-round-verified'})
            self.used = sum(int(e.get('size_bytes', 0)) for e in self.manifest['files'].values())
            page = 2
        else:
            page, seed = 1, None
        total = int(seed.get('count', 0)) if seed else None
        complete = True
        try:
            if seed is not None:
                # Reuse the already-acquired page-1 JSON, but its chart file itself was not acquired.
                for item in seed['results']:
                    if not self.save_chart(item):
                        complete = False
                        if self.used >= MAX_BYTES:
                            raise StopIteration('达到单素材 20GB 上限')
                self.save_manifest()
            while True:
                url = f'{BASE}/chart?pageNum={page}'
                cached = self.manifest['files'].get(url) if not self.trial else None
                cached_path = self.out / cached['path'] if cached else None
                if cached_path and cached_path.is_file() and cached_path.stat().st_size == cached.get('size_bytes') \
                        and sha256_file(cached_path) == cached.get('sha256'):
                    data = json.loads(cached_path.read_text(encoding='utf-8'))
                    if not isinstance(data.get('results'), list) or 'count' not in data:
                        raise RuntimeError(f'已缓存的列表页结构异常：{cached_path}')
                else:
                    data = self.save_json(page, url) if seed is None or page > 1 else seed
                total = int(data.get('count', total or 0))
                for item in data['results']:
                    if self.trial:
                        # Trial output includes actual response JSON; do not fetch assets or touch CodeHub.
                        continue
                    if not self.save_chart(item):
                        complete = False
                        if self.used >= MAX_BYTES:
                            raise StopIteration('达到单素材 20GB 上限')
                self.save_manifest()
                if not data['results'] or page * max(1, len(data['results'])) >= total:
                    break
                if self.limit is not None and self.count >= self.limit:
                    raise StopIteration('验收试跑请求数上限已用尽')
                page += 1
                seed = None
        except StopIteration as exc:
            complete = False
            reason = str(exc)
        except Exception as exc:
            self.save_manifest()
            print(f'{type(exc).__name__}: {exc}', file=sys.stderr)
            if self.trial:
                return 1
            reason = f'{type(exc).__name__}: {exc}'
            complete = False
        else:
            reason = ''
        self.save_manifest()
        if self.trial:
            return 0 if any(p.is_file() and p.stat().st_size for p in (self.out / 'pages').glob('*.json')) else 1
        note = 'Phira 谱面列表及公开谱面文件续采'
        if not complete:
            remain_mb = max(0, 40960 - self.used / (1024 ** 2))
            note += f'；本轮单素材 20GB 上限，估算范围尚余约 {remain_mb:.1f}MB'
            if reason:
                note += f'；停止原因：{reason}'
        record = {'device_id': self.hub.device_id, 'device_name': self.hub.device_name,
                  'status': 'downloaded' if complete else 'partial', 'availability': 'windows_local',
                  'source_url': SOURCE, 'path': self.out.as_posix(), 'size_bytes': self.used,
                  'manifest_path': self.manifest_path.as_posix(), 'manifest_sha256': sha256_file(self.manifest_path),
                  'finished_at': _now(), 'scope': {'items': sum(e.get('kind') == 'chart' for e in self.manifest['files'].values()),
                  'note': note}}
        verified = register_and_verify(self.hub, MATERIAL_ID, record)
        print(json.dumps(verified, ensure_ascii=False, indent=2))
        return 0 if verified.get('registered') else 1


def main() -> int:
    trial = os.environ.get(TRIAL_ENV) is not None and os.environ.get('SKILLDEP_RESUME_TRIAL_DIR') is not None
    out = Path(os.environ['SKILLDEP_RESUME_TRIAL_DIR']) if trial else Path(
        'F:/data/m2610skilldep/游戏/电子音乐与节奏游戏/Phira 自制谱平台接口_sd-0f08214c29e9/originals/sd-0f08214c29e9')
    try:
        return Crawler(out, trial).run()
    except Exception as exc:
        print(f'{type(exc).__name__}: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
