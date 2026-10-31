"""深交所处罚与处分记录续采（sd-974520100fa2）。

列表接口来自首轮脚本 ``dl_t2_szse.py``：ShowReport JSON，23 页、每页 20 条，
PDF 地址由列表字段 ``ck`` 中的 ``encode-open`` 给出。沿用首轮 10–15 秒串行间隔，
按首轮 manifest 的 URL + SHA256 跳过已取 PDF；单素材（首轮字节计入）上限 20GB。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

import requests

from ..acquire import register_and_verify
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-974520100fa2'
SOURCE_URL = 'https://www.szse.cn/disclosure/listed/credit/record/index.html'
LIST_URL = 'https://www.szse.cn/api/report/ShowReport/data?SHOWTYPE=JSON&CATALOGID=1759_cxda&TABKEY=tab1&PAGENO={page}'
ROOT = Path('F:/data/m2610skilldep/法律/企业法务与合规/深交所处罚与处分记录_sd-974520100fa2/originals/sd-974520100fa2')
LEGACY_MANIFEST = ROOT / 'manifest.json'
RESUME_MANIFEST = ROOT / 'resume-manifest.json'
MAX_BYTES = 20 * 1024**3
GAP = (10.0, 15.0)  # 首轮 dl_t2_szse 使用的 Site(gap=(10, 15))
THROTTLE_TEXTS = ('访问过于频繁', '请求过于频繁', '操作过于频繁', '限制访问',
                  '访问频率', '请求频率', '限流', '频率过高',
                  'API rate limit exceeded', 'secondary rate limit', 'rate limit exceeded')
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')


class CrawlStop(RuntimeError):
    def __init__(self, message: str, code: int):
        super().__init__(message)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def pdf_url(ck: str) -> str | None:
    m = re.search(r"encode-open\s*=\s*['\"]([^'\"]+)", ck or '', re.I)
    return urljoin('https://reportdocs.static.szse.cn/', m.group(1)) if m else None


class SzseCrawler:
    def __init__(self, registry, root: Path, *, trial_limit: int | None = None):
        self.registry, self.root, self.trial_limit = registry, Path(root), trial_limit
        self.resume_manifest = self.root / 'resume-manifest.json'
        self.http = requests.Session()
        self.http.headers.update({'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) CodeYun-SkillDep',
                                  'Referer': SOURCE_URL})
        self.legacy = json.loads(LEGACY_MANIFEST.read_text('utf-8')) if root == ROOT and LEGACY_MANIFEST.is_file() else {'files': {}}
        self.m = (json.loads(RESUME_MANIFEST.read_text('utf-8')) if root == ROOT and RESUME_MANIFEST.is_file()
                  else {'material_id': MATERIAL_ID, 'files': {}})
        self.requests = 0
        self.last_request: float | None = None
        self.errors: list[str] = []
        self.rows_seen = 0
        if registry:
            assert_open(registry, SOURCE_URL)

    def used_bytes(self) -> int:
        # 首轮目录实测/manifest 汇总字节由用户给出的 61,215,591 作为保守基线。
        base = 61_215_591 if self.root == ROOT else 0
        return base + sum(int(e['size_bytes']) for e in self.m['files'].values())

    def request(self, url: str) -> requests.Response:
        if self.trial_limit is not None and self.requests >= self.trial_limit:
            raise CrawlStop(f'达到试跑请求上限 {self.trial_limit}', 0)
        if self.last_request is not None:
            time.sleep(max(0, self.last_request + random.uniform(*GAP) - time.time()))
        self.requests += 1
        try:
            response = self.http.get(url, timeout=60, stream=False)
        finally:
            self.last_request = time.time()
        reason = throttle_reason(response.status_code, response.content[:65536], expect_body=False)
        low = response.content[:65536].decode('utf-8', 'ignore').lower()
        if not reason:
            hit = next((t for t in THROTTLE_TEXTS if t.lower() in low), None)
            reason = f'正文含“{hit}”' if hit else None
        if reason:
            outcome = trip(self.registry, url, reason) if self.registry else {'trial_or_no_registry': True}
            raise CrawlStop(f'限流熔断：{reason}；{outcome}', 2)
        if any(t.lower() in low for t in CAPTCHA_TEXTS):
            raise CrawlStop(f'{url} 出现验证码，停止且不绕过', 3)
        if response.status_code in (401, 407):
            raise CrawlStop(f'{url} 需要登录（HTTP {response.status_code}）', 3)
        response.raise_for_status()
        return response

    def store(self, key: str, url: str, body: bytes, name: str, kind: str) -> None:
        if self.used_bytes() + len(body) > MAX_BYTES:
            raise CrawlStop(f'达到单素材 20GB 上限；余量 {max(0, MAX_BYTES-self.used_bytes())} 字节', 4)
        rel = f'files/{kind}/{name}'
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + '.part')
        tmp.write_bytes(body)
        os.replace(tmp, path)
        self.m['files'][key] = {'path': rel, 'source_url': url, 'size_bytes': len(body),
                                'sha256': hashlib.sha256(body).hexdigest(), 'fetched_at': now(), 'kind': kind}
        self.save()

    def save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.m.update(file_count=len(self.m['files']), updated_at=now())
        tmp = self.resume_manifest.with_name(self.resume_manifest.name + '.tmp')
        tmp.write_text(json.dumps(self.m, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(tmp, self.resume_manifest)

    def already_have(self, url: str) -> bool:
        legacy = self.legacy.get('files', {}).get(url)
        if legacy:
            path = self.root / legacy['path']
            if path.is_file() and path.stat().st_size == int(legacy['size_bytes']) and digest(path) == legacy['sha256']:
                return True
        entry = self.m['files'].get(url)
        if entry:
            path = self.root / entry['path']
            return path.is_file() and path.stat().st_size == entry['size_bytes'] and digest(path) == entry['sha256']
        return False

    def run(self) -> dict:
        out = {'material_id': MATERIAL_ID, 'rows': 0, 'downloaded': 0, 'skipped_existing': 0}
        try:
            first = self.request(LIST_URL.format(page=1))
            data = json.loads(first.content)
            if not isinstance(data, list) or not data or not data[0].get('metadata') or not isinstance(data[0].get('data'), list):
                raise CrawlStop('列表响应不是深交所预期 JSON', 1)
            pages = int(data[0]['metadata']['pagecount'])
            if self.trial_limit is not None:
                self.store('list:1', LIST_URL.format(page=1), first.content, 'page-001.json', 'list')
            for page in range(1, pages + 1):
                if page == 1:
                    page_data = data
                else:
                    resp = self.request(LIST_URL.format(page=page))
                    page_data = json.loads(resp.content)
                    if not isinstance(page_data, list) or not page_data or not isinstance(page_data[0].get('data'), list):
                        raise CrawlStop(f'第 {page} 页不是预期列表 JSON', 1)
                rows = page_data[0]['data']
                self.rows_seen += len(rows)
                if self.trial_limit is not None and page > 1:
                    self.store(f'list:{page}', LIST_URL.format(page=page), resp.content, f'page-{page:03d}.json', 'list')
                for row in rows:
                    url = pdf_url(row.get('ck', ''))
                    if not url:
                        continue
                    if self.already_have(url):
                        out['skipped_existing'] += 1
                        continue
                    if self.trial_limit is not None and self.requests >= self.trial_limit:
                        raise CrawlStop(f'达到试跑请求上限 {self.trial_limit}', 0)
                    try:
                        pdf = self.request(url)
                    except requests.HTTPError as exc:
                        if exc.response is not None and exc.response.status_code == 404:
                            self.errors.append(f'404 {url}')
                            continue
                        raise
                    if not pdf.content.startswith(b'%PDF'):
                        low = pdf.content[:65536].decode('utf-8', 'ignore').lower()
                        if any(t.lower() in low for t in CAPTCHA_TEXTS):
                            raise CrawlStop(f'{url} 出现验证码，停止且不绕过', 3)
                        raise CrawlStop(f'{url} 响应不是 PDF', 1)
                    if self.trial_limit is not None:
                        self.store(url, url, pdf.content, f'{hashlib.sha256(url.encode()).hexdigest()[:20]}.pdf', 'docs')
                    else:
                        self.store(url, url, pdf.content, f'{hashlib.sha256(url.encode()).hexdigest()[:20]}.pdf', 'docs')
                    out['downloaded'] += 1
                if self.trial_limit is not None:
                    break
            out['finished'] = self.trial_limit is None
        except CrawlStop as exc:
            out.update(stopped=str(exc), exit=exc.code)
        except SiteBlocked as exc:
            out.update(stopped=str(exc), exit=2)
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 404:
                self.errors.append(f'404 {exc.request.url}')
                out['stopped'] = '记录的源文件返回 HTTP 404；其余条目继续由重跑续采'
            else:
                out.update(stopped=f'{type(exc).__name__}: {exc}', exit=1)
        except Exception as exc:
            out.update(stopped=f'{type(exc).__name__}: {exc}', exit=1)
        finally:
            out.update(requests=self.requests, rows_seen=self.rows_seen, errors=self.errors,
                       bytes=self.used_bytes(), pending_pages=(pages if 'pages' in locals() else None))
            self.save()
        return out

    def register(self, out: dict) -> dict:
        missing = max(0, self.rows_seen - out['skipped_existing'] - out['downloaded'])
        remaining = max(0, MAX_BYTES - self.used_bytes())
        note = (f'深交所处罚与处分记录；已验证复用首轮已取 PDF，并续取未取文件；本轮访问列表 {out["rows_seen"]} 条，'
                f'复用 {out["skipped_existing"]} 份、续取 {out["downloaded"]} 份；20GB 单素材上限余量 {remaining} 字节。'
                '首轮报告的德威退两条 PDF 返回 HTTP 404，源站缺失项保留在 scope。')
        if out.get('stopped'):
            note += f'停止原因：{out["stopped"]}。'
        if self.errors:
            note += f'续采跳过 {len(self.errors)} 个 404 源文件。'
        rec = {'device_id': self.registry.device_id, 'device_name': self.registry.device_name,
               'status': 'partial' if out.get('stopped') or missing or self.errors else 'downloaded',
               'availability': 'windows_local', 'source_url': SOURCE_URL, 'path': self.root.as_posix(),
               'size_bytes': self.used_bytes(), 'manifest_path': self.resume_manifest.as_posix(),
               'manifest_sha256': digest(self.resume_manifest), 'finished_at': now(),
               'scope': {'items': out['skipped_existing'] + out['downloaded'], 'note': note[:1900]}}
        return register_and_verify(self.registry, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', type=Path, default=ROOT)
    args = ap.parse_args(argv)
    trial_n, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    trial = trial_n is not None and bool(trial_dir)
    if trial:
        crawler = SzseCrawler(None, Path(trial_dir), trial_limit=int(trial_n))
        result = crawler.run()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(result.get('exit', 0))
    from ..codehub import CodeHubSkillDep
    registry = CodeHubSkillDep()
    crawler = SzseCrawler(registry, args.root)
    result = crawler.run()
    if result.get('exit') in (1, 3):
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return result['exit']
    result['registration'] = crawler.register(result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(result.get('exit', 0)) if result['registration'].get('registered') else 1


if __name__ == '__main__':
    raise SystemExit(main())
