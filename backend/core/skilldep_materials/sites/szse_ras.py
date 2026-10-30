"""深交所再融资/重大资产重组审核项目（listing.szse.cn，sd-d08d8b0841ae）续采爬虫。

首轮（old-materials-cc/scripts/dl_szse.py）取全了两类项目列表，按更新日期倒序下载了前 8 个项目的详情与全部附件。
本模块沿用首轮的状态文件（``projects[prjid]``：``detail`` / ``files{dfpth: {outcome,...}}`` / ``done``）与目录
（``originals/projects/<prjid>/``），只续未完成的项目，仍按更新日期倒序：先取 ``details?id=`` 的详情 JSON，再从
``reportdocs.static.szse.cn`` 取披露/问询回复等全部附件，已下载的文件跳过。

全站串行，每次请求间隔 10–16 秒（同首轮，不调快）。403/412/429/限流文案立即 ``site_guard.trip`` 熔断并停
（退出码 2）；验证码页停且不熔断（退出码 3）；单素材 20GB（``--max-bytes``）达到即停（退出码 4）。附件 404 记
``missing_at_source``；其他失败记 ``failed`` 并在下次重试。结束（非试跑）登记 ``downloaded`` 或 ``partial`` +
``scope.note``（含余量）并读回。

``uv run python -m backend.core.skilldep_materials.sites.szse_ras [--max-requests N]``，重跑同一命令即续；
``--max-requests`` 是试跑，不登记。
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
from ..page_set import CAPTCHA_TEXTS
from ..progress import report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-d08d8b0841ae'
PKG = Path('F:/data/m2610skilldep/金融/投资银行/深交所再融资与重大资产重组审核项目_sd-d08d8b0841ae')
STATE = Path('D:/skilldep-work/dl-2/F3/state/szse-sd-d08d8b0841ae.json')
SOURCE_URL = 'https://listing.szse.cn/api/ras/projectrends/query?bizType=2&pageIndex=0&pageSize=20'
API = 'https://listing.szse.cn/api/ras/projectrends'
DOCS = 'https://reportdocs.static.szse.cn'
GAP = (10.0, 16.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36'
ATT_KEYS = ('disclosureMaterials', 'enquiryResponseAttachment', 'meetingConclusionAttachment',
            'terminationNoticeAttachment', 'registrationResultAttachment', 'cashReorganizationResultAttachment',
            'ntbListedResultAttachment', 'others')

log = logging.getLogger('szse_ras')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def dir_stats(root: Path) -> tuple[int, int]:
    files = [p for p in root.rglob('*') if p.is_file() and not p.name.endswith('.part')]
    return len(files), sum(p.stat().st_size for p in files)


def attachments(detail: dict[str, Any]) -> dict[str, dict[str, Any]]:
    atts = []
    for k in ATT_KEYS:
        for a in detail.get(k) or []:
            if a.get('dfpth'):
                atts.append({'cat': k, 'name': a.get('dfnm'), 'path': a['dfpth'], 'date': a.get('ddt')})
            for sub in a.get('subInfoDisclosureList') or []:
                if sub.get('dfpth'):
                    atts.append({'cat': k, 'name': sub.get('dfnm'), 'path': sub['dfpth'], 'date': sub.get('ddt')})
    return {a['path']: a for a in atts}


class SzseRas:
    def __init__(self, registry, *, pkg: Path = PKG, state: Path = STATE, max_bytes: int = MAX_BYTES,
                 max_requests: int | None = None, progress: bool = True):
        self.reg, self.pkg, self.root, self.state_path = registry, Path(pkg), Path(pkg) / 'originals', Path(state)
        self.max_bytes, self.max_requests, self.progress = max_bytes, max_requests, progress
        self.st: dict[str, Any] = json.loads(self.state_path.read_text('utf-8'))
        self.projects: dict[str, Any] = self.st.setdefault('projects', {})
        self.sessions = []
        for trust in (True, False):  # 首轮优先系统代理，连接错误时直连互换
            s = requests.Session()
            s.trust_env = trust
            s.headers['User-Agent'] = UA
            self.sessions.append(s)
        self.last, self.n, self.stored = 0.0, 0, 0
        self.used = self.bytes()
        assert_open(registry, SOURCE_URL)

    # ---- bookkeeping -------------------------------------------------------
    def bytes(self) -> int:
        return dir_stats(self.root)[1] if self.root.exists() else 0

    def save(self) -> None:
        self.st['updated'] = now()
        tmp = self.state_path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.st, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, self.state_path)

    def write(self, path: Path, data: bytes) -> dict[str, Any]:
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + '.part')
        part.write_bytes(data)
        os.replace(part, path)
        return {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}

    def report(self, force: bool = False) -> None:
        if self.progress and (force or self.stored % 10 == 0):
            report_downloading(self.reg, MATERIAL_ID, self.root, self.used, source_url=SOURCE_URL)

    # ---- network -----------------------------------------------------------
    def get(self, url: str, referer: str) -> requests.Response:
        if self.max_requests is not None and self.n >= self.max_requests:
            raise Stop(f'达到 --max-requests {self.max_requests}', 0)
        if self.n % 40 == 0:
            try:
                assert_open(self.reg, url)
            except SiteBlocked as exc:
                raise Stop(str(exc)) from exc
        exc_last: Exception | None = None
        for attempt in range(6):
            if (d := self.last + random.uniform(*GAP) - time.time()) > 0:
                time.sleep(d)
            self.n += 1
            try:
                r = self.sessions[attempt % 2].get(url, headers={'Referer': referer}, timeout=(30, 120))
            except requests.RequestException as exc:
                exc_last = exc
                self.last = time.time()
                time.sleep(min(120, 15 * (attempt + 1)))
                continue
            self.last = time.time()
            if reason := throttle_reason(r.status_code, r.content, expect_body=False):
                raise Stop(f'限流熔断 {reason}: {url} {trip(self.reg, url, reason)}')
            if 'html' in r.headers.get('Content-Type', '') and len(r.content) < 20000:
                low = r.content.decode('utf-8', 'ignore').lower()
                if any(t.lower() in low for t in CAPTCHA_TEXTS):
                    raise Stop(f'验证码页，停止且不绕过：{url}', 3)
            if r.status_code >= 500:
                time.sleep(60)
                continue
            return r
        raise Stop(f'网络/5xx 连续失败 {url}: {exc_last}', 5)

    # ---- crawl -------------------------------------------------------------
    def order(self) -> list[str]:
        return sorted(self.projects, key=lambda k: (self.projects[k]['row'].get('updtdt') or '', k), reverse=True)

    def pending(self) -> list[str]:
        return [k for k in self.order() if not self.projects[k].get('done')]

    def lists_done(self) -> bool:
        return bool(self.st.get('list_done_2') and self.st.get('list_done_3'))

    def do_project(self, pid: str) -> None:
        p = self.projects[pid]
        if 'detail' not in p:
            r = self.get(f'{API}/details?id={pid}', f'https://listing.szse.cn/projectdynamic/{p["biz"]}/detail.html?id={pid}')
            if r.status_code != 200:
                log.warning('详情 %s HTTP %s', pid, r.status_code)
                return
            self.write(self.root / 'projects' / pid / 'detail.json', r.content)
            p['files'] = attachments(r.json()['data'])
            p['detail'] = True
            self.save()
        for path, a in p['files'].items():
            if a.get('outcome') in ('downloaded', 'missing_at_source'):
                continue
            if self.used >= self.max_bytes:
                raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
            r = self.get(DOCS + path, 'https://listing.szse.cn/')
            if r.status_code == 200 and len(r.content) > 1024:
                fn = f'projects/{pid}/' + path.rsplit('/', 1)[-1]
                a.update(outcome='downloaded', file=fn, **self.write(self.root / fn, r.content), at=now())
                self.used += len(r.content)
                self.stored += 1
                self.report()
            elif r.status_code == 404:
                a.update(outcome='missing_at_source', status=404, size=0, at=now())
            else:
                a.update(outcome='failed', status=r.status_code, size=len(r.content), at=now())
            self.save()
        p['done'] = all(a.get('outcome') in ('downloaded', 'missing_at_source') for a in p['files'].values())
        self.save()

    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {'pending_at_start': len(self.pending())}
        try:
            if not self.lists_done():
                raise Stop('项目列表未取全（首轮状态缺 list_done），先补列表', 6)
            for i, pid in enumerate(self.pending()):
                if self.used >= self.max_bytes:
                    raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
                self.do_project(pid)
                p = self.projects[pid]
                log.info('项目 %s %s %s 文件 %d 已用 %d MB', pid, p['row'].get('cmpsnm'), p['row'].get('updtdt'),
                         len(p.get('files') or {}), self.used >> 20)
            out['finished'] = not self.pending()
        except Stop as exc:
            out['stopped'], out['exit'] = str(exc), exc.code
            log.error('停止：%s', exc)
        finally:
            self.save()
            out['pending'], out['requests'] = len(self.pending()), self.n
        return out

    # ---- register ----------------------------------------------------------
    def manifest(self) -> Path:
        files: dict[str, Any] = {}
        known = {a['file']: a for p in self.projects.values() for a in (p.get('files') or {}).values() if a.get('file')}
        for x in sorted(self.root.rglob('*')):
            if x.is_file() and not x.name.endswith('.part'):
                rel = x.relative_to(self.root).as_posix()
                a = known.get(rel)
                if a and a.get('sha256') and a.get('size') == x.stat().st_size:
                    files['originals/' + rel] = {'size': a['size'], 'sha256': a['sha256']}
                else:
                    files['originals/' + rel] = {'size': x.stat().st_size, 'sha256': hashlib.sha256(x.read_bytes()).hexdigest()}
        mp = self.pkg / 'evidence' / 'download-manifest.json'
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text(json.dumps({'material_id': MATERIAL_ID, 'at': now(), 'root': self.root.as_posix(), 'files': files},
                                 ensure_ascii=False, indent=1), encoding='utf-8')
        return mp

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        left, total = self.pending(), len(self.projects)
        done = total - len(left)
        mp = self.manifest()
        rec: dict[str, Any] = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
            'status': 'partial' if left else 'downloaded', 'path': self.root.as_posix(), 'size_bytes': self.bytes(),
            'manifest_path': mp.as_posix(), 'manifest_sha256': hashlib.sha256(mp.read_bytes()).hexdigest(),
            'source_url': SOURCE_URL, 'finished_at': now()}
        if left:
            why = '（单素材 20GB 上限已达）' if out.get('exit') == 4 else ''
            oldest = self.projects[left[-1]]['row'].get('updtdt')
            rec['scope'] = {'items': done, 'note': (
                f'再融资 {self.st.get("total_2")} + 重大资产重组 {self.st.get("total_3")} 个项目列表完整；'
                f'共 {total} 个项目，已取详情与全部附件 {done} 个，余 {len(left)} 个（更新日期 '
                f'{self.projects[left[0]]["row"].get("updtdt")}~{oldest}，按更新日期倒序续采）{why}，重跑 szse_ras 续采。')}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.szse_ras',
                                     description='深交所再融资/重组审核项目续采（可续跑，熔断即停）')
    parser.add_argument('--max-requests', type=int, help='本轮最多 HTTP 请求数（试跑用；试跑不登记）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    parser.add_argument('--pkg', type=Path, default=PKG)
    parser.add_argument('--state', type=Path, default=STATE)
    parser.add_argument('--no-progress', action='store_true', help='不上报 downloading 进度')
    parser.add_argument('--log', type=Path)
    args = parser.parse_args(argv)
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if args.log:
        args.log.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(args.log, encoding='utf-8'))
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s', handlers=handlers)
    from ..codehub import CodeHubSkillDep
    crawler = SzseRas(CodeHubSkillDep(), pkg=args.pkg, state=args.state, max_bytes=args.max_bytes,
                      max_requests=args.max_requests, progress=not args.no_progress)
    out = crawler.run()
    if out.get('exit') in (2, 3, 5, 6):
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out['exit']
    if args.max_requests is None:
        out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get('finished') or out.get('exit') == 0 else out.get('exit', 1)


if __name__ == '__main__':
    raise SystemExit(main())
