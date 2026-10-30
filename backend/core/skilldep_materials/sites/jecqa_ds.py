"""JEC-QA 法考题库（sd-98f0ea2f846a）续采适配器（独立重写版 jecqa_ds）。

首轮 listing_crawl 只存了 GitHub 仓库入口页等 11 个页面，题库数据本体未取。本模块只续
公开可达、且首轮未取的部分：

* ``https://codeload.github.com/thunlp/jec-qa/zip/refs/heads/master``：仓库源码快照 zip
  （README、baseline 代码、codalab 评测程序、格式说明；不含题目数据）；
* ``https://jecqa.thunlp.org/readme``、``/leaderboard``、``/submit`` 三页。

题库数据本体（26,365 题）只通过 ``/readme`` 的实名登记表单发放：必须填写姓名、学校邮箱
和用途，并承诺遵守 CC BY-NC-ND。该表单属访问门槛，本适配器不代填、不伪造身份、不绕过，
因此这部分保持未取，最终登记 ``partial`` 并在 ``scope.note`` 说明原因与字节余量。

请求间隔沿用首轮 10–20 秒（不调快）。403/412/429/限流文案 → ``site_guard.trip`` 熔断
并停（退出码 2）；401/407 或验证码页 → 停且不熔断（退出码 3）；单素材 20GB 达到即停并
在 ``scope.note`` 写明余量（退出码 4）。``manifest.json`` 中哈希核验通过的文件跳过，重跑
即续，不覆盖已有文件。

``C:/home/chenkunze/slns/codeyun/.venv/Scripts/python.exe -m backend.core.skilldep_materials.sites.jecqa_ds``

验收试跑：同时设置 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与
``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时，只发不超过该数量的请求，产出写入该目录，
不写正式目录、不登记 CodeHub。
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

MATERIAL_ID = 'sd-98f0ea2f846a'
ROOT = Path('F:/CodeYun/materials/m2610skilldependency/sd-98f0ea2f846a')
SOURCE_URL = 'https://github.com/thunlp/jec-qa'
GAP = (10.0, 20.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
CHUNK = 1 << 18
RETRY_WAITS = (60, 120)
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')
LOGIN_STATUSES = (401, 407)

TARGETS: list[tuple[str, str, bytes]] = [
    ('https://jecqa.thunlp.org/leaderboard', 'jecqa-leaderboard.html', b'Leaderboard'),
    ('https://jecqa.thunlp.org/readme', 'jecqa-readme.html', b'JEC-QA'),
    ('https://jecqa.thunlp.org/submit', 'jecqa-submit.html', b'leaderboard'),
    ('https://codeload.github.com/thunlp/jec-qa/zip/refs/heads/master', 'jec-qa-master.zip', b'PK'),
]

NOTE = ('首轮仅取 GitHub 仓库入口页等样本。本轮续取仓库源码快照 zip（README/baseline/codalab，'
        '不含题目）与 jecqa.thunlp.org 的 readme/leaderboard/submit 页；/projects 返回 HTTP 400，'
        'GitHub 已下线该页，不可取。题库数据本体（26,365 题）只经 /readme 实名登记表单发放：'
        '须填写姓名、学校邮箱、用途并承诺遵守 CC BY-NC-ND；本爬虫不代填、不伪造身份、不绕过，'
        '因此数据集本体保持未取。')

log = logging.getLogger('jecqa_ds')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def human(n: int) -> str:
    for unit, size in (('GB', GB), ('MB', 1024 ** 2), ('KB', 1024)):
        if n >= size:
            return f'{n / size:.2f}{unit}'
    return f'{n}B'


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


class JecqaDsCrawler:
    def __init__(self, registry, root: Path, *, max_bytes: int = MAX_BYTES, trial: int | None = None):
        self.reg = registry
        self.root = Path(root)
        self.max_bytes = max_bytes
        self.trial = trial
        self.mpath = self.root / 'manifest.json'
        self.manifest: dict[str, Any] = (
            json.loads(self.mpath.read_text('utf-8')) if self.mpath.is_file()
            else {'material_id': MATERIAL_ID, 'files': {}})
        if not isinstance(self.manifest.get('files'), dict):
            self.manifest['files'] = {}
        self.requests = 0
        self.last = 0.0
        self.session = requests.Session()
        self.session.headers['User-Agent'] = USER_AGENT
        if self.reg:
            for url, _, _ in TARGETS:
                assert_open(self.reg, url)

    # -- local state -------------------------------------------------------
    def bytes(self) -> int:
        return sum(int(e.get('size_bytes') or 0) for e in self.manifest['files'].values())

    def save(self) -> None:
        self.manifest.update(file_count=len(self.manifest['files']), payload_bytes=self.bytes(),
                             updated_at=now())
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.mpath.with_name('manifest.json.tmp')
        tmp.write_text(json.dumps(self.manifest, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, self.mpath)

    def have(self, url: str) -> bool:
        entry = self.manifest['files'].get(url)
        if not entry:
            return False
        path = self.root / str(entry.get('path') or '')
        return bool(path.is_file() and path.stat().st_size == entry.get('size_bytes')
                    and sha256_of(path) == entry.get('sha256'))

    def todo(self) -> list[tuple[str, str, bytes]]:
        return [t for t in TARGETS if not self.have(t[0])]

    # -- network -----------------------------------------------------------
    def _pace(self) -> None:
        wait = self.last + random.uniform(*GAP) - time.time()
        if wait > 0:
            time.sleep(wait)

    def _request(self, url: str) -> requests.Response:
        self._pace()
        self.requests += 1
        try:
            resp = self.session.get(url, stream=True, timeout=60, allow_redirects=True)
        except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError):
            self.last = time.time()
            raise
        self.last = time.time()
        return resp

    def fetch(self, url: str, name: str, marker: bytes) -> None:
        dest = self.root / 'files' / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + '.part')
        for wait in (*RETRY_WAITS, None):
            if self.trial is not None and self.requests >= self.trial:
                raise Stop(f'达到试跑请求上限 {self.trial}', 0)
            try:
                resp = self._request(url)
            except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
                status, head, ctype, final = 0, str(exc).encode('utf-8', 'ignore'), '', url
            else:
                status, ctype, final = resp.status_code, resp.headers.get('content-type', ''), resp.url
                head = b''
                if status == 200:
                    with part.open('wb') as fh:
                        for chunk in resp.iter_content(CHUNK):
                            if not head:
                                head = chunk[:65536]
                            fh.write(chunk)
                            if self.bytes() + part.stat().st_size > self.max_bytes:
                                resp.close()
                                part.unlink(missing_ok=True)
                                raise Stop(f'达到单素材上限 {self.max_bytes} 字节（{human(self.max_bytes)}）', 4)
                else:
                    head = resp.content[:65536]
                resp.close()

            if reason := throttle_reason(status, head, expect_body=status == 200):
                part.unlink(missing_ok=True)
                tripped = trip(self.reg, url, reason) if self.reg else {'tripped': False, 'trial': True}
                raise Stop(f'限流熔断 {reason}: {tripped}')

            if status == 200:
                low = '' if head.startswith(b'PK') else head.decode('utf-8', 'ignore').lower()
                if any(t in low for t in CAPTCHA_TEXTS):
                    part.unlink(missing_ok=True)
                    raise Stop(f'{url} 出现验证码，停止且不绕过', 3)
                if marker not in head:
                    part.unlink(missing_ok=True)
                    raise Stop(f'{url} 内容不是预期数据（缺少标记 {marker!r}），疑似错误页', 1)
                if dest.exists():
                    log.info('已存在，按续采跳过 %s', dest)
                os.replace(part, dest)
                self.manifest['files'][url] = {
                    'path': dest.relative_to(self.root).as_posix(), 'source_url': url, 'final_url': final,
                    'size_bytes': dest.stat().st_size, 'sha256': sha256_of(dest),
                    'content_type': ctype, 'fetched_at': now()}
                self.save()
                return

            part.unlink(missing_ok=True)
            if status in LOGIN_STATUSES:
                raise Stop(f'{url} 需要登录（HTTP {status}），停止且不绕过', 3)
            if wait is None or (status and status not in (500, 502, 503, 504)):
                raise Stop(f'{url} 失败（HTTP {status}）', 1)
            time.sleep(wait)

    # -- run / register ----------------------------------------------------
    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            for url, name, marker in self.todo():
                if self.trial is not None and self.requests >= self.trial:
                    out['stopped'] = f'达到试跑请求上限 {self.trial}'
                    break
                self.fetch(url, name, marker)
                log.info('完成 %s，累计 %s', url, human(self.bytes()))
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

    def note(self, out: dict[str, Any]) -> str:
        text = NOTE
        text += f' 已取 {self.bytes()} 字节；单素材上限 {human(self.max_bytes)}，余量 {human(max(0, self.max_bytes - self.bytes()))}。'
        if out.get('pending'):
            text += f' 本轮未取 {len(out["pending"])} 项：' + '；'.join(out['pending'])
        return text[:2000]

    def record(self, out: dict[str, Any]) -> dict[str, Any]:
        return {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name,
            'availability': 'windows_local', 'status': 'partial',
            'path': self.root.as_posix(), 'size_bytes': self.bytes(),
            'manifest_path': self.mpath.as_posix(),
            'manifest_sha256': hashlib.sha256(self.mpath.read_bytes()).hexdigest(),
            'source_url': SOURCE_URL, 'finished_at': now(),
            'scope': {'items': len(self.manifest['files']), 'note': self.note(out)},
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.jecqa_ds',
                                     description='JEC-QA 续采（可续跑，熔断即停）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

    trial_n, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if trial_n and trial_dir:
        crawler = JecqaDsCrawler(None, Path(trial_dir), max_bytes=args.max_bytes, trial=int(trial_n))
        out = crawler.run()
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return int(out.get('exit', 0))

    from ..codehub import CodeHubSkillDep
    crawler = JecqaDsCrawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes)
    out = crawler.run()
    if out.get('exit') in (1, 2, 3):
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return int(out['exit'])
    out['register'] = {k: v for k, v in register_and_verify(crawler.reg, MATERIAL_ID, crawler.record(out)).items()
                       if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return int(out.get('exit', 0))


if __name__ == '__main__':
    raise SystemExit(main())
