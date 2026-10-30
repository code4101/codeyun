"""东方财富数据中心三大报表（sd-52baa727ccde）续采爬虫。

首轮（``evidence/download-state.json``）已按报告期倒序取完 2000-03-31～2026-09-30 共 107 期、三张表
（资产负债/利润/现金流量，``datacenter-web.eastmoney.com`` 免登录 JSON 接口，pageSize=500），成品包已
finalized；唯一没取全的是仍在披露的最新季报期（首轮抓取时 2026-09-30 期只有 1852/≈5600 家）。本模块只补这部分：

- 检查最近 ``RECHECK`` 期（及其后已结束、首轮没有的新季度）每张表第 1 页的 ``count``，与本地一致的不动；
  变多的整表重取（接口按公告日排序，披露中分页会漂移，所以不做页级续接），其余更早报告期不重取。
- 请求间隔沿用首轮 10–14 秒；403/412/429/限流文案立即 ``site_guard.trip`` 熔断并停（退出码 2）；
  验证码/需登录页停且不熔断（退出码 3）；单素材上限 20GB（``--max-bytes``，退出码 4，登记 partial 写明余量）。
- 重取的 JSON 页、重生成的该期 CSV、state/provenance/schema 经 ``rewrite_package`` 进新 manifest 修订
  （旧文件备份在 ``%TEMP%\\codeyun\\skilldep-rewrite-backup``）；已合格锁定的素材会被 ``ensure_not_accepted`` 拒绝。
- 结束用 ``register_and_verify`` 登记 ``downloaded``（接口 count 与落盘行数一致）或 ``partial`` + ``scope.note`` 并读回。

``uv run python -m backend.core.skilldep_materials.sites.eastmoney_bbsj``，随时可重跑；``--probe N`` 只发至多 N 个
请求核对 count，不写盘、不登记。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import logging
import random
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import requests

from ..acquire import register_and_verify
from ..finalize import ensure_not_accepted, rewrite_package, verify_package
from ..page_set import CAPTCHA_TEXTS
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-52baa727ccde'
ROOT = Path('F:/data/m2610skilldep/金融/跨二级通用/东方财富上市公司三大报表_sd-52baa727ccde')
SOURCE_URL = 'https://data.eastmoney.com/bbsj/zcfz.html'
API = 'https://datacenter-web.eastmoney.com/api/data/v1/get'
TABLES = {'资产负债表': 'RPT_DMSK_FN_BALANCE', '利润表': 'RPT_DMSK_FN_INCOME', '现金流量表': 'RPT_DMSK_FN_CASHFLOW'}
PAGE_SIZE = 500  # 首轮实际页大小（原件每页 500 行）
GAP = (10.0, 14.0)  # 首轮请求间隔
RECHECK = 2  # 复核本地最近几个报告期
GB = 1024 ** 3
MAX_BYTES = 20 * GB
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Chrome/130.0.0.0 Safari/537.36')
NET_WAITS = (30, 60, 120)
GATEWAY_WAITS = (45, 90)

log = logging.getLogger('eastmoney_bbsj')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def quarter_ends(upto: date, after: str) -> list[str]:
    """Quarter-end dates ``> after`` that are already over on ``upto``."""
    out = []
    for y in range(upto.year, int(after[:4]) - 1, -1):
        for md in ('12-31', '09-30', '06-30', '03-31'):
            d = f'{y}-{md}'
            if after < d <= upto.isoformat() and d != upto.isoformat():
                out.append(d)
    return sorted(out, reverse=True)


def dir_bytes(root: Path) -> int:
    return sum(p.stat().st_size for p in root.rglob('*') if p.is_file())


class BbsjCrawler:
    def __init__(self, registry, root: Path = ROOT, *, max_bytes: int = MAX_BYTES, today: date | None = None):
        self.reg, self.root, self.max_bytes = registry, Path(root), max_bytes
        self.state_rel = 'evidence/download-state.json'
        self.state: dict[str, Any] = json.loads((self.root / self.state_rel).read_text('utf-8'))
        self.today = today or date.today()
        self.http = requests.Session()
        self.http.headers.update({'User-Agent': UA, 'Referer': SOURCE_URL})
        self.last = 0.0
        self.requests_made = 0
        self.request_budget: int | None = None
        self.staged_bytes = 0
        assert_open(registry, API)

    # ---- network -----------------------------------------------------------
    def get(self, period: str, rpt: str, page: int) -> tuple[dict[str, Any], bytes, str]:
        if self.request_budget is not None and self.requests_made >= self.request_budget:
            raise Stop('probe 请求数用完', 0)
        if self.requests_made and self.requests_made % 30 == 0:
            try:
                assert_open(self.reg, API)
            except SiteBlocked as exc:
                raise Stop(str(exc)) from exc
        params = dict(sortColumns='NOTICE_DATE,SECURITY_CODE', sortTypes='-1,-1', pageSize=PAGE_SIZE, pageNumber=page,
                      reportName=rpt, columns='ALL', filter=f"(REPORT_DATE='{period}')")
        resp = None
        for attempt in range(len(GATEWAY_WAITS) + 1):
            if (d := random.uniform(*GAP) - (time.time() - self.last)) > 0 and self.requests_made:
                time.sleep(d)
            for wait in (*NET_WAITS, None):
                try:
                    resp = self.http.get(API, params=params, timeout=90)
                    break
                except requests.RequestException as exc:
                    self.last = time.time()
                    if wait is None:
                        raise Stop(f'网络错误 {type(exc).__name__}：{period} {rpt} p{page}', 1) from exc
                    time.sleep(wait)
            self.last = time.time()
            self.requests_made += 1
            if resp.status_code < 500 or attempt == len(GATEWAY_WAITS):
                break
            log.warning('HTTP %d，%d 秒后重试', resp.status_code, GATEWAY_WAITS[attempt])
            time.sleep(GATEWAY_WAITS[attempt])
        body = resp.content
        if reason := throttle_reason(resp.status_code, body):
            raise Stop(f'限流熔断 {reason}: {period} {rpt} p{page} {trip(self.reg, API, reason)}')
        low = body[:20000].decode('utf-8', 'ignore').lower()
        if 'html' in resp.headers.get('Content-Type', '') and any(t.lower() in low for t in CAPTCHA_TEXTS):
            raise Stop(f'验证码页，停止且不绕过：{period} {rpt}', 3)
        if resp.status_code >= 400:
            raise Stop(f'HTTP {resp.status_code}: {period} {rpt} p{page}', 1)
        try:
            js = json.loads(body)
        except ValueError as exc:
            raise Stop(f'非 JSON 响应：{period} {rpt} p{page}', 1) from exc
        return js, body, resp.url

    # ---- one table of one period --------------------------------------------
    def local_count(self, period: str, tname: str) -> int:
        t = self.state['periods'].get(period, {}).get('tables', {}).get(tname) or {}
        return sum(f['rows'] for f in (t.get('files') or {}).values()) if t.get('done') else -1

    def fetch_table(self, period: str, tname: str, first: tuple[dict, bytes, str]) -> dict[str, Any]:
        """All pages of one table; ``first`` is the page 1 already fetched. Returns files/rows/count/pages."""
        rpt = TABLES[tname]
        files: dict[str, bytes] = {}
        meta: dict[str, dict[str, Any]] = {}
        rows: list[dict[str, Any]] = []
        page, (js, body, url) = 1, first
        while True:
            res = js.get('result') or {}
            data = res.get('data') or []
            rel = f'originals/api/{tname}/{period}/page-{page:03d}.json'
            files[rel] = body
            meta[rel] = {'sha256': hashlib.sha256(body).hexdigest(), 'size': len(body), 'rows': len(data), 'url': url}
            rows += data
            self.staged_bytes += len(body)
            if page >= (res.get('pages') or 1):
                return {'files': files, 'meta': meta, 'rows': rows, 'count': res.get('count'), 'pages': page}
            if dir_bytes(self.root) + self.staged_bytes >= self.max_bytes:
                raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
            page += 1
            js, body, url = self.get(period, rpt, page)
            if not (js.get('result') or {}).get('data'):
                raise Stop(f'{period} {tname} 第 {page} 页无数据（接口 pages 与实际不符）', 1)

    # ---- run ---------------------------------------------------------------
    def run(self, probe: int | None = None) -> dict[str, Any]:
        self.request_budget = probe
        out: dict[str, Any] = {'checked': {}, 'stale': {}, 'fetched': {}}
        have = sorted(self.state['periods'], reverse=True)
        todo = quarter_ends(self.today, have[0]) + have[:RECHECK]
        fetched: dict[tuple[str, str], dict[str, Any]] = {}
        try:
            if probe is None:
                ensure_not_accepted(self.root, MATERIAL_ID)
            for period in todo:
                for tname, rpt in TABLES.items():
                    first = self.get(period, rpt, 1)
                    count = (first[0].get('result') or {}).get('count') or 0
                    local = self.local_count(period, tname)
                    out['checked'][f'{period} {tname}'] = {'api': count, 'local': local}
                    if count == local or (count == 0 and local <= 0):
                        continue
                    if count < local:  # 接口数据变少（重述/口径变动）：不覆盖更全的本地数据
                        log.warning('%s %s 接口 %d < 本地 %d，保留本地', period, tname, count, local)
                        continue
                    out['stale'][f'{period} {tname}'] = {'api': count, 'local': local}
                    if probe is None:
                        fetched[(period, tname)] = self.fetch_table(period, tname, first)
                        log.info('%s %s 已取 %d/%d 行', period, tname, len(fetched[(period, tname)]['rows']), count)
            out['finished'] = True
        except Stop as exc:
            out['stopped'], out['exit'] = str(exc), exc.code
            out['finished'] = exc.code == 0
            log.error('停止：%s', exc)
        if fetched and out.get('exit') in (None, 4):
            out['package'] = self.apply(fetched)
            out['applied'] = [f'{p} {t}' for p, t in fetched]
        out['requests'] = self.requests_made
        return out

    # ---- write into the package ----------------------------------------------
    def apply(self, fetched: dict[tuple[str, str], dict[str, Any]]) -> dict[str, Any]:
        root = self.root
        old = json.loads((root / 'manifest.json').read_text('utf-8'))
        files = {e['path']: (root / e['path']).read_bytes() for e in old['files']}
        records = {e['path']: e['records'] for e in old['files'] if e.get('records') is not None}
        schema = json.loads(files['schema.json'])
        prov = json.loads(files['provenance.json'])
        refreshed = []
        for (period, tname), got in sorted(fetched.items()):
            t = self.state['periods'][period]['tables'].setdefault(tname, {})
            for rel in (t.get('files') or {}):
                files.pop(rel, None)
            files.update(got['files'])
            t.update(done=True, pages=got['pages'], count=got['count'], total_pages=got['pages'], files=got['meta'])
            rows = got['rows']
            csv_rel = f'data/{tname}/{tname}_{period}.csv'
            cols = list(schema[tname]['fields'])
            if csv_rel in files:
                head = next(csv.reader(io.StringIO(files[csv_rel].decode('utf-8-sig'))), [])
                cols = head + [c for c in cols if c not in head]
            cols += [k for r in rows for k in r if k not in cols]
            cols = list(dict.fromkeys(cols))
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=cols, extrasaction='ignore')
            w.writeheader()
            w.writerows(rows)
            files[csv_rel] = buf.getvalue().encode('utf-8-sig')
            records[csv_rel] = len(rows)
            schema[tname]['fields'] = list(dict.fromkeys([*schema[tname]['fields'], *cols]))
            refreshed.append({'period': period, 'table': tname, 'rows': len(rows), 'count': got['count'], 'at': now()})
        for period in {p for p, _ in fetched}:
            pinfo = self.state['periods'][period]
            pinfo['done'] = all(x.get('done') for x in pinfo['tables'].values())
            pinfo['finished'] = now()
        self.state['bytes'] = sum(f['size'] for p in self.state['periods'].values()
                                  for t in p['tables'].values() for f in (t.get('files') or {}).values())
        latest = max(self.state['periods'])
        prov['gaps'] = [g for g in prov.get('gaps', []) if '三季报披露未结束' not in g] + [
            f'{latest} 期随公司陆续披露滚动更新，本包按 {now()[:10]} 接口 count 取得，之后披露的公司未含']
        prov['refreshes'] = prov.get('refreshes', []) + refreshed
        prov['finished_at'] = now()
        files[self.state_rel] = json.dumps(self.state, ensure_ascii=False, indent=1).encode()
        files['provenance.json'] = json.dumps(prov, ensure_ascii=False, indent=1).encode()
        files['schema.json'] = json.dumps(schema, ensure_ascii=False, indent=1).encode()
        from ...temp_paths import codeyun_temp_root
        res = rewrite_package(root, files, records=records, scope=old['scope'] | {'periods': len(self.state['periods'])},
                              status='finalized', source=old['source'], pending=prov['gaps'],
                              reason=f'refresh rolling report periods: {sorted({p for p, _ in fetched})}',
                              backup_dir=codeyun_temp_root('skilldep-rewrite-backup', MATERIAL_ID),
                              strip_shells=False, preserve=[r for r in files if r.startswith('originals/') and r not in
                                        {r2 for g in fetched.values() for r2 in g['files']}])
        return {k: res[k] for k in ('status', 'revision', 'written', 'removed', 'backup') if k in res}

    # ---- register ----------------------------------------------------------
    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        check = verify_package(self.root)
        if check['status'] != 'verified':
            raise ValueError(f'package not verified: {check}')
        mpath = self.root / 'manifest.json'
        manifest = json.loads(mpath.read_text('utf-8'))
        complete = out.get('finished') and not out.get('exit') and not out.get('stopped')
        remaining = {k: v for k, v in out['stale'].items() if k not in out.get('applied', ())}
        span = manifest['scope'].get('span')
        if complete:
            note = (f'三大报表 {manifest["scope"]["periods"]} 个报告期 {span} 已取全（接口 count 与落盘一致，'
                    f'取于 {now()[:10]}）；最新季报期随公司披露滚动，之后披露的未含。')
        else:
            why = '单素材 20GB 上限已达' if out.get('exit') == 4 else (out.get('stopped') or '未走完')
            left = '；'.join(f'{k} 接口 {v["api"]}/本地 {v["local"]}' for k, v in remaining.items()) or '余量见上次核对'
            note = f'已取 {manifest["scope"]["periods"]} 期 {span}；中断：{why}；待补：{left}。重跑 eastmoney_bbsj 续采。'
        rec = {'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
               'status': 'downloaded' if complete else 'partial', 'path': self.root.as_posix(),
               'size_bytes': dir_bytes(self.root), 'manifest_path': mpath.as_posix(),
               'manifest_sha256': hashlib.sha256(mpath.read_bytes()).hexdigest(), 'source_url': SOURCE_URL,
               'finished_at': datetime.now().astimezone().isoformat(timespec='seconds'),
               'scope': {'items': manifest['records_total'], 'note': note}}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.eastmoney_bbsj',
                                     description='东方财富三大报表续采（可重跑，熔断即停）')
    parser.add_argument('--probe', type=int, metavar='N', help='只发至多 N 个请求核对 count，不写盘不登记')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--log', type=Path)
    args = parser.parse_args(argv)
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if args.log:
        args.log.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(args.log, encoding='utf-8'))
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s', handlers=handlers)
    from ..codehub import CodeHubSkillDep
    crawler = BbsjCrawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes)
    out = crawler.run(args.probe)
    if out.get('exit') in (2, 3) or args.probe is not None:  # 熔断/验证码或试跑：不登记
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out.get('exit') if out.get('exit') not in (None, 0) else 0
    out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get('finished') and out['register'].get('registered') else out.get('exit') or 1


if __name__ == '__main__':
    raise SystemExit(main())
