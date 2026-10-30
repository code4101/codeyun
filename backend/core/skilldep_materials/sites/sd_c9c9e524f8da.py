"""Fusion 360 Gallery 数据集（sd-c9c9e524f8da）S3 归档续采。

首轮只取了仓库快照（originals/sd-c9c9e524f8da/files/
AutodeskAILab__Fusion360GalleryDataset.zip，95,088,143 字节）；数据本体在
``fusion-360-gallery-dataset.s3.us-west-2.amazonaws.com`` 的公开归档里。S3 桶不允许
ListObjects，因此归档清单取自仓库 README（首轮快照 ZIP 内）与
``tools/assembly_download/README.md``，大小按 Content-Length 固定记录，避免额外探测请求。

续采规则：

* 输出沿用首轮目录，文件落在 ``files/s3/<S3 Key>``；已存在且大小一致的文件直接跳过，
  ``.part`` 文件用 Range 续传。
* 请求间隔沿用首轮的 12 秒（不调快）；403/412/429/限流文案调用 ``site_guard.trip``
  熔断后停止；401/402/407 或验证码页视为需要登录/付费，停止且不写爬虫补偿。
* 单素材上限默认 20GB（含首轮快照）。当前清单总量约 27.3GB，按“主数据集优先，
  组装分卷按体积升序”取到上限，scope.note 写明剩余文件与字节数；提高 ``--max-bytes``
  后重跑即可继续。
* 结束用 ``register_and_verify`` 登记 ``downloaded`` 或 ``partial`` + ``scope.note`` 并读回。

试跑：同时设置 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与
``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时，只对前两个最小归档发 Range 请求（最多读取
256KB），产出写入该目录，不写正式目录、不登记 CodeHub。

CLI: ``uv run python -m backend.core.skilldep_materials.sites.sd_c9c9e524f8da``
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

import requests

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..site_guard import THROTTLE_TEXTS, SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-c9c9e524f8da'
SOURCE_URL = 'https://github.com/AutodeskAILab/Fusion360GalleryDataset'
S3_BASE = 'https://fusion-360-gallery-dataset.s3.us-west-2.amazonaws.com'
ROOT = Path(r'F:/data/m2610skilldep/设计/工业设计/Fusion 360 Gallery 数据集_sd-c9c9e524f8da/originals/sd-c9c9e524f8da')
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
MAGIC = {'zip': (b'PK\x03\x04', b'PK\x05\x06'), '7z': (b'7z\xbc\xaf\x27\x1c')}
FIRST_ROUND_ZIP = 'files/AutodeskAILab__Fusion360GalleryDataset.zip'

# key -> byte size (S3 Content-Length). 主数据集在 README 下载表；组装分卷在
# tools/assembly_download/README.md（a1.0.0_00 ... a1.0.0_10）。
TARGETS: tuple[tuple[str, str, int], ...] = (
    ('dataset', 'assembly/j1.0.0/j1.0.0.7z', 2975602672),
    ('dataset', 'reconstruction/r1.0.1/r1.0.1.zip', 2103449157),
    ('dataset', 'reconstruction/r1.0.1/r1.0.1_extrude_tools.zip', 159352814),
    ('dataset', 'reconstruction/r1.0.1/r1.0.1_regraph_05.zip', 43216187),
    ('dataset', 'segmentation/s2.0.1/s2.0.1.zip', 3326258457),
    ('dataset', 'segmentation/s2.0.1/s2.0.1_extended_step.zip', 506333119),
    ('assembly', 'assembly/a1.0.0/a1.0.0_00.7z', 2514242842),
    ('assembly', 'assembly/a1.0.0/a1.0.0_01.7z', 2211529612),
    ('assembly', 'assembly/a1.0.0/a1.0.0_02.7z', 2108715291),
    ('assembly', 'assembly/a1.0.0/a1.0.0_03.7z', 1975524796),
    ('assembly', 'assembly/a1.0.0/a1.0.0_04.7z', 1202111575),
    ('assembly', 'assembly/a1.0.0/a1.0.0_05.7z', 2091036039),
    ('assembly', 'assembly/a1.0.0/a1.0.0_06.7z', 1650695992),
    ('assembly', 'assembly/a1.0.0/a1.0.0_07.7z', 2093110875),
    ('assembly', 'assembly/a1.0.0/a1.0.0_08.7z', 1554411511),
    ('assembly', 'assembly/a1.0.0/a1.0.0_09.7z', 1315661285),
    ('assembly', 'assembly/a1.0.0/a1.0.0_10.7z', 1508431532),
)

log = logging.getLogger('sd_c9c9e524f8da')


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
    """主数据集优先；组装分卷按体积升序，先在 20GB 内多拿几个分卷。"""
    out = []
    for group, key, size in TARGETS:
        out.append({'group': group, 'key': key, 'url': f'{S3_BASE}/{key}',
                    'size': int(size), 'rel': f'files/s3/{key}'})
    return sorted(out, key=lambda t: (0 if t['group'] == 'dataset' else 1, t['size'], t['key']))


def archive_magic(key: str) -> tuple[bytes, ...]:
    return MAGIC['7z'] if key.lower().endswith('.7z') else MAGIC['zip']


def magic_ok(key: str, data: bytes) -> bool:
    return any(data.startswith(m) for m in archive_magic(key))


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
        self.initial_disk = self.disk_bytes()
        self.stats: dict[str, Any] = {
            'total_targets': len(TARGETS), 'total_bytes': sum(t[2] for t in TARGETS),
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
        if self.reg is not None:
            assert_open(self.reg, SOURCE_URL)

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
        self.manifest.update(file_count=sum(1 for e in self.manifest['targets'].values()
                                            if e.get('status') == 'downloaded'),
                             payload_bytes=self.payload_bytes(), updated_at=now())
        if not self.trial:
            _wj(self.mpath, self.manifest)

    def path_of(self, entry: dict[str, Any]) -> Path:
        return self.root / entry['rel']

    def have(self, entry: dict[str, Any]) -> bool:
        path = self.path_of(entry)
        if not path.is_file() or path.stat().st_size != entry['size']:
            return False
        with path.open('rb') as fh:
            return magic_ok(entry['key'], fh.read(8))

    def _pace(self) -> None:
        wait = self.last + GAP_SECONDS - time.time()
        if self.requests and wait > 0:
            time.sleep(wait)

    def _retry_wait(self) -> float:
        return random.uniform(*(TRIAL_RETRY_WAITS if self.trial else RETRY_WAITS))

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

    def _mark_done(self, entry: dict[str, Any], size: int, sha: str, ctype: str) -> None:
        self.manifest['targets'][entry['key']] = {
            'key': entry['key'], 'group': entry['group'], 'url': entry['url'], 'path': entry['rel'],
            'size_bytes': size, 'sha256': sha, 'content_type': ctype, 'status': 'downloaded',
            'fetched_at': now(),
        }
        self.save()

    def download(self, entry: dict[str, Any]) -> bool:
        if self.have(entry):
            self.consecutive_errors = 0
            return True
        size = int(entry['size'])
        dest = self.path_of(entry)
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + '.part')
        if dest.is_file() and not part.is_file():
            os.replace(dest, part)
        if part.is_file() and part.stat().st_size > size:
            part.unlink(missing_ok=True)
        offset = part.stat().st_size if part.is_file() else 0
        if offset == size:
            with part.open('rb') as fh:
                data = fh.read(8)
            if not magic_ok(entry['key'], data):
                part.unlink(missing_ok=True)
                offset = 0
            else:
                os.replace(part, dest)
                self._mark_done(entry, size, sha256_file(dest), '')
                self.stats['files_written'] += 1
                return True

        used = self.disk_bytes()
        additional = size - offset
        if used + additional > self.max_bytes:
            self.stats['over_cap'].append(entry['key'])
            self.stats['over_cap_bytes'] += additional
            return False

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
                resp.close()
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
                if reason := self._text_hit(body):
                    self._trip(entry['url'], reason)
                if hit := self._captcha_hit(body):
                    raise Stop(f'{entry["url"]} 出现验证码（{hit}），停止', 3)
                self.stats['failed'].append(f'{entry["key"]}：HTTP {status}')
                self.consecutive_errors += 1
                return False

            if offset and status != 206:
                offset = 0
                part.unlink(missing_ok=True)
            if not offset and status == 206:
                offset = 0
            mode = 'ab' if offset else 'wb'
            ctype = resp.headers.get('Content-Type', '')
            content_length = resp.headers.get('Content-Length')
            total_expected = offset + int(content_length) if content_length and content_length.isdigit() else size
            if total_expected != size:
                resp.close()
                part.unlink(missing_ok=True)
                self.stats['failed'].append(f'{entry["key"]}：大小不一致 {total_expected}/{size}')
                self.consecutive_errors += 1
                return False

            written = 0
            first = b''
            try:
                with part.open(mode) as fh:
                    for chunk in resp.iter_content(CHUNK):
                        if not chunk:
                            continue
                        if not first:
                            first = chunk[:65536]
                            if 'html' in ctype.lower() or first.lstrip().startswith(b'<!DOCTYPE') \
                                    or first.lstrip().lower().startswith(b'<html'):
                                hit = self._captcha_hit(first)
                                if hit:
                                    raise Stop(f'{entry["url"]} 出现验证码（{hit}），停止', 3)
                                if reason := self._text_hit(first):
                                    self._trip(entry['url'], reason)
                                raise Stop(f'{entry["url"]} 返回 HTML 而非归档', 1)
                            if offset == 0 and not magic_ok(entry['key'], first):
                                raise Stop(f'{entry["url"]} 返回内容不是 {entry["key"]} 归档', 1)
                        written += len(chunk)
                        if offset + written > size:
                            raise Stop(f'{entry["key"]} 响应超过预期大小 {size}', 1)
                        fh.write(chunk)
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

            if part.stat().st_size != size:
                self.stats['failed'].append(f'{entry["key"]}：下载不完整 {part.stat().st_size}/{size}')
                self.consecutive_errors += 1
                offset = part.stat().st_size if part.is_file() else 0
                continue
            os.replace(part, dest)
            self._mark_done(entry, size, sha256_file(dest), ctype)
            self.stats['files_written'] += 1
            self.stats['acquired_bytes'] += size
            self.consecutive_errors = 0
            log.info('获取 %s %s（累计 %s）', entry['key'], human(size), human(self.disk_bytes()))
            return True
        return False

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
                if self.consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                    raise Stop(f'连续 {self.consecutive_errors} 个文件失败，停止并登记 partial', 5)
        except SiteBlocked as exc:
            self.stopped, self.exit_code = str(exc), 2
            log.error('站点熔断：%s', exc)
        except Stop as exc:
            self.stopped, self.exit_code = str(exc), exc.code
            log.error('停止：%s', exc)
        except Exception as exc:  # noqa: BLE001
            self.stopped, self.exit_code = f'{type(exc).__name__}: {exc}', 1
            log.exception('失败：%s', exc)
        finally:
            self._summarize(plan)
            self.save()
        return self.summary()

    def _summarize(self, plan: list[dict[str, Any]]) -> None:
        pending = [e for e in plan if not self.have(e)]
        self.stats['acquired'] = len(plan) - len(pending)
        self.stats['pending'] = [e['key'] for e in pending]
        self.stats['pending_bytes'] = sum(e['size'] for e in pending)
        self.stats['over_cap'] = list(dict.fromkeys(self.stats['over_cap']))
        if not self.stats['over_cap']:
            self.stats['over_cap_bytes'] = 0

    def complete(self) -> bool:
        return not self.stats['pending'] and not self.stats['failed']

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
        got = self.stats['acquired']
        total = self.stats['total_targets']
        zip_path = self.root / FIRST_ROUND_ZIP
        kept = f'，含首轮仓库快照 {human(zip_path.stat().st_size)}' if zip_path.is_file() else '（本目录未见首轮快照）'
        text = (f'Fusion 360 Gallery S3 归档：本轮 {got}/{total} 个，目录 {human(self.disk_bytes())}{kept}。')
        if self.stats['pending']:
            text += f'余 {len(self.stats["pending"])} 个 {human(self.stats["pending_bytes"])} 未取：'
            text += '、'.join(f'{k}({human(s)})' for k, s in
                             [(e['key'], e['size']) for e in plan_targets() if e['key'] in self.stats['pending']])
            if self.stats['over_cap']:
                text += f'；其中 {len(self.stats["over_cap"])} 个受单素材 20GB 上限限制，余量 {human(self.stats["over_cap_bytes"])}，提高 --max-bytes 后可续采'
        if self.stats['failed']:
            text += f'；失败 {len(self.stats["failed"])} 个：' + '；'.join(self.stats['failed'][:5])
        if self.stopped:
            text += f'；停止原因：{self.stopped}'
        return text[:2000]

    def record(self) -> dict[str, Any]:
        self.save()
        status = 'downloaded' if self.complete() else 'partial'
        disk = self.disk_bytes()
        rec: dict[str, Any] = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name,
            'availability': 'windows_local', 'status': status,
            'path': self.root.as_posix(), 'size_bytes': disk,
            'manifest_path': self.mpath.as_posix(), 'manifest_sha256': sha256_file(self.mpath),
            'source_url': SOURCE_URL, 'finished_at': now(),
            'scope': {'items': self.stats['acquired'], 'note': self.note()},
        }
        total = self.stats['total_bytes']
        zip_path = self.root / FIRST_ROUND_ZIP
        if zip_path.is_file():
            total += zip_path.stat().st_size
        rec['total_bytes'] = total
        return rec

    def run_trial(self) -> dict[str, Any]:
        self.root.mkdir(parents=True, exist_ok=True)
        plan = plan_targets()[:2]
        written: list[dict[str, Any]] = []
        try:
            for entry in plan:
                if self.max_requests is not None and self.requests >= self.max_requests:
                    break
                try:
                    resp = self._request(entry['url'], headers={'Range': f'bytes=0-{TRIAL_CHUNK - 1}'},
                                         stream=True, timeout=120)
                except Transient as exc:
                    self.stats['failed'].append(f'{entry["key"]}：{exc}'[:300])
                    continue
                status = resp.status_code
                try:
                    self._check_status(resp, entry['url'])
                except Transient as exc:
                    self.stats['failed'].append(f'{entry["key"]}：{exc}'[:300])
                    continue
                if status not in (200, 206):
                    body = resp.content[:65536]
                    resp.close()
                    if hit := self._captcha_hit(body):
                        raise Stop(f'{entry["url"]} 出现验证码（{hit}），停止', 3)
                    if reason := self._text_hit(body):
                        self._trip(entry['url'], reason)
                    raise Stop(f'{entry["url"]} HTTP {status}', 1)
                try:
                    data = resp.raw.read(TRIAL_CHUNK, decode_content=True) if resp.raw else b''
                except Exception as exc:  # noqa: BLE001
                    resp.close()
                    raise Stop(f'{entry["url"]} 读取失败：{type(exc).__name__}', 1) from exc
                finally:
                    resp.close()
                if not data:
                    raise Stop(f'{entry["url"]} 返回空内容', 1)
                if not magic_ok(entry['key'], data[:8]):
                    if hit := self._captcha_hit(data):
                        raise Stop(f'{entry["url"]} 出现验证码（{hit}），停止', 3)
                    if reason := self._text_hit(data):
                        self._trip(entry['url'], reason)
                    raise Stop(f'{entry["url"]} 返回内容不是 {entry["key"]} 归档', 1)
                dest = self.path_of(entry).with_name(self.path_of(entry).name + '.trial-part')
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                written.append({'key': entry['key'], 'url': entry['url'], 'path': dest.as_posix(),
                                'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
                                'content_type': resp.headers.get('Content-Type', '')})
                self.stats['files_written'] += 1
        except SiteBlocked as exc:
            self.stopped, self.exit_code = str(exc), 2
        except Stop as exc:
            self.stopped, self.exit_code = str(exc), exc.code
        except Exception as exc:  # noqa: BLE001
            self.stopped, self.exit_code = f'{type(exc).__name__}: {exc}', 1
        index = {'material_id': MATERIAL_ID, 'trial': True, 'requests': self.requests,
                 'targets': len(plan), 'written': written, 'stopped': self.stopped,
                 'exit': self.exit_code, 'created_at': now()}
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
        prog='python -m backend.core.skilldep_materials.sites.sd_c9c9e524f8da',
        description='Fusion 360 Gallery S3 归档续采（12 秒间隔、20GB 上限、熔断即停）')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='本素材总字节上限（默认 20GB，含首轮快照）')
    parser.add_argument('--max-items', type=int, help='只取前 N 个待采文件（调试用，不登记）')
    parser.add_argument('--no-register', action='store_true', help='不登记 CodeHub')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

    trial_n, trial_dir = _trial_limits()
    if trial_n is not None and trial_dir is not None:
        crawler = Crawler(None, trial_dir, max_bytes=args.max_bytes, max_requests=trial_n, trial=True)
        out = crawler.run_trial()
        print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
        return 0 if out['files_written'] else 1

    if args.no_register:
        try:
            crawler = Crawler(None, args.root, max_bytes=args.max_bytes)
        except SiteBlocked as exc:
            print(json.dumps({'material_id': MATERIAL_ID, 'status': 'blocked', 'error': str(exc), 'exit': 2},
                             ensure_ascii=False, indent=1), flush=True)
            return 2
    else:
        from ..codehub import CodeHubSkillDep
        try:
            crawler = Crawler(CodeHubSkillDep(), args.root, max_bytes=args.max_bytes)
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
        crawler._summarize(plan)
        out = crawler.summary()
        print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
        return int(out.get('exit') or 0)

    out = crawler.run()
    if not args.no_register:
        try:
            rec = crawler.record()
            result = register_and_verify(crawler.reg, MATERIAL_ID, rec)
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
