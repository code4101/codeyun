"""国家法律法规数据库（flk.npc.gov.cn，sd-dcb234d16f14）地方法规续采爬虫。

首轮（``crawl-state.json``，key ``doc:<bbbs>``）已取全国层级 2491 件；本模块只补地方法规（地方性法规、自治条例、
单行条例、经济特区法规、海南自贸港法规及其修改/废止决定，``flfgCodeId`` 221–240、260–310，约 2.82 万件）。

流程沿用首轮：``POST /law-search/search/list`` 免登录分页（这里 pageSize=100，减少列表请求数），每件先
``GET /law-search/download/pc?format=docx&bbbs=..`` 取直链，没有 Word 再试 pdf，再下载直链。首轮请求间隔
（每个主机 15–22 秒）不调快；列表页逐页落 ``list/地方法规-pNNN.json``，文件落 ``docs/<类别>/<制定机关>/``，
进度写回同一个 ``crawl-state.json``，``doc:<bbbs>`` 已有且大小吻合的跳过。

403/412/429/限流文案立即 ``site_guard.trip`` 熔断并停（退出码 2）；验证码页停且不熔断（退出码 3）；
502 等网关抖动按首轮方式等待重试。单素材上限 20GB（``--max-bytes``），达到即停并登记 partial 写明余量。
全部列表走完后登记 ``downloaded``（有缺口则 ``partial`` + ``scope.note``）并读回。

``uv run python -m backend.core.skilldep_materials.sites.flk_local [--max-items N]``，中断后重跑同一命令即续。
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
from urllib.parse import urlsplit

import requests

from ..acquire import register_and_verify
from ..page_set import CAPTCHA_TEXTS
from ..progress import ProgressReporter
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-dcb234d16f14'
ROOT = Path('F:/data/m2610skilldep/法律/跨二级通用/国家法律法规数据库_sd-dcb234d16f14/originals/sd-dcb234d16f14')
SOURCE_URL = 'https://flk.npc.gov.cn/'
LIST_API = 'https://flk.npc.gov.cn/law-search/search/list'
DOWNLOAD_API = 'https://flk.npc.gov.cn/law-search/download/pc?format={fmt}&bbbs={bbbs}&fileId='
# 地方法规各层级（230 设区的市、300 海南自贸港、310 修改/废止决定等）；列表接口 total 即这些码的并集。
LOCAL_CODES = list(range(221, 241)) + [260, 270, 280, 290, 300, 310]
PAGE_SIZE = 100
GAP = (15.0, 22.0)  # 首轮 flk 请求间隔，按主机各自计时
GB = 1024 ** 3
MAX_BYTES = 20 * GB
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Chrome/130.0.0.0 Safari/537.36')
MAGIC = {'docx': b'PK', 'pdf': b'%PDF'}
GATEWAY_WAITS = (45, 90, 135)
NET_WAITS = (30, 60, 120)

log = logging.getLogger('flk_local')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def safe_name(s: str, limit: int) -> str:
    for ch in '\\/:*?"<>|':
        s = s.replace(ch, '_')
    s = ' '.join(s.split()).strip(' .')
    return s[:limit].strip(' .') or 'untitled'


class FlkLocalCrawler:
    def __init__(self, registry, root: Path = ROOT, *, max_bytes: int = MAX_BYTES, progress: bool = True):
        self.reg, self.root, self.max_bytes = registry, Path(root), max_bytes
        self.state_path = self.root / 'crawl-state.json'
        self.state: dict[str, Any] = json.loads(self.state_path.read_text('utf-8'))
        self.state.setdefault('files', {})
        self.state.setdefault('skipped', {})
        self.http = requests.Session()
        self.http.headers.update({'User-Agent': UA})
        self.last: dict[str, float] = {}
        self.n = 0
        self.added = 0
        self.stats = {'done': 0, 'failed': 0, 'lists': 0}
        assert_open(registry, SOURCE_URL)
        self.reporter = ProgressReporter(registry, MATERIAL_ID, self.root, source_url=SOURCE_URL,
                                         baseline_bytes=self.bytes(), announce=True,
                                         scope=self.progress_scope) if progress else None

    # ---- bookkeeping -------------------------------------------------------
    def bytes(self) -> int:
        return sum(e['size_bytes'] for e in self.state['files'].values())

    def doc_count(self) -> int:
        return sum(1 for k in self.state['files'] if k.startswith('doc:'))

    def progress_scope(self) -> dict[str, Any]:
        return {'items': self.doc_count(), 'note': f'已取 {self.doc_count()} 件（全国层级 2491 + 地方法规续采中）'}

    def save(self) -> None:
        self.state.update(updated_at=now(), file_count=len(self.state['files']), payload_bytes=self.bytes())
        tmp = self.state_path.with_name('crawl-state.json.tmp')
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=0), encoding='utf-8')
        os.replace(tmp, self.state_path)

    def have(self, key: str) -> dict | None:
        e = self.state['files'].get(key)
        path = self.root / e['path'] if e else None
        return e if path and path.is_file() and path.stat().st_size == e['size_bytes'] else None

    # ---- network -----------------------------------------------------------
    def _wait(self, host: str) -> None:
        if (t := self.last.get(host)) is not None:
            if (d := random.uniform(*GAP) - (time.time() - t)) > 0:
                time.sleep(d)

    def request(self, method: str, url: str, **kw) -> requests.Response | None:
        """Polite request; None = skipped URL (4xx/neterr), raises ``Stop`` on throttle/captcha."""
        host = urlsplit(url).netloc
        self.n += 1
        if self.n % 40 == 0:
            try:
                assert_open(self.reg, url)
            except SiteBlocked as exc:
                raise Stop(str(exc)) from exc
        resp = None
        for attempt in range(len(GATEWAY_WAITS) + 1):
            self._wait(host)
            for wait in (*NET_WAITS, None):
                try:
                    resp = self.http.request(method, url, timeout=90, **kw)
                    break
                except requests.RequestException as exc:
                    self.last[host] = time.time()
                    if wait is None:
                        log.warning('网络错误 %s：%s', url, type(exc).__name__)
                        self.state['skipped'][url] = type(exc).__name__
                        return None
                    time.sleep(wait)
            self.last[host] = time.time()
            if resp.status_code < 500 or attempt == len(GATEWAY_WAITS):
                break
            log.warning('HTTP %d，%d 秒后重试：%s', resp.status_code, GATEWAY_WAITS[attempt], url)
            time.sleep(GATEWAY_WAITS[attempt])
        body = resp.content
        if reason := throttle_reason(resp.status_code, body):
            raise Stop(f'限流熔断 {reason}: {url} {trip(self.reg, url, reason)}')
        if 'html' in resp.headers.get('Content-Type', '') and len(body) < 20000:
            low = body.decode('utf-8', 'ignore').lower()
            if any(t.lower() in low for t in CAPTCHA_TEXTS):
                raise Stop(f'验证码页，停止且不绕过：{url}', 3)
        if resp.status_code >= 400:
            self.state['skipped'][url] = f'HTTP {resp.status_code}'
            return None
        return resp

    def store(self, key: str, rel: str, body: bytes, **meta: Any) -> dict[str, Any]:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + '.part')
        part.write_bytes(body)
        os.replace(part, path)
        e = {'path': rel, 'size_bytes': len(body), 'sha256': hashlib.sha256(body).hexdigest(), 'fetched_at': now(), **meta}
        self.state['files'][key] = e
        self.added += len(body)
        if len(self.state['files']) % 20 == 0:
            self.save()
        if self.reporter:
            self.reporter.update(self.added)
        return e

    # ---- list --------------------------------------------------------------
    def list_page(self, pg: int) -> dict[str, Any] | None:
        key, rel = f'list:地方法规:{pg}:{PAGE_SIZE}', f'list/地方法规-p{pg:03d}.json'
        if e := self.have(key):
            return json.loads((self.root / e['path']).read_text('utf-8'))
        body = {'searchRange': 1, 'sxrq': [], 'gbrq': [], 'searchType': 2, 'sxx': [], 'gbrqYear': [],
                'flfgCodeId': LOCAL_CODES, 'zdjgCodeId': [], 'searchContent': '',
                'orderByParam': {'order': '-1', 'sort': ''}, 'pageNum': pg, 'pageSize': PAGE_SIZE}
        resp = self.request('POST', LIST_API, json=body)
        if resp is None:
            return None
        try:
            data = resp.json()
        except ValueError:
            return None
        if data.get('code') in (403, 412, 429):
            raise Stop(f'限流熔断 列表 code={data["code"]}: {trip(self.reg, LIST_API, f"列表接口 code={data['code']}")}')
        if not data.get('rows') and pg * PAGE_SIZE <= (data.get('total') or 0):
            return None
        self.store(key, rel, resp.content, page=pg)
        self.stats['lists'] += 1
        return data

    # ---- one document ------------------------------------------------------
    def fetch_doc(self, row: dict[str, Any]) -> bool:
        bbbs = row['bbbs']
        key = f'doc:{bbbs}'
        if self.have(key):
            return True
        title = re.sub(r'<[^>]+>', '', row.get('title') or bbbs)
        rel_base = (f"docs/{safe_name(row.get('flxz') or '地方法规', 20)}/{safe_name(row.get('zdjgName') or '未知机关', 30)}/"
                    f"{safe_name(title, 60)}_{row.get('gbrq') or ''}_{bbbs[-8:]}")
        for fmt in ('docx', 'pdf'):
            api = DOWNLOAD_API.format(fmt=fmt, bbbs=bbbs)
            resp = self.request('GET', api)
            if resp is None:
                continue
            try:
                data = resp.json()
            except ValueError:
                continue
            if data.get('code') in (403, 412, 429):
                raise Stop(f'限流熔断 下载接口 code={data["code"]}: {trip(self.reg, api, f"下载接口 code={data['code']}")}')
            if not (url := (data.get('data') or {}).get('url')):
                continue
            doc = self.request('GET', url)
            if doc is None or not doc.content.startswith(MAGIC[fmt]):
                self.state['skipped'][url] = '内容不是预期的文件'
                continue
            self.store(key, f'{rel_base}.{fmt}', doc.content, source_url=url, api=api, bbbs=bbbs, title=title,
                       flxz=row.get('flxz'), sxx=row.get('sxx'), gbrq=row.get('gbrq'), sxrq=row.get('sxrq'),
                       zdjg=row.get('zdjgName'), format=fmt)
            self.state['skipped'].pop(bbbs, None)
            return True
        self.state['skipped'][bbbs] = '无可下载文件'
        return False

    # ---- run / register ----------------------------------------------------
    def run(self, max_items: int | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {}
        total = None
        seen: set[str] = set()
        pg = 1
        try:
            while total is None or (pg - 1) * PAGE_SIZE < total:
                data = self.list_page(pg)
                if data is None:
                    out['list_gap'] = pg
                    pg += 1
                    continue
                total = int(data.get('total') or 0)
                out['total'] = total
                for row in data.get('rows') or []:
                    if row['bbbs'] in seen:
                        continue
                    seen.add(row['bbbs'])
                    if self.state['skipped'].get(row['bbbs']) == '无可下载文件' or self.have(f"doc:{row['bbbs']}"):
                        continue
                    if self.bytes() >= self.max_bytes:
                        raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
                    if max_items is not None and self.stats['done'] + self.stats['failed'] >= max_items:
                        out['stopped'] = f'达到 --max-items {max_items}'
                        return out
                    self.stats['done' if self.fetch_doc(row) else 'failed'] += 1
                log.info('列表第 %d 页完成：累计新取 %d，失败 %d，共 %d 件', pg, self.stats['done'], self.stats['failed'], total)
                self.save()
                pg += 1
            out['finished'] = True
        except Stop as exc:
            out['stopped'], out['exit'] = str(exc), exc.code
            log.error('停止：%s', exc)
        finally:
            self.save()
            out['stats'] = self.stats
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        """Register ``downloaded`` (list fully walked, no gaps) or ``partial`` with the remaining scope."""
        total = out.get('total') or 0
        have_local = sum(1 for e in self.state['files'].values()
                         if e.get('flxz') and (e['path'].startswith('docs/地方法规/') or e['path'].startswith('docs/修改、废止的决定/')))
        missing = total - have_local if total else None
        complete = bool(out.get('finished')) and not out.get('list_gap') and missing == 0
        rec: dict[str, Any] = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
            'status': 'downloaded' if complete else 'partial', 'path': self.root.as_posix(), 'size_bytes': self.bytes(),
            'manifest_path': self.state_path.as_posix(),
            'manifest_sha256': hashlib.sha256(self.state_path.read_bytes()).hexdigest(),
            'source_url': SOURCE_URL, 'finished_at': now()}
        items = self.doc_count()
        if complete:
            rec['scope'] = {'items': items, 'note': f'全国层级 2491 件 + 地方法规 {have_local}/{total} 件官方 Word（无 Word 时 PDF），含历史版本；列表接口 JSON 留存。'}
        else:
            left = f'地方法规已取 {have_local}/{total}，余 {missing} 件' if missing is not None else '地方法规列表未走完'
            why = '（单素材 20GB 上限已达）' if 'exit' in out and out['exit'] == 4 else ''
            rec['scope'] = {'items': items, 'note': f'全国层级 2491 件已取；{left}{why}，重跑 flk_local 续采。'}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.flk_local',
                                     description='国家法律法规数据库地方法规续采（可续跑，熔断即停）')
    parser.add_argument('--max-items', type=int, help='本轮最多处理的新文件数（试跑用；试跑不登记）')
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
    crawler = FlkLocalCrawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes, progress=not args.no_progress)
    out = crawler.run(args.max_items)
    if out.get('exit') in (2, 3):  # 熔断/验证码：不登记，原样退出
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out['exit']
    if args.max_items is None:
        out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get('finished') or 'max-items' in str(out.get('stopped')) else out.get('exit', 1)


if __name__ == '__main__':
    raise SystemExit(main())
