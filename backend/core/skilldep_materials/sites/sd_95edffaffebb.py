"""sd-95edffaffebb 人民网领导留言板：按省/部委公开列表续采留言与正式答复。

首轮只取了入口页（``files/entry.html``，35390 字节），没有逐页翻列表。本站列表和详情都由
前端 SPA 调用签名 JSON 接口：

* ``POST /v1/threads/list/df``：地方领导，``fid`` 为省份（4 北京、5 天津……45 新疆）；
  ``fid`` 留空只会落到北京，所以这里逐省翻。
* ``POST /v1/threads/list/bw``：部委领导，``fid`` 留空即全部部委。
* ``POST /v1/threads/list/rd``：人大，``fid`` 留空当前无公开数据。
* ``POST /v1/threads/content``：``{tid, fromTrash:0}`` 返回留言和答复的 ``contentList``。

请求体是 ``{appCode, token, signature, param}``，其中 ``signature = md5(path + param + md5(appCode)[:16])``。
每次列表取 10 条，用响应里的 ``lastItem`` 作下一页游标，时间倒序；每条约一次详情请求。
只续未取部分：已有 ``files/threads/<tid>.json`` 且大小非零的直接跳过，游标保存在
``resume-state.json``，崩溃后从上一整页重试。请求间隔沿用首轮慢速 10–20 秒，不调快。

403/412/429 或限流文案会 ``site_guard.trip`` 熔断并停止（退出码 2）；登录/验证码停止且不绕过
（退出码 3）；单素材 20GB 上限（含首轮 35390 字节）达到后停止（退出码 4）并在 ``scope.note``
写明剩余额度。结束时用 ``register_and_verify`` 登记 ``downloaded`` 或 ``partial`` + ``scope.note``
并读回。

验收试跑：同时设置 ``SKILLDEP_RESUME_TRIAL=<请求数上限>`` 与
``SKILLDEP_RESUME_TRIAL_DIR=<目录>`` 时只取列表第 1 页和最多 2 条详情，产出写进该目录，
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
from typing import Any

import requests

from ..acquire import register_and_verify
from ..codehub import CodeHubSkillDep
from ..download import USER_AGENT
from ..progress import bytes_on_disk, report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-95edffaffebb'
SOURCE_URL = 'https://liuyan.people.com.cn/'
OUT_DIR = Path('F:/data/m2610skilldep/通用办公/沟通与协同/人民网领导留言板_sd-95edffaffebb/originals/sd-95edffaffebb')
APP_CODE = 'PC42ce3bfa4980a9'
SIGN_SECRET = hashlib.md5(APP_CODE.encode('utf-8')).hexdigest()[:16]
LIST_PATHS = {'df': '/v1/threads/list/df', 'bw': '/v1/threads/list/bw', 'rd': '/v1/threads/list/rd'}
DETAIL_PATH = '/v1/threads/content'
# 入口页省份筛选值；fid 留空会默认北京，必须逐省翻。
PROVINCES = [
    ('4', '北京'), ('5', '天津'), ('6', '河北'), ('17', '山西'), ('18', '内蒙古'),
    ('8', '辽宁'), ('9', '吉林'), ('10', '黑龙江'), ('12', '上海'), ('13', '江苏'),
    ('14', '浙江'), ('19', '安徽'), ('20', '福建'), ('21', '江西'), ('22', '山东'),
    ('27', '河南'), ('28', '湖北'), ('29', '湖南'), ('30', '广东'), ('31', '广西'),
    ('32', '海南'), ('33', '重庆'), ('34', '四川'), ('35', '贵州'), ('36', '云南'),
    ('37', '西藏'), ('41', '陕西'), ('42', '甘肃'), ('43', '青海'), ('44', '宁夏'),
    ('45', '新疆'),
]
POSITIONS = {'df': 0, 'bw': 1, 'rd': 2}
MAX_BYTES = 20 * 1024 ** 3
GAP = (10.0, 20.0)
RETRY_WAITS = (60.0, 180.0)
MAX_RETRIES = 2
ROWS = 10
TRIAL_DETAILS = 2
TOTAL_EST = 5_600_000
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')
LOGIN_STATUSES = (401, 407)
GB = 1024 ** 3


class Stop(RuntimeError):
    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


class DetailSkip(RuntimeError):
    """One thread cannot be stored (deleted / withdrawn); the crawl moves on."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def human(n: int) -> str:
    for unit, size in (('GB', GB), ('MB', 1024 ** 2), ('KB', 1024)):
        if n >= size:
            return f'{n / size:.2f}{unit}'
    return f'{n}B'


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def signed_body(path: str, data: dict[str, Any]) -> dict[str, str]:
    raw = json.dumps(data, separators=(',', ':'), ensure_ascii=False)
    signature = hashlib.md5((path + raw + SIGN_SECRET).encode('utf-8')).hexdigest()
    return {'appCode': APP_CODE, 'token': '', 'signature': signature, 'param': raw}


class Crawler:
    def __init__(self, registry, root: Path, *, max_bytes: int = MAX_BYTES,
                 trial: bool = False, trial_limit: int | None = None):
        self.reg = registry
        self.root = Path(root)
        self.trial = trial
        self.trial_limit = trial_limit
        self.detail_limit = TRIAL_DETAILS if trial else None
        self.max_bytes = min(int(max_bytes), MAX_BYTES)
        self.files_dir = self.root if trial else self.root / 'files'
        self.files_dir.mkdir(parents=True, exist_ok=True)
        self.root.mkdir(parents=True, exist_ok=True)
        for part in self.files_dir.rglob('*.part'):
            try:
                part.unlink()
            except OSError:
                pass
        self.manifest_path = self.root / 'resume-manifest.json'
        self.state_path = self.root / 'resume-state.json'
        self.manifest = self._load_json(self.manifest_path, {
            'material_id': MATERIAL_ID, 'source_url': SOURCE_URL,
            'note': '每条留言/答复一个 JSON，路径 files/threads/<tid>.json（试跑目录下为 threads/<tid>.json）'})
        self.state = self._load_json(self.state_path, {
            'material_id': MATERIAL_ID, 'positions': {}, 'skipped': [], 'requests': 0})
        self.state.setdefault('positions', {})
        self.state.setdefault('skipped', [])
        self.saved = 0
        self.requests = 0
        self.last = 0.0
        self.stop: Stop | None = None
        self.trial_done = False
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update({
            'User-Agent': USER_AGENT,
            'Accept': 'application/json, text/plain, */*',
            'Accept-Language': 'zh-CN,zh;q=0.9',
            'Referer': 'https://liuyan.people.com.cn/threads/list',
            'Origin': 'https://liuyan.people.com.cn',
        })
        self.used_bytes = bytes_on_disk(self.files_dir)
        self.file_count = sum(1 for p in self.files_dir.rglob('*') if p.is_file())
        self.first_round_count = self._first_round_count()
        self.last_report_at = time.monotonic()
        self.last_report_bytes = self.used_bytes

    @staticmethod
    def _load_json(path: Path, default: Any) -> Any:
        if not path.is_file():
            return default
        try:
            return json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return default

    def _first_round_count(self) -> int:
        raw = self._load_json(self.root / 'manifest.json', {})
        files = raw.get('files') if isinstance(raw, dict) else None
        return len(files) if isinstance(files, dict) else 0

    # -- local state -------------------------------------------------------
    def _save_manifest(self) -> None:
        self.manifest.update(
            material_id=MATERIAL_ID,
            source_url=SOURCE_URL,
            file_count=self.file_count,
            payload_bytes=self.used_bytes,
            updated_at=now(),
            positions={k: {kk: vv for kk, vv in v.items() if kk in ('fid', 'name', 'lastItem', 'done', 'pages')}
                       for k, v in self.state.get('positions', {}).items()},
            skipped=len(self.state.get('skipped') or []),
        )
        tmp = self.manifest_path.with_name(self.manifest_path.name + '.tmp')
        tmp.write_text(json.dumps(self.manifest, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, self.manifest_path)

    def _save_state(self) -> None:
        self.state.update(updated_at=now(), requests=self.requests,
                          used_bytes=self.used_bytes, files=self.file_count)
        if self.stop is not None:
            self.state.update(stop=str(self.stop), exit=self.stop.code)
        tmp = self.state_path.with_name(self.state_path.name + '.tmp')
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, self.state_path)
        self._save_manifest()

    def _detail_path(self, tid: Any) -> Path:
        return self.files_dir / 'threads' / f'{tid}.json'

    def _verified(self, tid: Any) -> bool:
        path = self._detail_path(tid)
        try:
            return path.is_file() and path.stat().st_size > 0
        except OSError:
            return False

    def _write_detail(self, tid: Any, data: bytes) -> None:
        if self.used_bytes + len(data) > self.max_bytes:
            raise Stop(f'达到单素材 {human(self.max_bytes)} 上限', 4)
        target = self._detail_path(tid)
        old_size = target.stat().st_size if target.is_file() else 0
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + '.part')
        part.write_bytes(data)
        os.replace(part, target)
        self.used_bytes += len(data) - old_size
        if not old_size:
            self.file_count += 1
        self.saved += 1
        self._maybe_report()

    def _maybe_report(self, force: bool = False) -> None:
        if self.reg is None:
            return
        current = time.monotonic()
        if not force and current - self.last_report_at < 600 and self.used_bytes - self.last_report_bytes < GB:
            return
        try:
            report_downloading(self.reg, MATERIAL_ID, self.root, self.used_bytes, source_url=SOURCE_URL)
        except Exception:  # noqa: BLE001 - a lost progress report never stops the crawl
            pass
        self.last_report_at = current
        self.last_report_bytes = self.used_bytes

    def _skip(self, tid: Any, url: str, reason: str) -> None:
        self.state.setdefault('skipped', []).append(
            {'tid': tid, 'url': url, 'reason': reason[:300], 'at': now()})

    # -- network -----------------------------------------------------------
    def _pace(self) -> None:
        if self.last:
            wait = self.last + random.uniform(*GAP) - time.time()
            if wait > 0:
                time.sleep(wait)

    def _post(self, path: str, data: dict[str, Any]) -> dict[str, Any]:
        url = 'https://liuyan.people.com.cn' + path
        body = signed_body(path, data)
        last_exc: Exception | None = None
        for attempt in range(MAX_RETRIES + 1):
            if self.trial_limit is not None and self.requests >= self.trial_limit:
                raise Stop(f'达到试跑请求上限 {self.trial_limit}', 0)
            self._pace()
            self.requests += 1
            try:
                resp = self.session.post(url, json=body, timeout=(30, 120))
            except requests.RequestException as exc:
                last_exc = exc
                self.last = time.time()
                if attempt >= MAX_RETRIES:
                    break
                time.sleep(random.uniform(*RETRY_WAITS))
                continue
            self.last = time.time()
            reason = throttle_reason(resp.status_code, resp.content, expect_body=True)
            if reason:
                tripped = trip(self.reg, url, reason) if self.reg is not None else {'tripped': False, 'trial': True}
                self.state['site_block'] = tripped
                raise Stop(f'访问受限，熔断并停止：{reason} {url}', 2)
            if resp.status_code in LOGIN_STATUSES:
                raise Stop(f'需要登录（HTTP {resp.status_code}），停止且不绕过：{url}', 3)
            if resp.status_code >= 500:
                last_exc = RuntimeError(f'HTTP {resp.status_code}')
                if attempt >= MAX_RETRIES:
                    break
                time.sleep(random.uniform(*RETRY_WAITS))
                continue
            if resp.status_code != 200:
                raise Stop(f'HTTP {resp.status_code}：{url}', 1)
            text = resp.content[:65536].decode('utf-8', errors='ignore')
            low = text.lower()
            if hit := next((t for t in CAPTCHA_TEXTS if t.lower() in low), None):
                raise Stop(f'出现验证码/人机验证（“{hit}”），停止且不绕过：{url}', 3)
            try:
                parsed = json.loads(text)
            except ValueError as exc:
                raise Stop(f'响应不是 JSON（{text[:120]!r}）：{url}', 1) from exc
            if not isinstance(parsed, dict):
                raise Stop(f'响应结构异常：{url}', 1)
            return parsed
        raise Stop(f'请求重试后仍失败：{url}（{last_exc}）', 5)

    @staticmethod
    def _code(payload: dict[str, Any]) -> str:
        result = payload.get('result') or {}
        return str(result.get('code') if isinstance(result, dict) else result)

    def _list_page(self, kind: str, fid: str, last_item: Any, rows: int) -> dict[str, Any]:
        data = {
            'fid': fid, 'showUnAnswer': 0, 'typeId': '', 'lastItem': last_item if last_item is not None else '',
            'position': POSITIONS[kind], 'rows': rows, 'orderType': 2, 'tag20': '',
        }
        payload = self._post(LIST_PATHS[kind], data)
        if self._code(payload) not in ('0', 'None'):
            msg = (payload.get('result') or {}).get('msg') if isinstance(payload.get('result'), dict) else ''
            raise Stop(f'列表接口返回错误 {self._code(payload)}：{msg}', 1)
        result = payload.get('resultData') or {}
        if not isinstance(result, dict):
            raise Stop('列表接口 resultData 结构异常', 1)
        return result

    def _detail(self, tid: Any) -> dict[str, Any]:
        payload = self._post(DETAIL_PATH, {'tid': tid, 'fromTrash': 0})
        if self._code(payload) not in ('0', 'None'):
            msg = (payload.get('result') or {}).get('msg') if isinstance(payload.get('result'), dict) else ''
            raise DetailSkip(f'详情接口返回错误 {self._code(payload)}：{msg}')
        result = payload.get('resultData') or {}
        content = result.get('contentList') if isinstance(result, dict) else None
        if not isinstance(content, list) or not content:
            raise DetailSkip('详情没有 contentList')
        return result

    # -- crawl -------------------------------------------------------------
    def _position_state(self, kind: str, fid: str, name: str) -> dict[str, Any]:
        key = kind if not fid else f'{kind}:{fid}'
        state = self.state['positions'].setdefault(
            key, {'fid': fid, 'name': name, 'lastItem': None, 'done': False, 'pages': 0})
        return state

    def _crawl_position(self, kind: str, fid: str, name: str) -> None:
        st = self._position_state(kind, fid, name)
        if st.get('done'):
            return
        rows = 2 if self.trial else ROWS
        while True:
            if self.trial_done:
                return
            if self.used_bytes >= self.max_bytes:
                raise Stop(f'达到单素材 {human(self.max_bytes)} 上限', 4)
            result = self._list_page(kind, fid, st.get('lastItem'), rows)
            items = result.get('data') or []
            if not items:
                st['done'] = True
                self._save_state()
                return
            for item in items:
                if not isinstance(item, dict):
                    continue
                tid = item.get('tid')
                if tid in (None, ''):
                    continue
                if self._verified(tid):
                    continue
                url = f'https://liuyan.people.com.cn/threads/content?tid={tid}'
                try:
                    detail = self._detail(tid)
                    record = {
                        'material_id': MATERIAL_ID, 'tid': tid,
                        'source_url': url, 'fetched_at': now(),
                        'list': item, 'detail': detail,
                    }
                    self._write_detail(tid, json.dumps(record, ensure_ascii=False, indent=1).encode('utf-8'))
                except DetailSkip as exc:
                    self._skip(tid, url, str(exc))
                    continue
                except Stop:
                    raise
                except Exception as exc:  # noqa: BLE001 - one bad thread never aborts the whole page
                    self._skip(tid, url, f'{type(exc).__name__}: {exc}')
                    continue
                if self.detail_limit is not None and self.saved >= self.detail_limit:
                    self.trial_done = True
                    break
            cursor = result.get('lastItem')
            if cursor in (None, '', 0):
                cursor = items[-1].get('tid')
            previous = st.get('lastItem')
            st['lastItem'] = cursor
            st['pages'] = int(st.get('pages') or 0) + 1
            self._save_state()
            if self.trial_done:
                raise Stop(f'试跑完成（{self.saved} 条详情）', 0)
            if len(items) < rows:
                st['done'] = True
                self._save_state()
                return
            if cursor in (None, '', 0) or cursor == previous:
                st['done'] = True
                self._save_state()
                return

    def run(self) -> dict[str, Any]:
        try:
            self._maybe_report(force=True)
            for fid, name in PROVINCES:
                self._crawl_position('df', fid, name)
                if self.trial_done:
                    break
            if not self.trial_done:
                self._crawl_position('bw', '', '部委领导')
            if not self.trial_done:
                self._crawl_position('rd', '', '人大')
        except Stop as exc:
            self.stop = exc
        except SiteBlocked as exc:
            self.stop = Stop(f'站点熔断中：{exc}', 2)
        except Exception as exc:  # noqa: BLE001
            self.stop = Stop(f'{type(exc).__name__}: {exc}', 1)
        finally:
            if self.stop is not None:
                self.state['stop'] = str(self.stop)
                self.state['exit'] = self.stop.code
            self.state['finished_at'] = now()
            self._save_state()
        return {
            'material_id': MATERIAL_ID,
            'requests': self.requests,
            'files': self.file_count,
            'new_files': self.saved,
            'bytes': self.used_bytes,
            'trial': self.trial,
            'stop': str(self.stop) if self.stop else None,
            'exit': self.stop.code if self.stop else 0,
            'positions': self.state.get('positions'),
        }

    # -- registration ------------------------------------------------------
    def _complete(self) -> bool:
        if self.stop is not None:
            return False
        if self.state.get('skipped'):
            return False
        keys = [f'df:{fid}' for fid, _ in PROVINCES] + ['bw', 'rd']
        return all(self.state.get('positions', {}).get(k, {}).get('done') for k in keys)

    def note(self) -> str:
        new = max(self.file_count - self.first_round_count, 0)
        remaining_bytes = max(self.max_bytes - self.used_bytes, 0)
        remaining_items = max(TOTAL_EST - new, 0)
        done = [k for k, v in self.state.get('positions', {}).items() if v.get('done')]
        total_pos = len(PROVINCES) + 2
        text = (
            f'人民网领导留言板公开列表续采：逐省 df、部委 bw、人大 rd，时间倒序用 lastItem 游标翻页，'
            f'留言与正式答复按 tid 存 JSON；含首轮入口页累计 {self.file_count} 个文件 {self.used_bytes} 字节'
            f'（累计续采 {new} 条详情、本次 {self.requests} 次请求）。'
        )
        if not self._complete():
            text += (f'已翻完 {len(done)}/{total_pos} 个列表；按 560 万件预估余约 {remaining_items} 件，'
                     f'单素材 20GB 额度余 {human(remaining_bytes)}。')
        if self.stop is not None:
            text += f'停止：{self.stop}。'
        if self.used_bytes >= self.max_bytes:
            text += '已达单素材 20GB 上限，剩余额度 0，需后续批次或提高上限。'
        skipped = self.state.get('skipped') or []
        if skipped:
            text += f'跳过 {len(skipped)} 条（明细见 resume-state.json）。'
        return text[:2000]

    def record(self) -> dict[str, Any]:
        status = 'downloaded' if self._complete() else 'partial'
        self._save_state()
        return {
            'device_id': self.reg.device_id,
            'device_name': self.reg.device_name,
            'status': status,
            'availability': 'windows_local',
            'path': self.root.as_posix(),
            'size_bytes': self.used_bytes,
            'manifest_path': self.manifest_path.as_posix(),
            'manifest_sha256': sha256_bytes(self.manifest_path.read_bytes()),
            'source_url': SOURCE_URL,
            'finished_at': now(),
            'scope': {'items': self.file_count, 'note': self.note()},
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog='python -m backend.core.skilldep_materials.sites.sd_95edffaffebb',
        description='人民网领导留言板：逐省/部委列表续采留言与答复（可续、慢速、熔断）')
    parser.add_argument('--out', type=Path, help='正式产出目录，默认沿用首轮 originals/sd-95edffaffebb')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='单素材字节上限，默认 20GB')
    parser.add_argument('--no-register', action='store_true', help='只抓取，不登记 CodeHub')
    args = parser.parse_args(argv)

    trial_n = int(os.environ.get('SKILLDEP_RESUME_TRIAL') or 0)
    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    trial = bool(trial_n and trial_dir)
    if trial:
        crawler = Crawler(None, Path(trial_dir), max_bytes=args.max_bytes, trial=True, trial_limit=trial_n)
        out = crawler.run()
        print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
        return int(out.get('exit') or 0)

    registry = None
    if not args.no_register:
        try:
            registry = CodeHubSkillDep()
            assert_open(registry, SOURCE_URL)
        except SiteBlocked as exc:
            print(json.dumps({'material_id': MATERIAL_ID, 'error': f'站点熔断中：{exc}'}, ensure_ascii=False),
                  flush=True)
            return 2
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({'material_id': MATERIAL_ID, 'error': f'CodeHub 初始化失败：{exc}'},
                             ensure_ascii=False), flush=True)
            return 1

    crawler = Crawler(registry, Path(args.out) if args.out else OUT_DIR, max_bytes=args.max_bytes)
    out = crawler.run()
    code = int(out.get('exit') or 0)
    if registry is not None:
        result = register_and_verify(registry, MATERIAL_ID, crawler.record())
        out['register'] = {k: v for k, v in result.items() if k != 'remote_record'}
        if not result.get('registered'):
            code = max(code, 1)
    print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
    return code


if __name__ == '__main__':
    raise SystemExit(main())
