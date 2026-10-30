"""星际争霸 2 官方天梯回放包（sd-d1530b0e91a9）续采。

首轮只取了仓库快照（``originals/sd-d1530b0e91a9/files/Blizzard__s2client-proto.zip``，
164,810 字节）。官方回放包不在仓库里，而在 Blizzard CDN：仓库 README 的
“Replay Packs” 一节给出两个公开 zip 直链，压缩包密码 ``iagreetotheeula`` 公开。
这不是列表 API，只有两个静态归档，且单个 Pack 2 已超过 20GB 单素材上限，因此
listing_crawl 的 JSON 列表模式不适用（其 ``_download`` 也不支持大文件 Range 续传）；
这里改用 sites 适配器，输出沿用首轮目录并跳过已下文件。

续采规则：

* 清单来自首轮仓库快照内 README.md 的 Replay Packs 两行；URL 与 Content-Length
  已按 CDN 实测固定（Pack 1 2,606,688,129 字节；Pack 2 47,436,219,964 字节）。
* 输出沿用首轮目录，文件落在 ``files/<归档名>``；已存在且大小一致的完整文件直接跳过，
  ``.part`` 用 HTTP Range 续传。
* 请求间隔沿用首轮的 12 秒（不调快）；403/412/429/限流文案调用 ``site_guard.trip``
  熔断后停止（退出码 2）；401/402/407 或验证码页视为需要登录/付费，停止且不绕过
  （退出码 3）。
* 单素材上限默认 20GB（含首轮快照）。两个包合计约 50.0GB，Pack 1 取完后 Pack 2
  按剩余额度最多取到上限，留在 ``.part`` 供下次 Range 续采；``scope.note`` 写明
  未取字节与余量。提高 ``--max-bytes`` 后重跑即可继续。
* 结束用 ``register_and_verify`` 登记 ``downloaded`` 或 ``partial`` + ``scope.note``
  并读回。

试跑：同时设置 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与
``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时，只对前两个归档各发一次 ``Range`` 请求
（最多读取 256KB），把探测字节和 ``trial-index.json`` 写入该目录，不写正式目录、
不登记 CodeHub。

CLI: ``uv run python -m backend.core.skilldep_materials.sites.sd_d1530b0e91a9``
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
from typing import Any

import requests

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..site_guard import THROTTLE_TEXTS, SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-d1530b0e91a9'
SOURCE_URL = 'https://github.com/Blizzard/s2client-proto'
CDN_BASE = 'https://blzdistsc2-a.akamaihd.net/ReplayPacks'
ROOT = Path(r'F:/data/m2610skilldep/游戏/电子策略游戏/星际争霸 2 官方天梯回放包_sd-d1530b0e91a9/originals/sd-d1530b0e91a9')
GAP_SECONDS = 12.0
GB = 1024 ** 3
MAX_BYTES = 20 * GB
CHUNK = 1 << 20
TRIAL_CHUNK = 256 * 1024
RETRY_WAITS = (60.0, 180.0)
TRIAL_RETRY_WAITS = (1.0, 2.0)
MAX_RETRIES = 2
MAX_CONSECUTIVE_ERRORS = 3
LOGIN_STATUSES = (401, 402, 407)
TRANSIENT_STATUSES = (500, 502, 503, 504)
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑块验证')
ZIP_MAGIC = (b'PK\x03\x04', b'PK\x05\x06')
FIRST_ROUND_ZIP = 'files/Blizzard__s2client-proto.zip'
FIRST_ROUND_BYTES = 164810

# README.md "Replay Packs" 两行；size 为 CDN 返回的 Content-Range 总字节。
PACKS: tuple[dict[str, Any], ...] = (
    {'name': '3.16.1 - Pack 1', 'key': '3.16.1-Pack_1-fix.zip',
     'url': f'{CDN_BASE}/3.16.1-Pack_1-fix.zip', 'size': 2606688129},
    {'name': '3.16.1 - Pack 2', 'key': '3.16.1-Pack_2.zip',
     'url': f'{CDN_BASE}/3.16.1-Pack_2.zip', 'size': 47436219964},
)
TOTAL_BYTES = sum(int(p['size']) for p in PACKS) + FIRST_ROUND_BYTES


class Stop(RuntimeError):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class Transient(RuntimeError):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def human(n: int) -> str:
    for unit, size in (('GB', GB), ('MB', 1024 ** 2), ('KB', 1024)):
        if n >= size:
            return f'{n / size:.2f}{unit}'
    return f'{n}B'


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


def plan_targets() -> list[dict[str, Any]]:
    return [{'group': 'replay', 'name': p['name'], 'key': p['key'], 'url': p['url'],
             'size': int(p['size']), 'rel': f'files/{p["key"]}'} for p in PACKS]


def _zip_head(data: bytes) -> bool:
    return any(data.startswith(m) for m in ZIP_MAGIC)


def _content_total(headers: Any, offset: int, status: int) -> int | None:
    """Total archive bytes from Content-Range, else offset + Content-Length."""
    cr = headers.get('Content-Range') or ''
    m = re.search(r'/(\d+)\s*$', cr)
    if m:
        return int(m.group(1))
    cl = headers.get('Content-Length')
    if cl and str(cl).isdigit():
        return int(cl) + (offset if status == 206 else 0)
    return None


def _content_range_total(headers: Any) -> int | None:
    m = re.search(r'/(\d+)\s*$', headers.get('Content-Range') or '')
    return int(m.group(1)) if m else None


class Crawler:
    def __init__(self, registry=None, root: Path = ROOT, *, max_bytes: int = MAX_BYTES,
                 max_requests: int | None = None, trial: bool = False):
        self.reg = registry
        self.root = Path(root)
        self.max_bytes = int(max_bytes)
        self.max_requests = max_requests
        self.trial = trial
        self.requests = 0
        self.last = 0.0
        self.consecutive_errors = 0
        self.stopped: str | None = None
        self.exit_code = 0
        self.stats: dict[str, Any] = {
            'total_targets': len(PACKS), 'total_bytes': sum(int(p['size']) for p in PACKS),
            'acquired': 0, 'acquired_bytes': 0, 'pending': [], 'pending_bytes': 0,
            'over_cap': [], 'over_cap_bytes': 0, 'failed': [], 'files_written': 0,
        }
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': USER_AGENT})
        self.mpath = self.root / 'resume-manifest.json'
        self.manifest: dict[str, Any] = _rj(self.mpath, {}) or {}
        self.manifest.setdefault('material_id', MATERIAL_ID)
        self.manifest.setdefault('source_page', SOURCE_URL)
        if not isinstance(self.manifest.get('targets'), dict):
            self.manifest['targets'] = {}
        self.reporter = None
        if self.reg is not None and not self.trial:
            from ..progress import ProgressReporter

            self.reporter = ProgressReporter(
                self.reg, MATERIAL_ID, self.root, source_url=SOURCE_URL, total_bytes=TOTAL_BYTES,
                announce=True, scope=lambda: {'items': self.stats['acquired'], 'note': self.note()[:1000]})
            assert_open(self.reg, SOURCE_URL)
            assert_open(self.reg, PACKS[0]['url'])

    # -- bookkeeping -------------------------------------------------------
    def disk_bytes(self) -> int:
        if not self.root.exists():
            return 0
        total = 0
        for p in self.root.rglob('*'):
            if p.is_file() and not p.name.endswith(('.tmp', '.trial-part')):
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
        return total

    def payload_bytes(self) -> int:
        return sum(int(e.get('size_bytes') or 0) for e in self.manifest['targets'].values()
                   if e.get('status') == 'downloaded')

    def save(self) -> None:
        self.manifest.update(
            file_count=sum(1 for e in self.manifest['targets'].values() if e.get('status') == 'downloaded'),
            payload_bytes=self.payload_bytes(), updated_at=now())
        if not self.trial:
            _wj(self.mpath, self.manifest)

    def path_of(self, entry: dict[str, Any]) -> Path:
        return self.root / entry['rel']

    def part_of(self, entry: dict[str, Any]) -> Path:
        dest = self.path_of(entry)
        return dest.with_name(dest.name + '.part')

    def have(self, entry: dict[str, Any]) -> bool:
        saved = self.manifest['targets'].get(entry['key']) or {}
        path = self.path_of(entry)
        if saved.get('status') != 'downloaded' or not path.is_file():
            return False
        size = int(saved.get('size_bytes') or 0)
        if path.stat().st_size != size or not size:
            return False
        with path.open('rb') as fh:
            return _zip_head(fh.read(8))

    def _pace(self) -> None:
        wait = self.last + GAP_SECONDS - time.time()
        if self.requests and wait > 0:
            time.sleep(wait)

    def _retry_wait(self) -> float:
        return random.uniform(*(TRIAL_RETRY_WAITS if self.trial else RETRY_WAITS))

    # -- http --------------------------------------------------------------
    def _request(self, url: str, *, headers: dict[str, str] | None = None,
                 stream: bool = False, timeout: Any = 120) -> requests.Response:
        if self.reg is not None and self.requests and self.requests % 25 == 0:
            assert_open(self.reg, url)
        if self.max_requests is not None and self.requests >= self.max_requests:
            raise Stop(f'已达到请求上限 {self.max_requests}', 0)
        self._pace()
        self.requests += 1
        try:
            resp = self.session.get(url, headers=headers or {}, stream=stream, timeout=timeout,
                                    allow_redirects=True)
        except requests.RequestException as exc:
            self.last = time.time()
            raise Transient(f'{type(exc).__name__}: {exc}'[:300]) from exc
        self.last = time.time()
        return resp

    def _trip(self, url: str, reason: str) -> None:
        record = trip(self.reg, url, reason) if self.reg is not None else {'tripped': False, 'trial': True}
        raise Stop(f'站点限流熔断：{reason} {url} -> {record}', 2)

    @staticmethod
    def _text_hit(data: bytes) -> str | None:
        head = data[:65536].decode('utf-8', errors='ignore')
        return next((f'正文含「{t}」' for t in THROTTLE_TEXTS if t in head), None)

    @staticmethod
    def _captcha_hit(data: bytes) -> str | None:
        head = data[:65536].decode('utf-8', errors='ignore').lower()
        return next((t for t in CAPTCHA_TEXTS if t.lower() in head), None)

    def _check_status(self, resp: requests.Response, url: str) -> None:
        status = resp.status_code
        if status in (403, 412, 429):
            body = resp.content[:65536]
            resp.close()
            self._trip(url, throttle_reason(status, body) or f'HTTP {status}')
        if status in LOGIN_STATUSES:
            resp.close()
            raise Stop(f'{url} 需要登录/付费（HTTP {status}），停止且不写补偿爬虫', 3)
        if status in TRANSIENT_STATUSES:
            body = resp.content[:65536]
            resp.close()
            if reason := self._text_hit(body):
                self._trip(url, reason)
            raise Transient(f'HTTP {status}')

    def _check_body(self, first: bytes, ctype: str, url: str, *, offset: int) -> None:
        """Reject an error/login/captcha page served instead of zip bytes."""
        html = 'html' in (ctype or '').lower() or first.lstrip()[:15].lower().startswith(
            (b'<!doctype', b'<html'))
        if not html:
            return
        if hit := self._captcha_hit(first):
            raise Stop(f'{url} 出现验证码（{hit}），停止', 3)
        if reason := self._text_hit(first):
            self._trip(url, reason)
        raise Stop(f'{url} 返回 HTML 而非回放包', 1)

    # -- downloading -------------------------------------------------------
    def _finalize(self, entry: dict[str, Any], part: Path, size: int, ctype: str) -> None:
        with part.open('rb') as fh:
            if not _zip_head(fh.read(8)):
                part.unlink(missing_ok=True)
                raise Stop(f'{entry["key"]} 已取文件不是 zip，删除后重跑', 1)
        dest = self.path_of(entry)
        os.replace(part, dest)
        self.manifest['targets'][entry['key']] = {
            'key': entry['key'], 'name': entry['name'], 'url': entry['url'], 'path': entry['rel'],
            'size_bytes': size, 'sha256': sha256_file(dest), 'content_type': ctype,
            'status': 'downloaded', 'fetched_at': now(),
        }
        self.stats['files_written'] += 1
        self.stats['acquired_bytes'] += size
        self.save()

    def _mark_partial(self, entry: dict[str, Any], part: Path, total: int, ctype: str,
                      remaining: int) -> None:
        size = part.stat().st_size if part.is_file() else 0
        self.manifest['targets'][entry['key']] = {
            'key': entry['key'], 'name': entry['name'], 'url': entry['url'], 'path': entry['rel'],
            'size_bytes': size, 'expected_bytes': total, 'remaining_bytes': remaining,
            'content_type': ctype, 'status': 'partial', 'fetched_at': now(),
        }
        self.stats['over_cap'].append(entry['key'])
        self.stats['over_cap_bytes'] += remaining
        self.stopped = (f'单素材上限 {human(self.max_bytes)} 已达：{entry["key"]} 已取 {human(size)}，'
                        f'余 {human(remaining)}（提高 --max-bytes 后重跑续采）')
        self.exit_code = 4
        self.save()

    def download(self, entry: dict[str, Any]) -> bool:
        if self.have(entry):
            self.consecutive_errors = 0
            return True
        known = int(entry.get('size') or 0)
        dest, part = self.path_of(entry), self.part_of(entry)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.is_file() and not part.is_file():
            os.replace(dest, part)
        if part.is_file() and known and part.stat().st_size > known:
            part.unlink(missing_ok=True)
        offset = part.stat().st_size if part.is_file() else 0
        if known and offset == known:
            with part.open('rb') as fh:
                if _zip_head(fh.read(8)):
                    self._finalize(entry, part, known, '')
                    return True
            part.unlink(missing_ok=True)
            offset = 0

        for attempt in range(MAX_RETRIES + 1):
            headers = {'Range': f'bytes={offset}-'} if offset else {}
            try:
                resp = self._request(entry['url'], headers=headers, stream=True, timeout=120)
            except Transient as exc:
                if attempt >= MAX_RETRIES:
                    self.stats['failed'].append(f'{entry["key"]}：{exc}'[:300])
                    self.consecutive_errors += 1
                    return False
                time.sleep(self._retry_wait())
                continue

            status = resp.status_code
            if status == 416 and offset:
                total = _content_range_total(resp.headers)
                resp.close()
                if total and offset == total:
                    self._finalize(entry, part, total, '')
                    return True
                part.unlink(missing_ok=True)
                offset = 0
                continue
            try:
                self._check_status(resp, entry['url'])
            except Transient as exc:
                if attempt >= MAX_RETRIES:
                    self.stats['failed'].append(f'{entry["key"]}：{exc}'[:300])
                    self.consecutive_errors += 1
                    return False
                time.sleep(self._retry_wait())
                continue
            if status not in (200, 206):
                body = resp.content[:65536]
                resp.close()
                if hit := self._captcha_hit(body):
                    raise Stop(f'{entry["url"]} 出现验证码（{hit}），停止', 3)
                if reason := self._text_hit(body):
                    self._trip(entry['url'], reason)
                self.stats['failed'].append(f'{entry["key"]}：HTTP {status}')
                self.consecutive_errors += 1
                return False

            if offset and status != 206:
                offset = 0  # server ignored Range
                part.unlink(missing_ok=True)
            total = _content_total(resp.headers, offset, status) or known
            if not total:
                resp.close()
                part.unlink(missing_ok=True)
                self.stats['failed'].append(f'{entry["key"]}：响应未给出总字节')
                self.consecutive_errors += 1
                return False
            entry['size'] = total

            used_other = self.disk_bytes() - offset
            allowed_total = self.max_bytes - used_other
            if allowed_total <= offset:
                resp.close()
                self._mark_partial(entry, part, total, resp.headers.get('Content-Type', ''),
                                   max(0, total - offset))
                return False
            writable = total - offset
            capped = total > allowed_total
            if capped:
                writable = allowed_total - offset

            ctype = resp.headers.get('Content-Type', '')
            mode = 'ab' if offset else 'wb'
            written = 0
            first = b''
            try:
                with part.open(mode) as fh:
                    for chunk in resp.iter_content(CHUNK):
                        if not chunk:
                            continue
                        if not first:
                            first = chunk[:65536]
                            self._check_body(first, ctype, entry['url'], offset=offset)
                            if offset == 0 and not _zip_head(first):
                                raise Stop(f'{entry["url"]} 返回内容不是 zip 回放包', 1)
                        if written + len(chunk) > writable:
                            chunk = chunk[:max(0, writable - written)]
                        if chunk:
                            fh.write(chunk)
                            written += len(chunk)
                            if self.reporter is not None:
                                self.reporter.update(written)
                        if written >= writable:
                            break
            except Stop:
                resp.close()
                part.unlink(missing_ok=True)
                raise
            except Exception as exc:  # noqa: BLE001
                resp.close()
                if attempt >= MAX_RETRIES:
                    self.stats['failed'].append(f'{entry["key"]}：{type(exc).__name__}: {exc}'[:300])
                    self.consecutive_errors += 1
                    return False
                time.sleep(self._retry_wait())
                offset = part.stat().st_size if part.is_file() else 0
                continue
            finally:
                resp.close()

            new_size = offset + written
            if capped and new_size >= allowed_total:
                self._mark_partial(entry, part, total, ctype, total - new_size)
                return False
            if new_size != total:
                self.stats['failed'].append(f'{entry["key"]}：下载不完整 {new_size}/{total}')
                self.consecutive_errors += 1
                offset = new_size
                if attempt >= MAX_RETRIES:
                    return False
                time.sleep(self._retry_wait())
                continue
            self._finalize(entry, part, total, ctype)
            self.consecutive_errors = 0
            return True
        return False

    # -- run / register ----------------------------------------------------
    def run(self) -> dict[str, Any]:
        plan = plan_targets()
        try:
            for entry in plan:
                if self.have(entry):
                    self.consecutive_errors = 0
                    continue
                try:
                    self.download(entry)
                except SiteBlocked as exc:
                    raise Stop(str(exc), 2) from exc
                except Stop:
                    raise
                if self.stopped:
                    break
                if self.consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                    raise Stop(f'连续 {self.consecutive_errors} 个文件失败，停止并登记 partial', 5)
        except SiteBlocked as exc:
            self.stopped, self.exit_code = str(exc), 2
        except Stop as exc:
            self.stopped, self.exit_code = str(exc), exc.code
        except Exception as exc:  # noqa: BLE001
            self.stopped, self.exit_code = f'{type(exc).__name__}: {exc}', 1
        finally:
            if self.reporter is not None:
                self.reporter.close()
            self._summarize(plan)
            self.save()
        return self.summary()

    def _summarize(self, plan: list[dict[str, Any]]) -> None:
        pending = [e for e in plan if not self.have(e)]
        self.stats['acquired'] = len(plan) - len(pending)
        self.stats['pending'] = [e['key'] for e in pending]
        self.stats['pending_bytes'] = sum(int(e['size']) for e in pending)
        self.stats['over_cap'] = list(dict.fromkeys(self.stats['over_cap']))

    def complete(self) -> bool:
        return not self.stats['pending'] and not self.stats['failed'] and not self.stopped

    def summary(self) -> dict[str, Any]:
        return {
            'material_id': MATERIAL_ID, 'requests': self.requests,
            'total_targets': self.stats['total_targets'], 'total_bytes': self.stats['total_bytes'],
            'acquired': self.stats['acquired'], 'acquired_bytes': self.stats['acquired_bytes'],
            'pending': len(self.stats['pending']), 'pending_bytes': self.stats['pending_bytes'],
            'over_cap': self.stats['over_cap'][:20], 'over_cap_bytes': self.stats['over_cap_bytes'],
            'failed': self.stats['failed'][:20], 'files_written': self.stats['files_written'],
            'payload_bytes': self.payload_bytes(), 'disk_bytes': self.disk_bytes(),
            'stopped': self.stopped, 'exit': self.exit_code,
        }

    def note(self) -> str:
        got, total = self.stats['acquired'], self.stats['total_targets']
        snapshot = self.root / FIRST_ROUND_ZIP
        kept = (f'含首轮仓库快照 {human(snapshot.stat().st_size)}' if snapshot.is_file()
                else '本目录未见首轮仓库快照')
        text = (f'官方回放包 {got}/{total} 个已取，目录 {human(self.disk_bytes())}（{kept}）。')
        partial = [e for e in self.manifest['targets'].values() if e.get('status') == 'partial']
        if partial:
            text += '；'.join(
                f'{e["key"]} 已取 {human(int(e.get("size_bytes") or 0))}/'
                f'{human(int(e.get("expected_bytes") or 0))}，余 {human(int(e.get("remaining_bytes") or 0))}'
                for e in partial) + '。'
        partial_keys = {e['key'] for e in partial}
        pending = [e for e in plan_targets()
                   if e['key'] in self.stats['pending'] and e['key'] not in partial_keys]
        if pending:
            text += '未取：' + '、'.join(f'{e["key"]}（{human(e["size"])}）' for e in pending) + '。'
        if self.stats['over_cap']:
            text += (f'受单素材 {human(self.max_bytes)} 上限限制，余量 '
                     f'{human(self.stats["over_cap_bytes"])}；提高 --max-bytes 后重跑可 Range 续采。')
        if self.stats['failed']:
            text += '失败：' + '；'.join(self.stats['failed'][:5]) + '。'
        if self.stopped:
            text += f'停止原因：{self.stopped}。'
        return text[:2000]

    def record(self) -> dict[str, Any]:
        self.save()
        status = 'downloaded' if self.complete() else 'partial'
        total = sum(int(p['size']) for p in PACKS)
        snapshot = self.root / FIRST_ROUND_ZIP
        if snapshot.is_file():
            total += snapshot.stat().st_size
        return {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name,
            'availability': 'windows_local', 'status': status,
            'path': self.root.as_posix(), 'size_bytes': self.disk_bytes(),
            'manifest_path': self.mpath.as_posix(), 'manifest_sha256': sha256_file(self.mpath),
            'source_url': SOURCE_URL, 'finished_at': now(), 'total_bytes': total,
            'scope': {'items': self.stats['acquired'], 'note': self.note()},
        }

    # -- trial -------------------------------------------------------------
    def _probe(self, entry: dict[str, Any]) -> dict[str, Any]:
        """One Range probe of a pack; transient read hiccups raise ``Transient`` for the caller to retry."""
        resp = self._request(entry['url'], headers={'Range': f'bytes=0-{TRIAL_CHUNK - 1}'},
                             stream=True, timeout=120)
        status = resp.status_code
        try:
            self._check_status(resp, entry['url'])
            if status not in (200, 206):
                body = resp.content[:65536]
                if hit := self._captcha_hit(body):
                    raise Stop(f'{entry["url"]} 出现验证码（{hit}），停止', 3)
                if reason := self._text_hit(body):
                    self._trip(entry['url'], reason)
                raise Stop(f'{entry["url"]} HTTP {status}', 1)
            try:
                data = resp.raw.read(TRIAL_CHUNK, decode_content=True) if resp.raw else b''
            except Exception as exc:  # noqa: BLE001
                raise Transient(f'{type(exc).__name__}: {exc}'[:300]) from exc
            ctype = resp.headers.get('Content-Type', '')
            content_range = resp.headers.get('Content-Range')
            total = _content_total(resp.headers, 0, status)
        finally:
            resp.close()
        if not data:
            raise Transient('返回空内容')
        if not _zip_head(data[:8]):
            if hit := self._captcha_hit(data):
                raise Stop(f'{entry["url"]} 出现验证码（{hit}），停止', 3)
            if reason := self._text_hit(data):
                self._trip(entry['url'], reason)
            raise Stop(f'{entry["url"]} 返回内容不是 zip 回放包', 1)
        dest = self.root / f'{entry["key"]}.probe.bin'
        dest.write_bytes(data)
        return {'key': entry['key'], 'url': entry['url'], 'path': dest.as_posix(),
                'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
                'content_type': ctype, 'content_range': content_range, 'total_bytes': total}

    def run_trial(self) -> dict[str, Any]:
        self.root.mkdir(parents=True, exist_ok=True)
        plan = plan_targets()
        written: list[dict[str, Any]] = []
        try:
            for entry in plan:
                if self.max_requests is not None and self.requests >= self.max_requests:
                    break
                for attempt in range(MAX_RETRIES + 1):
                    if self.max_requests is not None and self.requests >= self.max_requests:
                        break
                    try:
                        info = self._probe(entry)
                    except Transient as exc:
                        if attempt >= MAX_RETRIES:
                            self.stats['failed'].append(f'{entry["key"]}：{exc}'[:300])
                            break
                        time.sleep(self._retry_wait())
                        continue
                    written.append(info)
                    self.stats['files_written'] += 1
                    break
        except SiteBlocked as exc:
            self.stopped, self.exit_code = str(exc), 2
        except Stop as exc:
            self.stopped, self.exit_code = str(exc), exc.code
        except Exception as exc:  # noqa: BLE001
            self.stopped, self.exit_code = f'{type(exc).__name__}: {exc}', 1
        index = {'material_id': MATERIAL_ID, 'trial': True, 'requests': self.requests,
                 'targets': len(plan), 'written': written, 'failed': self.stats['failed'],
                 'stopped': self.stopped, 'exit': self.exit_code, 'created_at': now()}
        _wj(self.root / 'trial-index.json', index)
        return {**index, 'files_written': len(written),
                'payload_bytes': sum(w['bytes'] for w in written),
                'disk_bytes': self.disk_bytes()}


def _trial_limits() -> tuple[int | None, Path | None]:
    raw_n, raw_dir = os.environ.get('SKILLDEP_RESUME_TRIAL'), os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if not raw_n or not raw_dir:
        return None, None
    try:
        limit = max(1, int(raw_n))
    except ValueError:
        limit = 1
    return limit, Path(raw_dir)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='python -m backend.core.skilldep_materials.sites.sd_d1530b0e91a9',
        description='星际争霸 2 官方回放包续采（12 秒间隔、20GB 上限、熔断即停）')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='本素材总字节上限（默认 20GB，含首轮快照）')
    parser.add_argument('--max-items', type=int, help='只取前 N 个待采文件（调试用，不登记）')
    parser.add_argument('--no-register', action='store_true', help='不登记 CodeHub')
    args = parser.parse_args(argv)

    trial_n, trial_dir = _trial_limits()
    if trial_n is not None and trial_dir is not None:
        crawler = Crawler(None, trial_dir, max_bytes=args.max_bytes, max_requests=trial_n, trial=True)
        out = crawler.run_trial()
        print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
        return 0 if out.get('files_written') else 1

    registry = None
    if not args.no_register:
        from ..codehub import CodeHubSkillDep

        registry = CodeHubSkillDep()
    try:
        crawler = Crawler(registry, args.root, max_bytes=args.max_bytes)
    except SiteBlocked as exc:
        print(json.dumps({'material_id': MATERIAL_ID, 'status': 'blocked', 'error': str(exc), 'exit': 2},
                         ensure_ascii=False, indent=1), flush=True)
        return 2

    if args.max_items is not None:
        plan = plan_targets()
        todo = [e for e in plan if not crawler.have(e)]
        for entry in todo[:max(0, args.max_items)]:
            try:
                crawler.download(entry)
            except SiteBlocked as exc:
                crawler.stopped, crawler.exit_code = str(exc), 2
                break
            except Stop as exc:
                crawler.stopped, crawler.exit_code = str(exc), exc.code
                break
            if crawler.stopped:
                break
        crawler._summarize(plan)
        crawler.save()
        out = crawler.summary()
        print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
        return int(out.get('exit') or 0)

    out = crawler.run()
    if registry is not None:
        try:
            rec = crawler.record()
            result = register_and_verify(registry, MATERIAL_ID, rec)
            remote = result.get('remote_record') or {}
            out['status'] = rec['status']
            out['register'] = {k: v for k, v in result.items() if k != 'remote_record'}
            out['read_back'] = {'status': remote.get('status'), 'size_bytes': remote.get('size_bytes'),
                                'scope_items': (remote.get('scope') or {}).get('items'),
                                'scope_note': (remote.get('scope') or {}).get('note')}
            if not result.get('registered'):
                out['exit'] = 1
        except Exception as exc:  # noqa: BLE001
            out['register'] = {'registered': False, 'register_error': f'{type(exc).__name__}: {exc}'[:500]}
            out['exit'] = 1
    print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
    return int(out.get('exit') or 0)


if __name__ == '__main__':
    raise SystemExit(main())
