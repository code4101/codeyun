"""iPlant 植物智 FRPS/FOC species-page resume crawler (sd-c390e82f1fae).

The first round saved only the portal entry page (12069 bytes).  The FRPS index is an
AJAX fragment (``/frps/ashx/getnamel.ashx?t=A`` ... ``Z``); each ``/info/<name>`` page is
a JavaScript shell, so a listing_crawl article config would only save empty shells.  This
module enumerates the 26 FRPS name-index fragments and fetches the two public JSON
endpoints that carry the actual description, distribution and volume/PDF references:

* ``/ashx/getfrps.ashx?key=<latin>`` — 中国植物志 (FRPS) record;
* ``/ashx/getfoc.ashx?key=<latin>&key_no=`` — Flora of China (FOC) record.

One combined JSON per taxon is written under ``taxa/``; the 26 index fragments are kept
under ``index/`` so a rerun never refetches a page it already has.  Requests stay serial
with the project's 10-20 s gap.  403/412/429 or throttling text trips ``site_guard`` and
stops; a captcha/login page stops without bypassing it.  The 20GB cap and the untouched
image/specimen scope are spelled out in ``scope.note``.  The end is registered with
``register_and_verify`` and read back.

Trial contract: with ``SKILLDEP_RESUME_TRIAL`` and ``SKILLDEP_RESUME_TRIAL_DIR`` set, the
adapter never registers and writes only into the trial directory, using at most the given
number of requests (the queue passes 20; the adapter stops after 5 so the trial stays well
inside its 300 s budget).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit

import requests
from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..download import sha256_file
from ..page_set import CAPTCHA_TEXTS
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-c390e82f1fae'
SOURCE_URL = 'https://www.iplant.cn/'
DEFAULT_ROOT = Path(
    'F:/data/m2610skilldep/设计/其他设计领域/植物智 iPlant 中国植物物种信息系统_sd-c390e82f1fae/'
    'originals/sd-c390e82f1fae')
INDEX_URL = 'https://www.iplant.cn/frps/ashx/getnamel.ashx?t={letter}'
FRPS_URL = 'https://www.iplant.cn/ashx/getfrps.ashx'
FOC_URL = 'https://www.iplant.cn/ashx/getfoc.ashx'
INFO_URL = 'https://www.iplant.cn/info/{name}?t=z'
LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
GAP = (10.0, 20.0)
RETRY_WAIT = (60.0, 180.0)
MAX_RETRIES = 2
MAX_CONSECUTIVE_FAILURES = 3
MAX_BYTES = 20 * 1024 ** 3
GB = 1024 ** 3
TRIAL_MAX_REQUESTS = 5
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/141.0 Safari/537.36')
LOGIN_TEXTS = ('请登录', '登录后', '付费', '购买', '会员', '授权申请', '注册后')
STATE_REL = 'resume-state.json'
MANIFEST_REL = 'resume-manifest.json'


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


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
    except (OSError, json.JSONDecodeError):
        return default


class Stop(Exception):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class Transient(Exception):
    pass


def _safe_name(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .')
    return cleaned or 'taxon'


class Crawler:
    def __init__(self, root: Path, *, max_bytes: int = MAX_BYTES, max_requests: int | None = None,
                 trial: bool = False, registry=None):
        self.root = Path(root)
        self.max_bytes = int(max_bytes)
        self.max_requests = max_requests
        self.trial = trial
        self.registry = registry
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': UA})
        self.state_path = self.root / STATE_REL
        self.manifest_path = self.root / MANIFEST_REL
        self.state = _rj(self.state_path, {}) or {}
        self.state.setdefault('index', {})
        self.state.setdefault('taxa', {})
        self.state.setdefault('failed', {})
        self.manifest = _rj(self.manifest_path, None) or {
            'material_id': MATERIAL_ID, 'source_url': SOURCE_URL, 'files': {}}
        self.manifest.setdefault('files', {})
        self.requests = 0
        self.last = 0.0
        self.saved = 0
        self.consecutive_failures = 0
        self.stopped: str | None = None
        self._reconcile()
        self.paths = {e.get('path'): name for name, e in self.manifest['files'].items() if e.get('path')}
        self.payload_bytes = sum(e.get('size_bytes', 0) for e in self.manifest['files'].values())
        self.used_bytes = self._bytes_on_disk()
        self.last_report = time.monotonic()
        self.reported_bytes = self.used_bytes

    def _reconcile(self) -> None:
        for name, entry in self.state['taxa'].items():
            if name in self.manifest['files'] or not isinstance(entry, dict):
                continue
            path = self.root / str(entry.get('path') or '')
            size = entry.get('size_bytes')
            if size is not None and path.is_file() and path.stat().st_size == size:
                self.manifest['files'][name] = {
                    'path': entry['path'], 'source_url': entry.get('source_url'),
                    'size_bytes': size, 'sha256': entry.get('sha256'),
                    'fetched_at': entry.get('at')}

    def _bytes_on_disk(self) -> int:
        total = 0
        if not self.root.exists():
            return 0
        for path in self.root.rglob('*'):
            if path.is_file() and not path.name.endswith(('.part', '.tmp')):
                try:
                    total += path.stat().st_size
                except OSError:
                    pass
        return total

    def _save(self) -> None:
        self.state['requests'] = self.requests
        self.state['saved'] = self.saved
        _wj(self.state_path, self.state)
        self.manifest['file_count'] = len(self.manifest['files'])
        self.manifest['payload_bytes'] = self.payload_bytes
        self.manifest['updated_at'] = now()
        _wj(self.manifest_path, self.manifest)

    def _cap_reached(self) -> bool:
        return self.max_requests is not None and self.requests >= self.max_requests

    def _request(self, url: str, *, expect_body: bool = True, allow_empty: bool = False):
        if self._cap_reached():
            raise Stop(f'达到本次请求上限 {self.max_requests}', 0)
        if self.requests:
            wait = random.uniform(*GAP) - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
        self.requests += 1
        try:
            resp = self.session.get(url, timeout=(30, 120), headers={'Referer': SOURCE_URL})
        except requests.RequestException as exc:
            self.last = time.time()
            raise Transient(f'网络错误 {type(exc).__name__}: {exc}') from exc
        self.last = time.time()
        body = resp.content
        reason = throttle_reason(resp.status_code, body, expect_body=expect_body and not allow_empty)
        if reason:
            if self.registry is not None:
                try:
                    trip(self.registry, resp.url or url, reason)
                except Exception:  # noqa: BLE001 - the local stop still holds
                    pass
            raise Stop(f'站点限流（{reason}）：{url}', 2)
        if resp.status_code in (401, 402):
            raise Stop(f'HTTP {resp.status_code}，需要登录/付费：{url}', 3)
        low = body[:65536].decode('utf-8', errors='ignore').lower()
        if not body.lstrip().startswith(b'{') and any(t.lower() in low for t in CAPTCHA_TEXTS):
            raise Stop(f'页面出现验证码，停止且不绕过：{url}', 3)
        if not body.lstrip().startswith(b'{') and any(t.lower() in low for t in LOGIN_TEXTS):
            raise Stop(f'页面要求登录/付费，停止且不绕过：{url}', 3)
        if resp.status_code >= 500:
            raise Transient(f'HTTP {resp.status_code}')
        if resp.status_code >= 400:
            raise Transient(f'HTTP {resp.status_code}')
        return resp

    def _index(self, letter: str) -> list[str]:
        cached = self.state['index'].get(letter)
        if cached:
            path = self.root / cached.get('path', '')
            data = _rj(path, None)
            if isinstance(data, dict) and isinstance(data.get('names'), list):
                return data['names']
        url = INDEX_URL.format(letter=letter)
        resp = None
        for attempt in range(MAX_RETRIES + 1):
            try:
                resp = self._request(url, expect_body=True)
                break
            except Transient as exc:
                if self.trial or attempt >= MAX_RETRIES:
                    raise Stop(f'索引页获取失败：{exc}', 5) from exc
                wait = random.uniform(*((5.0, 15.0) if self.trial else RETRY_WAIT))
                print(f'RETRY {attempt + 1}/{MAX_RETRIES} in {wait:.0f}s index {letter}: {exc}', flush=True)
                time.sleep(wait)
        assert resp is not None
        soup = BeautifulSoup(resp.content, 'html.parser')
        names: list[str] = []
        seen: set[str] = set()
        for anchor in soup.find_all('a', href=True):
            href = anchor['href']
            if not href.startswith('/info/'):
                continue
            name = unquote(urlsplit(href).path[len('/info/'):]).strip()
            if name and name not in seen:
                seen.add(name)
                names.append(name)
        head = resp.content[:200].lower()
        if not names and (b'<html' in head or b'<!doctype' in head or letter == 'A'):
            if self.registry is not None:
                try:
                    trip(self.registry, url, '索引页无物种条目（疑似限流/拦截页）')
                except Exception:  # noqa: BLE001 - the local stop still holds
                    pass
            raise Stop(f'索引页无物种条目（疑似限流/拦截页）：{url}', 2)
        rel = f'index/{letter}.json'
        payload = json.dumps({'letter': letter, 'source_url': url, 'names': names},
                             ensure_ascii=False, indent=1).encode('utf-8')
        target = self.root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + '.part')
        part.write_bytes(payload)
        os.replace(part, target)
        self.state['index'][letter] = {'path': rel, 'count': len(names), 'source_url': url, 'at': now()}
        self._save()
        print(f'INDEX {letter} {len(names)} names', flush=True)
        return names

    def _fetch_json(self, url: str, kind: str):
        for attempt in range(MAX_RETRIES + 1):
            try:
                resp = self._request(url, expect_body=False, allow_empty=True)
                body = resp.content.strip()
                if not body:
                    return None
                data = json.loads(body.decode('utf-8-sig'))
            except (Transient, json.JSONDecodeError, UnicodeDecodeError) as exc:
                if self.trial or attempt >= MAX_RETRIES:
                    raise Transient(f'{kind} 响应异常：{exc}') from exc
                wait = random.uniform(*((5.0, 15.0) if self.trial else RETRY_WAIT))
                print(f'RETRY {attempt + 1}/{MAX_RETRIES} in {wait:.0f}s {kind}: {exc}: {url}', flush=True)
                time.sleep(wait)
                continue
            if not isinstance(data, dict) or not data:
                return None
            if kind == 'frps':
                if not any(key in data for key in ('frpsl', 'frpscname', 'frpsdesc', 'frpslink')):
                    return None
            else:
                if not any(key in data for key in ('foccname', 'contenttitle', 'Description', 'habait',
                                                   'sublist', 'volgen')):
                    return None
            return data
        return None

    def _verified(self, name: str) -> bool:
        entry = self.manifest['files'].get(name)
        if not entry:
            return False
        path = self.root / entry.get('path', '')
        return path.is_file() and path.stat().st_size == entry.get('size_bytes')

    def _taxon_rel(self, name: str) -> str:
        base = _safe_name(name)[:100]
        digest = hashlib.sha256(name.encode('utf-8')).hexdigest()[:8]
        rel = f'taxa/{base}.json'
        owner = self.paths.get(rel)
        if owner == name:
            return rel
        if owner is None and not (self.root / rel).exists():
            return rel
        hashed = f'taxa/{base}-{digest}.json'
        if self.paths.get(hashed) in (None, name):
            return hashed
        return f'taxa/{base}-{digest}-{self.saved}.json'

    def _process(self, name: str) -> bool:
        if self._verified(name):
            self.state['failed'].pop(name, None)
            return False
        info_url = INFO_URL.format(name=quote(name, safe=''))
        frps_url = f'{FRPS_URL}?key={quote(name, safe="")}'
        foc_url = f'{FOC_URL}?key={quote(name, safe="")}&key_no='
        frps = self._fetch_json(frps_url, 'frps')
        foc = self._fetch_json(foc_url, 'foc')
        if frps is None and foc is None:
            raise Transient(f'FRPS/FOC 均无数据：{name}')
        data = {'name': name, 'info_url': info_url, 'frps': frps, 'foc': foc, 'fetched_at': now()}
        payload = json.dumps(data, ensure_ascii=False, indent=1).encode('utf-8')
        if self.used_bytes + len(payload) > self.max_bytes:
            raise Stop(f'达到单素材 {self.max_bytes} 字节上限，剩余条目未取', 0)
        rel = self._taxon_rel(name)
        target = self.root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + '.part')
        part.write_bytes(payload)
        os.replace(part, target)
        digest = hashlib.sha256(payload).hexdigest()
        self.manifest['files'][name] = {
            'path': rel, 'source_url': info_url, 'size_bytes': len(payload), 'sha256': digest,
            'fetched_at': now(), 'frps_url': frps_url, 'foc_url': foc_url,
            'has_frps': frps is not None, 'has_foc': foc is not None}
        self.state['taxa'][name] = {'path': rel, 'size_bytes': len(payload), 'sha256': digest,
                                    'source_url': info_url, 'at': now()}
        self.state['failed'].pop(name, None)
        self.paths[rel] = name
        self.payload_bytes += len(payload)
        self.used_bytes += len(payload)
        self.saved += 1
        self._save()
        print(f'[{self.saved}] {len(payload)} B {name}', flush=True)
        return True

    def _fail(self, name: str, exc: Exception) -> None:
        self.state['failed'][name] = {'reason': str(exc)[:300], 'at': now()}
        self._save()
        print(f'SKIP {name}: {exc}', flush=True)

    def _maybe_report(self) -> None:
        if self.trial or self.registry is None:
            return
        moved = self.used_bytes - self.reported_bytes
        if time.monotonic() - self.last_report < 600 and moved < GB:
            return
        try:
            from ..progress import report_downloading
            report_downloading(self.registry, MATERIAL_ID, self.root, self.used_bytes, source_url=SOURCE_URL)
        except Exception:  # noqa: BLE001 - progress must never stop the crawl
            pass
        self.last_report = time.monotonic()
        self.reported_bytes = self.used_bytes

    def run(self) -> int:
        for key in ('stopped_reason', 'finished_at', 'error'):
            self.state.pop(key, None)
        self.state.update(status='running', started_at=now())
        self._save()
        if self.registry is not None:
            self._maybe_report()
        try:
            for letter in LETTERS:
                if self._cap_reached():
                    raise Stop(f'达到本次请求上限 {self.max_requests}', 0)
                names = self._index(letter)
                for name in names:
                    if self._verified(name):
                        self.state['failed'].pop(name, None)
                        continue
                    if self._cap_reached():
                        raise Stop(f'达到本次请求上限 {self.max_requests}', 0)
                    try:
                        self._process(name)
                    except Stop:
                        raise
                    except Exception as exc:  # noqa: BLE001 - one bad taxon is recorded and retried next run
                        self._fail(name, exc)
                        self.consecutive_failures += 1
                        if self.consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                            raise Stop(f'连续 {self.consecutive_failures} 条失败，站点异常：{exc}', 5) from exc
                        continue
                    self.consecutive_failures = 0
                    self._maybe_report()
            self.state['status'] = 'done'
            return 0
        except Stop as exc:
            self.stopped = str(exc)
            self.state['stopped_reason'] = self.stopped
            self.state['status'] = 'partial' if self.manifest['files'] else 'failed'
            print(f'STOP {self.stopped}', flush=True)
            return exc.code
        except Exception as exc:  # noqa: BLE001 - always leave a registerable state
            self.stopped = f'{type(exc).__name__}: {exc}'[:500]
            self.state['stopped_reason'] = self.stopped
            self.state['error'] = self.stopped
            self.state['status'] = 'partial' if self.manifest['files'] else 'failed'
            print(f'STOP {self.stopped}', flush=True)
            return 5
        finally:
            self.state['finished_at'] = now()
            self._save()

    def _all_names(self) -> set[str]:
        names: set[str] = set()
        for entry in self.state['index'].values():
            data = _rj(self.root / entry.get('path', ''), None)
            if isinstance(data, dict):
                names.update(data.get('names') or [])
        return names

    def record(self) -> dict[str, Any]:
        files = self.manifest['files']
        indexed = len(self.state['index'])
        all_names = self._all_names()
        total_names = len(all_names) if indexed == len(LETTERS) else None
        fetched = len(files)
        remaining = None if total_names is None else max(total_names - fetched, 0)
        note = (f'iPlant 植物智续采：以 FRPS 学名索引 A-Z 为清单逐名取 FRPS+FOC JSON；'
                f'沿用首轮目录，首轮入口页保留；已取 {fetched} 个物种/属；索引 {indexed}/{len(LETTERS)} 个字母')
        if total_names is not None:
            note += f'，共 {total_names} 个名称，剩余 {remaining} 个'
        else:
            note += f'，已枚举 {len(all_names)} 个名称，余下字母待索引'
        note += ('；FOC 独有分类群未单列；PPBC 植物图像库、CVH 标本与 FRPS 卷页 PDF 未取'
                 '（站外/版权；预估 20GB 含这些，本站文字页 JSON 远小于上限）')
        if self.used_bytes >= self.max_bytes:
            note += f'；已达 20GB 上限，剩余 {remaining if remaining is not None else "若干"} 条未取'
        else:
            note += f'；20GB 上限未触及，余量约 {max(self.max_bytes - self.used_bytes, 0) / GB:.1f}GB'
        if self.state['failed']:
            note += f'；{len(self.state["failed"])} 条失败待重试（明细见 {STATE_REL}）'
        if self.stopped:
            note += f'；停止原因：{self.stopped}'
        complete = (indexed == len(LETTERS) and total_names is not None and fetched >= total_names
                    and not self.state['failed'] and not self.stopped and self.used_bytes < self.max_bytes)
        return {
            'device_id': self.registry.device_id,
            'device_name': self.registry.device_name,
            'status': 'downloaded' if complete else 'partial',
            'availability': 'windows_local',
            'source_url': SOURCE_URL,
            'path': str(self.root),
            'size_bytes': self._bytes_on_disk(),
            'manifest_path': str(self.manifest_path),
            'manifest_sha256': sha256_file(self.manifest_path) if self.manifest_path.is_file() else None,
            'finished_at': now(),
            'scope': {'items': fetched, 'note': note[:2000],
                      **({'page_limit': total_names} if total_names is not None else {})},
        }

    def register(self) -> dict[str, Any]:
        return register_and_verify(self.registry, MATERIAL_ID, self.record())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='python -m backend.core.skilldep_materials.sites.sd_c390e82f1fae',
        description='iPlant 植物智 FRPS/FOC 物种页续采（sd-c390e82f1fae）')
    parser.add_argument('--root', type=Path, default=DEFAULT_ROOT, help='正式 out_dir，沿用首轮目录')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='单素材字节上限，默认 20GB')
    parser.add_argument('--max-requests', type=int, default=None, help='本次最多请求数（联调用）')
    parser.add_argument('--no-register', action='store_true', help='不登记 CodeHub')
    args = parser.parse_args(argv)

    trial_raw = os.environ.get('SKILLDEP_RESUME_TRIAL')
    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    is_trial = bool(trial_raw and trial_dir)
    if is_trial:
        limit = min(int(trial_raw), TRIAL_MAX_REQUESTS)
        root = Path(trial_dir)
        crawler = Crawler(root, max_bytes=args.max_bytes, max_requests=limit, trial=True, registry=None)
        code = crawler.run()
        files = [p for p in root.rglob('*') if p.is_file() and p.name not in (STATE_REL, MANIFEST_REL)
                 and not p.name.endswith(('.part', '.tmp'))]
        print(json.dumps({'trial': True, 'requests': crawler.requests, 'saved': crawler.saved,
                          'files': len(files), 'exit': code, 'stopped': crawler.stopped},
                         ensure_ascii=False), flush=True)
        if code in (2, 3, 5):
            return code
        return 0 if crawler.saved and files else 1

    if args.no_register:
        crawler = Crawler(args.root, max_bytes=args.max_bytes, max_requests=args.max_requests,
                          trial=False, registry=None)
        code = crawler.run()
        print(json.dumps({'registered': None, 'requests': crawler.requests, 'saved': crawler.saved,
                          'exit': code, 'stopped': crawler.stopped}, ensure_ascii=False), flush=True)
        return 0 if code in (0, 4) else code

    try:
        from ..codehub import CodeHubSkillDep
        registry = CodeHubSkillDep()
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({'error': f'CodeHub 初始化失败：{type(exc).__name__}: {exc}'}, ensure_ascii=False))
        return 1
    try:
        assert_open(registry, SOURCE_URL)
    except SiteBlocked as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False))
        return 2
    crawler = Crawler(args.root, max_bytes=args.max_bytes, max_requests=args.max_requests,
                      trial=False, registry=registry)
    code = crawler.run()
    try:
        result = crawler.register()
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({'registered': False, 'error': f'{type(exc).__name__}: {exc}'}, ensure_ascii=False))
        return 1
    print(json.dumps({'registered': result.get('registered'), 'error': result.get('register_error'),
                      'requests': crawler.requests, 'saved': crawler.saved, 'exit': code,
                      'stopped': crawler.stopped}, ensure_ascii=False), flush=True)
    if not result.get('registered'):
        return 1
    return 0 if code in (0, 4) else code


if __name__ == '__main__':
    raise SystemExit(main())
