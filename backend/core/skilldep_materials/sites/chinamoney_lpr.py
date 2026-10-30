"""全国银行间同业拆借中心 LPR 历史（sd-a31fdb88eecb）续采：取 LPR 报价数值。

首轮只取了栏目目录页、cm-basic.js、lpr-his-cn/lpr-cn 页面片段（均无数值）。首轮留存的 lpr-his-cn 片段里
字面量给出数据接口 ``POST /ags/ms/cm-u-bk-currency/LprHis?lang=CN&strStartDate=&strEndDate=``（BK_URL 见 cm-basic.js），
返回 JSON ``records``（日期、1Y、5Y）；接口只提供一年窗口（越界回 ``message``），故按自然年逐年取，
2013-10-01 起（旧 1Y LPR 自 2013-10-25；2019-08 改革后增 5Y）。另取当前页数据 ``bk-lpr.json``。
公告页、Excel 导出（DQSURL 主机首轮未留存）不在本轮范围。

节奏：串行，请求间隔 10–20 秒（首轮 listing_crawl 间隔，不调快），不走系统代理。403/412/429/限流文案 →
``site_guard.trip`` 熔断并停（退出码 2）；登录/验证码 → 停且不熔断（退出码 3）；内容不是预期 JSON → 退出码 1；
单素材 20GB（含首轮已取）达到即停（退出码 4）。已落盘且哈希核验通过的窗口跳过，重跑即续；当前年份每次重取。

``uv run python -m backend.core.skilldep_materials.sites.chinamoney_lpr``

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
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import requests

from ..acquire import register_and_verify
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-a31fdb88eecb'
ROOT = Path('F:/CodeYun/materials/m2610skilldependency/staging/public-three-new-small-fin-med/sd-a31fdb88eecb')
SOURCE_URL = 'https://www.chinamoney.com.cn/chinese/bklpr/'
HOST = 'https://www.chinamoney.com.cn'
HIS_URL = HOST + '/ags/ms/cm-u-bk-currency/LprHis?lang=CN&strStartDate={s}&strEndDate={e}'
CUR_URL = HOST + '/r/cms/www/chinamoney/data/currency/bk-lpr.json'
FIRST_YEAR = 2013
MANIFEST = 'resume-manifest.json'
GAP = (10.0, 20.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
RETRY_WAITS = (60, 120)
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')
NOTE = ('首轮仅目录页/脚本/页面片段；续采按自然年逐年取 LPR 历史接口 LprHis（接口只提供一年窗口）的 JSON 报价记录'
        '（2013 年起 1Y，2019-08 起增 5Y），另取当前页 bk-lpr.json。LPR 公告页与 Excel 导出未取，未结构化清洗。')

log = logging.getLogger('chinamoney_lpr')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def targets(today: date) -> list[tuple[str, str, str, bool]]:
    """(key, url, 相对 resume/ 的文件名, 是否每次重取)。"""
    out = []
    for y in range(FIRST_YEAR, today.year + 1):
        s = '2013-10-01' if y == FIRST_YEAR else f'{y}-01-01'
        e = today.isoformat() if y == today.year else f'{y}-12-31'
        out.append((f'lprhis:{y}', HIS_URL.format(s=s, e=e), f'lpr_his_{y}.json', y == today.year))
    out.append(('bk-lpr', CUR_URL, 'bk-lpr.json', True))
    return out


def check_body(key: str, body: bytes) -> str | None:
    """返回错误说明；合格返回 None。"""
    try:
        j = json.loads(body.decode('utf-8'))
    except ValueError:
        return '不是合法 JSON'
    recs = j.get('records') if isinstance(j, dict) else None
    if not recs:
        msg = ((j.get('data') or {}).get('message') if isinstance(j, dict) else '') or ''
        return f'records 为空 {msg}'.strip()
    if key.startswith('lprhis:') and not all('1Y' in r and 'showDateCN' in r for r in recs):
        return 'records 缺少 1Y/showDateCN 字段'
    return None


class LprCrawler:
    def __init__(self, registry, root: Path, *, max_bytes: int = MAX_BYTES, trial: int | None = None):
        self.reg, self.root, self.max_bytes, self.trial = registry, Path(root), max_bytes, trial
        self.mpath = self.root / MANIFEST
        self.m: dict[str, Any] = (json.loads(self.mpath.read_text('utf-8')) if self.mpath.is_file()
                                  else {'material_id': MATERIAL_ID, 'files': {}})
        self.base_bytes = self._base_bytes()
        self.requests = 0
        self.last = 0.0
        self.fresh: set[str] = set()  # 本次已重取的每次重取项
        self.today = date.today()
        self.http = requests.Session()
        self.http.trust_env = False  # 首轮直连
        self.http.headers['User-Agent'] = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) CodeYun-SkillDep'
        self.http.headers['Referer'] = SOURCE_URL
        if self.reg:
            assert_open(self.reg, SOURCE_URL)

    def _base_bytes(self) -> int:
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

    def have(self, key: str, always: bool) -> bool:
        if always and key not in self.fresh:
            return False
        e = self.m['files'].get(key)
        p = self.root / e['path'] if e else None
        return bool(p and p.is_file() and p.stat().st_size == e['size_bytes'] and sha256_of(p) == e['sha256'])

    def fetch(self, key: str, url: str, name: str) -> None:
        dest = self.root / 'resume' / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        post = key.startswith('lprhis:')
        for wait in (*RETRY_WAITS, None):
            if (d := self.last + random.uniform(*GAP) - time.time()) > 0:
                time.sleep(d)
            self.requests += 1
            try:
                r = self.http.request('POST' if post else 'GET', url, timeout=60)
                self.last = time.time()
                status, body, ctype = r.status_code, r.content, r.headers.get('content-type', '')
            except (requests.Timeout, requests.ConnectionError) as exc:
                self.last = time.time()
                status, body, ctype = 0, str(exc).encode('utf-8', 'ignore'), ''
            if reason := throttle_reason(status, body[:65536], expect_body=status == 200):
                tripped = trip(self.reg, url, reason) if self.reg else {'tripped': False, 'trial': True}
                raise Stop(f'限流熔断 {reason}: {tripped}')
            if status == 200:
                low = body[:65536].decode('utf-8', 'ignore').lower()
                if any(t in low for t in CAPTCHA_TEXTS):
                    raise Stop(f'{url} 出现验证码，停止且不绕过', 3)
                if err := check_body(key, body):
                    raise Stop(f'{url} 内容不是预期数据（{err}），疑似错误页', 1)
                if self.bytes() + len(body) > self.max_bytes:
                    raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
                tmp = dest.with_name(dest.name + '.part')
                tmp.write_bytes(body)
                os.replace(tmp, dest)
                self.m['files'][key] = {
                    'path': dest.relative_to(self.root).as_posix(), 'source_url': url,
                    'method': 'POST' if post else 'GET',
                    'size_bytes': len(body), 'sha256': hashlib.sha256(body).hexdigest(), 'content_type': ctype,
                    'records': len(json.loads(body).get('records') or []), 'fetched_at': now()}
                self.fresh.add(key)
                self.save()
                return
            if status in (401, 407):
                raise Stop(f'{url} 需要登录（HTTP {status}），停止且不绕过', 3)
            if wait is None or (status and status not in (500, 502, 503, 504)):
                raise Stop(f'{url} 失败（HTTP {status}）', 1)
            time.sleep(wait)

    def todo(self) -> list[tuple[str, str, str, bool]]:
        return [t for t in targets(self.today) if not self.have(t[0], t[3])]

    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            for key, url, name, _ in self.todo():
                if self.trial is not None and self.requests >= self.trial:
                    out['stopped'] = f'达到试跑请求上限 {self.trial}'
                    break
                self.fetch(key, url, name)
                log.info('完成 %s，累计 %d 字节', key, self.bytes())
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
            'status': 'partial' if out['pending'] else 'downloaded', 'path': self.root.as_posix(),
            'size_bytes': self.bytes(), 'manifest_path': self.mpath.as_posix(),
            'manifest_sha256': hashlib.sha256(self.mpath.read_bytes()).hexdigest(),
            'source_url': SOURCE_URL, 'finished_at': now(),
            'scope': {'items': len(self.m['files']) + 3, 'note': note[:2000]}}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.chinamoney_lpr',
                                     description='中国货币网 LPR 历史续采（可续跑，熔断即停）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    parser.add_argument('--root', type=Path, default=ROOT)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    trial_n, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if trial_n and trial_dir:
        out = LprCrawler(None, Path(trial_dir), max_bytes=args.max_bytes, trial=int(trial_n)).run()
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out.get('exit', 0)
    from ..codehub import CodeHubSkillDep
    crawler = LprCrawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes)
    out = crawler.run()
    if out.get('exit') in (1, 2, 3):
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out['exit']
    out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return out.get('exit', 0)


if __name__ == '__main__':
    raise SystemExit(main())
