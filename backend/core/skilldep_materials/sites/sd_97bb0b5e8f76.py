"""中国基金业协会纪律处分决定书（sd-97bb0b5e8f76）续采适配器。

首轮按 ``202610`` 起的受处分机构/受处分人员两个静态列表逐页取了 1615 项中的 1612 项
（失败 0，1748685546 字节）。剩余 3 项是 202607 的受处分人员决定书：字节其实已随列表页
的关联链接落盘，但下载清单把它们记在了另一个 HTML 页名下，最终打包时不会归到对应条目。
本适配器只续这条未完成的范围：

* 读取首轮 ``evidence/list-items.json`` 与 ``evidence/download-manifest.json``；
* 逐项核对清单键、文件大小和 ``item`` 归属；已正确归位的跳过；
* 归属写错的仅在字节大小/SHA-256 核验一致时就地改归属并移到 ``originals/files/{jg,ry}/<ym>/``，
  不重复下载；确实缺失或损坏的才重新请求；
* HTML 条目页只补该页自己链接的附件，关联到独立列表条目的 PDF 不抢归属；
* 请求间隔沿用首轮 ``(10.0, 12.5)`` 秒，不调快；
* 403/412/429/限流文案调用 ``site_guard.trip`` 熔断并停；登录/付费/验证码不绕过、非零退出；
* 单素材上限 20GB（含首轮已取字节），超出在 ``scope.note`` 写明余量；
* 结束用 ``acquire.register_and_verify`` 登记 ``downloaded`` 或 ``partial`` 并读回。

验收试跑：同时设置 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与
``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时，只发不超过该数量的请求（列表第 1 页 + 最多 2 条详情），
产出写进该目录，不写正式目录，不登记 CodeHub。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import unquote, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-97bb0b5e8f76'
SOURCE_URL = 'https://www.amac.org.cn/zlgl/jlcf/scfjg/'
ROOT = Path('F:/data/m2610skilldep/金融/私募股权/中国基金业协会纪律处分决定书_sd-97bb0b5e8f76')
SECTIONS = (('受处分机构', 'https://www.amac.org.cn/zlgl/jlcf/scfjg/'),
            ('受处分人员', 'https://www.amac.org.cn/zlgl/jlcf/scfry/'))
ATT = ('.pdf', '.doc', '.docx', '.xls', '.xlsx', '.wps', '.zip', '.rar')
GAP = (10.0, 12.5)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
CHUNK = 1024 * 256
USER_AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/141.0 Safari/537.36')
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')
TRANSIENT_STATUSES = {500, 502, 503, 504}
TRANSIENT_ERRORS = (requests.Timeout, requests.ConnectionError,
                    requests.exceptions.ChunkedEncodingError)


class Stop(RuntimeError):
    """``code`` 0 = 正常收尾（试跑上限/字节上限）；1 = 失败；2 = 限流熔断；3 = 登录/验证码。"""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _wj(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


def _rj(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return default


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _clean_name(name: str) -> str:
    name = unquote(name or '')
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .')
    return name[:180] or 'item'


def list_url(base: str, page: int) -> str:
    return base if page == 0 else f'{base}index_{page}.html'


def parse_list(base: str, body: bytes) -> tuple[list[dict[str, str]], int]:
    soup = BeautifulSoup(body, 'html.parser')
    rows: list[dict[str, str]] = []
    for a in soup.find_all('a', href=True):
        href = a['href']
        if not re.match(r'^\./\d{6}/', href):
            continue
        title = a.get('title') or a.get_text(strip=True)
        title = re.sub(r'\s*\d{2}-\d{2}$', '', title.strip())
        rows.append({'url': urljoin(base, href), 'title': title, 'ym': href[2:8]})
    match = re.search(r'createPageHTML\((\d+),', body.decode('utf-8', 'ignore'))
    return rows, int(match.group(1)) if match else 1


def _section_sub(section: str | None) -> str:
    return 'ry' if section == '受处分人员' else 'jg'


def _file_links(body: bytes, base: str) -> list[str]:
    links: list[str] = []
    for a in BeautifulSoup(body, 'html.parser').find_all('a', href=True):
        url = urljoin(base, (a.get('href') or '').strip())
        if url.lower().endswith(ATT) and '/zlgl/' in url and url not in links:
            links.append(url)
    return links


class Crawler:
    def __init__(self, root: Path, *, registry=None, trial: int | None = None,
                 max_bytes: int = MAX_BYTES, session=None):
        self.root = Path(root)
        self.registry = registry
        self.trial = trial
        self.max_bytes = int(max_bytes)
        self.session = session or requests.Session()
        if session is None:
            self.session.headers.update({'User-Agent': USER_AGENT})
        self.items_path = self.root / 'evidence' / 'list-items.json'
        self.manifest_path = self.root / 'evidence' / 'download-manifest.json'
        self.items: list[dict[str, str]] = list(_rj(self.items_path, []) or [])
        self.manifest: dict[str, Any] = _rj(self.manifest_path, None) or {
            'material_id': MATERIAL_ID, 'files': {}, 'notes': []}
        self.manifest.setdefault('files', {})
        self.manifest.setdefault('notes', [])
        self.item_urls = {x.get('url') for x in self.items if x.get('url')}
        self.requests = 0
        self.last = 0.0
        self.fetched = 0
        self.reused = 0
        self.failed: list[dict[str, str]] = []
        self.stopped: str | None = None
        self.stop_code = 0

    # -- bookkeeping -------------------------------------------------------
    def bytes(self) -> int:
        return sum(int(e.get('size') or e.get('size_bytes') or 0)
                   for e in self.manifest['files'].values())

    def _save(self) -> None:
        self.manifest.update(updated_at=now(), file_count=len(self.manifest['files']), payload_bytes=self.bytes())
        _wj(self.manifest_path, self.manifest)

    def _entry_ok(self, item: dict[str, str]) -> bool:
        entry = self.manifest['files'].get(item['url'])
        if not entry:
            return False
        path = self.root / (entry.get('path') or '')
        if not (path.is_file() and path.stat().st_size == int(entry.get('size') or 0)):
            return False
        return entry.get('item') == item['url']

    def coverage(self) -> tuple[int, int, list[dict[str, str]]]:
        missing = [x for x in self.items if not self._entry_ok(x)]
        return len(self.items) - len(missing), len(self.items), missing

    # -- http --------------------------------------------------------------
    def _wait(self) -> None:
        delay = random.uniform(*GAP) - (time.time() - self.last)
        if delay > 0:
            time.sleep(delay)

    def _request(self, url: str, **kw) -> requests.Response:
        if self.trial is not None and self.requests >= self.trial:
            raise Stop(f'达到试跑请求上限 {self.trial}', 0)
        self._wait()
        self.requests += 1
        try:
            return self.session.get(url, timeout=90, allow_redirects=True, **kw)
        except TRANSIENT_ERRORS as exc:
            raise Stop(f'网络错误 {type(exc).__name__}: {exc}', 1) from exc
        finally:
            self.last = time.time()

    def _check(self, resp: requests.Response, body: bytes, *, page: bool,
               expect_body: bool | None = None) -> None:
        if expect_body is None:
            expect_body = page or resp.status_code == 200
        reason = throttle_reason(resp.status_code, body, expect_body=expect_body)
        if reason:
            if self.registry is not None:
                trip(self.registry, resp.url or '', reason)
            raise Stop(f'限流熔断 {reason}：{resp.url}', 2)
        if resp.status_code in (401, 402, 407):
            raise Stop(f'HTTP {resp.status_code}，需要登录/付费：{resp.url}', 3)
        if resp.status_code in TRANSIENT_STATUSES:
            raise Stop(f'HTTP {resp.status_code}：{resp.url}', 1)
        if resp.status_code >= 400:
            raise Stop(f'HTTP {resp.status_code}：{resp.url}', 1)
        low = body[:65536].decode('utf-8', 'ignore').lower()
        if len(body) < 20000 and any(t.lower() in low for t in CAPTCHA_TEXTS):
            raise Stop(f'页面出现验证码，停止且不绕过：{resp.url}', 3)

    def _page(self, url: str) -> tuple[requests.Response, bytes]:
        last_exc: Stop | None = None
        for attempt in range(3):
            try:
                resp = self._request(url)
            except Stop as exc:
                if exc.code != 1 or attempt >= 2 or self.trial is not None:
                    raise
                last_exc = exc
                time.sleep(30)
                continue
            body = resp.content
            try:
                self._check(resp, body, page=True)
            except Stop as exc:
                if exc.code == 1 and attempt < 2 and self.trial is None:
                    last_exc = exc
                    time.sleep(30)
                    continue
                raise
            return resp, body
        raise last_exc or Stop(f'请求失败：{url}', 1)

    def _file(self, url: str, target: Path, remaining: int) -> tuple[int, str, str, str]:
        """Stream one attachment into ``target``; returns size, sha256, final URL, content type."""
        part = target.with_name(target.name + '.part')
        try:
            for attempt in range(3):
                try:
                    resp = self._request(url, stream=True)
                except Stop as exc:
                    if exc.code != 1 or attempt >= 2 or self.trial is not None:
                        raise
                    time.sleep(30)
                    continue
                try:
                    chunks = resp.iter_content(CHUNK)
                    first = b''
                    for chunk in chunks:
                        first += chunk
                        if len(first) >= 65536 or first.startswith(b'%PDF'):
                            break
                    is_pdf = first.startswith(b'%PDF')
                    try:
                        self._check(resp, first, page=False, expect_body=not is_pdf)
                    except Stop as exc:
                        if exc.code == 1 and attempt < 2 and self.trial is None:
                            continue
                        raise
                    suffix = Path(urlsplit(url).path).suffix.lower()
                    if suffix == '.pdf' and not is_pdf:
                        raise Stop(f'不是有效 PDF：{url}', 1)
                    if suffix in ('.docx', '.xlsx', '.pptx', '.zip') and not first.startswith(b'PK'):
                        raise Stop(f'不是有效 {suffix} 文件：{url}', 1)
                    digest, size = hashlib.sha256(), 0
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with part.open('wb') as fh:
                        for chunk in _chain(first, chunks):
                            size += len(chunk)
                            if size > remaining:
                                raise Stop(f'达到单素材字节上限 {self.max_bytes}，余下未取', 0)
                            digest.update(chunk)
                            fh.write(chunk)
                    os.replace(part, target)
                    return size, digest.hexdigest(), resp.url or url, resp.headers.get('content-type', '')
                finally:
                    resp.close()
                    part.unlink(missing_ok=True)
            raise Stop(f'请求失败：{url}', 1)
        finally:
            part.unlink(missing_ok=True)

    # -- downloads ---------------------------------------------------------
    def _reuse_existing(self, item: dict[str, str], rel: str) -> bool:
        """Bytes already on disk but attributed elsewhere: verify, move to ``rel`` and re-attribute."""
        url = item['url']
        entry = self.manifest['files'].get(url)
        if not entry:
            return False
        old = self.root / (entry.get('path') or '')
        size = int(entry.get('size') or 0)
        if not (old.is_file() and old.stat().st_size == size):
            return False
        digest = entry.get('sha256')
        if digest and sha256_file(old) != digest:
            return False
        target = self.root / rel
        if old.resolve() != target.resolve():
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_file():
                if target.stat().st_size == size and (not digest or sha256_file(target) == digest):
                    old.unlink(missing_ok=True)
                else:
                    return False
            else:
                os.replace(old, target)
        entry.update(path=rel, item=url, final_url=url)
        self.reused += 1
        self._save()
        print(f'[reuse] {size} B {url} -> {rel}', flush=True)
        return True

    def _attachment(self, url: str, rel: str, item_url: str, *, reassign: bool) -> bool:
        entry = self.manifest['files'].get(url)
        if entry:
            path = self.root / (entry.get('path') or '')
            if path.is_file() and path.stat().st_size == int(entry.get('size') or 0):
                if entry.get('item') == item_url:
                    return True
                if not reassign:
                    return True
                if self._reuse_existing({'url': url}, rel):
                    return True
        remaining = self.max_bytes - self.bytes()
        if remaining <= 0:
            raise Stop('达到单素材字节上限 20GB，余下未取', 0)
        size, digest, final, ctype = self._file(url, self.root / rel, remaining)
        self.manifest['files'][url] = {
            'path': rel, 'size': size, 'sha256': digest, 'final_url': final,
            'content_type': ctype, 'fetched_at': now(), 'item': item_url,
        }
        self.fetched += 1
        self._save()
        print(f'[{self.fetched}] {size} B {url}', flush=True)
        return True

    def _download_direct(self, item: dict[str, str]) -> bool:
        sub = _section_sub(item.get('section'))
        ym = item.get('ym') or ''
        name = _clean_name(Path(urlsplit(item['url']).path).name)
        rel = f'originals/files/{sub}/{ym}/{name}'
        if self._entry_ok(item):
            return True
        if self._reuse_existing(item, rel):
            return True
        return self._attachment(item['url'], rel, item['url'], reassign=True)

    def _download_page(self, item: dict[str, str]) -> bool:
        url = item['url']
        sub = _section_sub(item.get('section'))
        ym = item.get('ym') or ''
        name = _clean_name(Path(urlsplit(url).path).name)
        rel = f'originals/pages/{sub}/{ym}/{name}'
        entry = self.manifest['files'].get(url)
        saved = self.root / (entry.get('path') or '') if entry else None
        if (saved is not None and saved.is_file()
                and saved.stat().st_size == int(entry.get('size') or 0) and entry.get('item') == url):
            body = saved.read_bytes()
        else:
            remaining = self.max_bytes - self.bytes()
            if remaining <= 0:
                self.stopped = '已达单素材 20GB 上限，余下未取'
                self.stop_code = 0
                return False
            resp, body = self._page(url)
            target = self.root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
            self.manifest['files'][url] = {
                'path': rel, 'size': len(body), 'sha256': sha256_bytes(body), 'final_url': resp.url or url,
                'content_type': resp.headers.get('content-type', ''), 'fetched_at': now(), 'item': url,
            }
            self.fetched += 1
            self._save()
            print(f'[{self.fetched}] {len(body)} B {url}', flush=True)
        for link in _file_links(body, url):
            if link in self.item_urls:  # 独立列表条目自己负责，避免再写错归属
                continue
            attachment_rel = f'originals/files/{sub}/{ym}/{_clean_name(Path(urlsplit(link).path).name)}'
            self._attachment(link, attachment_rel, url, reassign=False)
        return True

    def _crawl_listing(self) -> list[dict[str, str]]:
        rows: list[dict[str, str]] = []
        for section, base in SECTIONS:
            page, pages = 0, 1
            while page < pages:
                _, body = self._page(list_url(base, page))
                found, pages = parse_list(base, body)
                for row in found:
                    rows.append({**row, 'section': section})
                page += 1
        seen: set[str] = set()
        unique = []
        for row in rows:
            if row['url'] not in seen:
                seen.add(row['url'])
                unique.append(row)
        if unique:
            _wj(self.items_path, unique)
        return unique

    def run(self) -> None:
        if self.registry is not None:
            assert_open(self.registry, SOURCE_URL)
        if not self.items:
            try:
                self.items = self._crawl_listing()
            except Stop as exc:
                self.stopped, self.stop_code = str(exc), exc.code
                self._save()
                return
            self.item_urls = {x['url'] for x in self.items}
        for item in self.items:
            if self._entry_ok(item):
                if not item['url'].lower().endswith(ATT):
                    try:
                        self._download_page(item)
                    except Stop as exc:
                        self.stopped, self.stop_code = str(exc), exc.code
                        break
                continue
            try:
                if item['url'].lower().endswith(ATT):
                    self._download_direct(item)
                else:
                    self._download_page(item)
            except Stop as exc:
                self.stopped, self.stop_code = str(exc), exc.code
                break
            if self.stopped:
                break
        self._save()

    # -- registration ------------------------------------------------------
    def record(self) -> dict[str, Any]:
        covered, total, missing = self.coverage()
        complete = covered == total and not self.failed and not self.stopped
        note = f'决定书 {covered}/{total}'
        if self.reused:
            note += f'；{self.reused} 份首轮已落盘，本轮补正归属'
        if self.fetched:
            note += f'；本轮新取 {self.fetched} 份'
        if self.failed:
            note += f'；{len(self.failed)} 份失败（明细见本地下载清单）'
        if self.stopped:
            note += f'；停止：{self.stopped}'
        remaining = max(0, self.max_bytes - self.bytes())
        note += f'；累计 {self.bytes()} 字节，单素材上限 20GB，余量 {remaining} 字节'
        if missing:
            note += f'；未归位 {len(missing)} 份'
        return {
            'device_id': self.registry.device_id,
            'device_name': self.registry.device_name,
            'status': 'downloaded' if complete else 'partial',
            'availability': 'windows_local',
            'source_url': SOURCE_URL,
            'path': self.root.as_posix(),
            'size_bytes': self.bytes(),
            'manifest_path': self.manifest_path.as_posix(),
            'manifest_sha256': sha256_file(self.manifest_path) if self.manifest_path.is_file() else None,
            'finished_at': now(),
            'scope': {'items': covered, 'note': note[:2000]},
        }

    def register(self) -> dict[str, Any]:
        return register_and_verify(self.registry, MATERIAL_ID, self.record())

    # -- trial -------------------------------------------------------------
    def run_trial(self) -> None:
        """列表第 1 页 + 最多 2 条详情，写进试跑目录；不登记、不碰正式目录。"""
        self.root.mkdir(parents=True, exist_ok=True)
        _, base = SECTIONS[0]
        try:
            _, body = self._page(list_url(base, 0))
            list_rel = self.root / 'list' / 'scfjg-000.html'
            list_rel.parent.mkdir(parents=True, exist_ok=True)
            list_rel.write_bytes(body)
            rows, pages = parse_list(base, body)
            picked = [x for x in rows if x['url'].lower().endswith('.pdf')][:2] or rows[:2]
            written = []
            for row in picked:
                if self.trial is not None and self.requests >= self.trial:
                    break
                rel = f'files/{_clean_name(Path(urlsplit(row["url"]).path).name)}'
                target = self.root / rel
                if row['url'].lower().endswith(ATT):
                    remaining = self.max_bytes - self.bytes()
                    size, digest, final, ctype = self._file(row['url'], target, remaining)
                else:
                    resp2, body2 = self._page(row['url'])
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(body2)
                    size, digest, final, ctype = len(body2), sha256_bytes(body2), resp2.url or row['url'], \
                        resp2.headers.get('content-type', '')
                written.append({'url': row['url'], 'path': rel, 'size': size, 'sha256': digest,
                                'final_url': final, 'content_type': ctype, 'title': row.get('title')})
            _wj(self.root / 'trial-manifest.json', {
                'material_id': MATERIAL_ID, 'source_url': SOURCE_URL, 'list_url': list_url(base, 0),
                'list_pages': pages, 'requests': self.requests, 'items': written,
            })
        except Stop as exc:
            self.stopped, self.stop_code = str(exc), exc.code
            _wj(self.root / 'trial-manifest.json', {
                'material_id': MATERIAL_ID, 'source_url': SOURCE_URL,
                'requests': self.requests, 'stopped': str(exc), 'items': [],
            })


def _chain(first: bytes, rest: Iterable[bytes]):
    if first:
        yield first
    for chunk in rest:
        if chunk:
            yield chunk


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='python -m backend.core.skilldep_materials.sites.sd_97bb0b5e8f76',
        description='中国基金业协会纪律处分决定书（sd-97bb0b5e8f76）续采')
    parser.add_argument('--root', type=Path, default=ROOT, help='首轮 out_dir（默认沿用）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='单素材字节上限，默认 20GB')
    args = parser.parse_args(argv)

    trial_n, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if trial_n and trial_dir:
        crawler = Crawler(Path(trial_dir), trial=int(trial_n), max_bytes=args.max_bytes)
        crawler.run_trial()
        files = [f for f in Path(trial_dir).rglob('*') if f.is_file()]
        print(json.dumps({'trial': True, 'requests': crawler.requests, 'files': len(files),
                          'stopped': crawler.stopped}, ensure_ascii=False), flush=True)
        return crawler.stop_code

    from ..codehub import CodeHubSkillDep
    try:
        registry = CodeHubSkillDep()
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({'error': f'CodeHub 连接失败：{type(exc).__name__}: {exc}'}, ensure_ascii=False))
        return 1
    crawler = Crawler(args.root, registry=registry, max_bytes=args.max_bytes)
    try:
        crawler.run()
    except SiteBlocked as exc:
        crawler.stopped, crawler.stop_code = str(exc), 2
    except Stop as exc:
        crawler.stopped, crawler.stop_code = str(exc), exc.code
    except Exception as exc:  # noqa: BLE001 - 仍先登记已有字节，再由非零退出说明
        crawler.stopped, crawler.stop_code = f'{type(exc).__name__}: {exc}'[:500], 1
    result: dict[str, Any] = {}
    try:
        result = crawler.register()
    except Exception as exc:  # noqa: BLE001
        result = {'registered': False, 'register_error': f'{type(exc).__name__}: {exc}'}
    print(json.dumps({
        'registered': result.get('registered'), 'error': result.get('register_error'),
        'requests': crawler.requests, 'fetched': crawler.fetched, 'reused': crawler.reused,
        'status': crawler.record()['status'], 'stopped': crawler.stopped,
    }, ensure_ascii=False), flush=True)
    if crawler.stop_code in (2, 3):
        return crawler.stop_code
    return 0 if result.get('registered') else 1


if __name__ == '__main__':
    raise SystemExit(main())
