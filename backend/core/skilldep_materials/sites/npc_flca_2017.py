"""中国人大网 法律草案征求意见（sd-2c2bad240016）2017 年以后草案全文续采爬虫。

首轮（``crawl-state.json``，key 为 URL）取了征求意见平台清单 + 旧栏目 c1481 的 156 篇（2007–2016 年前后）。
2017 年以后的草案正文，平台在征求期后不再公开，旧栏目也停更；人大网“法律文件”栏目
``/npc/c2/c12435/c12488/``（约 50 页列表，2012–今）持续发布草案文本、草案说明和宪法和法律委员会审议结果/修改意见报告全文页，
本模块只续这部分：列表里日期 ≥ 2017-01-01 且标题含“草案/审议稿”或形如“关于《…》的说明”的条目（已公布的法律文本、主席令不取）。

流程：``index.html``、``index_1.html`` … 逐页取列表（落 ``falvwenjian/list/``），再取每篇全文页（落 ``falvwenjian/articles/``）
及页内 pdf/doc/docx/xls/xlsx/wps/zip/rar 附件和本站图片（落同名 ``_files/``）。请求间隔沿用首轮 10–14 秒，502 等网关抖动按首轮方式
等待重试；进度写回同一个 ``crawl-state.json``，已有且大小吻合的跳过，故中断后重跑同一命令即续。

403/412/429/限流文案立即 ``site_guard.trip`` 熔断并停（退出码 2）；验证码页停且不熔断（退出码 3）；单素材上限 20GB（``--max-bytes``，
退出码 4）。列表走完且无缺口登记 ``downloaded``，否则 ``partial`` + ``scope.note`` 写明余量，并读回。

``uv run python -m backend.core.skilldep_materials.sites.npc_flca_2017 [--max-items N]``（``--max-items`` 试跑不登记）。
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
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..page_set import CAPTCHA_TEXTS
from ..progress import ProgressReporter
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-2c2bad240016'
ROOT = Path('F:/data/m2610skilldep/法律/立法与政策研究/中国人大网 法律草案征求意见_sd-2c2bad240016/originals/sd-2c2bad240016')
SOURCE_URL = 'http://www.npc.gov.cn/flcaw/'
LIST_BASE = 'http://www.npc.gov.cn/npc/c2/c12435/c12488/'
SINCE = '2017-01-01'
MAX_LIST_PAGES = 120  # 当前约 50 页；留余量，遇 404/空页即停
WANTED = re.compile(r'草案|审议稿|^关于《.+》的说明$')
ATT = ('.pdf', '.doc', '.docx', '.xls', '.xlsx', '.wps', '.zip', '.rar')
IMG = ('.jpg', '.jpeg', '.png', '.gif', '.bmp')
GAP = (10.0, 14.0)  # 首轮 dl3crawl 默认间隔，按主机各自计时
GB = 1024 ** 3
MAX_BYTES = 20 * GB
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Chrome/130.0.0.0 Safari/537.36')
GATEWAY_WAITS = (45, 90, 135)  # 首轮 RetryCrawler：45s×n，最多重试 3 次
NET_WAITS = (30, 60, 120)

log = logging.getLogger('npc_flca_2017')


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


def parse_list(html: bytes, page_url: str) -> list[dict[str, str]]:
    """Rows ``{url, title, date}`` of one 法律文件 list page."""
    out = []
    for li in BeautifulSoup(html, 'html.parser').find_all('li'):
        a, sp = li.find('a', href=True), li.find('span')
        if not a or not sp or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', sp.get_text(strip=True)):
            continue
        url = urljoin(page_url, a['href'])
        if re.search(r'/t\d{8}_\d+\.html$', url):
            out.append({'url': url, 'title': a.get_text(strip=True), 'date': sp.get_text(strip=True)})
    return out


def wanted(row: dict[str, str]) -> bool:
    return row['date'] >= SINCE and bool(WANTED.search(row['title']))


def article_files(html: bytes, page_url: str) -> list[str]:
    """Attachment / image URLs inside the article body."""
    s = BeautifulSoup(html, 'html.parser')
    body = s.select_one('#Zoom') or s.select_one('.TRS_Editor') or s.body
    urls = []
    for a in body.find_all('a', href=True):
        u = urljoin(page_url, a['href'])
        if urlsplit(u).path.lower().endswith(ATT):
            urls.append(u)
    for im in body.find_all('img', src=True):
        u = urljoin(page_url, im['src'])
        if urlsplit(u).path.lower().endswith(IMG) and urlsplit(u).netloc.endswith('npc.gov.cn'):
            urls.append(u)
    return list(dict.fromkeys(urls))


class NpcFlcaCrawler:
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
        self.stats = {'articles': 0, 'failed': 0, 'files': 0}
        assert_open(registry, SOURCE_URL)
        self.reporter = ProgressReporter(registry, MATERIAL_ID, self.root, source_url=SOURCE_URL,
                                         baseline_bytes=self.bytes(), announce=True,
                                         scope=self.progress_scope) if progress else None

    # ---- bookkeeping -------------------------------------------------------
    def bytes(self) -> int:
        return sum(e['size_bytes'] for e in self.state['files'].values())

    def new_articles(self) -> int:
        return sum(1 for e in self.state['files'].values() if e['path'].startswith('falvwenjian/articles/') and e['path'].endswith('.html'))

    def progress_scope(self) -> dict[str, Any]:
        return {'items': 156 + self.new_articles(), 'note': f'旧栏目 156 篇 + 法律文件栏目 2017 年后全文页续采中（已取 {self.new_articles()} 篇）'}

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

    def request(self, url: str) -> requests.Response | None:
        """Polite GET; None = skipped URL (4xx/neterr), raises ``Stop`` on throttle/captcha."""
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
                    resp = self.http.get(url, timeout=90)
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

    def fetch(self, url: str, rel: str, **meta: Any) -> dict[str, Any] | None:
        """Fetch ``url`` to ``rel`` (skipped when already stored with matching size)."""
        if e := self.have(url):
            return e
        if self.bytes() >= self.max_bytes:
            raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
        resp = self.request(url)
        if resp is None:
            return None
        body = resp.content
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + '.part')
        part.write_bytes(body)
        os.replace(part, path)
        e = {'path': rel, 'source_url': url, 'final_url': resp.url, 'size_bytes': len(body),
             'sha256': hashlib.sha256(body).hexdigest(), 'content_type': resp.headers.get('Content-Type', ''),
             'fetched_at': now(), **meta}
        self.state['files'][url] = e
        self.state['skipped'].pop(url, None)
        self.added += len(body)
        if len(self.state['files']) % 20 == 0:
            self.save()
        if self.reporter:
            self.reporter.update(self.added)
        return e

    # ---- list --------------------------------------------------------------
    def list_rows(self, page: int) -> list[dict[str, str]] | None:
        """Rows of list page ``page`` (0 = index.html); [] = past the last page, None = failed."""
        name = 'index.html' if page == 0 else f'index_{page}.html'
        url = LIST_BASE + name
        self.state['files'].pop(url, None)  # 列表随新发布而变，每轮重取；文章与附件按 URL 跳过
        e = self.fetch(url, f'falvwenjian/list/{name}')
        if not e:
            return [] if self.state['skipped'].get(url) == 'HTTP 404' else None
        return parse_list((self.root / e['path']).read_bytes(), url)

    # ---- one article -------------------------------------------------------
    def fetch_article(self, row: dict[str, str]) -> bool:
        m = re.search(r't(\d{8})_(\d+)\.html$', row['url'])
        stem = f"falvwenjian/articles/{m.group(1)}_{m.group(2)}_{safe_name(row['title'], 60)}"
        e = self.fetch(row['url'], stem + '.html', title=row['title'], date=row['date'])
        if not e:
            return False
        for j, xu in enumerate(article_files((self.root / e['path']).read_bytes(), row['url'])):
            if self.fetch(xu, f'{stem}_files/{j:02d}_{safe_name(Path(urlsplit(xu).path).name, 80)}', page=row['url']):
                self.stats['files'] += 1
        return True

    # ---- run / register ----------------------------------------------------
    def run(self, max_items: int | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {'matched': 0}
        seen: set[str] = set()
        try:
            for page in range(MAX_LIST_PAGES):
                rows = self.list_rows(page)
                if rows is None:
                    out['list_gap'] = out.get('list_gap', 0) + 1
                    continue
                if not rows:
                    out['list_pages'] = page
                    out['finished'] = True
                    break
                for row in rows:
                    if row['url'] in seen or not wanted(row):
                        continue
                    seen.add(row['url'])
                    out['matched'] += 1
                    if max_items is not None and self.stats['articles'] + self.stats['failed'] >= max_items:
                        out['stopped'] = f'达到 --max-items {max_items}'
                        return out
                    self.stats['articles' if self.fetch_article(row) else 'failed'] += 1
                log.info('列表第 %d 页完成：匹配 %d，新取 %d，失败 %d', page, out['matched'], self.stats['articles'], self.stats['failed'])
                self.save()
            else:
                out['stopped'] = f'列表超过 {MAX_LIST_PAGES} 页仍未到末页'
        except Stop as exc:
            out['stopped'], out['exit'] = str(exc), exc.code
            log.error('停止：%s', exc)
        finally:
            self.save()
            out['stats'] = self.stats
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        """Register ``downloaded`` (list walked, every matched article stored) or ``partial`` with the remainder."""
        matched = out.get('matched') or 0
        have_new = self.new_articles()
        missing = max(matched - have_new, 0)
        complete = bool(out.get('finished')) and not out.get('list_gap') and missing == 0 and matched > 0
        rec: dict[str, Any] = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
            'status': 'downloaded' if complete else 'partial', 'path': self.root.as_posix(), 'size_bytes': self.bytes(),
            'manifest_path': self.state_path.as_posix(),
            'manifest_sha256': hashlib.sha256(self.state_path.read_bytes()).hexdigest(),
            'source_url': SOURCE_URL, 'finished_at': now()}
        items = 156 + have_new
        base = (f'已取：征求意见平台清单 394 条 + 旧栏目 c1481 全部 156 篇草案全文页（2007–2016 年前后）+ 人大网“法律文件”栏目'
                f'（c12435/c12488）2017 年起的草案文本、草案说明、审议结果/修改意见报告全文页 {have_new}/{matched} 篇（含页内附件/图片）。')
        if complete:
            rec['scope'] = {'items': items, 'note': base + '缺：仅见于常委会公报 PDF、未在该栏目发布的草案（如个别一次审议稿）未取。'}
        else:
            why = '（单素材 20GB 上限已达）' if out.get('exit') == 4 else ''
            left = f'余 {missing} 篇' if matched else '列表未走完'
            rec['scope'] = {'items': items, 'note': base + f'续采未完：{left}{why}，重跑 npc_flca_2017 续采。'}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.npc_flca_2017',
                                     description='人大网法律文件栏目 2017 年后草案全文续采（可续跑，熔断即停）')
    parser.add_argument('--max-items', type=int, help='本轮最多处理的新文章数（试跑用；试跑不登记）')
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
    crawler = NpcFlcaCrawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes, progress=not args.no_progress)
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
