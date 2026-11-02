"""Resume only blhx/pcr's unfinished main-namespace, nonredirect wikitext exports.

listing_crawl's MediaWiki mode saves rendered HTML, not cursor-bearing XML exports.
Keep the first-round manifest keys, filenames and gapcontinue; use smaller batches
after the legacy 500-page export failed. Requests remain serial, 10–15 seconds apart.
Trial environment variables isolate all writes and disable acquisition/progress PUTs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import requests

from ..acquire import register_and_verify
from ..download import sha256_file
from ..progress import ProgressReporter
from ..site_guard import assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-c5d4b9d51862'
SOURCE_URL = 'https://wiki.biligame.com/wiki/'
OUT = Path('F:/data/m2610skilldep/游戏/电子角色扮演游戏/'
           'biligame wiki 站群（本类型）_sd-c5d4b9d51862/originals') / MATERIAL_ID
SITES = ('blhx', 'pcr')
MAX_BYTES = 20_000_000_000  # Decimal 20GB: never exceed the user's cap.
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/124.0 Safari/537.36')


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    with tmp.open('w', encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


class Stop(RuntimeError):
    def __init__(self, reason: str, code: int):
        super().__init__(reason)
        self.code = code


def export_pages(text: str) -> list[dict]:
    root = ET.fromstring(text)
    ns = '{http://www.mediawiki.org/xml/export-0.11/}'
    if root.tag.rsplit('}', 1)[-1] != 'mediawiki':
        raise ValueError('Not a MediaWiki XML export')
    if root.tag.startswith('{'):
        ns = root.tag.split('}', 1)[0] + '}'
    else:
        ns = ''
    pages = []
    for page in root.findall(ns + 'page'):
        revision = page.find(ns + 'revision')
        body = revision.find(ns + 'text') if revision is not None else None
        if page.findtext(ns + 'ns') != '0' or page.find(ns + 'redirect') is not None:
            raise ValueError('Export contains an out-of-scope page')
        pages.append({'title': page.findtext(ns + 'title'), 'page_id': page.findtext(ns + 'id'),
                      'wikitext': body.text or '' if body is not None else ''})
    if not pages or not any(p['title'] and p['wikitext'].strip() for p in pages):
        raise ValueError('Export contains no target wikitext')
    return pages


class Resume:
    def __init__(self, official: Path, out: Path, registry, *, trial: bool,
                 request_limit: int | None, max_bytes: int):
        self.official, self.out, self.registry = official.resolve(), out.resolve(), registry
        self.trial, self.request_limit = trial, request_limit
        self.max_bytes = min(MAX_BYTES, max_bytes)
        self.seed = json.loads((official / 'manifest.json').read_text(encoding='utf-8'))
        if self.seed.get('material_id') != MATERIAL_ID:
            raise ValueError('First-round manifest material_id mismatch')
        if trial and (self.out == self.official or self.out.is_relative_to(self.official)
                      or self.official.is_relative_to(self.out)):
            raise ValueError('Trial directory overlaps the official directory')
        self.manifest = ({'material_id': MATERIAL_ID, 'files': {}, 'selection': {}}
                         if trial else self.seed)
        self.requests = 0
        self.last = 0.0
        self.new_bytes = 0
        self.reason = ''
        self.code = 0
        self.verified = set()
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9'})
        self.reporter = None

    def size(self) -> int:
        return sum(e['size_bytes'] for e in self.manifest['files'].values())

    def save(self) -> None:
        self.manifest.update(file_count=len(self.manifest['files']), payload_bytes=self.size(), updated_at=now())
        write_json(self.out / 'manifest.json', self.manifest)

    def verify(self, key: str) -> dict | None:
        entry = self.seed['files'].get(key)
        if not entry:
            return None
        path = (self.official / entry['path']).resolve()
        if not path.is_relative_to(self.official):
            raise ValueError(f'Unsafe manifest path: {key}')
        if key not in self.verified:
            if not path.is_file() or path.stat().st_size != entry['size_bytes'] or sha256_file(path) != entry['sha256']:
                raise ValueError(f'Existing file failed verification: {path}')
            self.verified.add(key)
        return entry

    def cursor(self, slug: str) -> tuple[int, str | None, bool]:
        n, cursor = 0, None
        while entry := self.verify(f'{slug}#export#{n}'):
            if 'next' not in entry:
                raise ValueError(f'Missing continuation metadata: {slug} #{n}')
            n += 1
            cursor = entry['next']
            if not cursor:
                return n, None, True
        return n, cursor, False

    def get(self, url: str) -> dict:
        if self.request_limit is not None and self.requests >= self.request_limit:
            raise Stop(f'请求预算 {self.request_limit} 已用尽；仍有游标未取', 0 if self.trial else 4)
        if self.last:
            time.sleep(max(0, random.uniform(10, 15) - (time.monotonic() - self.last)))
        self.requests += 1
        try:
            # Disable redirects so one budget unit is exactly one HTTP request.
            response = self.session.get(url, timeout=(30, 180), allow_redirects=False)
        finally:
            self.last = time.monotonic()
        body = response.content
        reason = throttle_reason(response.status_code, body)
        low = body[:65536].decode('utf-8', errors='replace').lower()
        if not reason and any(s in low for s in ('rate limit', 'ratelimited', '请求频率', '访问频繁', 'too many requests')):
            reason = '限流文案'
        if reason:
            result = trip(self.registry, url, reason)
            raise Stop(f'限流已熔断并停止：{reason}；{result}', 2)
        if response.is_redirect:
            raise Stop('API 重定向，可能需要登录或站点已不可用：' + response.headers.get('Location', ''), 3)
        if response.status_code in (401, 402):
            raise Stop(f'接口需要登录/付费，HTTP {response.status_code}，停止且不绕过', 3)
        try:
            data = response.json()
        except ValueError as exc:
            if any(t in low for t in ('captcha', '验证码', '人机验证', '请先登录', '登录后', '付费', '购买后')):
                raise Stop('接口需要登录/付费/验证码，停止且不绕过', 3) from exc
            raise ValueError(f'API returned non-JSON, HTTP {response.status_code}') from exc
        if not isinstance(data, dict):
            raise ValueError('API JSON is not an object')
        error = data.get('error') or {}
        if error:
            msg = json.dumps(error, ensure_ascii=False).lower()
            if any(s in msg for s in ('ratelimit', 'rate limit', 'maxlag', '限流')):
                result = trip(self.registry, url, msg[:300])
                raise Stop(f'API 限流已熔断：{result}', 2)
            if any(s in msg for s in ('login', 'permission', 'readapidenied', 'captcha', '登录', '付费')):
                raise Stop('API 需要登录/付费/验证码：' + msg[:300], 3)
            raise ValueError('MediaWiki error: ' + msg[:300])
        response.raise_for_status()
        return data

    def crawl_site(self, slug: str) -> None:
        n, cursor, complete = self.cursor(slug)
        if complete:
            if not self.trial:
                self.mark_done(slug, n)
            return
        seen = set()
        while True:
            if cursor in seen:
                raise ValueError(f'Repeated continuation cursor: {slug}')
            seen.add(cursor)
            # Reducing batch size changes no scope or request cadence; retain batch keys.
            for limit in (50, 10, 1):
                params = {'action': 'query', 'generator': 'allpages', 'gapnamespace': 0,
                          'gapfilterredir': 'nonredirects', 'gaplimit': limit, 'export': 1,
                          'format': 'json', 'formatversion': 2}
                if cursor:
                    params['gapcontinue'] = cursor
                url = f'https://wiki.biligame.com/{slug}/api.php?' + urlencode(params)
                data = self.get(url)
                text = (data.get('query') or {}).get('export')
                if isinstance(text, dict):
                    text = text.get('*')
                if text:
                    break
            if not text:
                raise ValueError(f'{slug} batch {n}: no export even at gaplimit=1')
            pages = export_pages(text)
            body = text.encode('utf-8')
            if self.size() + len(body) > self.max_bytes:
                raise Stop(f'达到单素材字节上限 {self.max_bytes}；可用余量 '
                           f'{max(0, self.max_bytes - self.size())} 字节；'
                           f'待取 {slug} 第 {n} 批 {len(body)} 字节及后续游标；远端剩余总量未知', 4)
            nxt = (data.get('continue') or {}).get('gapcontinue')
            if data.get('continue') and not nxt:
                raise ValueError('Unsupported MediaWiki continuation; refusing false completion')
            rel = f'files/{slug}/export-{n:04d}.xml'
            target = self.out / rel
            if target.exists():
                raise ValueError(f'Refusing to overwrite an untracked file: {target}')
            target.parent.mkdir(parents=True, exist_ok=True)
            part = target.with_name(target.name + '.part')
            part.write_bytes(body)
            os.replace(part, target)
            self.manifest['files'][f'{slug}#export#{n}'] = {
                'path': rel, 'source_url': url, 'size_bytes': len(body),
                'sha256': hashlib.sha256(body).hexdigest(), 'content_type': 'text/xml',
                'fetched_at': now(), 'next': nxt, 'pages': len(pages)}
            self.new_bytes += len(body)
            self.save()
            if self.trial:
                write_json(self.out / f'{slug}-pages.json', {'source_url': url, 'pages': pages, 'next': nxt})
                raise Stop(f'试跑成功：{slug} 第 {n} 批，{len(pages)} 页', 0)
            self.reporter.update(self.new_bytes)
            n += 1
            if not nxt:
                self.mark_done(slug, n)
                return
            cursor = nxt

    def mark_done(self, slug: str, batches: int) -> None:
        ent = self.manifest['selection'][slug]
        ent.update(done=True, batches=batches, exported_pages=sum(
            e.get('pages', 0) for k, e in self.manifest['files'].items() if k.startswith(slug + '#export#')))
        ent.pop('error', None)
        self.save()

    def run(self) -> dict:
        try:
            assert_open(self.registry, SOURCE_URL)
            if not self.trial:
                for key in self.seed['files']:
                    self.verify(key)
                self.reporter = ProgressReporter(self.registry, MATERIAL_ID, self.out, source_url=SOURCE_URL,
                                                 baseline_bytes=self.size(), announce=True)
                self.reporter.update(0)
            for slug in SITES:
                self.crawl_site(slug)
        except Stop as exc:
            self.reason, self.code = str(exc), exc.code
        except Exception as exc:
            self.reason, self.code = f'{type(exc).__name__}: {exc}', 1
        finally:
            if self.reporter:
                self.reporter.close()
            self.session.close()
        pending = [s for s in SITES if not self.manifest['selection'].get(s, {}).get('done')]
        note = (f'角色扮演类首轮候选96站，14站空站/siteinfo失败的原排除范围保持；'
                f'本轮仅续 blhx、pcr 主命名空间非重定向页 wikitext；新增 {self.new_bytes} 字节；'
                f'累计 {self.size()} 字节；20GB上限余量 {max(0, MAX_BYTES - self.size())} 字节；'
                f'未完成：{", ".join(pending) or "无"}；剩余远端字节数未知；{self.reason}')[:2000]
        result = {'status': 'partial' if pending or self.reason else 'downloaded',
                  'requests': self.requests, 'new_bytes': self.new_bytes, 'scope': {'note': note}}
        self.save()
        if not self.trial:
            record = {'device_id': self.registry.device_id, 'device_name': self.registry.device_name,
                      'status': result['status'], 'availability': 'windows_local', 'source_url': SOURCE_URL,
                      'path': self.out.as_posix(), 'size_bytes': self.size(), 'finished_at': now(),
                      'manifest_path': (self.out / 'manifest.json').as_posix(),
                      'manifest_sha256': sha256_file(self.out / 'manifest.json'), 'scope': result['scope']}
            result.update(register_and_verify(self.registry, MATERIAL_ID, record))
            if not result['registered']:
                self.code = 1
        elif not self.new_bytes:
            self.code = self.code or 1
        write_json(self.out / 'resume-result.json', result)
        return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=OUT, help='First-round originals directory')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES)
    parser.add_argument('--max-requests', type=int)
    args = parser.parse_args(argv)
    trial_n, trial_dir = os.getenv('SKILLDEP_RESUME_TRIAL'), os.getenv('SKILLDEP_RESUME_TRIAL_DIR')
    try:
        if (trial_n is None) != (trial_dir is None):
            raise ValueError('Both trial environment variables are required')
        trial = trial_n is not None
        limit = int(trial_n) if trial else args.max_requests
        if (limit is not None and limit < 1) or args.max_bytes < 1:
            raise ValueError('Request and byte limits must be positive')
        from ..codehub import CodeHubSkillDep

        crawler = Resume(args.out, Path(trial_dir) if trial else args.out,
                         CodeHubSkillDep(), trial=trial, request_limit=limit, max_bytes=args.max_bytes)
        result = crawler.run()
        if sys.stdout is not None:
            print(json.dumps(result, ensure_ascii=False))
        return crawler.code
    except Exception as exc:
        if sys.stderr is not None:
            print(f'{type(exc).__name__}: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
