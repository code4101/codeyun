"""金融监管总局规章与规范性文件（sd-e2b2155630c9）续采爬虫。

首轮只按 ``pageSize=50`` 翻了 39 页，但 `SelectDocByItemIdAndChild` 实际固定每页 20 条，
只覆盖前 780 条（其中 402 条有 pdf/doc 附件）；`pdfFileUrl``docFileUrl`` 都为空的老文件
被记成“无附件地址”。本模块按 20 条/页重翻 itemId=928 的全部列表，读取首轮
``originals/sd-e2b2155630c9/manifest.json``，按 URL 中的 docId 跳过已下文件；有附件地址用
附件地址，无附件地址改用 ``/cbircweb/download/downloadPdf?docId=...``（失败再试 downloadDoc）。
串行请求，间隔沿用首轮的 10–15 秒。

403/412/429/限流文案立即 ``site_guard.trip`` 熔断并停；验证码页停且不绕过；单素材 20GB
达到即停，scope.note 写明剩余字节与未取份数。正式运行结束用 ``register_and_verify``
登记 downloaded 或 partial+scope.note 并读回。

验收试跑：同时设置 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与
``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时，只发不超过该数量的请求（列表第 1 页 + 最多 2 条详情），
产出写进该目录，不写正式目录、不登记 CodeHub。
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

from ..acquire import register_and_verify
from ..download import sha256_file
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-e2b2155630c9'
BASE = 'https://www.nfra.gov.cn'
ITEM_ID = 928
SOURCE_URL = f'{BASE}/cn/view/pages/ItemList.html?itemPId=923&itemId={ITEM_ID}'
OUT = Path('F:/data/m2610skilldep/金融/消费金融/金融监管总局规章与规范性文件_sd-e2b2155630c9/originals/sd-e2b2155630c9')
LIST_URL = f'{BASE}/cbircweb/DocInfo/SelectDocByItemIdAndChild?itemId={ITEM_ID}&pageSize={{page_size}}&pageIndex={{page}}'
LIST_PAGE_SIZE = 20
GAP = (10.0, 15.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
TRIAL_TARGET = 2
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36'
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')
DOC_EXTS = {'pdf', 'doc', 'docx', 'xls', 'xlsx', 'wps', 'et', 'zip', 'rar', '7z', 'ofd'}
DOC_ID_RE = re.compile(r'/(\d+)\.(?:pdf|docx?|xlsx?|wps|et|zip|rar|7z|ofd)$', re.I)
QUERY_ID_RE = re.compile(r'[?&]docId=(\d+)', re.I)
log = logging.getLogger('sd_e2b2155630c9')


class Stop(RuntimeError):
    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


class HttpError(RuntimeError):
    def __init__(self, status: int, url: str):
        super().__init__(f'HTTP {status}: {url}')
        self.status = status


class InvalidFile(RuntimeError):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def doc_id(row: dict[str, Any]) -> str | None:
    for key in ('docId', 'docUUID'):
        value = row.get(key)
        if value not in (None, ''):
            return str(value)
    return None


def doc_id_from_url(url: str) -> str | None:
    path = urlsplit(url).path
    if m := DOC_ID_RE.search(path):
        return m.group(1)
    if m := QUERY_ID_RE.search(url):
        return m.group(1)
    return None


def _load_json(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


def _chain(first: bytes, rest):
    if first:
        yield first
    for chunk in rest:
        if chunk:
            yield chunk


def _valid_file(prefix: bytes, content_type: str) -> bool:
    head = prefix.lstrip()[:64]
    if head.startswith((b'<', b'{', b'[')):
        return False
    if prefix.startswith((b'%PDF', b'\xd0\xcf\x11\xe0', b'PK\x03\x04', b'Rar!')):
        return True
    ctype = content_type.lower()
    return bool(prefix) and any(t in ctype for t in ('pdf', 'msword', 'wordprocessingml', 'octet-stream'))


class Crawler:
    def __init__(self, out: Path, *, registry=None, max_bytes: int = MAX_BYTES,
                 max_requests: int | None = None, trial: bool = False):
        self.registry = registry
        self.root = Path(out)
        self.out = self.root
        self.max_bytes = int(max_bytes)
        self.max_requests = max_requests
        self.trial = trial
        self.manifest_path = self.root / 'manifest.json'
        self.state_path = self.root / 'state.json'
        self.manifest = _load_json(self.manifest_path, None) or {'material_id': MATERIAL_ID, 'files': {}}
        self.manifest.setdefault('files', {})
        self.files: dict[str, dict[str, Any]] = self.manifest['files']
        self.state: dict[str, Any] = _load_json(self.state_path, {})
        self.completed = self._completed_doc_ids()
        self.next_index = self._next_index()
        self.total = int(self.state.get('total') or 0)
        self.list_doc_ids: set[str] = set()
        self.failed: dict[str, str] = {}
        self.new_count = 0
        self.stopped: str | None = None
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9'})
        self.last = 0.0
        self.n = 0
        self.root.mkdir(parents=True, exist_ok=True)

    # -- state -------------------------------------------------------------
    def used(self) -> int:
        return sum(int(e.get('size_bytes') or 0) for e in self.files.values())

    def _completed_doc_ids(self) -> set[str]:
        ids: set[str] = set()
        for key, entry in self.files.items():
            if entry.get('kind') != 'doc':
                continue
            path = self.root / entry.get('path', '')
            if not path.is_file() or path.stat().st_size != entry.get('size_bytes'):
                continue
            if did := doc_id_from_url(str(entry.get('source_url') or key)):
                ids.add(did)
        return ids

    def _next_index(self) -> int:
        highest = 0
        for entry in self.files.values():
            if m := re.match(r'files/docs/(\d+)\.', str(entry.get('path') or '')):
                highest = max(highest, int(m.group(1)))
        docs = self.root / 'files' / 'docs'
        if docs.is_dir():
            for path in docs.iterdir():
                if m := re.match(r'(\d+)\.', path.name):
                    highest = max(highest, int(m.group(1)))
        return highest + 1

    def save_manifest(self) -> None:
        self.manifest.update(material_id=MATERIAL_ID, file_count=len(self.files), payload_bytes=self.used(),
                             updated_at=now())
        _write_json(self.manifest_path, self.manifest)

    def save_state(self) -> None:
        docs = len(self.list_doc_ids & self.completed) if self.list_doc_ids else len(self.completed)
        self.state.update(status='stopped' if self.stopped else 'running', total=self.total or None,
                          list_docs=len(self.list_doc_ids), completed_docs=docs, new_docs=self.new_count,
                          failed=dict(self.failed), stopped_reason=self.stopped, requests=self.n, updated_at=now())
        if self.stopped:
            self.state['finished_at'] = now()
        _write_json(self.state_path, self.state)

    # -- http --------------------------------------------------------------
    def _wait(self) -> None:
        if self.last:
            delay = random.uniform(*GAP) - (time.time() - self.last)
            if delay > 0:
                time.sleep(delay)

    def _trip(self, url: str, reason: str) -> None:
        if self.registry is not None:
            try:
                log.warning('TRIP %s %s %s', reason, url, trip(self.registry, url, reason))
            except Exception as exc:  # noqa: BLE001 - the local stop still holds
                log.warning('TRIP failed %s: %s', url, exc)

    def _budget(self) -> None:
        if self.max_requests is not None and self.n >= self.max_requests:
            raise Stop(f'达到本轮请求数上限 {self.max_requests}', 0)

    def _get(self, url: str) -> requests.Response:
        last_exc: Exception | None = None
        for attempt in range(3):
            self._budget()
            self._wait()
            try:
                resp = self.session.get(url, timeout=(30, 120))
            except requests.RequestException as exc:
                self.last = time.time()
                self.n += 1
                last_exc = exc
                if attempt < 2:
                    time.sleep(random.uniform(60, 180))
                    continue
                raise Stop(f'网络连续失败：{url}：{exc}', 5) from exc
            self.last = time.time()
            self.n += 1
            body = resp.content
            if reason := throttle_reason(resp.status_code, body):
                self._trip(url, reason)
                raise Stop(f'被限制访问（{reason}）：{url}', 2)
            if resp.status_code >= 500:
                if attempt < 2:
                    time.sleep(random.uniform(60, 180))
                    continue
                raise Stop(f'服务端连续失败 HTTP {resp.status_code}：{url}', 5)
            content_type = resp.headers.get('Content-Type') or ''
            if 'html' in content_type.lower():
                low = body[:65536].decode('utf-8', errors='ignore').lower()
                if hit := next((t for t in CAPTCHA_TEXTS if t.lower() in low), None):
                    raise Stop(f'页面出现验证码（“{hit}”），停止且不绕过：{url}', 3)
            if resp.status_code >= 400:
                raise HttpError(resp.status_code, url)
            return resp
        raise Stop(f'网络连续失败：{url}：{last_exc}', 5)

    def _download(self, url: str, rel: str, ext: str) -> tuple[int, str]:
        last_exc: Exception | None = None
        target = self.root / rel
        for attempt in range(3):
            self._budget()
            self._wait()
            try:
                resp = self.session.get(url, timeout=(30, 120), stream=True)
            except requests.RequestException as exc:
                self.last = time.time()
                self.n += 1
                last_exc = exc
                if attempt < 2:
                    time.sleep(random.uniform(60, 180))
                    continue
                raise Stop(f'网络连续失败：{url}：{exc}', 5) from exc
            self.last = time.time()
            self.n += 1
            part = target.with_name(target.name + '.part')
            try:
                content_type = resp.headers.get('Content-Type') or ''
                chunks = resp.iter_content(65536)
                prefix = b''
                for chunk in chunks:
                    prefix += chunk
                    if len(prefix) >= 65536 or prefix.startswith((b'%PDF', b'\xd0\xcf\x11\xe0', b'PK\x03\x04')):
                        break
                if reason := throttle_reason(resp.status_code, prefix, expect_body=False):
                    self._trip(url, reason)
                    raise Stop(f'被限制访问（{reason}）：{url}', 2)
                if resp.status_code >= 500:
                    if attempt < 2:
                        time.sleep(random.uniform(60, 180))
                        continue
                    raise Stop(f'服务端连续失败 HTTP {resp.status_code}：{url}', 5)
                if resp.status_code >= 400:
                    raise HttpError(resp.status_code, url)
                if not _valid_file(prefix, content_type):
                    raise InvalidFile(f'返回内容不是 {ext} 文件（Content-Type={content_type}）')
                digest, size = hashlib.sha256(), 0
                target.parent.mkdir(parents=True, exist_ok=True)
                with part.open('wb') as fh:
                    for chunk in _chain(prefix, chunks):
                        size += len(chunk)
                        if self.used() + size > self.max_bytes:
                            raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
                        digest.update(chunk)
                        fh.write(chunk)
                os.replace(part, target)
                return size, digest.hexdigest()
            except requests.RequestException as exc:
                self.last = time.time()
                last_exc = exc
                if attempt < 2:
                    time.sleep(random.uniform(60, 180))
                    continue
                raise Stop(f'下载中断：{url}：{exc}', 5) from exc
            finally:
                resp.close()
                part.unlink(missing_ok=True)
        raise Stop(f'下载连续失败：{url}：{last_exc}', 5)

    # -- crawl -------------------------------------------------------------
    def list_page(self, page: int) -> tuple[list[dict[str, Any]], int | None]:
        url = LIST_URL.format(page_size=LIST_PAGE_SIZE, page=page)
        resp = self._get(url)
        try:
            data = json.loads(resp.content.decode('utf-8'))
        except ValueError as exc:
            raise Stop(f'列表不是合法 JSON：{url}', 5) from exc
        payload = data.get('data') or {}
        rows = list(payload.get('rows') or [])
        total = payload.get('total')
        if total is not None:
            self.total = int(total)
        self._save_list(page, url, resp.content)
        return rows, (int(total) if total is not None else None)

    def _save_list(self, page: int, url: str, body: bytes) -> None:
        rel = f'files/list-resume/{ITEM_ID}-{page:04d}.json'
        key = f'resume-list:{page}'
        old = self.files.get(key) or {}
        if old.get('size_bytes'):
            self.manifest['files'][key] = {**old, 'size_bytes': 0}
        target = self.root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + '.tmp')
        tmp.write_bytes(body)
        os.replace(tmp, target)
        self.files[key] = {'path': rel, 'source_url': url, 'size_bytes': len(body),
                           'sha256': hashlib.sha256(body).hexdigest(), 'content_type': 'application/json',
                           'fetched_at': now(), 'kind': 'list'}

    def _candidates(self, row: dict[str, Any], did: str) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for field in ('pdfFileUrl', 'docFileUrl'):
            if path := row.get(field):
                url = urljoin(BASE + '/', str(path))
                out.append((url, Path(urlsplit(url).path).suffix.lower().lstrip('.') or 'bin'))
        if not out:
            out.append((f'{BASE}/cbircweb/download/downloadPdf?docId={did}', 'pdf'))
            out.append((f'{BASE}/cbircweb/download/downloadDoc?docId={did}', 'doc'))
        else:
            out.append((f'{BASE}/cbircweb/download/downloadPdf?docId={did}', 'pdf'))
        seen, unique = set(), []
        for url, ext in out:
            if url not in seen:
                seen.add(url)
                unique.append((url, ext if ext in DOC_EXTS else 'pdf'))
        return unique

    def download_doc(self, row: dict[str, Any], did: str) -> str:
        if did in self.completed:
            return 'existing'
        title = f"{(row.get('publishDate') or '')[:10]} {row.get('docTitle') or row.get('docSubtitle') or ''}".strip()
        errors = []
        for url, ext in self._candidates(row, did):
            rel = f'files/docs/{self.next_index:06d}.{ext}'
            try:
                size, sha = self._download(url, rel, ext)
            except Stop:
                raise
            except (HttpError, InvalidFile) as exc:
                errors.append(f'{url}（{exc}）')
                continue
            self.next_index += 1
            self.files[url] = {'path': rel, 'source_url': url, 'size_bytes': size, 'sha256': sha,
                               'content_type': '', 'fetched_at': now(), 'kind': 'doc', 'title': title,
                               'sub': '', 'ext': ext}
            self.completed.add(did)
            self.save_manifest()
            log.info('OK %s %s B %s', did, size, url)
            return 'new'
        reason = '；'.join(errors)[:300] or '没有可用附件地址'
        self.failed[did] = reason
        self.save_state()
        log.warning('SKIP %s %s', did, reason)
        return 'failed'

    def run(self) -> None:
        try:
            self.save_state()
            self.save_manifest()
            page = 1
            seen: set[str] = set()
            while True:
                rows, total = self.list_page(page)
                if not rows:
                    break
                downloaded_this = 0
                for row in rows:
                    did = doc_id(row)
                    if not did or did in seen:
                        continue
                    seen.add(did)
                    self.list_doc_ids.add(did)
                    if did in self.completed:
                        continue
                    result = self.download_doc(row, did)
                    if result == 'new':
                        self.new_count += 1
                        downloaded_this += 1
                        if self.trial and downloaded_this >= TRIAL_TARGET:
                            break
                    if self.trial and downloaded_this >= TRIAL_TARGET:
                        break
                self.save_state()
                if self.trial and downloaded_this >= TRIAL_TARGET:
                    break
                if len(rows) < LIST_PAGE_SIZE:
                    break
                page += 1
            self.state['status'] = 'done'
        except Stop as exc:
            self.stopped = str(exc)
            log.error('STOP %s', exc)
            raise
        finally:
            self.save_manifest()
            self.save_state()

    # -- register ----------------------------------------------------------
    def record(self) -> dict[str, Any]:
        total = max(self.total, len(self.list_doc_ids), len(self.completed))
        downloaded = len(self.list_doc_ids & self.completed) if self.list_doc_ids else len(self.completed)
        missing = max(total - downloaded, 0)
        note = (f'金融监管总局规章与规范性文件：列表 {total} 条，本地已取 {downloaded} 份，'
                f'本次续采 {self.new_count} 份')
        if missing:
            note += f'，缺 {missing} 份'
        if self.failed:
            note += '；失败明细：' + '，'.join(f'{k}（{v}）' for k, v in list(self.failed.items())[:8])
        if self.stopped:
            note += f'；停止：{self.stopped}'
        if self.used() >= self.max_bytes and missing:
            note += f'；单素材 20GB 上限，剩余可用 {max(self.max_bytes - self.used(), 0)} 字节，余下 {missing} 份未取'
        complete = (not self.stopped and not self.failed and total > 0 and downloaded >= total)
        return {'device_id': self.registry.device_id, 'device_name': self.registry.device_name,
                'availability': 'windows_local', 'status': 'downloaded' if complete else 'partial',
                'path': self.root.as_posix(), 'size_bytes': self.used(), 'manifest_path': self.manifest_path.as_posix(),
                'manifest_sha256': sha256_file(self.manifest_path), 'source_url': SOURCE_URL,
                'finished_at': now(), 'scope': {'items': downloaded, 'total': total, 'note': note[:2000]}}

    def register(self) -> dict[str, Any]:
        self.save_manifest()
        return register_and_verify(self.registry, MATERIAL_ID, self.record())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='python -m backend.core.skilldep_materials.sites.sd_e2b2155630c9',
        description='金融监管总局规章与规范性文件续采（可续跑，熔断即停）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='单素材字节上限，默认 20GB')
    parser.add_argument('--out', type=Path, default=OUT, help='输出目录（默认沿用首轮目录）')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

    trial_n, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    trial = bool(trial_n and trial_dir)
    if trial:
        crawler = Crawler(Path(trial_dir), registry=None, max_bytes=args.max_bytes,
                          max_requests=int(trial_n), trial=True)
        try:
            crawler.run()
        except Stop as exc:
            if exc.code != 0:
                print(json.dumps({'error': str(exc)}, ensure_ascii=False))
                return exc.code
        files = [p for p in crawler.root.rglob('*') if p.is_file()]
        print(json.dumps({'trial': True, 'requests': crawler.n, 'files': len(files), 'bytes': crawler.used()},
                         ensure_ascii=False))
        return 0 if crawler.new_count else 1

    try:
        from ..codehub import CodeHubSkillDep
        registry = CodeHubSkillDep()
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({'error': f'CodeHub 连接失败：{type(exc).__name__}: {exc}'}, ensure_ascii=False))
        return 1
    try:
        assert_open(registry, SOURCE_URL)
    except SiteBlocked as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False))
        return 2

    crawler = Crawler(args.out, registry=registry, max_bytes=args.max_bytes)
    code = 0
    try:
        crawler.run()
    except Stop as exc:
        code = exc.code if exc.code == 3 else 0
    except Exception as exc:  # noqa: BLE001
        crawler.stopped = f'{type(exc).__name__}: {exc}'
        crawler.save_state()
        code = 1
    try:
        res = crawler.register()
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({'register_error': f'{type(exc).__name__}: {exc}'}, ensure_ascii=False))
        return 1
    print(json.dumps({'registered': res.get('registered'), 'error': res.get('register_error'),
                      'status': crawler.record()['status'], 'requests': crawler.n,
                      'new': crawler.new_count, 'scope_note': crawler.record()['scope']['note']},
                     ensure_ascii=False))
    return code if res.get('registered') else 1


if __name__ == '__main__':
    raise SystemExit(main())
