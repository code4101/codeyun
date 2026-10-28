"""数英（digitaling.com）项目库补历史爬虫。

列表走站点自己的 ``POST /api/projectList``（``totalpage``/``totalize`` 即总页数/总项目数），
翻页进度存 ``SiteLedger.save_source_state('projects/all')``：已整页处理完的页号，续跑从下一页开始。
已知 ID 的整页照常翻过去（补历史），但 ``is_done`` 的项目页不再请求。

每个项目：``data/projects/<ID>.html`` 原样、``article_con`` 正文图片落 ``data/images/<ID>/``、
``data/projects/<ID>.local.html`` 把这些 img 改成本地相对路径。全部成功才 ``mark_done``，
否则 ``mark_error`` 下次重试；图片 404/410 视为源站已失效，记进 ``<ID>.missing.json`` 不阻塞。

节奏像真人：串行；站点页面请求间隔随机 8–20 秒，每 30–60 个请求长停 2–5 分钟；CDN 图片间隔
0.5–2 秒。403/412/429/“访问过于频繁”立即停并通过 ``site_guard.trip`` 熔断；验证码页立即停、不熔断。
进度按 ``progress.ProgressReporter``（10 分钟或 1GB）上报 ``downloading``（``scope.note`` 为“已下 N/总数 个项目”）；
列表与失败重试全部走完后写包根 ``manifest.json`` 并登记 ``downloaded``。

``uv run python -m backend.core.skilldep_materials.sites.digitaling [--max-items N]``
中断后重跑同一命令即续。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import requests
from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..ledger import SiteLedger, atomic_write_bytes
from ..progress import ProgressReporter, bytes_on_disk
from ..site_guard import assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-fda5c8c21053'
PACKAGE_DIR = Path(r'F:\data\m2610skilldep\市场营销\营销策划与 Campaign\数英项目库_sd-fda5c8c21053')
SITE = 'digitaling.com'
LIST_KEY = 'projects/all'
BASE = 'https://www.digitaling.com'
LIST_URL = f'{BASE}/projects'
API_URL = f'{BASE}/api/projectList'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Chrome/130.0.0.0 Safari/537.36')
PAGE_GAP = (8.0, 20.0)
IMAGE_GAP = (0.5, 2.0)
LONG_PAUSE_EVERY = (30, 60)
LONG_PAUSE = (120.0, 300.0)
CAPTCHA_MARKS = ('geetest', 'captcha', '滑动验证', '安全验证', '人机验证', '请完成验证')
PLACEHOLDER = '/images/common/loadimg.gif'
NET_RETRY_WAITS = (30, 60, 120, 300, None)
DEFAULT_TOTAL_ITEMS = 29176
# Denominator set on CodeHub for this material (CodeHub/user decision); re-sent so a PUT keeps it.
TOTAL_BYTES = 250 * 1024 ** 3

log = logging.getLogger('digitaling')


class Stop(RuntimeError):
    """Throttle or captcha: stop the whole run, no retry."""


def project_url(pid: str) -> str:
    return f'{BASE}/projects/{pid}.html'


def captcha_reason(status: int, body: bytes) -> str | None:
    head = body[:200000].decode('utf-8', errors='ignore')
    if 'article_con' in head:
        return None
    hit = next((m for m in CAPTCHA_MARKS if m in head.lower()), None)
    return f'验证码页（{hit}）' if hit and status == 200 else None


def article_images(html: str) -> tuple[list[tuple[Any, str]], Any]:
    """(img tag, absolute url) pairs of ``#article_con`` body images, plus the parsed soup."""
    soup = BeautifulSoup(html, 'lxml')
    return _images_in(soup), soup


def _images_in(soup) -> list[tuple[Any, str]]:
    con = soup.find(id='article_con') or soup.find(class_='article_con')
    out = []
    for img in (con.find_all('img') if con else []):
        src = (img.get('data-original') or img.get('src') or '').strip()
        if src.startswith('//'):
            src = 'https:' + src
        if not src.startswith('http') or src.endswith(PLACEHOLDER):
            continue
        out.append((img, src))
    return out


def image_name(index: int, url: str) -> str:
    name = re.sub(r'[^A-Za-z0-9._-]', '_', url.split('?')[0].rsplit('/', 1)[-1])[-80:] or 'img'
    return f'{index:03d}_{name}'


class DigitalingCrawler:
    def __init__(self, *, package_dir: Path = PACKAGE_DIR, ledger: SiteLedger | None = None, registry=None,
                 sleep: Callable[[float], Any] = time.sleep, rand: Callable[[float, float], float] = random.uniform,
                 use_proxy: bool = True):
        self.pkg = Path(package_dir)
        self.projects_dir = self.pkg / 'data' / 'projects'
        self.images_dir = self.pkg / 'data' / 'images'
        self.ledger = ledger or SiteLedger(SITE)
        self.registry = registry
        self.sleep, self.rand = sleep, rand
        self.session = requests.Session()
        self.session.trust_env = use_proxy
        self.session.headers.update({'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9'})
        self._since_pause = 0
        self._pause_at = random.randint(*LONG_PAUSE_EVERY)
        self._last = 0.0
        self.added_bytes = 0
        self.stats = {'done': 0, 'skipped': 0, 'error': 0, 'images': 0}
        self.reporter = None
        self.total_items = DEFAULT_TOTAL_ITEMS

    # ---- pacing / guarded requests -----------------------------------------
    def _pace(self, gap: tuple[float, float]) -> None:
        wait = self.rand(*gap) - (time.monotonic() - self._last)
        if gap is PAGE_GAP:
            self._since_pause += 1
            if self._since_pause >= self._pause_at:
                wait = self.rand(*LONG_PAUSE)
                log.info('长停 %.0f 秒', wait)
                self._since_pause, self._pause_at = 0, random.randint(*LONG_PAUSE_EVERY)
        if wait > 0:
            self.sleep(wait)
        self._last = time.monotonic()

    def _get(self, method: str, url: str, *, gap=PAGE_GAP, expect_body: bool = True, **kw) -> requests.Response:
        self._pace(gap)
        for wait in NET_RETRY_WAITS:
            try:
                resp = self.session.request(method, url, timeout=60, **kw)
                break
            except (requests.ConnectionError, requests.Timeout) as exc:  # network/TLS blip, not a throttle
                if wait is None:
                    raise
                log.warning('网络错误，%d 秒后重试：%s', wait, exc)
                self.sleep(wait)
        body = resp.content
        if reason := throttle_reason(resp.status_code, body, expect_body=expect_body):
            if self.registry is not None:
                log.warning('熔断上报 %s', trip(self.registry, url, reason))
            raise Stop(f'{reason}：{url}')
        if gap is PAGE_GAP and (reason := captcha_reason(resp.status_code, body)):
            raise Stop(f'{reason}：{url}')
        return resp

    # ---- list ----------------------------------------------------------------
    def stamp(self) -> str:
        html = self._get('GET', LIST_URL).text
        m = re.search(r'data-type="projects/all"[^>]*data-stamp="(\d+)"', html)
        return m.group(1) if m else ''

    def list_page(self, page: int, stamp: str) -> dict[str, Any]:
        resp = self._get('POST', API_URL, data={'page': page, 'type': LIST_KEY, 'indu': 0, 'stamp': stamp},
                         headers={'X-Requested-With': 'XMLHttpRequest', 'Referer': LIST_URL})
        resp.raise_for_status()
        data = resp.json()
        if str(data.get('isSuccess')) != '1':
            raise RuntimeError(f'列表第 {page} 页 isSuccess={data.get("isSuccess")}')
        return data

    # ---- one project -----------------------------------------------------------
    def fetch_project(self, pid: str) -> dict[str, Any]:
        url = project_url(pid)
        resp = self._get('GET', url, headers={'Referer': LIST_URL})
        resp.raise_for_status()
        raw = resp.content
        html_path = atomic_write_bytes(self.projects_dir / f'{pid}.html', raw)
        images, soup = article_images(resp.text)
        missing, size = [], len(raw)
        img_dir = self.images_dir / pid
        for i, (img, src) in enumerate(images, 1):
            name = image_name(i, src)
            target = img_dir / name
            if not (target.exists() and target.stat().st_size > 0):
                r = self._get('GET', src, gap=IMAGE_GAP, headers={'Referer': url})
                if r.status_code in (404, 410):
                    missing.append({'url': src, 'status': r.status_code})
                    continue
                r.raise_for_status()
                if not r.content:
                    raise RuntimeError(f'图片为空：{src}')
                atomic_write_bytes(target, r.content)
                self.added_bytes += len(r.content)
                self.stats['images'] += 1
            size += target.stat().st_size
            img['src'] = f'../images/{pid}/{name}'
            if img.get('data-original'):
                img['data-original'] = img['src']
        local = atomic_write_bytes(self.projects_dir / f'{pid}.local.html', str(soup).encode('utf-8'))
        if missing:
            atomic_write_bytes(self.projects_dir / f'{pid}.missing.json',
                               json.dumps(missing, ensure_ascii=False, indent=1).encode('utf-8'))
        self.added_bytes += len(raw) + local.stat().st_size
        return {'id': pid, 'html_bytes': len(raw), 'images': len(images) - len(missing),
                'image_bytes': size - len(raw), 'missing_images': len(missing), 'path': str(html_path)}

    def process(self, pid: str) -> dict[str, Any] | None:
        if self.ledger.reusable_path(pid):
            self.stats['skipped'] += 1
            return None
        try:
            info = self.fetch_project(pid)
        except Stop:
            raise
        except Exception as exc:  # noqa: BLE001 - recorded, retried next run
            self.ledger.mark_error(pid, f'{type(exc).__name__}: {exc}')
            self.stats['error'] += 1
            log.warning('项目 %s 失败：%s', pid, exc)
            return {'id': pid, 'error': str(exc)[:300]}
        self.ledger.mark_done(pid, info['path'], material_id=MATERIAL_ID, url=project_url(pid))
        self.stats['done'] += 1
        log.info('项目 %s 完成：html %d B，图片 %d 张 %d B', pid, info['html_bytes'], info['images'], info['image_bytes'])
        if self.reporter:
            self.reporter.update(self.added_bytes)
        return info

    # ---- progress / final record ---------------------------------------------
    def done_count(self) -> int:
        with self.ledger.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM items WHERE site = ? AND status = 'done'",
                                (self.ledger.site,)).fetchone()[0]

    def progress_scope(self) -> dict[str, Any]:
        n = self.done_count()
        return {'items': n, 'note': f'已下 {n}/{self.total_items} 个项目'}

    def report_now(self) -> dict[str, Any]:
        from ..progress import report_downloading

        return report_downloading(self.registry, MATERIAL_ID, self.pkg, source_url=LIST_URL, total_bytes=TOTAL_BYTES,
                                  scope=self.progress_scope())

    def finalize(self) -> dict[str, Any]:
        """Write ``manifest.json`` over the package and register ``downloaded``."""
        files = []
        for path in sorted(self.pkg.rglob('*')):
            if path.is_file() and path.name not in ('manifest.json', 'manifest.json.tmp'):
                files.append({'path': path.relative_to(self.pkg).as_posix(), 'size_bytes': path.stat().st_size})
        size = sum(f['size_bytes'] for f in files)
        manifest = {'material_id': MATERIAL_ID, 'source_url': LIST_URL, 'items': self.done_count(),
                    'total_items': self.total_items, 'file_count': len(files), 'payload_bytes': size,
                    'generated_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'files': files}
        man_path = atomic_write_bytes(self.pkg / 'manifest.json',
                                      json.dumps(manifest, ensure_ascii=False, indent=1).encode('utf-8'))
        man_sha = hashlib.sha256(man_path.read_bytes()).hexdigest()
        record = {'device_id': self.registry.device_id, 'device_name': self.registry.device_name,
                  'status': 'downloaded', 'availability': 'windows_local', 'path': self.pkg.as_posix(),
                  'size_bytes': size, 'manifest_path': man_path.as_posix(), 'manifest_sha256': man_sha,
                  'source_url': LIST_URL, 'scope': {'items': manifest['items'],
                                                    'note': f"已下 {manifest['items']}/{self.total_items} 个项目"},
                  'finished_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
        return register_and_verify(self.registry, MATERIAL_ID, record)

    # ---- run -----------------------------------------------------------------
    def run(self, max_items: int | None = None) -> dict[str, Any]:
        if self.registry is not None:
            assert_open(self.registry, LIST_URL)
            self.reporter = ProgressReporter(self.registry, MATERIAL_ID, self.pkg, source_url=LIST_URL,
                                             total_bytes=TOTAL_BYTES, baseline_bytes=bytes_on_disk(self.pkg), announce=True,
                                             scope=self.progress_scope)
        results: list[dict[str, Any]] = []
        state = self.ledger.source_state(LIST_KEY) or {}
        page = int(state.get('page') or 0) + 1
        out: dict[str, Any] = {'results': results, 'stats': self.stats}
        try:
            stamp = self.stamp()
            total_pages = state.get('total_pages')
            while total_pages is None or page <= total_pages:
                data = self.list_page(page, stamp)
                total_pages = int(data['totalpage'])
                self.total_items = int(data['totalize']) or self.total_items
                out.update(total_pages=total_pages, total_items=self.total_items)
                ids = [str(c['proId']) for c in data.get('content') or [] if c.get('proId')]
                self.ledger.upsert_discovered([(i, project_url(i)) for i in ids], material_id=MATERIAL_ID)
                log.info('列表第 %d/%d 页：%d 项（共 %s 项）', page, total_pages, len(ids), data['totalize'])
                for pid in ids:
                    if max_items is not None and self.stats['done'] + self.stats['error'] >= max_items:
                        out['stopped'] = f'达到 --max-items {max_items}'
                        return out
                    if info := self.process(pid):
                        results.append(info)
                self.ledger.save_source_state(LIST_KEY, page=page, total_pages=total_pages)
                page += 1
            # One pass over earlier failures once the listing is exhausted.
            for row in self.ledger.pending():
                if row['attempts'] < 5 and (info := self.process(row['remote_id'])):
                    results.append(info)
            out['finished'] = True
            if self.registry is not None:
                if self.reporter:
                    self.reporter.close()
                out['final_register'] = self.finalize()
        except Stop as exc:
            out['stopped'] = f'熔断停止：{exc}'
            log.error('熔断停止：%s', exc)
        finally:
            out['page'] = page
            log.info('本轮结束：%s', json.dumps(self.stats, ensure_ascii=False))
        return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.digitaling',
                                     description='数英项目库补历史（可续跑，熔断即停）')
    parser.add_argument('--max-items', type=int, help='本轮最多下载的新项目数（试跑用）')
    parser.add_argument('--package-dir', type=Path, default=PACKAGE_DIR)
    parser.add_argument('--log', type=Path, help='日志文件（默认只输出到终端）')
    parser.add_argument('--no-proxy', action='store_true', help='直连，忽略系统代理（本地代理偶发 TLS EOF 时用）')
    parser.add_argument('--no-report', action='store_true', help='不连 CodeHub（不查熔断、不上报进度）')
    parser.add_argument('--report-now', action='store_true', help='只立即上报一次 downloading 进度后退出')
    args = parser.parse_args(argv)
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if args.log:
        args.log.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(args.log, encoding='utf-8'))
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s', handlers=handlers)
    registry = None
    if not args.no_report:
        from ..codehub import CodeHubSkillDep
        registry = CodeHubSkillDep()
    if args.report_now:
        out = DigitalingCrawler(package_dir=args.package_dir, registry=registry).report_now()
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0 if out.get('reported') else 1
    out = DigitalingCrawler(package_dir=args.package_dir, registry=registry, use_proxy=not args.no_proxy).run(args.max_items)
    out['results'] = out['results'][-20:]
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get('finished') or 'max-items' in str(out.get('stopped')) else 1


if __name__ == '__main__':
    raise SystemExit(main())
