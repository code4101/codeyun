"""sd-52fed93695a5 OpenDota 职业比赛数据接口续采适配器（机械、可续采、熔断即停）。

首轮只取得入口 ``/api/proMatches`` 的响应（``files/entry.bin``，31908 字节，100 场最近职业比赛），
本轮从该列表继续：

1. 复用首轮 ``files/entry.bin`` 作为第 1 个列表页，不重复请求；
2. 逐场抓取 ``/api/matches/<match_id>``，写入 ``files/matches/<match_id>.json``；
3. 用当前已知最小 ``match_id`` 作为 ``less_than_match_id`` 向前翻更旧的 ``/api/proMatches`` 页，
   列表页写入 ``files/proMatches/page-lt-<cursor>.json``，再逐场抓详情；
4. 已存在且非空的详情/列表文件直接跳过，因此进程中断后重跑只续未取部分。

请求间隔沿用首轮的安全节奏（随机 10–20 秒，约 3–6 次/分钟，低于免登录 60 次/分钟）；
403/412/429 或限流文案用 ``site_guard.trip`` 熔断并停止（退出码 2）；401/407/402 或验证码
停止且不绕过（退出码 3）；单素材累计不超过 20GB（退出码 4），超出部分写入 ``scope.note``。
结束用 ``register_and_verify`` 登记 ``downloaded`` 或 ``partial`` + ``scope.note`` 并读回。

验收试跑：同时设置 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与
``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时，只发不超过该数量的请求（列表第 1 页 + 最多 2 条详情），
产出写进该目录，不写正式目录，也不登记 CodeHub。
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

import requests

from ..acquire import register_and_verify
from ..codehub import CodeHubSkillDep
from ..download import USER_AGENT
from ..progress import bytes_on_disk, report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-52fed93695a5'
SOURCE_URL = 'https://api.opendota.com/api/proMatches'
API = 'https://api.opendota.com/api'
OUT_DIR = Path(
    'F:/data/m2610skilldep/游戏/电子多人竞技游戏/'
    'OpenDota 比赛数据接口_sd-52fed93695a5/originals/sd-52fed93695a5')
GB = 1024 ** 3
MAX_BYTES = 20 * GB
TOTAL_EST_BYTES = 256000 * 1024 * 1024
GAP = (10.0, 20.0)
RETRY_WAITS = (60.0, 180.0)
MAX_RETRIES = 2
TRIAL_REQUESTS = 4
TRIAL_DETAILS = 2
TRANSIENT_STATUSES = {500, 502, 503, 504}
LOGIN_STATUSES = {401, 407}
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证', 'challenge')
EXTRA_THROTTLE_TEXTS = ('too many requests', 'rate limit', 'ratelimit', 'slow down',
                        'temporarily blocked', 'request limit', '访问过于频繁', '请求过于频繁',
                        '超过访问频率', '限制访问')

class Stop(RuntimeError):
    """``code`` 0 = 正常/试跑预算用完；1 = 失败；2 = 限流熔断；3 = 登录/付费/验证码；4 = 字节上限。"""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class SkipItem(RuntimeError):
    """单场比赛无法取得（404/410 等），记录后继续。"""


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


def _match_id(item: Any) -> int | None:
    value = item.get('match_id') if isinstance(item, dict) else None
    try:
        return int(value) if value not in (None, '') else None
    except (TypeError, ValueError):
        return None


class Crawler:
    def __init__(self, registry, root: Path, payload_dir: Path, *, max_bytes: int = MAX_BYTES,
                 trial: bool = False, trial_limit: int | None = None):
        self.reg = registry
        self.root = Path(root)
        self.payload = Path(payload_dir)
        self.root.mkdir(parents=True, exist_ok=True)
        self.payload.mkdir(parents=True, exist_ok=True)
        self.trial = trial
        self.trial_limit = trial_limit
        self.max_bytes = min(int(max_bytes), MAX_BYTES)
        for part in self.root.rglob('*.part'):
            try:
                part.unlink()
            except OSError:
                pass
        self.manifest_path = self.root / 'resume-manifest.json'
        self.state_path = self.root / 'resume-state.json'
        self.manifest = _rj(self.manifest_path, {})
        if not isinstance(self.manifest, dict):
            self.manifest = {}
        if not isinstance(self.manifest.get('files'), dict):
            self.manifest['files'] = {}
        self.state = _rj(self.state_path, {})
        if not isinstance(self.state, dict):
            self.state = {}
        self.state.setdefault('pages', [])
        self.state.setdefault('skipped', [])
        self.state.setdefault('ended', False)
        self.requests = 0 if trial else int(self.state.get('requests') or 0)
        self.skipped_count = int(self.state.get('skipped_total') or len(self.state['skipped']))
        self._sync_manifest_from_disk()
        self.used_bytes = bytes_on_disk(self.payload)
        self.file_count = sum(1 for p in self.payload.rglob('*') if p.is_file() and not p.name.endswith('.part'))
        self.detail_count = sum(1 for p in (self.payload / 'matches').glob('*.json') if p.is_file()) \
            if (self.payload / 'matches').is_dir() else 0
        self.saved = 0
        self.detail_saved = 0
        self.last = 0.0
        self.stop: Stop | None = None
        self.trial_done = False
        self.last_report_at = time.monotonic()
        self.last_report_bytes = self.used_bytes
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': USER_AGENT,
            'Accept': 'application/json, text/plain, */*',
            'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
        })
        if not trial:
            self._seed_entry_page()

    def _rel(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def _url_for_rel(self, rel: str) -> str:
        parts = rel.split('/')
        if 'matches' in parts:
            stem = Path(rel).stem
            if stem.isdigit():
                return f'{API}/matches/{stem}'
        m = re.search(r'page-lt-(\d+)\.json$', rel)
        if m:
            return f'{API}/proMatches?less_than_match_id={m.group(1)}'
        if rel.endswith('entry.bin') or 'proMatches' in parts:
            return SOURCE_URL
        return rel

    def _sync_manifest_from_disk(self) -> None:
        """把磁盘上已有的列表/详情文件补进 resume-manifest，首轮 entry.bin 也一并复用。"""
        files = self.manifest['files']
        known = {str(e.get('path')) for e in files.values() if isinstance(e, dict)}
        first = _rj(self.root / 'manifest.json', {})
        first_files = first.get('files') if isinstance(first, dict) and isinstance(first.get('files'), dict) else {}
        for path in sorted(self.payload.rglob('*')):
            if not path.is_file() or path.name.endswith('.part'):
                continue
            rel = self._rel(path)
            if rel in known:
                continue
            url = self._url_for_rel(rel)
            entry = None
            if rel.endswith('entry.bin'):
                for old in first_files.values():
                    if isinstance(old, dict) and str(old.get('path')) == rel:
                        entry = dict(old)
                        url = str(old.get('source_url') or SOURCE_URL)
                        break
            if entry is None:
                entry = {'path': rel, 'source_url': url, 'size_bytes': path.stat().st_size,
                         'sha256': '', 'fetched_at': now()}
            key = url if url not in files or files[url].get('path') == rel else rel
            files[key] = entry
            known.add(rel)

    def _seed_entry_page(self) -> None:
        entry = self.payload / 'entry.bin'
        data = _rj(entry, None)
        if not isinstance(data, list):
            return
        ids = [mid for mid in (_match_id(x) for x in data) if mid is not None]
        if not ids:
            return
        if any(isinstance(p, dict) and p.get('cursor') is None for p in self.state['pages']):
            return
        self.state['pages'].insert(0, {
            'url': SOURCE_URL, 'path': self._rel(entry), 'cursor': None,
            'first_match_id': max(ids), 'last_match_id': min(ids), 'count': len(ids),
            'source': 'first-round',
        })

    def _save(self) -> None:
        self.manifest.update({
            'material_id': MATERIAL_ID,
            'source_url': SOURCE_URL,
            'note': '复用首轮 entry.bin；files/matches 存逐场详情，files/proMatches 存列表页，已存在非空文件跳过。',
            'file_count': self.file_count,
            'payload_bytes': self.used_bytes,
            'detail_count': self.detail_count,
            'page_count': len(self.state.get('pages') or []),
            'skipped': self.skipped_count,
            'updated_at': now(),
        })
        self.state.update({
            'material_id': MATERIAL_ID,
            'requests': self.requests,
            'files': self.file_count,
            'used_bytes': self.used_bytes,
            'detail_count': self.detail_count,
            'page_count': len(self.state.get('pages') or []),
            'skipped_total': self.skipped_count,
            'updated_at': now(),
        })
        if self.stop is not None:
            self.state.update(stop=str(self.stop), exit=self.stop.code)
        _wj(self.manifest_path, self.manifest)
        _wj(self.state_path, self.state)

    def _skip(self, mid: int | None, url: str, reason: str) -> None:
        self.skipped_count += 1
        if len(self.state['skipped']) < 500:
            self.state['skipped'].append({'match_id': mid, 'url': url, 'reason': reason[:300], 'at': now()})
        self._save()

    def _maybe_report(self, force: bool = False) -> None:
        if self.reg is None:
            return
        current = time.monotonic()
        if not force and current - self.last_report_at < 600 and self.used_bytes - self.last_report_bytes < GB:
            return
        try:
            report_downloading(self.reg, MATERIAL_ID, self.root, self.used_bytes, source_url=SOURCE_URL)
        except Exception:  # noqa: BLE001 - 进度上报失败不阻断续采
            pass
        self.last_report_at = current
        self.last_report_bytes = self.used_bytes

    def _write_file(self, path: Path, body: bytes) -> None:
        old_size = path.stat().st_size if path.is_file() else 0
        if self.used_bytes - old_size + len(body) > self.max_bytes:
            raise Stop(f'达到单素材 {human(self.max_bytes)} 上限', 4)
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + '.part')
        part.write_bytes(body)
        os.replace(part, path)
        self.used_bytes += len(body) - old_size
        if not old_size:
            self.file_count += 1
        self.saved += 1
        if self.saved % 25 == 0:
            self._save()
        self._maybe_report()

    def _pace(self) -> None:
        if self.last:
            wait = self.last + random.uniform(*GAP) - time.time()
            if wait > 0:
                time.sleep(wait)

    @staticmethod
    def _throttle(status: int, body: bytes) -> str | None:
        reason = throttle_reason(status, body, expect_body=False)
        if reason:
            return reason
        low = body[:65536].decode('utf-8', errors='ignore').lower()
        hit = next((t for t in EXTRA_THROTTLE_TEXTS if t in low), None)
        return f'限流文案（{hit}）' if hit else None

    @staticmethod
    def _login_or_captcha(body: bytes, content_type: str) -> str | None:
        text = body[:65536].decode('utf-8', errors='ignore')
        if 'html' not in (content_type or '').lower() and not text.lstrip().startswith('<'):
            return None
        low = text.lower()
        return next((t for t in CAPTCHA_TEXTS if t.lower() in low), None)

    def _request(self, url: str, *, not_found_ok: bool = False) -> tuple[bytes, str]:
        last_exc: Exception | None = None
        for attempt in range(MAX_RETRIES + 1):
            if self.trial_limit is not None and self.requests >= self.trial_limit:
                raise Stop(f'达到试跑请求上限 {self.trial_limit}', 0)
            self._pace()
            self.requests += 1
            try:
                resp = self.session.get(url, timeout=(30, 180))
            except requests.RequestException as exc:
                self.last = time.time()
                last_exc = exc
                if self.trial or attempt >= MAX_RETRIES:
                    raise Stop(f'请求失败：{url}（{type(exc).__name__}）', 5) from exc
                time.sleep(random.uniform(*RETRY_WAITS))
                continue
            self.last = time.time()
            body = resp.content
            content_type = resp.headers.get('Content-Type') or ''
            reason = self._throttle(resp.status_code, body)
            if reason:
                tripped = trip(self.reg, url, reason) if self.reg is not None else {'tripped': False, 'trial': True}
                self.state['site_block'] = tripped
                self._save()
                raise Stop(f'触发限流，熔断并停止：{reason} {url}', 2)
            hit = self._login_or_captcha(body, content_type)
            if resp.status_code in LOGIN_STATUSES or resp.status_code == 402 or hit:
                need = '付费' if resp.status_code == 402 else ('登录' if resp.status_code in LOGIN_STATUSES else '验证码')
                raise Stop(f'需要{need}（{hit or resp.status_code}），停止且不绕过：{url}', 3)
            if resp.status_code in TRANSIENT_STATUSES:
                last_exc = RuntimeError(f'HTTP {resp.status_code}')
                if self.trial or attempt >= MAX_RETRIES:
                    raise Stop(f'连续瞬态失败：{url}（HTTP {resp.status_code}）', 5)
                time.sleep(random.uniform(*RETRY_WAITS))
                continue
            if resp.status_code in (404, 410):
                if not_found_ok:
                    raise SkipItem(f'HTTP {resp.status_code}')
                raise Stop(f'HTTP {resp.status_code}：{url}', 1)
            if resp.status_code != 200:
                if not_found_ok:
                    raise SkipItem(f'HTTP {resp.status_code}')
                raise Stop(f'HTTP {resp.status_code}：{url}', 1)
            return body, content_type
        raise Stop(f'多次重试仍失败：{url}（{last_exc}）', 5)

    def _load_page(self, page: dict[str, Any]) -> list[dict[str, Any]] | None:
        data = _rj(self.root / str(page.get('path') or ''), None)
        return data if isinstance(data, list) else None

    def _detail_path(self, mid: int) -> Path:
        return self.payload / 'matches' / f'{mid}.json'

    def _verified(self, mid: int) -> bool:
        path = self._detail_path(mid)
        try:
            return path.is_file() and path.stat().st_size > 0
        except OSError:
            return False

    def _crawl_details(self, page: dict[str, Any]) -> None:
        data = self._load_page(page)
        if data is None:
            raise Stop(f'列表页不可读或不是 JSON 数组：{page.get("path")}', 1)
        for item in data:
            mid = _match_id(item)
            if mid is None or self._verified(mid):
                continue
            if self.trial and self.detail_saved >= TRIAL_DETAILS:
                self.trial_done = True
                return
            if self.used_bytes >= self.max_bytes:
                raise Stop(f'达到单素材 {human(self.max_bytes)} 上限', 4)
            url = f'{API}/matches/{mid}'
            try:
                body, content_type = self._request(url, not_found_ok=True)
            except SkipItem as exc:
                self._skip(mid, url, str(exc))
                continue
            try:
                parsed = json.loads(body.decode('utf-8'))
            except ValueError:
                self._skip(mid, url, f'响应不是 JSON：{body[:120]!r}')
                continue
            if not isinstance(parsed, dict) or _match_id(parsed) is None:
                self._skip(mid, url, '响应 JSON 不是比赛详情对象')
                continue
            path = self._detail_path(mid)
            self._write_file(path, body)
            self.manifest['files'][url] = {
                'path': self._rel(path), 'source_url': url, 'size_bytes': len(body),
                'sha256': sha256_bytes(body), 'content_type': content_type,
                'fetched_at': now(), 'match_id': mid,
            }
            self.detail_count += 1
            self.detail_saved += 1

    def _fetch_next_page(self, cursor: int | None) -> dict[str, Any] | None:
        url = SOURCE_URL if cursor is None else f'{API}/proMatches?less_than_match_id={cursor}'
        body, content_type = self._request(url)
        try:
            data = json.loads(body.decode('utf-8'))
        except ValueError as exc:
            raise Stop(f'列表响应不是 JSON：{body[:120]!r}', 1) from exc
        if not isinstance(data, list):
            raise Stop('列表响应不是 JSON 数组', 1)
        ids = [mid for mid in (_match_id(x) for x in data) if mid is not None]
        if not ids:
            self.state['ended'] = True
            self._save()
            return None
        if cursor is not None and max(ids) >= int(cursor):
            raise Stop(f'分页游标未推进（最大 match_id {max(ids)} >= {cursor}）', 1)
        name = 'page-first.json' if cursor is None else f'page-lt-{cursor}.json'
        path = self.payload / 'proMatches' / name
        self._write_file(path, body)
        page = {'url': url, 'path': self._rel(path), 'cursor': cursor,
                'first_match_id': max(ids), 'last_match_id': min(ids), 'count': len(ids),
                'source': 'new'}
        self.state['pages'].append(page)
        self.manifest['files'][url] = {
            'path': self._rel(path), 'source_url': url, 'size_bytes': len(body),
            'sha256': sha256_bytes(body), 'content_type': content_type,
            'fetched_at': now(), 'cursor': cursor,
        }
        self._save()
        return page

    def run(self) -> dict[str, Any]:
        try:
            self._maybe_report(force=True)
            self._save()
            if not self.state['pages']:
                self._fetch_next_page(None)
            for page in list(self.state['pages']):
                if self.stop is not None:
                    break
                if self.used_bytes >= self.max_bytes:
                    raise Stop(f'达到单素材 {human(self.max_bytes)} 上限', 4)
                self._crawl_details(page)
                if self.trial_done:
                    break
            while self.stop is None and not self.trial_done and not self.state.get('ended'):
                if self.used_bytes >= self.max_bytes:
                    raise Stop(f'达到单素材 {human(self.max_bytes)} 上限', 4)
                pages = [p for p in self.state['pages'] if isinstance(p, dict) and p.get('last_match_id') is not None]
                if not pages:
                    break
                cursor = min(int(p['last_match_id']) for p in pages)
                page = self._fetch_next_page(cursor)
                if page is None:
                    break
                self._crawl_details(page)
            if self.stop is None and self.trial:
                self.trial_done = True
        except Stop as exc:
            self.stop = exc
        except SiteBlocked as exc:
            self.stop = Stop(f'站点熔断中：{exc}', 2)
        except Exception as exc:  # noqa: BLE001
            self.stop = Stop(f'{type(exc).__name__}: {exc}', 1)
        finally:
            self.state['finished_at'] = now()
            self._save()
        return {
            'material_id': MATERIAL_ID,
            'requests': self.requests,
            'files': self.file_count,
            'new_files': self.saved,
            'bytes': self.used_bytes,
            'details': self.detail_count,
            'pages': len(self.state.get('pages') or []),
            'skipped': self.skipped_count,
            'trial': self.trial,
            'ended': bool(self.state.get('ended')),
            'stop': str(self.stop) if self.stop else None,
            'exit': self.stop.code if self.stop else 0,
        }

    def _complete(self) -> bool:
        return (self.stop is None and self.skipped_count == 0 and self.state.get('ended')
                and self.detail_count > 0)

    def note(self) -> str:
        remaining_bytes = max(TOTAL_EST_BYTES - self.used_bytes, 0)
        text = (
            f'复用首轮入口响应 files/entry.bin（31908 字节，100 场最近职业比赛）；'
            f'本轮续采 files/matches 逐场详情 {self.detail_count} 场、列表页 {len(self.state.get("pages") or [])} 个，'
            f'共 {self.file_count} 个文件 {human(self.used_bytes)}。'
            f'全量预估 {human(TOTAL_EST_BYTES)}（约 25.3 万场），单素材上限 {human(self.max_bytes)}，'
            f'剩余约 {human(remaining_bytes)} 尚未获取'
        )
        if self.used_bytes >= self.max_bytes:
            text += '；已达 20GB 上限，余额留给后续轮次'
        if self.state.get('ended'):
            text += '；已翻到 proMatches 列表末尾'
        if self.stop is not None:
            text += f'；停止：{self.stop}'
        if self.skipped_count:
            text += f'；跳过 {self.skipped_count} 场（明细见 resume-state.json）'
        return text[:2000]

    def record(self) -> dict[str, Any]:
        status = 'downloaded' if self._complete() else 'partial'
        self._save()
        return {
            'device_id': self.reg.device_id,
            'device_name': self.reg.device_name,
            'status': status,
            'availability': 'windows_local',
            'path': self.root.as_posix(),
            'size_bytes': self.used_bytes,
            'manifest_path': self.manifest_path.as_posix(),
            'manifest_sha256': sha256_bytes(self.manifest_path.read_bytes()),
            'source_url': SOURCE_URL,
            'finished_at': now(),
            'scope': {'items': self.detail_count, 'note': self.note()},
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='python -m backend.core.skilldep_materials.sites.sd_52fed93695a5',
        description='OpenDota proMatches 逐场详情续采（可续采、限流熔断、20GB 上限）。')
    parser.add_argument('--out', type=Path, help='正式输出目录，默认沿用首轮 originals/sd-52fed93695a5')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='单素材累计字节上限，默认且最大 20GB')
    parser.add_argument('--no-register', action='store_true', help='只抓取，不登记 CodeHub')
    args = parser.parse_args(argv)

    trial_n = int(os.environ.get('SKILLDEP_RESUME_TRIAL') or 0)
    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if trial_n and trial_dir:
        root = Path(trial_dir)
        crawler = Crawler(None, root, Path(trial_dir), max_bytes=args.max_bytes, trial=True,
                          trial_limit=min(trial_n, TRIAL_REQUESTS))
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

    root = Path(args.out) if args.out else OUT_DIR
    crawler = Crawler(registry, root, root / 'files', max_bytes=args.max_bytes)
    out = crawler.run()
    code = int(out.get('exit') or 0)
    if registry is not None:
        result = register_and_verify(registry, MATERIAL_ID, crawler.record())
        out['register'] = {k: v for k, v in result.items() if k != 'remote_record'}
        if not result.get('registered'):
            code = max(code, 1)
    print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
    return code


if __name__ == '__main__':
    raise SystemExit(main())
