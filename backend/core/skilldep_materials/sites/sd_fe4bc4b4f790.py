"""北大开放研究数据平台 CSDA 子集续采（sd-fe4bc4b4f790）。

首轮 ``t23_api.py pku`` 只取到搜索页与 104 个数据集详情（1,592,460 字节，含
manifest），在下载第一个数据文件时因 SSL 错误中断。``listing_crawl`` 的列表项只支持
单个附件，而 Dataverse 每个数据集需先取详情再下载多个文件，故用本适配器。它复用首轮目录
``<pkg>/originals/sd-fe4bc4b4f790`` 与 ``manifest.json``：

* 已有且大小一致的搜索页/详情/数据文件直接跳过；
* 只补缺失的数据集详情与公开数据文件；
* ``restricted`` 文件需要平台登录或授权申请，不下载，只在 ``scope.note`` 记明；
* 单素材上限 20GB，超出部分不下载并写明余量；
* 请求串行、间隔沿用首轮 10–12 秒；403/412/429/限流文案立即
  ``site_guard.trip`` 熔断并停（退出码 2）；登录/验证码停且不熔断（退出码 3）；
* 结束用 ``register_and_verify`` 登记 ``downloaded`` 或 ``partial`` + ``scope.note`` 并读回。

试跑：同时设置 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与
``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时，只发列表第 1 页 + 2 条详情，产出写入该目录，
不写正式目录、不登记 CodeHub。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import random
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

try:
    import truststore

    truststore.inject_into_ssl()
except Exception:  # noqa: BLE001
    pass

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..site_guard import THROTTLE_TEXTS, SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-fe4bc4b4f790'
BASE = 'https://opendata.pku.edu.cn'
SOURCE_URL = BASE + '/dataverse/CSDA'
OUT = Path('F:/data/m2610skilldep/市场营销/市场营销研究与洞察/'
           '北大开放研究数据平台·中国社会调查数据库（CSDA）_sd-fe4bc4b4f790/originals/sd-fe4bc4b4f790')
SEARCH_URL = BASE + '/api/search?q=*&subtree=CSDA&type=dataset&per_page={per_page}&start={start}'
DETAIL_URL = BASE + '/api/datasets/:persistentId/?persistentId={gid}'
FILE_URL = BASE + '/api/access/datafile/{fid}?format=original'
GAP = (10.0, 12.0)
RETRY_WAIT = (60.0, 180.0)
TRIAL_RETRY_WAIT = (1.0, 2.0)
MAX_RETRIES = 2
MAX_CONSECUTIVE_ERRORS = 3
GB = 1024 ** 3
MAX_BYTES = 20 * GB
CHUNK = 1 << 18
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')
LOGIN_STATUSES = (401, 407)
TRANSIENT_STATUSES = (500, 502, 503, 504)
log = logging.getLogger('sd_fe4bc4b4f790')


class Stop(RuntimeError):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class Transient(RuntimeError):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def human(n: int) -> str:
    for unit, size in (('GB', GB), ('MB', 1024 ** 2), ('KB', 1024)):
        if n >= size:
            return f'{n / size:.2f}{unit}'
    return f'{n}B'


def safe_name(value: str, limit: int = 120) -> str:
    text = str(value or '')
    for ch in '\\/:*?"<>|':
        text = text.replace(ch, '_')
    text = ' '.join(text.split()).strip(' .')
    return text[:limit].strip(' .') or 'untitled'


def _wj(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


def _rj(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class CsdaCrawler:
    def __init__(self, registry, root: Path = OUT, *, max_bytes: int = MAX_BYTES,
                 max_requests: int | None = None, trial: bool = False):
        self.reg = registry
        self.root = Path(root)
        self.max_bytes = int(max_bytes)
        self.max_requests = max_requests
        self.trial = trial
        self.requests = 0
        self.last = 0.0
        self.consecutive_errors = 0
        self.stopped: str | None = None
        self.exit_code = 0
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': USER_AGENT,
                                     'Accept': 'application/json, text/plain, */*'})
        self.mpath = self.root / 'manifest.json'
        self.manifest: dict[str, Any] = _rj(self.mpath, {}) or {}
        if not isinstance(self.manifest.get('files'), dict):
            self.manifest['files'] = {}
        self.manifest.setdefault('material_id', MATERIAL_ID)
        self.files_rel = '' if trial else 'files'
        self.initial_disk = self.disk_bytes()
        self.stats: dict[str, Any] = {
            'search_pages': 0, 'datasets_total': 0, 'details': 0, 'missing_details': [],
            'public_files': 0, 'public_bytes': 0, 'fetched_files': 0, 'fetched_bytes': 0,
            'restricted_files': 0, 'restricted_bytes': 0, 'failed': [], 'over_cap': [],
            'over_cap_bytes': 0, 'pending': [], 'pending_bytes': 0, 'files_written': 0,
        }
        if self.reg is not None:
            assert_open(self.reg, SOURCE_URL)

    def bytes(self) -> int:
        return sum(int(e.get('size_bytes') or 0) for e in self.manifest['files'].values())

    def disk_bytes(self) -> int:
        if not self.root.exists():
            return 0
        return sum(p.stat().st_size for p in self.root.rglob('*')
                   if p.is_file() and not p.name.endswith(('.part', '.tmp')))

    def save(self) -> None:
        self.manifest.update(file_count=len(self.manifest['files']), payload_bytes=self.bytes(),
                             updated_at=now())
        if not self.trial:
            _wj(self.mpath, self.manifest)

    def rel(self, *parts: str) -> str:
        return '/'.join(([self.files_rel] if self.files_rel else []) + [p.strip('/') for p in parts])

    def have(self, key: str) -> dict[str, Any] | None:
        entry = self.manifest['files'].get(key)
        if not entry or entry.get('empty'):
            return None
        path = self.root / str(entry.get('path') or '')
        if path.is_file() and path.stat().st_size == entry.get('size_bytes'):
            return entry
        return None

    def json_have(self, key: str) -> Any | None:
        entry = self.have(key)
        if not entry:
            return None
        try:
            return json.loads((self.root / entry['path']).read_bytes())
        except Exception:  # noqa: BLE001
            return None

    def store_json(self, key: str, rel: str, body: bytes, url: str) -> Any:
        obj = json.loads(body)
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + '.part')
        tmp.write_bytes(body)
        os.replace(tmp, path)
        self.manifest['files'][key] = {
            'path': rel, 'source_url': url, 'size_bytes': len(body),
            'sha256': sha256_bytes(body), 'content_type': 'application/json', 'fetched_at': now()}
        self.stats['files_written'] += 1
        self.save()
        return obj

    def pace(self) -> None:
        wait = self.last + random.uniform(*GAP) - time.time()
        if wait > 0:
            time.sleep(wait)

    def retry_wait(self) -> float:
        return random.uniform(*(TRIAL_RETRY_WAIT if self.trial else RETRY_WAIT))

    def _request(self, url: str, *, stream: bool = False, timeout: float = 90) -> requests.Response:
        if self.reg is not None and self.requests and self.requests % 50 == 0:
            assert_open(self.reg, url)
        if self.max_requests is not None and self.requests >= self.max_requests:
            raise Stop(f'达到请求数上限 {self.max_requests}', 0)
        self.pace()
        self.requests += 1
        try:
            resp = self.session.get(url, timeout=timeout, stream=stream, allow_redirects=True)
        except requests.RequestException as exc:
            self.last = time.time()
            raise Transient(f'{type(exc).__name__}: {exc}'[:300]) from exc
        self.last = time.time()
        return resp

    def _trip(self, url: str, reason: str) -> None:
        record = trip(self.reg, url, reason) if self.reg is not None else {'tripped': False, 'trial': True}
        raise Stop(f'触发站点熔断：{reason} {url} -> {record}', 2)

    @staticmethod
    def _body_throttle(ctype: str, body: bytes) -> str | None:
        ctype = (ctype or '').lower()
        head = body[:65536].decode('utf-8', errors='ignore')
        if 'html' in ctype or 'text/plain' in ctype or body.lstrip()[:1] == b'<':
            return next((f'正文含「{t}」' for t in THROTTLE_TEXTS if t in head), None)
        if 'json' in ctype or body.lstrip()[:1] in (b'{', b'['):
            try:
                obj = json.loads(body)
            except Exception:  # noqa: BLE001
                return next((f'正文含「{t}」' for t in THROTTLE_TEXTS if t in head), None)
            if isinstance(obj, dict) and obj.get('status') not in (None, 'OK'):
                message = ' '.join(str(obj.get(k, '')) for k in ('status', 'message', 'error', 'detail'))
                return next((f'正文含「{t}」' for t in THROTTLE_TEXTS if t in message), None)
        return None

    def _check_json_response(self, resp: requests.Response, url: str) -> bytes:
        status = resp.status_code
        body = resp.content
        if status in LOGIN_STATUSES:
            raise Stop(f'{url} 需要登录（HTTP {status}），停止且不绕过', 3)
        if status in (403, 412, 429):
            self._trip(url, f'HTTP {status}')
        ctype = resp.headers.get('Content-Type', '')
        if reason := self._body_throttle(ctype, body):
            self._trip(url, reason)
        if status != 200:
            raise Transient(f'HTTP {status} {url}')
        if not body.strip():
            self._trip(url, '返回提示空白页')
        if 'html' in ctype.lower() or 'text/plain' in ctype.lower():
            low = body[:65536].decode('utf-8', errors='ignore').lower()
            if any(t.lower() in low for t in CAPTCHA_TEXTS):
                raise Stop(f'{url} 返回验证码页，停止且不绕过', 3)
        return body

    def fetch_json(self, key: str, rel: str, url: str, validate) -> Any | None:
        cached = self.json_have(key)
        if cached is not None and validate(cached):
            return cached
        for attempt in range(MAX_RETRIES + 1):
            try:
                resp = self._request(url)
                body = self._check_json_response(resp, url)
                try:
                    obj = json.loads(body)
                except Exception:  # noqa: BLE001
                    self.stats['failed'].append(f'JSON 解析失败 {url}')
                    return None
                if not validate(obj):
                    self.stats['failed'].append(f'内容不是预期 JSON {url}')
                    return None
                return self.store_json(key, rel, body, url)
            except Transient as exc:
                if attempt >= MAX_RETRIES:
                    self.stats['failed'].append(str(exc)[:200])
                    return None
                wait = self.retry_wait()
                log.info('重试 %d/%d %.0fs 后：%s', attempt + 1, MAX_RETRIES, wait, exc)
                time.sleep(wait)
        return None

    @staticmethod
    def valid_search(obj: Any) -> bool:
        return (isinstance(obj, dict) and obj.get('status') == 'OK'
                and isinstance(obj.get('data'), dict)
                and isinstance(obj['data'].get('items'), list)
                and isinstance(obj['data'].get('total_count'), int))

    @staticmethod
    def valid_detail(obj: Any) -> bool:
        data = obj.get('data') if isinstance(obj, dict) else None
        version = data.get('latestVersion') if isinstance(data, dict) else None
        return isinstance(version, dict) and isinstance(version.get('files'), list)

    def search_page(self, start: int, per_page: int) -> Any | None:
        key, rel = f'srch:{start}', self.rel('search', f'{start:05d}.json')
        url = SEARCH_URL.format(per_page=per_page, start=start)
        obj = self.fetch_json(key, rel, url, self.valid_search)
        if obj is not None:
            self.stats['search_pages'] += 1
        return obj

    def load_items(self, per_page: int) -> list[dict[str, Any]]:
        first = self.search_page(0, per_page)
        pages: dict[int, Any] = {0: first} if first is not None else {}
        if first is not None:
            total = int(first['data']['total_count'])
            if not self.trial:
                start = per_page
                while start < total:
                    page = self.search_page(start, per_page)
                    if page is None:
                        break
                    pages[start] = page
                    start += per_page
            else:
                total = min(total, len(first['data']['items']))
                pages = {0: first}
        items, seen = [], set()
        for start in sorted(pages):
            for item in pages[start]['data']['items']:
                gid = item.get('global_id')
                if gid and gid not in seen:
                    seen.add(gid)
                    items.append(item)
        if not items:
            items = [{'global_id': k[3:]} for k in self.manifest['files'] if k.startswith('ds:')]
        for key in self.manifest['files']:
            if key.startswith('ds:') and key[3:] not in seen:
                seen.add(key[3:])
                items.append({'global_id': key[3:]})
        self.stats['datasets_total'] = len(items)
        return items

    def dataset_detail(self, gid: str) -> Any | None:
        key, rel = f'ds:{gid}', self.rel('datasets', f'{safe_name(gid, 40)}.json')
        url = DETAIL_URL.format(gid=gid)
        obj = self.fetch_json(key, rel, url, self.valid_detail)
        if obj is None:
            self.stats['missing_details'].append(gid)
        else:
            self.stats['details'] += 1
        return obj

    @staticmethod
    def file_plan(gid: str, detail: Any) -> list[dict[str, Any]]:
        version = detail['data']['latestVersion']
        out = []
        for item in version.get('files') or []:
            data_file = item.get('dataFile') or {}
            fid = data_file.get('id')
            label = item.get('label') or data_file.get('filename') or (f'file_{fid}' if fid else 'file')
            size = int(data_file.get('filesize') or 0)
            out.append({
                'gid': gid, 'fid': fid, 'label': label, 'size': size,
                'restricted': bool(item.get('restricted') or data_file.get('restricted')),
                'content_type': data_file.get('contentType') or '',
            })
        return out

    def download_file(self, entry: dict[str, Any]) -> None:
        key = f'df:{entry["fid"]}'
        have = self.have(key)
        if have:
            self.stats['fetched_files'] += 1
            self.stats['fetched_bytes'] += int(have.get('size_bytes') or 0)
            self.consecutive_errors = 0
            return
        if self.trial:
            return
        size = int(entry['size'])
        if self.bytes() + size > self.max_bytes:
            self.stats['over_cap'].append(entry['label'])
            self.stats['over_cap_bytes'] += size
            return
        rel = self.rel('data', f'{entry["fid"]}_{safe_name(entry["label"], 60)}')
        dest = self.root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + '.part')
        url = FILE_URL.format(fid=entry['fid'])

        for attempt in range(MAX_RETRIES + 1):
            try:
                resp = self._request(url, stream=True, timeout=120)
            except Transient as exc:
                if attempt >= MAX_RETRIES:
                    self.stats['failed'].append(f'{entry["label"]}：{exc}'[:300])
                    self.consecutive_errors += 1
                    break
                time.sleep(self.retry_wait())
                continue

            status = resp.status_code
            if status in LOGIN_STATUSES:
                resp.close()
                raise Stop(f'{url} 需要登录（HTTP {status}），停止且不绕过', 3)
            if status in (403, 412, 429):
                body = resp.content[:65536]
                resp.close()
                self._trip(url, throttle_reason(status, body) or f'HTTP {status}')
            if status in TRANSIENT_STATUSES:
                ctype = resp.headers.get('Content-Type', '')
                body = resp.content[:65536]
                resp.close()
                if reason := self._body_throttle(ctype, body):
                    self._trip(url, reason)
                if attempt >= MAX_RETRIES:
                    self.stats['failed'].append(f'{entry["label"]}：HTTP {status}')
                    self.consecutive_errors += 1
                    break
                time.sleep(self.retry_wait())
                continue
            if status != 200:
                ctype = resp.headers.get('Content-Type', '')
                body = resp.content[:65536]
                resp.close()
                if reason := self._body_throttle(ctype, body):
                    self._trip(url, reason)
                self.stats['failed'].append(f'{entry["label"]}：HTTP {status}')
                self.consecutive_errors += 1
                break

            ctype = resp.headers.get('Content-Type', '')
            label_is_html = entry['label'].lower().endswith(('.html', '.htm'))
            if ('text/html' in ctype.lower() or 'application/xhtml' in ctype.lower()) and not label_is_html:
                body = resp.content[:65536]
                resp.close()
                low = body.decode('utf-8', errors='ignore').lower()
                if any(t.lower() in low for t in CAPTCHA_TEXTS):
                    raise Stop(f'{url} 返回验证码页，停止且不绕过', 3)
                if reason := self._body_throttle(ctype, body):
                    self._trip(url, reason)
                self.stats['failed'].append(f'{entry["label"]}：返回 HTML 而非文件')
                self.consecutive_errors += 1
                break

            part.unlink(missing_ok=True)
            digest, count, first = hashlib.sha256(), 0, True
            try:
                with part.open('wb') as fh:
                    for chunk in resp.iter_content(CHUNK):
                        if not chunk:
                            continue
                        if first:
                            first = False
                            if not label_is_html and ('html' in ctype.lower() or 'text/plain' in ctype.lower()):
                                low = chunk[:65536].decode('utf-8', errors='ignore').lower()
                                if any(t.lower() in low for t in CAPTCHA_TEXTS):
                                    raise Stop(f'{url} 返回验证码页，停止且不绕过', 3)
                        count += len(chunk)
                        if self.bytes() + count > self.max_bytes:
                            resp.close()
                            part.unlink(missing_ok=True)
                            self.stats['over_cap'].append(entry['label'])
                            self.stats['over_cap_bytes'] += size or count
                            return
                        digest.update(chunk)
                        fh.write(chunk)
            except Stop:
                part.unlink(missing_ok=True)
                resp.close()
                raise
            except Exception as exc:  # noqa: BLE001
                part.unlink(missing_ok=True)
                resp.close()
                if attempt >= MAX_RETRIES:
                    self.stats['failed'].append(f'{entry["label"]}：{type(exc).__name__}')
                    self.consecutive_errors += 1
                    break
                time.sleep(self.retry_wait())
                continue
            resp.close()
            if not count:
                part.unlink(missing_ok=True)
                self.stats['failed'].append(f'{entry["label"]}：空文件')
                self.consecutive_errors += 1
                break
            os.replace(part, dest)
            self.manifest['files'][key] = {
                'path': rel, 'source_url': url, 'size_bytes': count, 'sha256': digest.hexdigest(),
                'content_type': ctype, 'fetched_at': now(), 'dataset': entry['gid'],
                'label': entry['label']}
            self.save()
            self.stats['fetched_files'] += 1
            self.stats['fetched_bytes'] += count
            self.stats['files_written'] += 1
            self.consecutive_errors = 0
            log.info('已取 %s %s（累计 %s）', entry['label'], human(count), human(self.bytes()))
            return

        if self.consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
            raise Stop(f'连续 {self.consecutive_errors} 个公开文件下载失败，停止并登记 partial', 5)

    def run(self) -> dict[str, Any]:
        plans: list[dict[str, Any]] = []
        try:
            items = self.load_items(2 if self.trial else 100)
            if self.trial:
                for item in items[:2]:
                    gid = item.get('global_id')
                    if gid:
                        self.dataset_detail(gid)
                return self.summary()
            for item in items:
                gid = item.get('global_id')
                if not gid:
                    continue
                detail = self.dataset_detail(gid)
                if detail is None:
                    continue
                for entry in self.file_plan(gid, detail):
                    if entry['restricted']:
                        self.stats['restricted_files'] += 1
                        self.stats['restricted_bytes'] += entry['size']
                        continue
                    if not entry['fid']:
                        self.stats['failed'].append(f'{entry["label"]}：缺少 dataFile.id')
                        continue
                    self.stats['public_files'] += 1
                    self.stats['public_bytes'] += entry['size']
                    plans.append(entry)
            for entry in plans:
                self.download_file(entry)
        except SiteBlocked as exc:
            self.stopped, self.exit_code = str(exc), 2
            log.error('站点熔断：%s', exc)
        except Stop as exc:
            self.stopped, self.exit_code = str(exc), exc.code
            log.error('停止：%s', exc)
        except Exception as exc:  # noqa: BLE001
            self.stopped, self.exit_code = f'{type(exc).__name__}: {exc}', 1
            log.exception('失败：%s', exc)
        finally:
            pending = [e for e in plans if not self.have(f'df:{e["fid"]}')]
            self.stats['pending'] = [f'df:{e["fid"]}' for e in pending]
            self.stats['pending_bytes'] = sum(e['size'] for e in pending)
        return self.summary()

    def complete(self) -> bool:
        return (not self.stats['missing_details'] and not self.stats['pending']
                and not self.stats['failed'] and not self.stats['over_cap'])

    def summary(self) -> dict[str, Any]:
        return {
            'material_id': MATERIAL_ID, 'requests': self.requests,
            'datasets_total': self.stats['datasets_total'], 'details': self.stats['details'],
            'missing_details': self.stats['missing_details'][:20],
            'public_files': self.stats['public_files'], 'public_bytes': self.stats['public_bytes'],
            'fetched_files': self.stats['fetched_files'], 'fetched_bytes': self.stats['fetched_bytes'],
            'restricted_files': self.stats['restricted_files'],
            'restricted_bytes': self.stats['restricted_bytes'],
            'pending': len(self.stats['pending']), 'pending_bytes': self.stats['pending_bytes'],
            'over_cap': self.stats['over_cap'][:20], 'over_cap_bytes': self.stats['over_cap_bytes'],
            'failed': self.stats['failed'][:20],
            'payload_bytes': self.bytes(), 'disk_bytes': self.disk_bytes(),
            'files_written': self.stats['files_written'],
            'stopped': self.stopped, 'exit': self.exit_code,
        }

    def note(self) -> str:
        new_bytes = max(0, self.disk_bytes() - self.initial_disk)
        text = (f'北大开放研究数据平台 CSDA 子集续采：数据集 {self.stats["datasets_total"]} 个，'
                f'详情 {self.stats["details"]} 个；公开文件 {self.stats["public_files"]} 个 '
                f'{human(self.stats["public_bytes"])}，已取 {self.stats["fetched_files"]} 个 '
                f'{human(self.stats["fetched_bytes"])}（首轮已有 {self.initial_disk} 字节，'
                f'本轮新增 {new_bytes} 字节）；受限文件 {self.stats["restricted_files"]} 个 '
                f'{human(self.stats["restricted_bytes"])} 需平台登录/申请授权，未取。')
        if self.stats['missing_details']:
            text += f'缺少 {len(self.stats["missing_details"])} 个数据集详情。'
        if self.stats['pending']:
            text += (f'仍有 {len(self.stats["pending"])} 个公开文件 '
                     f'{human(self.stats["pending_bytes"])} 未取。')
        if self.stats['over_cap']:
            text += (f'超过 20GB 上限未取 {len(self.stats["over_cap"])} 个文件 '
                     f'{human(self.stats["over_cap_bytes"])}；'
                     f'当前余量 {human(max(0, self.max_bytes - self.bytes()))}。')
        elif self.stats['public_bytes'] + self.stats['restricted_bytes'] <= self.max_bytes:
            text += f'总量未超 20GB 上限（余量 {human(max(0, self.max_bytes - self.bytes()))}）。'
        if self.stats['failed']:
            text += f'失败 {len(self.stats["failed"])} 个：' + '；'.join(self.stats['failed'][:5]) + '。'
        if self.stopped:
            text += f'停止原因：{self.stopped}。'
        return text[:2000]

    def record(self) -> dict[str, Any]:
        self.save()
        status = 'downloaded' if self.complete() else 'partial'
        rec: dict[str, Any] = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name,
            'availability': 'windows_local', 'status': status,
            'path': self.root.as_posix(), 'size_bytes': self.disk_bytes(),
            'manifest_path': self.mpath.as_posix(),
            'manifest_sha256': sha256_file(self.mpath),
            'source_url': SOURCE_URL, 'finished_at': now(),
            'scope': {'items': len(self.manifest['files']), 'note': self.note()},
        }
        total = self.stats['public_bytes'] + self.stats['restricted_bytes']
        if total:
            rec['total_bytes'] = total
        return rec


def _trial_limits() -> tuple[int | None, Path | None]:
    raw_n, raw_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if not raw_n or not raw_dir:
        return None, None
    try:
        limit = max(1, int(raw_n))
    except ValueError:
        limit = 1
    return limit, Path(raw_dir)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='python -m backend.core.skilldep_materials.sites.sd_fe4bc4b4f790',
        description='北大开放研究数据平台 CSDA 子集续采（可续、熔断、20GB 上限）')
    parser.add_argument('--material', default=MATERIAL_ID, help='素材 ID（固定）')
    parser.add_argument('--root', type=Path, default=OUT)
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='单素材字节上限，默认 20GB')
    parser.add_argument('--max-requests', type=int, help='最多 HTTP 请求数（手工试跑用）')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

    trial_n, trial_dir = _trial_limits()
    if trial_n is not None and trial_dir is not None:
        crawler = CsdaCrawler(None, trial_dir, max_bytes=args.max_bytes,
                              max_requests=trial_n, trial=True)
        out = crawler.run()
        print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
        return 0 if out['files_written'] else 1

    from ..codehub import CodeHubSkillDep

    try:
        crawler = CsdaCrawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes,
                              max_requests=args.max_requests)
    except SiteBlocked as exc:
        print(json.dumps({'material_id': MATERIAL_ID, 'status': 'blocked', 'error': str(exc),
                          'exit': 2}, ensure_ascii=False, indent=1), flush=True)
        return 2
    out = crawler.run()
    if out['exit'] in (2, 3):
        print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
        return int(out['exit'])
    try:
        rec = crawler.record()
        result = register_and_verify(crawler.reg, MATERIAL_ID, rec)
        remote = result.get('remote_record') or {}
        out['status'] = rec['status']
        out['register'] = {k: v for k, v in result.items() if k != 'remote_record'}
        out['read_back'] = {'status': remote.get('status'), 'size_bytes': remote.get('size_bytes'),
                            'scope_items': (remote.get('scope') or {}).get('items'),
                            'scope_note': (remote.get('scope') or {}).get('note')}
        if not result.get('registered'):
            out['exit'] = 1
    except Exception as exc:  # noqa: BLE001
        out['register'] = {'registered': False, 'register_error': f'{type(exc).__name__}: {exc}'[:500]}
        out['exit'] = 1
    print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
    return int(out.get('exit') or 0)


if __name__ == '__main__':
    raise SystemExit(main())
