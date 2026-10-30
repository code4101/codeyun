"""EIA-923 电厂运营报告 + EIA-860 机组台账（sd-ab82dcaacec3）续采爬虫。

首轮 listing_crawl 配置只取了 2025/2026/2010/1999-2000 年的 zip 和说明，缺 EIA-923 其余年度 zip、EIA-860 全部和
EIA-923 填报表（原 ``form.pdf`` 404）。本爬虫沿用首轮 ``manifest.json``（``files`` 键为 URL），从三个入口页取链接：

* 923 数据页 ``/electricity/data/eia923/``（首轮已存 html，直接解析；zip/xls/pdf 附件）
* 860 数据页 ``/electricity/data/eia860/``（现取；zip/xls/pdf 附件）
* 调查表页 ``/survey/``（现取；仅取指向 ``eia_923`` / ``eia_860`` 的文件，即填报表与说明）

只续未取部分；``eia906dbnotes.xls`` 是软 404（返回 HTML），不取。全站串行，请求间隔沿用首轮 10–20 秒，不调快。
403/412/429/限流文案立即 ``site_guard.trip`` 熔断并停（退出码 2）；验证码页停且不熔断（退出码 3）；单素材 20GB
（``--max-bytes``）达到即停（退出码 4）。全部链接取完登记 ``downloaded``，有缺口登记 ``partial`` + ``scope.note`` 并读回。

``uv run python -m backend.core.skilldep_materials.sites.eia_923_860 [--max-items N]``，重跑同一命令即续。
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
from urllib.parse import unquote, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..page_set import CAPTCHA_TEXTS
from ..progress import report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-ab82dcaacec3'
ROOT = Path('F:/CodeYun/materials/m2610skilldependency/sd-ab82dcaacec3')
SOURCE_URL = 'https://www.eia.gov/electricity/data/eia923/'
GAP = (10.0, 20.0)  # 首轮 listing_crawl 配置 interval_seconds
GB = 1024 ** 3
MAX_BYTES = 20 * GB
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0 Safari/537.36'
FILE_EXTS = ('.zip', '.xls', '.xlsx', '.pdf', '.csv', '.txt')
RETRY_WAITS = (60, 120)
SOFT_404 = ('eia906dbnotes.xls',)  # 首轮已确认返回 HTML 页面
PAGE_923_HTML = 'files/01-EIA-923 数据页.html'
# (入口页 URL, 入口页落盘路径, 附件目录, 链接路径需含的片段)
PAGES = (
    ('https://www.eia.gov/electricity/data/eia860/', 'files/05-EIA-860 数据页.html', 'files/05-EIA-860 数据页_附件',
     ('/electricity/data/eia860', '/survey/form/eia_860')),
    ('https://www.eia.gov/survey/', 'files/06-EIA 调查表页.html', 'files/06-EIA 调查表页_附件',
     ('/survey/form/eia_923', '/survey/form/eia_860')),
)

log = logging.getLogger('eia_923_860')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def file_links(html: bytes, page_url: str, needles: tuple[str, ...] | None = None) -> list[str]:
    """页内指向数据文件的链接（去重保序）；``needles`` 限定 URL 路径需含其一。"""
    out = []
    for a in BeautifulSoup(html, 'lxml').find_all('a', href=True):
        u = urljoin(page_url, a['href'].strip()).split('#')[0].split('?')[0]
        sp = urlsplit(u)
        if sp.hostname not in ('www.eia.gov', 'eia.gov') or not sp.path.lower().endswith(FILE_EXTS):
            continue
        if needles and not any(n in sp.path for n in needles):
            continue
        if sp.path.rsplit('/', 1)[-1] in SOFT_404:
            continue
        out.append('https://' + u.split('://', 1)[1])
    return list(dict.fromkeys(out))


def local_name(url: str) -> str:
    """落盘文件名；调查表的 form.pdf 等同名文件按所属表（路径上一级）区分。"""
    parts = unquote(urlsplit(url).path).strip('/').split('/')
    return f'{parts[-2]}_{parts[-1]}' if '/survey/form/' in url else parts[-1]


class EiaCrawler:
    def __init__(self, registry, root: Path = ROOT, *, max_bytes: int = MAX_BYTES, progress: bool = True):
        self.reg, self.root, self.max_bytes, self.progress = registry, Path(root), max_bytes, progress
        self.mpath = self.root / 'manifest.json'
        self.m: dict[str, Any] = json.loads(self.mpath.read_text('utf-8'))
        self.m.setdefault('errors', {})
        self.http = requests.Session()
        self.http.headers['User-Agent'] = UA
        self.last = 0.0
        self.n = 0
        self.stored = 0
        self.targets: list[tuple[str, str]] = []  # (url, 相对 root 的附件目录)
        assert_open(registry, SOURCE_URL)

    def bytes(self) -> int:
        return sum(e['size_bytes'] for e in self.m['files'].values())

    def save(self) -> None:
        self.m.update(file_count=len(self.m['files']), payload_bytes=self.bytes(), updated_at=now())
        tmp = self.mpath.with_name('manifest.json.tmp')
        tmp.write_text(json.dumps(self.m, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, self.mpath)

    def have(self, url: str) -> bool:
        e = self.m['files'].get(url)
        p = self.root / e['path'] if e else None
        return bool(p and p.is_file() and p.stat().st_size == e['size_bytes'])

    def get(self, url: str) -> requests.Response | None:
        self.n += 1
        if self.n % 40 == 1:
            try:
                assert_open(self.reg, url)
            except SiteBlocked as exc:
                raise Stop(str(exc)) from exc
        resp = None
        for wait in (*RETRY_WAITS, None):
            if (d := self.last + random.uniform(*GAP) - time.time()) > 0:
                time.sleep(d)
            try:
                resp = self.http.get(url, timeout=120, headers={'Referer': SOURCE_URL})
            except requests.RequestException as exc:
                self.last = time.time()
                if wait is None:
                    self.m['errors'][url] = f'{type(exc).__name__}: {exc}'[:200]
                    return None
                time.sleep(wait)
                continue
            self.last = time.time()
            if resp.status_code < 500 or wait is None:
                break
            time.sleep(wait)
        assert resp is not None
        if reason := throttle_reason(resp.status_code, resp.content):
            raise Stop(f'限流熔断 {reason}: {url} {trip(self.reg, url, reason)}')
        return resp

    def fetch(self, url: str, rel: str, *, is_page: bool = False) -> bool:
        r = self.get(url)
        if r is None:
            return False
        body, ctype = r.content, r.headers.get('Content-Type', '')
        if r.status_code >= 400 or not body:
            self.m['errors'][url] = f'HTTP {r.status_code}' + ('' if body else ' 空内容')
            self.save()
            return False
        is_html = 'html' in ctype.lower() or body.lstrip()[:15].lower().startswith((b'<!doctype html', b'<html'))
        if is_html and len(body) < 20000:
            low = body.decode('utf-8', 'ignore').lower()
            if any(t.lower() in low for t in CAPTCHA_TEXTS):
                raise Stop(f'验证码页，停止且不绕过：{url}', 3)
        if is_html and not is_page:  # 软 404：数据文件位置返回了网页
            self.m['errors'][url] = '返回 HTML 页面（软 404）'
            self.save()
            return False
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        part = p.with_name(p.name + '.part')
        part.write_bytes(body)
        os.replace(part, p)
        self.m['files'][url] = {'path': rel, 'source_url': url, 'final_url': r.url, 'size_bytes': len(body),
                                'sha256': hashlib.sha256(body).hexdigest(), 'content_type': ctype, 'fetched_at': now()}
        self.m['errors'].pop(url, None)
        self.save()
        self.stored += 1
        if self.progress and self.stored % 10 == 0:
            report_downloading(self.reg, MATERIAL_ID, self.root, self.bytes(), source_url=SOURCE_URL)
        return True

    def discover(self, budget: list[int]) -> None:
        """补全待取清单：923 页取自已存 html，其余入口页现取（落盘进 manifest，重跑不重取）。"""
        html = (self.root / PAGE_923_HTML).read_bytes()
        self.targets += [(u, 'files/01-EIA-923 数据页_附件') for u in file_links(html, SOURCE_URL)]
        for page, rel, adir, needles in PAGES:
            if not self.have(page) and budget[0] > 0:
                budget[0] -= 1
                self.fetch(page, rel, is_page=True)
            if self.have(page):
                body = (self.root / self.m['files'][page]['path']).read_bytes()
                self.targets += [(u, adir) for u in file_links(body, page, needles)]
        self.targets = list(dict.fromkeys(self.targets))

    def pending(self) -> list[tuple[str, str]]:
        return [t for t in self.targets if not self.have(t[0])]

    def pages_missing(self) -> list[str]:
        return [p for p, *_ in PAGES if not self.have(p)]

    def run(self, max_items: int | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {}
        budget = [max_items if max_items is not None else 10 ** 9]
        try:
            self.discover(budget)
            for url, adir in self.pending():
                if self.bytes() >= self.max_bytes:
                    raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
                if budget[0] <= 0:
                    out['stopped'] = f'达到 --max-items {max_items}'
                    break
                budget[0] -= 1
                self.fetch(url, f'{adir}/{local_name(url)}')
            else:
                out['finished'] = not self.pages_missing()
        except Stop as exc:
            out['stopped'], out['exit'] = str(exc), exc.code
            log.error('停止：%s', exc)
        finally:
            self.save()
            out['targets'], out['pending'] = len(self.targets), len(self.pending())
            out['errors'] = len(self.m['errors'])
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        left, miss = self.pending(), self.pages_missing()
        got = len(self.targets) - len(left)
        rec: dict[str, Any] = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
            'status': 'downloaded' if not left and not miss else 'partial', 'path': self.root.as_posix(),
            'size_bytes': self.bytes(), 'manifest_path': self.mpath.as_posix(),
            'manifest_sha256': hashlib.sha256(self.mpath.read_bytes()).hexdigest(),
            'source_url': SOURCE_URL, 'finished_at': now()}
        if left or miss:
            why = '（单素材 20GB 上限已达）' if out.get('exit') == 4 else ''
            rec['scope'] = {'items': got, 'note': f'EIA-923/860 数据页与调查表页链接共 {len(self.targets)} 个文件，已取 {got} 个，'
                                                  f'余 {len(left)} 个{why}，未取入口页 {len(miss)} 个，重跑 eia_923_860 续采。'}
        elif self.m['errors']:
            rec['scope'] = {'items': got, 'note': f'链接 {len(self.targets)} 个全部取完；另有 {len(self.m["errors"])} 个失败/软 404 已记入 manifest.errors。'}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.eia_923_860',
                                     description='EIA-923/860 续采（可续跑，熔断即停）')
    parser.add_argument('--max-items', type=int, help='本轮最多请求数（试跑用；试跑不登记）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--no-progress', action='store_true', help='不上报 downloading 进度')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    from ..codehub import CodeHubSkillDep
    crawler = EiaCrawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes, progress=not args.no_progress)
    out = crawler.run(args.max_items)
    if out.get('exit') in (2, 3):
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out['exit']
    if args.max_items is None:
        out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get('finished') or 'max-items' in str(out.get('stopped')) else out.get('exit', 1)


if __name__ == '__main__':
    raise SystemExit(main())
