"""MicroLens 短视频推荐数据集（西湖大学，sd-a6aff160e1a3）续采：recsys.westlake.edu.cn 公开直链。

首轮（dl1 ``dl_filelist``，间隔 15 秒）按 2GB 首批限额只取了 50k/100k 的交互对、标题、点赞播放数、评论、说明和封面图
（1425674583 字节，12 个文件）。门户页没有目录索引（目录 URL 返回 403，不是限流），文件名来自首页的链接与脚本：

* 视频分卷 ``MicroLens-50k_videos.zip/.z01-.z216``（约 465GB）、``MicroLens-100k_videos.zip/.z01-.z222``（约 477GB）
* 抽帧分卷 ``*_frames_interval_1_number_5.zip/.z01-.z08``（50k 约 18.7GB、100k 约 21.2GB）
* ``extracted_modality_features.zip``（100k，0.7GB）与配套小脚本

分卷压缩缺任何一卷都无法解压，所以每组是整体：按优先级（小脚本 → 100k 特征 → 50k 抽帧 → 100k 抽帧 → 视频）逐组取，
一组放不进剩余的单素材 20GB（含首轮已取）就整组跳过、不取半截分卷，``scope.note`` 写明余量。MicroLens-1M 全量、
Fairness 与 MMCTR 子集、重复的 .tsv 版交互对仍按首轮口径不取。

请求串行，任意两次请求（含 HEAD 探大小）间隔 15 秒（首轮间隔，不调快）；大文件走 ``.part`` + ``Range`` 断点续传。
403/412/429/限流文案 → ``site_guard.trip`` 熔断并停（退出码 2）；验证码/登录页 → 停且不熔断（退出码 3）；
其他失败重试 2 次后停（退出码 1）。输出写入首轮目录 ``<root>/files/``，``manifest.json`` 沿用首轮格式追加条目。

``uv run python -m backend.core.skilldep_materials.sites.microlens [--max-files N]``
（给了 ``--max-files`` 为试跑：只取前 N 个文件，不登记）。可重复运行。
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

import requests

from ..acquire import register_and_verify
from ..page_set import CAPTCHA_TEXTS
from ..progress import report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-a6aff160e1a3'
ROOT = Path('F:/data/m2610skilldep/设计/电商设计/MicroLens 短视频推荐数据集（西湖大学）_sd-a6aff160e1a3'
            '/originals/sd-a6aff160e1a3')
SOURCE_URL = 'https://github.com/westlake-repl/MicroLens'
BASE = 'https://recsys.westlake.edu.cn'
GAP = 15.0  # 首轮 dl_filelist spec.gap
GB = 1024 ** 3
MAX_BYTES = 20 * GB
CHUNK = 1 << 20
RETRY_WAITS = (60, 120)
SPLIT_PART = 2 * GB  # 门户的分卷固定 2GiB（z01..z216 实测）
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Chrome/130.0 Safari/537.36')

log = logging.getLogger('microlens')


def _split(dataset: str, stem: str, parts: int) -> list[str]:
    return [f'{dataset}/{stem}.zip'] + [f'{dataset}/{stem}.z{i:02d}' for i in range(1, parts + 1)]


# (组名, [相对路径...])：按优先级排列；一组整体取或整体不取。
GROUPS: list[tuple[str, list[str]]] = [
    ('说明脚本', ['MicroLens-50k-Dataset/extract_audio.py', 'MicroLens-100k-Dataset/extract_audio.py',
                  'MicroLens-50k-Dataset/download_microlens_50k_frames.sh',
                  'MicroLens-100k-Dataset/download_microlens_100k_frames.sh']),
    ('100k 多模态特征', ['MicroLens-100k-Dataset/extracted_modality_features.zip']),
    ('50k 抽帧分卷', _split('MicroLens-50k-Dataset', 'MicroLens-50k_frames_interval_1_number_5', 8)),
    ('100k 抽帧分卷', _split('MicroLens-100k-Dataset', 'MicroLens-100k_frames_interval_1_number_5', 8)),
    ('50k 视频分卷', _split('MicroLens-50k-Dataset', 'MicroLens-50k_videos', 216)),
    ('100k 视频分卷', _split('MicroLens-100k-Dataset', 'MicroLens-100k_videos', 222)),
]
# 视频组体量过大，不逐卷探大小（431 次请求）；末卷 .zip 实测 1385103340 / 321574663，其余 z 卷均 2GiB。
KNOWN_TOTALS = {'50k 视频分卷': 216 * SPLIT_PART + 1385103340, '100k 视频分卷': 222 * SPLIT_PART + 321574663}


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(CHUNK), b''):
            h.update(chunk)
    return h.hexdigest()


class MicroLensCrawler:
    def __init__(self, registry, root: Path = ROOT, *, max_bytes: int = MAX_BYTES, progress: bool = True):
        self.reg, self.root, self.max_bytes, self.progress = registry, Path(root), max_bytes, progress
        self.mpath, self.spath = self.root / 'manifest.json', self.root / 'microlens-state.json'
        self.m: dict[str, Any] = json.loads(self.mpath.read_text('utf-8'))
        self.state: dict[str, Any] = (json.loads(self.spath.read_text('utf-8')) if self.spath.is_file()
                                      else {'sizes': {}, 'missing': [], 'budget_skipped': []})
        self.http = requests.Session()
        self.http.headers['User-Agent'] = UA
        self.last = 0.0
        self.fetched = 0
        self.reported = time.time()
        assert_open(registry, BASE)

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

    def entry(self, url: str) -> dict[str, Any] | None:
        return next((e for e in self.m['files'] if e['url'] == url), None)

    def is_done(self, rel: str) -> bool:
        e = self.entry(f'{BASE}/{rel}')
        p = self.root / 'files' / rel
        return bool(e) and p.is_file() and p.stat().st_size == e['size_bytes']

    # ---- 网络 ----
    def wait_gap(self) -> None:
        if (d := self.last + GAP - time.time()) > 0:
            time.sleep(d)

    def check(self, resp: requests.Response, url: str, body: bytes | None) -> None:
        if reason := throttle_reason(resp.status_code, body, expect_body=False):
            raise Stop(f'限流熔断 {reason}: {url} {trip(self.reg, url, reason)}')
        if body and 'html' in resp.headers.get('Content-Type', '') and not url.lower().endswith(('.html', '.htm')):
            low = body[:20000].decode('utf-8', 'ignore').lower()
            if any(t.lower() in low for t in CAPTCHA_TEXTS):
                raise Stop(f'验证码/登录页，停止且不绕过：{url}', 3)

    def head_size(self, rel: str) -> int | None:
        """远端字节数；404 返回 None（记入 missing）。结果缓存进 state。"""
        url = f'{BASE}/{rel}'
        if rel in self.state['sizes']:
            return self.state['sizes'][rel]
        for wait in (*RETRY_WAITS, None):
            self.wait_gap()
            try:
                resp = self.http.head(url, timeout=60, allow_redirects=True)
            except requests.RequestException as exc:
                self.last = time.time()
                if wait is None:
                    raise Stop(f'HEAD 失败 {url}：{type(exc).__name__}: {exc}'[:300], 1) from exc
                time.sleep(wait)
                continue
            self.last = time.time()
            self.check(resp, url, None)
            if resp.status_code == 404:
                if rel not in self.state['missing']:
                    self.state['missing'].append(rel)
                return None
            if resp.status_code != 200 or not resp.headers.get('Content-Length', '').isdigit():
                if wait is None:
                    raise Stop(f'HEAD {url} 异常 HTTP {resp.status_code}', 1)
                time.sleep(wait)
                continue
            self.state['sizes'][rel] = int(resp.headers['Content-Length'])
            return self.state['sizes'][rel]
        raise AssertionError

    def download(self, rel: str, size: int) -> None:
        url = f'{BASE}/{rel}'
        dest = self.root / 'files' / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + '.part')
        ctype = 'application/octet-stream'
        for wait in (*RETRY_WAITS, None):
            have = part.stat().st_size if part.is_file() else 0
            if have > size:
                part.unlink()
                have = 0
            if have < size:
                self.wait_gap()
                try:
                    with self.http.get(url, stream=True, timeout=120, allow_redirects=True,
                                       headers={'Range': f'bytes={have}-'} if have else {}) as resp:
                        self.last = time.time()
                        self.check(resp, url, None if resp.status_code in (200, 206) else resp.content)
                        if resp.status_code not in (200, 206):
                            raise RuntimeError(f'HTTP {resp.status_code}')
                        if have and resp.status_code == 200:
                            have = 0  # 服务器忽略 Range
                        ctype = resp.headers.get('Content-Type', ctype)
                        first = True
                        with part.open('ab' if have else 'wb') as fh:
                            for chunk in resp.iter_content(CHUNK):
                                if first:
                                    first = False
                                    self.check(resp, url, chunk)
                                fh.write(chunk)
                                have += len(chunk)
                                if have > size:
                                    raise RuntimeError(f'实际大小超过声明 {size}')
                                self.maybe_report(have)
                except (requests.RequestException, RuntimeError, OSError) as exc:
                    self.last = time.time()
                    log.warning('下载中断 %s：%s', rel, exc)
                    if wait is None:
                        raise Stop(f'下载失败 {url}：{type(exc).__name__}: {exc}'[:300], 1) from exc
                    time.sleep(wait)
                    continue
            if part.stat().st_size == size:
                break
            if wait is None:
                raise Stop(f'下载不完整 {url}：{part.stat().st_size}/{size}', 1)
            time.sleep(wait)
        os.replace(part, dest)
        self.m['files'] = [e for e in self.m['files'] if e['url'] != url] + [{
            'url': url, 'final_url': url, 'path': f'files/{rel}', 'size_bytes': size, 'sha256': sha256_file(dest),
            'content_type': ctype, 'fetched_at': now()}]
        self.fetched += 1
        self.save()
        self.report()

    def maybe_report(self, partial: int) -> None:
        if time.time() - self.reported > 600:
            self.report(partial)

    def report(self, partial: int = 0) -> None:
        self.reported = time.time()
        if self.progress:
            report_downloading(self.reg, MATERIAL_ID, self.root, self.bytes() + partial, source_url=SOURCE_URL)

    # ---- 调度 ----
    def run(self, max_files: int | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {}
        self.state['budget_skipped'] = []
        try:
            for name, rels in GROUPS:
                todo = [r for r in rels if not self.is_done(r)]
                if not todo:
                    continue
                if name in KNOWN_TOTALS:
                    need = KNOWN_TOTALS[name]
                else:
                    need = sum(self.head_size(r) or 0 for r in todo)
                if self.bytes() + need > self.max_bytes:
                    self.state['budget_skipped'].append({'group': name, 'bytes': need})
                    log.info('整组跳过 %s：需 %d 字节，已有 %d，上限 %d', name, need, self.bytes(), self.max_bytes)
                    continue
                for rel in todo:
                    if max_files is not None and self.fetched >= max_files:
                        out['stopped'] = f'达到 --max-files {max_files}'
                        return out
                    size = self.head_size(rel)
                    if size is None:
                        log.warning('源站 404：%s', rel)
                        continue
                    self.download(rel, size)
                    log.info('完成 %s（%d 字节），累计 %d', rel, size, self.bytes())
            out['finished'] = True
        except Stop as exc:
            out['stopped'], out['exit'] = str(exc), exc.code
            log.error('停止：%s', exc)
        except SiteBlocked as exc:
            out['stopped'], out['exit'] = str(exc), 2
        finally:
            self.save()
            out['bytes'] = self.bytes()
            out['fetched'] = self.fetched
            out['budget_skipped'] = self.state['budget_skipped']
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        got = [g for g, rels in GROUPS if all(self.is_done(r) for r in rels if r not in self.state['missing'])]
        note = ('首轮已取 50k/100k 的交互对、标题、点赞播放数、评论、说明和封面图压缩包；续采已取：'
                + ('、'.join(got) if got else '无整组') + '。')
        skipped = {s['group']: s['bytes'] for s in self.state.get('budget_skipped', [])}
        if skipped:
            note += ('单素材 20GB 上限放不下、整组未取（分卷缺卷无法解压，故不取半截）：'
                     + '、'.join(f'{g}约 {b / 1e9:.0f}GB' for g, b in skipped.items())
                     + f'；现已取 {self.bytes() / 1e9:.1f}GB，余量约 {max(self.max_bytes - self.bytes(), 0) / 1e9:.1f}GB。')
        if self.state['missing']:
            note += f'源站 404：{"、".join(self.state["missing"])}。'
        note += '仍不取：MicroLens-1M 全量、Fairness 与 MMCTR 子集、重复的 .tsv 版交互对。'
        if out.get('exit'):
            note += f'本轮中断：{out["stopped"]}'[:300]
        rec: dict[str, Any] = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
            'status': 'partial', 'path': self.root.as_posix(), 'size_bytes': self.bytes(),
            'manifest_path': self.mpath.as_posix(),
            'manifest_sha256': hashlib.sha256(self.mpath.read_bytes()).hexdigest(),
            'source_url': SOURCE_URL, 'finished_at': now(),
            'scope': {'items': len(self.m['files']), 'note': note[:1900]}}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.microlens',
                                     description='MicroLens 续采：抽帧分卷/多模态特征（可续跑，熔断即停）')
    parser.add_argument('--max-files', type=int, help='本轮最多取的文件数（试跑用；试跑不登记）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--no-progress', action='store_true', help='不上报 downloading 进度')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    from ..codehub import CodeHubSkillDep
    try:
        crawler = MicroLensCrawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes,
                                   progress=not args.no_progress and args.max_files is None)
    except SiteBlocked as exc:
        print(str(exc))
        return 2
    out = crawler.run(args.max_files)
    if out.get('exit') in (2, 3):
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out['exit']
    if args.max_files is None:
        out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get('finished') or 'max-files' in str(out.get('stopped')) else out.get('exit', 1)


if __name__ == '__main__':
    raise SystemExit(main())
