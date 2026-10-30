"""WHUCAD 参数化特征 CAD 数据集（sd-b9477cdf75c1）续采：Mesh / Brep 两个 Gitee 公开仓库。

首轮只取了 GitHub 仓库快照 zip（含 ``data/vec`` 向量格式）。README 另给三种格式：

* Mesh  https://gitee.com/fred926/whucad-mesh  （匿名可 git 拉取）
* Brep  https://gitee.com/fred926/whucad-brep  （匿名可 git 拉取）
* Multiview  wdisk.whu.edu.cn 网盘分享（需提取码，属网盘/验证页，本爬虫不取、不绕过）

做法：``git clone --filter=blob:none --no-checkout`` 只取目录树，再按分片目录（``Mesh/0000`` …）逐片
``sparse-checkout`` 取 blob；已完成分片记入 ``whucad-state.json``，重跑即续。每次联网的 git 操作之间随机等待
10–20 秒（首轮 listing_crawl 的间隔，不调快）。输出写入首轮目录 ``<out_dir>/files/whucad-{mesh,brep}/``，
``manifest.json`` 沿用首轮格式追加 ``files`` 条目。

403/412/429/限流文案 → ``site_guard.trip`` 熔断并停（退出码 2）；要求登录/验证码 → 停且不熔断（退出码 3）；
单素材 20GB（``--max-bytes``，含首轮已取）达到即停（退出码 4），``scope.note`` 写明余量。

``uv run python -m backend.core.skilldep_materials.sites.whucad [--max-shards N]``（给了 ``--max-shards`` 为试跑，不登记）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import random
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..acquire import register_and_verify
from ..progress import report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-b9477cdf75c1'
ROOT = Path('F:/data/m2610skilldep/设计/工业设计/WHUCAD 参数化特征 CAD 数据集（武汉大学）_sd-b9477cdf75c1'
            '/originals/sd-b9477cdf75c1')
SOURCE_URL = 'https://github.com/fazhihe/WHUCAD'
REPOS = {'whucad-mesh': 'https://gitee.com/fred926/whucad-mesh.git',
         'whucad-brep': 'https://gitee.com/fred926/whucad-brep.git'}
MULTIVIEW = 'https://wdisk.whu.edu.cn/d/2cc15db07f7640b6b0e0'
GAP = (10.0, 20.0)  # 首轮 listing_crawl 配置 interval_seconds
GB = 1024 ** 3
MAX_BYTES = 20 * GB
AUTH_TEXTS = ('Authentication failed', 'could not read Username', 'terminal prompts disabled', 'HTTP 401',
              'requested URL returned error: 401', 'Repository not found', 'captcha', '验证码', '请登录')
RETRY_WAITS = (60, 120)

log = logging.getLogger('whucad')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def shard_of(path: str) -> str:
    """分片目录：前两级路径（``Mesh/0000/x.stl`` → ``Mesh/0000``）；顶层文件归 ``.``。"""
    parts = path.split('/')
    return '/'.join(parts[:2]) if len(parts) > 2 else '.'


def parse_tree(raw: str) -> dict[str, list[tuple[str, int]]]:
    """``git ls-tree -r -l`` 输出 → ``{分片: [(路径, 字节)]}``。"""
    shards: dict[str, list[tuple[str, int]]] = {}
    for line in raw.splitlines():
        meta, _, path = line.partition('\t')
        f = meta.split()
        if len(f) < 4 or f[1] != 'blob':
            continue
        shards.setdefault(shard_of(path), []).append((path, int(f[3]) if f[3].isdigit() else 0))
    return shards


class WhucadCrawler:
    def __init__(self, registry, root: Path = ROOT, *, max_bytes: int = MAX_BYTES, progress: bool = True):
        self.reg, self.root, self.max_bytes, self.progress = registry, Path(root), max_bytes, progress
        self.mpath, self.spath = self.root / 'manifest.json', self.root / 'whucad-state.json'
        self.m: dict[str, Any] = json.loads(self.mpath.read_text('utf-8'))
        self.state: dict[str, Any] = (json.loads(self.spath.read_text('utf-8')) if self.spath.is_file()
                                      else {'done': {}, 'sizes': {}})
        self.last = 0.0
        self.shards: dict[str, dict[str, list[tuple[str, int]]]] = {}
        assert_open(registry, REPOS['whucad-mesh'])

    # ---- 持久化 ----
    def _write(self, path: Path, data: Any) -> None:
        tmp = path.with_name(path.name + '.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, path)

    def save(self) -> None:
        self.m.update(file_count=len(self.m['files']), payload_bytes=self.bytes(), updated_at=now())
        self._write(self.mpath, self.m)
        self._write(self.spath, self.state)

    def bytes(self) -> int:
        return sum(e['size_bytes'] for e in self.m['files'])

    # ---- git ----
    def git(self, args: list[str], cwd: Path | None = None, *, net: bool = True, timeout: int = 7200) -> str:
        env = {**os.environ, 'GIT_TERMINAL_PROMPT': '0', 'GCM_INTERACTIVE': 'never'}
        for wait in (*RETRY_WAITS, None):
            if net and (d := self.last + random.uniform(*GAP) - time.time()) > 0:
                time.sleep(d)
            try:
                p = subprocess.run(['git', '-c', 'core.longpaths=true', '-c', 'protocol.version=2', *args], cwd=cwd,
                                   env=env, capture_output=True, text=True, encoding='utf-8', errors='replace',
                                   timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                p = subprocess.CompletedProcess(args, 124, '', f'timeout {exc}')
            if net:
                self.last = time.time()
            if p.returncode == 0:
                return p.stdout
            err = (p.stderr or '')[-2000:]
            url = next((u for u in REPOS.values() if u in ' '.join(args)), REPOS['whucad-mesh'])
            for status in (403, 412, 429):
                if f'error: {status}' in err or f'HTTP {status}' in err or f'returned error: {status}' in err:
                    raise Stop(f'限流熔断 HTTP {status}: {trip(self.reg, url, f"HTTP {status}")}')
            if reason := throttle_reason(0, err.encode('utf-8', 'ignore'), expect_body=False):
                raise Stop(f'限流熔断 {reason}: {trip(self.reg, url, reason)}')
            if any(t in err for t in AUTH_TEXTS):
                raise Stop(f'需要登录/验证，停止且不绕过：{err.strip()[-300:]}', 3)
            if wait is None:
                raise Stop(f'git 失败（{p.returncode}）：{err.strip()[-300:]}', 1)
            time.sleep(wait)
        raise AssertionError

    def repo_dir(self, name: str) -> Path:
        return self.root / 'files' / name

    def prepare(self, name: str) -> None:
        """克隆目录树（无 blob、无检出）并读出分片清单；已克隆只列清单。"""
        d = self.repo_dir(name)
        if not (d / '.git').is_dir():
            d.parent.mkdir(parents=True, exist_ok=True)
            self.git(['clone', '--filter=blob:none', '--no-checkout', '--depth=1', REPOS[name], str(d)])
        self.git(['sparse-checkout', 'init', '--cone'], d, net=False)
        raw = self.git(['ls-tree', '-r', '-l', 'HEAD'], d, net=False)
        self.shards[name] = parse_tree(raw)
        self.state['sizes'][name] = {s: sum(b for _, b in fs) for s, fs in self.shards[name].items()}

    def todo(self) -> list[tuple[str, str]]:
        return [(n, s) for n in REPOS for s in sorted(self.shards.get(n, {}))
                if s not in self.state['done'].get(n, [])]

    def fetch_shard(self, name: str, shard: str) -> None:
        d = self.repo_dir(name)
        if shard != '.':  # cone 模式顶层文件本就在内；add 不会撤掉已取分片
            self.git(['sparse-checkout', 'add', shard], d)
        self.git(['read-tree', '-mu', 'HEAD'], d)
        entries, rels = [], set()
        for rel, size in self.shards[name][shard]:
            p = d / rel
            if not p.is_file() or p.stat().st_size != size:
                raise Stop(f'分片 {name}/{shard} 文件缺失或大小不符：{rel}', 1)
            h = hashlib.sha256()
            with p.open('rb') as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b''):
                    h.update(chunk)
            r = p.relative_to(self.root).as_posix()
            rels.add(r)
            entries.append({'url': f'{REPOS[name][:-4]}/blob/master/{rel}', 'path': r, 'size_bytes': size,
                            'sha256': h.hexdigest(), 'content_type': 'application/octet-stream', 'fetched_at': now()})
        self.m['files'] = [e for e in self.m['files'] if e['path'] not in rels] + entries
        self.state['done'].setdefault(name, []).append(shard)
        self.save()
        if self.progress:
            report_downloading(self.reg, MATERIAL_ID, self.root, self.bytes(), source_url=SOURCE_URL)

    def run(self, max_shards: int | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            for name in REPOS:
                self.prepare(name)
            n = 0
            for name, shard in self.todo():
                if self.bytes() + self.state['sizes'][name][shard] > self.max_bytes:
                    raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
                if max_shards is not None and n >= max_shards:
                    out['stopped'] = f'达到 --max-shards {max_shards}'
                    break
                n += 1
                self.fetch_shard(name, shard)
                log.info('完成 %s/%s，累计 %d 字节', name, shard, self.bytes())
            else:
                out['finished'] = True
        except Stop as exc:
            out['stopped'], out['exit'] = str(exc), exc.code
            log.error('停止：%s', exc)
        except SiteBlocked as exc:
            out['stopped'], out['exit'] = str(exc), 2
        finally:
            self.save()
            out['pending_shards'] = len(self.todo())
            out['bytes'] = self.bytes()
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        left = self.todo()
        left_bytes = sum(self.state['sizes'][n][s] for n, s in left)
        note = (f'已取 GitHub 仓库快照（含 data/vec）及 Gitee whucad-mesh/whucad-brep 共 '
                f'{sum(len(v) for v in self.state["done"].values())} 个分片目录；'
                f'Multiview 在 wdisk 网盘（{MULTIVIEW}，需提取码）不取。')
        if left:
            why = '（单素材 20GB 上限已达）' if out.get('exit') == 4 else ''
            note += f'Mesh/Brep 余 {len(left)} 个分片约 {left_bytes} 字节{why}，重跑 whucad 续采。'
        rec: dict[str, Any] = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
            'status': 'partial', 'path': self.root.as_posix(), 'size_bytes': self.bytes(),
            'manifest_path': self.mpath.as_posix(),
            'manifest_sha256': hashlib.sha256(self.mpath.read_bytes()).hexdigest(),
            'source_url': SOURCE_URL, 'finished_at': now(),
            'scope': {'items': len(self.m['files']), 'note': note}}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.whucad',
                                     description='WHUCAD Mesh/Brep 续采（可续跑，熔断即停）')
    parser.add_argument('--max-shards', type=int, help='本轮最多取的分片数（试跑用；试跑不登记）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--no-progress', action='store_true', help='不上报 downloading 进度')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    from ..codehub import CodeHubSkillDep
    crawler = WhucadCrawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes, progress=not args.no_progress)
    out = crawler.run(args.max_shards)
    if out.get('exit') in (1, 2, 3):
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out['exit']
    if args.max_shards is None:
        out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get('finished') or 'max-shards' in str(out.get('stopped')) else out.get('exit', 1)


if __name__ == '__main__':
    raise SystemExit(main())
