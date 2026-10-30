"""SEC EDGAR 全文检索 信贷协议附件（sd-52455786be15）续采适配器。

首轮用 ``dl_t2_sec.py`` 翻 ``efts.sec.gov/LATEST/search-index?q="credit agreement"&forms=8-K``
（每页 100，最多 10000 条），只取 ``file_type`` 以 ``EX-10`` 开头的附件，文件从
``www.sec.gov/Archives/edgar/data/<cik>/<adsh去横线>/<filename>`` 下载；间隔 10–12 秒。
首轮保存了 offset 0–5600 的列表 JSON 和 3540 份文件（409540184 字节），在取下一页时
中断，scope 记录了 12 份未取文件（503/404）。

本适配器只续未取部分，不重复已下文件：

* 读取首轮 ``manifest.json`` 和本地 ``files/list/search-*.json``；已核验的文件跳过；
* 先从已保存列表里补取首轮遗漏的 EX-10 文件（即 scope 中的 503/404）；
* 再从第一个尚未保存的 offset 继续翻页（默认 5700 起），边翻边取；
* 新文件沿用首轮命名 ``files/docs/NNNNNN.<ext>`` 并写回首轮 manifest；
* 请求间隔沿用首轮 ``(10, 12)`` 秒，不调快；
* 403/412/429 或限流文案调用 ``site_guard.trip`` 熔断并停（退出码 2）；
* 登录/付费/验证码停止且不绕过（退出码 3）；
* 单素材上限 20GB（含首轮已取字节），达到后在 ``scope.note`` 写明余量（退出码 0）；
* 结束用 ``acquire.register_and_verify`` 登记 ``downloaded`` 或 ``partial`` + ``scope.note`` 并读回。

验收试跑：同时设置 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与
``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时，只发列表第 1 页 + 最多 2 条详情，产出写进该目录，
不写正式目录，也不登记 CodeHub。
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
from urllib.parse import urlsplit

import requests

from ..acquire import register_and_verify
from ..progress import report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-52455786be15'
SOURCE_URL = 'https://efts.sec.gov/LATEST/search-index?q=%22credit%20agreement%22&forms=8-K'
LIST_URL = SOURCE_URL + '&from={offset}'
OUT_DIR = Path('F:/data/m2610skilldep/金融/投资银行/SEC EDGAR 全文检索 信贷协议附件_sd-52455786be15/originals/sd-52455786be15')
USER_AGENT = 'SkillDep research t2-2 skilldep-research@codeyun.example'
GAP = (10.0, 12.0)
MAX_BYTES = 20 * 1024 ** 3
PAGE = 100
TOTAL_CAP = 10000
CHUNK = 1024 * 256
TRANSIENT_STATUSES = {500, 502, 503, 504}
TRANSIENT_ERRORS = (requests.Timeout, requests.ConnectionError,
                    requests.exceptions.ChunkedEncodingError)
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')
BAD_BODY_TEXTS = ('access denied', 'forbidden', '404 not found', 'your request has been blocked')
EXTRA_THROTTLE_TEXTS = ('too many requests', 'rate limit', 'request rate exceeded')
MAX_RETRIES = 2
RETRY_WAITS = (30.0, 60.0)
MAX_CONSECUTIVE_TRANSIENT = 8
TRIAL_DETAILS = 2
REQUEST_TIMEOUT = (20, 120)
GB = 1024 ** 3


class Stop(RuntimeError):
    """``code`` 0 = 正常收尾（试跑/字节上限），1 = 失败，2 = 限流熔断，3 = 登录/验证码，4 = 字节上限。"""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class Transient(RuntimeError):
    pass


class SkipItem(RuntimeError):
    pass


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
    except (OSError, ValueError):
        return default


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def safe(text: str, limit: int = 40) -> str:
    text = re.sub(r'<[^>]+>', '', text or '')
    text = re.sub(r'[\\/:*?"<>|\r\n\t]+', ' ', text).strip().strip('.').strip()
    return re.sub(r'\s+', ' ', text)[:limit].rstrip() or 'untitled'


def hit_url(hit: dict[str, Any]) -> str | None:
    source = hit.get('_source') or {}
    if not str(source.get('file_type', '')).startswith('EX-10'):
        return None
    try:
        adsh, filename = hit['_id'].split(':', 1)
        cik = str(int((source.get('ciks') or [])[0]))
    except (KeyError, ValueError, IndexError, TypeError):
        return None
    return f'https://www.sec.gov/Archives/edgar/data/{cik}/{adsh.replace("-", "")}/{filename}'


def hit_title(hit: dict[str, Any]) -> str:
    source = hit.get('_source') or {}
    name = safe((source.get('display_names') or [''])[0].split('(')[0], 40)
    return f"{source.get('file_date')} {name} {source.get('file_type')} {source.get('adsh')}"


def _chain(first: bytes, rest: Iterable[bytes]):
    if first:
        yield first
    for chunk in rest:
        if chunk:
            yield chunk


def human(n: int) -> str:
    for unit, size in (('GB', GB), ('MB', 1024 ** 2), ('KB', 1024)):
        if n >= size:
            return f'{n / size:.2f}{unit}'
    return f'{n}B'


class Crawler:
    def __init__(self, root: Path, *, registry=None, trial: int | None = None,
                 max_bytes: int = MAX_BYTES, session=None):
        self.root = Path(root)
        self.registry = registry
        self.trial = trial
        self.max_bytes = min(int(max_bytes), MAX_BYTES)
        self.session = session or requests.Session()
        if session is None:
            self.session.headers.update({'User-Agent': USER_AGENT, 'Accept-Encoding': 'gzip, deflate'})
        self.requests = 0
        self.last = 0.0
        self.fetched = 0
        self.total = TOTAL_CAP
        self.stop: Stop | None = None
        self.last_report_at = 0.0
        self.last_report_bytes = 0
        self.consecutive_transient = 0

        if self.trial is None:
            self.files_dir = self.root / 'files'
            self.list_dir = self.files_dir / 'list'
            self.manifest_path = self.root / 'manifest.json'
            self.state_path = self.root / 'resume-state.json'
            self.manifest = _rj(self.manifest_path, None) or {'material_id': MATERIAL_ID, 'files': {}}
            self.state = _rj(self.state_path, {}) or {}
        else:
            self.files_dir = self.root / 'files'
            self.list_dir = self.root / 'list'
            self.manifest_path = self.root / 'trial-manifest.json'
            self.state_path = self.root / 'trial-state.json'
            self.manifest = {'material_id': MATERIAL_ID, 'files': {}}
            self.state = {}

        self.manifest.setdefault('files', {})
        self.state.setdefault('skipped', [])
        self.state.setdefault('site_block', None)
        self.skipped: list[dict[str, Any]] = self.state['skipped']
        self.first_docs = self._doc_count()
        self.first_bytes = self.bytes()
        self.next_index = self._next_doc_index()

        for part in self.files_dir.rglob('*.part'):
            try:
                part.unlink()
            except OSError:
                pass

    def bytes(self) -> int:
        return sum(int(e.get('size_bytes') or e.get('size') or 0)
                   for e in self.manifest['files'].values())

    def _doc_count(self) -> int:
        return sum(1 for e in self.manifest['files'].values() if e.get('kind') == 'doc')

    def _next_doc_index(self) -> int:
        highest = 0
        for entry in self.manifest['files'].values():
            match = re.search(r'/docs/(\d+)\.', str(entry.get('path') or ''))
            if match:
                highest = max(highest, int(match.group(1)))
        return highest + 1

    def _entry_ok(self, url: str) -> bool:
        entry = self.manifest['files'].get(url)
        if not entry:
            return False
        path = self.root / (entry.get('path') or '')
        return path.is_file() and path.stat().st_size == int(entry.get('size_bytes') or entry.get('size') or 0)

    def _save(self) -> None:
        self.manifest.update(material_id=MATERIAL_ID, file_count=len(self.manifest['files']),
                             payload_bytes=self.bytes(), updated_at=now())
        _wj(self.manifest_path, self.manifest)

    def _save_state(self) -> None:
        self.state.update(updated_at=now(), requests=self.requests, total=self.total,
                          saved_offsets=sorted(self._saved_offsets()), used_bytes=self.bytes(),
                          docs=self._doc_count(), skipped=self.skipped)
        if self.stop is not None:
            self.state.update(stop=str(self.stop), exit=self.stop.code)
        _wj(self.state_path, self.state)

    def _maybe_report(self, force: bool = False) -> None:
        if self.registry is None:
            return
        current = time.monotonic()
        used = self.bytes()
        if not force and current - self.last_report_at < 600 and used - self.last_report_bytes < GB:
            return
        try:
            report_downloading(self.registry, MATERIAL_ID, self.root, used, source_url=SOURCE_URL)
        except Exception:
            pass
        self.last_report_at = current
        self.last_report_bytes = used

    def _skip(self, url: str, title: str, reason: str) -> None:
        record = {'url': url, 'title': title, 'reason': reason[:300], 'at': now()}
        self.skipped[:] = [s for s in self.skipped if s.get('url') != url]
        self.skipped.append(record)

    def _unskip(self, url: str) -> None:
        self.skipped[:] = [s for s in self.skipped if s.get('url') != url]

    def _pace(self) -> None:
        if self.last:
            wait = self.last + random.uniform(*GAP) - time.time()
            if wait > 0:
                time.sleep(wait)

    def _request(self, url: str, **kw) -> requests.Response:
        if self.trial is not None and self.requests >= self.trial:
            raise Stop(f'达到试跑请求上限 {self.trial}', 0)
        timeout = kw.pop('timeout', REQUEST_TIMEOUT)
        self._pace()
        self.requests += 1
        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                response = self.session.get(url, timeout=timeout, **kw)
            except TRANSIENT_ERRORS as exc:
                last_exc = exc
                self.last = time.time()
                if attempt == 0:
                    self.session.trust_env = not self.session.trust_env
                    self._pace()
                    continue
                raise Transient(f'{type(exc).__name__}: {exc}') from exc
            self.last = time.time()
            return response
        raise Transient(f'{type(last_exc).__name__}: {last_exc}')

    def _check(self, response: requests.Response, body: bytes, *, expect_body: bool = True) -> None:
        url = response.url or ''
        reason = throttle_reason(response.status_code, body, expect_body=expect_body)
        head = body[:65536].decode('utf-8', errors='ignore')
        if not reason:
            hit = next((t for t in EXTRA_THROTTLE_TEXTS if t in head.lower()), None)
            if hit:
                reason = f'正文含“{hit}”'
        if reason:
            tripped = trip(self.registry, url, reason) if self.registry is not None else {'tripped': False}
            self.state['site_block'] = tripped
            raise Stop(f'访问受限，熔断并停止：{reason} {url}', 2)
        if response.status_code in (401, 402, 407):
            raise Stop(f'需要登录/付费（HTTP {response.status_code}），停止且不绕过：{url}', 3)
        if response.status_code in TRANSIENT_STATUSES:
            raise Transient(f'HTTP {response.status_code}')
        if response.status_code >= 400:
            raise SkipItem(f'HTTP {response.status_code}')
        if len(body) < 20000 and any(t.lower() in head.lower() for t in CAPTCHA_TEXTS):
            raise Stop(f'页面出现验证码，停止且不绕过：{url}', 3)
        if not body.strip():
            raise Transient('空响应')
        if len(body) < 20000 and not body.lstrip().startswith((b'%PDF', b'PK', b'{', b'[')):
            hit = next((t for t in BAD_BODY_TEXTS if t in head.lower()), None)
            if hit:
                raise Transient(f'疑似错误页（{hit}）')

    def _list_page(self, offset: int) -> dict[str, Any]:
        url = LIST_URL.format(offset=offset)
        local = self.list_dir / f'search-{offset:05d}.json'
        if self.trial is None and local.is_file():
            data = _rj(local, None)
            if isinstance(data, dict) and 'hits' in data:
                return data
        last_exc: Exception | None = None
        for attempt in range(MAX_RETRIES + 1):
            try:
                response = self._request(url)
                body = response.content
                self._check(response, body, expect_body=True)
                try:
                    data = json.loads(body.decode('utf-8'))
                except ValueError as exc:
                    raise Stop(f'列表不是 JSON：{body[:120]!r}', 1) from exc
                if not isinstance(data, dict) or 'hits' not in data:
                    raise Transient('响应缺少 hits')
                self._save_list(offset, local, url, body)
                return data
            except Transient as exc:
                last_exc = exc
                if self.trial is not None or attempt >= MAX_RETRIES:
                    break
                wait = random.uniform(*RETRY_WAITS)
                print(f'RETRY list {offset} in {wait:.0f}s after {exc}', flush=True)
                time.sleep(wait)
        raise Stop(f'列表页重试后仍失败：{last_exc}', 1)

    def _save_list(self, offset: int, path: Path, url: str, body: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + '.tmp')
        tmp.write_bytes(body)
        os.replace(tmp, path)
        key = f'p{offset}'
        rel = path.relative_to(self.root).as_posix()
        digest = sha256_bytes(body)
        entry = self.manifest['files'].get(key)
        if (entry and entry.get('path') == rel and entry.get('size_bytes') == len(body)
                and entry.get('sha256') == digest):
            return
        self.manifest['files'][key] = {
            'path': rel, 'source_url': url, 'size_bytes': len(body), 'sha256': digest,
            'content_type': 'application/json', 'fetched_at': now(), 'kind': 'list',
        }
        self._save()

    def _saved_offsets(self) -> set[int]:
        offsets: set[int] = set()
        if not self.list_dir.is_dir():
            return offsets
        for path in self.list_dir.glob('search-*.json'):
            match = re.match(r'search-(\d+)\.json$', path.name)
            if not match:
                continue
            data = _rj(path, None)
            if isinstance(data, dict) and 'hits' in data:
                offsets.add(int(match.group(1)))
        return offsets

    def _local_missing(self) -> list[tuple[str, str]]:
        if self.trial is not None or not self.list_dir.is_dir():
            return []
        missing: dict[str, str] = {}
        for path in sorted(self.list_dir.glob('search-*.json')):
            data = _rj(path, None)
            hits = ((data or {}).get('hits') or {}).get('hits') if isinstance(data, dict) else None
            for hit in hits or []:
                url = hit_url(hit)
                if url and not self._entry_ok(url):
                    missing.setdefault(url, hit_title(hit))
        return list(missing.items())

    def _download_once(self, url: str, target: Path, remaining: int) -> tuple[int, str, str]:
        part = target.with_name(target.name + '.part')
        response = self._request(url, stream=True)
        try:
            chunks = response.iter_content(CHUNK)
            first = b''
            for chunk in chunks:
                first += chunk
                if len(first) >= 65536 or first.startswith(b'%PDF'):
                    break
            is_pdf = first.startswith(b'%PDF')
            self._check(response, first, expect_body=not is_pdf)
            digest, size = hashlib.sha256(), 0
            target.parent.mkdir(parents=True, exist_ok=True)
            with part.open('wb') as fh:
                for chunk in _chain(first, chunks):
                    size += len(chunk)
                    if size > remaining:
                        raise Stop(f'达到单素材上限 {human(self.max_bytes)}，余下未取', 4)
                    digest.update(chunk)
                    fh.write(chunk)
            if size == 0:
                raise Transient('空文件')
            os.replace(part, target)
            return size, digest.hexdigest(), response.headers.get('content-type', '')
        finally:
            response.close()
            part.unlink(missing_ok=True)
            self.last = time.time()

    def _download(self, url: str, target: Path, remaining: int) -> tuple[int, str, str]:
        last_exc: Exception | None = None
        for attempt in range(MAX_RETRIES + 1):
            try:
                return self._download_once(url, target, remaining)
            except Transient as exc:
                last_exc = exc
                if self.trial is not None or attempt >= MAX_RETRIES:
                    break
                wait = random.uniform(*RETRY_WAITS)
                print(f'RETRY {url} in {wait:.0f}s after {exc}', flush=True)
                time.sleep(wait)
        raise Transient(str(last_exc))

    def _download_item(self, url: str, title: str) -> bool:
        if self._entry_ok(url):
            return True
        remaining = self.max_bytes - self.bytes()
        if remaining <= 0:
            raise Stop(f'达到单素材上限 {human(self.max_bytes)}，余下未取', 4)
        ext = Path(urlsplit(url).path).suffix.lstrip('.').lower() or 'bin'
        rel = f'files/docs/{self.next_index:06d}.{ext}'
        try:
            size, digest, ctype = self._download(url, self.root / rel, remaining)
            self.consecutive_transient = 0
        except SkipItem as exc:
            self._skip(url, title, str(exc))
            self.consecutive_transient = 0
            print(f'SKIP {exc}: {url}', flush=True)
            return False
        except Transient as exc:
            self._skip(url, title, f'重试后仍失败：{exc}')
            self.consecutive_transient += 1
            print(f'SKIP {exc}: {url}', flush=True)
            if self.consecutive_transient >= MAX_CONSECUTIVE_TRANSIENT:
                raise Stop(f'连续 {self.consecutive_transient} 条重试后仍失败，站点异常：{exc}', 1)
            return False
        self.next_index += 1
        self.manifest['files'][url] = {
            'path': rel, 'source_url': url, 'size_bytes': size, 'sha256': digest,
            'content_type': ctype, 'fetched_at': now(), 'kind': 'doc', 'title': title,
            'sub': 'EX-10', 'ext': ext,
        }
        self._unskip(url)
        self.fetched += 1
        self._save()
        print(f'[{self._doc_count()}] {size} B {url}', flush=True)
        return True

    def _crawl(self) -> None:
        for url, title in self._local_missing():
            if self.stop is not None:
                return
            self._download_item(url, title)
        if self.stop is not None:
            return
        saved = self._saved_offsets()
        for offset in range(0, min(self.total, TOTAL_CAP), PAGE):
            if self.stop is not None:
                return
            if offset in saved:
                continue
            data = self._list_page(offset)
            saved.add(offset)
            hits = ((data.get('hits') or {}).get('hits')) or []
            total = ((data.get('hits') or {}).get('total') or {}).get('value')
            if total is not None:
                self.total = min(int(total), TOTAL_CAP)
            if not hits:
                break
            for hit in hits:
                if self.stop is not None:
                    return
                url = hit_url(hit)
                if url and not self._entry_ok(url):
                    self._download_item(url, hit_title(hit))
            self._maybe_report()

    def _complete(self) -> bool:
        if self.stop is not None or self.skipped:
            return False
        if self._local_missing():
            return False
        saved = self._saved_offsets()
        if not saved:
            return False
        return all(offset in saved for offset in range(0, min(self.total, TOTAL_CAP), PAGE))

    def note(self) -> str:
        docs = self._doc_count()
        new_docs = max(docs - self.first_docs, 0)
        used = self.bytes()
        remaining = max(self.max_bytes - used, 0)
        saved = sorted(self._saved_offsets())
        max_offset = max(saved) if saved else -1
        note = (f'SEC EDGAR 全文检索 信贷协议附件(EX-10) 续采：起始已取 {self.first_docs} 份/{self.first_bytes} 字节；'
                f'本轮新增 {new_docs} 份，累计 {docs} 份 {used} 字节；'
                f'列表已保存到 offset {max_offset}（上限 {TOTAL_CAP}）；'
                f'单素材上限 {human(self.max_bytes)}，余量 {remaining} 字节。')
        if self.stop is not None:
            note += f'停止：{self.stop}。'
        if self.skipped:
            note += f'跳过 {len(self.skipped)} 份（明细见 resume-state.json）。'
        missing = self._local_missing()
        if missing:
            note += f'已翻列表仍缺 {len(missing)} 份：' + '，'.join(url for url, _ in missing[:8])
        return note[:2000]

    def record(self) -> dict[str, Any]:
        self._save()
        self._save_state()
        return {
            'device_id': self.registry.device_id,
            'device_name': self.registry.device_name,
            'status': 'downloaded' if self._complete() else 'partial',
            'availability': 'windows_local',
            'source_url': SOURCE_URL,
            'path': self.root.as_posix(),
            'size_bytes': self.bytes(),
            'manifest_path': self.manifest_path.as_posix(),
            'manifest_sha256': sha256_file(self.manifest_path),
            'finished_at': now(),
            'scope': {'items': self._doc_count(), 'note': self.note()},
        }

    def run(self) -> None:
        try:
            if self.registry is not None:
                assert_open(self.registry, SOURCE_URL)
            self._maybe_report(force=True)
            self._crawl()
        except SiteBlocked as exc:
            self.stop = Stop(f'站点熔断中：{exc}', 2)
        except Stop as exc:
            self.stop = exc
        except Exception as exc:
            self.stop = Stop(f'{type(exc).__name__}: {exc}'[:500], 1)
        finally:
            self._save()
            self._save_state()

    def run_trial(self) -> None:
        try:
            data = self._list_page(0)
            hits = ((data.get('hits') or {}).get('hits')) or []
            picked: list[tuple[str, str]] = []
            for hit in hits:
                url = hit_url(hit)
                if url:
                    picked.append((url, hit_title(hit)))
                if len(picked) >= TRIAL_DETAILS:
                    break
            for url, title in picked:
                self._download_item(url, title)
        except Stop as exc:
            self.stop = exc
        except Exception as exc:
            self.stop = Stop(f'{type(exc).__name__}: {exc}'[:500], 1)
        finally:
            self._save()
            self._save_state()
            _wj(self.root / 'trial-manifest.json', {
                'material_id': MATERIAL_ID, 'source_url': SOURCE_URL, 'list_url': LIST_URL.format(offset=0),
                'requests': self.requests, 'files': len(self.manifest['files']),
                'fetched': self.fetched, 'stop': str(self.stop) if self.stop else None,
                'items': [{'url': u, 'path': e.get('path'), 'size_bytes': e.get('size_bytes')}
                          for u, e in self.manifest['files'].items() if e.get('kind') == 'doc'],
            })


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='python -m backend.core.skilldep_materials.sites.sd_52455786be15',
        description='SEC EDGAR 信贷协议附件(EX-10)续采（可续、慢速、熔断）')
    parser.add_argument('--root', type=Path, default=OUT_DIR, help='首轮 out_dir（默认沿用）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='单素材字节上限，默认 20GB')
    args = parser.parse_args(argv)

    trial_n = int(os.environ.get('SKILLDEP_RESUME_TRIAL') or 0)
    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if trial_n and trial_dir:
        crawler = Crawler(Path(trial_dir), trial=trial_n, max_bytes=args.max_bytes)
        crawler.run_trial()
        files = [f for f in Path(trial_dir).rglob('*') if f.is_file()]
        print(json.dumps({'trial': True, 'requests': crawler.requests, 'files': len(files),
                          'stop': str(crawler.stop) if crawler.stop else None}, ensure_ascii=False), flush=True)
        return crawler.stop.code if crawler.stop else 0

    from ..codehub import CodeHubSkillDep
    try:
        registry = CodeHubSkillDep()
        assert_open(registry, SOURCE_URL)
    except SiteBlocked as exc:
        print(json.dumps({'material_id': MATERIAL_ID, 'error': f'站点熔断中：{exc}'}, ensure_ascii=False),
              flush=True)
        return 2
    except Exception as exc:
        print(json.dumps({'material_id': MATERIAL_ID, 'error': f'CodeHub 初始化失败：{exc}'},
                         ensure_ascii=False), flush=True)
        return 1

    crawler = Crawler(args.root, registry=registry, max_bytes=args.max_bytes)
    crawler.run()
    record = crawler.record()
    result: dict[str, Any] = {}
    try:
        result = register_and_verify(registry, MATERIAL_ID, record)
    except Exception as exc:
        result = {'registered': False, 'register_error': f'{type(exc).__name__}: {exc}'[:500]}
    print(json.dumps({
        'registered': result.get('registered'), 'error': result.get('register_error'),
        'requests': crawler.requests, 'fetched': crawler.fetched,
        'docs': crawler._doc_count(), 'bytes': crawler.bytes(),
        'status': record['status'],
        'stop': str(crawler.stop) if crawler.stop else None,
    }, ensure_ascii=False), flush=True)
    if crawler.stop is not None and crawler.stop.code in (2, 3):
        return crawler.stop.code
    return 0 if result.get('registered') else 1


if __name__ == '__main__':
    raise SystemExit(main())
