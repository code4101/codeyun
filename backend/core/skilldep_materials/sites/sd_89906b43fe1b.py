"""Resume only the unfinished arknights main-namespace wikitext export.

The first-round manifest is authoritative: 35 complete sites and 49 excluded
sites are retained, never revisited. Continue the contiguous XML batch chain
from its saved gapcontinue (initially batch 19). Smaller batches avoid the
first round's missing export response; request gaps remain 10–15 seconds.
Trial mode reads the official manifest but writes only into the trial directory
and never reports acquisitions. No login/captcha/paid access is bypassed.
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
from typing import Any
from urllib.parse import urlencode

import requests

from ..acquire import register_and_verify
from ..download import sha256_file
from ..progress import ProgressReporter
from ..site_guard import assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-89906b43fe1b'
SOURCE_URL = 'https://wiki.biligame.com/wiki/'
API = 'https://wiki.biligame.com/arknights/api.php'
OUT_DIR = Path('F:/data/m2610skilldep/游戏/电子策略游戏/'
               'biligame wiki 站群（本类型）_sd-89906b43fe1b/originals/sd-89906b43fe1b')
MAX_BYTES = 20 * 1024 ** 3
GAP = (10, 15)
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/124.0 Safari/537.36')


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + '.tmp')
    with part.open('w', encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=1)
    os.replace(part, path)


class Stop(RuntimeError):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


def resume_position(manifest: dict, root: Path) -> tuple[int, str | None, bool]:
    """Check every existing payload hash; refuse damage instead of fetching it again."""
    if manifest.get('material_id') != MATERIAL_ID:
        raise ValueError('首轮 manifest 素材 ID 不匹配')
    files = manifest['files']
    for entry in files.values():
        path = (root / entry['path']).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError('manifest 路径越界')
        if (not path.is_file() or path.stat().st_size != entry['size_bytes']
                or sha256_file(path) != entry['sha256']):
            raise ValueError(f'已有文件校验失败，停止以免重采或覆盖：{path}')
    n, cursor = 0, None
    while (entry := files.get(f'arknights#export#{n}')) is not None:
        cursor = entry.get('next')
        n += 1
        if not cursor:
            return n, None, True
    if any(k.startswith('arknights#export#') and int(k.rsplit('#', 1)[1]) >= n for k in files):
        raise ValueError('已有 arknights 批号不连续，停止以免覆盖')
    if not n:
        raise ValueError('缺少首轮 arknights 导出，不能确认续采范围')
    return n, cursor, False


class Crawler:
    def __init__(self, registry, official: Path, out: Path, *, trial: int | None = None,
                 max_bytes: int = MAX_BYTES, max_requests: int | None = None):
        self.registry, self.official, self.out = registry, official, out
        self.trial = trial is not None
        self.limit = trial if self.trial else max_requests
        self.max_bytes = min(MAX_BYTES, max_bytes)
        self.requests = 0
        self.last = 0.0
        self.new_bytes = 0
        self.complete = False
        self.response_size = 0
        seed = json.loads((official / 'manifest.json').read_text(encoding='utf-8'))
        self.batch, self.cursor, self.complete = resume_position(seed, official)
        self.m = ({'material_id': MATERIAL_ID, 'files': {}, 'selection': {},
                   'resume_from': {'batch': self.batch, 'gapcontinue': self.cursor}}
                  if self.trial else seed)
        self.pages = sum(e.get('pages', 0) for k, e in seed['files'].items()
                         if k.startswith('arknights#export#'))
        self.initial_pages = self.pages
        self.initial_bytes = sum(e['size_bytes'] for e in self.m['files'].values())
        self.reporter = None if self.trial else ProgressReporter(
            registry, MATERIAL_ID, out, baseline_bytes=self.initial_bytes,
            source_url=SOURCE_URL, announce=True)
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9'})

    def used(self) -> int:
        return self.initial_bytes + self.new_bytes

    def save(self) -> None:
        self.m.update(file_count=len(self.m['files']), payload_bytes=self.used(), updated_at=now())
        write_json(self.out / 'manifest.json', self.m)

    def get(self, url: str) -> dict:
        if self.limit is not None and self.requests >= self.limit:
            raise Stop(f'请求数上限 {self.limit}；余下从批 {self.batch} 游标 {self.cursor!r} 续采', 0)
        assert_open(self.registry, API)
        if self.last:
            time.sleep(random.uniform(*GAP))
        self.requests += 1
        try:
            # Never follow hidden redirect requests outside the trial request budget.
            with self.session.get(url, timeout=(30, 180), allow_redirects=False, stream=True) as resp:
                if reason := throttle_reason(resp.status_code, b'', expect_body=False):
                    trip(self.registry, API, reason)
                    raise Stop(f'已熔断并停止：{reason}', 2)
                body = bytearray()
                for chunk in resp.iter_content(256 * 1024):
                    body.extend(chunk)
                    # Bound memory even when a server ignores gaplimit.
                    if len(body) > min(self.max_bytes - self.used() + 1024 * 1024, 64 * 1024 * 1024):
                        raise Stop('单次响应超出剩余额度或 64MiB 响应上限；当前批未保存', 4)
                raw = bytes(body)
                self.response_size = len(raw)
                reason = throttle_reason(resp.status_code, raw)
                low = raw[:65536].decode('utf-8', errors='replace').lower()
                if not reason and any(s in low for s in ('rate limit', 'too many requests', '限流', '请求频繁')):
                    reason = '响应含限流文案'
                if reason:
                    trip(self.registry, API, reason)
                    raise Stop(f'已熔断并停止：{reason}', 2)
                if resp.status_code in (401, 402):
                    raise Stop(f'需要登录或付费：HTTP {resp.status_code}', 3)
                if 300 <= resp.status_code < 400:
                    raise Stop(f'API 重定向，可能需登录：{resp.headers.get("Location", "")}', 3)
                # Detect access gates in non-JSON replies, not inside legitimate wikitext.
                try:
                    data = json.loads(raw)
                except ValueError as exc:
                    if any(s in low for s in ('captcha', '验证码', '人机验证', '安全验证',
                                               '请先登录', '请登录', '登录后', '付费', '购买后')):
                        raise Stop('需要登录/付费/验证码，停止且不绕过', 3) from exc
                    raise Stop(f'不是有效 JSON（HTTP {resp.status_code}），未保存错误页') from exc
                if not isinstance(data, dict):
                    raise Stop('API 返回的 JSON 不是对象')
                error = data.get('error')
                if error:
                    text = json.dumps(error, ensure_ascii=False)
                    if any(s in text.lower() for s in ('maxlag', 'ratelimit', 'rate limit', '限流')):
                        trip(self.registry, API, text[:300])
                        raise Stop(f'API 限流，已熔断：{text[:300]}', 2)
                    if any(s in text.lower() for s in ('login', 'permission', 'captcha', 'readapidenied')):
                        raise Stop(f'API 需要登录/权限/验证码：{text[:300]}', 3)
                    raise Stop(f'API 错误：{text[:300]}')
                resp.raise_for_status()
                return data
        finally:
            self.last = time.monotonic()

    def crawl(self) -> None:
        if self.reporter:
            self.reporter.update(0)
        page_limit = 5 if self.trial else 50
        while not self.complete:
            if self.used() >= self.max_bytes:
                raise Stop('达到单素材字节上限', 4)
            params = {'action': 'query', 'generator': 'allpages', 'gapnamespace': 0,
                      'gapfilterredir': 'nonredirects', 'gaplimit': page_limit,
                      'export': 1, 'format': 'json', 'formatversion': 2, 'gapcontinue': self.cursor}
            url = API + '?' + urlencode(params)
            data = self.get(url)
            text = (data.get('query') or {}).get('export')
            if isinstance(text, dict):
                text = text.get('*')
            if not isinstance(text, str) or not text.strip():
                # Same cursor, smaller batch; never skip over missing wikitext.
                if page_limit > 1:
                    page_limit = max(1, page_limit // 5)
                    continue
                raise Stop('当前游标即使单页仍无 export；未跳页，需人工调查')
            try:
                root = ET.fromstring(text)
            except ET.ParseError as exc:
                raise Stop('export 不是合法 MediaWiki XML') from exc
            if root.tag.rsplit('}', 1)[-1] != 'mediawiki':
                raise Stop('export 根元素不是 mediawiki')
            pages = [p for p in root if p.tag.rsplit('}', 1)[-1] == 'page']
            if not pages or not any(p.find('.//{*}text') is not None
                                    and (p.find('.//{*}text').text or '').strip() for p in pages):
                raise Stop('export 缺少目标页正文；未保存空数据')
            for page in pages:
                ns = page.find('{*}ns')
                if ns is None or ns.text != '0' or page.find('{*}redirect') is not None:
                    raise Stop('export 含非主命名空间或重定向页，范围不符')
            listed = (data.get('query') or {}).get('pages')
            exported_ids = {p.findtext('{*}id') for p in pages}
            if (not isinstance(listed, list) or not listed
                    or exported_ids != {str(p['pageid']) for p in listed}
                    or len(exported_ids) != len(pages)):
                raise Stop('列表页 ID 与 XML 导出页不一致，未推进游标以免漏采')
            nxt = (data.get('continue') or {}).get('gapcontinue')
            if nxt and (not isinstance(nxt, str) or nxt == self.cursor):
                raise Stop('API 游标未推进，停止以免重复下载')
            xml = text.encode('utf-8')
            trial_json = json.dumps(data, ensure_ascii=False).encode('utf-8') if self.trial else b''
            if self.used() + len(xml) + len(trial_json) > self.max_bytes:
                raise Stop(f'当前批 {len(xml)} 字节超出剩余额度，未保存', 4)
            rel = f'files/arknights/export-{self.batch:04d}.xml'
            self.put(f'arknights#export#{self.batch}', rel, xml, url, 'text/xml',
                     next=nxt, pages=len(pages), page_limit=page_limit)
            if self.trial:
                self.put('trial#response', 'response.json', trial_json, url, 'application/json')
            self.pages += len(pages)
            self.batch += 1
            self.cursor = nxt
            self.complete = not nxt
            ent = self.m['selection'].setdefault('arknights', {})
            ent.update(done=self.complete, batches=self.batch, exported_pages=self.pages)
            ent.pop('error', None)
            self.save()
            if self.reporter:
                self.reporter.update(self.new_bytes)
            if self.trial:
                return  # One real continuation batch is sufficient for acceptance.

    def put(self, key: str, rel: str, body: bytes, url: str, ctype: str, **meta) -> None:
        path = self.out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + '.part')
        part.write_bytes(body)
        os.replace(part, path)
        self.m['files'][key] = {'path': rel, 'source_url': url, 'size_bytes': len(body),
                                'sha256': hashlib.sha256(body).hexdigest(), 'content_type': ctype,
                                'fetched_at': now(), **meta}
        self.new_bytes += len(body)
        self.save()  # Each batch and its next cursor are durable before the next request.

    def finish(self, reason: str, code: int) -> dict:
        if self.reporter:
            self.reporter.close()
        status = 'downloaded' if self.complete and not reason else 'partial'
        note = (f'策略类原 85 候选站：保留首轮 35 个完成站和 49 个空站/siteinfo 失败排除项；'
                f'仅续 arknights 主命名空间非重定向页 wikitext；该站累计 {self.pages} 页，'
                f'本轮新增 {self.pages - self.initial_pages} 页/{self.new_bytes} 字节；'
                f'总量 {self.used()} 字节，上限 20GB，剩余额度 {max(0, self.max_bytes - self.used())} 字节')
        if not self.complete:
            note += (f'；未取部分从批 {self.batch} gapcontinue={self.cursor!r} 续采；'
                     '源站未给出剩余主命名空间非重定向页的精确页数/字节数')
        if reason:
            note += f'；停止原因：{reason}'
        self.m['resume_scope'] = {'items': self.pages, 'note': note}
        self.save()
        result = {'status': status, 'requests': self.requests, 'new_bytes': self.new_bytes,
                  'scope': self.m['resume_scope'], 'exit': code}
        write_json(self.out / 'resume-result.json', result)
        if not self.trial:
            record = {'device_id': self.registry.device_id, 'device_name': self.registry.device_name,
                      'availability': 'windows_local', 'source_url': SOURCE_URL, 'status': status,
                      'path': self.out.as_posix(), 'size_bytes': self.used(), 'finished_at': now(),
                      'manifest_path': (self.out / 'manifest.json').as_posix(),
                      'manifest_sha256': sha256_file(self.out / 'manifest.json'),
                      'scope': {'items': sum(k.endswith('#export#0') for k in self.m['files']), 'note': note}}
            result.update(register_and_verify(self.registry, MATERIAL_ID, record))
            write_json(self.out / 'resume-result.json', result)
        return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=OUT_DIR)
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES)
    parser.add_argument('--max-requests', type=int)
    args = parser.parse_args(argv)
    for name in ('stdout', 'stderr'):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, 'w', encoding='utf-8'))
    trial_n = os.environ.get('SKILLDEP_RESUME_TRIAL')
    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    try:
        if (trial_n is None) != (trial_dir is None):
            raise ValueError('试跑请求数与目录环境变量必须同时设置')
        trial = int(trial_n) if trial_n is not None else None
        out = Path(trial_dir) if trial is not None else args.out
        if trial is not None and (trial < 1 or out.resolve().is_relative_to(args.out.resolve())
                                  or args.out.resolve().is_relative_to(out.resolve())):
            raise ValueError('试跑需正数请求预算及独立于正式目录的输出目录')
        if args.max_bytes <= 0 or (args.max_requests is not None and args.max_requests < 1):
            raise ValueError('max-bytes / max-requests 必须大于零')
        from ..codehub import CodeHubSkillDep

        hub = CodeHubSkillDep()
        assert_open(hub, API)
        crawler = Crawler(hub, args.out, out, trial=trial, max_bytes=args.max_bytes,
                          max_requests=args.max_requests)
    except Exception as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False))
        return 1
    reason, code = '', 0
    try:
        crawler.crawl()
    except Stop as exc:
        reason, code = str(exc), exc.code
    except Exception as exc:
        reason, code = f'{type(exc).__name__}: {exc}', 1
    finally:
        crawler.session.close()
    result = crawler.finish(reason, code)
    print(json.dumps(result, ensure_ascii=False))
    if trial is not None:
        return code or (0 if crawler.new_bytes else 1)
    return code or (0 if result.get('registered') else 1)


if __name__ == '__main__':
    raise SystemExit(main())
