"""App Store 中国区游戏畅销榜与免费榜每日 RSS JSON 快照续采。

首轮已存 20261027-1627 两榜各 100 条（828040 字节）。每日运行一次，本模块串行
请求两条 RSS 并保存当日快照；已存在且哈希有效的当天文件跳过。每次请求间隔沿用首轮
10–15 秒。验收试跑环境变量只影响试跑目录，不访问 CodeHub，也不改正式素材目录。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from ..acquire import register_and_verify
from ..codehub import CodeHubSkillDep
from ..progress import report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-095ebb0194cb'
SOURCE_URL = 'https://itunes.apple.com/cn/rss/topgrossingapplications/limit=100/genre=6014/json'
ROOT = Path('F:/data/m2610skilldep/游戏/跨二级通用/App Store 中国区游戏畅销与免费榜_sd-095ebb0194cb/originals/sd-095ebb0194cb')
URLS = {
    'topgrossing': SOURCE_URL,
    'topfree': 'https://itunes.apple.com/cn/rss/topfreeapplications/limit=100/genre=6014/json',
}
MAX_BYTES = 20 * 1024 ** 3
FIRST_BYTES = 828040
GAP = (10.0, 15.0)
CAPTCHA_TEXTS = ('验证码', 'captcha', '人机验证', '安全验证', '滑动验证')


class Stop(RuntimeError):
    def __init__(self, message: str, code: int):
        super().__init__(message)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Crawler:
    def __init__(self, registry, root: Path, *, trial_limit: int | None = None):
        self.reg, self.root, self.trial_limit = registry, Path(root), trial_limit
        self.manifest_path = self.root / 'manifest.json'
        self.manifest: dict[str, Any] = (json.loads(self.manifest_path.read_text('utf-8'))
                                         if self.manifest_path.is_file() else
                                         {'material_id': MATERIAL_ID, 'files': {}})
        self.manifest.setdefault('files', {})
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update({'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) CodeYun-SkillDep',
                                     'Accept': 'application/json, text/javascript, */*',
                                     'Accept-Language': 'zh-CN,zh;q=0.9'})
        self.requests = 0
        self.last_request = 0.0
        self.saved_today: set[str] = set()
        self.stopped: str | None = None
        self.exit_code = 0
        self.trial = trial_limit is not None
        if self.reg:
            assert_open(self.reg, SOURCE_URL)

    def bytes(self) -> int:
        return FIRST_BYTES + sum(int(e['size_bytes']) for e in self.manifest['files'].values()
                                 if not str(e.get('path', '')).endswith('20261027-1627.json'))

    def save_manifest(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest.update(file_count=len(self.manifest['files']),
                             payload_bytes=sum(int(e['size_bytes']) for e in self.manifest['files'].values()),
                             updated_at=now())
        tmp = self.manifest_path.with_name('manifest.json.tmp')
        tmp.write_text(json.dumps(self.manifest, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, self.manifest_path)

    def fetch(self, kind: str, url: str, stamp: str) -> None:
        key = f'{url}#{stamp}'
        rel = f'files/{kind}/{kind}-{stamp}.json'
        target = self.root / rel
        old = self.manifest['files'].get(key)
        if old and target.is_file() and target.stat().st_size == old.get('size_bytes') and sha256(target) == old.get('sha256'):
            return
        if self.trial_limit is not None and self.requests >= self.trial_limit:
            self.stopped = f'达到试跑请求上限 {self.trial_limit}'
            return
        if self.last_request:
            time.sleep(max(0, self.last_request + random.uniform(*GAP) - time.time()))
        self.requests += 1
        try:
            resp = self.session.get(url, timeout=60)
        except requests.RequestException as exc:
            raise Stop(f'请求失败 {url}: {type(exc).__name__}: {exc}', 1) from exc
        self.last_request = time.time()
        body = resp.content
        if reason := throttle_reason(resp.status_code, body, expect_body=True):
            result = trip(self.reg, url, reason) if self.reg else {'tripped': False, 'trial': True}
            raise Stop(f'访问受限，熔断并停止：{reason}；{result}', 2)
        if resp.status_code in (401, 407):
            raise Stop(f'需要登录（HTTP {resp.status_code}），停止且不绕过：{url}', 3)
        if resp.status_code != 200:
            raise Stop(f'HTTP {resp.status_code}：{url}', 1)
        text = body[:65536].decode('utf-8', errors='ignore').lower()
        if any(t.lower() in text for t in CAPTCHA_TEXTS):
            raise Stop(f'出现验证码/人机验证，停止且不绕过：{url}', 3)
        if ('text/html' in resp.headers.get('Content-Type', '').lower()
                and any(t in text for t in ('登录', '请登录', 'sign in', 'apple id'))):
            raise Stop(f'返回登录页，停止且不绕过：{url}', 3)
        try:
            data = json.loads(body.decode(resp.encoding or 'utf-8'))
        except (UnicodeError, ValueError) as exc:
            raise Stop(f'响应不是合法 JSON：{url}', 1) from exc
        feed = data.get('feed') if isinstance(data, dict) else None
        entries = feed.get('entry') if isinstance(feed, dict) else None
        updated = feed.get('updated', {}).get('label') if isinstance(feed, dict) else None
        if not isinstance(entries, list) or not entries or not updated:
            raise Stop(f'响应不是有效 App Store RSS feed（无 entry/updated）：{url}', 1)
        if self.bytes() + len(body) > MAX_BYTES:
            raise Stop(f'达到单素材 20GB 上限；当前累计 {self.bytes()} 字节，额度余量 {max(0, MAX_BYTES-self.bytes())} 字节', 4)
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + '.part')
        part.write_bytes(body)
        os.replace(part, target)
        self.manifest['files'][key] = {
            'path': rel, 'source_url': url, 'size_bytes': len(body), 'sha256': hashlib.sha256(body).hexdigest(),
            'content_type': resp.headers.get('Content-Type', ''), 'fetched_at': now(),
            'feed_updated': updated, 'entries': len(entries),
        }
        self.saved_today.add(kind)
        self.save_manifest()
        if self.reg:
            report_downloading(self.reg, MATERIAL_ID, self.root, self.bytes(), source_url=SOURCE_URL)

    def run(self) -> dict[str, Any]:
        stamp = datetime.now().strftime('%Y%m%d')
        try:
            for kind, url in URLS.items():
                self.fetch(kind, url, stamp)
                if self.stopped:
                    break
        except SiteBlocked as exc:
            self.stopped, self.exit_code = str(exc), 2
        except Stop as exc:
            self.stopped, self.exit_code = str(exc), exc.code
        except Exception as exc:
            self.stopped, self.exit_code = f'{type(exc).__name__}: {exc}', 1
        self.save_manifest()
        return {'requests': self.requests, 'saved_today': sorted(self.saved_today), 'bytes': self.bytes(),
                'stopped': self.stopped, 'exit': self.exit_code}

    def record(self, out: dict[str, Any]) -> dict[str, Any]:
        files = self.manifest['files']
        dates = sorted({str(k).rsplit('#', 1)[-1] for k in files})
        remaining = max(MAX_BYTES - self.bytes(), 0)
        note = (f'时间序列素材：首轮已有 20261027-1627 快照；续采每次运行保存畅销榜与免费榜各最多 100 条 RSS JSON，'
                f'当前 {len(dates)} 个快照日期（{", ".join(dates[-5:])}），需每日定时运行约一年。'
                f'单素材 20GB 上限，当前累计 {self.bytes()} 字节，额度余量 {remaining} 字节。')
        if out.get('stopped'):
            note += f'本次停止：{out["stopped"]}。'
        return {
            'device_id': self.reg.device_id, 'device_name': self.reg.device_name,
            'status': 'partial', 'availability': 'windows_local', 'path': self.root.as_posix(),
            'size_bytes': self.bytes(), 'manifest_path': self.manifest_path.as_posix(),
            'manifest_sha256': sha256(self.manifest_path), 'source_url': SOURCE_URL, 'finished_at': now(),
            'scope': {'items': len(files), 'note': note[:2000]},
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='App Store 中国区游戏畅销榜/免费榜快照续采')
    parser.add_argument('--out', type=Path, default=ROOT)
    parser.add_argument('--no-register', action='store_true')
    parser.add_argument('--register-only', action='store_true', help='登记现有快照，不发起请求')
    args = parser.parse_args(argv)
    trial_n = int(os.environ.get('SKILLDEP_RESUME_TRIAL') or 0)
    trial_dir = os.environ.get('SKILLDEP_RESUME_TRIAL_DIR')
    if trial_n and trial_dir:
        crawler = Crawler(None, Path(trial_dir), trial_limit=trial_n)
        out = crawler.run()
        print(json.dumps(out, ensure_ascii=False, indent=2), flush=True)
        return int(out['exit'])
    if args.no_register:
        registry = None
    else:
        registry = CodeHubSkillDep()
    crawler = Crawler(registry, args.out)
    if args.register_only:
        if registry is None:
            parser.error('--register-only 需要 CodeHub 登记；不能与 --no-register 同用')
        result = register_and_verify(registry, MATERIAL_ID, crawler.record({}))
        print(json.dumps({k: v for k, v in result.items() if k != 'remote_record'}, ensure_ascii=False, indent=2),
              flush=True)
        return 0 if result.get('registered') else 1
    out = crawler.run()
    if registry is not None:
        result = register_and_verify(registry, MATERIAL_ID, crawler.record(out))
        out['register'] = {k: v for k, v in result.items() if k != 'remote_record'}
        if not result.get('registered'):
            out['exit'] = max(int(out['exit']), 1)
    print(json.dumps(out, ensure_ascii=False, indent=2), flush=True)
    return int(out['exit'])


if __name__ == '__main__':
    raise SystemExit(main())
