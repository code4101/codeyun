"""续采上交所发行上市审核项目库（sd-55735b38611b）。

列表由 commonSoaQuery.do / SH_XM_LB 按 pageNo 分页；每个项目的 GP_COMMON_FILE_SEARCH
结果列出披露文件。请求串行且间隔 10–20 秒，遇限流立即熔断。SKILLDEP_RESUME_TRIAL
模式只写试跑目录、不联系 CodeHub，并严格限制 HTTP 请求数。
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
from itertools import chain
from pathlib import Path
from urllib.parse import urljoin

import requests

from ..acquire import register_and_verify
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MID = 'sd-55735b38611b'
SOURCE = 'https://www.sse.com.cn/listing/renewal/ipo/'
API = 'https://query.sse.com.cn/commonSoaQuery.do'
STATIC = 'https://static.sse.com.cn/stock'
ROOT = Path('F:/data/m2610skilldep/法律/非诉律师/上交所发行上市审核项目库（科创板等）_sd-55735b38611b/originals/sd-55735b38611b')
GB = 1024 ** 3
CAP = 20 * GB
GAP = (10.0, 20.0)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def dump(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, path)


class CrawlStop(RuntimeError):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class Crawler:
    def __init__(self, root: Path, *, trial: bool = False, request_limit: int | None = None,
                 max_bytes: int = CAP):
        self.root, self.trial, self.request_limit = root, trial, request_limit
        self.max_bytes = min(max_bytes, CAP)
        self.files = root / 'files'
        manifest_path = root / 'manifest.json'
        if not trial and manifest_path.is_file():
            self.manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        else:
            self.manifest = {'material_id': MID, 'files': {}}
        self.manifest.setdefault('files', {})
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/129.0 Safari/537.36',
                                     'Referer': SOURCE})
        self.registry = None
        self.n = 0
        self.last_request = 0.0
        self.items: dict[str, dict] = {}
        self.errors: list[str] = []
        self.total: int | None = None

    def request(self, params: dict, label: str) -> dict:
        if self.request_limit is not None and self.n >= self.request_limit:
            raise CrawlStop('达到试跑请求数上限', 0)
        if self.n:
            time.sleep(max(0, self.last_request + random.uniform(*GAP) - time.monotonic()))
        callback = f'jQuery{int(time.time() * 1000)}{self.n}'
        query = {**params, 'jsonCallBack': callback}
        self.n += 1
        try:
            response = self.session.get(API, params=query, timeout=60)
        except requests.RequestException as exc:
            self.last_request = time.monotonic()
            raise CrawlStop(f'网络请求失败：{exc}') from exc
        self.last_request = time.monotonic()
        if reason := throttle_reason(response.status_code, response.content):
            if self.registry:
                trip(self.registry, API, reason)
            raise CrawlStop(f'限流熔断 {reason}')
        response.raise_for_status()
        text = response.text.strip()
        if any(s.lower() in text.lower() for s in ('验证码', 'captcha', '人机验证', '登录后')):
            raise CrawlStop(f'接口要求验证码/登录，停止：{label}', 3)
        match = re.fullmatch(r'\s*[\w$.]+\s*\((.*)\)\s*;?\s*', text, re.S)
        if not match:
            raise CrawlStop(f'{label} 不是有效 JSONP 数据：{text[:160]}')
        try:
            data = json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            raise CrawlStop(f'{label} JSONP 内容无效') from exc
        if not isinstance(data, dict) or data.get('success') is False or 'result' not in data:
            raise CrawlStop(f'{label} 未返回目标项目数据')
        return data

    def request_file(self, url: str) -> requests.Response:
        if self.request_limit is not None and self.n >= self.request_limit:
            raise CrawlStop('达到试跑请求数上限', 0)
        if self.n:
            time.sleep(max(0, self.last_request + random.uniform(*GAP) - time.monotonic()))
        self.n += 1
        try:
            response = self.session.get(url, timeout=90, stream=True)
        except requests.RequestException as exc:
            self.last_request = time.monotonic()
            raise CrawlStop(f'文件请求失败：{type(exc).__name__}: {exc}') from exc
        self.last_request = time.monotonic()
        if reason := throttle_reason(response.status_code, b''):
            if self.registry:
                trip(self.registry, url, reason)
            response.close()
            raise CrawlStop(f'限流熔断 {reason}: {url}')
        response.raise_for_status()
        return response

    def save_json(self, rel: str, data: dict, url: str) -> None:
        body = (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
        target = self.root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
        self.manifest['files'][url] = {'path': rel.replace('\\', '/'), 'source_url': url,
                                       'size_bytes': len(body), 'sha256': hashlib.sha256(body).hexdigest(),
                                       'content_type': 'application/json', 'fetched_at': now()}

    def fetch_list_pages(self) -> list[dict]:
        all_rows = []
        page, page_count = 1, 1
        while page <= page_count:
            data = self.request({'sqlId': 'SH_XM_LB', 'keyword': '', 'issueMarketType': '1,2',
                                 'currStatus': '', 'province': '', 'csrcCode': '', 'auditApplyDateBegin': '',
                                 'auditApplyDateEnd': '', 'order': 'updateDate|desc,stockAuditNum|desc',
                                 'isPagination': 'true', 'pageHelp.cacheSize': 1, 'pageHelp.beginPage': page,
                                 'pageHelp.endPage': page, 'pageHelp.pageSize': 25, 'pageHelp.pageNo': page},
                                f'项目列表第 {page} 页')
            rows = data.get('pageHelp', {}).get('data') or data.get('result') or []
            if not isinstance(rows, list):
                raise CrawlStop('列表响应中的项目数据格式错误')
            if page == 1:
                try:
                    self.total = int(data['pageHelp'].get('total'))
                    page_count = int(data['pageHelp'].get('pageCount') or 1)
                except (TypeError, ValueError):
                    raise CrawlStop('列表响应缺少分页总数')
                if self.trial:
                    page_count = 1
            if not rows:
                break
            url = f'{API}?sqlId=SH_XM_LB&pageHelp.pageNo={page}'
            rel = f'files/list/page-{page:05d}.json'
            if not self.trial:
                self.save_json(rel, data, url)
            else:
                dump(self.root / rel, data)
            all_rows.extend(rows)
            page += 1
        return all_rows

    def acquire(self) -> dict:
        if not self.trial:
            from ..codehub import CodeHubSkillDep
            self.registry = CodeHubSkillDep()
            assert_open(self.registry, SOURCE)
        state = {'status': 'running', 'started_at': now(), 'errors': self.errors}
        stop_code = 0
        try:
            rows = self.fetch_list_pages()
            for row in rows:
                audit_id = str(row.get('stockAuditNum') or '')
                if not audit_id:
                    continue
                self.items[audit_id] = row
                if self.request_limit is not None and self.n >= self.request_limit:
                    break
                detail_url = f'{SOURCE}index_listing_detail.shtml?auditId={audit_id}'
                if not self.trial and detail_url in self.manifest['files'] and (self.root / self.manifest['files'][detail_url]['path']).is_file():
                    continue
                detail = self.request({'sqlId': 'GP_COMMON_FILE_SEARCH', 'auditId': audit_id,
                                      'marketType': '1,2', 'isPagination': 'false'}, f'项目 {audit_id} 文件清单')
                rel = f'files/projects/{audit_id}/documents.json'
                if self.trial:
                    dump(self.root / rel, detail)
                else:
                    self.save_json(rel, detail, detail_url)
                for doc in detail.get('result') or []:
                    file_path = (doc.get('filePath') or '').strip()
                    if not file_path:
                        continue
                    file_url = urljoin(STATIC + '/', file_path.lstrip('/'))
                    if file_url in self.manifest['files']:
                        ent = self.manifest['files'][file_url]
                        if (self.root / ent.get('path', '')).is_file():
                            continue
                    if self.request_limit is not None and self.n >= self.request_limit:
                        break
                    if self.trial:
                        continue
                    used = sum(int(v.get('size_bytes', 0)) for v in self.manifest['files'].values())
                    if used >= self.max_bytes:
                        raise CrawlStop('达到单素材 20GB 上限', 4)
                    resp = self.request_file(file_url)
                    suffix = Path(file_path.split('?', 1)[0]).suffix or '.bin'
                    relfile = f'files/projects/{audit_id}/{hashlib.sha256(file_url.encode()).hexdigest()[:16]}{suffix}'
                    target = self.root / relfile
                    target.parent.mkdir(parents=True, exist_ok=True)
                    size, digest = 0, hashlib.sha256()
                    chunks = resp.iter_content(256 * 1024)
                    first = next(chunks, b'')
                    first_text = first[:65536].decode('utf-8', errors='ignore')
                    if reason := throttle_reason(resp.status_code, first):
                        resp.close()
                        if self.registry:
                            trip(self.registry, file_url, reason)
                        raise CrawlStop(f'限流熔断 {reason}: {file_url}')
                    if any(token.lower() in first_text.lower() for token in ('验证码', 'captcha', '人机验证', '登录后')):
                        resp.close()
                        raise CrawlStop(f'文件响应要求验证码/登录，停止且不绕过：{file_url}', 3)
                    if 'text/html' in (resp.headers.get('Content-Type') or '').lower():
                        resp.close()
                        raise CrawlStop(f'文件链接返回 HTML 页面而非文件，停止：{file_url}')
                    with target.open('wb') as fh:
                        for chunk in chain((first,), chunks):
                            if not chunk:
                                continue
                            size += len(chunk)
                            if used + size > self.max_bytes:
                                target.unlink(missing_ok=True)
                                raise CrawlStop('即将超过单素材 20GB 上限', 4)
                            digest.update(chunk)
                            fh.write(chunk)
                    resp.close()
                    self.manifest['files'][file_url] = {'path': relfile, 'source_url': file_url,
                        'size_bytes': size, 'sha256': digest.hexdigest(), 'content_type': resp.headers.get('Content-Type'),
                        'fetched_at': now(), 'audit_id': audit_id, 'title': doc.get('fileTitle')}
                if not self.trial:
                    self.save_manifest()
            state.update(status='done', projects_seen=len(rows), total=self.total)
        except CrawlStop as exc:
            state.update(status='stopped', stopped_reason=str(exc))
            stop_code = exc.code
        except SiteBlocked as exc:
            state.update(status='stopped', stopped_reason=str(exc))
            stop_code = 2
        except Exception as exc:
            state.update(status='failed', error=f'{type(exc).__name__}: {exc}')
            stop_code = 1
        finally:
            if not self.trial:
                self.save_manifest()
                self.register(state)
        state.update(requests=self.n, finished_at=now())
        return {**state, 'exit': stop_code}

    def save_manifest(self) -> None:
        self.manifest.update(file_count=len(self.manifest['files']),
                             payload_bytes=sum(int(v.get('size_bytes', 0)) for v in self.manifest['files'].values()),
                             updated_at=now())
        dump(self.root / 'manifest.json', self.manifest)

    def register(self, state: dict) -> None:
        from ..progress import report_downloading
        report_downloading(self.registry, MID, self.root,
                          sum(int(v.get('size_bytes', 0)) for v in self.manifest['files'].values()), source_url=SOURCE)
        remaining_mb = max(0, 204800 - 20480)
        existing_ids = {k.rsplit('auditId=', 1)[-1] for k in self.manifest['files'] if 'auditId=' in k}
        complete = state.get('status') == 'done' and self.total is not None and len(self.items) >= self.total
        note = (f'审核项目库分页及项目文件续采：已登记 {len(existing_ids)} 个项目详情/文件入口，'
                f'列表累计识别 {len(self.items)} 项/共 {self.total if self.total is not None else "未知"} 项。')
        if not complete:
            note += f' 未完成范围需重跑续采；单素材上限 20GB，预估总量 204800MB，超出本素材上限余量约 {remaining_mb}MB（180GB）。'
        record = {'device_id': self.registry.device_id, 'device_name': self.registry.device_name,
                  'availability': 'windows_local', 'status': 'downloaded' if complete else 'partial',
                  'source_url': SOURCE, 'path': self.root.as_posix(),
                  'size_bytes': self.manifest['payload_bytes'], 'manifest_path': (self.root / 'manifest.json').as_posix(),
                  'manifest_sha256': hashlib.sha256((self.root / 'manifest.json').read_bytes()).hexdigest(),
                  'finished_at': now(), 'scope': {'items': len(self.manifest['files']), 'total': self.total,
                                                   'note': note}}
        register_and_verify(self.registry, MID, record)


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument('--root', type=Path, default=ROOT)
    p.add_argument('--max-bytes', type=int, default=CAP)
    args = p.parse_args(argv)
    trial_n, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    trial = bool(trial_n and trial_dir)
    try:
        limit = int(trial_n) if trial else None
    except ValueError:
        print('SKILLDEP_RESUME_TRIAL 必须是正整数', file=sys.stderr)
        return 2
    if trial and limit < 1:
        print('SKILLDEP_RESUME_TRIAL 必须是正整数', file=sys.stderr)
        return 2
    root = Path(trial_dir) if trial else args.root
    out = Crawler(root, trial=trial, request_limit=limit, max_bytes=args.max_bytes).acquire()
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return out['exit']


if __name__ == '__main__':
    raise SystemExit(main())
