"""中证指数编制方案与样本数据（sd-09d2c22566be）续采爬虫。

首轮（old-materials-cc/scripts/dl_csindex.py）已取 3017 条指数列表，但只处理了 459 个指数；
本适配器沿用 D:/skilldep-work/dl-2/F3/state/csindex-sd-09d2c22566be.json 与
F:/data/.../originals 目录，只续未处理的指数，顺序为非定制优先、列表原序。

每条指数取两个文件：
  编制方案 PDF：https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/indices/detail/files/zh_CN/{code}_Index_Methodology_cn.pdf
  样本权重表：https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/closeweight/{code}closeweight.xls

全站串行，请求间隔 10–16 秒（与首轮一致，不调快）。403/412/429 或限流文案立即
site_guard.trip 熔断并停（退出码 2）；验证码/登录页停且不熔断（退出码 3）；
单素材上限 20GB，达到即停（退出码 4）。结束（非试跑）登记 downloaded 或 partial +
scope.note 并读回。

用法：uv run python -m backend.core.skilldep_materials.sites.sd_09d2c22566be
试跑：SKILLDEP_RESUME_TRIAL 与 SKILLDEP_RESUME_TRIAL_DIR 同时设置时，只发不超过该数量的请求，
产出写入该目录，不写正式目录、不登记 CodeHub。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import random
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..progress import report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-09d2c22566be'
SOURCE_URL = 'https://www.csindex.com.cn/#/indices/family/list'
LIST_URL = 'https://www.csindex.com.cn/csindex-home/index-list/query-index-item'
OSS = 'https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads'
PKG = Path('F:/data/m2610skilldep/金融/股票研究/中证指数编制方案与样本数据_sd-09d2c22566be')
FORMAL_STATE = Path('D:/skilldep-work/dl-2/F3/state/csindex-sd-09d2c22566be.json')
FILTER = {k: None for k in ('ifCustomized', 'ifTracked', 'ifWeightCapped', 'indexCompliance', 'hotSpot',
                            'indexClassify', 'currency', 'region', 'indexSeries', 'undefined')}

GAP = (10.0, 16.0)
RETRY_FORMAL = (60.0, 180.0)
RETRY_TRIAL = (1.0, 2.0)
MAX_RETRIES = 2
GB = 1024 ** 3
MAX_BYTES = 20 * GB
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证', '登录', 'sign in', 'log in')
log = logging.getLogger('sd_09d2c22566be')


class Stop(RuntimeError):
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
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else default


def dir_bytes(root: Path) -> int:
    total = 0
    if root.exists():
        for base, _d, files in os.walk(root):
            for name in files:
                try:
                    total += os.stat(os.path.join(base, name)).st_size
                except OSError:
                    pass
    return total


class CsindexCrawler:
    def __init__(self, registry, *, pkg: Path, state: Path, max_bytes: int = MAX_BYTES,
                 max_requests: int | None = None, trial: bool = False):
        self.reg = registry
        self.pkg = Path(pkg)
        self.root = self.pkg / 'originals'
        self.state_path = Path(state)
        self.max_bytes = max_bytes
        self.max_requests = max_requests
        self.trial = trial
        self.retry_wait = RETRY_TRIAL if trial else RETRY_FORMAL
        self.session = requests.Session()
        self.session.headers['User-Agent'] = USER_AGENT
        self.session.trust_env = True
        self.last = 0.0
        self.n = 0
        self.stored = 0
        self.stopped: str | None = None
        self.exit_code = 0
        self._prev_page_keys = None

        if self.state_path.is_file():
            self.st = _rj(self.state_path, {})
        else:
            self.st = {}
        self.st.setdefault('indices', {})
        self.st.setdefault('created', now())
        self.indices = self.st['indices']
        self.used = dir_bytes(self.root)

    # ---- network ---------------------------------------------------------
    def _request(self, method: str, url: str, *, referer: str, json_body: Any = None,
                 expect_body: bool = True) -> requests.Response:
        if self.max_requests is not None and self.n >= self.max_requests:
            raise Stop('达到 --max-requests 上限', 0)
        exc_last: Exception | None = None
        for _attempt in range(MAX_RETRIES + 1):
            if self.max_requests is not None and self.n >= self.max_requests:
                raise Stop('达到 --max-requests 上限', 0)
            wait = self.last + random.uniform(*GAP) - time.time()
            if wait > 0:
                time.sleep(wait)
            self.n += 1
            self.last = time.time()
            try:
                if json_body is not None:
                    r = self.session.post(url, json=json_body, headers={'Referer': referer}, timeout=(30, 120))
                else:
                    r = self.session.get(url, headers={'Referer': referer}, timeout=(30, 120))
            except requests.RequestException as exc:
                exc_last = exc
                time.sleep(random.uniform(*self.retry_wait))
                continue
            ctype = (r.headers.get('Content-Type') or '').lower()
            is_text = ('html' in ctype or 'text' in ctype or 'json' in ctype
                       or r.content.lstrip()[:15].lower().startswith((b'<!doctype', b'<html', b'{', b'[')))
            reason = throttle_reason(r.status_code, r.content if is_text else None, expect_body=expect_body and is_text)
            # status-based throttle always counts
            if reason is None and r.status_code in (403, 412, 429):
                reason = f'HTTP {r.status_code}'
            if reason:
                if self.reg is not None:
                    trip(self.reg, url, reason)
                raise Stop(f'限流熔断 {reason}: {url}', 2)
            if r.status_code == 200 and is_text:
                head = r.content[:65536].decode('utf-8', errors='ignore').lower()
                if any(t.lower() in head for t in CAPTCHA_TEXTS):
                    raise Stop(f'验证码/登录页，停止且不绕过：{url}', 3)
            if r.status_code in (500, 502, 503, 504):
                time.sleep(random.uniform(*self.retry_wait))
                continue
            return r
        raise Stop(f'网络/5xx 连续失败 {url}: {exc_last}', 5)

    # ---- list ------------------------------------------------------------
    def fetch_list(self) -> None:
        page = 1
        while True:
            if self.max_requests is not None and self.n >= self.max_requests:
                break
            body = {'sorter': {'sortField': 'null', 'sortOrder': None},
                    'pager': {'pageNum': page, 'pageSize': 100},
                    'indexFilter': FILTER}
            r = self._request('POST', LIST_URL, referer='https://www.csindex.com.cn/', json_body=body,
                              expect_body=True)
            try:
                j = r.json()
            except ValueError as exc:
                raise Stop(f'列表页非 JSON：{r.content[:80]!r}', 5) from exc
            if not isinstance(j, dict) or not j.get('data'):
                raise Stop(f'列表页空或异常：{r.content[:80]!r}', 5)
            self.root.mkdir(parents=True, exist_ok=True)
            (self.root / 'list').mkdir(parents=True, exist_ok=True)
            (self.root / 'list' / f'page-{page:03d}.json').write_bytes(r.content)
            for row in j['data']:
                self.indices.setdefault(row['indexCode'], {'row': row, 'pos': len(self.indices)})
            total = int(j.get('total') or 0)
            self.st['list_total'] = total
            pages = -(-total // 100) if total else 1
            if page >= pages:
                self.st['list_done'] = True
                break
            page += 1
            self.save()

    def order(self) -> list[str]:
        return sorted(self.indices, key=lambda c: (self.indices[c]['row'].get('ifCustomizedEn') == 'Yes',
                                                  self.indices[c].get('pos', 0)))

    # ---- crawl -----------------------------------------------------------
    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            if self.reg is not None:
                assert_open(self.reg, SOURCE_URL)
                self.report_progress()
            if not self.st.get('list_done'):
                self.fetch_list()
            for code in self.order():
                if self.used >= self.max_bytes:
                    raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
                e = self.indices[code]
                if 'methodology' in e and 'closeweight' in e:
                    continue
                self.do_index(code, e)
                self.report_progress()
            self.st['status'] = 'done'
        except SiteBlocked as exc:
            self.st['status'] = 'refused'
            self.st['error'] = str(exc)
            self.exit_code = 2
            self.stopped = str(exc)
        except Stop as exc:
            self.stopped = str(exc)
            self.exit_code = exc.code
            if exc.code == 2:
                self.st['status'] = 'blocked'
            elif exc.code in (3,):
                self.st['status'] = 'blocked'
            else:
                self.st['status'] = 'stopped'
            log.error('停止：%s', exc)
        except Exception as exc:
            self.st['status'] = 'failed'
            self.st['error'] = f'{type(exc).__name__}: {exc}'[:500]
            self.exit_code = 1
            log.exception('异常')
        finally:
            self.st['finished_at'] = now()
            self.save()
            out = self.summary()
        return out

    def do_index(self, code: str, e: dict[str, Any]) -> None:
        row = e['row']
        name = row.get('indexName')
        for kind, url, magic in (
            ('methodology', f'{OSS}/indices/detail/files/zh_CN/{code}_Index_Methodology_cn.pdf',
             lambda b: b[:5] == b'%PDF-'),
            ('closeweight', f'{OSS}/file/autofile/closeweight/{code}closeweight.xls',
             lambda b: b[:4] in (b'\xd0\xcf\x11\xe0', b'PK\x03\x04')),
        ):
            if kind in e:
                continue
            if self.used >= self.max_bytes:
                raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
            r = self._request('GET', url, referer='https://www.csindex.com.cn/', expect_body=False)
            body = r.content
            ok = r.status_code == 200 and len(body) > 1024 and magic(body)
            if ok:
                fn = f'{kind}/{url.rsplit("/", 1)[-1]}'
                target = self.root / fn
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(body)
                e[kind] = {'outcome': 'downloaded', 'file': fn, 'size': len(body),
                            'sha256': hashlib.sha256(body).hexdigest(), 'at': now()}
                self.used += len(body)
                self.stored += 1
                log.info('OK %s %s %s %d B', code, name, kind, len(body))
            else:
                e[kind] = {'outcome': 'absent', 'status': r.status_code, 'size': len(body), 'at': now()}
                log.info('ABSENT %s %s %s HTTP %s %d B', code, name, kind, r.status_code, len(body))
            self.save()

    def save(self) -> None:
        self.st['updated'] = now()
        self.st['indices'] = self.indices
        _wj(self.state_path, self.st)

    def report_progress(self) -> None:
        if self.reg is None:
            return
        try:
            report_downloading(self.reg, MATERIAL_ID, self.root, self.used, source_url=SOURCE_URL)
        except Exception:
            pass

    def summary(self) -> dict[str, Any]:
        total = len(self.indices)
        done = sum(1 for e in self.indices.values() if 'methodology' in e and 'closeweight' in e)
        m = sum(1 for e in self.indices.values() if (e.get('methodology') or {}).get('outcome') == 'downloaded')
        w = sum(1 for e in self.indices.values() if (e.get('closeweight') or {}).get('outcome') == 'downloaded')
        am = sum(1 for e in self.indices.values() if (e.get('methodology') or {}).get('outcome') == 'absent')
        aw = sum(1 for e in self.indices.values() if (e.get('closeweight') or {}).get('outcome') == 'absent')
        pending = total - done
        remaining = max(0, self.max_bytes - self.used)
        files_written = len([p for p in self.root.rglob('*') if p.is_file()])
        return {
            'material_id': MATERIAL_ID, 'trial': self.trial, 'requests': self.n,
            'total': total, 'done': done, 'pending': pending,
            'methodology_downloaded': m, 'closeweight_downloaded': w,
            'methodology_absent': am, 'closeweight_absent': aw,
            'used_bytes': self.used, 'remaining_bytes': remaining,
            'files_written': files_written, 'stopped': self.stopped, 'exit': self.exit_code,
        }

    def note(self) -> str:
        total = len(self.indices)
        done = sum(1 for e in self.indices.values() if 'methodology' in e and 'closeweight' in e)
        m = sum(1 for e in self.indices.values() if (e.get('methodology') or {}).get('outcome') == 'downloaded')
        w = sum(1 for e in self.indices.values() if (e.get('closeweight') or {}).get('outcome') == 'downloaded')
        am = sum(1 for e in self.indices.values() if (e.get('methodology') or {}).get('outcome') == 'absent')
        aw = sum(1 for e in self.indices.values() if (e.get('closeweight') or {}).get('outcome') == 'absent')
        remaining = max(0, self.max_bytes - self.used)
        cap_note = '已达 20GB 单素材上限' if self.used >= self.max_bytes else ''
        return (f'中证指数官网指数列表 {total} 条；编制方案 PDF {m} 份（缺失 {am}），样本权重表 {w} 份（缺失 {aw}）；'
                f'已处理 {done}/{total} 个指数；已用 {self.used} 字节，单素材上限 20GB，余量 {remaining} 字节。{cap_note}'
                f'{"；停止：" + self.stopped if self.stopped else ""}')[:2000]

    def register(self) -> dict[str, Any]:
        total = len(self.indices)
        done = sum(1 for e in self.indices.values() if 'methodology' in e and 'closeweight' in e)
        pending = total - done
        status = 'downloaded' if (pending == 0 and not self.stopped) else 'partial'
        rec = {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name,
            'availability': 'windows_local', 'status': status,
            'path': self.root.as_posix(), 'size_bytes': self.used,
            'source_url': SOURCE_URL, 'finished_at': now(),
            'scope': {'items': done, 'note': self.note()},
        }
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def _trial_limits() -> tuple[int | None, Path | None]:
    raw_n = os.environ.get('SKILLDEP_RESUME_TRIAL')
    raw_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if not raw_n or not raw_dir:
        return None, None
    try:
        limit = max(1, int(raw_n))
    except ValueError:
        limit = 1
    return limit, Path(raw_dir)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.sd_09d2c22566be',
                                    description='中证指数编制方案与样本数据续采（可续跑，熔断即停）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    parser.add_argument('--max-requests', type=int, help='本轮最多 HTTP 请求数（试跑用；试跑不登记）')
    parser.add_argument('--pkg', type=Path, default=PKG, help='输出包目录')
    parser.add_argument('--state', type=Path, default=FORMAL_STATE, help='状态文件')
    parser.add_argument('--no-progress', action='store_true')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

    trial_n, trial_dir = _trial_limits()
    if trial_n is not None and trial_dir is not None:
        trial_dir.mkdir(parents=True, exist_ok=True)
        state_path = trial_dir / 'state.json'
        if not state_path.is_file() and FORMAL_STATE.is_file():
            shutil.copyfile(FORMAL_STATE, state_path)
        crawler = CsindexCrawler(None, pkg=trial_dir, state=state_path, max_bytes=args.max_bytes,
                                 max_requests=trial_n, trial=True)
        out = crawler.run()
        print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
        return 0 if out.get('files_written', 0) > 0 else 1

    from ..codehub import CodeHubSkillDep

    try:
        reg = CodeHubSkillDep()
    except Exception as exc:
        print(json.dumps({'material_id': MATERIAL_ID, 'status': 'failed',
                          'error': f'CodeHub 连接失败：{type(exc).__name__}: {exc}', 'exit': 1},
                         ensure_ascii=False, indent=1), flush=True)
        return 1
    try:
        assert_open(reg, SOURCE_URL)
    except SiteBlocked as exc:
        print(json.dumps({'material_id': MATERIAL_ID, 'status': 'blocked', 'error': str(exc), 'exit': 2},
                         ensure_ascii=False, indent=1), flush=True)
        return 2
    pkg = Path(args.pkg)
    state = Path(args.state)
    try:
        crawler = CsindexCrawler(reg, pkg=pkg, state=state, max_bytes=args.max_bytes,
                                 max_requests=args.max_requests, trial=False)
    except SiteBlocked as exc:
        print(json.dumps({'material_id': MATERIAL_ID, 'status': 'blocked', 'error': str(exc), 'exit': 2},
                         ensure_ascii=False, indent=1), flush=True)
        return 2
    out = crawler.run()
    if out.get('used_bytes', 0) > 0 or out.get('done', 0) > 0:
        try:
            result = crawler.register()
            remote = result.get('remote_record') or {}
            out['status'] = ('downloaded' if (out.get('pending', 1) == 0 and not out.get('stopped')) else 'partial')
            out['register'] = {k: v for k, v in result.items() if k != 'remote_record'}
            out['read_back'] = {'status': remote.get('status'), 'size_bytes': remote.get('size_bytes'),
                                'scope_items': (remote.get('scope') or {}).get('items'),
                                'scope_note': (remote.get('scope') or {}).get('note')}
            if not result.get('registered'):
                out['exit'] = 1
        except Exception as exc:
            out['register'] = {'registered': False, 'register_error': f'{type(exc).__name__}: {exc}'[:500]}
            out['exit'] = 1
    print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
    return int(out.get('exit') or 0)


if __name__ == '__main__':
    raise SystemExit(main())
