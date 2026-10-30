"""贸仲 规则与指引、案例选编（sd-744b227bb5b3）续采爬虫。

首轮（old-materials-cc/scripts/sd-744b227bb5b3.py）只取了 2 份 PDF 样本；本模块续采
https://www.cietac.org/category/caijueshuxuanbian 下 8 个分类页（年度报告、仲裁与法律、CISG、
股权转让案例、一带一路国别研究、中国企业走出去、最高院指导性案例、地方法院典型案例 等）
里所有文章的 PDF 附件。分类页若是分页列表（var newsPage），按页翻；若是单篇文章页（含 iframe），
直接取其 PDF。PDF URL 从 pdf.js viewer 的 file= 参数抽出并去重，首轮已取的 URL 跳过。

全站串行，每次请求间隔 10–20 秒。403/412/429/限流文案立即 site_guard.trip 熔断并停（退出码 2）；
验证码页停且不熔断（退出码 3）；单素材 20GB 达到即停（退出码 4）；连续网络/5xx 失败停（退出码 5）。
试跑：环境变量 SKILLDEP_RESUME_TRIAL 与 SKILLDEP_RESUME_TRIAL_DIR 时只发不超过该数量的请求，
产出写进试跑目录，不登记。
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
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

try:
    import truststore
    truststore.inject_into_ssl()
except Exception:  # noqa: BLE001
    pass

from ..acquire import register_and_verify
from ..page_set import CAPTCHA_TEXTS
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-744b227bb5b3'
SITE = 'https://www.cietac.org/'
OUT = Path('F:/CodeYun/materials/m2610skilldependency/staging/small-insurance-cietac-20261021/sd-744b227bb5b3')
# 首轮 manifest 列出的 8 个分类页
CATEGORIES = [89, 92, 2726, 91, 90, 2904, 2727, 2917]
GAP = (10.0, 20.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36'
TRIAL_PDFS = 2
log = logging.getLogger('sd_744b227bb5b3')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def sha_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def extract_pdfs(html: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for m in re.finditer(r'viewer\.html\?file=([^"\\]+)', html):
        raw = urllib.parse.unquote(m.group(1))
        if not raw.startswith('/'):
            raw = '/' + raw
        url = urllib.parse.urljoin(SITE, raw)
        if url not in seen:
            seen.add(url)
            out.append(url)
    return out


def first_round_urls() -> set[str]:
    urls: set[str] = set()
    state_path = OUT / 'state.json'
    if state_path.is_file():
        try:
            st = json.loads(state_path.read_text(encoding='utf-8'))
        except Exception:  # noqa: BLE001
            st = {}
        for part in (st.get('parts') or {}).values():
            if part.get('verified') and part.get('url'):
                urls.add(part['url'])
    # 兜底：首轮两个已核验 PDF
    urls.add('https://www.cietac.org/sfs/cms/26cf1034b4c00f7e6d0acda85ca4e7c4.pdf')
    urls.add('https://www.cietac.org/sfs/cms/dbc944c50352176817dc025621b41742.pdf')
    return urls


class Crawler:
    def __init__(self, registry, *, out: Path, max_bytes: int = MAX_BYTES,
                 max_requests: int | None = None, trial: bool = False):
        self.reg = registry
        self.out = Path(out)
        self.max_bytes = max_bytes
        self.max_requests = max_requests
        self.trial = trial
        self.root = self.out if trial else self.out / 'resume'
        self.state_path = self.root / 'state.json'
        self.st: dict[str, Any] = {}
        if self.state_path.is_file():
            try:
                self.st = json.loads(self.state_path.read_text(encoding='utf-8'))
            except Exception:  # noqa: BLE001
                self.st = {}
        self.cats: dict[str, Any] = self.st.setdefault('categories', {})
        self.pdfs: dict[str, Any] = self.st.setdefault('pdfs', {})
        self.known: set[str] = set(self.st.get('known') or []) | first_round_urls()
        self.st['known'] = sorted(self.known)
        self.session = requests.Session()
        self.session.headers['User-Agent'] = UA
        self.last = 0.0
        self.n = 0
        assert_open(registry, SITE)

    # ---- bookkeeping -------------------------------------------------------
    def save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.st['updated'] = now()
        tmp = self.state_path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.st, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, self.state_path)

    def write(self, path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + '.part')
        part.write_bytes(data)
        os.replace(part, path)

    def used(self) -> int:
        return sum(p.stat().st_size for p in self.root.rglob('*')
                   if p.is_file() and not p.name.endswith('.part'))

    # ---- network -----------------------------------------------------------
    def get(self, url: str) -> requests.Response:
        if self.max_requests is not None and self.n >= self.max_requests:
            raise Stop(f'达到请求数上限 {self.max_requests}', 0)
        last_exc: Exception | None = None
        for attempt in range(4):
            if (d := self.last + random.uniform(*GAP) - time.time()) > 0:
                time.sleep(d)
            self.n += 1
            try:
                r = self.session.get(url, timeout=(30, 120))
            except requests.RequestException as exc:
                last_exc = exc
                self.last = time.time()
                time.sleep(random.uniform(60, 180))
                continue
            self.last = time.time()
            if reason := throttle_reason(r.status_code, r.content):
                raise Stop(f'限流熔断 {reason}: {url} {trip(self.reg, url, reason)}', 2)
            if r.status_code >= 500:
                time.sleep(random.uniform(60, 180))
                continue
            low = r.content[:65536].decode('utf-8', 'ignore').lower()
            if any(t.lower() in low for t in CAPTCHA_TEXTS) and 'viewer.html' not in low and 'newspage' not in low:
                raise Stop(f'验证码页，停止且不绕过：{url}', 3)
            return r
        raise Stop(f'网络/5xx 连续失败 {url}: {last_exc}', 5)

    # ---- crawl -------------------------------------------------------------
    def scan_category(self, cid: int) -> None:
        c = self.cats.setdefault(str(cid), {'next_page': 1, 'total_pages': None, 'done': False})
        first_cat = (cid == CATEGORIES[0])
        if self.trial and not first_cat:
            return
        while not c.get('done'):
            page = c['next_page']
            url = f'{SITE}categories/{cid}/articles?page={page}'
            r = self.get(url)
            if r.status_code != 200:
                raise Stop(f'列表页 HTTP {r.status_code}: {cid} p{page}', 5)
            html = r.content.decode('utf-8', 'replace')
            m = re.search(r'var newsPage = (\{.*?\});', html, re.S)
            if m:
                try:
                    d = json.loads(m.group(1))
                except json.JSONDecodeError as exc:
                    raise Stop(f'列表 JSON 解析失败：{cid} p{page}: {exc}', 5)
                tp = d.get('totalPages') or 1
                c['total_pages'] = tp
                self.write(self.root / 'catalog' / f'{cid}-{page}.html', r.content)
                for item in d.get('content', []) or []:
                    art_id = item.get('id')
                    title = item.get('title') or ''
                    content = item.get('content') or ''
                    pdf_urls = extract_pdfs(content)
                    if not pdf_urls and art_id is not None:
                        ar = self.get(f'{SITE}articles/{art_id}')
                        if ar.status_code == 200:
                            self.write(self.root / 'articles' / f'{art_id}.html', ar.content)
                            pdf_urls = extract_pdfs(ar.text)
                    for pu in pdf_urls:
                        if pu in self.known:
                            continue
                        self.pdfs.setdefault(pu, {'article_id': art_id, 'title': title, 'outcome': 'pending'})
                c['next_page'] = page + 1
                if page >= tp:
                    c['done'] = True
                self.save()
                if self.trial:
                    return
            else:
                # 分类页本身就是文章页
                pdf_urls = extract_pdfs(html)
                self.write(self.root / 'catalog' / f'{cid}.html', r.content)
                for pu in pdf_urls:
                    if pu in self.known:
                        continue
                    self.pdfs.setdefault(pu, {'article_id': f'cat{cid}', 'title': f'category {cid}', 'outcome': 'pending'})
                c['done'] = True
                self.save()
                if self.trial:
                    return

    def download_pending(self) -> None:
        downloaded_this_run = 0
        for url, info in list(self.pdfs.items()):
            if info.get('outcome') == 'downloaded':
                continue
            if self.used() >= self.max_bytes:
                raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
            if self.trial and downloaded_this_run >= TRIAL_PDFS:
                return
            r = self.get(url)
            if r.status_code != 200:
                info.update(outcome='failed', status=r.status_code, at=now())
                self.save()
                continue
            data = r.content
            if self.used() + len(data) > self.max_bytes:
                raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
            name = url.rsplit('/', 1)[-1] or 'file.pdf'
            rel = f'files/{info.get("article_id")}_{name}'
            # avoid path collisions
            if (self.root / rel).exists():
                stem, dot, ext = name.rpartition('.')
                rel = f'files/{info.get("article_id")}_{stem}_{sha_of(data)[:8]}{dot}{ext}'
            self.write(self.root / rel, data)
            info.update(outcome='downloaded', path=rel, bytes=len(data), sha256=sha_of(data), at=now())
            self.save()
            downloaded_this_run += 1

    def pending(self) -> list[str]:
        return [u for u, v in self.pdfs.items() if v.get('outcome') not in ('downloaded', 'failed')]

    def scanning_left(self) -> bool:
        return any(not self.cats.get(str(cid), {}).get('done') for cid in CATEGORIES)

    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            if self.trial:
                self.scan_category(CATEGORIES[0])
                self.download_pending()
            else:
                for cid in CATEGORIES:
                    self.scan_category(cid)
                self.download_pending()
            out['finished'] = (not self.scanning_left()) and not self.pending()
        except Stop as exc:
            out['stopped'], out['exit'] = str(exc), exc.code
            log.error('停止：%s', exc)
        finally:
            self.save()
            out['requests'], out['pending'] = self.n, len(self.pending())
        return out

    # ---- register ----------------------------------------------------------
    def manifest(self) -> Path:
        files = {}
        for x in sorted(self.root.rglob('*')):
            if x.is_file() and not x.name.endswith('.part'):
                files[x.relative_to(self.root).as_posix()] = {'size': x.stat().st_size, 'sha256': sha_of(x.read_bytes())}
        mp = self.root / 'download-manifest.json'
        mp.write_text(json.dumps({'material_id': MATERIAL_ID, 'at': now(), 'root': self.out.as_posix(),
                                  'files': files}, ensure_ascii=False, indent=1), encoding='utf-8')
        return mp

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        got = [v for v in self.pdfs.values() if v.get('outcome') == 'downloaded']
        scanned = {cid: self.cats.get(str(cid), {}).get('total_pages') for cid in CATEGORIES
                   if self.cats.get(str(cid), {}).get('done')}
        mp = self.manifest()
        total_discovered = len(self.pdfs) + len(self.known)
        why = '（单素材 20GB 上限已达）' if out.get('exit') == 4 else ''
        if out.get('exit') in (2, 3, 5):
            why = out.get('stopped', '')
        complete = (out.get('finished') and not self.pending()
                    and not self.scanning_left() and len(got) == len(self.pdfs) and len(self.pdfs) > 0)
        status = 'downloaded' if complete else 'partial'
        note = (f'贸仲案例选编：首轮 2 份 + 续采 {len(got)} 份 PDF；已扫描分类 {len(scanned)} 个'
                f'（页数 {scanned}），发现 PDF {len(self.pdfs)} 份，首轮已取 {len(self.known)} 份，'
                f'待取 {len(self.pending())} 份{why}。')
        rec: dict[str, Any] = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
            'status': status, 'path': self.out.as_posix(), 'size_bytes': self.used() + sum(
                # include first-round? keep local resume bytes only
                0 for _ in []),
            'manifest_path': mp.as_posix(), 'manifest_sha256': sha_of(mp.read_bytes()),
            'source_url': SITE + 'category/caijueshuxuanbian',
            'finished_at': now(), 'scope': {'items': len(self.known) + len(got), 'total': total_discovered,
                                            'note': note[-2000:]}}
        # fix size_bytes: actual bytes under root
        rec['size_bytes'] = sum(p.stat().st_size for p in self.root.rglob('*') if p.is_file() and not p.name.endswith('.part'))
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.sd_744b227bb5b3',
                                  description='贸仲 规则与指引、案例选编续采（可续跑，熔断即停）')
    ap.add_argument('--max-requests', type=int, help='本轮最多 HTTP 请求数（试跑用；不登记）')
    ap.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    ap.add_argument('--out', type=Path, default=OUT)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    trial_n, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    trial = bool(trial_n and trial_dir)
    from ..codehub import CodeHubSkillDep
    crawler = Crawler(CodeHubSkillDep(), out=Path(trial_dir) if trial else args.out,
                     max_bytes=args.max_bytes,
                     max_requests=int(trial_n) if trial else args.max_requests, trial=trial)
    out = crawler.run()
    if out.get('exit') in (2, 3, 5):
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out['exit']
    if not trial and args.max_requests is None:
        out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get('finished') or out.get('exit') == 0 or trial else out.get('exit', 1)


if __name__ == '__main__':
    raise SystemExit(main())
