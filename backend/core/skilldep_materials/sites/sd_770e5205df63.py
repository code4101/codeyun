"""sd-770e5205df63 Speedrun.com 竞速排行接口：续采各游戏排行榜与成绩记录。

首轮已取 ``games?_bulk=yes&max=1000`` 的 53 页游戏清单（52,255 款，8,816,398 字节），
本次只读本地清单，不再请求 games 列表。

对每款游戏抓两类同源公开 JSON，按分页落盘、可续：

* ``/api/v1/games/<id>/records?offset=<n>&max=200``：各分类/等级/变量组合的排行榜记录。
* ``/api/v1/runs?game=<id>&offset=<n>&max=200``：该游戏的全部成绩记录。

文件布局 ``files/records/<game_id>/leaderboard/offset_<n>.json`` 与
``files/records/<game_id>/runs/offset_<n>.json``；两类分页都完整落盘后写
``files/records/<game_id>/done.json``。重跑时已有 done.json 直接跳过，缺页只补未取
分页，不重下已取文件。请求间隔沿用首轮固定 10 秒，不调快。

403/412/429 或限流文案用 ``site_guard.trip`` 熔断并停止（退出码 2）；需要登录/验证码
停止且不绕过（退出码 3）；单素材 20GB 上限达到后停止（退出码 4）并在 ``scope.note``
写明剩余额度。结束用 ``register_and_verify`` 登记 ``downloaded`` 或 ``partial`` +
``scope.note`` 并读回。

验收试跑：同时设置 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与
``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时，最多只发该数量（且不超过 2 次）请求，产出
写进该目录，不写正式目录，不登记 CodeHub。
"""
from __future__ import annotations

import argparse
import hashlib
import json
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
from ..progress import bytes_on_disk, report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-770e5205df63'
SOURCE_URL = 'https://www.speedrun.com/api/v1/games?_bulk=yes&max=1000'
API_BASE = 'https://www.speedrun.com/api/v1'
DEFAULT_ROOT = Path(
    'F:/data/m2610skilldep/游戏/电子体育与竞速游戏/'
    'Speedrun.com 竞速排行接口_sd-770e5205df63/originals/sd-770e5205df63')
GB = 1024 ** 3
MAX_BYTES = 20 * GB
PAGE_SIZE = 200
GAP_SECONDS = 10.0
RETRY_WAITS = (60.0, 180.0)
MAX_RETRIES = 2
TRIAL_REQUESTS = 2
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证', 'challenge')
EXTRA_THROTTLE_TEXTS = ('too many requests', 'rate limit', 'ratelimit', 'slow down',
                        'temporarily blocked', '请求过多', '访问过于频繁', '请求过于频繁',
                        '操作过于频繁', '限制访问')
TRANSIENT_STATUSES = {500, 502, 503, 504}


class Stop(RuntimeError):
    """``code`` 0 = 试跑/正常收尾，1 = 失败，2 = 限流熔断，3 = 登录/验证码，4 = 字节上限。"""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class SkipItem(RuntimeError):
    """One game cannot be fetched (404 etc.); the crawl moves on."""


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


class Crawler:
    def __init__(self, registry, root: Path, *, max_bytes: int = MAX_BYTES,
                 trial: bool = False, trial_limit: int | None = None):
        self.reg = registry
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.trial = trial
        self.trial_limit = trial_limit
        self.max_bytes = min(int(max_bytes), MAX_BYTES)
        self.records_dir = (self.root if trial else self.root / 'files') / 'records'
        self.records_dir.mkdir(parents=True, exist_ok=True)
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
        self.manifest.setdefault('material_id', MATERIAL_ID)
        self.manifest.setdefault('source_url', SOURCE_URL)
        self.manifest.setdefault('files', {})
        self.state = _rj(self.state_path, {})
        if not isinstance(self.state, dict):
            self.state = {}
        self.state.setdefault('skipped', [])
        self.requests = int(self.state.get('requests') or 0)
        self.skipped_count = int(self.state.get('skipped_total') or len(self.state['skipped']))
        self.game_ids, self.first_round_pages = self._load_game_ids()
        self.total = len(self.game_ids)
        self.completed = sum(1 for gid in self.game_ids if self._done_valid(gid))
        self.used_bytes = bytes_on_disk(self.root)
        self.file_count = sum(1 for p in self.root.rglob('*') if p.is_file())
        self.saved = 0
        self.games_saved = 0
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

    def _load_game_ids(self) -> tuple[list[str], int]:
        files = sorted(DEFAULT_ROOT.glob('files/games_offset_*.json'))
        if not files:
            files = sorted(DEFAULT_ROOT.glob('games_offset_*.json'))
        ids: list[str] = []
        seen: set[str] = set()
        for path in files:
            data = _rj(path, {})
            rows = data.get('data') if isinstance(data, dict) else None
            for item in rows or []:
                gid = item.get('id') if isinstance(item, dict) else None
                if isinstance(gid, str) and gid and gid not in seen:
                    seen.add(gid)
                    ids.append(gid)
        if not ids:
            raise Stop(f'首轮游戏清单不存在或为空：{DEFAULT_ROOT}', 1)
        return ids, len(files)

    def _done_path(self, gid: str) -> Path:
        return self.records_dir / gid / 'done.json'

    def _done_valid(self, gid: str) -> bool:
        data = _rj(self._done_path(gid), None)
        return isinstance(data, dict) and data.get('complete') is True

    def _page_path(self, gid: str, kind: str, offset: int) -> Path:
        return self.records_dir / gid / kind / f'offset_{offset:06d}.json'

    @staticmethod
    def _page_url(gid: str, kind: str, offset: int) -> str:
        if kind == 'leaderboard':
            return f'{API_BASE}/games/{gid}/records?offset={offset}&max={PAGE_SIZE}'
        return f'{API_BASE}/runs?game={gid}&offset={offset}&max={PAGE_SIZE}'

    @staticmethod
    def _load_page(path: Path) -> dict[str, Any] | None:
        if not path.is_file() or path.stat().st_size == 0:
            return None
        data = _rj(path, None)
        if isinstance(data, dict) and isinstance(data.get('data'), list):
            return data
        return None

    @staticmethod
    def _next_offset(data: dict[str, Any], offset: int) -> int | None:
        rows = data.get('data') or []
        if not rows:
            return None
        pag = data.get('pagination') or {}
        links = pag.get('links') or []
        if not any(isinstance(x, dict) and x.get('rel') == 'next' for x in links):
            return None
        try:
            nxt = int(pag.get('offset', offset)) + int(pag.get('size', len(rows)))
        except (TypeError, ValueError):
            nxt = offset + len(rows)
        return nxt if nxt > offset else None

    def _maybe_report(self, force: bool = False) -> None:
        if self.reg is None:
            return
        current = time.monotonic()
        if not force and current - self.last_report_at < 600 and self.used_bytes - self.last_report_bytes < GB:
            return
        try:
            report_downloading(self.reg, MATERIAL_ID, self.root, self.used_bytes, source_url=SOURCE_URL)
        except Exception:  # noqa: BLE001 - a lost progress report never stops the crawl
            pass
        self.last_report_at = current
        self.last_report_bytes = self.used_bytes

    def _save(self) -> None:
        self.manifest.update({
            'material_id': MATERIAL_ID,
            'source_url': SOURCE_URL,
            'note': '首轮 games 清单保留；本次按游戏补 leaderboard 与 runs 分页，done.json 标记完成。',
            'file_count': self.file_count,
            'payload_bytes': self.used_bytes,
            'games_total': self.total,
            'games_done': self.completed,
            'skipped': self.skipped_count,
            'updated_at': now(),
        })
        self.state.update({
            'material_id': MATERIAL_ID,
            'requests': self.requests,
            'files': self.file_count,
            'used_bytes': self.used_bytes,
            'games_total': self.total,
            'games_done': self.completed,
            'skipped_total': self.skipped_count,
            'updated_at': now(),
        })
        if self.stop is not None:
            self.state.update(stop=str(self.stop), exit=self.stop.code)
        _wj(self.manifest_path, self.manifest)
        _wj(self.state_path, self.state)

    def _skip(self, gid: str, url: str, reason: str) -> None:
        self.skipped_count += 1
        if len(self.state['skipped']) < 500:
            self.state['skipped'].append({'game_id': gid, 'url': url, 'reason': reason[:300], 'at': now()})
        self._save()

    def _write_file(self, path: Path, body: bytes) -> None:
        if self.used_bytes + len(body) > self.max_bytes:
            raise Stop(f'达到单素材 {human(self.max_bytes)} 上限', 4)
        old_size = path.stat().st_size if path.is_file() else 0
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + '.part')
        part.write_bytes(body)
        os.replace(part, path)
        self.used_bytes += len(body) - old_size
        if not old_size:
            self.file_count += 1
        self.saved += 1
        if self.saved % 50 == 0:
            self._save()
        self._maybe_report()

    def _pace(self) -> None:
        if self.last:
            wait = self.last + GAP_SECONDS - time.time()
            if wait > 0:
                time.sleep(wait)

    @staticmethod
    def _throttle(status: int, body: bytes) -> str | None:
        reason = throttle_reason(status, body, expect_body=False)
        if reason:
            return reason
        low = body[:65536].decode('utf-8', errors='ignore').lower()
        hit = next((t for t in EXTRA_THROTTLE_TEXTS if t in low), None)
        return f'正文含“{hit}”' if hit else None

    @staticmethod
    def _login_or_captcha(body: bytes, content_type: str) -> str | None:
        text = body[:65536].decode('utf-8', errors='ignore')
        if 'html' not in (content_type or '').lower() and not text.lstrip().startswith('<'):
            return None
        low = text.lower()
        return next((t for t in CAPTCHA_TEXTS if t.lower() in low), None)

    def _request(self, url: str) -> tuple[bytes, dict[str, Any]]:
        last_exc: Exception | None = None
        for attempt in range(MAX_RETRIES + 1):
            if self.trial_limit is not None and self.requests >= self.trial_limit:
                raise Stop(f'达到试跑请求上限 {self.trial_limit}', 0)
            self._pace()
            self.requests += 1
            try:
                resp = self.session.get(url, timeout=(30, 120))
            except requests.RequestException as exc:
                self.last = time.time()
                last_exc = exc
                if self.trial or attempt >= MAX_RETRIES:
                    raise Stop(f'请求失败：{url}（{type(exc).__name__}）', 5) from exc
                time.sleep(random.uniform(*RETRY_WAITS))
                continue
            self.last = time.time()
            body = resp.content
            reason = self._throttle(resp.status_code, body)
            if reason:
                tripped = trip(self.reg, url, reason) if self.reg is not None else {
                    'tripped': False, 'trial': True}
                self.state['site_block'] = tripped
                self._save()
                raise Stop(f'访问受限，熔断并停止：{reason} {url}', 2)
            hit = self._login_or_captcha(body, resp.headers.get('Content-Type') or '')
            if resp.status_code in (401, 407) or hit:
                raise Stop(f'需要登录/验证码（{hit or resp.status_code}），停止且不绕过：{url}', 3)
            if resp.status_code in TRANSIENT_STATUSES:
                last_exc = RuntimeError(f'HTTP {resp.status_code}')
                if self.trial or attempt >= MAX_RETRIES:
                    raise Stop(f'服务端错误重试后仍失败：{url}（HTTP {resp.status_code}）', 5)
                time.sleep(random.uniform(*RETRY_WAITS))
                continue
            if resp.status_code in (404, 410):
                raise SkipItem(f'HTTP {resp.status_code}')
            if resp.status_code != 200:
                raise SkipItem(f'HTTP {resp.status_code}')
            try:
                parsed = json.loads(body.decode('utf-8'))
            except ValueError as exc:
                text = body[:200].decode('utf-8', errors='ignore')
                raise Stop(f'响应不是 JSON（{text!r}）：{url}', 1) from exc
            if not isinstance(parsed, dict) or not isinstance(parsed.get('data'), list):
                raise Stop(f'响应结构异常（缺少 data 列表）：{url}', 1)
            return body, parsed
        raise Stop(f'请求重试后仍失败：{url}（{last_exc}）', 5)

    def _crawl_pages(self, gid: str, kind: str) -> int:
        offset = 0
        pages = 0
        while True:
            path = self._page_path(gid, kind, offset)
            data = self._load_page(path)
            if data is None:
                if self.used_bytes >= self.max_bytes:
                    raise Stop(f'达到单素材 {human(self.max_bytes)} 上限', 4)
                body, data = self._request(self._page_url(gid, kind, offset))
                self._write_file(path, body)
            pages += 1
            nxt = self._next_offset(data, offset)
            if nxt is None:
                return pages
            offset = nxt

    def _crawl_game(self, gid: str) -> None:
        lb_pages = self._crawl_pages(gid, 'leaderboard')
        run_pages = self._crawl_pages(gid, 'runs')
        marker = {
            'material_id': MATERIAL_ID,
            'game_id': gid,
            'complete': True,
            'leaderboard_pages': lb_pages,
            'run_pages': run_pages,
            'source_url': f'{API_BASE}/games/{gid}/records',
            'completed_at': now(),
        }
        self._write_file(self._done_path(gid), json.dumps(marker, ensure_ascii=False, indent=1).encode('utf-8'))
        self.completed += 1
        self.games_saved += 1
        if self.games_saved % 10 == 0:
            self._save()

    def run(self) -> dict[str, Any]:
        try:
            self._maybe_report(force=True)
            for gid in self.game_ids:
                if self.stop is not None:
                    break
                if self._done_valid(gid):
                    continue
                if self.used_bytes >= self.max_bytes:
                    raise Stop(f'达到单素材 {human(self.max_bytes)} 上限', 4)
                try:
                    self._crawl_game(gid)
                except SkipItem as exc:
                    self._skip(gid, f'{API_BASE}/games/{gid}/records', str(exc))
                    continue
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
            'games_total': self.total,
            'games_done': self.completed,
            'trial': self.trial,
            'stop': str(self.stop) if self.stop else None,
            'exit': self.stop.code if self.stop else 0,
        }

    def _complete(self) -> bool:
        return (self.stop is None and self.skipped_count == 0 and self.completed >= self.total)

    def note(self) -> str:
        remaining = max(self.total - self.completed, 0)
        remaining_bytes = max(self.max_bytes - self.used_bytes, 0)
        text = (
            f'Speedrun.com 续采：首轮 bulk games 清单 {self.first_round_pages} 页/{self.total} 款已取，未重取；'
            f'本次补各游戏 /games/<id>/records 排行榜与 /runs 成绩记录，按分页落盘、done.json 标记完成。'
            f'已完成 {self.completed}/{self.total} 款，累计 {self.file_count} 个文件 {self.used_bytes} 字节'
            f'（本次 {self.requests} 次请求、新增 {self.saved} 个文件）。'
        )
        if remaining:
            text += f'余 {remaining} 款未完成；单素材 20GB 额度余 {human(remaining_bytes)}。'
        if self.stop is not None:
            text += f'停止：{self.stop}。'
        if self.used_bytes >= self.max_bytes:
            text += '已达单素材 20GB 上限，剩余额度 0，需后续批次或提高上限。'
        if self.skipped_count:
            text += f'跳过 {self.skipped_count} 款（明细见 resume-state.json）。'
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
            'scope': {'items': self.completed, 'note': self.note()},
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='python -m backend.core.skilldep_materials.sites.sd_770e5205df63',
        description='Speedrun.com 各游戏排行榜与成绩记录续采（可续、慢速、熔断）')
    parser.add_argument('--out', type=Path, help='正式产出目录，默认沿用首轮 originals/sd-770e5205df63')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='单素材字节上限，默认 20GB')
    parser.add_argument('--no-register', action='store_true', help='只抓取，不登记 CodeHub')
    args = parser.parse_args(argv)

    trial_n = int(os.environ.get('SKILLDEP_RESUME_TRIAL') or 0)
    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if trial_n and trial_dir:
        crawler = Crawler(None, Path(trial_dir), max_bytes=args.max_bytes, trial=True,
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

    crawler = Crawler(registry, Path(args.out) if args.out else DEFAULT_ROOT, max_bytes=args.max_bytes)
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
