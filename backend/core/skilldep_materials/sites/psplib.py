"""PSPLIB 项目调度问题库（www.om-db.wi.tum.de/psplib，sd-691ef6946add）续采。

首轮（psplib-nist）已取完 scope 内全部数据：单模式 2040/2040、多模式 24 组 11182，另有 6 篇论文、解文件和 ProGen 参数；
``manifest['missing']`` 只剩 4 个源站 HTTP 404 的链接（solutions.php 与 3 个 PDF）。ProGen 生成器 .exe（程序）、
TU Clausthal 站外实例、zip 重复包和表单页是首轮有意排除的，本模块不碰。

所以续采只做一件事：按首轮间隔（2.5 秒，串行）重探这 4 个链接，取到的写入 ``raw/``、补进新 manifest 并更新
``manifests/latest.json``；仍 404 的保留在 ``missing``。403/412/429/限流文案立即 ``site_guard.trip`` 并停（退出码 2）；
验证码页停且不熔断（退出码 3）。结束登记：``missing`` 全清为 ``downloaded``；仍有缺口为 ``partial`` + ``scope.note``，
读回核对。

``uv run python -m backend.core.skilldep_materials.sites.psplib [--probe-only N] [--no-register]``，可重复运行。
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import requests

from ..acquire import register_and_verify
from ..page_set import CAPTCHA_TEXTS
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-691ef6946add'
ROOT = Path('F:/CodeYun/materials/m2610skilldependency/staging/psplib-nist-20261021/sd-691ef6946add')
SOURCE_URL = 'https://www.om-db.wi.tum.de/psplib/'
GAP = 2.5  # 首轮 bounds.gap_s
TIMEOUT = 25
GB = 1024 ** 3
MAX_BYTES = 20 * GB
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0 Safari/537.36')

log = logging.getLogger('psplib')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def load_manifest(root: Path) -> tuple[dict[str, Any], Path]:
    latest = json.loads((root / 'manifests' / 'latest.json').read_text('utf-8'))
    path = Path(latest['manifest'])
    return json.loads(path.read_text('utf-8')), path


def raw_rel(url: str) -> str:
    parts = urlsplit(url)
    return f'raw/{parts.netloc}{parts.path}'


def write_manifest(root: Path, m: dict[str, Any]) -> Path:
    m['counts'] = {'excluded': len(m['excluded']), 'files': len(m['files']), 'missing': len(m['missing'])}
    m['payload_bytes'] = sum(e['bytes'] for e in m['files'])
    m['status'] = 'partial' if m['missing'] else 'downloaded'
    m['complete'] = not m['missing']
    m['generated_at'] = now()
    data = json.dumps(m, ensure_ascii=False, sort_keys=True, indent=1).encode('utf-8')
    sha = hashlib.sha256(data).hexdigest()
    path = root / 'manifests' / f'{sha}.json'
    path.write_bytes(data)
    tmp = root / 'manifests' / 'latest.json.tmp'
    tmp.write_text(json.dumps({'manifest': path.as_posix(), 'sha256': sha, 'status': m['status']}), encoding='utf-8')
    os.replace(tmp, root / 'manifests' / 'latest.json')
    return path


class PsplibResume:
    def __init__(self, registry, root: Path = ROOT, *, max_bytes: int = MAX_BYTES):
        self.reg, self.root, self.max_bytes = registry, Path(root), max_bytes
        self.m, self.mpath = load_manifest(self.root)
        self.http = requests.Session()
        self.http.headers['User-Agent'] = UA
        self.last = 0.0
        self.fetched = 0
        assert_open(registry, SOURCE_URL)

    def probe(self, row: dict[str, Any]) -> None:
        url = row['url']
        if (d := self.last + GAP - time.time()) > 0:
            time.sleep(d)
        try:
            resp = self.http.get(url, timeout=TIMEOUT)
        except requests.RequestException as exc:
            self.last = time.time()
            row.update(status='failed', error=f'{type(exc).__name__}: {exc}'[:200], attempts=row.get('attempts', 0) + 1)
            return
        self.last = time.time()
        row['attempts'] = row.get('attempts', 0) + 1
        if reason := throttle_reason(resp.status_code, resp.content, expect_body=resp.status_code == 200):
            raise Stop(f'限流熔断 {reason}: {url} {trip(self.reg, url, reason)}')
        if resp.status_code != 200 or not resp.content:
            row.update(status='failed', error=f'HTTP {resp.status_code}')
            return
        ctype = resp.headers.get('Content-Type', '')
        if 'html' in ctype and not url.lower().endswith('.pdf'):
            low = resp.content[:20000].decode('utf-8', 'ignore').lower()
            if any(t.lower() in low for t in CAPTCHA_TEXTS):
                raise Stop(f'验证码页，停止且不绕过：{url}', 3)
        if url.lower().endswith('.pdf') and not resp.content.startswith(b'%PDF'):
            row.update(status='failed', error=f'HTTP 200 但不是 PDF（{ctype}）')  # 站点的 FILE MISSING 软 404 页
            return
        rel = raw_rel(url)
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        part = p.with_name(p.name + '.part')
        part.write_bytes(resp.content)
        os.replace(part, p)
        self.m['files'].append({
            'bytes': len(resp.content), 'content_type': ctype, 'fetched_at': now(), 'kind': row.get('kind', 'file'),
            'path': rel, 'sha256': hashlib.sha256(resp.content).hexdigest(), 'url': url})
        row['status'] = 'ok'
        self.fetched += 1

    def run(self, limit: int | None = None) -> dict[str, Any]:
        m_before = copy.deepcopy(self.m['missing'])
        out: dict[str, Any] = {'missing_at_start': [r['url'] for r in m_before]}
        try:
            for row in self.m['missing'][:limit]:
                if sum(e['bytes'] for e in self.m['files']) >= self.max_bytes:
                    raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
                self.probe(row)
                log.info('%s -> %s %s', row['url'], row['status'], row.get('error') or '')
        except Stop as exc:
            out['stopped'], out['exit'] = str(exc), exc.code
            log.error('停止：%s', exc)
        self.m['missing'] = [r for r in self.m['missing'] if r['status'] != 'ok']
        out['fetched'] = self.fetched
        out['missing_now'] = [{'url': r['url'], 'error': r.get('error')} for r in self.m['missing']]
        if self.fetched:
            self.mpath = write_manifest(self.root, self.m)
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        left = out['missing_now']
        sha = hashlib.sha256(self.mpath.read_bytes()).hexdigest()
        rec: dict[str, Any] = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
            'status': 'partial' if left else 'downloaded', 'path': self.root.as_posix(),
            'size_bytes': sum(e['bytes'] for e in self.m['files']),
            'manifest_path': self.mpath.as_posix(), 'manifest_sha256': sha, 'source_url': SOURCE_URL, 'finished_at': now()}
        base = ('单模式实例 2040/2040（j30 480、j60 480、j90 480、j120 600），多模式实例 24 组共 11182 个，解文件、ProGen 参数、'
                f'论文已取；{len(self.m["files"])} 个文件已核验')
        if left:
            names = '、'.join(urlsplit(r["url"]).path.rsplit('/', 1)[-1] for r in left)
            rec['scope'] = {'items': len(self.m['files']),
                            'note': f'{base}。重探仍缺 {len(left)} 个：{names}（源站 HTTP 404，站点自身标注 FILE MISSING，非限流）；'
                                    '有意不取：progen-sfx.exe 程序、TU Clausthal 站外实例、zip 重复包、表单页。'}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.psplib',
                                     description='PSPLIB 续采：重探首轮缺口链接（可续跑，熔断即停）')
    parser.add_argument('--probe-only', type=int, metavar='N', help='本轮最多探 N 个缺口（试跑；试跑不登记）')
    parser.add_argument('--no-register', action='store_true')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    from ..codehub import CodeHubSkillDep
    try:
        crawler = PsplibResume(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes)
    except SiteBlocked as exc:
        print(str(exc))
        return 2
    out = crawler.run(args.probe_only)
    if out.get('exit') in (2, 3):
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out['exit']
    if args.probe_only is None and not args.no_register:
        out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return out.get('exit', 0)


if __name__ == '__main__':
    raise SystemExit(main())
