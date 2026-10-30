"""上海一网通办办事指南（sd-36d27bb9dbdf）区级事项续采爬虫。

首轮（dl-3 ``dl_sh.py``）只取了市级事项（``stRegion=SH00SH``）：个人 1516 / 法人 1556 项，去重 3046 项，办事指南页
4836/4836。本模块补首轮明确未含的“各区分别实施的区级事项指南”：16 个区（``stRegion=SH00xx``）× 个人/法人，
同一 ``person.do`` 列表接口 → 每项 ``item/getFwznWithByItemId.do`` 取指南 id → 静态页 ``bsfw/item/<id>``，
沿用首轮的目录（``landing``，即包内 ``originals``）与 ``crawl-state.json``（``files`` / ``skipped``）格式，
已下的 key（含首轮市级指南）一律跳过；多个区共用的指南页只取一次。

首轮节奏不调快：全站串行，每次请求间隔 10–12 秒。403/412/429/限流文案立即 ``site_guard.trip`` 熔断并停
（退出码 2）；验证码页/要求登录停且不熔断（退出码 3）；单素材 20GB（``--max-bytes``）达到即停（退出码 4）并登记
partial 写明余量。5xx/网络错误稍候重试，仍失败的记入 ``skipped`` 后跳过。全部区级指南取齐后登记 ``downloaded``，
有缺口则 ``partial`` + ``scope.note``，并读回。

``uv run python -m backend.core.skilldep_materials.sites.zwdt_sh_districts [--max-requests N --root DIR]``，
重跑同一命令即续。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from ..acquire import register_and_verify
from ..page_set import CAPTCHA_TEXTS, empty_reason
from ..progress import report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-36d27bb9dbdf'
ROOT = Path('F:/data/m2610skilldep/通用办公/系统执行与流程流转/上海一网通办办事指南_sd-36d27bb9dbdf/originals')
SOURCE_URL = 'https://zwdt.sh.gov.cn/govPortals/index.html'
BASE = 'https://zwdt.sh.gov.cn/govPortals'
REGIONS = {'SH00PD': '浦东新区', 'SH00HP': '黄浦区', 'SH00XH': '徐汇区', 'SH00CN': '长宁区', 'SH00JA': '静安区',
           'SH00PT': '普陀区', 'SH00HK': '虹口区', 'SH00YP': '杨浦区', 'SH00MH': '闵行区', 'SH00BS': '宝山区',
           'SH00JD': '嘉定区', 'SH00JS': '金山区', 'SH00SJ': '松江区', 'SH00QP': '青浦区', 'SH00FX': '奉贤区',
           'SH00CM': '崇明区'}
GF_TYPES = ('个人', '法人')
PAGE_SIZE = 100
GAP = (10.0, 12.0)  # 首轮间隔，全站串行
RETRY_WAITS = (60, 120)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36'
LOGIN_TEXTS = ('请登录', '用户登录', '统一登录')

log = logging.getLogger('zwdt_sh_districts')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


class DistrictCrawler:
    def __init__(self, registry, root: Path = ROOT, *, max_bytes: int = MAX_BYTES, max_requests: int | None = None,
                 progress: bool = True):
        self.reg, self.root, self.max_bytes, self.max_requests, self.progress = (
            registry, Path(root), max_bytes, max_requests, progress)
        self.root.mkdir(parents=True, exist_ok=True)
        self.spath = self.root / 'crawl-state.json'
        self.state: dict[str, Any] = json.loads(self.spath.read_text('utf-8')) if self.spath.is_file() else {
            'material_id': MATERIAL_ID, 'files': {}, 'skipped': {}}
        self.http = requests.Session()
        self.http.headers['User-Agent'] = UA
        self.last = 0.0
        self.requests = 0
        self.stored = 0
        self.guides_all = 0
        self.guides_done = 0
        assert_open(registry, SOURCE_URL)

    # ---- bookkeeping -------------------------------------------------------
    def bytes(self) -> int:
        return sum(e['size_bytes'] for e in self.state['files'].values())

    def save(self) -> None:
        self.state.update(updated_at=now(), file_count=len(self.state['files']), payload_bytes=self.bytes())
        tmp = self.spath.with_name('crawl-state.json.tmp')
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=0), encoding='utf-8')
        os.replace(tmp, self.spath)

    def have(self, key: str) -> dict | None:
        e = self.state['files'].get(key)
        p = self.root / e['path'] if e else None
        return e if p and p.is_file() and p.stat().st_size == e['size_bytes'] else None

    def report(self, force: bool = False) -> None:
        if self.progress and (force or self.stored % 25 == 0):
            report_downloading(self.reg, MATERIAL_ID, self.root, self.bytes(), source_url=SOURCE_URL)

    # ---- network -----------------------------------------------------------
    def fetch(self, key: str, url: str, rel: str, *, method: str = 'GET', data: dict | None = None,
              meta: dict | None = None) -> dict | None:
        if e := self.have(key):
            return e
        if self.bytes() >= self.max_bytes:
            raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
        if self.max_requests is not None and self.requests >= self.max_requests:
            raise Stop(f'达到 --max-requests {self.max_requests}', 0)
        self.requests += 1
        if self.requests % 40 == 1:
            try:
                assert_open(self.reg, url)
            except SiteBlocked as exc:
                raise Stop(str(exc)) from exc
        resp = None
        for wait in (*RETRY_WAITS, None):
            if (d := self.last + random.uniform(*GAP) - time.time()) > 0:
                time.sleep(d)
            try:
                resp = self.http.request(method, url, data=data, timeout=90)
            except requests.RequestException as exc:
                self.last = time.time()
                if wait is None:
                    self.state['skipped'][url if data is None else key] = f'{type(exc).__name__}'
                    return None
                time.sleep(wait)
                continue
            self.last = time.time()
            if resp.status_code < 500 or wait is None:
                break
            time.sleep(wait)
        assert resp is not None
        body = resp.content
        if reason := throttle_reason(resp.status_code, body):
            self.save()
            raise Stop(f'限流熔断 {reason}: {url} {trip(self.reg, url, reason)}')
        ctype = resp.headers.get('Content-Type', '')
        if 'html' in ctype and len(body) < 20000:
            low = body.decode('utf-8', 'ignore').lower()
            if any(t.lower() in low for t in (*CAPTCHA_TEXTS, *LOGIN_TEXTS)) and len(low) < 6000:
                self.save()
                raise Stop(f'验证码/登录页，停止且不绕过：{url}', 3)
        if resp.status_code >= 400:
            self.state['skipped'][key] = f'HTTP {resp.status_code}'
            return None
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        part = p.with_name(p.name + '.part')
        part.write_bytes(body)
        os.replace(part, p)
        e = {'path': rel, 'source_url': url, 'final_url': resp.url, 'size_bytes': len(body),
             'sha256': hashlib.sha256(body).hexdigest(), 'content_type': ctype, 'fetched_at': now(), **(meta or {})}
        if emp := empty_reason(body, ctype, url):
            e['empty'] = emp
        self.state['files'][key] = e
        self.state['skipped'].pop(key, None)
        self.stored += 1
        if self.stored % 10 == 0:
            self.save()
        self.report()
        return e

    # ---- listing / items ---------------------------------------------------
    def list_region(self, region: str, gf: str, items: dict[str, dict]) -> int | None:
        """翻完一个区×对象类型的列表，条目并入 items；返回接口声明总数。"""
        total, p = None, 1
        while True:
            req = {'pageNumber': p, 'pageSize': PAGE_SIZE, 'itemType': '', 'orgCode': '', 'stRegion': region,
                   'category': '', 'gfType': gf, 'stNet': '', 'nmErrand': '', 'sort': '', 'feature': '',
                   'stKeyword': '', 'stIsShow': 'Y'}
            e = self.fetch(f'list:{region}:{gf}:{p}', f'{BASE}/person.do', f'list/{region}_{gf}_p{p:03d}.json',
                           method='POST', data=req, meta={'request': req})
            if e is None:
                return total
            try:
                d = json.loads((self.root / e['path']).read_bytes())
            except ValueError:
                self.state['skipped'][f'list:{region}:{gf}:{p}'] = '列表非 JSON'
                return total
            total = d.get('count', 0)
            n = 0
            for subs in (d.get('itemList') or {}).values():
                for s in subs:
                    n += 1
                    items.setdefault(s['stId'], {**s, 'gf': []})['gf'].append(gf)
            if p * PAGE_SIZE >= total or not n:
                return total
            p += 1

    def fetch_item(self, sid: str, it: dict) -> None:
        e = self.fetch(f'fwzn:{sid}', f'{BASE}/item/getFwznWithByItemId.do', f'fwzn/{sid}.json', method='POST',
                       data={'stId': sid}, meta={'stId': sid, 'name': it.get('stSubitemName'), 'org': it.get('stOrgCode'),
                                                  'region': it.get('stItemRegion')})
        if e is None:
            return
        try:
            gl = json.loads((self.root / e['path']).read_bytes())
        except ValueError:
            return
        for g in gl or []:
            gid = (g.get('item') or {}).get('ST_ID')
            if not gid:
                continue
            self.guides_all += 1
            ge = self.fetch(f'guide:{gid}', f'{BASE}/bsfw/item/{gid}',
                            f'guides/{re.sub(r"[^A-Za-z0-9-]", "_", gid)}.html',
                            meta={'stId': sid, 'guide_id': gid, 'item_name': it.get('stSubitemName'),
                                  'transact_name': g['item'].get('ST_TRANSACT_NAME'), 'org': g['item'].get('ST_ORG_NAME'),
                                  'item_type': g['item'].get('ST_ITEM_TYPE'), 'region': it.get('stItemRegion')})
            self.guides_done += bool(ge)

    # ---- run / register ----------------------------------------------------
    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        totals = self.state.setdefault('district_totals', {})
        items: dict[str, dict] = {}
        try:
            for region in REGIONS:
                for gf in GF_TYPES:
                    if (t := self.list_region(region, gf, items)) is not None:
                        totals[f'{region}:{gf}'] = t
            out['listed'] = {'items': len(items), 'totals': totals}
            incomplete = len(totals) < len(REGIONS) * len(GF_TYPES)
            for i, (sid, it) in enumerate(items.items(), 1):
                self.fetch_item(sid, it)
                if i % 50 == 0:
                    self.save()
                    log.info('区级事项 %d/%d，指南 %d/%d', i, len(items), self.guides_done, self.guides_all)
            out['finished'] = not incomplete
            out['items'] = len(items)
        except Stop as exc:
            out['stopped'], out['exit'] = str(exc), exc.code
            log.error('停止：%s', exc)
        finally:
            self.state['district_guides'] = {'all': self.guides_all, 'done': self.guides_done}
            self.save()
        out.update(guides_all=self.guides_all, guides_done=self.guides_done, requests=self.requests)
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        guides = sum(1 for k in self.state['files'] if k.startswith('guide:'))
        done = out.get('finished') and self.guides_done == self.guides_all and not self.state['skipped']
        rec: dict[str, Any] = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
            'status': 'downloaded' if done else 'partial', 'path': self.root.as_posix(), 'size_bytes': self.bytes(),
            'manifest_path': self.spath.as_posix(),
            'manifest_sha256': hashlib.sha256(self.spath.read_bytes()).hexdigest(),
            'source_url': SOURCE_URL, 'finished_at': now()}
        if not done:
            why = '（单素材 20GB 上限已达，余量待续）' if out.get('exit') == 4 else ''
            left = max(self.guides_all - self.guides_done, 0)
            rec['scope'] = {'items': guides, 'note': (
                f'市级事项指南 4836 页 + 区级事项（16 区 × 个人/法人，stRegion=SH00xx）已取指南页累计 {guides} 页；'
                f'本轮区级指南 {self.guides_done}/{self.guides_all}，余 {left} 页，未取/失败 {len(self.state["skipped"])} 项{why}；'
                '重跑 zwdt_sh_districts 续采。')[:1000]}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.zwdt_sh_districts',
                                     description='上海一网通办区级事项指南续采（可续跑，熔断即停）')
    parser.add_argument('--max-requests', type=int, help='本轮最多发起的网络请求数（试跑用；试跑不登记）')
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
    crawler = DistrictCrawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes, max_requests=args.max_requests,
                              progress=not args.no_progress)
    out = crawler.run()
    if out.get('exit') in (2, 3):  # 熔断/验证码：不登记，原样退出
        print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
        return out['exit']
    if args.max_requests is None:
        out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    return 0 if out.get('finished') or out.get('exit') == 0 else out.get('exit', 1)


if __name__ == '__main__':
    raise SystemExit(main())
