"""biligame wiki 站群（音游偶像与少女企划类，sd-4c7e6903af0c）MediaWiki 导出续采。

首轮（old-materials-cc/scripts/dl_t2_biligame.py）对 25 个候选站逐站取 ``api.php``
``action=query&generator=allpages&export``（主命名空间非重定向页，每批 500 条，MediaWiki XML），
成品在 ``<包>/originals/sd-4c7e6903af0c/files/<slug>/export-NNNN.xml`` 并记入同目录 ``manifest.json``。
首轮完成 18 站；mahoyaku、hjzx 导出到一半；realive、re0、alterna 的 siteinfo 无有效 JSON。

本模块只续未完成的导出：沿用同一 manifest、同一批号与 ``gapcontinue``，已落盘且大小一致的批次跳过；
realive/re0/alterna 再用 siteinfo 确认一次，若仍重定向到 wiki 主站则记“站点不可用”，若仍 5xx/网络失败则记
未完成。请求串行、间隔 10–15 秒（与首轮相同，不调快）。403/412/429/限流文案立即 ``site_guard.trip`` 熔断并停
（退出码 2）；验证码停止且不绕过（退出码 3）；达到单素材 20GB 上限即停并在 ``scope.note`` 写明余量（退出码 4）。
结束（非试跑）用 ``register_and_verify`` 登记 ``downloaded`` 或 ``partial`` + ``scope.note`` 并读回。

``uv run python -m backend.core.skilldep_materials.sites.sd_4c7e6903af0c`` 即可续跑。
试跑：``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与 ``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时只取 1 个续采批次写到该目录，
不写正式目录、不登记 CodeHub。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

try:
    import truststore

    truststore.inject_into_ssl()
except Exception:  # noqa: BLE001
    pass

from ..acquire import register_and_verify
from ..page_set import CAPTCHA_TEXTS
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-4c7e6903af0c'
SOURCE_URL = 'https://wiki.biligame.com/wiki/'
API = 'https://wiki.biligame.com/{slug}/api.php?'
SITEINFO = API + 'action=query&meta=siteinfo&siprop=general|statistics&format=json'
EXPORT = (API + 'action=query&generator=allpages&gapnamespace=0&gapfilterredir=nonredirects'
          '&gaplimit=500&export=1&format=json&formatversion=2')
SITES = ('mahoyaku', 'hjzx', 'realive', 're0', 'alterna')
TRIAL_SITES = ('hjzx', 'mahoyaku')
GAP = (10.0, 15.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
MIN_ARTICLES = 30
ATTEMPTS = 4
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/124.0 Safari/537.36')
NAMES = {'mahoyaku': '魔法使的约定', 'hjzx': '灰烬战线', 'realive': 'REALIVE!', 're0': 'RE0',
         'alterna': '二十世纪学园'}

log = logging.getLogger(MATERIAL_ID)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def package_out() -> Path:
    """首轮目录 ``<包>/originals/<id>``，由 CodeHub 命名快照离线解析。"""
    from .. import storage_layout as layout

    where = layout.resolve(MATERIAL_ID, layout.load_naming())
    return Path(where['local_dir']) / 'originals' / MATERIAL_ID


def read_json(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + '.part')
    part.write_bytes(data)
    os.replace(part, path)


class Stop(RuntimeError):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class Transient(RuntimeError):
    pass


class BiligameExports:
    def __init__(self, registry, out: Path, *, max_bytes: int = MAX_BYTES, max_requests: int | None = None,
                 trial: bool = False, seed_manifest: dict[str, Any] | None = None,
                 seed_out: Path | None = None):
        self.registry = registry
        self.out = Path(out)
        self.max_bytes = max_bytes
        self.max_requests = max_requests
        self.trial = trial
        self.seed_manifest = seed_manifest or {}
        self.seed_out = Path(seed_out) if seed_out else None
        self.manifest_path = self.out / 'manifest.json'
        self.m: dict[str, Any] = read_json(self.manifest_path, {}) or {
            'material_id': MATERIAL_ID, 'files': {}, 'selection': {}}
        self.m.setdefault('files', {})
        self.m.setdefault('selection', {})
        self.start_payload = self.payload_bytes()
        self.new_bytes = 0
        self.requests = 0
        self.last = 0.0
        self.last_report = time.time()
        self.last_report_bytes = self.start_payload
        self.cap_hit = False
        self.cap_remaining: list[dict[str, Any]] = []
        self.problems: dict[str, str] = {}
        self.added: list[str] = []
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9'})

    # ---- manifest ---------------------------------------------------------
    def files(self) -> dict[str, dict[str, Any]]:
        return self.m['files']

    def payload_bytes(self) -> int:
        return sum(int(e.get('size_bytes') or 0) for e in self.files().values())

    def exported_pages(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for key, entry in self.files().items():
            if '#export#' in key and self.has(key):
                slug = key.split('#', 1)[0]
                out[slug] = out.get(slug, 0) + int(entry.get('pages') or 0)
        return out

    @staticmethod
    def entry_ok(entry: dict[str, Any], base: Path) -> bool:
        path = base / entry['path']
        return path.is_file() and path.stat().st_size == entry.get('size_bytes')

    def has(self, key: str) -> bool:
        entry = self.files().get(key)
        return bool(entry) and self.entry_ok(entry, self.out)

    def save(self) -> None:
        files = self.files()
        self.m.update(file_count=len(files), payload_bytes=self.payload_bytes(), updated_at=now())
        write_atomic(self.manifest_path, json.dumps(self.m, ensure_ascii=False, indent=1).encode('utf-8'))

    def put(self, key: str, rel: str, body: bytes, ctype: str, url: str, **meta: Any) -> None:
        write_atomic(self.out / rel, body)
        old = int(self.files().get(key, {}).get('size_bytes') or 0)
        self.files()[key] = {'path': rel, 'source_url': url, 'size_bytes': len(body),
                             'sha256': sha256_bytes(body), 'content_type': ctype,
                             'fetched_at': now(), **meta}
        self.new_bytes += len(body) - old
        self.added.append(key)
        self.save()

    def report(self, *, force: bool = False) -> None:
        if self.trial or self.registry is None:
            return
        size = self.payload_bytes()
        if not force and time.time() - self.last_report < 600 and size - self.last_report_bytes < GB:
            return
        from ..progress import report_downloading

        report_downloading(self.registry, MATERIAL_ID, self.out, size, source_url=SOURCE_URL)
        self.last_report, self.last_report_bytes = time.time(), size

    # ---- http -------------------------------------------------------------
    def get(self, url: str) -> requests.Response:
        if self.max_requests is not None and self.requests >= self.max_requests:
            raise Stop(f'达到请求数上限 {self.max_requests}', 0)
        if self.last:
            wait = random.uniform(*GAP) - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
        self.requests += 1
        try:
            resp = self.session.get(url, timeout=(30, 300))
        except requests.RequestException as exc:
            self.last = time.time()
            raise Transient(f'{type(exc).__name__}: {exc}'[:300]) from exc
        self.last = time.time()
        body = resp.content
        reason = throttle_reason(resp.status_code, body)
        if reason and reason.startswith('正文含') and len(body) > 20000:
            # 大段 wikitext 自身可能出现“限制访问”等词；真正的限流页很短（首轮同样处理）。
            reason = None
        if reason:
            hit = trip(self.registry, url, reason) if self.registry is not None else None
            raise Stop(f'限流（{reason}）：{url} {hit or ""}'.strip(), 2)
        if resp.status_code >= 500:
            raise Transient(f'HTTP {resp.status_code}: {url}')
        if resp.status_code >= 400:
            raise Transient(f'HTTP {resp.status_code}: {url}')
        return resp

    @staticmethod
    def parse_json(resp: requests.Response) -> tuple[dict[str, Any] | None, str | None]:
        ctype = (resp.headers.get('Content-Type') or '').lower()
        body = resp.content
        if 'html' in ctype and len(body) < 20000:
            low = body.decode('utf-8', errors='ignore').lower()
            if hit := next((t for t in CAPTCHA_TEXTS if t.lower() in low), None):
                raise Stop(f'页面出现验证码（“{hit}”），停止且不绕过：{resp.url}', 3)
        try:
            data = resp.json()
        except ValueError:
            return None, 'not_json'
        return (data if isinstance(data, dict) else None), None

    @staticmethod
    def api_redirect(slug: str, resp: requests.Response) -> str | None:
        expected = f'https://wiki.biligame.com/{slug}/'
        if not resp.url.startswith(expected):
            return f'API 重定向到 {resp.url}（该 slug 无独立 wiki）'
        return None

    def fetch_siteinfo(self, slug: str) -> tuple[dict[str, Any] | None, str | None]:
        last = ''
        for _ in range(ATTEMPTS):
            try:
                resp = self.get(SITEINFO.format(slug=slug))
            except Transient as exc:
                last = str(exc)
                continue
            if reason := self.api_redirect(slug, resp):
                return None, reason
            data, why = self.parse_json(resp)
            if data is not None and data.get('query'):
                return data, None
            last = why or 'query 缺失'
            if why == 'not_json':
                return None, 'API 返回非 JSON（页面已下线或未开放）'
        return None, f'siteinfo 连续失败：{last}'

    def fetch_export(self, slug: str, cursor: str | None) -> tuple[str | None, str | None, str | None]:
        url = EXPORT.format(slug=slug) + (f'&gapcontinue={quote(cursor)}' if cursor else '')
        last = ''
        for _ in range(ATTEMPTS):
            try:
                resp = self.get(url)
            except Transient as exc:
                last = str(exc)
                continue
            if reason := self.api_redirect(slug, resp):
                return None, None, reason
            data, why = self.parse_json(resp)
            if data is None:
                last = why or '非 JSON 响应'
                continue
            text = (data.get('query') or {}).get('export')
            if isinstance(text, dict):
                text = text.get('*')
            if not text:
                last = 'export 字段为空'
                continue
            return text, (data.get('continue') or {}).get('gapcontinue'), None
        return None, None, f'导出连续失败：{last}'

    # ---- resume -----------------------------------------------------------
    @staticmethod
    def cursor(manifest: dict[str, Any], base: Path, slug: str) -> tuple[int, str | None, bool]:
        """(下一批号, gapcontinue, 是否已到末批)。只认可连续且文件大小一致的批次。"""
        n, cont = 0, None
        while True:
            entry = (manifest.get('files') or {}).get(f'{slug}#export#{n}')
            if not entry or not BiligameExports.entry_ok(entry, base):
                return n, cont, False
            cont = entry.get('next')
            n += 1
            if not cont:
                return n, None, True

    def siteinfo(self, slug: str) -> dict[str, Any] | None:
        if self.trial and self.seed_manifest:
            entry = (self.seed_manifest.get('files') or {}).get(f'{slug}#siteinfo')
            if entry and self.seed_manifest is not self.m:
                try:
                    return json.loads((self.seed_out / entry['path']).read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    pass
            sel = (self.seed_manifest.get('selection') or {}).get(slug)
            if sel and sel.get('articles') is not None:
                return {'query': {'statistics': {'articles': sel.get('articles')},
                                  'general': {'sitename': sel.get('sitename')}}}
        key = f'{slug}#siteinfo'
        if self.has(key):
            try:
                return json.loads((self.out / self.files()[key]['path']).read_text(encoding='utf-8'))
            except ValueError:
                return None
        return None

    def note_skip(self, slug: str, reason: str) -> None:
        ent = self.m['selection'].setdefault(slug, {'name': NAMES.get(slug)})
        ent.update(done=True, skip=reason)
        ent.pop('error', None)
        self.save()
        log.info('SKIP %s: %s', slug, reason)

    def note_problem(self, slug: str, reason: str) -> None:
        ent = self.m['selection'].setdefault(slug, {'name': NAMES.get(slug)})
        ent.update(done=False, error=reason)
        ent.pop('skip', None)
        self.problems[slug] = reason
        self.save()
        log.warning('PROBLEM %s: %s', slug, reason)

    def note_done(self, slug: str, info: dict[str, Any], batches: int) -> None:
        stats = ((info.get('query') or {}).get('statistics') or {})
        general = ((info.get('query') or {}).get('general') or {})
        ent = self.m['selection'].setdefault(slug, {'name': NAMES.get(slug)})
        pages = sum(int(e.get('pages') or 0) for k, e in self.files().items()
                    if k.startswith(f'{slug}#export#') and self.has(k))
        ent.update(done=True, batches=batches, exported_pages=pages, articles=stats.get('articles'),
                   pages=stats.get('pages'), images=stats.get('images'), sitename=general.get('sitename'))
        ent.pop('error', None)
        ent.pop('skip', None)
        self.save()
        log.info('DONE %s: %s pages in %s batches', slug, pages, batches)

    def remaining(self) -> tuple[int, list[tuple[str, int]]]:
        pages = self.exported_pages()
        per_site = []
        for slug in SITES:
            ent = self.m['selection'].get(slug) or {}
            if ent.get('skip'):
                continue
            left = max(0, int(ent.get('articles') or 0) - pages.get(slug, 0))
            if left:
                per_site.append((slug, left))
        return sum(n for _, n in per_site), per_site

    def crawl_site(self, slug: str) -> None:
        info = self.siteinfo(slug)
        if info is None:
            info, reason = self.fetch_siteinfo(slug)
            if info is None:
                if reason and (reason.startswith('API') or '重定向' in reason):
                    self.note_skip(slug, reason)
                else:
                    self.note_problem(slug, reason or 'siteinfo 失败')
                return
            key = f'{slug}#siteinfo'
            if not self.has(key):
                body = json.dumps(info, ensure_ascii=False).encode('utf-8')
                self.put(key, f'files/{slug}/siteinfo.json', body, 'application/json',
                         SITEINFO.format(slug=slug))
        stats = (info.get('query') or {}).get('statistics') or {}
        articles = int(stats.get('articles') or 0)
        if articles < MIN_ARTICLES and not (self.m['selection'].get(slug) or {}).get('exported_pages'):
            self.note_skip(slug, f'条目数 {articles} < {MIN_ARTICLES}（空站/建设初期）')
            return
        manifest, base = ((self.seed_manifest, self.seed_out) if self.trial and self.seed_manifest
                          else (self.m, self.out))
        n, cursor, complete = self.cursor(manifest, base, slug)
        if complete:
            self.note_done(slug, info, n)
            return
        log.info('RESUME %s from batch %s cursor %r', slug, n, cursor)
        while True:
            text, nxt, reason = self.fetch_export(slug, cursor)
            if text is None:
                if reason and (reason.startswith('API') or '重定向' in reason):
                    self.note_skip(slug, reason)
                else:
                    self.note_problem(slug, reason or '导出失败')
                return
            body = text.encode('utf-8')
            used = self.payload_bytes()
            if used + len(body) > self.max_bytes:
                self.cap_hit = True
                left, per_site = self.remaining()
                self.cap_remaining = [{'site': s, 'pages': p} for s, p in per_site]
                log.warning('CAP %s bytes; batch %s would add %s; remaining pages %s %s',
                            used, n, len(body), left, per_site)
                return
            url = EXPORT.format(slug=slug) + (f'&gapcontinue={quote(cursor)}' if cursor else '')
            self.put(f'{slug}#export#{n}', f'files/{slug}/export-{n:04d}.xml', body, 'text/xml', url,
                     next=nxt, pages=body.count(b'<page>'))
            log.info('BATCH %s #%s %s bytes %s pages next=%r', slug, n, len(body), body.count(b'<page>'), nxt)
            self.report()
            n += 1
            if self.trial:
                raise Stop(f'试跑完成：{slug} 第 {n - 1} 批 {len(body)} 字节', 0)
            if not nxt:
                break
            cursor = nxt
        self.note_done(slug, info, n)

    # ---- run / register ---------------------------------------------------
    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            if self.registry is not None:
                assert_open(self.registry, SOURCE_URL)
            self.report(force=True)
            for slug in (TRIAL_SITES if self.trial else SITES):
                self.crawl_site(slug)
                if self.cap_hit:
                    break
            out['finished'] = not self.problems and not self.cap_hit
            if self.cap_hit:
                out['exit'] = 4
                out['stopped'] = '达到单素材 20GB 上限'
        except SiteBlocked as exc:
            out['refused'] = str(exc)
        except Stop as exc:
            out['stopped'] = str(exc)
            out['exit'] = exc.code
            out['finished'] = False
        except Exception as exc:  # noqa: BLE001
            out['error'] = f'{type(exc).__name__}: {exc}'[:500]
            out['exit'] = 1
            out['finished'] = False
            log.exception('failed')
        finally:
            self.save()
            out['requests'] = self.requests
            out['bytes'] = self.payload_bytes()
            out['new_bytes'] = self.new_bytes
            out['added'] = self.added[-10:]
        return out

    def note(self, out: dict[str, Any]) -> tuple[str, str]:
        sel = self.m.get('selection') or {}
        by_site = self.exported_pages()
        exported = [s for s in by_site if by_site[s] > 0]
        pages = sum(by_site.values())
        unavailable = [s for s in SITES if (sel.get(s) or {}).get('skip')
                       and '条目数' not in str((sel.get(s) or {}).get('skip'))]
        empty = [s for s in SITES if '条目数' in str((sel.get(s) or {}).get('skip') or '')]
        failed = [s for s in SITES if (sel.get(s) or {}).get('error')]
        parts = [f'biligame wiki 音游偶像与少女企划类续采：{len(exported)} 站 wikitext 导出（{pages} 个主命名空间'
                 f'非重定向页，共 {self.payload_bytes()} 字节，本轮新增 {max(self.new_bytes, 0)} 字节）']
        if empty:
            parts.append('空站（<30 条）：' + '、'.join(empty))
        if unavailable:
            parts.append('站点不可用：' + '、'.join(f'{s}（{(sel.get(s) or {}).get("skip")}）' for s in unavailable))
        if failed:
            parts.append('仍未完成：' + '、'.join(f'{s}（{(sel.get(s) or {}).get("error")}）' for s in failed))
        if self.cap_hit:
            left, _ = self.remaining()
            avg = (self.payload_bytes() / pages) if pages else 0
            approx = left * avg / GB
            detail = '、'.join(f'{x["site"]} 约 {x["pages"]} 页' for x in self.cap_remaining)
            parts.append(f'已达单素材 20GB 上限，未取约 {left} 页（约 {approx:.1f}GB）：{detail}')
        if out.get('exit') == 2:
            parts.append('本轮遇限流已熔断并停止')
        if out.get('exit') == 3:
            parts.append('本轮遇验证码/登录页已停止，未绕过')
        if out.get('error'):
            parts.append('本轮异常：' + str(out['error']))
        status = ('downloaded' if out.get('finished') and not self.cap_hit and not self.problems
                  and out.get('exit') not in (2, 3) else 'partial')
        return status, '；'.join(parts)[:2000]

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        if self.registry is None:
            from ..codehub import CodeHubSkillDep

            self.registry = CodeHubSkillDep()
        status, note = self.note(out)
        exported = len(self.exported_pages())
        rec = {'device_id': self.registry.device_id, 'device_name': self.registry.device_name,
               'status': status, 'availability': 'windows_local', 'source_url': SOURCE_URL,
               'path': self.out.as_posix(), 'size_bytes': self.payload_bytes(),
               'manifest_path': self.manifest_path.as_posix(),
               'manifest_sha256': sha256_bytes(self.manifest_path.read_bytes()),
               'finished_at': now(), 'scope': {'items': exported, 'note': note}}
        return register_and_verify(self.registry, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.sd_4c7e6903af0c',
                                 description='biligame wiki 音游/少女企划类 MediaWiki 导出续采（可续跑，熔断即停）')
    ap.add_argument('--out', type=Path, help='首轮 originals/<id> 目录（默认按命名快照解析）')
    ap.add_argument('--max-bytes', type=int, default=MAX_BYTES)
    ap.add_argument('--max-requests', type=int, help='本轮最多 HTTP 请求数')
    args = ap.parse_args(argv)
    if sys.stdout is None:  # pythonw
        sys.stdout = open(os.devnull, 'w', encoding='utf-8')
    if sys.stderr is None:
        sys.stderr = sys.stdout
    sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
    sys.stderr.reconfigure(encoding='utf-8', line_buffering=True)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

    trial_n, trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    trial = bool(trial_n and trial_dir)
    official = args.out or package_out()
    if trial:
        out = Path(trial_dir)
        seed = read_json(official / 'manifest.json', {'files': {}, 'selection': {}})
        crawler = BiligameExports(None, out, max_bytes=args.max_bytes, max_requests=int(trial_n),
                                  trial=True, seed_manifest=seed, seed_out=official)
    else:
        registry = None
        try:
            from ..codehub import CodeHubSkillDep

            registry = CodeHubSkillDep()
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({'error': f'CodeHub init failed: {type(exc).__name__}: {exc}'}, ensure_ascii=False))
            return 1
        crawler = BiligameExports(registry, Path(args.out) if args.out else official,
                                  max_bytes=args.max_bytes, max_requests=args.max_requests)

    result = crawler.run()
    print(json.dumps({k: result.get(k) for k in ('finished', 'stopped', 'exit', 'refused', 'error',
                                                  'requests', 'bytes', 'new_bytes', 'added')},
                     ensure_ascii=False), flush=True)
    if trial:
        return 0 if crawler.added and result.get('exit') in (0, None) else 1
    if result.get('refused'):
        return 0
    reg = crawler.register(result)
    print(json.dumps({'registered': reg.get('registered'), 'error': reg.get('register_error'),
                      'scope': (reg.get('remote_record') or {}).get('scope')}, ensure_ascii=False), flush=True)
    if not reg.get('registered'):
        return 1
    return int(result.get('exit') or 0)


if __name__ == '__main__':
    raise SystemExit(main())
