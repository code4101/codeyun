"""OpenF1 赛车遥测接口（api.openf1.org，sd-199d3b229707）续采爬虫。

首轮（t2-3 ``openf1``）只取了 2023–2026 的 meetings/sessions，以及 240 个正赛/排位/冲刺场次的 8 个小端点
（drivers/laps/pit/stints/weather/race_control/session_result/starting_grid），当时因 2GB 上限明确未含逐车遥测。
本模块在单素材 20GB 上限内，沿用首轮 manifest 格式（``files``，键 ``<端点>:<session_key>[:<车号>]``）补：

1. 其余按场次的小端点（position/intervals/team_radio/overtakes）；
2. 首轮 8 个端点里已结束场次的缺口复查（API 对空结果回 404 ``No results found``，记入 ``empty`` 后不再请求）；
3. 逐车遥测 car_data / location，按 Race → Qualifying → Sprint → Sprint Qualifying/Shootout、开赛时间升序，
   每场每车手各一个文件，直到取完或达 ``--max-bytes``。

节奏沿用首轮：串行，每次请求间隔 10–12 秒，不走系统代理。403/412/429/限流文案立即 ``site_guard.trip`` 熔断并停
（退出码 2）；单素材 20GB 达到即停（退出码 4）并登记 partial 写明余量。5xx/网络错误稍候重试，仍失败的记入
``errors`` 后跳过。全部取完登记 ``downloaded``，否则 ``partial`` + ``scope.note``，并读回。

``uv run python -m backend.core.skilldep_materials.sites.openf1 [--max-requests N] [--only car_data,location]``，
重跑同一命令即续；``--max-requests`` 为试跑，不登记。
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
from typing import Any, Iterator

import requests

from ..acquire import register_and_verify
from ..progress import report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-199d3b229707'
ROOT = Path('F:/data/m2610skilldep/游戏/电子体育与竞速游戏/OpenF1 赛车遥测接口_sd-199d3b229707/originals/sd-199d3b229707')
SOURCE_URL = 'https://api.openf1.org/v1/meetings'
BASE = 'https://api.openf1.org/v1/'
GAP = (10.0, 12.0)  # 首轮间隔
GB = 1024 ** 3
MAX_BYTES = 20 * GB
SESSION_ORDER = ('Race', 'Qualifying', 'Sprint', 'Sprint Qualifying', 'Sprint Shootout')
FIRST_ROUND = ('drivers', 'laps', 'pit', 'stints', 'weather', 'race_control', 'session_result', 'starting_grid')
SESSION_EXTRA = ('position', 'intervals', 'team_radio', 'overtakes')
TELEMETRY = ('car_data', 'location')
RETRY_WAITS = (60, 120)

log = logging.getLogger('openf1')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


class OpenF1Crawler:
    def __init__(self, registry, root: Path = ROOT, *, max_bytes: int = MAX_BYTES, progress: bool = True):
        self.reg, self.root, self.max_bytes, self.progress = registry, Path(root), max_bytes, progress
        self.mpath = self.root / 'manifest.json'
        self.m: dict[str, Any] = json.loads(self.mpath.read_text('utf-8'))
        for k, v in (('files', {}), ('errors', {}), ('empty', {})):
            self.m.setdefault(k, v)
        self.http = requests.Session()
        self.http.trust_env = False  # 首轮 proxy=False：直连，不走系统代理
        self.http.headers['User-Agent'] = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) CodeYun-SkillDep'
        self.last, self.n, self.stored = 0.0, 0, 0
        self.stats = {'fetched': 0, 'empty': 0, 'failed': 0}
        self.sessions = self._sessions()
        assert_open(registry, SOURCE_URL)

    # ---- scope -------------------------------------------------------------
    def _sessions(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for y in (2023, 2024, 2025, 2026):
            rows += json.loads((self.root / 'files' / f'sessions_{y}.json').read_text('utf-8'))
        stamp = datetime.now(timezone.utc).isoformat()
        rows = [s for s in rows if s['session_name'] in SESSION_ORDER and not s.get('is_cancelled')
                and (s.get('date_end') or '9999') <= stamp]  # 未结束的场次没有数据
        return sorted(rows, key=lambda s: (SESSION_ORDER.index(s['session_name']) if s['session_name'] == 'Race'
                                           else 1 + SESSION_ORDER.index(s['session_name']), s['date_start']))

    def drivers(self, sk: int) -> list[int]:
        p = self.root / 'files' / 'drivers' / f'{sk}.json'
        if not p.is_file():
            return []
        return sorted({d['driver_number'] for d in json.loads(p.read_text('utf-8'))})

    def tasks(self, only: set[str] | None) -> Iterator[tuple[str, str, str, str]]:
        """(key, 相对路径, URL, 端点)。已取到或已确认为空的在 ``fetch`` 里跳过。"""
        want = lambda e: only is None or e in only  # noqa: E731
        for ep in SESSION_EXTRA:
            if want(ep):
                for s in self.sessions:
                    sk = s['session_key']
                    yield f'{ep}:{sk}', f'{ep}/{sk}.json', f'{BASE}{ep}?session_key={sk}', ep
        for ep in FIRST_ROUND:
            if want(ep):
                for s in self.sessions:
                    sk = s['session_key']
                    yield f'{ep}:{sk}', f'{ep}/{sk}.json', f'{BASE}{ep}?session_key={sk}', ep
        for s in self.sessions:
            sk = s['session_key']
            for dn in self.drivers(sk):
                for ep in TELEMETRY:
                    if want(ep):
                        yield (f'{ep}:{sk}:{dn}', f'{ep}/{sk}_{dn}.json',
                               f'{BASE}{ep}?session_key={sk}&driver_number={dn}', ep)

    # ---- bookkeeping -------------------------------------------------------
    def bytes(self) -> int:
        return sum(e['size_bytes'] for e in self.m['files'].values())

    def disk_bytes(self) -> int:
        return sum(f.stat().st_size for f in self.root.rglob('*') if f.is_file() and f.name != 'manifest.json')

    def save(self) -> None:
        self.m.update(file_count=len(self.m['files']), payload_bytes=self.bytes(), updated_at=now())
        tmp = self.mpath.with_name('manifest.json.tmp')
        tmp.write_text(json.dumps(self.m, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, self.mpath)

    def have(self, key: str, rel: str) -> bool:
        if key in self.m['empty']:
            return True
        e = self.m['files'].get(key)
        p = self.root / e['path'] if e else None
        return bool(p and p.is_file() and p.stat().st_size == e['size_bytes'])

    def report(self, force: bool = False) -> None:
        if self.progress and (force or self.stored % 50 == 0):
            report_downloading(self.reg, MATERIAL_ID, self.root, self.disk_bytes(), source_url=SOURCE_URL)

    # ---- network -----------------------------------------------------------
    def fetch(self, key: str, rel: str, url: str) -> bool:
        """取一个文件；成功/确认为空返回 True，失败（已记入 errors）返回 False。"""
        if self.have(key, rel):
            return True
        if self.n % 40 == 0:
            try:
                assert_open(self.reg, url)
            except SiteBlocked as exc:
                raise Stop(str(exc)) from exc
        self.n += 1
        p = self.root / 'files' / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        part = p.with_name(p.name + '.part')
        for wait in (*RETRY_WAITS, None):
            if (d := self.last + random.uniform(*GAP) - time.time()) > 0:
                time.sleep(d)
            try:
                with self.http.get(url, stream=True, timeout=(30, 180)) as r:
                    self.last = time.time()
                    if r.status_code >= 500 and wait is not None:
                        pass
                    else:
                        return self._store(key, rel, url, r, part, p)
            except requests.RequestException as exc:
                self.last = time.time()
                part.unlink(missing_ok=True)
                if wait is None:
                    self.m['errors'][key] = f'{type(exc).__name__}: {exc}'[:200]
                    self.save()
                    self.stats['failed'] += 1
                    return False
            time.sleep(wait or 0)
        return False

    def _store(self, key: str, rel: str, url: str, r: requests.Response, part: Path, p: Path) -> bool:
        if r.status_code == 404:
            body = r.content[:2000]
            if b'No results found' in body:
                self.m['empty'][key] = now()
                self.m['errors'].pop(key, None)
                self.save()
                self.stats['empty'] += 1
                return True
        if r.status_code != 200:
            if reason := throttle_reason(r.status_code, r.content):
                raise Stop(f'限流熔断 {reason}: {url} {trip(self.reg, url, reason)}')
            self.m['errors'][key] = f'HTTP {r.status_code}'
            self.save()
            self.stats['failed'] += 1
            return False
        h, n, head = hashlib.sha256(), 0, b''
        with open(part, 'wb') as f:
            for chunk in r.iter_content(1 << 20):
                if not head:
                    head = chunk[:65536]
                    if reason := throttle_reason(200, head, expect_body=False):
                        f.close()
                        part.unlink(missing_ok=True)
                        raise Stop(f'限流熔断 {reason}: {url} {trip(self.reg, url, reason)}')
                n += len(chunk)
                if self.bytes() + n > self.max_bytes:
                    f.close()
                    part.unlink(missing_ok=True)
                    raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
                h.update(chunk)
                f.write(chunk)
        os.replace(part, p)
        self.m['files'][key] = {'path': f'files/{rel}', 'source_url': url, 'size_bytes': n, 'sha256': h.hexdigest(),
                                'content_type': r.headers.get('Content-Type', ''), 'fetched_at': now()}
        self.m['errors'].pop(key, None)
        self.save()
        self.stored += 1
        self.stats['fetched'] += 1
        self.report()
        return True

    # ---- run / register ----------------------------------------------------
    def pending(self, only: set[str] | None) -> int:
        return sum(1 for key, rel, _u, _e in self.tasks(only) if not self.have(key, rel))

    def run(self, max_requests: int | None, only: set[str] | None) -> dict[str, Any]:
        out: dict[str, Any] = {'pending_at_start': self.pending(only)}
        try:
            for key, rel, url, _ep in self.tasks(only):
                if self.have(key, rel):
                    continue
                if max_requests is not None and self.n >= max_requests:
                    out['stopped'] = f'达到 --max-requests {max_requests}'
                    break
                if self.bytes() >= self.max_bytes:
                    raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
                self.fetch(key, rel, url)
                if self.n % 50 == 0:
                    log.info('已请求 %d 次，累计 %.2fGB，%s', self.n, self.bytes() / GB, self.stats)
            else:
                out['finished'] = True
        except Stop as exc:
            out['stopped'], out['exit'] = str(exc), exc.code
            log.error('停止：%s', exc)
        finally:
            self.save()
            out['stats'] = self.stats
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        left = self.pending(None)
        rec: dict[str, Any] = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
            'status': 'downloaded' if left == 0 else 'partial', 'path': self.root.as_posix(),
            'size_bytes': self.disk_bytes(), 'manifest_path': self.mpath.as_posix(),
            'manifest_sha256': hashlib.sha256(self.mpath.read_bytes()).hexdigest(),
            'source_url': SOURCE_URL, 'finished_at': now()}
        tele = sum(1 for k in self.m['files'] if k.split(':')[0] in TELEMETRY)
        if left:
            why = '（单素材 20GB 上限已达）' if out.get('exit') == 4 else ''
            rec['scope'] = {'items': len(self.m['files']),
                            'note': f'2023–2026 已结束的 {len(self.sessions)} 个正赛/排位/冲刺场次；已取 {len(self.m["files"])} 个文件'
                                    f'（含逐车遥测 car_data/location {tele} 个），余 {left} 个请求未取{why}，重跑 openf1 续采。'}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.openf1',
                                     description='OpenF1 逐车遥测等续采（可续跑，熔断即停）')
    parser.add_argument('--max-requests', type=int, help='本轮最多发出的请求数（试跑用；试跑不登记）')
    parser.add_argument('--only', help='只取这些端点，逗号分隔（试跑用）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--no-progress', action='store_true', help='不上报 downloading 进度')
    parser.add_argument('--log', type=Path)
    args = parser.parse_args(argv)
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if args.log:
        args.log.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(args.log, encoding='utf-8'))
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s', handlers=handlers)
    from ..codehub import CodeHubSkillDep
    crawler = OpenF1Crawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes, progress=not args.no_progress)
    out = crawler.run(args.max_requests, set(args.only.split(',')) if args.only else None)
    if out.get('exit') == 2:  # 熔断：不登记，原样退出
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 2
    if args.max_requests is None and not args.only:
        out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get('finished') or 'max-requests' in str(out.get('stopped')) else out.get('exit', 1)


if __name__ == '__main__':
    raise SystemExit(main())
