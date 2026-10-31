"""深圳市政府数据开放平台（sd-416b2c1d359f）公开目录续采适配器。

首轮只取了入口页与同页 2 个附件（13161426 字节）。本站数据集列表由
``POST /data/dataSet/findPage`` 返回（``dataList`` 是 JSON 字符串，总数在
``otherData.cityCount + countyCount``）；数据集详情、文件清单、字段说明分别由
``selectDataCatalogByResId``、``getFileList``、``getApiDocument`` /
``getPreviewDataItem`` 公开返回。数据集文件下载与数据接口需要登录/实名认证/
appKey，本模块不尝试绕过，只续采公开目录、字段和下载链接元数据，并在
``scope.note`` 写明余量。

请求间隔沿用首轮 10–20 秒；403/412/429/限流文案调用 ``site_guard.trip`` 熔断并停；
登录/验证码停止且不绕过；单素材上限 20GB。结束用 ``register_and_verify`` 登记
``partial`` + ``scope.note`` 并读回。

验收试跑：同时设置 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与
``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时，只取列表第 1 页和最多 2 个数据集，
产出写入该目录，不写正式目录，也不登记 CodeHub。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import random
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from ..acquire import register_and_verify
from ..codehub import CodeHubSkillDep
from ..download import USER_AGENT
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-416b2c1d359f'
BASE = 'https://opendata.sz.gov.cn'
SOURCE_URL = f'{BASE}/data/dataSet/toDataSet'
ROOT = Path('F:/data/m2610skilldep/数据分析/政务/深圳市政府数据开放平台_sd-416b2c1d359f/originals/sd-416b2c1d359f')
LIST_PATH = '/data/dataSet/findPage'
CATALOG_PATH = '/data/catalog/selectDataCatalogByResId'
FILES_PATH = '/data/dataSet/getFileList'
FIELDS_API_PATH = '/data/api/getApiDocument'
FIELDS_PREVIEW_PATH = '/data/dataSet/getPreviewDataItem'
PAGE_SIZE = 500
GAP = (10.0, 20.0)
RETRY_WAIT = (60.0, 180.0)
MAX_RETRIES = 2
GB = 1024 ** 3
MAX_BYTES = 20 * GB
TRIAL_DETAILS = 2
TRANSIENT_STATUSES = {500, 502, 503, 504}
TRANSIENT_ERRORS = (requests.Timeout, requests.ConnectionError,
                    requests.exceptions.ChunkedEncodingError)
LOGIN_TEXTS = ('请登陆后再试', '用户未登录', '请先登录', '请登录后', '未登录')
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')


class Stop(RuntimeError):
    """``code`` 0 = 试跑/字节上限正常收尾；1 = 失败；2 = 限流熔断；3 = 登录/验证码；4 = 20GB 上限。"""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def human(n: int) -> str:
    for unit, size in (('GB', GB), ('MB', 1024 ** 2), ('KB', 1024)):
        if n >= size:
            return f'{n / size:.2f}{unit}'
    return f'{n}B'


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _wj(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


def _rj(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def _safe_id(rid: str) -> str:
    return rid.replace('/', '_').replace('\\', '_')


def detail_url(rid: str) -> str:
    return f'{BASE}/data/dataSet/toDataDetails/{_safe_id(rid)}'


def _field_rows(fields: Any) -> list[dict[str, Any]]:
    if not isinstance(fields, list):
        return []
    return [x for x in fields if isinstance(x, dict)
            and (x.get('columnName') or x.get('field_name') or x.get('field_api_name'))]


def _api_context(fields: Any) -> str:
    if isinstance(fields, list):
        for x in fields:
            if isinstance(x, dict) and x.get('api_context'):
                return str(x['api_context'])
    return ''


class Crawler:
    def __init__(self, registry, root: Path, *, max_bytes: int = MAX_BYTES,
                 trial_limit: int | None = None):
        self.reg = registry
        self.root = Path(root)
        self.trial_limit = trial_limit
        self.trial = trial_limit is not None
        self.max_bytes = min(int(max_bytes), MAX_BYTES)
        self.data_dir = self.root if self.trial else self.root / 'files'
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.root / 'resume-state.json'
        self.manifest_path = self.root / 'resume-manifest.json'
        self.state = _rj(self.state_path, None) or {}
        self.state.setdefault('list_pages', {})
        self.state.setdefault('skipped', [])
        self.state['trial'] = self.trial
        self.used_bytes = sum(p.stat().st_size for p in self.root.rglob('*') if p.is_file())
        self.requests = 0
        self.last = 0.0
        self.details_this_run = 0
        self.datasets_done = self._count_done()
        self.stop: Stop | None = None
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': USER_AGENT,
            'Accept': 'application/json, text/plain, */*',
            'Accept-Language': 'zh-CN,zh;q=0.9',
            'X-Requested-With': 'XMLHttpRequest',
            'Referer': SOURCE_URL,
        })
        for part in self.data_dir.rglob('*.part'):
            try:
                part.unlink()
            except OSError:
                pass

    def _count_done(self) -> int:
        folder = self.data_dir / 'datasets'
        if not folder.is_dir():
            return 0
        return sum(1 for p in folder.glob('*.json') if self._record_ok(p))

    def _record_ok(self, path: Path) -> bool:
        rec = _rj(path, None)
        return (isinstance(rec, dict) and bool(rec.get('resId'))
                and 'catalog' in rec and 'files' in rec and 'fields' in rec)

    def _save_state(self) -> None:
        self.state.update(
            material_id=MATERIAL_ID,
            page_size=PAGE_SIZE,
            datasets_done=self.datasets_done,
            requests=self.requests,
            used_bytes=self.used_bytes,
            updated_at=now(),
        )
        if self.stop is not None:
            self.state['stop'] = str(self.stop)
            self.state['exit'] = self.stop.code
        _wj(self.state_path, self.state)

    def _write_bytes(self, path: Path, data: bytes) -> None:
        old = path.stat().st_size if path.is_file() else 0
        if self.used_bytes - old + len(data) > self.max_bytes:
            raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + '.tmp')
        tmp.write_bytes(data)
        os.replace(tmp, path)
        self.used_bytes += len(data) - old

    def _write_json(self, path: Path, data: Any) -> None:
        self._write_bytes(path, json.dumps(data, ensure_ascii=False, indent=1).encode('utf-8'))

    def _check(self, resp: requests.Response, *, expect_body: bool = True) -> None:
        body = resp.content
        reason = throttle_reason(resp.status_code, body, expect_body=expect_body)
        if reason:
            if self.reg is not None:
                trip(self.reg, resp.url or SOURCE_URL, reason)
            raise Stop(f'限流熔断 {reason}：{resp.url}', 2)
        if resp.status_code in (401, 402, 407):
            raise Stop(f'HTTP {resp.status_code}，需要登录/付费：{resp.url}', 3)
        if resp.status_code >= 400:
            raise Stop(f'HTTP {resp.status_code}：{resp.url}', 1)
        low = body[:65536].decode('utf-8', 'ignore')
        if any(t in low for t in LOGIN_TEXTS):
            raise Stop(f'出现登录要求，停止且不绕过：{resp.url}', 3)
        ctype = (resp.headers.get('Content-Type') or '').lower()
        if ('html' in ctype or body.lstrip().startswith(b'<')) and any(t.lower() in low.lower() for t in CAPTCHA_TEXTS):
            raise Stop(f'页面出现验证码，停止且不绕过：{resp.url}', 3)
        if expect_body and not body.strip():
            raise Stop(f'空响应：{resp.url}', 1)

    def _post(self, path: str, data: dict[str, Any], *, allow_404: bool = False,
              expect_body: bool = True) -> requests.Response:
        attempt = 0
        while True:
            if self.trial_limit is not None and self.requests >= self.trial_limit:
                raise Stop(f'达到试跑请求上限 {self.trial_limit}', 0)
            delay = random.uniform(*GAP) - (time.time() - self.last)
            if self.requests and delay > 0:
                time.sleep(delay)
            self.requests += 1
            try:
                resp = self.session.post(BASE + path, data=data, timeout=90)
                self.last = time.time()
            except TRANSIENT_ERRORS as exc:
                self.last = time.time()
                if self.trial or attempt >= MAX_RETRIES:
                    raise Stop(f'网络错误 {type(exc).__name__}: {exc}', 1) from exc
                wait = random.uniform(*RETRY_WAIT)
                time.sleep(wait)
                attempt += 1
                continue
            if resp.status_code in TRANSIENT_STATUSES and not self.trial and attempt < MAX_RETRIES:
                wait = random.uniform(*RETRY_WAIT)
                time.sleep(wait)
                attempt += 1
                continue
            if allow_404 and resp.status_code == 404:
                return resp
            self._check(resp, expect_body=expect_body)
            return resp

    def _post_json(self, path: str, data: dict[str, Any], *, allow_404: bool = False,
                   expect_body: bool = True) -> Any:
        resp = self._post(path, data, allow_404=allow_404, expect_body=expect_body)
        if resp.status_code == 404:
            return None
        try:
            return resp.json()
        except ValueError as exc:
            raise Stop(f'非 JSON 响应：{path}', 1) from exc

    def _list_page(self, page: int) -> tuple[dict[str, Any], Path]:
        rel = f'dataset-list/page-{page:03d}.json'
        path = self.data_dir / rel
        if path.is_file():
            data = _rj(path, None)
            if isinstance(data, dict) and data.get('dataList'):
                return data, path
        resp = self._post(LIST_PATH, {
            'pageNo': page,
            'pageSize': PAGE_SIZE,
            'sortType': '',
            'dataType': '',
            'domainId': '',
            'deptCode': '',
            'classifyType': '',
            'classifyId': '',
            'sourceTypeArray': '',
        })
        try:
            data = resp.json()
        except ValueError as exc:
            raise Stop(f'列表第 {page} 页非 JSON 响应', 1) from exc
        if not data.get('dataList'):
            raise Stop(f'列表第 {page} 页缺少 dataList', 1)
        self._write_json(path, data)
        return data, path

    @staticmethod
    def _page_items(data: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
        raw = data.get('dataList')
        try:
            body = json.loads(raw) if isinstance(raw, str) else (raw or {})
        except ValueError as exc:
            raise Stop('dataList 不是合法 JSON', 1) from exc
        items = body.get('list') or []
        other = body.get('otherData') or {}
        total = int(other.get('cityCount') or 0) + int(other.get('countyCount') or 0)
        if not total:
            total = int(body.get('count') or 0)
        return list(items), total

    def _dataset(self, item: dict[str, Any]) -> bool:
        rid = str(item.get('resId') or '').strip()
        if not rid:
            return False
        path = self.data_dir / 'datasets' / f'{_safe_id(rid)}.json'
        if self._record_ok(path):
            return False
        catalog = self._post_json(CATALOG_PATH, {'resId': rid}, allow_404=True)
        files = self._post_json(FILES_PATH, {
            'resId': rid, 'sourceType': '', 'fileName': '', 'sourceSuffix': '',
            'beginDate': '', 'endDate': '',
        }, allow_404=True, expect_body=False)
        if str(item.get('sourceType')) == '3':
            fields = self._post_json(FIELDS_API_PATH, {'resId': rid}, allow_404=True,
                                     expect_body=False)
            if not _field_rows(fields):
                alt = self._post_json(FIELDS_PREVIEW_PATH, {'resId': rid}, allow_404=True,
                                      expect_body=False)
                if _field_rows(alt):
                    fields = alt
        else:
            fields = self._post_json(FIELDS_PREVIEW_PATH, {'resId': rid}, allow_404=True,
                                     expect_body=False)
        files = files if isinstance(files, list) else []
        fields = fields if isinstance(fields, list) else []
        rec = {
            'material_id': MATERIAL_ID,
            'resId': rid,
            'detail_url': detail_url(rid),
            'source_url': SOURCE_URL,
            'fetched_at': now(),
            'list_item': item,
            'catalog': catalog,
            'files': files,
            'file_count': len(files),
            'fields': fields,
            'field_count': len(_field_rows(fields)),
            'api_context': _api_context(fields),
            'download_note': '文件下载与数据接口需登录/实名认证/appKey，本适配器只取公开元数据',
        }
        self._write_json(path, rec)
        return True

    def _rebuild_csv(self) -> None:
        rows = []
        folder = self.data_dir / 'datasets'
        for path in sorted(folder.glob('*.json')) if folder.is_dir() else []:
            rec = _rj(path, None)
            if not isinstance(rec, dict):
                continue
            item = rec.get('list_item') or {}
            cat = rec.get('catalog') or {}
            rows.append({
                'resId': rec.get('resId'),
                'id': item.get('id') or (cat.get('id') if isinstance(cat, dict) else ''),
                'resTitle': item.get('resTitle') or (cat.get('resTitle') if isinstance(cat, dict) else ''),
                'officeName': item.get('officeName') or (cat.get('officeName') if isinstance(cat, dict) else ''),
                'domainName': item.get('domainName') or (cat.get('domainName') if isinstance(cat, dict) else ''),
                'sourceType': item.get('sourceType') or (cat.get('sourceType') if isinstance(cat, dict) else ''),
                'openLevelName': item.get('openLevelName') or (cat.get('openLevelName') if isinstance(cat, dict) else ''),
                'recordTotal': item.get('recordTotal') or (cat.get('recordTotal') if isinstance(cat, dict) else ''),
                'dataUpdateTime': item.get('dataUpdateTime') or (cat.get('dataUpdateTime') if isinstance(cat, dict) else ''),
                'updateCycle': item.get('updateCycle') or (cat.get('updateCycle') if isinstance(cat, dict) else ''),
                'fileCount': rec.get('file_count') or 0,
                'fieldCount': rec.get('field_count') or 0,
                'apiContext': rec.get('api_context') or '',
                'json': path.relative_to(self.root).as_posix(),
            })
        if not rows:
            return
        path = self.data_dir / 'datasets.csv'
        tmp = path.with_name(path.name + '.tmp')
        with tmp.open('w', encoding='utf-8-sig', newline='') as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
        os.replace(tmp, path)

    def _write_manifest(self) -> None:
        files = {}
        for path in sorted(self.data_dir.rglob('*')):
            if not path.is_file():
                continue
            rel = path.relative_to(self.root).as_posix()
            files[rel] = {'path': rel, 'size_bytes': path.stat().st_size,
                          'sha256': sha256_bytes(path.read_bytes())}
        state_rel = self.state_path.relative_to(self.root).as_posix()
        files[state_rel] = {'path': state_rel, 'size_bytes': self.state_path.stat().st_size,
                            'sha256': sha256_bytes(self.state_path.read_bytes())}
        _wj(self.manifest_path, {
            'material_id': MATERIAL_ID,
            'source_url': SOURCE_URL,
            'files': files,
            'file_count': len(files),
            'payload_bytes': sum(x['size_bytes'] for x in files.values()),
            'datasets_done': self.datasets_done,
            'updated_at': now(),
        })

    def run(self) -> dict[str, Any]:
        try:
            if self.reg is not None:
                assert_open(self.reg, SOURCE_URL)
            page = 1
            pages = None
            while True:
                data, path = self._list_page(page)
                items, total = self._page_items(data)
                if total:
                    self.state['total'] = total
                    pages = max(1, math.ceil(total / PAGE_SIZE))
                    self.state['pages'] = pages
                self.state['list_pages'][str(page)] = path.relative_to(self.root).as_posix()
                self._save_state()
                for item in items:
                    if self.trial_limit is not None and self.details_this_run >= TRIAL_DETAILS:
                        break
                    if self._dataset(item):
                        self.details_this_run += 1
                        self.datasets_done = self._count_done()
                        self._save_state()
                if self.trial_limit is not None:
                    break
                if pages is not None and page >= pages:
                    break
                if pages is None and not items:
                    break
                page += 1
            self.state['list_complete'] = (pages is not None and page >= pages)
        except Stop as exc:
            self.stop = exc
        except SiteBlocked as exc:
            self.stop = Stop(f'站点熔断中：{exc}', 2)
        except Exception as exc:  # noqa: BLE001
            self.stop = Stop(f'{type(exc).__name__}: {exc}', 1)
        finally:
            self.datasets_done = self._count_done()
            try:
                self._rebuild_csv()
            except Exception as exc:  # noqa: BLE001
                self.state.setdefault('warnings', []).append(f'CSV 生成失败：{exc}')
            self._save_state()
            try:
                self._write_manifest()
            except Exception as exc:  # noqa: BLE001
                self.state.setdefault('warnings', []).append(f'manifest 生成失败：{exc}')
                self._save_state()
        return {
            'material_id': MATERIAL_ID,
            'requests': self.requests,
            'datasets_done': self.datasets_done,
            'total': self.state.get('total'),
            'pages': self.state.get('pages'),
            'bytes': self.used_bytes,
            'trial': self.trial,
            'stop': str(self.stop) if self.stop else None,
            'exit': self.stop.code if self.stop else 0,
        }

    def _complete(self) -> bool:
        total = int(self.state.get('total') or 0)
        return bool(self.state.get('list_complete') and total and self.datasets_done >= total
                    and not self.state.get('skipped'))

    def note(self) -> str:
        total = int(self.state.get('total') or 0)
        pages = self.state.get('pages') or 0
        text = (f'深圳市政府数据开放平台公开目录续采：POST findPage 逐页取数据集列表，'
                f'每个数据集保存目录信息、文件清单、字段说明和下载链接元数据；'
                f'已取 {self.datasets_done}/{total or "?"} 个数据集（{pages or "?"} 页，累计 '
                f'{self.used_bytes} 字节，本次 {self.requests} 次请求）。')
        if not self._complete():
            text += '列表/数据集尚未走完，重跑本适配器按页续采。'
        remaining = max(self.max_bytes - self.used_bytes, 0)
        text += ('数据集文件下载与数据接口需登录/实名认证/appKey，未取；平台预估全量约 '
                 f'583680MB，单素材上限 20GB，已用 {human(self.used_bytes)}，'
                 f'余量 {human(remaining)}。')
        if self.stop is not None:
            text += f'停止：{self.stop}。'
        if self.used_bytes >= self.max_bytes:
            text += '已达单素材 20GB 上限，剩余额度 0。'
        return text[:2000]

    def record(self) -> dict[str, Any]:
        self._save_state()
        return {
            'device_id': self.reg.device_id,
            'device_name': self.reg.device_name,
            'status': 'partial',
            'availability': 'windows_local',
            'path': self.root.as_posix(),
            'size_bytes': self.used_bytes,
            'manifest_path': self.manifest_path.as_posix(),
            'manifest_sha256': sha256_bytes(self.manifest_path.read_bytes()),
            'source_url': SOURCE_URL,
            'finished_at': now(),
            'scope': {'items': self.datasets_done, 'note': self.note()},
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='python -m backend.core.skilldep_materials.sites.sz_opendata',
        description='深圳市政府数据开放平台公开目录续采（可重跑、慢速、熔断）')
    parser.add_argument('--root', type=Path, default=ROOT,
                        help='正式产出目录，默认沿用首轮 originals/sd-416b2c1d359f')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='单素材字节上限，默认 20GB')
    parser.add_argument('--no-register', action='store_true', help='只抓取，不登记 CodeHub')
    args = parser.parse_args(argv)

    trial_n = int(os.environ.get('SKILLDEP_RESUME_TRIAL') or 0)
    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if trial_n and trial_dir:
        crawler = Crawler(None, Path(trial_dir), max_bytes=args.max_bytes, trial_limit=trial_n)
        out = crawler.run()
        print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
        return int(out.get('exit') or 0)

    registry = None
    if not args.no_register:
        try:
            registry = CodeHubSkillDep()
            assert_open(registry, SOURCE_URL)
        except SiteBlocked as exc:
            print(json.dumps({'material_id': MATERIAL_ID, 'error': f'站点熔断中：{exc}'},
                             ensure_ascii=False), flush=True)
            return 2
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({'material_id': MATERIAL_ID, 'error': f'CodeHub 初始化失败：{exc}'},
                             ensure_ascii=False), flush=True)
            return 1

    crawler = Crawler(registry, Path(args.root), max_bytes=args.max_bytes)
    out = crawler.run()
    code = int(out.get('exit') or 0)
    if registry is not None and code not in (2, 3):
        try:
            result = register_and_verify(registry, MATERIAL_ID, crawler.record())
            out['register'] = {k: v for k, v in result.items() if k != 'remote_record'}
            if not result.get('registered'):
                code = max(code, 1)
        except Exception as exc:  # noqa: BLE001
            out['register'] = {'registered': False, 'error': f'{type(exc).__name__}: {exc}'}
            code = max(code, 1)
    print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
    return code


if __name__ == '__main__':
    raise SystemExit(main())
