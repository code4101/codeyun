"""Resume only umamusume's unfinished main-namespace, nonredirect XML export.

listing_crawl's article/attachment modes cannot preserve the first-round XML
batch manifest and gapcontinue chain. This adapter retains both, including all
completed/skipped site selections. Requests remain serial, 10–15 seconds apart.
Trial mode reads the official cursor but writes one small, validated API JSON
export in SKILLDEP_RESUME_TRIAL_DIR and never registers an acquisition.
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

import requests

from ..acquire import register_and_verify
from ..codehub import CodeHubSkillDep
from ..download import sha256_file
from ..progress import ProgressReporter
from .. import site_guard, storage_layout

MATERIAL_ID = 'sd-4d56d36d569b'
SOURCE_URL = 'https://wiki.biligame.com/wiki/'
API = 'https://wiki.biligame.com/umamusume/api.php'
SNAPSHOT = Path('F:/CodeYun/materials/m2610skilldependency/orchestration/old-materials-cc/'
                'storage-layout-snapshot.json')
MAX_BYTES = 20 * 1024 ** 3
GAP = (10, 15)
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/124.0 Safari/537.36')


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def official_out():
    """Use exactly the naming snapshot used by dl_biligame.py / dl4_util.Store."""
    return (storage_layout.resolve(MATERIAL_ID, storage_layout.load_naming(SNAPSHOT))['local_dir']
            / 'originals' / MATERIAL_ID)


def atomic_write(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.part')
    tmp.write_bytes(body)
    os.replace(tmp, path)


class Stop(RuntimeError):
    def __init__(self, reason, code=1):
        super().__init__(reason)
        self.code = code


def resume_cursor(manifest, base):
    """Verify saved batches without redownloading; reject holes/corruption."""
    n, cursor = 0, None
    entries = manifest['files']
    while (entry := entries.get(f'umamusume#export#{n}')) is not None:
        path = (base / entry['path']).resolve()
        if not path.is_relative_to(base.resolve()):
            raise Stop(f'首轮文件路径越界：{path}')
        if (not path.is_file() or path.stat().st_size != entry['size_bytes']
                or sha256_file(path) != entry['sha256']):
            raise Stop(f'首轮批次校验失败，停止以免覆盖：{path}')
        n += 1
        cursor = entry.get('next')
        if not cursor:
            return n, None, True
    later = [k for k in entries if k.startswith('umamusume#export#')
             and int(k.rsplit('#', 1)[1]) >= n]
    if later:
        raise Stop(f'首轮导出批次不连续：缺少 {n}，已有 {later}')
    return n, cursor, False


def validate_export(data):
    """Require actual MediaWiki pages/revisions, never HTML or an API error."""
    if not isinstance(data, dict):
        raise Stop('API 返回非对象 JSON')
    if error := data.get('error'):
        code = str(error.get('code', '')).lower()
        info = str(error.get('info', ''))
        if any(x in code for x in ('login', 'permission', 'captcha', 'readapidenied')):
            raise Stop(f'需要登录/授权/验证码：{code} {info}', 3)
        raise Stop(f'MediaWiki API 错误：{code} {info}')
    text = (data.get('query') or {}).get('export')
    if isinstance(text, dict):
        text = text.get('*')
    if not isinstance(text, str) or not text.strip():
        raise Stop('API 无非空 query.export，拒绝保存')
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise Stop(f'无效 MediaWiki XML：{exc}') from exc
    ns = root.tag.removesuffix('mediawiki')
    if not root.tag.endswith('}mediawiki') or 'mediawiki.org/xml/export' not in ns:
        raise Stop('不是 MediaWiki 导出 XML')
    pages = root.findall(ns + 'page')
    if not pages or not any((p.findtext(f'{ns}revision/{ns}text') or '').strip() for p in pages):
        raise Stop('导出没有非空 wikitext 页面')
    if any(p.findtext(ns + 'ns') != '0' or p.find(ns + 'redirect') is not None for p in pages):
        raise Stop('导出含 scope 外命名空间或重定向页')
    return text.encode('utf-8'), len(pages)


class Resume:
    def __init__(self, source, out, registry=None, *, trial_limit=None, max_bytes=MAX_BYTES,
                 max_requests=None, session=None, sleep=time.sleep):
        self.source, self.out, self.registry = Path(source), Path(out), registry
        self.trial = trial_limit is not None
        if self.trial and (self.out.resolve() == self.source.resolve()
                           or self.out.resolve().is_relative_to(self.source.resolve())):
            raise Stop('试跑目录必须位于正式目录之外')
        self.limit = trial_limit if self.trial else max_requests
        if self.limit is not None and self.limit < 1:
            raise Stop('请求数上限必须大于零')
        if max_bytes <= 0:
            raise Stop('字节上限必须大于零')
        self.max_bytes = min(max_bytes, MAX_BYTES)
        self.m = json.loads((self.source / 'manifest.json').read_text(encoding='utf-8'))
        if self.m.get('material_id') != MATERIAL_ID:
            raise Stop('首轮 manifest 的素材 id 不匹配')
        self.requests, self.last, self.new_bytes = 0, 0, 0
        self.sleep = sleep
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9'})
        self.reporter = None

    def size(self):
        return sum(int(e['size_bytes']) for e in self.m['files'].values())

    def pages(self):
        return sum(int(e.get('pages', 0)) for k, e in self.m['files'].items()
                   if k.startswith('umamusume#export#'))

    def save(self):
        self.m.update(file_count=len(self.m['files']), payload_bytes=self.size(), updated_at=now())
        atomic_write(self.source / 'manifest.json',
                     json.dumps(self.m, ensure_ascii=False, indent=1).encode('utf-8'))

    def check_response(self, status, body, url):
        reason = site_guard.throttle_reason(status, body)
        low = body[:65536].decode('utf-8', errors='ignore').lower()
        if not reason and any(t in low for t in ('rate limit', 'ratelimited', '请求频繁', '访问频繁')):
            reason = '响应含限流文案'
        if reason:
            # The breaker may be written during a trial, but acquisitions never are.
            registry = self.registry or CodeHubSkillDep()
            hit = site_guard.trip(registry, url, reason)
            raise Stop(f'已熔断并停止：{reason}；{hit}', 2)
        if status >= 400:
            raise Stop(f'HTTP {status}：{url}')
        if 300 <= status < 400:
            raise Stop(f'API 重定向，可能需要登录或站点已下线：{url}', 3)
        if not low.lstrip().startswith('{'):
            if any(t in low for t in ('captcha', '验证码', '人机验证', '登录', 'login', '付费', '购买')):
                raise Stop('需要登录/付费/验证码，停止且不绕过', 3)
            raise Stop('API 返回非 JSON 页面，拒绝保存')

    def fetch(self, cursor, remaining):
        if self.limit is not None and self.requests >= self.limit:
            raise Stop(f'达到请求数上限 {self.limit}', 0)
        if self.registry is not None:
            site_guard.assert_open(self.registry, API)
        if self.last:
            self.sleep(max(0, random.uniform(*GAP) - (time.monotonic() - self.last)))
        params = {'action': 'query', 'generator': 'allpages', 'gapnamespace': 0,
                  'gapfilterredir': 'nonredirects', 'gaplimit': 1 if self.trial else 500,
                  'export': 1, 'format': 'json', 'formatversion': 2}
        if cursor:
            params['gapcontinue'] = cursor
        self.requests += 1
        try:
            with self.session.get(API, params=params, timeout=(30, 180), stream=True,
                                  allow_redirects=False) as response:
                # Check blocked status before reading even a large response body.
                if response.status_code in (403, 412, 429):
                    self.check_response(response.status_code, b'', response.url)
                body = bytearray()
                for chunk in response.iter_content(256 * 1024):
                    if len(body) + len(chunk) > remaining:
                        raise Stop('响应将超出剩余字节预算；未保存、游标未推进', 4)
                    body.extend(chunk)
                self.check_response(response.status_code, body, response.url)
                data = json.loads(body)
                xml, pages = validate_export(data)
                nxt = (data.get('continue') or {}).get('gapcontinue')
                if nxt is not None and (not isinstance(nxt, str) or not nxt or nxt == cursor):
                    raise Stop('API 续采游标未推进')
                if len(xml) > remaining:
                    raise Stop('XML 将超出剩余字节预算；未保存、游标未推进', 4)
                return data, xml, pages, nxt, response.url
        finally:
            self.last = time.monotonic()

    def run(self):
        reason, code, complete = '', 0, False
        n, cursor, complete = resume_cursor(self.m, self.source)
        if not self.trial:
            site_guard.assert_open(self.registry, API)
            if MATERIAL_ID in self.registry.accepted():
                raise Stop('素材已验收锁定，拒绝写入')
            self.reporter = ProgressReporter(self.registry, MATERIAL_ID, self.source,
                                             source_url=SOURCE_URL, baseline_bytes=self.size(), announce=True)
            self.reporter.update(0)
        try:
            while not complete:
                remaining = self.max_bytes - self.size()
                if remaining <= 0:
                    raise Stop('达到单素材字节上限', 4)
                data, xml, pages, nxt, url = self.fetch(cursor, remaining)
                if self.trial:
                    # Save the real API object, including validated target XML, not a status-only JSON.
                    atomic_write(self.out / f'umamusume-export-{n:04d}.json',
                                 json.dumps(data, ensure_ascii=False, indent=1).encode('utf-8'))
                    return {'trial': True, 'requests': self.requests, 'pages': pages,
                            'bytes': len(xml), 'batch': n, 'exit': 0}
                rel = f'files/umamusume/export-{n:04d}.xml'
                target = self.source / rel
                if target.exists():
                    # Crash between payload and manifest writes: identical bytes can be adopted.
                    if sha256_file(target) != hashlib.sha256(xml).hexdigest():
                        raise Stop(f'未登记批次与本次响应不一致，保留原文件：{target}')
                else:
                    atomic_write(target, xml)
                self.m['files'][f'umamusume#export#{n}'] = {
                    'path': rel, 'source_url': url, 'size_bytes': len(xml),
                    'sha256': hashlib.sha256(xml).hexdigest(), 'content_type': 'text/xml',
                    'fetched_at': now(), 'next': nxt, 'pages': pages}
                self.new_bytes += len(xml)
                self.save()
                self.reporter.update(self.new_bytes)
                n, cursor, complete = n + 1, nxt, nxt is None
        except (Stop, requests.RequestException, ValueError) as exc:
            reason, code = str(exc), getattr(exc, 'code', 1)
        finally:
            if self.reporter:
                self.reporter.close()
        if self.trial:
            return {'trial': True, 'requests': self.requests, 'error': reason or 'scope 已采完', 'exit': code or 1}
        ent = self.m['selection']['umamusume']
        if complete:
            ent.update(done=True, batches=n, exported_pages=self.pages())
            ent.pop('error', None)
        else:
            ent.update(done=False, error=reason or '导出未完成')
        self.save()
        note = (f'体育竞速类：沿用首轮范围，qqspeed 已全量导出；候选 19 站中 17 站保持首轮空站/'
                f'siteinfo 失败跳过；只续 umamusume 主命名空间非重定向页 wikitext。'
                f'umamusume 已保存 {self.pages()} 页/{n} 批；总计 {self.size()} 字节。')
        if not complete:
            note += f'未取：umamusume 从第 {n} 批、gapcontinue={cursor!r} 起的后续全部页面；{reason}。'
        if code == 4:
            note += (f'单素材硬上限 {MAX_BYTES} 字节（20GiB），本次上限 {self.max_bytes}，'
                     f'剩余预算 {max(0, self.max_bytes - self.size())} 字节；未取总字节/页数来源未提供，'
                     'siteinfo articles 不等于主命名空间全部页数，不作推算。')
        record = {'device_id': self.registry.device_id, 'device_name': self.registry.device_name,
                  'status': 'downloaded' if complete else 'partial', 'availability': 'windows_local',
                  'path': self.source.as_posix(), 'size_bytes': self.size(), 'source_url': SOURCE_URL,
                  'manifest_path': (self.source / 'manifest.json').as_posix(),
                  'manifest_sha256': sha256_file(self.source / 'manifest.json'), 'finished_at': now(),
                  'scope': {'items': sum(bool(e.get('exported_pages')) for e in self.m['selection'].values()),
                            'note': note[:2000]}}
        registered = register_and_verify(self.registry, MATERIAL_ID, record)
        return {'requests': self.requests, 'status': record['status'], 'scope': record['scope'],
                'registered': registered['registered'], 'register_error': registered.get('register_error'),
                'exit': code if registered['registered'] else 1}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, help='首轮 originals 目录，默认按首轮命名快照解析')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES)
    parser.add_argument('--max-requests', type=int)
    args = parser.parse_args(argv)
    trial_n = os.environ.get('SKILLDEP_RESUME_TRIAL')
    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    try:
        if (trial_n is None) != (trial_dir is None):
            raise Stop('试跑必须同时指定 SKILLDEP_RESUME_TRIAL 和 SKILLDEP_RESUME_TRIAL_DIR')
        source = args.out or official_out()
        registry = None if trial_n is not None else CodeHubSkillDep()
        crawler = Resume(source, Path(trial_dir) if trial_dir else source, registry,
                         trial_limit=int(trial_n) if trial_n is not None else None,
                         max_bytes=args.max_bytes, max_requests=args.max_requests)
        result = crawler.run()
    except Exception as exc:
        result = {'error': f'{type(exc).__name__}: {exc}', 'exit': getattr(exc, 'code', 1)}
    if sys.stdout:
        print(json.dumps(result, ensure_ascii=False), flush=True)
    return result['exit']


if __name__ == '__main__':
    raise SystemExit(main())
