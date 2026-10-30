"""京东 MSOM 2020 交易级数据集（sd-98717f83a58b，HF ``a6687543/MSOM_Data_Driven_Challenge_2020``）续采。

首轮只下了累计 ≤200MB 的 11/12 个文件，跳过 ``JD_click_data.csv``（920317454 B）。本模块用公开的
``/api/datasets/<repo>/tree/main`` 列文件（含 LFS sha256 与大小），对首轮目录里缺失或大小不符的文件用
``resolve/main`` 下载，``.part`` 支持 Range 断点续传，落盘后校验 LFS sha256，已下且大小吻合的跳过。
单文件顺序下载，文件之间间隔 3 秒（首轮 THROTTLE_SECONDS）；403/412/429 立即 ``site_guard.trip`` 熔断并停
（退出码 2）；需要登录（401）或出现验证码页则停且不熔断（退出码 3）。总量上限 20GB（``--max-bytes``），
超出的文件不下并在 scope.note 写明余量。结束登记 ``downloaded``（全部在盘）或 ``partial`` + scope.note 并读回。

``uv run python -m backend.core.skilldep_materials.sites.hf_msom_jd [--max-files N] [--no-register]``
中断后重跑同一命令即续。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

from ..acquire import register_and_verify
from ..download import USER_AGENT
from ..progress import ProgressReporter
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-98717f83a58b'
REPO = 'a6687543/MSOM_Data_Driven_Challenge_2020'
SOURCE_URL = f'https://huggingface.co/datasets/{REPO}'
TREE_API = f'https://huggingface.co/api/datasets/{REPO}/tree/main'
RESOLVE = f'https://huggingface.co/datasets/{REPO}/resolve/main/'
ROOT = Path('F:/CodeYun/materials/m2610skilldependency/sd-98717f83a58b')
GAP = 3.0  # 首轮请求间隔（samples.THROTTLE_SECONDS）
GB = 1024 ** 3
MAX_BYTES = 20 * GB
CHUNK = 1024 * 1024
NET_WAITS = (30, 60, 120)

log = logging.getLogger('hf_msom_jd')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


class Crawler:
    def __init__(self, registry, root: Path = ROOT, *, max_bytes: int = MAX_BYTES, progress: bool = True):
        self.reg, self.root, self.max_bytes = registry, Path(root), max_bytes
        self.http = requests.Session()
        self.http.headers.update({'User-Agent': USER_AGENT})
        self.added = 0
        self.last = 0.0
        assert_open(registry, SOURCE_URL)
        self.reporter = ProgressReporter(registry, MATERIAL_ID, self.root, source_url=SOURCE_URL, announce=True,
                                         scope=lambda: {'note': f'续采中，本轮新增 {self.added} 字节'}) if progress else None

    def check(self, resp: requests.Response, url: str) -> None:
        if reason := throttle_reason(resp.status_code, None, expect_body=False):
            raise Stop(f'限流熔断 {reason}: {url} {trip(self.reg, url, reason)}')
        if resp.status_code in (401, 407):
            raise Stop(f'需要登录（HTTP {resp.status_code}），不续采：{url}', 3)
        ctype = resp.headers.get('Content-Type', '')
        if resp.status_code == 200 and 'html' in ctype and 'resolve' in url:
            from ..page_set import CAPTCHA_TEXTS
            head = next(resp.iter_content(20000), b'').decode('utf-8', 'ignore').lower()
            if any(t.lower() in head for t in CAPTCHA_TEXTS):
                raise Stop(f'验证码页，停止且不绕过：{url}', 3)

    def sleep_gap(self) -> None:
        if (d := GAP - (time.time() - self.last)) > 0:
            time.sleep(d)

    def listing(self) -> list[dict[str, Any]]:
        self.sleep_gap()
        resp = self.http.get(TREE_API, timeout=60)
        self.last = time.time()
        self.check(resp, TREE_API)
        resp.raise_for_status()
        return [e for e in resp.json() if e.get('type') == 'file']

    def have(self, entry: dict[str, Any]) -> bool:
        p = self.root / entry['path']
        return p.is_file() and p.stat().st_size == entry['size']

    def fetch(self, entry: dict[str, Any]) -> None:
        name, size = entry['path'], entry['size']
        url = RESOLVE + quote(name)
        target = self.root / name
        part = target.with_name(target.name + '.part')
        for wait in (*NET_WAITS, None):
            have = part.stat().st_size if part.is_file() else 0
            if have > size:
                part.unlink()
                have = 0
            self.sleep_gap()
            try:
                if have < size:
                    headers = {'Range': f'bytes={have}-'} if have else {}
                    with self.http.get(url, headers=headers, stream=True, timeout=(30, 120)) as resp:
                        self.last = time.time()
                        self.check(resp, url)
                        if resp.status_code == 416:
                            part.unlink(missing_ok=True)
                            continue
                        resp.raise_for_status()
                        if have and resp.status_code != 206:  # 服务端不支持 Range：从头来
                            have = 0
                        with part.open('ab' if have else 'wb') as fh:
                            for chunk in resp.iter_content(CHUNK):
                                fh.write(chunk)
                                have += len(chunk)
                                self.added += len(chunk)
                                if self.reporter:
                                    self.reporter.update(self.added)
                if part.stat().st_size != size:
                    raise requests.RequestException(f'大小不符 {part.stat().st_size}/{size}')
                break
            except requests.RequestException as exc:
                self.last = time.time()
                if wait is None:
                    raise Stop(f'{name} 网络错误重试用尽：{type(exc).__name__}（.part 保留，重跑续传）', 1) from exc
                log.warning('%s 网络错误 %s，%d 秒后重试', name, type(exc).__name__, wait)
                time.sleep(wait)
        digest = hashlib.sha256()
        with part.open('rb') as fh:
            while chunk := fh.read(CHUNK):
                digest.update(chunk)
        want = (entry.get('lfs') or {}).get('oid')
        if want and digest.hexdigest() != want:
            part.rename(part.with_name(target.name + '.badsha'))
            raise Stop(f'{name} sha256 不符（期望 {want}）', 1)
        os.replace(part, target)
        log.info('已取 %s %d 字节', name, size)

    def run(self, max_files: int | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {'fetched': [], 'left': []}
        entries: list[dict[str, Any]] = []
        try:
            entries = self.listing()
            out['total_files'] = len(entries)
            todo = sorted((e for e in entries if not self.have(e)), key=lambda e: e['size'])
            for e in todo:
                used = sum(f.stat().st_size for f in self.root.glob('*') if f.is_file())
                if max_files is not None and len(out['fetched']) >= max_files:
                    out['left'].append(e['path'])
                    out['stopped'] = f'达到 --max-files {max_files}'
                    continue
                if used + e['size'] > self.max_bytes:
                    out['left'].append(e['path'])
                    out['over_cap'] = True
                    continue
                self.fetch(e)
                out['fetched'].append(e['path'])
            out['finished'] = not out['left']
        except SiteBlocked as exc:
            out['stopped'], out['exit'] = str(exc), 2
        except Stop as exc:
            out['stopped'], out['exit'] = str(exc), exc.code
            out['left'] = [e['path'] for e in entries if not self.have(e)]
            log.error('停止：%s', exc)
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        files = sorted(f for f in self.root.iterdir() if f.is_file() and not f.name.endswith(('.part', '.badsha')))
        size = sum(f.stat().st_size for f in files)
        manifest = self.root / 'manifest.json'
        entries = [{'path': f.name, 'size_bytes': f.stat().st_size} for f in files if f != manifest]
        manifest.write_text(json.dumps({
            'schema': 'codeyun.skilldep_partial_manifest/v1' if out.get('left') else 'codeyun.skilldep_manifest/v1',
            'material_id': MATERIAL_ID, 'source_url': SOURCE_URL, 'generated_at': now(),
            'status': 'partial' if out.get('left') else 'downloaded', 'files': entries}, ensure_ascii=False, indent=1),
            encoding='utf-8')
        complete = bool(out.get('finished'))
        rec: dict[str, Any] = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
            'status': 'downloaded' if complete else 'partial', 'path': self.root.as_posix(),
            'size_bytes': size + manifest.stat().st_size, 'manifest_path': manifest.as_posix(),
            'manifest_sha256': hashlib.sha256(manifest.read_bytes()).hexdigest(), 'source_url': SOURCE_URL,
            'finished_at': now()}
        if complete:
            rec['scope'] = {'items': len(entries), 'note': f'HF 数据集 {REPO} 全部 {len(entries)} 个文件（含 JD_click_data.csv）。'}
        else:
            why = '（单素材 20GB 上限）' if out.get('over_cap') else ''
            rec['scope'] = {'items': len(entries), 'note': f'HF 数据集 {REPO} 余 {len(out["left"])} 个文件未取{why}：'
                                                          f'{", ".join(out["left"])}，重跑 hf_msom_jd 续采。'}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.hf_msom_jd',
                                     description='京东 MSOM 2020 数据集续采（Range 断点续传，熔断即停）')
    parser.add_argument('--max-files', type=int, help='本轮最多下载的新文件数（试跑；试跑不登记）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--no-progress', action='store_true')
    parser.add_argument('--no-register', action='store_true')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    from ..codehub import CodeHubSkillDep
    crawler = Crawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes, progress=not args.no_progress)
    out = crawler.run(args.max_files)
    if out.get('exit') in (2, 3):  # 熔断/需登录：不登记，原样退出
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out['exit']
    if args.max_files is None and not args.no_register:
        out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get('finished') or out.get('stopped', '').startswith('达到 --max-files') else out.get('exit', 1)


if __name__ == '__main__':
    raise SystemExit(main())
