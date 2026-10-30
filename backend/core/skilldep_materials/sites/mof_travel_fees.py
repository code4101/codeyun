"""财政部差旅/会议/培训费管理办法与住宿费标准（sd-1b084f47c829）续采：补首轮缺的差旅费管理办法正文。

首轮已取会议费、培训费办法、住宿费标准通知页与 xls、差旅费问答页（均在 ``ROOT`` 下，本模块不重取）。
仍缺《中央和国家机关差旅费管理办法》（财行〔2013〕531号）正文，取财政部官网原文页一页。
QA/搜索页按首轮范围排除；不声明现行有效性。

请求间隔 10–20 秒（首轮 listing_crawl 的间隔，不调快）。403/412/429/限流文案 → ``site_guard.trip`` 熔断并停
（退出码 2）；登录/验证码页 → 停且不熔断（退出码 3）；单素材 20GB（含首轮已取）达到即停（退出码 4）。
已在续采 manifest 且哈希核验通过的文件跳过，重跑即续。

``uv run python -m backend.core.skilldep_materials.sites.mof_travel_fees``

验收试跑：环境变量 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与 ``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 同时给出时，
只发不超过该数量的请求，产出写进该目录，不写正式目录、不登记 CodeHub。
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
from typing import Any

import requests

from ..acquire import register_and_verify
from ..download import USER_AGENT
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-1b084f47c829'
ROOT = Path('F:/CodeYun/materials/m2610skilldependency/staging/public-next-acquisition-20261022/sd-1b084f47c829')
SOURCE_URL = 'https://www.mof.gov.cn/gp/xxgkml/xzzfs/201604/t20160414_2511941.htm'
MANIFEST = 'resume-manifest.json'
GAP = (10.0, 20.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
CHUNK = 1 << 18
RETRY_WAITS = (60, 120)
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')

# (url, 相对 resume/ 的文件名, 内容校验：包含的标记)
TARGETS: list[tuple[str, str, bytes]] = [
    ('https://www.mof.gov.cn/gkml/caizhengwengao/wg2014/wg201402/201407/t20140728_1118944.htm',
     '中央和国家机关差旅费管理办法（财行〔2013〕531号）.html', '第一条'.encode()),
]
NOTE = ('首轮已取会议费、培训费办法、住宿费标准通知页与 xls、差旅费问答页；续采补取《中央和国家机关差旅费管理办法》'
        '（财行〔2013〕531号）财政部官网原文页。QA/搜索页排除，尚未结构化清洗，不主张当前有效性。')

log = logging.getLogger('mof_travel_fees')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


class MofTravelCrawler:
    def __init__(self, registry, root: Path, *, max_bytes: int = MAX_BYTES, trial: int | None = None):
        self.reg, self.root, self.max_bytes, self.trial = registry, Path(root), max_bytes, trial
        self.mpath = self.root / MANIFEST
        self.m: dict[str, Any] = (json.loads(self.mpath.read_text('utf-8')) if self.mpath.is_file()
                                  else {'material_id': MATERIAL_ID, 'files': {}})
        self.base_bytes = self._base_bytes()
        self.requests = 0
        self.last = 0.0
        self.session = requests.Session()
        self.session.headers['User-Agent'] = USER_AGENT
        if self.reg:
            for url, _, _ in TARGETS:
                assert_open(self.reg, url)

    def _base_bytes(self) -> int:
        # 首轮已取字节（试跑目录不含首轮，不计）
        state = ROOT / 'state.json'
        if self.root != ROOT or not state.is_file():
            return 0
        parts = json.loads(state.read_text('utf-8')).get('parts', {})
        return sum(p.get('bytes') or 0 for p in parts.values())

    def bytes(self) -> int:
        return self.base_bytes + sum(e['size_bytes'] for e in self.m['files'].values())

    def save(self) -> None:
        self.m.update(file_count=len(self.m['files']), payload_bytes=self.bytes() - self.base_bytes, updated_at=now())
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.mpath.with_name(MANIFEST + '.tmp')
        tmp.write_text(json.dumps(self.m, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, self.mpath)

    def have(self, url: str) -> bool:
        e = self.m['files'].get(url)
        p = self.root / e['path'] if e else None
        return bool(p and p.is_file() and p.stat().st_size == e['size_bytes'] and sha256_of(p) == e['sha256'])

    def fetch(self, url: str, name: str, marker: bytes) -> None:
        dest = self.root / 'resume' / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + '.part')
        for wait in (*RETRY_WAITS, None):
            if (d := self.last + random.uniform(*GAP) - time.time()) > 0:
                time.sleep(d)
            self.requests += 1
            try:
                r = self.session.get(url, stream=True, timeout=60, allow_redirects=True)
                self.last = time.time()
                head = b''
                if r.status_code == 200:
                    with part.open('wb') as fh:
                        for chunk in r.iter_content(CHUNK):
                            if not head:
                                head = chunk[:65536]
                            fh.write(chunk)
                            if self.bytes() + part.stat().st_size > self.max_bytes:
                                raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
                else:
                    head = r.content[:65536]
                status = r.status_code
                ctype = r.headers.get('content-type', '')
                final = r.url
            except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
                self.last = time.time()
                status, head, ctype, final = 0, str(exc).encode('utf-8', 'ignore'), '', url
            if reason := throttle_reason(status, head, expect_body=status == 200):
                part.unlink(missing_ok=True)
                tripped = trip(self.reg, url, reason) if self.reg else {'tripped': False, 'trial': True}
                raise Stop(f'限流熔断 {reason}: {tripped}')
            if status == 200:
                low = head.decode('utf-8', 'ignore').lower() if not head.startswith(b'PK') else ''
                if any(t in low for t in CAPTCHA_TEXTS):
                    part.unlink(missing_ok=True)
                    raise Stop(f'{url} 出现验证码，停止且不绕过', 3)
                if marker not in head:
                    part.unlink(missing_ok=True)
                    raise Stop(f'{url} 内容不是预期数据（缺少标记 {marker!r}），疑似错误页', 1)
                os.replace(part, dest)
                self.m['files'][url] = {
                    'path': dest.relative_to(self.root).as_posix(), 'source_url': url, 'final_url': final,
                    'size_bytes': dest.stat().st_size, 'sha256': sha256_of(dest), 'content_type': ctype,
                    'fetched_at': now()}
                self.save()
                return
            part.unlink(missing_ok=True)
            if status in (401, 407):
                raise Stop(f'{url} 需要登录（HTTP {status}），停止且不绕过', 3)
            if wait is None or (status and status not in (500, 502, 503, 504)):
                raise Stop(f'{url} 失败（HTTP {status}）', 1)
            time.sleep(wait)

    def todo(self) -> list[tuple[str, str, bytes]]:
        return [t for t in TARGETS if not self.have(t[0])]

    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            for url, name, marker in self.todo():
                if self.trial is not None and self.requests >= self.trial:
                    out['stopped'] = f'达到试跑请求上限 {self.trial}'
                    break
                self.fetch(url, name, marker)
                log.info('完成 %s，累计 %d 字节', url, self.bytes())
            else:
                out['finished'] = True
        except Stop as exc:
            out['stopped'], out['exit'] = str(exc), exc.code
            log.error('停止：%s', exc)
        except SiteBlocked as exc:
            out['stopped'], out['exit'] = str(exc), 2
        finally:
            out['pending'] = [t[0] for t in self.todo()]
            out['bytes'] = self.bytes()
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        note = NOTE
        if out['pending']:
            note += f' 另有 {len(out["pending"])} 项未取：' + '；'.join(out['pending'])
        rec = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
            'status': 'partial' if out['pending'] else 'downloaded', 'path': self.root.as_posix(), 'size_bytes': self.bytes(),
            'manifest_path': self.mpath.as_posix(),
            'manifest_sha256': hashlib.sha256(self.mpath.read_bytes()).hexdigest(),
            'source_url': SOURCE_URL, 'finished_at': now(),
            'scope': {'items': len(self.m['files']) + 4, 'note': note[:2000]}}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.mof_travel_fees',
                                     description='财政部差旅费办法续采（可续跑，熔断即停）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    trial_n, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if trial_n and trial_dir:
        crawler = MofTravelCrawler(None, Path(trial_dir), max_bytes=args.max_bytes, trial=int(trial_n))
        out = crawler.run()
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out.get('exit', 0)
    from ..codehub import CodeHubSkillDep
    crawler = MofTravelCrawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes)
    out = crawler.run()
    if out.get('exit') in (1, 2, 3):
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out['exit']
    out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return out.get('exit', 0)


if __name__ == '__main__':
    raise SystemExit(main())
