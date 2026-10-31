"""品友互动 iPinYou RTB 数据集续采（sd-ccf18ef727b2）：百度网盘分享。

首轮只取了入口页与同页附件 1/2 个。本适配器沿用首轮目录，从百度网盘分享
（surl=kTwX2mF）递归续取全部文件，跳过已校验文件；百度网盘分享接口需
User-Agent: pan.baidu.com，请求间隔 10-20 秒。单素材上限 20GB，超出部分在
scope.note 写明余量。403/412/429 或限流文案用 site_guard.trip 熔断并停；
需要登录/付费/验证码时停止且不绕过。试跑环境变量 SKILLDEP_RESUME_TRIAL /
SKILLDEP_RESUME_TRIAL_DIR 生效时只发有限请求，写入试跑目录且不登记 CodeHub。
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import random
import re
import string
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from ..acquire import register_and_verify
from ..download import sha256_file
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-ccf18ef727b2'
NAME = '品友互动 iPinYou 实时竞价（RTB）全球算法大赛数据'
ROOT = Path(r'F:\data\m2610skilldep\市场营销\媒介策划与投放\品友互动 iPinYou 实时竞价（RTB）全球算法大赛数据_sd-ccf18ef727b2')
ORIGINALS = ROOT / 'originals' / MATERIAL_ID
SURL = 'kTwX2mF'
SHARE_ID = '766486107'
UK = '3037373637'
SITE_URL = 'https://pan.baidu.com/'
SHARE_PAGE = 'https://pan.baidu.com/s/1kTwX2mF'
LIST_URL = 'https://pan.baidu.com/share/list'
TPLCONFIG_URL = 'https://pan.baidu.com/share/tplconfig'
SHAREDL_URL = 'https://pan.baidu.com/api/sharedownload'
UA = 'pan.baidu.com'
GAP = (10.0, 20.0)
RETRY_WAIT = (60.0, 180.0)
MAX_RETRIES = 2
MAX_BYTES = 20 * 1024 ** 3
BLOCK_TEXTS = ('访问过于频繁', '请求过于频繁', '操作过于频繁', '限制访问', 'need verify', 'need_verify')
THROTTLE_STATUSES = (403, 412, 429)
TRANSIENT_STATUSES = (500, 502, 503, 504)
CHUNK = 1 << 18
TRIAL_FILE_LIMIT = 2
log = logging.getLogger(MATERIAL_ID)


class StopRun(Exception):
    def __init__(self, reason: str, throttle: bool = False):
        super().__init__(reason)
        self.throttle = throttle


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _wj(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


def _rj(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default


def _safe(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .') or 'file'


def _rand_logid() -> str:
    return base64.b64encode(''.join(random.choices(string.ascii_letters + string.digits, k=18)).encode()).decode()


class Crawler:
    def __init__(self, out_dir: Path, trial: bool, budget: int):
        self.out_dir = out_dir
        self.files_dir = out_dir / 'files'
        self.trial = trial
        self.budget = budget
        self.requests_used = 0
        self.requested = False
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': UA, 'Referer': SHARE_PAGE})
        self.manifest_path = out_dir / 'manifest.json'
        self.state_path = out_dir / 'state.json'
        self.manifest = _rj(self.manifest_path, None) or {
            'material_id': MATERIAL_ID, 'name': NAME, 'files': {}}
        self.state = _rj(self.state_path, {})
        self.files_dir.mkdir(parents=True, exist_ok=True)
        self.total_listed = 0
        self.downloaded_files = 0
        self.skipped: list[dict[str, Any]] = list(self.state.get('skipped') or [])
        self.consecutive_errors = 0
        self.registry = None
        if not trial:
            from ..codehub import CodeHubSkillDep
            self.registry = CodeHubSkillDep()
            assert_open(self.registry, SITE_URL)

    # ---- http ----
    def _budget_ok(self) -> bool:
        if self.trial and self.requests_used >= self.budget:
            return False
        return True

    def _request(self, method: str, url: str, **kw) -> requests.Response:
        if not self._budget_ok():
            raise StopRun('试跑请求预算已用完', throttle=False)
        if self.requested:
            time.sleep(random.uniform(*GAP))
        self.requested = True
        self.requests_used += 1
        try:
            resp = self.session.request(method, url, timeout=120, **kw)
        except (requests.Timeout, requests.ConnectionError) as exc:
            raise StopRun(f'网络异常：{exc}', throttle=False)
        body = resp.content
        if resp.status_code in THROTTLE_STATUSES:
            reason = f'HTTP {resp.status_code}'
            if self.registry is not None:
                trip(self.registry, SITE_URL, reason)
            raise StopRun(reason, throttle=True)
        text = body[:65536].decode('utf-8', errors='ignore')
        hit = next((t for t in BLOCK_TEXTS if t in text), None)
        if hit:
            reason = f'正文含“{hit}”'
            if self.registry is not None and hit != 'need verify':
                trip(self.registry, SITE_URL, reason)
            raise StopRun(reason, throttle=(hit != 'need verify'))
        if resp.status_code in TRANSIENT_STATUSES:
            raise StopRun(f'HTTP {resp.status_code}', throttle=False)
        resp.raise_for_status()
        return resp

    def _retry(self, fn):
        for attempt in range(MAX_RETRIES + 1):
            try:
                return fn()
            except StopRun as exc:
                if exc.throttle:
                    raise
                if attempt >= MAX_RETRIES:
                    raise
                time.sleep(random.uniform(*RETRY_WAIT))

    # ---- baidu pan ----
    def _tplconfig(self) -> tuple[str, str]:
        def fn():
            logid = _rand_logid()
            r = self._request('GET', TPLCONFIG_URL, params={
                'surl': SURL, 'fields': 'sign,timestamp', 'channel': 'chunlei',
                'web': '1', 'app_id': '250528', 'clienttype': '0',
                'bdstoken': '', 'logid': logid})
            d = r.json()
            if d.get('errno') not in (0, None):
                raise StopRun(f"tplconfig errno={d.get('errno')} {d.get('errmsg')}", throttle=(d.get('errno') == 9019))
            data = d.get('data') or {}
            return data['sign'], str(data['timestamp']), logid
        return self._retry(fn)

    def _list_dir(self, path: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        page = 1
        while True:
            def fn():
                r = self._request('GET', LIST_URL, params={
                    'shorturl': SURL, 'dir': path, 'page': str(page), 'num': '100',
                    'order': 'name', 'desc': '0', 'shareid': SHARE_ID, 'uk': UK,
                    'bdstoken': '', 'channel': 'chunlei', 'web': '1',
                    'app_id': '250528', 'clienttype': '0'})
                d = r.json()
                if d.get('errno') not in (0, None):
                    raise StopRun(f"list errno={d.get('errno')} {d.get('errmsg')}", throttle=(d.get('errno') == 9019))
                return d
            d = self._retry(fn)
            lst = d.get('list') or []
            out.extend(lst)
            if len(lst) < 100:
                break
            page += 1
        return out

    def _sharedownload(self, fs_id: int, sign: str, ts: str, logid: str) -> str:
        def fn():
            post = {'encrypt': '0', 'product': 'share', 'uk': UK,
                    'primaryid': SHARE_ID, 'fid_list': f'[{fs_id}]'}
            url = (f'{SHAREDL_URL}?sign={sign}&timestamp={ts}&bdstoken=&channel=chunlei'
                   f'&web=1&app_id=250528&clienttype=0&logid={logid}')
            r = self._request('POST', url, data=post,
                             headers={'Content-Type': 'application/x-www-form-urlencoded'})
            d = r.json()
            if d.get('errno') not in (0, None):
                raise StopRun(f"sharedownload errno={d.get('errno')}", throttle=False)
            return d['list'][0]['dlink']
        return self._retry(fn)

    def _download(self, url: str, target: Path, max_bytes: int) -> tuple[int, str]:
        import hashlib
        part = target.with_name(target.name + '.part')
        resp = self._request('GET', url, stream=True)
        try:
            digest = hashlib.sha256()
            size = 0
            target.parent.mkdir(parents=True, exist_ok=True)
            with part.open('wb') as fh:
                for chunk in resp.iter_content(CHUNK):
                    if not chunk:
                        continue
                    size += len(chunk)
                    if size > max_bytes:
                        raise StopRun('超过剩余字节额度', throttle=False)
                    digest.update(chunk)
                    fh.write(chunk)
            os.replace(part, target)
            return size, digest.hexdigest()
        except StopRun:
            raise
        finally:
            part.unlink(missing_ok=True)

    # ---- walk ----
    def walk(self) -> None:
        # collect file entries recursively
        stack = ['/ipinyou.contest.dataset']
        file_entries: list[dict[str, Any]] = []
        # We'll process directories lazily to respect trial budget
        # First gather (limited) file list
        dirs_to_visit = ['/ipinyou.contest.dataset']
        visited_dirs = 0
        while dirs_to_visit:
            d = dirs_to_visit.pop(0)
            try:
                items = self._list_dir(d)
            except StopRun as exc:
                self._handle_stop(exc)
                return
            self.consecutive_errors = 0
            for it in items:
                if it.get('isdir') == 1:
                    dirs_to_visit.append(it['path'])
                else:
                    file_entries.append(it)
                    self.total_listed += 1
            if self.trial and len(file_entries) >= TRIAL_FILE_LIMIT:
                break

        # Trial: only first TRIAL_FILE_LIMIT files
        if self.trial:
            file_entries = file_entries[:TRIAL_FILE_LIMIT]

        used_bytes = sum(e['size_bytes'] + e.get('text_bytes', 0) for e in self.manifest['files'].values())
        files_downloaded_this = 0
        for entry in file_entries:
            if self.trial and files_downloaded_this >= TRIAL_FILE_LIMIT:
                break
            key = entry['path']
            if key in self.manifest['files'] and self._verified(key):
                continue
            if used_bytes >= MAX_BYTES:
                self.state['stopped_reason'] = 'max_bytes'
                break
            # trial max files not needed
            rel = 'files/' + entry['path'].lstrip('/').replace('/ipinyou.contest.dataset/', '', 1)
            # normalize: keep path under files/
            if not rel.startswith('files/'):
                rel = 'files/' + _safe(entry['server_filename'])
            target = self.out_dir / rel
            try:
                sign, ts, logid = self._tplconfig()
                dlink = self._sharedownload(entry['fs_id'], sign, ts, logid)
                size, sha = self._download(dlink, target, MAX_BYTES - used_bytes)
            except StopRun as exc:
                self._handle_stop(exc)
                return
            self.manifest['files'][key] = {
                'path': rel, 'source_url': SHARE_PAGE, 'size_bytes': size,
                'sha256': sha, 'fetched_at': _now(), 'baidu_path': entry['path']}
            self._save()
            used_bytes += size
            files_downloaded_this += 1
            self.downloaded_files += 1
            log.info('[%d] %d B %s', len(self.manifest['files']), size, entry['path'])

        self.state['status'] = 'done'
        self._save()

    def _verified(self, key: str) -> bool:
        e = self.manifest['files'].get(key)
        if not e:
            return False
        p = self.out_dir / e['path']
        return p.is_file() and p.stat().st_size == e['size_bytes'] and sha256_file(p) == e['sha256']

    def _save(self) -> None:
        files = self.manifest['files']
        self.manifest.update(file_count=len(files),
                            payload_bytes=sum(e['size_bytes'] for e in files.values()),
                            updated_at=_now())
        _wj(self.manifest_path, self.manifest)
        _wj(self.state_path, self.state)

    def _handle_stop(self, exc: StopRun) -> None:
        log.error('STOP: %s', exc)
        self.state['status'] = 'blocked' if exc.throttle else 'failed'
        if exc.throttle:
            self.state['blocked_at'] = _now()
            self.state['blocked_reason'] = str(exc)
            if self.registry is not None:
                self.state['site_block'] = trip(self.registry, SITE_URL, str(exc))
        else:
            self.state['error'] = str(exc)[:500]
        self.state['finished_at'] = _now()
        self._save()

    def register(self) -> None:
        if self.trial or self.registry is None:
            return
        files = self.manifest['files']
        total = self.total_listed or len(files)
        complete = (self.state.get('status') == 'done' and not self.state.get('stopped_reason')
                    and len(files) >= total and total > 0)
        note = f'{len(files)} 份/共 {total} 份'
        if self.state.get('status') == 'blocked':
            note += f'（{_now()} 被限制访问后停止：{self.state.get("blocked_reason")}）'
        if self.state.get('stopped_reason') == 'max_bytes':
            note += '；达到 20GB 上限，余量未取'
        status = 'downloaded' if complete else 'partial'
        if not files:
            status = 'failed'
        record = {'status': status, 'availability': 'windows_local',
                  'source_url': SHARE_PAGE, 'finished_at': _now(),
                  'path': self.out_dir.as_posix(),
                  'size_bytes': sum(e['size_bytes'] for e in files.values()),
                  'manifest_path': self.manifest_path.as_posix(),
                  'manifest_sha256': sha256_file(self.manifest_path),
                  'scope': {'items': len(files), 'total': total, 'note': note,
                            'skipped': self.skipped}}
        if status == 'failed':
            record = {'status': 'failed', 'availability': 'windows_local',
                      'source_url': SHARE_PAGE, 'finished_at': _now(),
                      'error': self.state.get('error') or '没有取到任何文件'}
        from ..acquire import REMOTE_SCOPE_KEYS
        body = dict(record)
        if 'scope' in body:
            body['scope'] = {k: v for k, v in body['scope'].items() if k in REMOTE_SCOPE_KEYS}
        rec = {'device_id': self.registry.device_id, 'device_name': self.registry.device_name, **body}
        res = register_and_verify(self.registry, MATERIAL_ID, rec)
        self.state['registration'] = {'registered': bool(res.get('registered')),
                                      'error': res.get('register_error'), 'at': _now()}
        _wj(self.state_path, self.state)
        print(json.dumps({'registered': res.get('registered'), 'error': res.get('register_error')},
                         ensure_ascii=False))


def main() -> int:
    trial_n = os.environ.get('SKILLDEP_RESUME_TRIAL')
    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    trial = bool(trial_n and trial_dir)
    if trial:
        out_dir = Path(trial_dir)
        budget = int(trial_n)
    else:
        out_dir = ORIGINALS
        budget = 10 ** 9
    out_dir.mkdir(parents=True, exist_ok=True)
    crawler = Crawler(out_dir, trial, budget)
    try:
        crawler.state.update(status='running', started_at=_now(), pid=os.getpid(), skipped=crawler.skipped)
        _wj(crawler.state_path, crawler.state)
        crawler.walk()
    except Exception as exc:
        crawler.state['status'] = 'failed'
        crawler.state['error'] = f'{type(exc).__name__}: {exc}'[:500]
        crawler.state['finished_at'] = _now()
        _wj(crawler.state_path, crawler.state)
        print(f'{MATERIAL_ID}: {exc}', file=__import__('sys').stderr)
        return 1
    if not trial:
        crawler.register()
    if crawler.state.get('status') in ('done', 'blocked'):
        return 0
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
